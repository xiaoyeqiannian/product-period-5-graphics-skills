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
from collections import Counter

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


def classify(color):
    """亮度分级 + 近灰判定：背景(白)↔背景、墨色(文字/描边/深灰)↔墨色、数据色↔数据色。

    近灰且偏暗的颜色（#333333 这类描边灰）归 ink，近灰且偏亮归 bg，
    避免把中性描边灰误当数据色改色。"""
    r, g, b = rgb_of(color)
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    if lum >= 0.94:
        return 'bg'
    if lum <= 0.14:
        return 'ink'
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn <= 24:  # 近灰
        return 'ink' if lum < 0.55 else 'bg'
    return 'data'


_CLASS_ORDER = {'bg': 0, 'ink': 1, 'data': 2}


def sort_key_color(c):
    return (_CLASS_ORDER[classify(c)], hue_of(c), luminance(c))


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
        pal_by_class[classify(c)].append(c)
    for cls in pal_by_class:
        pal_by_class[cls].sort(key=lambda c: (hue_of(c), luminance(c)))
    todo = [c for c in all_fig_colors if c not in m]
    todo.sort(key=sort_key_color)
    idx = {'bg': 0, 'ink': 0, 'data': 0}
    for c in todo:
        cls = classify(c)
        cands = pal_by_class[cls]
        if not cands:
            m[c] = c
            continue
        m[c] = cands[idx[cls] % len(cands)]
        idx[cls] += 1
    return m


def apply_color_map(text, colormap):
    """全局老色→新色替换。只替换“完整颜色 token”：老色后不得紧跟十六进制数字，
    避免 3 位短色（#fff）把 6 位色（#ffffff）的前半截改掉；老色前不得是 # 或十六进制数字。"""
    pairs = [(a, b) for a, b in colormap.items()
             if a and b and normalize_color(a) != normalize_color(b)]
    pairs.sort(key=lambda p: len(p[0]), reverse=True)
    changed = 0
    applied = []
    for old, new in pairs:
        prefix = r'(?<![0-9a-fA-F#])' if old.startswith('#') else ''
        pat = re.compile(prefix + re.escape(old) + r'(?![0-9a-fA-F])')
        text, n = pat.subn(new, text)
        changed += n
        if n:
            applied.append((old, new))
    return text, changed, applied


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


# ----------------------------------------------------------------- object styles
_STYLE_ATTRS = ('fill', 'stroke', 'stroke-width', 'stroke-dasharray', 'opacity', 'color',
                'font-size', 'font-family', 'font-weight')
_ID_ATTRS = ('id', 'aria-label', 'data-name', 'data-id', 'name')


def _insert_attr(tag, attr_str):
    if tag.endswith('/>'):
        return tag[:-2] + attr_str + '/>'
    return tag[:-1] + attr_str + '>'


def _parse_inline_style(style_value):
    d = {}
    for part in style_value.split(';'):
        if ':' in part:
            k, _, v = part.partition(':')
            k = k.strip().lower()
            if k:
                d[k] = v.strip()
    return d


def _serialize_inline_style(d):
    return ';'.join(f'{k}:{v}' for k, v in d.items())


def set_style_attrs(tag, style, css_rules=None):
    """在开始标签上设置/改写白名单内的样式属性，返回 (新标签, 改了几处)。

    若目标属性原本写在内联 style="k:v;..." 里，就改内联样式（保持作者写法，且内联样式
    CSS 优先级高于展示属性）；若属性当前只来自 <style> 块 class CSS（无属性、无内联），
    也改内联样式（否则写 fill="..." 展示属性会被 class CSS 覆盖，渲染仍不统一）；
    否则改/新增属性形式。"""
    n = 0
    for k, v in style.items():
        if k not in _STYLE_ATTRS or v is None:
            continue
        v = str(v)
        from_class_only = False
        if css_rules is not None:
            if _attr_of(tag, k) is None and _class_css_value(tag, css_rules, k) is not None:
                from_class_only = True
        sm = re.search(r'\bstyle="([^"]*)"', tag)
        if sm and k in _parse_inline_style(sm.group(1)):
            inline = _parse_inline_style(sm.group(1))
            inline[k] = v
            new_style = _serialize_inline_style(inline)
            tag = tag[:sm.start()] + f'style="{new_style}"' + tag[sm.end():]
        elif from_class_only:
            inline = _parse_inline_style(sm.group(1)) if sm else {}
            inline[k] = v
            new_style = _serialize_inline_style(inline)
            if sm:
                tag = tag[:sm.start()] + f'style="{new_style}"' + tag[sm.end():]
            else:
                tag = _insert_attr(tag, f' style="{new_style}"')
        else:
            m = re.search(r'(?<![\w-])' + k + r'="[^"]*"', tag)
            if m:
                tag = tag[:m.start()] + f'{k}="{v}"' + tag[m.end():]
            else:
                tag = _insert_attr(tag, f' {k}="{v}"')
        n += 1
    return tag, n


def element_identity(attrs):
    """从元素属性里取身份键（id/aria-label/data-name/data-id/name），再退到 class 的 token。"""
    for a in _ID_ATTRS:
        m = re.search(rf'\b{a}="([^"]*)"', attrs)
        if m and m.group(1).strip():
            return m.group(1).strip().lower()
    m = re.search(r'\bclass="([^"]*)"', attrs)
    if m and m.group(1).strip():
        return m.group(1).strip()  # 保留大小写：.sample 与 .Sample 不可合并
    return None


