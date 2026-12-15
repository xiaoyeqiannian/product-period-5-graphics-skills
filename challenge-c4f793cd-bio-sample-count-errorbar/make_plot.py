#!/usr/bin/env python3
"""
make_plot.py <raw.csv> <design.json> <output_dir> [overrides...]

Deterministic statistical plotting for "biological sample counting & error bars".

Pipeline (rules taken verbatim from the task statement):
  1. Read design.json (experiment design + declared rules) and raw.csv.
  2. Aggregate technical replicates to the independent-subject level FIRST:
       - linear scale : arithmetic mean of the raw replicates of each subject
       - log    scale : mean of log10(replicates)  (= geometric mean, in log units)
  3. Build subject x group matrix; in a paired design, drop any subject that is
     missing ANY condition (whole-row removal).
  4. n per group = number of independent subjects (never the technical-replicate
     count).  Compute the group center + error bar on the subject-level values
     (not on the raw replicates):
       - linear : center = arithmetic mean, error = SEM / SD / 95% CI (symmetric)
       - log    : center = geometric mean = 10^mean(log10), error computed in log
                  units then back-transformed (asymmetric x/divide interval)
  5. Render a superplot-style figure: one jittered dot per independent subject,
     a center mark + error bar per group, thin lines connecting each subject
     across groups when paired.  Y is displayed in original units (never truncated).
  6. Write figure.svg (vector), figure.png (600 dpi), caption.txt (English, exact
     numbers consistent with the figure), result.json (case_id + full stats).

The script is defensive: design.json column names / rule spellings are resolved
through a broad alias table with data-driven fallback, and every decision can be
overridden with explicit CLI flags so it stays deterministic even on unseen cases.
"""
import sys
import os
import re
import json
import csv
import math
import argparse
import datetime

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

try:
    from scipy import stats as _scipy_stats
except Exception:  # pragma: no cover - fall back to normal approx
    _scipy_stats = None


# ----------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------
def _norm(s):
    """Normalize a key for alias matching: lowercase, strip non-alphanumerics."""
    if s is None:
        return ""
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _read_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def _read_csv(path):
    """Read a CSV tolerating BOM, stray whitespace, commas/tabs/semicolons."""
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        head = f.read(4096)
    f.seek(0) if False else None
    # sniff delimiter
    delim = ","
    for cand in (",", "\t", ";"):
        if cand in head:
            delim = cand
            break
    df = pd.read_csv(path, sep=delim, engine="python", skipinitialspace=True)
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _flatten_design(design):
    """Flatten design.json into {norm_key: value} over top level + one nesting level,
    plus keep list/string values.  Values that are dicts are descended once."""
    out = {}
    if not isinstance(design, dict):
        return out
    for k, v in design.items():
        out[_norm(k)] = v
        if isinstance(v, dict):
            for k2, v2 in v.items():
                out[_norm(k2)] = v2
    return out


def _as_bool(v, default=False):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    return s in ("true", "1", "yes", "y", "paired", "on", "log", "linear")


def _unique_preserve(seq):
    seen = []
    for x in seq:
        if x not in seen:
            seen.append(x)
    return seen


# ----------------------------------------------------------------------------
# semantic resolution
# ----------------------------------------------------------------------------
VALUE_KEYS = ["value", "values", "measurement", "measure", "response", "y",
              "dependent", "dependentvariable", "intensity", "concentration",
              "expression", "count", "counts", "od", "absorbance", "fluorescence",
              "signal", "data", "outcome", "readout", "result", "valuecolumn",
              "量", "测量值", "观测值"]
GROUP_KEYS = ["group", "groups", "condition", "conditions", "treatment", "groupcolumn",
              "factor", "genotype", "strain", "dose", "timepoint", "time", "arm",
              "category", "组", "分组", "处理"]
