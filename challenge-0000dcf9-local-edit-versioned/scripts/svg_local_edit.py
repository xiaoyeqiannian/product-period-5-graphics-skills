#!/usr/bin/env python3
"""
svg_local_edit.py — byte-exact local editing of SVG figures (stdlib only).

Goal: modify ONLY a specified object/region inside an SVG while leaving every
other byte of the file identical. This implements "局部修改 + 保护范围".

Subcommands:
  locate   FILE --id ID... [--attr K=V...]               dump matched element spans/attrs
  edit     FILE --id ID... --set K=V... [-o OUT]         rewrite attrs on the opening tag only
  replace  FILE --id ID... --with ASSET.svg --src-id S   replace subtree with S's subtree from ASSET
  verify   FILE BASE --target ID... --protect ID...      assert protect spans identical & targets changed
  render   FILE [-o OUT.png]                             best-effort PNG preview via cairosvg

Scanner handles <tag ...>, self-closing <tag/>, comments, CDATA, PI, doctype,
and quoted attribute values. Document is edited as text, so untouched bytes are
preserved exactly (no re-serialization of the whole tree).
"""

import argparse
import json
import re
import sys

TOKEN_RE = re.compile(
    r"<!--.*?-->|<\?.*?\?>|<!\[CDATA\[.*?\]\]>|<![^>]*>|"
    r"<(/?)([A-Za-z_][A-Za-z0-9_.:-]*)((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>",
    re.S,
)
ATTR_RE = re.compile(
    r'([A-Za-z_][A-Za-z0-9_.:-]*)\s*=\s*("([^"]*)"|\'([^\']*)\')'
)


def scan(text):
    """Return list of node dicts with byte offsets, in document order."""
    nodes = []
    for m in TOKEN_RE.finditer(text):
        token = m.group(0)
        if token.startswith("<!--") or token.startswith("<?") or token.startswith("<!"):
            continue
        tag = m.group(2)
        attrs = {}
        for am in ATTR_RE.finditer(m.group(3) or ""):
            attrs[am.group(1)] = am.group(3) if am.group(3) is not None else am.group(4)
        nodes.append({
            "start": m.start(), "end": m.end(),
            "is_close": bool(m.group(1)),
            "tag": tag, "attrs": attrs,
            "self_closing": bool(m.group(4)) and not m.group(1),
        })
    return nodes


def pair(nodes):
    """Assign each open node a '_close_end' offset via a single stack pass."""
    stack = []
    for n in nodes:
        if n["is_close"]:
            if stack:
                opener = stack.pop()
                opener["_close_end"] = n["end"]
            continue
        if n["self_closing"]:
            n["_close_end"] = n["end"]
            continue
        stack.append(n)
    return nodes


def element_span(n):
    return n["start"], n.get("_close_end", n["end"])


def matches(n, ids, attr_sel):
    """True if open node n is selected by ids or attr selectors."""
    if not ids and not attr_sel:
        return False
    if ids:
        for key in ("id", "data-label", "inkscape:label", "label", "name"):
            if n["attrs"].get(key) in ids:
                return True
    for k, v in attr_sel:
        if n["attrs"].get(k) == v:
            return True
    return False


def find_elements(nodes, ids, attr_sel):
    return [n for n in nodes if (not n["is_close"]) and matches(n, ids, attr_sel)]


def locate(args):
    text = open(args.file, encoding="utf-8").read()
    attr_sel = [(k, v) for av in (args.attr or []) for k, v in [av.split("=", 1)]]
    found = find_elements(pair(scan(text)), args.id or [], attr_sel)
    for n in found:
        s, e = element_span(n)
        print(json.dumps({"tag": n["tag"], "attrs": n["attrs"],
                          "start": s, "end": e}, ensure_ascii=False))
    return 0 if found else 2


