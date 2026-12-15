#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
digitize.py <image> <meta.json> <output_dir>

Recover series data from a 2D scientific curve image (PNG/JPG line plot or bar
chart), guided by a meta.json that gives axis calibration + series metadata, and
redraw the result as an editable vector figure (figure.svg).

Outputs written into <output_dir> (UTF-8):
  data.csv    recovered table, header fixed as `series,x,y`
  figure.svg  editable redraw: real <text> labels + real vector primitives
  result.json structured result (case_id + status + calibration + coverage)

Dependencies: Python 3 stdlib + Pillow + numpy (present in the runtime
scientific-python environment; no matplotlib/cairosvg needed).

The required CLI is exactly the 3 positional args above. Optional flags exist
for the orchestrating agent to steer a non-standard meta.json:
  --meta-canonical FILE   use an already-normalized meta instead of auto-parsing
  --box "x0,y0,x1,y1"     override the auto-detected plot box (pixel, y0=top)
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys

import numpy as np
from PIL import Image

# --------------------------------------------------------------------------
# meta.json parsing (defensive: many common field aliases are accepted)
# --------------------------------------------------------------------------

_NAMED = {
    "red": (255, 0, 0), "blue": (0, 0, 255), "green": (0, 128, 0),
    "black": (0, 0, 0), "white": (255, 255, 255), "orange": (255, 165, 0),
    "purple": (128, 0, 128), "brown": (165, 42, 42), "pink": (255, 192, 203),
    "gray": (128, 128, 128), "grey": (128, 128, 128), "cyan": (0, 255, 255),
    "magenta": (255, 0, 255), "yellow": (255, 255, 0), "lime": (0, 255, 0),
    "navy": (0, 0, 128), "teal": (0, 128, 128), "olive": (128, 128, 0),
    "maroon": (128, 0, 0),
}


def _find(d, aliases):
    """Return d[key] for the first alias present (exact then case-insensitive)."""
    if not isinstance(d, dict):
        return None
    for a in aliases:
        if a in d:
            return d[a]
    low = {str(k).lower(): v for k, v in d.items()}
    for a in aliases:
        if str(a).lower() in low:
            return low[str(a).lower()]
    return None


def parse_color(c):
    if c is None:
        return None
    if isinstance(c, (list, tuple)):
        vals = [int(v) for v in c[:3]]
        if len(vals) == 3 and all(0 <= v <= 255 for v in vals):
            return tuple(vals)
    s = str(c).strip().lower()
    if s.startswith("#"):
        s = s[1:]
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) == 6:
            try:
                return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                return None
    if s.startswith("rgb"):
        import re
        nums = [int(float(n)) for n in re.findall(r"\d+\.?\d*", s)]
        if len(nums) >= 3:
            return tuple(min(255, n) for n in nums[:3])
    if s in _NAMED:
        return _NAMED[s]
    return None


def _as_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _parse_ticks(t):
    if t is None:
        return None
    if isinstance(t, dict):
        vals = _find(t, ["values", "value", "ticks", "labels", "label"])
        if isinstance(vals, (list, tuple)):
            return _parse_ticks(vals)
        return None
    if isinstance(t, (list, tuple)):
        out = []
        for it in t:
            if isinstance(it, dict):
                out.append(it)
            elif isinstance(it, bool):
                continue
            else:
                f = _as_float(it)
                out.append(f if f is not None else it)
        return out
    return None