SUBJECT_KEYS = ["subject", "subjectid", "sample", "sampleid", "individual",
                "individualid", "animal", "animalid", "mouse", "mouseid", "patient",
                "patientid", "donor", "donorid", "specimen", "specimenid", "bioid",
                "biologicalreplicate", "biologicalsample", "biologicalid", "id",
                "blockid", "subjectcolumn", "对象", "个体", "样本"]
REPLICATE_KEYS = ["replicate", "replicateid", "rep", "technicalreplicate",
                  "technicalrepeat", "techreplicate", "techrep", "repeat",
                  "repeatid", "measurementreplicate", "technicalids", "重复", "技术重复"]
PAIR_KEYS = ["pair", "pairid", "pairing", "paircolumn", "pairedid", "block", "blockid",
             "配对", "配对标识"]
PAIRED_KEYS = ["paired", "paireddesign", "ispaired", "ispaireddesign", "pairwisedesign",
               "配对设计", "配对", "matched", "matcheddesign"]
ERROR_KEYS = ["errorbar", "errorbars", "errorbartype", "errortype", "error",
              "errormeasure", "variability", "errortype", "errorbartype",
              "误差线", "误差线类型"]
SCALE_KEYS = ["scale", "logscale", "scaleaxis", "transform", "transformation",
              "口径", "处理口径", "刻度"]
ORDER_KEYS = ["grouporder", "order", "xorder", "categoryorder", "levels", "xorder",
              "grouporderlist", "组顺序", "顺序"]
XLABEL_KEYS = ["xlabel", "xaxislabel", "xlab", "xaxis", "横轴标签", "x轴标签"]
YLABEL_KEYS = ["ylabel", "yaxislabel", "ylab", "yaxis", "纵轴标签", "y轴标签"]
TITLE_KEYS = ["title", "figuretitle", "plottitle", "标题"]
CASEID_KEYS = ["caseid", "case", "id", "caseidentifier", "case_id", "case编号"]


def _lookup(flat, keys, as_column=True):
    """Return the value for the first matching alias key (already normalized)."""
    for k in keys:
        nk = _norm(k)
        if nk in flat:
            return flat[nk]
    return None


def _find_column(flat, csv_cols, keys):
    """Resolve a column name: (1) explicit design.json field whose value names a
    CSV column; (2) case-insensitive alias of a CSV column name itself."""
    val = _lookup(flat, keys)
    if val is not None:
        if isinstance(val, list):
            for v in val:
                v = str(v).strip()
                if v in csv_cols:
                    return v
        else:
            v = str(val).strip()
            if v in csv_cols:
                return v
    # fall back: find a CSV column whose normalized name matches an alias
    aliases = set(_norm(k) for k in keys)
    for c in csv_cols:
        if _norm(c) in aliases:
            return c
    return None


