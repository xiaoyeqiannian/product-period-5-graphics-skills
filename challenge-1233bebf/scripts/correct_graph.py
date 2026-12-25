#!/usr/bin/env python3
"""correct_graph.py — deterministic relationship-graph renderer.

Reads a normalized graph.json (built by the agent from /input/case.json only)
and renders a corrected graph whose arrow endpoints and directions are exactly
those of the ground-truth edges. Emits SVG (pure Python, always) and, when
matplotlib plus a usable font are available, a PNG. All geometry is in pixels.

graph.json schema:
{
  "nodes": [{"id": "A", "label": "Node label"}],
  "edges": [{"from": "A", "to": "B", "label": "激活"}],
  "orientation": "horizontal",   // or "vertical"
  "output": "corrected_graph.png"
}

Edge ordering: list the primary/forward-flow edges first and any loop-closing
(feedback) edges last — the script keeps earlier edges on the straight flow and
draws later edges that would close a cycle as clean loop-back arrows. Arrow
direction is always taken verbatim from each edge, never guessed.
"""
import argparse
import json
import math
import os
import sys

FS = 14            # label font size (px)

def text_w(s):
    """Approximate rendered text width in px at FS."""
    w = 0.0
    for ch in s:
        w += 14.0 if ord(ch) > 0x2E80 else 8.5
    return w

PAD_X = 12.0
NODE_H = 34.0
NODE_GAP = 28.0
RANK_GAP_H = 150.0   # horizontal: x spacing between ranks
RANK_GAP_V = 96.0    # vertical: y spacing between ranks
MARGIN = 40.0


def classify_edges(nodes, edges):
    """Split edges into forward (DAG) and feedback (would close a cycle),
    preferring input order. Returns (forward, feedback)."""
    ids = [n["id"] for n in nodes]
    adj = {i: [] for i in ids}
    in_ids = set(ids)
    forward, feedback = [], []

    def reachable(a, b):
        stack = [a]
        seen = set()
        while stack:
            u = stack.pop()
            if u == b:
                return True
            if u in seen:
                continue
            seen.add(u)
            stack.extend(adj[u])
        return False

    missing = []
    for e in edges:
        if e["from"] not in in_ids or e["to"] not in in_ids:
            missing.append(e)
            continue
        if reachable(e["to"], e["from"]):
            feedback.append(e)
        else:
            adj[e["from"]].append(e["to"])
            forward.append(e)
    return forward, feedback, missing


def layering(nodes, edges):
    succ = {n["id"]: [] for n in nodes}
    pred = {n["id"]: [] for n in nodes}
    indeg = {n["id"]: 0 for n in nodes}
    for e in edges:
        succ[e["from"]].append(e["to"])
        pred[e["to"]].append(e["from"])
        indeg[e["to"]] += 1
    order = []
    indeg_w = dict(indeg)
    q = [n["id"] for n in nodes if indeg_w[n["id"]] == 0]
    while q:
        u = q.pop(0)
        order.append(u)
        for v in succ[u]:
            indeg_w[v] -= 1
            if indeg_w[v] == 0:
                q.append(v)
    for n in nodes:
        if n["id"] not in order:
            order.append(n["id"])
    rank = {n["id"]: 0 for n in nodes}
    for u in order:
        for v in succ[u]:
            rank[v] = max(rank[v], rank[u] + 1)
    return rank, succ, pred


def layout(nodes, forward_edges, orientation):
    rank, succ, pred = layering(nodes, forward_edges)
    layers = {}
    for n in nodes:
        layers.setdefault(rank[n["id"]], []).append(n["id"])
    max_rank = max(layers) if layers else 0

    node_w = {n["id"]: text_w(n["label"]) + 2 * PAD_X for n in nodes}
    pos = {}
    for r in range(max_rank + 1):
        if r not in layers:
            continue
        layer = layers[r]

        def key(nid):
            ps = [p for p in pred[nid] if p in pos]
            if not ps:
                return 0.0
            if orientation == "horizontal":
                return sum(pos[p][1] for p in ps) / len(ps)
            return sum(pos[p][0] for p in ps) / len(ps)
        layer.sort(key=key)

        total = sum(node_w[i] for i in layer) + NODE_GAP * (len(layer) - 1)
        acc = -total / 2.0
        for nid in layer:
            sec = acc + node_w[nid] / 2.0
            acc += node_w[nid] + NODE_GAP
            if orientation == "horizontal":
                pos[nid] = (r * RANK_GAP_H, sec)
            else:
                pos[nid] = (sec, r * RANK_GAP_V)
    return pos, rank, node_w


def _pentagon(cx, cy, ang_deg, size):
    pts = []
    for off in (0.0, 150.0, 210.0):
        a = math.radians(ang_deg + off)
        pts.append((cx + size * math.cos(a), cy + size * math.sin(a)))
    return pts