def _parse_axis(a, default_label):
    a = a if isinstance(a, dict) else {}
    res = {"label": _find(a, ["label", "name", "title", "axis_name", "axisName",
                              "ylabel", "xlabel", "unit", "legend", "caption"])}
    atype = str(_find(a, ["type", "scale", "axis_type", "scale_type", "kind",
                          "y_type", "x_type"]) or "linear").lower()
    if "log" in atype:
        res["type"] = "log"
    elif "ratio" in atype or "height" in atype or "proport" in atype or "normaliz" in atype or "frac" in atype:
        res["type"] = "ratio"
    else:
        res["type"] = "linear"

    lo = _as_float(_find(a, ["min", "min_value", "minValue", "lower", "lo",
                             "start", "xmin", "ymin", "vmin"]))
    hi = _as_float(_find(a, ["max", "max_value", "maxValue", "upper", "hi",
                             "end", "xmax", "ymax", "vmax"]))
    lim = _find(a, ["limit", "limits", "range", "domain", "extent", "bounds"])
    if isinstance(lim, (list, tuple)) and len(lim) >= 2 and lo is None and hi is None:
        lo, hi = _as_float(lim[0]), _as_float(lim[1])
    res["min"], res["max"] = lo, hi

    ticks = _find(a, ["ticks", "tick_values", "tick_marks", "ticks_values",
                      "ticklabels", "tick_labels", "tick_positions", "tick",
                      "tickvalue", "values", "breaks", "major_ticks"])
    res["ticks"] = _parse_ticks(ticks)

    if res["min"] is None or res["max"] is None:
        tk = res["ticks"]
        if isinstance(tk, list):
            nums = [t for t in tk if isinstance(t, (int, float))]
            if len(nums) >= 2:
                res["min"], res["max"] = min(nums), max(nums)
    return res


def _parse_series(s):
    name = _find(s, ["name", "label", "id", "series_name", "series", "title",
                     "key", "legend", "legend_label", "group"])
    color = parse_color(_find(s, ["color", "colour", "stroke", "hex",
                                  "line_color", "linecolor", "color_hex",
                                  "marker_color", "fill", "edgecolor"]))
    stype = str(_find(s, ["type", "style", "chart", "kind", "plot_type",
                          "series_type", "geom", "marker"]) or "line").lower()
    if "bar" in stype or "column" in stype or "hist" in stype:
        stype = "bar"
    elif "scatter" in stype or "point" in stype or "dot" in stype:
        stype = "point"
    else:
        stype = "line"
    return {"name": str(name) if name is not None else None,
            "color": color, "type": stype}


def canonicalize_meta(meta):
    if not isinstance(meta, dict):
        raise ValueError("meta.json is not a JSON object")

    c = {"case_id": _find(meta, ["case_id", "case", "id", "caseId", "task_id"])}
    c["title"] = _find(meta, ["title", "figure_title", "plot_title", "name"])

    ct = str(_find(meta, ["chart_type", "plot_type", "chart", "kind",
                          "graph_type", "figure_type"]) or "").lower()
    if "bar" in ct or "column" in ct or "hist" in ct:
        c["chart_type"] = "bar"
    elif "line" in ct or "fold" in ct or "curve" in ct:
        c["chart_type"] = "line"
    else:
        c["chart_type"] = "auto"

    xa = _find(meta, ["x_axis", "xaxis", "xAxis", "x_axes", "x_axis_info"])
    ya = _find(meta, ["y_axis", "yaxis", "yAxis", "y_axes", "y_axis_info"])
    if not isinstance(xa, dict):
        xa = _find(meta, ["x"])
    if not isinstance(ya, dict):
        ya = _find(meta, ["y"])
    axes = _find(meta, ["axes", "axis"])
    if isinstance(axes, dict):
        if not isinstance(xa, dict):
            xa = _find(axes, ["x", "x_axis", "xaxis", "horizontal", "xAxis"])
        if not isinstance(ya, dict):
            ya = _find(axes, ["y", "y_axis", "yaxis", "vertical", "yAxis"])
    elif isinstance(axes, list) and len(axes) >= 2:
        if not isinstance(xa, dict):
            xa = axes[0]
        if not isinstance(ya, dict):
            ya = axes[1]

    c["x_axis"] = _parse_axis(xa, "x")
    c["y_axis"] = _parse_axis(ya, "y")

    ser = _find(meta, ["series", "datasets", "lines", "curves", "bars",
                       "data_series", "dataSeries", "plot_series", "traces",
                       "groups", "categories"])
    if not isinstance(ser, list):
        ser2 = _find(meta, ["series", "datasets", "lines", "curves"])
        if isinstance(ser2, dict):
            ser = []
            for k, v in ser2.items():
                d = dict(v) if isinstance(v, dict) else {}
                d.setdefault("name", k)
                ser.append(d)
        else:
            ser = []
    c["series"] = [_parse_series(s) for s in ser if isinstance(s, dict)]
    for i, s in enumerate(c["series"]):
        if s["name"] in (None, "", "None"):
            s["name"] = "series_%d" % (i + 1)

    c["output_contract"] = _find(meta, ["output_contract", "outputContract",
                                        "outputs", "contract", "result_fields"])

    if c["chart_type"] == "auto":
        types = {s["type"] for s in c["series"]}
        c["chart_type"] = "bar" if ("bar" in types and "line" not in types) else "line"
    return c