def _resolve(flat, df):
    csv_cols = list(df.columns)
    numeric = [c for c in csv_cols if pd.api.types.is_numeric_dtype(df[c])]

    value_col = _find_column(flat, csv_cols, VALUE_KEYS)
    group_col = _find_column(flat, csv_cols, GROUP_KEYS)
    subject_col = _find_column(flat, csv_cols, SUBJECT_KEYS)
    replicate_col = _find_column(flat, csv_cols, REPLICATE_KEYS)
    pair_col = _find_column(flat, csv_cols, PAIR_KEYS)

    # data-driven fallbacks (only when design.json did not name the column)
    if value_col is None and len(numeric) >= 1:
        # prefer a numeric column whose name is the least id-like
        value_col = numeric[-1]
    if group_col is None:
        # a low-cardinality non-numeric column that is not the value
        for c in csv_cols:
            if c in (value_col, subject_col, replicate_col):
                continue
            if c not in numeric and df[c].nunique() <= 12:
                group_col = c
                break
    if subject_col is None:
        for c in csv_cols:
            if c in (value_col, group_col, replicate_col, pair_col):
                continue
            if c not in numeric and df[c].nunique() > 1:
                subject_col = c
                break
    if replicate_col is None:
        # a column that repeats within each (group, subject) pair
        if group_col and subject_col:
            for c in csv_cols:
                if c in (value_col, group_col, subject_col, pair_col):
                    continue
                if c in numeric:
                    continue
                if df.groupby([group_col, subject_col])[c].nunique().max() > 1:
                    replicate_col = c
                    break

    # scalar settings
    paired = _as_bool(_lookup(flat, PAIRED_KEYS))
    scale_raw = _lookup(flat, SCALE_KEYS)
    scale = "log" if (scale_raw is not None and "log" in str(scale_raw).lower()) else "linear"

    err_raw = _lookup(flat, ERROR_KEYS)
    error_type = _norm_errortype(err_raw)

    order_raw = _lookup(flat, ORDER_KEYS)
    if isinstance(order_raw, list):
        group_order = [str(x).strip() for x in order_raw]
    elif order_raw is not None and str(order_raw).strip():
        group_order = [x.strip() for x in str(order_raw).replace(";", ",").split(",") if x.strip()]
    else:
        group_order = None

    xlabel = _lookup(flat, XLABEL_KEYS)
    ylabel = _lookup(flat, YLABEL_KEYS)
    title = _lookup(flat, TITLE_KEYS)
    case_id = _lookup(flat, CASEID_KEYS)

    return {
        "value_col": value_col,
        "group_col": group_col,
        "subject_col": subject_col,
        "replicate_col": replicate_col,
        "pair_col": pair_col,
        "paired": bool(paired),
        "scale": scale,
        "error_type": error_type,
        "group_order": group_order,
        "xlabel": (str(xlabel).strip() if xlabel is not None and not isinstance(xlabel, dict) else None),
        "ylabel": (str(ylabel).strip() if ylabel is not None and not isinstance(ylabel, dict) else None),
        "title": (str(title).strip() if title is not None and not isinstance(title, dict) else None),
        "case_id": (str(case_id).strip() if case_id is not None else None),
    }


def _norm_errortype(raw):
    if raw is None:
        return "sem"
    s = _norm(raw)
    if s in ("sd", "std", "stddev", "standarddeviation", "stdev", "标准差", "标准偏差"):
        return "sd"
    if "ci" == s or "ci" in s or "confidence" in s or "置信" in s:
        return "ci"
    if s in ("range", "minmax", "min", "max", "minmax", "极差", "范围"):
        return "range"
    # default (sem / standard error of mean)
    return "sem"


# ----------------------------------------------------------------------------
# aggregation + statistics
# ----------------------------------------------------------------------------
def _subject_values(df, cfg):
    """Aggregate technical replicates -> one value per (group, subject), on the
    working scale (raw for linear, log10 for log)."""
    value_col = cfg["value_col"]
    group_col = cfg["group_col"]
    subject_col = cfg["subject_col"]
    rep_col = cfg["replicate_col"]

    d = df[[c for c in (group_col, subject_col, rep_col, value_col) if c is not None]].copy()
    d = d.dropna(subset=[group_col, subject_col, value_col])
    v = pd.to_numeric(d[value_col], errors="coerce")
    d = d.assign(_v=v).dropna(subset=["_v"])

    work = np.log10(d["_v"]) if cfg["scale"] == "log" else d["_v"]
    d = d.assign(_w=work)

    keys = [group_col, subject_col]
    g = d.groupby(keys, dropna=False)["_w"].mean().reset_index()
    g.columns = [group_col, subject_col, "_w"]

    # back to original units for display of individual points
    g["_display"] = np.power(10.0, g["_w"]) if cfg["scale"] == "log" else g["_w"]
    return g