def apply_object_styles(text, object_styles):
    """把 object_styles {对象身份键: {fill/stroke/stroke-width/...}} 应用到匹配元素。

    匹配：元素的 id/aria-label/data-name/data-id/name 精确相等（不区分大小写），
    或 class 的某一个 token 精确相等。只改样式属性，不动几何/文本/结构。
    这给了 Agent 一个确定性的「同名对象 → 同色」的跨图统一抓手：
    只要各图里同一对象用同一个 id/label 标注，就能强制落到同一颜色。
    """
    if not object_styles:
        return text, 0
    entries = [(str(k).strip().lower(), v) for k, v in object_styles.items()
               if str(k).strip() and isinstance(v, dict)]
    if not entries:
        return text, 0
    css = parse_class_css(text)
    changed = 0

    def _apply(m):
        nonlocal changed
        tag = m.group(0)
        ident = element_identity(tag)
        if ident is None:
            return tag
        class_tokens = set()
        cm = re.search(r'\bclass="([^"]*)"', tag)
        if cm:
            class_tokens = {t.strip().lower() for t in cm.group(1).split() if t.strip()}
        for key, st in entries:
            if ident == key or key in class_tokens:
                tag, n = set_style_attrs(tag, st, css)
                changed += n
                break
        return tag

    text = re.sub(r'<(?![/!?])([a-zA-Z][a-zA-Z0-9:_-]*)\b[^>]*>', _apply, text)
    return text, changed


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
    # 自动发现「对象/角色 → 颜色」映射（style.json 若明确给出对象名→色值），
    # 作为跨图「同一对象 → 同一颜色」统一与 unify_labeled_fills 的依据；
    # 命中的样式键（palette/color/font/background/stroke/width/size/family...）除外。
    _STYLE_KEYWORDS = ('palette', 'color', 'font', 'background', 'stroke', 'dash',
                       'width', 'size', 'family', 'theme', 'style', 'gradient')
    object_styles = {}
    for key, val in entries:
        if is_color(val):
            name = str(key).split('.')[-1]
            low = str(key).lower()
            if name and not any(sk in low for sk in _STYLE_KEYWORDS):
                object_styles.setdefault(name, {"fill": val})
    spec["object_styles"] = object_styles
    return spec