def edit(args):
    text = open(args.file, encoding="utf-8").read()
    attr_sel = [(k, v) for av in (args.attr or []) for k, v in [av.split("=", 1)]]
    found = find_elements(pair(scan(text)), args.id or [], attr_sel)
    if not found:
        print(json.dumps({"ok": False, "error": "no element matched"}))
        return 2
    # apply in reverse document order so earlier offsets stay valid
    edits = []
    out = text
    for node in sorted(found, key=lambda x: -x["start"]):
        s, e = node["start"], node["end"]  # opening tag only
        tag_text = out[s:e]
        new_tag = tag_text
        for kv in args.set or []:
            if "=" not in kv:
                continue
            k, v = kv.split("=", 1)
            am = re.search(r'(\b' + re.escape(k) + r'\s*=\s*)("[^"]*"|\'[^\']*\')', new_tag)
            if am:
                q = am.group(2)[0]
                new_tag = new_tag[:am.start()] + am.group(1) + q + v + q + new_tag[am.end():]
                edits.append({"id": node["attrs"].get("id"), "attr": k,
                              "before": am.group(2)[1:-1], "after": v})
            else:
                ins = ' %s="%s"' % (k, v)
                if new_tag.rstrip().endswith("/>"):
                    cut = new_tag.rstrip().rfind("/>")
                    new_tag = new_tag[:cut] + ins + " " + new_tag[cut:]
                else:
                    cut = new_tag.rfind(">")
                    new_tag = new_tag[:cut] + ins + new_tag[cut:]
                edits.append({"id": node["attrs"].get("id"), "attr": k,
                              "before": None, "after": v})
        out = out[:s] + new_tag + out[e:]
    target = args.output or args.file
    open(target, "w", encoding="utf-8").write(out)
    print(json.dumps({"ok": True, "output": target, "edits": edits}, ensure_ascii=False))
    return 0


def find_close(nodes, opener):
    """End offset of opener's closing tag (already paired by pair())."""
    return opener.get("_close_end", opener["end"])


def _center_from_attrs(attrs):
    """Best-effort local center (cx, cy) from explicit geometry attributes.
    Returns None for elements without an explicit position (path/polygon/group)."""
    def num(*keys):
        for k in keys:
            v = attrs.get(k)
            if v is not None:
                try:
                    return float(str(v).split()[0])
                except Exception:
                    return None
        return None
    cx, cy = num("cx"), num("cy")
    if cx is not None and cy is not None:
        return cx, cy
    x, y = num("x"), num("y")
    if x is not None and y is not None:
        w, h = num("width"), num("height")
        return x + (w or 0.0) / 2.0, y + (h or 0.0) / 2.0
    x1, y1, x2, y2 = num("x1"), num("y1"), num("x2"), num("y2")
    if x1 is not None and y1 is not None and x2 is not None and y2 is not None:
        return (x1 + x2) / 2.0, (y1 + y2) / 2.0
    return None


def _subtree_center(node, all_nodes):
    """Local center of node's own attrs, else of its first positioned descendant."""
    c = _center_from_attrs(node["attrs"])
    if c is not None:
        return c
    s, e = element_span(node)
    for n in all_nodes:
        if n is node or n["is_close"]:
            continue
        if n["start"] >= s and n.get("_close_end", n["end"]) <= e:
            c = _center_from_attrs(n["attrs"])
            if c is not None:
                return c
    return None


def replace(args):
    text = open(args.file, encoding="utf-8").read()
    asset = open(args.with_file, encoding="utf-8").read()
    nodes = pair(scan(text))
    found = find_elements(nodes, args.id or [], [])
    if not found:
        print(json.dumps({"ok": False, "error": "no element matched"}))
        return 2
    asset_nodes = pair(scan(asset))
    src = None
    if args.src_id:
        sm = find_elements(asset_nodes, [args.src_id], [])
        src = sm[0] if sm else None
    else:
        for n in asset_nodes:
            if not n["is_close"] and n["tag"] == "svg":
                src = n
                break
    if src is None:
        print(json.dumps({"ok": False, "error": "no source subtree in asset"}))
        return 2
    astart, aend = element_span(src)
    replacement = asset[astart:aend]
    out = text
    applied = 0
    positioned = 0
    for node in sorted(found, key=lambda x: -x["start"]):
        s, e = element_span(node)
        seg = replacement
        tc = _subtree_center(node, nodes)
        sc = _subtree_center(src, asset_nodes)
        if tc is not None and sc is not None:
            dx, dy = tc[0] - sc[0], tc[1] - sc[1]
            if abs(dx) > 0.5 or abs(dy) > 0.5:
                seg = '<g transform="translate(%.5g,%.5g)">%s</g>' % (dx, dy, replacement)
                positioned += 1
        out = out[:s] + seg + out[e:]
        applied += 1
    target = args.output or args.file
    open(target, "w", encoding="utf-8").write(out)
    print(json.dumps({"ok": True, "output": target, "replaced": applied,
                      "positioned": positioned,
                      "replacement_bytes": len(replacement)}, ensure_ascii=False))
    return 0