def _compute_stats(subj, cfg):
    """Return per-group stats; error and center are on the working scale, plus
    back-transformed display values."""
    group_col = cfg["group_col"]
    groups = cfg["group_order"] if cfg["group_order"] else sorted(subj[group_col].unique(), key=lambda x: (str(x) is None, str(x)))

    rows = []
    for gkey in groups:
        w = subj.loc[subj[group_col] == gkey, "_w"].astype(float).values
        n = int((~np.isnan(w)).sum())
        if n == 0:
            rows.append({"group": gkey, "n": 0, "center": np.nan, "lo": np.nan, "hi": np.nan, "err": np.nan})
            continue
        center = float(np.mean(w))
        if cfg["error_type"] == "sd":
            e = float(np.std(w, ddof=1)) if n > 1 else 0.0
        elif cfg["error_type"] == "ci":
            sem = float(np.std(w, ddof=1) / math.sqrt(n)) if n > 1 else 0.0
            tcrit = 1.96
            if _scipy_stats is not None and n > 1:
                tcrit = float(_scipy_stats.t.ppf(0.975, n - 1))
            e = sem * tcrit
        elif cfg["error_type"] == "range":
            e = (float(np.max(w)) - float(np.min(w))) / 2.0
        else:  # sem (default)
            e = float(np.std(w, ddof=1) / math.sqrt(n)) if n > 1 else 0.0
        rows.append({"group": gkey, "n": n, "center": center, "err": e,
                     "lo": center - e, "hi": center + e})
    return rows, groups


def _display_val(x, scale):
    return float(np.power(10.0, x)) if scale == "log" else float(x)


# ----------------------------------------------------------------------------
# plotting
# ----------------------------------------------------------------------------
def _plot(subj, rows, groups, cfg, outdir):
    group_col = cfg["group_col"]
    subject_col = cfg["subject_col"]
    scale = cfg["scale"]
    paired = cfg["paired"]

    n_groups = len(groups)
    xs = list(range(n_groups))
    xmap = {g: i for i, g in enumerate(groups)}

    fig, ax = plt.subplots(figsize=(max(3.2, 1.4 * n_groups + 1.2), 4.0))

    # --- paired connecting lines first (under dots) ---
    if paired and n_groups >= 2:
        # subject -> {group: display value} matrix (only complete subjects remain)
        piv = subj.pivot_table(index=subject_col, columns=group_col, values="_display", aggfunc="mean")
        for _, r in piv.iterrows():
            pts = []
            for g in groups:
                if g in piv.columns and pd.notna(r[g]):
                    pts.append((xmap[g], float(r[g])))
            if len(pts) >= 2:
                xs_l = [p[0] for p in pts]
                ys_l = [p[1] for p in pts]
                ax.plot(xs_l, ys_l, color="#999999", linewidth=0.7, alpha=0.55, zorder=1)

    # --- jittered subject dots ---
    rng = np.random.RandomState(20261202)  # deterministic jitter
    for g in groups:
        dv = subj.loc[subj[group_col] == g, "_display"].astype(float).values
        xpos = xmap[g]
        jit = rng.uniform(-0.16, 0.16, size=len(dv)) if len(dv) else np.array([])
        ax.scatter(xpos + jit, dv, s=26, edgecolors="#333333", linewidths=0.6,
                   facecolors="#4C78A8", alpha=0.85, zorder=2)

    # --- center + error bar ---
    centers = []
    err_lo = []
    err_hi = []
    for r in rows:
        c = _display_val(r["center"], scale)
        centers.append(c)
        if scale == "log" and r["err"] is not None and r["n"] >= 1:
            lo = c - _display_val(r["lo"], scale)      # center - 10^(center-e)
            hi = _display_val(r["hi"], scale) - c      # 10^(center+e) - center
        else:
            e = r["err"] if r["err"] is not None else 0.0
            lo = hi = e
        err_lo.append(max(lo, 0.0) if not np.isnan(lo) else 0.0)
        err_hi.append(max(hi, 0.0) if not np.isnan(hi) else 0.0)
    ax.errorbar(xs, centers, yerr=[err_lo, err_hi], fmt="none", ecolor="#B03060",
                elinewidth=1.6, capsize=4, capthick=1.6, zorder=4)
    ax.scatter(xs, centers, s=52, marker="D", color="#B03060", edgecolors="#7A1F3F",
               linewidths=0.8, zorder=5)

    # --- axes / labels ---
    tick_labels = [str(g) for g in groups]
    ax.set_xticks(xs)
    ax.set_xticklabels(tick_labels)
    xlabel = cfg["xlabel"] or group_col
    ylabel = cfg["ylabel"] or cfg["value_col"] or "value"
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    if cfg["title"]:
        ax.set_title(cfg["title"])

    # --- y limits: include every point and every error bar with margin, no clip ---
    all_vals = [float(v) for v in subj["_display"].astype(float) if not np.isnan(v)]
    for r in rows:
        for v in (_display_val(r["center"], scale), _display_val(r["lo"], scale), _display_val(r["hi"], scale)):
            if v is not None and not np.isnan(v):
                all_vals.append(float(v))
    if all_vals:
        lo_v = min(all_vals)
        hi_v = max(all_vals)
        span = hi_v - lo_v if hi_v > lo_v else max(abs(hi_v) * 0.1, 0.5)
        pad = 0.12 * span
        ax.set_ylim(lo_v - pad, hi_v + pad)
    else:
        ax.set_ylim(-0.5, 1.5)

    ax.set_xlim(-0.6, n_groups - 0.4)
    ax.grid(axis="y", linestyle=":", linewidth=0.5, alpha=0.6)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "figure.svg"))
    fig.savefig(os.path.join(outdir, "figure.png"), dpi=600)
    plt.close(fig)
    return centers, err_lo, err_hi