# --------------------------------------------------------------------------
# plot box detection
# --------------------------------------------------------------------------

def detect_plot_box(rgb, canonical):
    """Find the axis box (x0,y0,x1,y1) via the dark axis spines."""
    H, W, _ = rgb.shape
    mx = rgb.max(axis=2).astype(np.int32)
    mn = rgb.min(axis=2).astype(np.int32)
    sat = mx - mn
    colored = (sat > 40) & (mx > 60) & (mx < 250)
    near_black = mx < 60

    col_count = near_black.sum(axis=0).astype(np.int32)
    row_count = near_black.sum(axis=1).astype(np.int32)

    if colored.any():
        ys, xs = np.nonzero(colored)
        ex0, ex1 = int(xs.min()), int(xs.max())
        ey0, ey1 = int(ys.min()), int(ys.max())
    else:
        ex0, ex1 = 0, W - 1
        ey0, ey1 = 0, H - 1

    v_thresh = max(6, int(0.30 * (ey1 - ey0 + 1)))
    vcols = [i for i in range(W) if col_count[i] >= v_thresh]
    h_thresh = max(6, int(0.30 * (ex1 - ex0 + 1)))
    hrows = [i for i in range(H) if row_count[i] >= h_thresh]

    if vcols and hrows:
        x0, x1 = min(vcols), max(vcols)
        y0, y1 = min(hrows), max(hrows)
    else:
        pad = int(0.02 * max(W, H)) + 2
        x0, x1 = max(0, ex0 - pad), min(W - 1, ex1 + pad)
        y0, y1 = max(0, ey0 - pad), min(H - 1, ey1 + pad)

    if x1 - x0 < 5 or y1 - y0 < 5:
        x0, y0, x1, y1 = 0, 0, W - 1, H - 1
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1}


# --------------------------------------------------------------------------
# calibration: pixel <-> data value
# --------------------------------------------------------------------------

def _axis_range(axis, default):
    lo, hi = axis.get("min"), axis.get("max")
    if lo is not None and hi is not None:
        return float(lo), float(hi)
    ticks = axis.get("ticks")
    if isinstance(ticks, list):
        nums = [t for t in ticks if isinstance(t, (int, float))]
        if len(nums) >= 2:
            return min(nums), max(nums)
    return default


def x_to_value(px, box, axis):
    lo, hi = _axis_range(axis, default=(0.0, 1.0))
    frac = (px - box["x0"]) / max(1, (box["x1"] - box["x0"]))
    frac = min(1.0, max(0.0, frac))
    return lo + frac * (hi - lo)


def y_to_value(py, box, axis):
    """py in image coords (y0=top); returns data value for the axis type."""
    frac = (box["y1"] - py) / max(1, (box["y1"] - box["y0"]))
    frac = min(1.0, max(0.0, frac))
    t = axis.get("type", "linear")
    if t == "log":
        lo, hi = _axis_range(axis, default=(1.0, 10.0))
        lo = max(lo, 1e-12); hi = max(hi, lo)
        lg = math.log10(lo) + frac * (math.log10(hi) - math.log10(lo))
        return 10.0 ** lg
    if t == "ratio":
        lo, hi = axis.get("min"), axis.get("max")
        if lo is not None and hi is not None:
            return float(lo) + frac * (float(hi) - float(lo))
        return frac
    lo, hi = _axis_range(axis, default=(0.0, 1.0))
    return lo + frac * (hi - lo)


# --------------------------------------------------------------------------
# series pixel separation + geometry filtering (legend / stray removal)
# --------------------------------------------------------------------------

