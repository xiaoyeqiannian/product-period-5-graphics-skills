#!/usr/bin/env python3
"""
run_case.py — deterministic end-to-end driver for G03「局部修改与连续版本保护」.

Reads /input/case.json, reconstructs the version chain, applies each round's
byte-exact local edit via `svg_local_edit.py`, verifies the protected scope,
and writes /app/output artifacts (edited figure, before/after, change log,
result.json). stdlib only.

DESIGN GOAL: the mechanical, error-prone part (locate -> edit -> verify ->
chain rounds) is done deterministically here; the agent only has to review the
best-effort result.json against the case's output_contract. When the case uses
a schema this driver cannot confidently parse, it prints MANUAL_NEEDED on
stdout and exits non-zero WITHOUT trusting partial output — the SKILL.md then
directs the agent to the manual steps.
"""

import argparse
import difflib
import json
import os
import shutil
import subprocess
import sys

try:
    import svg_local_edit  # same scripts/ dir; Python adds it to sys.path[0]
except Exception:  # pragma: no cover
    svg_local_edit = None


def log(*a):
    print(*a, file=sys.stderr)


# --------------------------------------------------------------------------
# Schema-defensive extraction helpers
# --------------------------------------------------------------------------

def _first_key(d, keys, default=None):
    if isinstance(d, dict):
        for k in keys:
            if k in d and d[k] is not None:
                return d[k]
    return default


def find_rounds(case):
    for key in ("rounds", "steps", "edits", "modifications", "operations"):
        v = case.get(key)
        if isinstance(v, list) and v:
            return v
    t = case.get("turns")
    if isinstance(t, list) and t:
        return t
    return None


def round_base(r):
    v = _first_key(r, ("base", "base_version", "base_figure", "parent_version",
                       "from_version", "from", "based_on", "base_version_id"))
    return v


def target_ids(r):
    t = _first_key(r, ("target", "target_id", "object", "object_id", "region",
                       "region_id", "targets", "objects"))
    if t is None:
        return []
    if isinstance(t, str):
        return [t]
    if isinstance(t, list):
        out = []
        for x in t:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict):
                out.append(_first_key(x, ("id", "object_id", "region_id")))
        return [x for x in out if x]
    if isinstance(t, dict):
        v = _first_key(t, ("id", "ids", "object_id", "region_id"))
        if isinstance(v, str):
            return [v]
        if isinstance(v, list):
            return [x for x in v if isinstance(x, str)]
    return []


def _extract_sets(m):
    """Return [(attr, value), ...] for a modification dict. Handles multi-attr
    forms (attrs/properties dict, sets list) and the single attr/value pair."""
    for key in ("attrs", "properties", "attributes"):
        d = m.get(key)
        if isinstance(d, dict):
            out = [(k, str(v)) for k, v in d.items()
                   if isinstance(v, (str, int, float))]
            if out:
                return out
    lst = m.get("sets")
    if isinstance(lst, list):
        out = []
        for x in lst:
            if isinstance(x, dict):
                k = _first_key(x, ("attr", "attribute", "name", "key", "property"))
                v = _first_key(x, ("value", "to", "val"))
                if k is not None and v is not None:
                    out.append((k, str(v)))
        if out:
            return out
    attr = _first_key(m, ("attr", "attribute", "property"))
    value = _first_key(m, ("value", "to", "new_value", "color"))
    if attr and value is not None:
        return [(attr, str(value))]
    return []


def modification(r):
    m = _first_key(r, ("modification", "change", "edit", "action", "request"))
    if isinstance(m, dict):
        kind = _first_key(m, ("kind", "type", "op", "operation"))
        return {
            "kind": kind,
            "attr": _first_key(m, ("attr", "attribute", "property")),
            "value": _first_key(m, ("value", "to", "new_value", "color")),
            "asset": _first_key(m, ("asset", "asset_file", "source", "src")),
            "src_id": _first_key(m, ("src_id", "source_id", "asset_id")),
            "text": _first_key(m, ("text", "instruction", "description")),
            "sets": _extract_sets(m),
        }
    if isinstance(m, str):
        return {"kind": None, "attr": None, "value": None, "asset": None,
                "src_id": None, "text": m, "sets": []}
    return None