# ----------------------------------------------------------------------------
# caption + result.json
# ----------------------------------------------------------------------------
def _fmt(v):
    if v is None or (isinstance(v, float) and (np.isnan(v))):
        return "NA"
    return ("%g" % float(v))


def _build_caption(rows, groups, cfg):
    err_label = {"sem": "SEM", "sd": "SD", "ci": "95% CI", "range": "range"}[cfg["error_type"]]
    center_label = "geometric mean" if cfg["scale"] == "log" else "mean"
    scale_label = "log10" if cfg["scale"] == "log" else "linear"

    lines = []
    if cfg["title"]:
        lines.append("Figure. %s." % cfg["title"])
    else:
        lines.append("Figure. Biological sample counts and error bars.")
    if cfg["paired"]:
        lines.append(
            "Paired design: each dot is one independent biological sample and thin lines "
            "connect the same sample across conditions; samples missing data in any "
            "condition were excluded from all conditions."
        )
    else:
        lines.append(
            "Each dot represents one independent biological sample; technical replicates "
            "were first aggregated to the sample level before statistics."
        )
    lines.append(
        "Bars show the %s +/- %s of independent samples (%s scale%s)."
        % (center_label, err_label, scale_label,
           "; values analyzed on log10 and back-transformed to original units" if cfg["scale"] == "log" else "")
    )
    parts = []
    for r in rows:
        g = str(r["group"])
        c = _display_val(r["center"], cfg["scale"])
        parts.append("n=%d (%s)" % (r["n"], g))
    lines.append("Sample sizes: " + "; ".join(parts) + ".")
    cparts = []
    for r in rows:
        g = str(r["group"])
        c = _display_val(r["center"], cfg["scale"])
        cparts.append("%s=%s" % (g, _fmt(c)))
    lines.append("Center values (%s): %s." % (center_label, ", ".join(cparts)))
    return "\n".join(lines) + "\n"