def _connected_components(ys, xs, min_size=3):
    if len(xs) == 0:
        return []
    pts = set(zip([int(v) for v in ys], [int(v) for v in xs]))
    comps, seen = [], set()
    for (y, x) in pts:
        if (y, x) in seen:
            continue
        stack = [(y, x)]
        seen.add((y, x))
        cy, cx = [], []
        while stack:
            yy, xx = stack.pop()
            cy.append(yy); cx.append(xx)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dy == 0 and dx == 0:
                        continue
                    nb = (yy + dy, xx + dx)
                    if nb in pts and nb not in seen:
                        seen.add(nb)
                        stack.append(nb)
        if len(cy) >= min_size:
            comps.append((np.array(cy, int), np.array(cx, int)))
    return comps


def assign_series(rgb, box, series):
    """Classify every in-box non-white pixel to the nearest series color."""
    H, W, _ = rgb.shape
    mx = rgb.max(axis=2).astype(np.int32)
    mn = rgb.min(axis=2).astype(np.int32)
    sat = mx - mn
    ys, xs = np.indices((H, W))
    in_box = (ys >= box["y0"]) & (ys <= box["y1"]) & (xs >= box["x0"]) & (xs <= box["x1"])
    # foreground: non-near-white pixel that is either colored (saturated) or a
    # dark/gray series. Excludes white background, and neutral-light pixels
    # (axis anti-aliasing ~ (212,..), gridlines) which would otherwise pollute
    # series assignment. `mn < 232` still keeps fully-saturated colors (e.g.
    # orange has R=255 but min channel 14).
    fg = in_box & (mn < 232) & ((sat >= 30) | (mx <= 160))

    out = {s["name"]: {"ys": np.array([], int), "xs": np.array([], int)} for s in series}
    ys2, xs2 = np.nonzero(fg)
    if len(xs2) == 0 or not series:
        return out
    px = rgb[ys2, xs2].astype(np.float64)

    known = [(i, s) for i, s in enumerate(series) if s["color"] is not None]
    if not known:
        if series:
            out[series[0]["name"]] = {"ys": ys2, "xs": xs2}
        return out

    targets = np.array([s["color"] for _, s in known], dtype=np.float64)
    D = np.sqrt(((px[:, None, :] - targets[None, :, :]) ** 2).sum(axis=2))
    best = D.argmin(axis=1)
    dist = D[np.arange(len(xs2)), best]
    keep = dist <= 130.0

    for k, (_, s) in enumerate(known):
        sel = (best == k) & keep
        out[s["name"]]["ys"] = ys2[sel]
        out[s["name"]]["xs"] = xs2[sel]
    return out


def filter_geometry(ys, xs, box, kind):
    """Remove small legend swatches / stray dots; keep the real data geometry."""
    comps = _connected_components(ys, xs, min_size=3)
    if not comps:
        return np.array([], int), np.array([], int)
    if kind == "bar":
        box_h = (box["y1"] - box["y0"]) or 1
        keep = [c for c in comps
                if (box["y1"] - int(c[0].max())) < 6 or (int(c[0].max()) - int(c[0].min())) > 0.06 * box_h]
        if not keep:
            keep = comps
    else:
        box_w = (box["x1"] - box["x0"]) or 1
        thr = 0.12 * box_w
        keep = [c for c in comps if (int(c[1].max()) - int(c[1].min())) >= thr]
        if not keep:
            keep = comps  # pure scatter / many small pieces: keep everything
    ys2 = np.concatenate([c[0] for c in keep]) if keep else np.array([], int)
    xs2 = np.concatenate([c[1] for c in keep]) if keep else np.array([], int)
    return ys2, xs2


# --------------------------------------------------------------------------
# extraction
# --------------------------------------------------------------------------

def _median_smooth(points, window=5):
    """Outlier-trim the y sequence with a running median (removes residual spikes)."""
    if len(points) < 5:
        return points
    ys = np.array([p[1] for p in points])
    half = window // 2
    clean = []
    for i in range(len(points)):
        lo = max(0, i - half)
        hi = min(len(points), i + half + 1)
        med = float(np.median(ys[lo:hi]))
        span = float(ys.max() - ys.min()) or 1.0
        if abs(points[i][1] - med) <= 0.4 * span + 1e-9 or (i - lo < half or hi - i <= half):
            clean.append(points[i])
    return clean