def protect_ids(r):
    p = _first_key(r, ("protect", "protected", "keep", "protected_ids",
                       "keep_ids", "preserve"))
    if p is None:
        return [], None  # [] ids + no explicit mode -> treat as all-except-target
    if isinstance(p, str):
        low = p.strip().lower()
        if low in ("all", "all-except-target", "everything-else", "others", "rest"):
            return [], "all"
        return [p], "list"
    if isinstance(p, list):
        out = []
        for x in p:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict):
                v = _first_key(x, ("id", "object_id", "region_id"))
                if v:
                    out.append(v)
        return out, "list"
    if isinstance(p, dict):
        v = _first_key(p, ("ids", "id", "objects"))
        if isinstance(v, list):
            return [x for x in v if isinstance(x, str)], "list"
        if isinstance(v, str):
            return [v], "list"
        mode = _first_key(p, ("mode", "scope"))
        if isinstance(mode, str) and mode.lower() in ("all", "all-except-target"):
            return [], "all"
    return [], None


def parse_output_contract(oc):
    """Return (required_fields, typemap). Handles flat {k:type} and
    JSON-schema {type:'object', required:[...], properties:{k:{type:...}}}."""
    if not isinstance(oc, dict):
        return [], {}
    if "required" in oc and isinstance(oc["required"], list):
        props = oc.get("properties", {}) if isinstance(oc.get("properties"), dict) else {}
        fields = [f for f in oc["required"] if isinstance(f, str)]
        typemap = {}
        for f in fields:
            pv = props.get(f)
            typemap[f] = pv.get("type") if isinstance(pv, dict) else None
        return fields, typemap
    fields = [k for k in oc.keys() if isinstance(k, str)]
    typemap = {k: (v if isinstance(v, str) else None) for k, v in oc.items()}
    return fields, typemap


# --------------------------------------------------------------------------
# SVG helpers (reuse svg_local_edit where possible)
# --------------------------------------------------------------------------

def _span_of_id(nodes, iid):
    if svg_local_edit is None:
        return None
    for n in nodes:
        if n.get("is_close"):
            continue
        a = n.get("attrs", {})
        if a.get("id") == iid or a.get("data-label") == iid \
           or a.get("inkscape:label") == iid:
            return svg_local_edit.element_span(n)
    return None


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------