def _build_result(cfg, rows, groups, case_id, produced):
    scale = cfg["scale"]
    # all *_per_group values are reported and drawn in DISPLAY (original) units,
    # except error_per_group which stays on the working scale (where the rule was
    # applied): for log scale that is log10 units; error_low/high give the exact
    # asymmetric interval actually drawn, also in original units.
    res = {
        "case_id": case_id,
        "status": "complete",
        "center_type": "geometric_mean" if scale == "log" else "arithmetic_mean",
        "scale": scale,
        "error_bar_type": cfg["error_type"],
        "paired": cfg["paired"],
        "groups": [str(g) for g in groups],
        "n_per_group": {str(g): r["n"] for g, r in zip(groups, rows)},
        "mean_per_group": {str(g): round(_display_val(r["center"], scale), 9) for g, r in zip(groups, rows)},
        "error_per_group": {str(g): round(r["err"], 9) for g, r in zip(groups, rows)},
        "error_low_per_group": {str(g): round(_display_val(r["lo"], scale), 9) for g, r in zip(groups, rows)},
        "error_high_per_group": {str(g): round(_display_val(r["hi"], scale), 9) for g, r in zip(groups, rows)},
        "value_column": cfg["value_col"],
        "group_column": cfg["group_col"],
        "subject_column": cfg["subject_col"],
        "replicate_column": cfg["replicate_col"],
        "output_files": {
            "figure_svg": "figure.svg",
            "figure_png": "figure.png",
            "caption": "caption.txt",
        },
        "produced_files": produced,
    }
    return res


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def main(argv):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("raw_csv")
    ap.add_argument("design_json")
    ap.add_argument("output_dir")
    # explicit overrides (used when design.json uses entirely unknown key names)
    ap.add_argument("--value-col", "--value-column", dest="value_col")
    ap.add_argument("--group-col", "--group-column", dest="group_col")
    ap.add_argument("--subject-col", "--subject-column", dest="subject_col")
    ap.add_argument("--replicate-col", "--replicate-column", dest="replicate_col")
    ap.add_argument("--pair-col", "--pair-column", dest="pair_col")
    ap.add_argument("--paired", dest="paired", action="store_true", default=None)
    ap.add_argument("--unpaired", dest="paired", action="store_false")
    ap.add_argument("--scale", dest="scale", choices=["linear", "log"])
    ap.add_argument("--error-type", dest="error_type", choices=["sem", "sd", "ci", "range"])
    ap.add_argument("--group-order", dest="group_order")
    ap.add_argument("--xlabel", dest="xlabel")
    ap.add_argument("--ylabel", dest="ylabel")
    ap.add_argument("--title", dest="title")
    ap.add_argument("--case-id", "--case_id", dest="case_id")
    args = ap.parse_args(argv)

    os.makedirs(args.output_dir, exist_ok=True)

    design = _read_json(args.design_json)
    df = _read_csv(args.raw_csv)

    flat = _flatten_design(design)
    # prefer a top-level case.json in the input directory when present
    design_dir = os.path.dirname(os.path.abspath(args.design_json))
    case_id = args.case_id
    output_contract = {}
    for cfile in ("case.json", "case_id.json"):
        cpath = os.path.join(design_dir, cfile)
        if os.path.exists(cpath):
            try:
                cj = _read_json(cpath)
            except Exception:
                cj = {}
            if case_id is None:
                case_id = cj.get("case_id") or cj.get("caseId") or cj.get("id")
            oc = cj.get("output_contract") or cj.get("outputContract")
            if isinstance(oc, dict):
                output_contract = oc
            break

    cfg = _resolve(flat, df)
    if case_id is None:
        case_id = cfg["case_id"]
    # apply overrides
    for attr in ("value_col", "group_col", "subject_col", "replicate_col", "pair_col",
                 "xlabel", "ylabel", "title", "case_id"):
        v = getattr(args, attr, None)
        if v is not None:
            cfg[attr] = v
    if getattr(args, "paired", None) is not None:
        cfg["paired"] = args.paired
    for attr in ("scale", "error_type"):
        v = getattr(args, attr, None)
        if v is not None:
            cfg[attr] = v
    if args.group_order:
        cfg["group_order"] = [x.strip() for x in args.group_order.split(",") if x.strip()]

    # basic validation
    missing = [k for k in ("value_col", "group_col", "subject_col") if not cfg.get(k)]
    if missing:
        print("ERROR: cannot resolve columns: %s. CSV columns=%s"
              % (", ".join(missing), list(df.columns)))
        print(json.dumps({"status": "partial", "error": "unresolved_columns",
                          "missing": missing, "csv_columns": list(df.columns)}))
        sys.exit(2)

    subj = _subject_values(df, cfg)

    # paired: drop subjects missing any condition (whole-subject removal)
    if cfg["paired"]:
        piv = subj.pivot_table(index=cfg["subject_col"], columns=cfg["group_col"],
                               values="_w", aggfunc="mean")
        complete = piv.dropna(how="any").index
        subj = subj[subj[cfg["subject_col"]].isin(complete)].copy()
        if len(complete) == 0:
            print("WARNING: paired design, no subject present in all conditions after filtering.")

    rows, groups = _compute_stats(subj, cfg)
    if cfg["group_order"]:
        groups = [g for g in cfg["group_order"] if g in groups] + [g for g in groups if g not in cfg["group_order"]]
        rows.sort(key=lambda r: groups.index(r["group"]))

    centers, err_lo, err_hi = _plot(subj, rows, groups, cfg, args.output_dir)

    caption = _build_caption(rows, groups, cfg)
    with open(os.path.join(args.output_dir, "caption.txt"), "w", encoding="utf-8") as f:
        f.write(caption)

    produced = sorted([n for n in ("figure.svg", "figure.png", "caption.txt", "result.json")
                       if os.path.exists(os.path.join(args.output_dir, n))])
    if case_id is None:
        case_id = "case-" + datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    res = _build_result(cfg, rows, groups, case_id, produced)

    # honor output_contract fields when present: fill recognizable ones from stats
    if output_contract:
        contract_filled = {}
        for field, ftype in output_contract.items():
            fname = str(field)
            lf = fname.lower()
            val = None
            if "n" == lf or "n_per_group" in lf or "samplesize" in lf or "samplecount" in lf:
                val = [r["n"] for r in rows]
            elif "mean" in lf or "center" in lf:
                val = [round(_display_val(r["center"], cfg["scale"]), 9) for r in rows]
            elif "error" in lf or "sem" in lf or "sd" in lf or "ci" in lf:
                val = [round(r["err"], 9) for r in rows]
            elif "caption" in lf:
                val = caption.strip()
            elif "figure" in lf and "svg" in lf:
                val = "figure.svg"
            elif "figure" in lf and ("png" in lf or "bitmap" in lf):
                val = "figure.png"
            elif "group" in lf:
                val = [str(g) for g in groups]
            if val is not None:
                # coerce to declared type when it says array/number/string
                if isinstance(ftype, str) and ftype in ("string",) and isinstance(val, list) and len(val) == 1:
                    val = val[0]
                if isinstance(ftype, str) and ftype in ("string",) and not isinstance(val, str) and isinstance(val, list):
                    val = json.dumps(val)
                contract_filled[fname] = val
        res["output_contract"] = contract_filled

    with open(os.path.join(args.output_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)

    # human-readable summary to stdout (the agent should verify this)
    print("make_plot.py OK")
    print("  case_id         :", case_id)
    print("  scale           :", cfg["scale"], " center_type:", res["center_type"])
    print("  error_type      :", cfg["error_type"], " paired:", cfg["paired"])
    print("  columns         : value=%s group=%s subject=%s replicate=%s pair=%s"
          % (cfg["value_col"], cfg["group_col"], cfg["subject_col"], cfg["replicate_col"], cfg["pair_col"]))
    for r in rows:
        c = _display_val(r["center"], cfg["scale"])
        print("  group=%s n=%d center=%s err=%s (low/high display: %s / %s)"
              % (r["group"], r["n"], _fmt(c), _fmt(r["err"]),
                 _fmt(_display_val(r["lo"], cfg["scale"])), _fmt(_display_val(r["hi"], cfg["scale"]))))
    print("  outputs:", ", ".join(produced))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))