# ------------------------------------------------------------------- rendering
def render_png(svg_path, png_path):
    import tempfile
    from pathlib import Path
    target = Path(png_path)
    target.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        for engine in ('cairosvg', 'rsvg-convert', 'inkscape', 'convert'):
            path = str(Path(tmp) / (engine + '.png'))
            try:
                if engine == 'cairosvg':
                    import cairosvg
                    cairosvg.svg2png(url=svg_path, write_to=path)
                elif shutil.which(engine):
                    args = {
                        'rsvg-convert': ['-o', path, svg_path],
                        'inkscape': [svg_path, '--export-type=png', '--export-filename=' + path],
                        'convert': [svg_path, path],
                    }
                    subprocess.run([engine] + args[engine], check=True, timeout=90,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    continue
                from PIL import Image
                with Image.open(path, formats=['PNG']) as im:
                    im.verify()
                with Image.open(path, formats=['PNG']) as im:
                    im.load()
                    if not im.convert('RGBA').getchannel('A').getbbox():
                        continue
                os.replace(path, target)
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
    if not os.path.exists(assets_map_path):
        assets_map_path = os.path.join(series_dir, 'asset_map.json')
    am = None
    if os.path.exists(assets_map_path):
        try:
            am = load_json(assets_map_path)
            while isinstance(am, dict) and isinstance(am.get('mapping'), (dict, list)):
                am = am['mapping']
            if isinstance(am, dict) and am.get('source') == 'series dir' and 'mapping' not in am:
                am = None
        except Exception:
            am = None
    asset_names = set()
    for f in sorted(os.listdir(series_dir)):
        if f.lower().endswith('.svg') and not f.lower().startswith('series_'):
            asset_names.add(f)
    return am, asset_names


# ------------------------------------------------------------------- asset embed
_SHAPE_RE = re.compile(r'<(rect|ellipse|circle)\b([^>]*?)/?>', re.I)
_TEXT_RE = re.compile(r'<text\b([^>]*)>(.*?)</text>', re.S)


def _attr_dict(attrs):
    d = {}
    for m in re.finditer(r'([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*"([^"]*)"', attrs):
        d[m.group(1).lower()] = m.group(2)
    return d


def _num(v):
    try:
        return float(v)
    except Exception:
        return None


def _shape_bbox(tag, a):
    tag = tag.lower()
    if tag == 'rect':
        x, y, w, h = _num(a.get('x')), _num(a.get('y')), _num(a.get('width')), _num(a.get('height'))
        if None in (x, y, w, h) or w <= 0 or h <= 0:
            return None
        return (x + w / 2, y + h / 2, w, h)
    if tag == 'circle':
        cx, cy, r = _num(a.get('cx')), _num(a.get('cy')), _num(a.get('r'))
        if None in (cx, cy, r) or r <= 0:
            return None
        return (cx, cy, 2 * r, 2 * r)
    if tag == 'ellipse':
        cx, cy, rx, ry = _num(a.get('cx')), _num(a.get('cy')), _num(a.get('rx')), _num(a.get('ry'))
        if None in (cx, cy, rx, ry) or rx <= 0 or ry <= 0:
            return None
        return (cx, cy, 2 * rx, 2 * ry)
    return None


def _extract_asset_inner(asset_text):
    m = re.search(r'<svg\b[^>]*>', asset_text)
    if not m:
        return None, None, None
    end = asset_text.find('</svg>', m.end())
    if end < 0:
        return None, None, None
    inner = asset_text[m.end():end].strip()
    if not inner:
        return None, None, None
    vb = re.search(r'viewBox="([^"]*)"', m.group(0))
    aw = ah = None
    if vb:
        try:
            parts = [float(p) for p in vb.group(1).split()]
            if len(parts) >= 4:
                aw, ah = parts[2], parts[3]
        except Exception:
            aw = ah = None
    return inner, aw, ah


def _asset_file_of(s, asset_names):
    s = str(s).strip()
    if s in asset_names:
        return s
    if s.endswith('.svg') and s in asset_names:
        return s
    cand = s + '.svg'
    if cand in asset_names:
        return cand
    return None


def _normalize_asset_map(am, asset_names):
    """assets_map.json → [(asset_file, target_id)]。用实际存在的素材文件名锚定方向。"""
    pairs = []

    def add_pair(k, v):
        ka = _asset_file_of(k, asset_names)
        va = _asset_file_of(v, asset_names)
        if ka and not va:
            pairs.append((ka, str(v).strip()))
        elif va and not ka:
            pairs.append((va, str(k).strip()))
        elif ka and va:
            pairs.append((ka, str(v).strip()))

    if isinstance(am, dict):
        src = am
        if isinstance(am.get('mapping'), dict):
            src = am['mapping']
        if isinstance(am.get('assets'), dict):
            for k, v in am['assets'].items():
                add_pair(k, v)
        elif isinstance(src, dict):
            for k, v in src.items():
                add_pair(k, v)
    elif isinstance(am, list):
        for item in am:
            if isinstance(item, dict):
                asset = item.get('asset') or item.get('file') or item.get('svg')
                target = (item.get('target') or item.get('object')
                          or item.get('stage') or item.get('position'))
                if asset and target:
                    add_pair(asset, target)
    return pairs


def _tag_ident(attrs):
    for a in _ID_ATTRS:
        m = re.search(rf'\b{a}="([^"]*)"', attrs)
        if m and m.group(1).strip():
            return m.group(1).strip().lower()
    m = re.search(r'\bclass="([^"]*)"', attrs)
    if m and m.group(1).strip():
        return m.group(1).strip().lower()
    return None


def scope_asset_ids(inner, host):
    """Keep fragment references local to this embedded instance."""
    definition = re.compile(r"""(\sid\s*=\s*)(["'])([^"']+)\2""")
    ids = {m[3] for m in definition.finditer(inner)}
    if not ids:
        return inner
    taken = {m[3] for m in definition.finditer(host)}
    n = 1
    while any(f'asset{n}_{key}' in taken for key in ids):
        n += 1
    names = {key: f'asset{n}_{key}' for key in ids}
    inner = definition.sub(lambda m: m[1]+m[2]+names[m[3]]+m[2], inner)
    ref = re.compile(r"""((?:url\(\s*["']?\s*|\s(?:xlink:)?href\s*=\s*["'])#)([^\s)"']+)""")
    return ref.sub(lambda m: m[1]+names.get(m[2], m[2]), inner)


def embed_assets(figures, series_dir, am, asset_names, report):
    """保守的确定性素材嵌入：只在能可靠定位目标对象且几何明确时替换，否则如实跳过。

    返回 (figures, embed_log)。embed_log 每个元素 = {asset, target, figure, status, detail}。
    定位：先按元素 id/aria-label/data-name/data-id/name/class 精确匹配；
    再退到「content == 目标标识」的 <text> 标注，取该标注之前最近的叶子形状。"""
    embed_log = []
    if not am:
        return figures, embed_log
    pairs = _normalize_asset_map(am, asset_names)
    assets_cache = {}
    for asset_name in sorted(os.listdir(series_dir)):
        if asset_name.lower().endswith('.svg') and not asset_name.lower().startswith('series_'):
            p = os.path.join(series_dir, asset_name)
            try:
                inner, aw, ah = _extract_asset_inner(read_text(p))
                if inner:
                    assets_cache[asset_name] = {'inner': inner, 'aw': aw, 'ah': ah}
            except Exception:
                pass

    def embed_one(fig_text, asset_name, target_id):
        info = assets_cache.get(asset_name)
        if info is None or target_id is None:
            return fig_text, None
        target = target_id.strip().lower()
        replacement = None
        # 1) 精确 id/class 匹配到叶形状
        for m in _SHAPE_RE.finditer(fig_text):
            a = _attr_dict(m.group(2))
            if (_tag_ident(m.group(2)) or '').lower() == target:
                bbox = _shape_bbox(m.group(1), a)
                if bbox:
                    replacement = (m.start(), m.end(), m.group(0), bbox)
                    break
        # 2) text 标注 -> 前最近的叶形状
        if replacement is None:
            text_positions = []
            for m in _TEXT_RE.finditer(fig_text):
                label = _text_inner(m.group(2)).lower()
                if label == target:
                    text_positions.append(m.start())
            if text_positions:
                nearest = None
                for sm in _SHAPE_RE.finditer(fig_text):
                    if sm.end() >= text_positions[0]:
                        break
                    a = _attr_dict(sm.group(2))
                    bbox = _shape_bbox(sm.group(1), a)
                    if bbox:
                        nearest = (sm.start(), sm.end(), sm.group(0), bbox)
                if nearest:
                    replacement = nearest
        if replacement is None:
            return fig_text, {'status': 'unlocated', 'detail': 'target identifier not matched reliably'}
        s, e, _, (cx, cy, w, h) = replacement
        aw, ah = info['aw'], info['ah']
        if not aw or not ah or aw <= 0 or ah <= 0:
            return fig_text, {'status': 'skipped', 'detail': 'asset viewBox 缺失，无尺寸可缩放'}
        scale = min(w / aw, h / ah)
        tx = cx - aw * scale / 2
        ty = cy - ah * scale / 2
        wrapper = ('<g data-asset="%s" transform="translate(%g %g) scale(%g)">%s</g>'
                   % (asset_name, tx, ty, scale, scope_asset_ids(info['inner'], fig_text)))
        return fig_text[:s] + wrapper + fig_text[e:], {
            'status': 'embedded',
            'detail': 'replaced %s with asset %s at (%.1f,%.1f)' % (replacement[2][:16], asset_name, cx, cy)}

    for asset_name, target_id in pairs:
        for fname in figures:
            fig_text, res = embed_one(figures[fname], asset_name, target_id)
            figures[fname] = fig_text
            if res:
                res['asset'] = asset_name
                res['target'] = target_id
                res['figure'] = fname
                embed_log.append(res)
                if res['status'] == 'embedded':
                    report["steps"].append(
                        f"素材嵌入 {fname}: {asset_name} -> {target_id} " + res['detail'])
                else:
                    report["warnings"].append(
                        f"素材 {asset_name}->{target_id} 在 {fname}: {res['status']} ({res['detail']})")
    return figures, embed_log


# ------------------------------------------------------------------- label unify
_LEAF_SHAPE_RE = re.compile(r'<(path|rect|ellipse|circle|line|polygon|polyline)\b([^>]*?)/?>')


_STYLE_RE = re.compile(r'<style[^>]*>(.*?)</style>', re.S)
_SELECTOR_RULE_RE = re.compile(r'([^{}]+)\{([^{}]*)\}', re.S)


class _ClassCss(dict):
    """{class_token: {prop: value}} + 每条声明的源序（用于多类规则级联）。"""

    def __init__(self):
        super().__init__()
        self.order = {}


def parse_class_css(text):
    """把 <style> 块里的 class 选择器规则解析成 {class_token: {prop: value}}。

    - 类名保留原始大小写（CSS class 选择器大小写敏感，.sample 与 .Sample 不合并）；
    - 逗号分组选择器展开到每个 class token（.a, .b { ... } 同时作用于 a 与 b）；
    - 记录声明源序，供同一元素命中多个 class 时按后声明覆盖先声明。"""
    rules = _ClassCss()
    seq = 0
    for block in _STYLE_RE.findall(text):
        for m in _SELECTOR_RULE_RE.finditer(block):
            props = {}
            for part in m.group(2).split(';'):
                if ':' in part:
                    k, _, v = part.partition(':')
                    k = k.strip().lower()
                    if k:
                        props[k] = v.strip()
            if not props:
                continue
            for sel in m.group(1).split(','):
                sel = sel.strip()
                cm = re.fullmatch(r'\.([A-Za-z_][\w-]*)', sel)
                if not cm:
                    continue
                cls = cm.group(1)  # 保留大小写，不 .lower()
                rules.setdefault(cls, {}).update(props)
                for k in props:
                    rules.order[(cls, k)] = seq
            seq += 1
    return rules


def _class_css_value(attrs, css_rules, name):
    """元素 class 命中的 <style> class 规则里 name 的值（未命中/无规则返回 None）。

    class token 精确大小写匹配；命中多个 class 规则时按声明源序取后者。"""
    if not css_rules:
        return None
    m = re.search(r'\bclass="([^"]*)"', attrs)
    if not m or not m.group(1).strip():
        return None
    best = None
    best_seq = -1
    order = getattr(css_rules, 'order', {})
    for cls in [t.strip() for t in m.group(1).split() if t.strip()]:
        rule = css_rules.get(cls)
        if rule and name in rule:
            s = order.get((cls, name), -1)
            if s >= best_seq:
                best_seq = s
                best = rule[name]
    return best


def _attr_of(attrs, name, css_rules=None):
    """读样式属性：先属性形式 name="..."（负向断言避免 stroke 误配 stroke-width），
    再内联 style="name:...;"，最后退到 <style> 块 class 规则。这样属性/内联样式/class CSS
    三种写法都能被统一命中。"""
    m = re.search(r'(?<![\w-])' + name + r'="([^"]*)"', attrs)
    if m:
        return m.group(1)
    sm = re.search(r'\bstyle="([^"]*)"', attrs)
    if sm:
        for part in sm.group(1).split(';'):
            if ':' in part:
                k, _, v = part.partition(':')
                if k.strip().lower() == name:
                    return v.strip()
    return _class_css_value(attrs, css_rules, name)


_TAG_TOKEN_RE = re.compile(
    r'<!--.*?-->|<style\b[^>]*>.*?</style>|<!\[CDATA\[.*?\]\]>'
    r'|<(/)?([a-zA-Z][\w:.-]*)([^>]*)>', re.S)


def ancestor_contexts(text):
    """扫描文档标签，返回 {开始标签字符位置: [(祖先开标签属性串, 标签名), ...]}。

    祖先按文档顺序从根到直接父元素；用于解析 fill/color 等继承样式。"""
    stack = []
    chains = {}
    for m in _TAG_TOKEN_RE.finditer(text):
        if m.group(2) is None:  # comment / style block / CDATA
            continue
        closing = m.group(1) is not None
        tag = m.group(2).lower()
        attrs = m.group(3) or ''
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == tag:
                    del stack[i:]
                    break
        else:
            chains[m.start()] = [(a, t) for t, a in stack]
            if not attrs.rstrip().endswith('/'):
                stack.append((tag, attrs))
    return chains


def _resolve_effective(node_attrs, node_css, ancestors, name):
    """解析元素实际生效样式：自身声明 > 最近祖先继承声明；currentColor 按声明处 color 解析。"""
    v = _attr_of(node_attrs, name, node_css)
    if v is not None and v.strip().lower() != 'inherit':
        lv = v.strip()
        if lv.lower() == 'currentcolor':
            if name == 'color':
                return None
            col = _resolve_effective(node_attrs, node_css, ancestors, 'color')
            return col if col is not None else lv
        return v
    for i in range(len(ancestors) - 1, -1, -1):
        a_attrs, a_css = ancestors[i]
        av = _attr_of(a_attrs, name, a_css)
        if av is not None and av.strip().lower() != 'inherit':
            lv = av.strip()
            if lv.lower() == 'currentcolor':
                if name == 'color':
                    continue
                col = _resolve_effective(a_attrs, a_css, ancestors[:i], 'color')
                return col if col is not None else lv
            return av
    return None


def _effective_style(m, chains, css, name):
    """取叶子形状 m 在祖先继承与 currentColor 解析后的有效样式值。"""
    anc = [(a, css) for a, _ in chains.get(m.start(), [])]
    return _resolve_effective(m.group(2), css, anc, name)


def _text_inner(inner_html):
    """把 <text> 内部的嵌套标签（如 <tspan>）剥掉，只留字面文字。"""
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', inner_html)).strip()


def _norm(v):
    if v is None:
        return ''
    return normalize_color(v) if is_color(v) else str(v).strip()


def _viewport_scale(svg_text):
    """返回 SVG 根视口把用户单位映射到显示像素的比例（仅 width/height 与 viewBox）。

    优先级：width/viewBox-width → height/viewBox-height → 1.0。
    缺 viewBox、百分比或无法解析时返回 1.0。不处理嵌套 group transform。
    """
    m = re.search(r'<svg\b[^>]*>', svg_text, re.I)
    if not m:
        return 1.0
    tag = m.group(0)

    def num_of(name):
        mm = re.search(r'\b' + name + r'="\s*([0-9]+(?:\.[0-9]+)?)\s*(?:px)?\s*"', tag, re.I)
        return float(mm.group(1)) if mm else None

    vb = re.search(r'\bviewBox="\s*([^"]+)"', tag, re.I)
    if not vb:
        return 1.0
    parts = re.split(r'[\s,]+', vb.group(1).strip())
    if len(parts) != 4:
        return 1.0
    try:
        vbw, vbh = float(parts[2]), float(parts[3])
    except Exception:
        return 1.0
    w, h = num_of('width'), num_of('height')
    if w and w > 0 and vbw > 0:
        return w / vbw
    if h and h > 0 and vbh > 0:
        return h / vbh
    return 1.0


def _font_px(value):
    if value is None:
        return None
    m = re.fullmatch(r'\s*([0-9]+(?:\.[0-9]+)?)\s*(?:px)?\s*', str(value))
    return float(m.group(1)) if m else None


def unify_labeled_styles(figures, spec, warnings=None):
    """跨图「同一标注 → 同一对象/文本样式」的确定性统一，覆盖：
      - 形状 fill / stroke（跨图异色归一到同一色，修复「对象在 A 图红、B 图紫」以及
        「描边在 A 图深灰、B 图中灰」这类裂口）
      - 文本 font-size / font-family / fill（跨图异字号/异字体/异文本色归一到同一值）

    关联规则：对每张图里每个非空 <text> 标注，向前找最近的一个叶子形状作为它的对象。
    出手条件：同名标注出现在 ≥2 张图，且对应属性图间不一致。
    形状颜色优先级：object_styles[label].fill > 已落入确认调色板的色 > 出现最多的色 > 第一张图源顺序。
    文本字号/颜色：出现最多的值；文本字体：仅当 spec 无全局 font_family 时按多数值统一。
    字号放大时检查简单标签边界，必要时仅平移标签。
    """
    import collections
    css_by_fig = {fname: parse_class_css(text) for fname, text in figures.items()}
    chains_by_fig = {fname: ancestor_contexts(text) for fname, text in figures.items()}
    label_occ = {}
    for fname, text in figures.items():
        css = css_by_fig[fname]
        chains = chains_by_fig[fname]
        shapes = []
        for m in _LEAF_SHAPE_RE.finditer(text):
            fill = _effective_style(m, chains, css, 'fill')
            stroke = _effective_style(m, chains, css, 'stroke')
            if fill is not None or stroke is not None:
                shapes.append((m, fill, stroke, m.start(), m.end()))
        for tm in _TEXT_RE.finditer(text):
            label = _text_inner(tm.group(2))
            if not label or len(label) > 40:
                continue
            cand = None
            for sm in shapes:
                if sm[3] >= tm.start():
                    break
                cand = sm
            if cand is not None:
                label_occ.setdefault(label, {}).setdefault(fname, []).append({
                    'shape': cand,
                    'text': (tm, tm.start(), tm.end()),
                })

    obj_styles = spec.get("object_styles") or {}
    palette = spec.get("palette") or []
    pal_norm = {normalize_color(c) for c in palette if is_color(c)}
    global_ff = spec.get("font_family")

    enlargements = {}
    pending = {}  # (fname, start, end) -> {'token': 原始开标签, 'style': {attr: value}}
    n = 0

    def most_common(items):
        return collections.Counter(items).most_common(1)[0][0]

    def canon_color(vals, label, obj_attr=None):
        vals = [v for v in vals if v is not None and str(v).lower() != 'none']
        if not vals:
            return None
        if obj_attr:
            obj = obj_styles.get(label) or obj_styles.get(label.lower())
            if isinstance(obj, dict) and is_color(obj.get(obj_attr)):
                return obj[obj_attr]
        in_pal = [v for v in vals if normalize_color(v) in pal_norm]
        return most_common(in_pal) if in_pal else most_common(vals)

    def text_open_tag(tm):
        return '<text' + tm.group(1) + '>'

    def queue(fname, ss, se, token, attr, val):
        # 同一元素的多处属性改动合并成一条编辑，避免「改 fill 的编辑被改 stroke 的编辑覆写」这类错位
        key = (fname, ss, se)
        ent = pending.setdefault(key, {'token': token, 'style': {}})
        ent['style'][attr] = val

    for label, byfig in label_occ.items():
        if len(byfig) < 2:
            continue
        flat = [(fname, v) for fname, lst in byfig.items() for v in lst]

        # --- 形状 fill ---
        fills = [v['shape'][1] for _, v in flat]
        if len({_norm(f) for f in fills}) >= 2:
            canon = canon_color(fills, label, 'fill')
            if canon:
                for fname, v in flat:
                    sm, f, st, ss, se = v['shape']
                    if _norm(f) != _norm(canon):
                        queue(fname, ss, se, sm.group(0), 'fill', canon)

        # --- 形状 stroke ---
        strokes = [v['shape'][2] for _, v in flat]
        if len({_norm(s) for s in strokes}) >= 2:
            canon = canon_color(strokes, label, 'stroke')
            if canon:
                for fname, v in flat:
                    sm, f, st, ss, se = v['shape']
                    if _norm(st) != _norm(canon):
                        queue(fname, ss, se, sm.group(0), 'stroke', canon)

        # --- 文本 font-size（按视口缩放折算显示字号） ---
        items = flat
        sizes = [_attr_of(v['text'][0].group(1), 'font-size', css_by_fig[fname]) for fname, v in items]
        raw_px = [_font_px(s) for s in sizes]
        scales = [_viewport_scale(figures[fname]) for fname, _ in items]
        displays = [r * s if r is not None else None for r, s in zip(raw_px, scales)]
        if all(d is not None for d in displays):
            disp_keys = [round(d, 6) for d in displays]
            if len(set(disp_keys)) >= 2:
                canon_disp = most_common(disp_keys)
                for (fname, v), disp, sc in zip(items, disp_keys, scales):
                    if disp == canon_disp:
                        continue
                    target_raw = canon_disp / sc if sc else canon_disp
                    target_str = f'{target_raw:g}'
                    tm, ts, te = v['text']
                    cur = _font_px(_attr_of(tm.group(1), 'font-size', css_by_fig[fname]))
                    if cur is not None and abs(cur - target_raw) < 1e-9:
                        continue
                    tag = text_open_tag(tm)
                    if cur and target_raw > cur:
                        enlargements[fname, ts] = tm.group(2)
                    queue(fname, ts, ts + len(tag), tag, 'font-size', target_str)
        elif len({_norm(s) for s in sizes}) >= 2:
            canon = most_common([s for s in sizes if s])
            if canon:
                for fname, v in items:
                    tm, ts, te = v['text']
                    if _norm(_attr_of(tm.group(1), 'font-size')) != _norm(canon):
                        tag = text_open_tag(tm)
                        queue(fname, ts, ts + len(tag), tag, 'font-size', canon)

        # --- 文本 font-family（仅当无全局字体时，避免与全局 typography 冲突） ---
        if not global_ff:
            fams = [_attr_of(v['text'][0].group(1), 'font-family', css_by_fig[fname]) for fname, v in flat]
            if len({_norm(s) for s in fams}) >= 2:
                canon = most_common([s for s in fams if s])
                if canon:
                    for fname, v in flat:
                        tm, ts, te = v['text']
                        if _norm(_attr_of(tm.group(1), 'font-family')) != _norm(canon):
                            tag = text_open_tag(tm)
                            queue(fname, ts, ts + len(tag), tag, 'font-family', canon)

        # --- 文本 fill ---
        tfills = [_attr_of(v['text'][0].group(1), 'fill', css_by_fig[fname]) for fname, v in flat]
        if len({_norm(s) for s in tfills}) >= 2:
            canon = canon_color(tfills, label, None)
            if canon:
                for fname, v in flat:
                    tm, ts, te = v['text']
                    if _norm(_attr_of(tm.group(1), 'fill')) != _norm(canon):
                        tag = text_open_tag(tm)
                        queue(fname, ts, ts + len(tag), tag, 'fill', canon)

        # --- 形状 stroke-width（仅当 style.json 无全局 stroke_width 时按多数值统一，否则交给全局 typography） ---
        if not spec.get("stroke_width"):
            sws = [_effective_style(v['shape'][0], chains_by_fig[fname], css_by_fig[fname], 'stroke-width')
                   for fname, v in flat]
            if len({_norm(s) for s in sws}) >= 2:
                canon = most_common([s for s in sws if s])
                if canon:
                    for fname, v in flat:
                        sm, f, st, ss, se = v['shape']
                        if _norm(_effective_style(sm, chains_by_fig[fname], css_by_fig[fname], 'stroke-width')) != _norm(canon):
                            queue(fname, ss, se, sm.group(0), 'stroke-width', canon)

        # --- 形状 stroke-dasharray（仅当 style.json 无全局 dash 时按多数值统一） ---
        if not spec.get("stroke_dasharray"):
            dashes = [_effective_style(v['shape'][0], chains_by_fig[fname], css_by_fig[fname], 'stroke-dasharray')
                      for fname, v in flat]
            if len({_norm(s) for s in dashes}) >= 2:
                canon = most_common([s for s in dashes if s])
                if canon:
                    for fname, v in flat:
                        sm, f, st, ss, se = v['shape']
                        if _norm(_effective_style(sm, chains_by_fig[fname], css_by_fig[fname], 'stroke-dasharray')) != _norm(canon):
                            queue(fname, ss, se, sm.group(0), 'stroke-dasharray', canon)

    # 每个元素只出一条合并编辑，再按图、按位置倒序应用（避免位移）
    edits = []
    for (fname, ss, se), ent in pending.items():
        new_token, k = set_style_attrs(ent['token'], ent['style'], css_by_fig[fname])
        if k and (fname, ss) in enlargements and warnings is not None:
            from fit_label import fit
            new_token = fit(figures[fname], new_token, enlargements[fname, ss], fname, warnings)
        if k:
            edits.append((fname, ss, se, new_token))
            n += k
    for fname in figures:
        fclass = sorted([e for e in edits if e[0] == fname], key=lambda e: -e[1])
        txt = figures[fname]
        for _, ss, se, new_token in fclass:
            txt = txt[:ss] + new_token + txt[se:]
        figures[fname] = txt
    return n


def unify_id_styles(figures, spec):
    """跨图「同一 id/aria-label/data-name/data-id/name/class 标识的对象 → 同一样式」确定性统一。

    与 unify_labeled_styles 互补：后者只按同名 <text> 标注关联对象；本函数按元素身份键
    （id/aria-label/data-name/data-id/name，退到 class 的某个 token）关联对象，
    覆盖「对象只有 id/身份标识、没有可见文本标注」「style.json 只有 palette 没有对象→色」时
    跨图 fill / stroke 不统一的裂口（同一对象在 A 图红、B 图紫，或描边在 A 图 #333333、
    B 图 #555555 都会归一到同一值）。

    出手条件：同名身份键出现在 ≥2 张图且对应属性图间不一致。
    颜色优先级：object_styles[key].fill/stroke > 已落入确认调色板的色 > 出现最多的色。
    stroke-width：仅当 spec 无全局 stroke_width 时按多数值统一（有全局值时交给全局 typography）。
    只改样式属性（fill/stroke/stroke-width），不动几何/文本内容/结构。
    """
    import collections
    css_by_fig = {fname: parse_class_css(text) for fname, text in figures.items()}
    chains_by_fig = {fname: ancestor_contexts(text) for fname, text in figures.items()}
    occ = {}
    for fname, text in figures.items():
        css = css_by_fig[fname]
        chains = chains_by_fig[fname]
        for m in _LEAF_SHAPE_RE.finditer(text):
            ident = element_identity(m.group(2))
            if not ident:
                continue
            occ.setdefault(ident, {}).setdefault(fname, []).append((
                m.start(), m.end(), m.group(0),
                _effective_style(m, chains, css, 'fill'),
                _effective_style(m, chains, css, 'stroke'),
                _effective_style(m, chains, css, 'stroke-width'),
                _effective_style(m, chains, css, 'stroke-dasharray'),
            ))

    obj_styles = spec.get("object_styles") or {}
    palette = spec.get("palette") or []
    pal_norm = {normalize_color(c) for c in palette if is_color(c)}
    global_sw = spec.get("stroke_width")
    global_dash = spec.get("stroke_dasharray")

    pending = {}
    n = 0

    def most_common(items):
        return collections.Counter(items).most_common(1)[0][0]

    def canon_color(vals, key, attr):
        vals = [v for v in vals if v is not None and str(v).lower() != 'none']
        if not vals:
            return None
        obj = obj_styles.get(key) or obj_styles.get(key.lower())
        if isinstance(obj, dict) and is_color(obj.get(attr)):
            return obj[attr]
        in_pal = [v for v in vals if normalize_color(v) in pal_norm]
        return most_common(in_pal) if in_pal else most_common(vals)

    def queue(fname, ss, se, token, attr, val):
        key = (fname, ss, se)
        ent = pending.setdefault(key, {'token': token, 'style': {}})
        ent['style'][attr] = val

    for ident, byfig in occ.items():
        if len(byfig) < 2:
            continue
        flat = [(fname, rec) for fname, recs in byfig.items() for rec in recs]
        fills = [v[3] for _, v in flat]
        if len({_norm(f) for f in fills}) >= 2:
            canon = canon_color(fills, ident, 'fill')
            if canon:
                for fname, v in flat:
                    if _norm(v[3]) != _norm(canon):
                        queue(fname, v[0], v[1], v[2], 'fill', canon)
        strokes = [v[4] for _, v in flat]
        if len({_norm(s) for s in strokes}) >= 2:
            canon = canon_color(strokes, ident, 'stroke')
            if canon:
                for fname, v in flat:
                    if _norm(v[4]) != _norm(canon):
                        queue(fname, v[0], v[1], v[2], 'stroke', canon)
        if global_sw is None:
            sws = [v[5] for _, v in flat]
            if len({_norm(s) for s in sws}) >= 2:
                canon = most_common([s for s in sws if s])
                if canon:
                    for fname, v in flat:
                        if _norm(v[5]) != _norm(canon):
                            queue(fname, v[0], v[1], v[2], 'stroke-width', canon)
        if global_dash is None:
            dashes = [v[6] for _, v in flat]
            if len({_norm(s) for s in dashes}) >= 2:
                canon = most_common([s for s in dashes if s])
                if canon:
                    for fname, v in flat:
                        if _norm(v[6]) != _norm(canon):
                            queue(fname, v[0], v[1], v[2], 'stroke-dasharray', canon)

    edits = []
    for (fname, ss, se), ent in pending.items():
        new_token, k = set_style_attrs(ent['token'], ent['style'], css_by_fig[fname])
        if k:
            edits.append((fname, ss, se, new_token))
            n += k
    for fname in figures:
        fclass = sorted([e for e in edits if e[0] == fname], key=lambda e: -e[1])
        txt = figures[fname]
        for _, ss, se, new_token in fclass:
            txt = txt[:ss] + new_token + txt[se:]
        figures[fname] = txt
    return n


# ------------------------------------------------------------------ result.json
_KNOWN_FIELD_ALIASES = {
    'case_id': 'case_id',
    'status': 'status',
    'produced_files': 'produced_files',
    'files': 'produced_files',
    'outputs': 'produced_files',
    'figures': 'produced_files',
    'svg_files': 'svg_files',
    'png_files': 'png_files',
    'previews': 'png_files',
    'style_config': 'style_config',
    'style': 'style_config',
    'asset_map': 'asset_map',
    'assets': 'asset_map',
    'changes': 'changes',
    'color_map': 'color_map',
    'palette': 'palette',
    'limitations': 'limitations',
    'warnings': 'limitations',
    'sources': 'sources',
    'model': 'model',
    'output_contract': 'output_contract',
}


def contract_fields(contract):
    """从 output_contract 里提取字段名列表（兼容 dict:{name:type} 与 JSON-Schema properties）。"""
    if not isinstance(contract, dict):
        return []
    if isinstance(contract.get('properties'), dict):
        return list(contract['properties'].keys())
    return [str(k) for k in contract.keys()]


def build_result_json(case_id, contract, result_fields, asset_map_out, spec, produced):
    """尽量覆盖 output_contract 的必填字段；无法推断的字段交给运行时 Agent 在 Step 6 补全。

    只写真实可得的值，不编造。已知别名字段先取 result_fields，缺失时从本次运行
    已生成的真实产物/规格/报告推导（previews←png_files、style←style_config、
    assets←asset_map、warnings←limitations 等）；仍无法推断的字段不写值、不塞
    null，而是列进 output_contract_hint 供 Agent 补。case_id 永远真实。
    """
    res = {"case_id": case_id}
    svg_files = [f for f in produced if f.lower().endswith('.svg')]
    png_files = [f for f in produced if f.lower().endswith('.png')]
    warnings = result_fields.get('warnings', [])
    errors = result_fields.get('errors', [])
    derived = {
        'case_id': case_id,
        'status': result_fields.get('status', 'ok'),
        'produced_files': produced,
        'svg_files': svg_files,
        'png_files': png_files,
        'style_config': spec,
        'asset_map': asset_map_out,
        'changes': result_fields.get('changes', {}),
        'color_map': spec.get('color_map', {}),
        'palette': spec.get('palette', []),
        'limitations': warnings + errors,
        'sources': result_fields.get('sources', []),
        'output_contract': contract,
    }
    unresolved = []
    for fname in contract_fields(contract):
        key = _KNOWN_FIELD_ALIASES.get(str(fname).lower())
        if key is None:
            unresolved.append(str(fname))
            continue
        val = result_fields.get(key)
        if val is None:
            val = derived.get(key)
        if val is not None:
            res[fname] = val
        else:
            unresolved.append(str(fname))
    # 兜底：至少把稳定字段写进去（即使 contract 没点名，也方便评审）
    res.setdefault('status', derived['status'])
    res.setdefault('produced_files', produced)
    res.setdefault('svg_files', svg_files)
    res.setdefault('png_files', png_files)
    if asset_map_out:
        res.setdefault('asset_map', asset_map_out)
    res.setdefault('style_config', spec)
    res.setdefault('changes', result_fields.get('changes', {}))
    res.setdefault('color_map', spec.get('color_map', {}))
    res.setdefault('palette', spec.get('palette', []))
    res.setdefault('limitations', warnings + errors)
    res.setdefault('sources', result_fields.get('sources', []))
    if unresolved:
        res['output_contract_hint'] = {
            fname: '无法从本次脚本运行的真实产物推断，请运行时 Agent 按实际结果补全该 output_contract 字段'
            for fname in unresolved if fname != 'case_id'
        }
    res['output_contract'] = contract
    return res


def _term_is_tok(ch):
    return ch.isalnum() or ch == '_'


def apply_terms(text, terms):
    """按完整术语边界替换 terms.csv 中的术语，支持跨 <tspan> 等内联标签的文本。

    - 在 <text> 元素的可见文本（跨标签拼接）上查找匹配；
    - 术语首/尾字符为字母数字或下划线时，要求相邻字符不是同类字符，
      避免 IL-1 误改 IL-10、Sample 误改 Sample Tubes；
    - 同一位置优先更长术语，单次扫描应用所有非重叠匹配，避免顺序替换互相污染；
    - 等词数时逐词写回原起点，词数不同时整段写回首节点，保留原有
      标签、旁侧上下标与非文本属性。
    """
    rules = []
    for row in terms:
        if len(row) >= 2 and row[0] and row[1] and row[0] != row[1]:
            rules.append((row[0], row[1]))
    if not rules:
        return text, 0
    rules.sort(key=lambda r: -len(r[0]))
    total = 0
    text_el_re = re.compile(r'(<text\b[^>]*>)(.*?)(</text>)', re.S)

    def rewrite_text_element(tm):
        nonlocal total
        open_tag, inner, close_tag = tm.group(1), tm.group(2), tm.group(3)
        chunks = re.split(r'(<[^>]+>)', inner)
        visible = []
        for ci in range(0, len(chunks), 2):
            visible.append(chunks[ci])
        visible_text = ''.join(visible)
        if not visible_text:
            return tm.group(0)
        cands = []
        for term, repl in rules:
            start = 0
            while True:
                p = visible_text.find(term, start)
                if p < 0:
                    break
                start = p + 1
                e = p + len(term)
                if p > 0 and _term_is_tok(term[0]) and _term_is_tok(visible_text[p - 1]):
                    continue
                if e < len(visible_text) and _term_is_tok(term[-1]) and _term_is_tok(visible_text[e]):
                    continue
                cands.append((p, e, repl))
        if not cands:
            return tm.group(0)
        cands.sort(key=lambda x: (x[0], -(x[1] - x[0])))
        covered = [False] * len(visible_text)
        repl_at = {}
        picked = 0
        last_end = -1
        for p, e, repl in cands:
            if p < last_end:
                continue
            last_end = e
            source = list(re.finditer(r'\S+', visible_text[p:e]))
            target = list(re.finditer(r'\S+', repl))
            if len(source) == len(target) and len(source) > 1:
                for j, word in enumerate(source):
                    start = target[j].start() if j else 0
                    stop = target[j+1].start() if j+1 < len(target) else len(repl)
                    repl_at[p + word.start()] = repl[start:stop]
            else:
                repl_at[p] = repl
            for i in range(p, e):
                covered[i] = True
            picked += 1
        if not picked:
            return tm.group(0)
        out_chunks = list(chunks)
        # Rebuild text chunks with a single linear pass over visible positions.
        vi = 0
        for ci in range(0, len(chunks), 2):
            buf = []
            for ch in chunks[ci]:
                if covered[vi]:
                    if vi in repl_at:
                        buf.append(repl_at[vi])
                else:
                    buf.append(ch)
                vi += 1
            out_chunks[ci] = ''.join(buf)
        total += picked
        return open_tag + ''.join(out_chunks) + close_tag

    new_text = text_el_re.sub(rewrite_text_element, text)
    return new_text, total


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

    # 3) 逐张应用同一张映射表（内存内变换）
    changes_totals = {}
    for name in figures:
        new_text, n_color, applied = apply_color_map(figures[name], global_map)
        new_text, typo = apply_typography(new_text, spec)
        new_text, n_obj = apply_object_styles(new_text, spec.get("object_styles"))
        edits = []
        if n_color:
            edits.append(f"recolor ×{n_color}")
        edits.extend(typo)
        if n_obj:
            edits.append(f"object_styles ×{n_obj}")

        term_n = 0
        if terms:
            new_text, term_n = apply_terms(new_text, terms)
        if term_n:
            edits.append(f"terms ×{term_n}")
        figures[name] = new_text
        changes_totals[name] = {"edits": edits if edits else ["no-op"]}

    # 3.4) 跨图「同一标注 → 同一对象/文本样式」统一（fill/stroke/字号/字体/文本色）
    n_label = unify_labeled_styles(figures, spec, report["warnings"])
    if n_label:
        report["steps"].append(f"跨图标注统一：{n_label} 处对象/文本样式（fill/stroke/字号/字体/文本色）归一到同一值")

    # 3.4b) 跨图「同一 id/身份键 → 同一样式」统一（无文本标注对象也覆盖；fill/stroke/stroke-width）
    n_id = unify_id_styles(figures, spec)
    if n_id:
        report["steps"].append(f"跨图身份键统一：{n_id} 处对象样式（fill/stroke/stroke-width）按 id/name/class 归一到同一值")

    # 3.5) 素材复用（assets_map.json + 素材 SVG）：确定性嵌入，定位不到的如实跳过
    embed_log = []
    if am is not None:
        figures, embed_log = embed_assets(figures, args.series, am, asset_names, report)

    # 3.6) 落盘 + 渲染 PNG
    for name in figures:
        out_svg = os.path.join(args.out, name)
        write_text(out_svg, figures[name])
        produced.append(name)
        report["steps"].append(f"{name}: " + "; ".join(changes_totals[name]["edits"]))

        png_name = os.path.splitext(name)[0] + '.png'
        if render_png(out_svg, os.path.join(args.out, png_name)):
            produced.append(png_name)
            report["steps"].append(f"{name} -> {png_name} (rendered)")
        else:
            if any(str(k).lower() in ('png_files', 'previews') for k in contract_fields(contract)):
                report["errors"].append(f"{name}: required PNG unavailable")
            report["warnings"].append(f"{name} 未在本脚本渲染出 PNG（可用环境渲染器补）")

    # 4) 素材映射与可复用配置
    asset_map_out = {}
    if am is not None:
        asset_map_out = {"source": ("assets_map.json" if os.path.exists(os.path.join(args.series, "assets_map.json")) else "asset_map.json"), "mapping": am,
                         "assets": sorted(asset_names), "embed_log": embed_log}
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
    # 直接把 result.json 落到 /app/output（兜底）。运行时 Agent 在 Step 6 读它、
    # 补全 output_contract 中尚缺的字段后重写，但不得改 case_id、不得删已有键。
    result_json = build_result_json(case_id, contract, result_fields, asset_map_out, spec, produced)
    write_text(os.path.join(args.out, 'result.json'),
               json.dumps(result_json, ensure_ascii=False, indent=2))
    produced.append('result.json')
    print(json.dumps(result_json, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()