def render_svg(nodes, forward_edges, feedback_edges, missing, pos, node_w, orientation, out_svg):
    esc = lambda s: (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    xs = [p[0] for p in pos.values()] or [0]
    ys = [p[1] for p in pos.values()] or [0]
    maxw = max(node_w.values(), default=60)
    minx = min(xs) - maxw / 2 - MARGIN
    maxx = max(xs) + maxw / 2 + MARGIN
    miny = min(ys) - NODE_H / 2 - MARGIN
    maxy = max(ys) + NODE_H / 2 + MARGIN
    # reserve room below for vertical-loop feedback labels (horizontal) / right (vertical)
    W = maxx - minx
    H = maxy - miny
    px = lambda x: x - minx
    py = lambda y: y - miny

    lines = []
    lines.append('<?xml version="1.0" encoding="UTF-8"?>\n'
                 f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.1f}" height="{H:.1f}" '
                 f'viewBox="0 0 {W:.1f} {H:.1f}" font-family="Noto Sans CJK SC, PingFang SC, '
                 f'Microsoft YaHei, Arial Unicode MS, sans-serif">\n')

    def ports(f, t, loop=False):
        (x1, y1), (x2, y2) = pos[f], pos[t]
        w1, w2 = node_w[f], node_w[t]
        if not loop:
            if orientation == "horizontal":
                return (x1 + w1 / 2, y1), (x2 - w2 / 2, y2)
            return (x1, y1 + NODE_H / 2), (x2, y2 - NODE_H / 2)
        if orientation == "horizontal":
            return (x1, y1 + NODE_H / 2), (x2, y2 + NODE_H / 2)
        return (x1 + w1 / 2, y1), (x2 + w2 / 2, y2)

    def arrow(x1, y1, x2, y2):
        ang = math.degrees(math.atan2(y2 - y1, x2 - x1))
        pts = _pentagon(x2, y2, ang, 8.0)
        return ('<polygon points="' +
                ' '.join(f"{px(a):.1f},{py(b):.1f}" for a, b in pts) +
                '" fill="#1f2937"/>')

    def lab(x, y, txt):
        return (f'<text x="{px(x):.1f}" y="{py(y):.1f}" font-size="12" fill="#0b3d91" '
                f'text-anchor="middle" dominant-baseline="middle">{esc(txt)}</text>')

    for e in forward_edges:
        (sx, sy), (tx, ty) = ports(e["from"], e["to"])
        lines.append(f'<line x1="{px(sx):.1f}" y1="{py(sy):.1f}" x2="{px(tx):.1f}" y2="{py(ty):.1f}" '
                     f'stroke="#1f2937" stroke-width="2"/>')
        lines.append(arrow(sx, sy, tx, ty))
        if e.get("label"):
            lines.append(lab((sx + tx) / 2, (sy + ty) / 2 - 12, e["label"]))

    for i, e in enumerate(feedback_edges):
        (sx, sy), (tx, ty) = ports(e["from"], e["to"], loop=True)
        depth = 34.0 + 16.0 * i
        if orientation == "horizontal":
            c1 = (sx, sy + depth)
            c2 = (tx, ty + depth)
            mx, my = (sx + tx) / 2, (sy + ty) / 2 + depth + 14
        else:
            c1 = (sx + depth, sy)
            c2 = (tx + depth, ty)
            mx, my = (sx + tx) / 2 + depth + 14, (sy + ty) / 2
        lines.append(f'<path d="M {px(sx):.1f},{py(sy):.1f} C {px(c1[0]):.1f},{py(c1[1]):.1f} '
                     f'{px(c2[0]):.1f},{py(c2[1]):.1f} {px(tx):.1f},{py(ty):.1f}" fill="none" '
                     f'stroke="#1f2937" stroke-width="2"/>')
        lines.append(arrow(c2[0], c2[1], tx, ty))
        if e.get("label"):
            lines.append(lab(mx, my, e["label"]))

    for n in nodes:
        nid = n["id"]
        if nid not in pos:
            continue
        x, y = pos[nid]
        w = node_w[nid]
        lines.append(f'<rect x="{px(x - w / 2):.1f}" y="{py(y - NODE_H / 2):.1f}" width="{w:.1f}" '
                     f'height="{NODE_H:.1f}" rx="7" fill="#eef2ff" stroke="#3730a3" stroke-width="1.6"/>')
        lines.append(f'<text x="{px(x):.1f}" y="{py(y):.1f}" font-size="{FS}" fill="#111827" '
                     f'text-anchor="middle" dominant-baseline="middle">{esc(n["label"])}</text>')
    lines.append('</svg>\n')
    with open(out_svg, "w", encoding="utf-8") as f:
        f.write("".join(lines))
    return out_svg


