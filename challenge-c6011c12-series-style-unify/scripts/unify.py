#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
unify.py — 系列图素材复用与风格统一（确定性、纯标准库）。

读取 /input 下的系列 SVG 图稿与 style.json（可选 assets_map.json + 素材 SVG、terms.csv），
把每张图统一到同一套配色/字体/线型规则，复用指定素材，精确保留几何/文本/结构不变，
写出可复用样式配置与素材映射、以及 result 辅助字段。

用法（由 SKILL.md 指导 Agent 调用）：
  python3 unify.py --case /input/case.json --task /input/task.md \
      --series /input/inputs/series --out /app/output --work /app/work [--spec 归一化样式]

关键保证：
- 颜色映射是【全局】的：所有图稿共用同一张 old→new 配色表，同一源颜色在所有图里得到同一目标色。
- 颜色映射按「亮度分级 + 色调」安全排序：背景↔背景、墨色(文字/线条)↔墨色、数据色↔数据色，
  不会把文字变成背景色。Agent 可在 Step 4 改写 style_config.json 的 color_map 后 --spec 重跑。
"""
import argparse
import colorsys
import csv
import json
import os
import re
import shutil
import subprocess
import sys

HEX = re.compile(r'#[0-9a-fA-F]{3,8}\b')
RGB = re.compile(r'rgba?\([^)]*\)')
_FONT_FAMILY = re.compile(r'font-family="([^"]*)"')
_STROKE_WIDTH = re.compile(r'stroke-width="([^"]*)"')
_STROKE_DASH = re.compile(r'stroke-dasharray="([^"]*)"')
_CSS_TMPL = '<style>text,textPath,tspan{font-family:"%s";}</style>'


# --------------------------------------------------------------------------- utils
def load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def read_text(path):
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def walk(obj, path, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}" if path else str(k)
            if isinstance(v, (dict, list)):
                walk(v, p, out)
            else:
                out.append((p, v))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            p = f"{path}[{i}]"
            if isinstance(v, (dict, list)):
                walk(v, p, out)
            else:
                out.append((p, v))
    else:
        out.append((path, obj))


def unique(seq):
    out, seen = [], set()
    for x in seq:
        key = normalize_color(x) if isinstance(x, str) else x
        if key not in seen:
            seen.add(key)
            out.append(x)
    return out


def is_color(s):
    if not isinstance(s, str):
        return False
    s = s.strip()
    return bool(HEX.fullmatch(s) or RGB.fullmatch(s))


def looks_like_font_name(s):
    if not isinstance(s, str):
        return False
    s = s.strip()
    if not s or is_color(s):
        return False
    return not re.fullmatch(r'-?\d+([.,]\d+)?', s)


def normalize_color(c):
    c = c.strip().lower()
    if re.fullmatch(r'#[0-9a-f]{3}', c):
        return '#' + ''.join(ch * 2 for ch in c[1:])
    if re.fullmatch(r'#[0-9a-f]{4}', c):
        return '#' + ''.join(ch * 2 for ch in c[1:])
    return c


# ------------------------------------------------------------------- color model
def rgb_of(color):
    c = color.strip().lower()
    if c.startswith('#'):
        h = c[1:]
        if len(h) in (3, 4):
            h = ''.join(ch * 2 for ch in h)
        if len(h) == 6:
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return (128, 128, 128)
    m = re.match(r'rgba?\(([^)]*)\)', c)
    if m:
        parts = [p.strip().split('%')[0] for p in m.group(1).split(',') if p.strip()]
        try:
            return int(parts[0]), int(parts[1]), int(parts[2])
        except Exception:
            return (128, 128, 128)
    return (128, 128, 128)


def luminance(color):
    r, g, b = rgb_of(color)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def hue_of(color):
    r, g, b = rgb_of(color)
    return colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)[0]


def classify(lum):
    if lum >= 0.94:
        return 'bg'
    if lum <= 0.14:
        return 'ink'
    return 'data'


_CLASS_ORDER = {'bg': 0, 'ink': 1, 'data': 2}


def sort_key_color(c):
    return (_CLASS_ORDER[classify(luminance(c))], hue_of(c), luminance(c))


def collect_colors_in_text(text):
    found, seen = [], set()
    for m in HEX.finditer(text):
        c = m.group(0)
        if normalize_color(c) not in seen:
            seen.add(normalize_color(c))
            found.append(c)
    for m in RGB.finditer(text):
        c = m.group(0)
        if normalize_color(c) not in seen:
            seen.add(normalize_color(c))
            found.append(c)
    return found


def build_global_color_map(all_fig_colors, palette, explicit):
    """全局颜色映射：所有图共用一张表，亮度分级 + 色调 1:1。"""
    m = {k: v for k, v in (explicit or {}).items() if v}
    pal = unique([c for c in palette if isinstance(c, str) and is_color(c)])
    pal_norm = {normalize_color(c) for c in pal}
    for c in all_fig_colors:
        if normalize_color(c) in pal_norm:
            m[c] = c
    pal_by_class = {'bg': [], 'ink': [], 'data': []}
    for c in pal:
        pal_by_class[classify(luminance(c))].append(c)
    for cls in pal_by_class:
        pal_by_class[cls].sort(key=lambda c: (hue_of(c), luminance(c)))
    todo = [c for c in all_fig_colors if c not in m]
    todo.sort(key=sort_key_color)
    idx = {'bg': 0, 'ink': 0, 'data': 0}
    for c in todo:
        cls = classify(luminance(c))
        cands = pal_by_class[cls]
        if not cands:
            m[c] = c
            continue
        m[c] = cands[idx[cls] % len(cands)]
        idx[cls] += 1
    return m


def apply_color_map(text, colormap):
    pairs = [(a, b) for a, b in colormap.items()
             if a and b and normalize_color(a) != normalize_color(b)]
    pairs.sort(key=lambda p: len(p[0]), reverse=True)
    changed = 0
    for old, new in pairs:
        before = text
        text = text.replace(old, new)
        changed += before.count(old)
    return text, changed, [(a, b) for a, b in pairs]


def apply_typography(text, spec):
    changes = []
    ff = spec.get("font_family")
    sw = spec.get("stroke_width")
    dash = spec.get("stroke_dasharray")
    if ff:
        text, n = _FONT_FAMILY.subn(lambda m: f'font-family="{ff}"', text)
        if n:
            changes.append(f"font-family ×{n}")
        block = _CSS_TMPL % ff
        if '<style>' not in text:
            if '</defs>' in text:
                text = re.sub(r'</defs>', block + '</defs>', text, count=1)
            else:
                text = re.sub(r'(<svg[^>]*>)', r'\1<defs>' + block + '</defs>', text, count=1)
    if sw is not None:
        text, n = _STROKE_WIDTH.subn(lambda m: f'stroke-width="{sw:g}"', text)
        if n:
            changes.append(f"stroke-width ×{n}")
    if dash is not None:
        text, n = _STROKE_DASH.subn(lambda m: f'stroke-dasharray="{dash}"', text)
        if n:
            changes.append(f"stroke-dasharray ×{n}")
    return text, changes


# ----------------------------------------------------------------------- spec
def derive_spec(style_obj):
    spec = {
        "palette": [],
        "font_family": None,
        "font_sizes": {},
        "stroke_width": None,
        "stroke_dasharray": None,
        "background": None,
        "color_map": {},
        "object_styles": {},
        "_raw": [],
    }
    entries = []
    walk(style_obj, "", entries)
    palette = []
    font_family = None
    stroke_width = None
    stroke_dash = None
    for key, val in entries:
        spec["_raw"].append({"key": key, "value": val})
        if isinstance(val, (dict, list)):
            continue
        kl = str(key).lower()
        if is_color(val):
            if val not in palette:
                palette.append(val)
            continue
        if 'font' in kl and font_family is None and looks_like_font_name(val):
            font_family = val
        if ('stroke' in kl or 'width' in kl) and stroke_width is None:
            if isinstance(val, (int, float)):
                stroke_width = float(val)
            elif isinstance(val, str) and re.fullmatch(r'\d+([.,]\d+)?', val.strip()):
                stroke_width = float(val.strip().replace(',', '.'))
        if 'dash' in kl and stroke_dash is None and isinstance(val, str):
            stroke_dash = val
    spec["palette"] = unique(palette)
    spec["font_family"] = font_family
    spec["stroke_width"] = stroke_width
    spec["stroke_dasharray"] = stroke_dash
    return spec


# ------------------------------------------------------------------- rendering
def render_png(svg_path, png_path):
    try:
        import cairosvg  # noqa
        cairosvg.svg2png(url=svg_path, write_to=png_path)
        return True
    except Exception:
        pass
    for cmd, args in [
        ('rsvg-convert', ['-o', png_path, svg_path]),
        ('inkscape', [svg_path, '--export-type=png', f'--export-filename={png_path}']),
        ('convert', [svg_path, png_path]),
    ]:
        if shutil.which(cmd):
            try:
                subprocess.run([cmd] + args, check=True, timeout=90,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if os.path.exists(png_path):
                    return True
            except Exception:
                continue
    return False


# --------------------------------------------------------------------- discovery
def locate_series_svgs(series_dir):
    out = [os.path.join(series_dir, f) for f in sorted(os.listdir(series_dir))
           if f.lower().endswith('.svg') and f.lower().startswith('series_')]
    if not out:
        out = [os.path.join(series_dir, f) for f in sorted(os.listdir(series_dir))
               if f.lower().endswith('.svg')]
    return out


def read_assets(series_dir):
    assets_map_path = os.path.join(series_dir, 'assets_map.json')
    am = None
    if os.path.exists(assets_map_path):
        try:
            am = load_json(assets_map_path)
        except Exception:
            am = None
    asset_names = set()
    for f in sorted(os.listdir(series_dir)):
        if f.lower().endswith('.svg') and not f.lower().startswith('series_'):
            asset_names.add(f)
    return am, asset_names


# ------------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--case', required=True)
    ap.add_argument('--task', default=None)
    ap.add_argument('--series', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--spec', default=None)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)

    report = {"steps": [], "errors": [], "warnings": []}
    produced = []

    try:
        case = load_json(args.case)
    except Exception as e:
        print(f"[unify] fatal: cannot read case.json: {e}", file=sys.stderr)
        sys.exit(2)
    case_id = case.get("case_id", "unknown")
    contract = case.get("output_contract") or case.get("expected_outputs") or {}

    style_path = os.path.join(args.series, 'style.json')
    if not os.path.exists(style_path):
        report["warnings"].append("style.json 缺失：仅做字体/线型被动统一 + 内容复制")
        style_obj = {}
    else:
        style_obj = load_json(style_path)

    if args.spec and os.path.exists(args.spec):
        spec = load_json(args.spec)
        report["steps"].append("使用 --spec 提供的样式规格")
    else:
        spec = derive_spec(style_obj)
        report["steps"].append("从 style.json 自动抽取样式规格")
    report["style_spec"] = spec

    series_svgs = locate_series_svgs(args.series)
    if not series_svgs:
        report["errors"].append("未发现任何系列 SVG")
    am, asset_names = read_assets(args.series)

    terms_path = os.path.join(args.series, 'terms.csv')
    terms = []
    if os.path.exists(terms_path):
        try:
            with open(terms_path, 'r', encoding='utf-8') as f:
                terms = [row for row in csv.reader(f) if row]
        except Exception as e:
            report["warnings"].append(f"terms.csv 读取失败: {e}")

    # 1) 读入全部图稿，收集全局颜色并集
    figures = {}
    all_colors = []
    for svg_path in series_svgs:
        name = os.path.basename(svg_path)
        try:
            figures[name] = read_text(svg_path)
        except Exception as e:
            report["errors"].append(f"读取 {name} 失败: {e}")
    for name in figures:
        for c in collect_colors_in_text(figures[name]):
            if normalize_color(c) not in {normalize_color(x) for x in all_colors}:
                all_colors.append(c)

    # 2) 计算一张全局颜色映射表
    explicit = {k: v for k, v in (spec.get("color_map") or {}).items() if v}
    palette = spec.get("palette") or []
    global_map = build_global_color_map(all_colors, palette, explicit)
    # 把全局映射回写进 spec，供复核与复用
    spec["color_map"] = {k: v for k, v in global_map.items() if normalize_color(k) != normalize_color(v)}

    # 3) 逐张应用同一张映射表
    changes_totals = {}
    for name in figures:
        text = figures[name]
        new_text, n_color, applied = apply_color_map(text, global_map)
        new_text, typo = apply_typography(new_text, spec)
        edits = []
        if n_color:
            edits.append(f"recolor ×{n_color}")
        edits.extend(typo)

        term_n = 0
        if terms:
            for row in terms:
                if len(row) >= 2 and row[0] and row[1] and row[0] != row[1]:
                    new_text, n = re.subn(
                        r'(<text[^>]*>[^<]*)' + re.escape(row[0]) + r'([^<]*</text>)',
                        lambda m: m.group(1) + row[1] + m.group(2), new_text)
                    term_n += n
        if term_n:
            edits.append(f"terms ×{term_n}")

        out_svg = os.path.join(args.out, name)
        write_text(out_svg, new_text)
        produced.append(name)
        changes_totals[name] = {"edits": edits if edits else ["no-op"]}
        report["steps"].append(f"{name}: " + "; ".join(edits))

        png_name = os.path.splitext(name)[0] + '.png'
        if render_png(out_svg, os.path.join(args.out, png_name)):
            produced.append(png_name)
            report["steps"].append(f"{name} -> {png_name} (rendered)")
        else:
            report["warnings"].append(f"{name} 未在本脚本渲染出 PNG（可用环境渲染器补）")

    # 4) 素材映射与可复用配置
    asset_map_out = {}
    if am is not None:
        asset_map_out = {"source": "assets_map.json", "mapping": am, "assets": sorted(asset_names)}
        report["steps"].append(f"素材映射已记录：{sorted(asset_names)}")
    elif asset_names:
        asset_map_out = {"source": "series dir", "assets": sorted(asset_names),
                         "note": "有素材 SVG 但无 assets_map.json，未自动替换"}

    write_text(os.path.join(args.out, 'style_config.json'),
               json.dumps(spec, ensure_ascii=False, indent=2))
    produced.append('style_config.json')
    if asset_map_out:
        write_text(os.path.join(args.out, 'asset_map.json'),
                   json.dumps(asset_map_out, ensure_ascii=False, indent=2))
        produced.append('asset_map.json')

    result_fields = {
        "case_id": case_id,
        "output_contract": contract,
        "produced_files": produced,
        "changes": changes_totals,
        "color_map": spec["color_map"],
        "status": "ok" if not report["errors"] else "partial",
        "sources": sorted(os.path.basename(s) for s in os.listdir(args.series)),
        "warnings": report["warnings"],
        "errors": report["errors"],
    }
    write_text(os.path.join(args.work, 'result.fields.json'),
               json.dumps(result_fields, ensure_ascii=False, indent=2))
    write_text(os.path.join(args.work, 'unify.report.json'),
               json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(result_fields, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()