def trace_line(px, box, axis_x, axis_y):
    ys, xs = px["ys"], px["xs"]
    if len(xs) == 0:
        return []
    order = np.argsort(xs)
    xs = xs[order]; ys = ys[order]
    points = []
    for xc in range(int(xs.min()), int(xs.max()) + 1):
        sel = xs == xc
        if sel.any():
            y_med = float(np.median(ys[sel]))
            points.append((x_to_value(xc, box, axis_x), y_to_value(y_med, box, axis_y)))
    return _median_smooth(points)


def _longest_run_top(ylist):
    """Top (smallest y) of the longest gap-free vertical run in a column.
    The bar body dwarfs any legend swatch / stray dot in the same column."""
    ys = sorted(set(ylist))
    if not ys:
        return None
    best_top, best_len = ys[0], 0
    cur_top, cur_len = ys[0], 1
    for i in range(1, len(ys)):
        if ys[i] - ys[i - 1] <= 3:
            cur_len += 1
        else:
            if cur_len > best_len:
                best_top, best_len = cur_top, cur_len
            cur_top, cur_len = ys[i], 1
    if cur_len > best_len:
        best_top = cur_top
    return best_top


def trace_bars(px, box, axis_x, axis_y):
    ys, xs = px["ys"], px["xs"]
    if len(xs) == 0:
        return []
    cols = {}
    for y, x in zip(ys, xs):
        cols.setdefault(int(x), []).append(int(y))
    # A column belongs to a bar when its pixels reach the bottom baseline
    # (matplotlib bars start at y=0 -> bottom of box). Legend swatches do not.
    bar_cols = [x for x, ylist in cols.items()
                if (box["y1"] - max(ylist)) <= 5]
    if not bar_cols:
        bar_cols = [x for x, ylist in cols.items()
                    if (max(ylist) - min(ylist)) > 0.05 * (box["y1"] - box["y0"] or 1)]
    if not bar_cols:
        return []
    bar_cols = sorted(bar_cols)
    runs = []
    for x in bar_cols:
        if runs and x - runs[-1][-1] <= 3:
            runs[-1].append(x)
        else:
            runs.append([x])
    pts = []
    for run in runs:
        x_center = float(np.median(run))
        tops = [_longest_run_top(cols[x]) for x in run]
        tops = [t for t in tops if t is not None]
        if not tops:
            continue
        top = float(np.median(tops))
        x_val = x_to_value(x_center, box, axis_x)
        y_val = y_to_value(top, box, axis_y)
        pts.append((x_val, y_val))
    pts.sort(key=lambda p: p[0])
    return pts


# --------------------------------------------------------------------------
# SVG drawing (editable text + real vector primitives)
# --------------------------------------------------------------------------

def _nice_ticks(lo, hi, n=6, log=False):
    if lo is None or hi is None:
        return [0.0, 1.0]
    lo, hi = float(lo), float(hi)
    if lo == hi:
        return [lo]
    if log:
        ticks = []
        for e in range(int(math.floor(math.log10(max(lo, 1e-12)))),
                       int(math.ceil(math.log10(max(hi, 1e-12)))) + 1):
            for m in (1, 2, 5):
                v = m * 10 ** e
                if lo <= v <= hi * (1 + 1e-9):
                    ticks.append(v)
        return ticks or [lo, hi]
    span = hi - lo
    step = 10 ** math.floor(math.log10(span / max(1, n)))
    for m in (1, 2, 2.5, 5, 10):
        if span / (step * m) <= n:
            step *= m
            break
    start = math.ceil(lo / step) * step
    ticks, v = [], start
    while v <= hi + step * 1e-9:
        if v >= lo - step * 1e-9:
            ticks.append(v)
        v += step
    return ticks