def render_png_matplotlib(nodes, forward_edges, feedback_edges, pos, node_w, orientation, out_png):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
        from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
    except Exception:
        return None
    candidates = ["Noto Sans CJK SC", "Noto Sans CJK", "WenQuanYi Zen Hei",
                  "WenQuanYi Micro Hei", "PingFang SC", "Microsoft YaHei",
                  "Arial Unicode MS", "SimHei", "Source Han Sans SC", "Droid Sans Fallback"]
    avail = {f.name for f in font_manager.fontManager.ttflist}
    for c in candidates:
        if c in avail:
            plt.rcParams["font.family"] = c
            break
    plt.rcParams["axes.unicode_minus"] = False

    fig, ax = plt.subplots(figsize=(10, 8))
    ax.set_aspect("equal")

    def ports(f, t, loop=False):
        (x1, y1), (x2, y2) = pos[f], pos[t]
        w1, w2 = node_w[f], node_w[t]
        if not loop:
            if orientation == "horizontal":
                return (x1 + w1 / 2, y1), (x2 - w2 / 2, y2)
            return (x1, y1 + NODE_H / 2), (x2, y2 - NODE_H / 2)
        if orientation == "horizontal":
            return (x1, y1 - NODE_H / 2), (x2, y2 - NODE_H / 2)
        return (x1 + w1 / 2, y1), (x2 + w2 / 2, y2)

    for e in forward_edges:
        src, dst = ports(e["from"], e["to"])
        arr = FancyArrowPatch(src, dst, arrowstyle="-|>", mutation_scale=20,
                              linewidth=2, color="#1f2937", shrinkA=4, shrinkB=4)
        ax.add_patch(arr)
        if e.get("label"):
            ax.text((src[0] + dst[0]) / 2, (src[1] + dst[1]) / 2 - 12,
                    e["label"], fontsize=9, color="#0b3d91", ha="center", va="center")
    for i, e in enumerate(feedback_edges):
        src, dst = ports(e["from"], e["to"], loop=True)
        depth = 40.0 + 18.0 * i
        if orientation == "horizontal":
            c1 = (src[0], src[1] - depth)
            c2 = (dst[0], dst[1] - depth)
        else:
            c1 = (src[0] + depth, src[1])
            c2 = (dst[0] + depth, dst[1])
        import numpy as np
        t = np.linspace(0, 1, 48)
        def bez(a, c1_, c2_, b, tt):
            return ((1 - tt) ** 3 * a[0] + 3 * (1 - tt) ** 2 * tt * c1_[0] +
                    3 * (1 - tt) * tt ** 2 * c2_[0] + tt ** 3 * b[0],
                    (1 - tt) ** 3 * a[1] + 3 * (1 - tt) ** 2 * tt * c1_[1] +
                    3 * (1 - tt) * tt ** 2 * c2_[1] + tt ** 3 * b[1])
        pts = [bez(src, c1, c2, dst, u) for u in t]
        ax.plot([p[0] for p in pts], [p[1] for p in pts], color="#1f2937", linewidth=2)
        ax.annotate("", xy=dst, xytext=pts[-2],
                    arrowprops=dict(arrowstyle="-|>", color="#1f2937", mutation_scale=20, lw=2))
        if e.get("label"):
            a, b = (c1[0] + c2[0]) / 2, (c1[1] + c2[1]) / 2
            ax.text(a, b, e["label"], fontsize=9, color="#0b3d91", ha="center", va="top")

    for n in nodes:
        nid = n["id"]
        if nid not in pos:
            continue
        x, y = pos[nid]
        w = node_w[nid]
        box = FancyBboxPatch((x - w / 2, y - NODE_H / 2), w, NODE_H,
                             boxstyle="round,pad=0.02,rounding_size=2",
                             linewidth=1.6, edgecolor="#3730a3", facecolor="#eef2ff")
        ax.add_patch(box)
        ax.text(x, y, n["label"], fontsize=10, ha="center", va="center", color="#111827")
    ax.autoscale()
    ax.set_axis_off()
    fig.tight_layout(pad=0.4)
    fig.savefig(out_png, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return out_png


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("graph", help="path to graph.json")
    ap.add_argument("--out", default="/app/output", help="output directory")
    args = ap.parse_args()
    with open(args.graph, encoding="utf-8") as f:
        g = json.load(f)
    nodes = g.get("nodes", [])
    edges = g.get("edges", [])
    orientation = g.get("orientation", "horizontal")
    os.makedirs(args.out, exist_ok=True)

    forward, feedback, missing = classify_edges(nodes, edges)
    pos, rank, node_w = layout(nodes, forward, orientation)
    base = g.get("output", "corrected_graph.png")
    stem = os.path.splitext(base)[0] or "corrected_graph"
    out_svg = os.path.join(args.out, stem + ".svg")
    out_png = os.path.join(args.out, stem + ".png")
    render_svg(nodes, forward, feedback, missing, pos, node_w, orientation, out_svg)
    png = render_png_matplotlib(nodes, forward, feedback, pos, node_w, orientation, out_png)

    summary = {
        "nodes": len(nodes),
        "forward_edges": len(forward),
        "feedback_edges": len(feedback),
        "edges_rendered": len(forward) + len(feedback),
        "edges_missing_endpoints": len(missing),
        "orientation": orientation,
        "svg": out_svg,
        "png": png,
        "png_available": bool(png),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())