def run_script(script_path, *argv):
    cmd = [sys.executable, script_path] + list(argv)
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def main():
    ap = argparse.ArgumentParser(description="G03 deterministic case driver")
    ap.add_argument("case_json")
    ap.add_argument("output_dir")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--skill-script", default=None,
                    help="path to svg_local_edit.py (auto-detected if omitted)")
    args = ap.parse_args()

    case_path = os.path.abspath(args.case_json)
    output_dir = os.path.abspath(args.output_dir)
    work_dir = os.path.abspath(args.work)
    input_root = os.path.dirname(case_path)

    skill_script = args.skill_script
    if not skill_script:
        here = os.path.dirname(os.path.abspath(__file__))
        if os.path.exists(os.path.join(here, "svg_local_edit.py")):
            skill_script = os.path.join(here, "svg_local_edit.py")
        else:
            for d in ("/skills/weekly-skill/scripts/svg_local_edit.py",
                      "/app/submission/scripts/svg_local_edit.py"):
                if os.path.exists(d):
                    skill_script = d
                    break
    if not skill_script or not os.path.exists(skill_script):
        print("MANUAL_NEEDED: cannot locate svg_local_edit.py")
        return 2

    try:
        case = json.load(open(case_path, encoding="utf-8"))
    except Exception as ex:
        print("MANUAL_NEEDED: case.json unreadable: %s" % ex)
        return 2

    case_id = case.get("case_id")
    if not case_id:
        print("MANUAL_NEEDED: no case_id in case.json")
        return 2

    rounds = find_rounds(case)
    if rounds is None:
        print("MANUAL_NEEDED: cannot find rounds/steps/edits structure")
        return 2

    # figure and asset files
    files = case.get("files") or []
    svg_files = []
    asset_files = []
    for f in files:
        if not isinstance(f, str):
            continue
        p = os.path.join(input_root, f)
        if os.path.exists(p) and f.lower().endswith(".svg"):
            if "asset" in f.lower() or "material" in f.lower():
                asset_files.append(p)
            else:
                svg_files.append(p)
    # fallback: scan input dir for svg
    if not svg_files:
        for root, _d, names in os.walk(input_root):
            for n in sorted(names):
                if n.lower().endswith(".svg"):
                    svg_files.append(os.path.join(root, n))

    # initial base figure
    base_spec0 = round_base(rounds[0])
    base_file = None
    if isinstance(base_spec0, str) and base_spec0.lower().endswith(".svg"):
        cand = os.path.join(input_root, base_spec0)
        if os.path.exists(cand):
            base_file = cand
    if base_file is None and isinstance(base_spec0, str):
        cand = os.path.join(input_root, base_spec0)
        if os.path.exists(cand):
            base_file = cand
    if base_file is None and svg_files:
        base_file = _prefer_base(svg_files)

    if not base_file or not os.path.exists(base_file):
        print("MANUAL_NEEDED: cannot determine base figure")
        return 2

    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)
    versions_dir = os.path.join(work_dir, case_id, "versions")
    os.makedirs(versions_dir, exist_ok=True)

    vers = {}
    v00 = os.path.join(versions_dir, "v00.svg")
    shutil.copyfile(base_file, v00)
    vers["v00"] = v00
    vers["v0"] = v00

    change_log = []
    manual_reasons = []

    for idx, r in enumerate(rounds):
        rnd = idx + 1
        base_spec = round_base(r)
        if base_spec is None or base_spec in ("previous", "prev"):
            src_file = vers["v%02d" % idx]
        elif isinstance(base_spec, str) and re_match_ver(base_spec) in vers:
            src_file = vers[re_match_ver(base_spec)]
        elif isinstance(base_spec, str):
            cand = os.path.join(input_root, base_spec)
            if os.path.exists(cand):
                src_file = cand
            else:
                manual_reasons.append("round %d: base not found (%s)" % (rnd, base_spec))
                src_file = vers["v%02d" % idx]
        else:
            src_file = vers["v%02d" % idx]

        out_v = os.path.join(versions_dir, "v%02d.svg" % rnd)
        shutil.copyfile(src_file, out_v)

        ids = target_ids(r)
        mod = modification(r)
        protect, protect_mode = protect_ids(r)

        if not ids or not mod:
            manual_reasons.append("round %d: missing target/modification" % rnd)
            vers["v%02d" % rnd] = out_v
            change_log.append({"round": rnd, "base_version": "v%02d" % idx,
                               "target": ids, "change": None,
                               "protected_ok": None, "note": "MANUAL"})
            continue

        kind = (mod.get("kind") or "").lower()
        change_desc = None

        if kind in ("replace", "swap", "substitute") and mod.get("asset"):
            asset_path = mod["asset"]
            if not os.path.isabs(asset_path):
                asset_path = os.path.join(input_root, asset_path)
            src_id = mod.get("src_id")
            if not src_id:
                anodes = []
                # guess: first non-svg top-level id in asset
                anodes = _asset_src_guess(asset_path)
                src_id = anodes
            if not src_id:
                manual_reasons.append("round %d: replace without src_id" % rnd)
                src_file_cont = None
            else:
                rc, so, se = run_script(skill_script, "replace", out_v,
                                        "--id", ids[0], "--with", asset_path,
                                        "--src-id", src_id)
                if rc != 0:
                    manual_reasons.append("round %d: replace failed: %s" % (rnd, se or so))
                else:
                    change_desc = "replace %s with %s (src_id=%s)" % (ids[0], mod["asset"], src_id)
        else:
            sets = mod.get("sets") or []
            if not sets and mod.get("text") and kind in ("", "color", "shape", "material", None):
                # try to interpret "attr=value"/"value" from text best-effort
                m = _parse_color_text(mod.get("text") or "")
                if m:
                    sets = [m]
            if not sets:
                manual_reasons.append("round %d: modification lacks attr/value (%s)" % (rnd, kind or (mod.get("text") or "?")))
            else:
                argv = ["edit", out_v]
                for i in ids:
                    argv += ["--id", i]
                for a, v in sets:
                    argv += ["--set", "%s=%s" % (a, v)]
                rc, so, se = run_script(skill_script, *argv)
                if rc != 0:
                    manual_reasons.append("round %d: edit failed: %s" % (rnd, se or so))
                else:
                    change_desc = "%s %s" % (ids[0] if len(ids) == 1 else ids,
                                             ", ".join("%s -> %s" % (a, v) for a, v in sets))

        # verify protection
        protected_ok = None
        if protect_mode == "list" and protect:
            argv = ["verify", out_v, src_file]
            for i in ids:
                argv += ["--target", i]
            for i in protect:
                argv += ["--protect", i]
            rc, so, se = run_script(skill_script, *argv)
            try:
                summary = json.loads(so)
                protected_ok = (summary.get("protected_bad", 0) == 0)
            except Exception:
                protected_ok = None
        else:
            # all-except-target: diff must fall within target spans
            protected_ok, n_out = _all_except_target_ok(src_file, out_v, ids,
                                                        (mod.get("src_id") if mod else None))
            if n_out:
                manual_reasons.append("round %d: diff outside target scope: %s" % (rnd, n_out))

        vers["v%02d" % rnd] = out_v
        change_log.append({
            "round": rnd,
            "base_version": _ver_label(src_file),
            "target": ids,
            "change": change_desc,
            "protected_ok": protected_ok,
            "note": "; ".join(manual_reasons[-2:]) if manual_reasons else None,
        })

    final_v = vers["v%02d" % len(rounds)]
    final_out = os.path.join(output_dir, "figure_edited.svg")
    shutil.copyfile(final_v, final_out)
    base_out = os.path.join(output_dir, "before_figure_base.svg")
    shutil.copyfile(v00, base_out)

    # before_after.md
    ba_lines = [
        "# 修改前后对照（G03）",
        "",
        "- case_id: %s" % case_id,
        "- 修改前（底图 v00）：`before_figure_base.svg`",
        "- 修改后（最终版）：`figure_edited.svg`",
        "",
    ]
    for cl in change_log:
        ba_lines.append("- 第 %s 轮（base=%s）：target=%s，change=%s，protected_ok=%s"
                       % (cl["round"], cl["base_version"], cl["target"],
                          cl["change"], cl["protected_ok"]))
    open(os.path.join(output_dir, "before_after.md"), "w", encoding="utf-8").write("\n".join(ba_lines) + "\n")

    # change_log.md
    cl_lines = ["# 修改记录", "", "case_id: %s" % case_id, ""]
    for cl in change_log:
        cl_lines.append("## 第 %s 轮" % cl["round"])
        cl_lines.append("- base_version: %s" % cl["base_version"])
        cl_lines.append("- target: %s" % json.dumps(cl["target"], ensure_ascii=False))
        cl_lines.append("- change: %s" % cl["change"])
        cl_lines.append("- protected_ok: %s" % cl["protected_ok"])
        cl_lines.append("")
    open(os.path.join(output_dir, "change_log.md"), "w", encoding="utf-8").write("\n".join(cl_lines) + "\n")

    # result.json (best-effort; agent reviews against output_contract)
    fields, typemap = parse_output_contract(case.get("output_contract"))
    data = {
        "case_id": case_id,
        "status": "complete" if not manual_reasons else "partial",
        "modified_figure": "figure_edited.svg",
        "before": "before_figure_base.svg",
        "after": "figure_edited.svg",
        "before_after": "before_after.md",
        "comparison": "before_after.md",
        "change_log": change_log,
    }
    result = {"case_id": case_id, "status": data["status"]}
    for f in fields:
        result[f] = _map_field(f, typemap.get(f), data)
    if not result.get("case_id"):
        result["case_id"] = case_id

    # keep an honest note in the result when best-effort may need edits
    if manual_reasons:
        result["_driver_note"] = "automated driver hit manual fallbacks: " + "; ".join(manual_reasons)
    open(os.path.join(output_dir, "result.json"), "w", encoding="utf-8").write(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n")

    # driver summary for the agent
    summary = {"case_id": case_id, "rounds": len(rounds),
               "versions": sorted(vers.keys()),
               "manual_reasons": manual_reasons, "change_log": change_log,
               "output_contract_fields": fields}
    open(os.path.join(work_dir, case_id, "_driver_summary.json"), "w", encoding="utf-8").write(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if manual_reasons:
        print("DRIVER_PARTIAL: " + "; ".join(manual_reasons))
        return 3
    return 0


def re_match_ver(s):
    import re
    m = re.fullmatch(r"(v?\d+)", s.strip())
    if not m:
        return None
    n = int(re.sub(r"\D", "", m.group(1)))
    return "v%02d" % n


def _ver_label(path):
    base = os.path.basename(path)
    return base


def _prefer_base(cands):
    """Pick the most likely base figure: non-asset filename, then names
    containing base/fig/orig."""
    def score(p):
        b = os.path.basename(p).lower()
        s = 0
        if "asset" in b or "material" in b:
            s -= 100
        if "base" in b or "fig" in b or "orig" in b:
            s += 10
        return s
    return sorted(cands, key=score, reverse=True)[0]


def _asset_src_guess(asset_path):
    try:
        txt = open(asset_path, encoding="utf-8").read()
    except Exception:
        return None
    import re as _re
    m = _re.findall(r'\bid="([^"]+)"', txt)
    # skip the outer <svg>
    for i in m:
        if i.lower() != "svg":
            return i
    return m[0] if m else None


def _parse_color_text(txt):
    import re as _re
    m = _re.search(r'(fill|stroke|fill-opacity|stroke-width|d|points|cx|cy|r)\s*[:=]\s*([^\s,，;]+)', txt)
    if m:
        return m.group(1), m.group(2)
    return None


def _map_field(f, typ, data):
    fl = f.lower().replace("_", "").replace("-", "")

    def has(*keys):
        return any(k.lower().replace("_", "").replace("-", "") in fl for k in keys)

    if f == "case_id" or "caseid" in fl:
        return data["case_id"]
    if "status" in fl:
        return data["status"]
    if has("change_log", "changelog"):
        if typ == "array":
            return data["change_log"]
        return "change_log.md"
    if has("before_after", "comparison", "diff"):
        return "before_after.md"
    if has("before"):
        return "before_figure_base.svg"
    if has("modified_figure", "edited_figure", "figure", "image", "output", "result_figure", "after"):
        return "figure_edited.svg"
    # unknown field: leave None, agent fills in
    return None


def _all_except_target_ok(base_path, cur_path, target_ids, src_id):
    if svg_local_edit is None:
        return None, ["no svg_local_edit import"]
    base_txt = open(base_path, encoding="utf-8").read()
    cur_txt = open(cur_path, encoding="utf-8").read()
    base_nodes = svg_local_edit.pair(svg_local_edit.scan(base_txt))
    cur_nodes = svg_local_edit.pair(svg_local_edit.scan(cur_txt))
    base_spans = [s for s in (_span_of_id(base_nodes, i) for i in target_ids) if s]
    cur_ids = list(target_ids)
    if src_id:
        cur_ids.append(src_id)
    cur_spans = [s for s in (_span_of_id(cur_nodes, i) for i in cur_ids) if s]
    sm = difflib.SequenceMatcher(a=base_txt, b=cur_txt, autojunk=False)
    outside = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        b_ok = (i2 == i1) or any(i1 >= s and i2 <= e for s, e in base_spans)
        c_ok = (j2 == j1) or any(j1 >= s and j2 <= e for s, e in cur_spans)
        if not (b_ok and c_ok):
            outside.append((tag, i1, i2, j1, j2))
    return (len(outside) == 0), outside


if __name__ == "__main__":
    sys.exit(main())