def _fmt(v):
    a = abs(v)
    if a == 0:
        return "0"
    if a >= 1e5 or a < 1e-3:
        return "%.3g" % v
    if a >= 100:
        return "%.1f" % v
    if abs(v - round(v)) < 1e-9:
        return "%d" % int(round(v))
    return "%.4g" % v


def _escape(s):
    s = str(s)
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))


def build_svg(canonical, series_points, out_dir):
    xa, ya = canonical["x_axis"], canonical["y_axis"]
    xlo, xhi = _axis_range(xa, default=(0.0, 1.0))
    ylo, yhi = _axis_range(ya, default=(0.0, 1.0))
    ytype = ya.get("type", "linear")
    if ytype == "log":
        ylo = max(ylo, 1e-12); yhi = max(yhi, ylo)

    plt_x, plt_y, plt_w, plt_h = 90.0, 40.0, 560.0, 400.0
    W, H = plt_x + plt_w + 150.0, plt_y + plt_h + 80.0

    def _log10(v):
        return math.log10(max(v, 1e-12))

    def mapx(v):
        return plt_x + (v - xlo) / (xhi - xlo) * plt_w if xhi != xlo else plt_x + plt_w / 2

    def mapy(v):
        if xhi is None or xlo is None:
            pass
        if ytype == "log":
            frac = (_log10(v) - _log10(ylo)) / (_log10(yhi) - _log10(ylo) or 1.0)
            return plt_y + (1 - frac) * plt_h
        return plt_y + (1 - (v - ylo) / (yhi - ylo)) * plt_h if yhi != ylo else plt_y + plt_h / 2

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" width="%g" height="%g" viewBox="0 0 %g %g" '
        'font-family="DejaVu Sans, Arial, sans-serif">' % (W, H, W, H),
        '<rect x="0" y="0" width="%g" height="%g" fill="#ffffff"/>' % (W, H),
        '<g id="plot-area">',
        '<rect x="%g" y="%g" width="%g" height="%g" fill="#ffffff" stroke="#000000" stroke-width="1.2"/>'
        % (plt_x, plt_y, plt_w, plt_h),
    ]

    xticks = xa.get("ticks")
    xnums = [t for t in xticks if isinstance(t, (int, float))] if isinstance(xticks, list) else []
    if not xnums:
        xnums = _nice_ticks(xlo, xhi)
    xlabels = xticks if isinstance(xticks, list) and len(xticks) == len(xnums) else xnums

    yticks = ya.get("ticks")
    ynums = [t for t in yticks if isinstance(t, (int, float))] if isinstance(yticks, list) else []
    if not ynums:
        ynums = _nice_ticks(ylo, yhi, log=(ytype == "log"))
    ylabels = yticks if isinstance(yticks, list) and len(yticks) == len(ynums) else ynums

    for i, tv in enumerate(xnums):
        px = mapx(tv)
        parts.append('<line x1="%g" y1="%g" x2="%g" y2="%g" stroke="#000000" stroke-width="1"/>'
                     % (px, plt_y + plt_h, px, plt_y + plt_h + 5))
        lab = xlabels[i] if i < len(xlabels) else tv
        if isinstance(lab, dict):
            lab = _find(lab, ["label", "text", "name", "value"]) if _find(lab, ["label", "text", "name", "value"]) is not None else tv
        parts.append('<text x="%g" y="%g" text-anchor="middle" font-size="12">%s</text>'
                     % (px, plt_y + plt_h + 20, _escape(str(lab))))
    for i, tv in enumerate(ynums):
        py = mapy(tv)
        parts.append('<line x1="%g" y1="%g" x2="%g" y2="%g" stroke="#000000" stroke-width="1"/>'
                     % (plt_x - 5, py, plt_x, py))
        lab = ylabels[i] if i < len(ylabels) else tv
        if isinstance(lab, dict):
            v = _find(lab, ["label", "text", "name", "value"])
            lab = v if v is not None else tv
        parts.append('<text x="%g" y="%g" text-anchor="end" font-size="12">%s</text>'
                     % (plt_x - 8, py + 4, _escape(str(lab))))

    if xa.get("label"):
        parts.append('<text x="%g" y="%g" text-anchor="middle" font-size="14" font-weight="bold">%s</text>'
                     % (plt_x + plt_w / 2, H - 18, _escape(str(xa["label"]))))
    if ya.get("label"):
        parts.append('<text x="%g" y="%g" text-anchor="middle" font-size="14" font-weight="bold" '
                     'transform="rotate(-90 %g %g)">%s</text>'
                     % (22, plt_y + plt_h / 2, 22, plt_y + plt_h / 2, _escape(str(ya["label"]))))
    if canonical.get("title"):
        parts.append('<text x="%g" y="%g" text-anchor="middle" font-size="16" font-weight="bold">%s</text>'
                     % (W / 2, 22, _escape(str(canonical["title"]))))

    legend_x, legend_y = plt_x + plt_w + 24, plt_y + 16
    for s in canonical["series"]:
        nm = s["name"]
        col = "#%02x%02x%02x" % (tuple(s["color"]) if s["color"] else (70, 130, 180))
        pts = series_points.get(nm, [])
        if s["type"] == "bar":
            bw = max(1.5, plt_w / 120.0)
            for (xv, yv) in pts:
                px0, px1 = mapx(xv) - bw, mapx(xv) + bw
                py_top, py_base = mapy(yv), mapy(ylo)
                x, w = min(px0, px1), abs(px1 - px0)
                y, h = min(py_top, py_base), abs(py_base - py_top)
                parts.append('<rect x="%g" y="%g" width="%g" height="%g" fill="%s" stroke="%s" stroke-width="0.6"/>'
                             % (x, y, w, h, col, col))
        else:
            coords = []
            for (xv, yv) in pts:
                if ytype == "log":
                    yv = max(ylo, min(yhi, yv))
                coords.append("%g,%g" % (mapx(xv), mapy(yv)))
            if coords:
                parts.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="2" '
                             'stroke-linejoin="round" stroke-linecap="round"/>' % (" ".join(coords), col))
        parts.append('<rect x="%g" y="%g" width="14" height="14" fill="%s" stroke="#000000" stroke-width="0.5"/>'
                     % (legend_x, legend_y, col))
        parts.append('<text x="%g" y="%g" font-size="12">%s</text>'
                     % (legend_x + 20, legend_y + 12, _escape(str(nm))))
        legend_y += 20

    parts += ['</g>', '</svg>']
    path = os.path.join(out_dir, "figure.svg")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    return path