def _span_of_id(nodes, iid):
    for n in nodes:
        if n["is_close"]:
            continue
        if n["attrs"].get("id") == iid or n["attrs"].get("data-label") == iid \
           or n["attrs"].get("inkscape:label") == iid:
            return element_span(n)
    return None


def verify(args):
    base = open(args.base, encoding="utf-8").read()
    cur = open(args.file, encoding="utf-8").read()
    base_nodes = pair(scan(base))
    cur_nodes = pair(scan(cur))
    problems, p_ok, p_bad, t_chg, t_unch = [], 0, 0, 0, 0
    for pid in args.protect or []:
        bs, cs = _span_of_id(base_nodes, pid), _span_of_id(cur_nodes, pid)
        if bs is None or cs is None:
            p_bad += 1
            problems.append("protect %s missing" % pid)
        elif base[bs[0]:bs[1]] == cur[cs[0]:cs[1]]:
            p_ok += 1
        else:
            p_bad += 1
            problems.append("protect %s changed" % pid)
    for tid in args.target or []:
        bs, cs = _span_of_id(base_nodes, tid), _span_of_id(cur_nodes, tid)
        if bs is None or cs is None:
            t_unch += 1
            problems.append("target %s missing" % tid)
        elif base[bs[0]:bs[1]] == cur[cs[0]:cs[1]]:
            t_unch += 1
            problems.append("target %s NOT changed" % tid)
        else:
            t_chg += 1
    summary = {"ok": not problems, "protected_ok": p_ok, "protected_bad": p_bad,
               "target_changed": t_chg, "target_unchanged": t_unch,
               "problems": problems}
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["ok"] else 1


def render(args):
    try:
        import cairosvg  # noqa: F401
    except Exception:
        print(json.dumps({"ok": False, "skipped": "cairosvg not installed"}))
        return 3
    out = args.output or (args.file.rsplit(".", 1)[0] + ".png")
    try:
        cairosvg.svg2png(url=args.file, write_to=out)
    except Exception as ex:
        print(json.dumps({"ok": False, "error": str(ex)}))
        return 1
    print(json.dumps({"ok": True, "output": out}))
    return 0


def main():
    p = argparse.ArgumentParser(description="byte-exact local SVG edit")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("locate"); sp.add_argument("file")
    sp.add_argument("--id", action="append"); sp.add_argument("--attr", action="append")

    sp = sub.add_parser("edit"); sp.add_argument("file")
    sp.add_argument("--id", action="append"); sp.add_argument("--set", action="append")
    sp.add_argument("--attr", action="append"); sp.add_argument("-o", "--output")

    sp = sub.add_parser("replace"); sp.add_argument("file")
    sp.add_argument("--id", action="append")
    sp.add_argument("--with", dest="with_file", required=True)
    sp.add_argument("--src-id"); sp.add_argument("-o", "--output")

    sp = sub.add_parser("verify"); sp.add_argument("file"); sp.add_argument("base")
    sp.add_argument("--target", action="append"); sp.add_argument("--protect", action="append")

    sp = sub.add_parser("render"); sp.add_argument("file"); sp.add_argument("-o", "--output")

    args = p.parse_args()
    fn = {"locate": locate, "edit": edit, "replace": replace,
          "verify": verify, "render": render}[args.cmd]
    sys.exit(fn(args))


if __name__ == "__main__":
    main()