# --------------------------------------------------------------------------
# result.json
# --------------------------------------------------------------------------

def build_result(canonical, series_points, box, out_dir, note=""):
    n_series = len(canonical["series"])
    n_points = sum(len(v) for v in series_points.values())
    result = {
        "case_id": canonical.get("case_id") or "unknown",
        "status": "complete" if n_points > 0 else "partial",
        "chart_type": canonical["chart_type"],
        "axis": {
            "x": {"label": canonical["x_axis"].get("label"),
                  "type": canonical["x_axis"].get("type"),
                  "range": list(_axis_range(canonical["x_axis"], default=(0.0, 1.0)))},
            "y": {"label": canonical["y_axis"].get("label"),
                  "type": canonical["y_axis"].get("type"),
                  "range": list(_axis_range(canonical["y_axis"], default=(0.0, 1.0)))},
        },
        "series": [{"name": s["name"],
                    "color": ("#%02x%02x%02x" % tuple(s["color"])) if s["color"] else None,
                    "type": s["type"], "points": len(series_points.get(s["name"], []))}
                   for s in canonical["series"]],
        "recovered": {"series_count": n_series, "data_points": n_points},
        "plot_box_px": [box["x0"], box["y0"], box["x1"], box["y1"]],
        "produced_files": ["data.csv", "figure.svg", "result.json"],
        "limitations": [note] if note else [],
    }
    if n_points == 0:
        result["limitations"].append("no colored series pixels recovered inside plot box")

    oc = canonical.get("output_contract")
    if isinstance(oc, (dict, list)):
        # Echo the input contract for visibility. The orchestrating agent fills
        # each contract field with a real value derived from the artifacts (the
        # exact field names/types are only known from /input/case.json).
        result["output_contract"] = oc

    path = os.path.join(out_dir, "result.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return path


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description="Recover curve data from a plot image.")
    ap.add_argument("image")
    ap.add_argument("meta")
    ap.add_argument("outdir")
    ap.add_argument("--meta-canonical", default=None)
    ap.add_argument("--box", default=None)
    ap.add_argument("--case", default=None,
                    help="optional /input/case.json: authoritative real case_id + output_contract")
    ap.add_argument("--merged-result", default=None,
                    help="also write a copy of result.json to this path (e.g. /app/output/result.json)")
    args = ap.parse_args(argv)

    os.makedirs(args.outdir, exist_ok=True)

    if args.meta_canonical:
        with open(args.meta_canonical, "r", encoding="utf-8") as f:
            canonical = json.load(f)
    else:
        with open(args.meta, "r", encoding="utf-8") as f:
            canonical = canonicalize_meta(json.load(f))

    if args.case and os.path.exists(args.case):
        # /input/case.json is the single source of truth for case_id + the
        # result-field contract on the Harbor harness; override meta.json keys.
        with open(args.case, "r", encoding="utf-8") as f:
            case_spec = json.load(f)
        cid = _find(case_spec, ["case_id", "caseId", "id", "case"])
        if cid:
            canonical["case_id"] = cid
        oc = _find(case_spec, ["output_contract", "outputContract"])
        if oc is not None:
            canonical["output_contract"] = oc

    rgb = np.asarray(Image.open(args.image).convert("RGB")).astype(np.int32)

    if args.box:
        x0, y0, x1, y1 = [int(v) for v in args.box.split(",")]
        box = {"x0": x0, "y0": y0, "x1": x1, "y1": y1}
    else:
        box = detect_plot_box(rgb, canonical)

    assigned = assign_series(rgb, box, canonical["series"])

    series_points = {}
    for s in canonical["series"]:
        nm = s["name"]
        raw = assigned.get(nm, {"ys": np.array([], int), "xs": np.array([], int)})
        if canonical["chart_type"] == "bar":
            # bars are handled by baseline-touching column profile inside trace_bars
            px = raw
            series_points[nm] = trace_bars(px, box, canonical["x_axis"], canonical["y_axis"])
        else:
            ys, xs = filter_geometry(raw["ys"], raw["xs"], box, s["type"])
            px = {"ys": ys, "xs": xs}
            series_points[nm] = trace_line(px, box, canonical["x_axis"], canonical["y_axis"])

    csv_path = os.path.join(args.outdir, "data.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["series", "x", "y"])
        for s in canonical["series"]:
            for (xv, yv) in series_points.get(s["name"], []):
                w.writerow([s["name"], _fmt(xv), _fmt(yv)])

    build_svg(canonical, series_points, args.outdir)
    note = "plot box (%d,%d,%d,%d)" % (box["x0"], box["y0"], box["x1"], box["y1"])
    build_result(canonical, series_points, box, args.outdir, note=note)

    # Platform convention: the Harbor harness reads `/app/output/result.json` for
    # case_id + output_contract. With --case + a per-case outdir, also mirror the
    # merged result one level up (e.g. /app/output/<case_id>/result.json ->
    # /app/output/result.json), so the agent needs no extra copy step.
    merged = args.merged_result
    if not merged and args.case and canonical.get("case_id"):
        parent = os.path.dirname(args.outdir)
        cand = os.path.join(parent, "result.json")
        if cand != os.path.join(args.outdir, "result.json"):
            merged = cand
    if merged:
        try:
            with open(os.path.join(args.outdir, "result.json"), "r", encoding="utf-8") as f:
                rj = f.read()
            os.makedirs(os.path.dirname(merged), exist_ok=True)
            with open(merged, "w", encoding="utf-8") as f:
                f.write(rj)
        except OSError:
            pass

    total = sum(len(v) for v in series_points.values())
    print("digitize: %d series, %d points; box=%s; outputs in %s"
          % (len(canonical["series"]), total, (box["x0"], box["y0"], box["x1"], box["y1"]), args.outdir))
    return 0


if __name__ == "__main__":
    sys.exit(main())