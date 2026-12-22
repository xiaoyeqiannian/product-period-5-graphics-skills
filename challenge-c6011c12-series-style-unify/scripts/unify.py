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
        if len(h) in (6, 8):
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


_PAINT = r'(?:fill|stroke|color|stop-color|flood-color|lighting-color)'
_LITERAL = r'(?:#(?:[\da-f]{8}|[\da-f]{6}|[\da-f]{4}|[\da-f]{3})|rgba?\([^()]*\))'
_DECL = re.compile(r'(?:^|[;{])\s*'+_PAINT+r'\s*:\s*('+_LITERAL+r')(?=\s*(?:!important\s*)?(?:[;}]|$))', re.I)
_ATTRIBUTE = re.compile(r"""\s+([\w:.-]+)\s*=\s*(["'])(.*?)\2""", re.S)
_VALUE = re.compile(r'\s*('+_LITERAL+r')\s*', re.I)


def paint_spans(text):
    """Only literal paint declarations. Keep fragment IDs, URLs and labels intact."""
    for token in _TAG_TOKEN_RE.finditer(text):
        raw = token.group()
        if raw.startswith('<style'):
            for m in _DECL.finditer(raw):
                yield token.start()+m.start(1), token.start()+m.end(1)
        elif token.group(2) and not token.group(1):
            for attr in _ATTRIBUTE.finditer(raw):
                name, _, value = attr.groups()
                offset = token.start()+attr.start(3)
                if name == 'style':
                    matches = _DECL.finditer(value)
                elif re.fullmatch(_PAINT, name):
                    match = _VALUE.fullmatch(value)
                    matches = (match,) if match else ()
                else:
                    continue
                for m in matches:
                    yield offset+m.start(1), offset+m.end(1)


def collect_colors_in_text(text):
    found = {}
    for a, b in paint_spans(text):
        found.setdefault(normalize_color(text[a:b]), text[a:b])
    return list(found.values())


def paint_parts(c):
    """Separate literal opacity from the pigment used for palette matching."""
    c = normalize_color(c)
    if c.startswith('#') and len(c) == 9:
        return c[:7], c[7:]
    match = re.fullmatch(r'rgba\(([^,]+,[^,]+,[^,]+),\s*([^,]+)\)', c)
    alpha = None
    if match:
        c, alpha = 'rgb(' + match[1] + ')', match[2].strip()
    channels = re.fullmatch(r'rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)', c)
    if channels:
        rgb = tuple(map(int, channels.groups()))
        if max(rgb) <= 255:
            c = '#%02x%02x%02x' % rgb
    return c, alpha


def palette_paint(source, target):
    _, alpha = paint_parts(source)
    if alpha is None or paint_parts(target)[1] is not None:
        return target
    if source.strip().startswith('#'):
        if target.startswith('#'):
            return normalize_color(target) + alpha
        alpha = str(int(alpha, 16) / 255)
    if target.startswith('rgb('):
        return 'rgba(' + target[4:-1] + ', ' + alpha + ')'
    return 'rgba(%d, %d, %d, %s)' % (*rgb_of(target), alpha)


def build_global_color_map(all_fig_colors, palette, explicit):
    """全局颜色映射：所有图共用一张表，亮度分级 + 色调 1:1。"""
    m = {k: v for k, v in (explicit or {}).items() if v}
    pal = unique([c for c in palette if isinstance(c, str) and is_color(c)])
    locked = {normalize_color(k) for k in m}
    # Exact overrides win. Extend only unambiguous opaque pigment mappings.
    overrides = {}
    for key, value in m.items():
        if is_color(key) and is_color(value):
            src, sa = paint_parts(key)
            dst, da = paint_parts(value)
            if sa is None and da is None:
                overrides.setdefault(src, set()).add(dst)
    for c in all_fig_colors:
        targets = overrides.get(paint_parts(c)[0])
        if normalize_color(c) not in locked and targets and len(targets) == 1:
            m[c] = palette_paint(c, next(iter(targets)))
    locked.update(normalize_color(k) for k in m)
    pal_norm = {normalize_color(c) for c in pal}
    for c in all_fig_colors:
        if normalize_color(c) in pal_norm and normalize_color(c) not in locked:
            m[c] = c
    pal_by_class = {'bg': [], 'ink': [], 'data': []}
    seen_paints = set()
    for c in pal:
        key = paint_parts(c)
        if key not in seen_paints:
            seen_paints.add(key)
            pal_by_class[classify(c)].append(c)
    # Reserve existing assignments before processing any new pigments.
    occupied = {paint_parts(v)[0] for v in m.values() if is_color(v)}
    occupied.update(paint_parts(c)[0] for c in all_fig_colors
                    if normalize_color(c) not in locked)
    for cls in pal_by_class:
        pal_by_class[cls].sort(key=lambda c: (paint_parts(c)[0] in occupied,
                                             hue_of(c), luminance(c)))
    todo = [c for c in all_fig_colors if c not in m and normalize_color(c) not in locked]
    todo.sort(key=sort_key_color)
    idx = {'bg': 0, 'ink': 0, 'data': 0}
    pigments = {paint_parts(c)[0]: c for c in pal if paint_parts(c)[1] is None}
    for key, value in m.items():
        if is_color(key) and is_color(value):
            base, opacity = paint_parts(value)
            if base in pigments and opacity == paint_parts(key)[1]:
                pigments.setdefault(paint_parts(key)[0], base)
    for c in todo:
        pigment = paint_parts(c)[0]
        if pigment in pigments:
            m[c] = palette_paint(c, pigments[pigment])
            continue
        cls = classify(c)
        cands = pal_by_class[cls]
        if not cands:
            m[c] = c
            continue
        pigments[pigment] = cands[idx[cls] % len(cands)]
        m[c] = palette_paint(c, pigments[pigment])
        idx[cls] += 1
    return m


def apply_color_map(text, colormap):
    lookup = {normalize_color(k): v for k, v in colormap.items() if k and v}
    parts, applied = [], {}
    cursor = count = 0
    for a, b in paint_spans(text):
        old = text[a:b]
        key = normalize_color(old)
        new = lookup.get(key)
        if new and normalize_color(new) != key:
            parts.extend((text[cursor:a], new))
            cursor = b
            count += 1
            applied[old, new] = None
    parts.append(text[cursor:])
    return ''.join(parts), count, list(applied)


def apply_typography(text, spec):
    changes = []
    ff = spec.get("font_family")
    sw = spec.get("stroke_width")
    dash = spec.get("stroke_dasharray")
    if ff:
        text, n = _FONT_FAMILY.subn(lambda m: f'font-family="{ff}"', text)
        if n:
            changes.append(f"font-family ×{n}")
        # Explicit global family must also win over author CSS and font shorthand.
        from html import escape
        declaration = 'font-family:' + escape(ff, quote=True) + ' !important'
        def override_font(match):
            tag = match.group()
            attr = re.search(r"""\sstyle\s*=\s*(["'])(.*?)\1""", tag, re.S)
            if not attr:
                return _insert_attr(tag, f' style="{declaration}"')
            old = attr.group(2).rstrip(' ;')
            if old.split(';')[-1].strip() == declaration:
                return tag
            return tag[:attr.start(2)] + (old + ';' if old else '') + declaration + tag[attr.end(2):]
        text = re.sub(r'<(?:text|textPath|tspan)(?=[\s/>])[^>]*>', override_font, text)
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


def _style_field(tag, name):
    return re.search(r'(?<![\w:.-])' + re.escape(name) + r"""\s*=\s*(["'])(.*?)\1""", tag, re.S)


def set_style_attrs(tag, style, css_rules=None):
    """在开始标签上设置/改写白名单内的样式属性，返回 (新标签, 改了几处)。

    若目标属性原本写在内联 style="k:v;..." 里，就改内联样式（保持作者写法，且内联样式
    CSS 优先级高于展示属性）；若属性当前受 <style> 块 class CSS 影响，
    也改内联样式（否则写 fill="..." 展示属性会被 class CSS 覆盖，渲染仍不统一）；
    否则改/新增属性形式。"""
    n = 0
    for k, v in style.items():
        if k not in _STYLE_ATTRS or v is None:
            continue
        v = str(v)
        from_class = _class_css_value(tag, css_rules, k) is not None
        sm = _style_field(tag, 'style')
        target = re.search(r'\sid="([^"]+)"', tag)
        forced = target and (target.group(1), k) in getattr(css_rules, 'id_priority', ())
        if forced and not re.search(r'!\s*important\s*$', v, re.I):
            v += ' !important'
        inline = _parse_inline_style(sm.group(2)) if sm else {}
        if k in inline or from_class or forced:
            inline[k] = v
            new_style = _serialize_inline_style(inline)
            if sm:
                tag = tag[:sm.start(2)] + new_style + tag[sm.end(2):]
            else:
                tag = _insert_attr(tag, f' style="{new_style}"')
        else:
            m = _style_field(tag, k)
            if m:
                tag = tag[:m.start()] + f'{k}="{v}"' + tag[m.end():]
            else:
                tag = _insert_attr(tag, f' {k}="{v}"')
        n += 1
    return tag, n


def element_identity(attrs):
    """从元素属性里取身份键（id/aria-label/data-name/data-id/name），再退到 class 的 token。"""
    fields = _attr_dict(attrs)
    for a in _ID_ATTRS + ('class',):
        if fields.get(a, '').strip():
            return fields[a].strip()
    return None


def apply_object_styles(text, object_styles, role_styles=None):
    """把 object_styles {对象身份键: {fill/stroke/stroke-width/...}} 应用到匹配元素。

    匹配：元素的 id/aria-label/data-name/data-id/name 精确相等（区分大小写），
    或 class 的某一个 token 精确相等。只改样式属性，不动几何/文本/结构。
    这给了 Agent 一个确定性的「同名对象 → 同色」的跨图统一抓手：
    只要各图里同一对象用同一个 id/label 标注，就能强制落到同一颜色。
    """
    object_styles = object_styles if isinstance(object_styles, dict) else {}
    role_styles = role_styles or {}
    entries = {str(k).strip(): v for k, v in object_styles.items()
               if str(k).strip() and isinstance(v, dict)}
    if not entries and not role_styles:
        return text, 0
    css = parse_class_css(text)
    changed = 0

    def _apply(m):
        nonlocal changed
        tag = m.group(0)
        ident = element_identity(tag)
        if ident is None:
            return tag
        fields = _attr_dict(tag)
        # Exact role and literal ID only. Explicit styles override inferred fill.
        scoped = role_styles.get(_role_of_tag(tag), {})
        style = dict(scoped.get(fields.get('id'), {}))
        # Merge class defaults in SVG order, then override only named properties.
        for key in fields.get('class', '').split():
            style.update(entries.get(key, {}))
        style.update(entries.get(ident, {}))
        if style:
            tag, n = set_style_attrs(tag, style, css)
            changed += n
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
def browser_png(svg_path, path):
    import base64
    from pathlib import Path
    browser = (shutil.which('chromium') or shutil.which('google-chrome')
               or shutil.which('chromium-browser')
               or '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    page = Path(path).resolve().with_suffix('.html')
    data = base64.b64encode(Path(svg_path).read_bytes()).decode('ascii')
    page.write_text("""<!doctype html><body><script>
    const img=new Image();
    img.onload=()=>{
      const c=document.createElement('canvas');
      c.width=img.naturalWidth; c.height=img.naturalHeight;
      if (!c.width || !c.height || c.width*c.height>32000000) return;
      c.getContext('2d').drawImage(img,0,0);
      document.body.textContent=c.toDataURL('image/png');
    };
    img.src='data:image/svg+xml;base64,""" + data + "';</script>", encoding='utf8')
    proc = subprocess.run([browser, '--headless=new', '--disable-gpu',
        '--disable-background-networking', '--user-data-dir='+str(page.parent/'profile'),
        '--virtual-time-budget=2000', '--dump-dom', page.as_uri()],
        check=True, capture_output=True, timeout=20)
    encoded = proc.stdout.split(b'<body>data:image/png;base64,', 1)[1].split(b'<', 1)[0]
    Path(path).write_bytes(base64.b64decode(encoded, validate=True))


def render_png(svg_path, png_path, browser=False):
    import tempfile
    from pathlib import Path
    target = Path(png_path)
    target.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        engines = ['cairosvg', 'rsvg-convert', 'inkscape', 'convert']
        if browser:
            engines.append('browser')
        for engine in engines:
            path = str(Path(tmp) / (engine + '.png'))
            try:
                if engine == 'cairosvg':
                    import cairosvg
                    cairosvg.svg2png(url=svg_path, write_to=path)
                elif engine == 'browser':
                    browser_png(svg_path, path)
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


def read_assets(series_dir, figure_names=None):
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
        if f.lower().endswith('.svg') and (f not in figure_names if figure_names is not None
                                           else not f.lower().startswith('series_')):
            asset_names.add(f)
    return am, asset_names


# ------------------------------------------------------------------- asset embed
_SHAPE_RE = re.compile(r'<(rect|ellipse|circle)\b([^>]*?)/?>', re.I)
_TEXT_RE = re.compile(r'<text\b([^>]*)>(.*?)</text>', re.S)


def _attr_dict(attrs):
    d = {}
    for m in re.finditer(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(["'])(.*?)\2""", attrs, re.S):
        d[m.group(1).lower()] = m.group(3)
    return d


def _num(v):
    try:
        return float(re.sub(r'px$', '', str(v).strip(), flags=re.I))
    except Exception:
        return None


def _shape_bbox(tag, a):
    tag = tag.lower()
    if tag == 'rect':
        x, y, w, h = _num(a.get('x', '0')), _num(a.get('y', '0')), _num(a.get('width')), _num(a.get('height'))
        if None in (x, y, w, h) or w <= 0 or h <= 0:
            return None
        return (x + w / 2, y + h / 2, w, h)
    if tag == 'circle':
        cx, cy, r = _num(a.get('cx', '0')), _num(a.get('cy', '0')), _num(a.get('r'))
        if None in (cx, cy, r) or r <= 0:
            return None
        return (cx, cy, 2 * r, 2 * r)
    if tag == 'ellipse':
        cx, cy, rx, ry = _num(a.get('cx', '0')), _num(a.get('cy', '0')), _num(a.get('rx')), _num(a.get('ry'))
        if None in (cx, cy, rx, ry) or rx <= 0 or ry <= 0:
            return None
        return (cx, cy, 2 * rx, 2 * ry)
    return None


def _extract_asset_inner(asset_text):
    m = re.search(r'<svg\b[^>]*>', asset_text)
    if not m:
        return None, None, None
    end = asset_text.rfind('</svg>', m.end())
    if end < 0:
        return None, None, None
    inner = asset_text[m.end():end].strip()
    if not inner:
        return None, None, None
    # Keep the asset's local context inside the placement transform.
    from xml.etree import ElementTree
    from xml.sax.saxutils import quoteattr
    try:
        root = ElementTree.fromstring(m.group(0)[:-1] + '/>').attrib
    except ElementTree.ParseError:
        root = {}
        for am in re.finditer(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(["'])(.*?)\2""", m.group(0)):
            root.setdefault(am.group(1).lower(), am.group(3))
    # Composite opacity once across all children. Inline declarations win.
    root.update(_parse_inline_style(root.get('style', '')))
    # An independent SVG starts with solid strokes even inside a dashed host.
    root.setdefault('stroke-dasharray', 'none')
    attrs = ' '.join(k + '=' + quoteattr(root[k]) for k in
                     ('fill', 'visibility', 'transform', 'stroke', 'stroke-width',
                      'opacity', 'fill-opacity', 'stroke-opacity', 'color',
                      'stroke-linecap', 'stroke-linejoin', 'stroke-dasharray') if k in root)
    if attrs:
        inner = f'<g {attrs}>{inner}</g>'
    vb = re.search(r"""(?<![\w-])viewBox\s*=\s*(?:"([^"]*)"|'([^']*)')""", m.group(0))
    aw = ah = None
    if vb:
        try:
            raw_vb = vb.group(1) if vb.group(1) is not None else vb.group(2)
            parts = [float(p) for p in raw_vb.replace(',', ' ').split()]
            if len(parts) == 4:
                aw, ah = parts[2], parts[3]
                if parts[0] or parts[1]:
                    inner = '<g transform="translate(%g %g)">%s</g>' % (-parts[0], -parts[1], inner)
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
            left, right = str(k).strip(), str(v).strip()
            if right.endswith('.svg') and not left.endswith('.svg'):
                pairs.append((va, left))
            else:
                pairs.append((ka, right))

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
    for key in _ID_ATTRS + ('class',):
        value = attrs.get(key, '').strip()
        if value:
            return value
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
    for asset_name in sorted(asset_names):
        if asset_name.lower().endswith('.svg'):
            p = os.path.join(series_dir, asset_name)
            try:
                inner, aw, ah = _extract_asset_inner(read_text(p))
                if inner:
                    assets_cache[asset_name] = {'inner': inner, 'aw': aw, 'ah': ah}
            except Exception:
                pass

    def drawing_offsets(source, target):
        # Expat reports byte offsets, while regex spans index Unicode characters.
        from xml.parsers import expat
        parser = expat.ParserCreate()
        protected = {'defs', 'clipPath', 'mask', 'pattern', 'marker', 'symbol',
                     'filter', 'metadata', 'foreignObject', 'style', 'script'}
        stack = [False]
        offsets = set()
        groups = {}
        parents = [None]
        raw = source.encode('utf-8')
        last = pos = 0

        def start(name, attrs):
            nonlocal last, pos
            stack.append(stack[-1] or name.split(':')[-1] in protected or 'data-asset' in attrs)
            if not stack[-1]:
                index = parser.CurrentByteIndex
                pos += len(raw[last:index].decode('utf-8'))
                last = index
                offsets.add(pos)
                if parents[-1] in groups:
                    groups[parents[-1]].append(pos)
                if name == 'g' and _tag_ident(attrs) == target:
                    groups[pos] = []
            parents.append(None if stack[-1] else pos)

        def end(name):
            parents.pop()
            stack.pop()

        parser.StartElementHandler = start
        parser.EndElementHandler = end
        parser.Parse(source, True)
        return offsets, groups

    def locate_all(fig_text, asset_name, target_id):
        info = assets_cache.get(asset_name)
        if info is None or target_id is None:
            return [], None
        target = target_id.strip()
        slots = []
        eligible, groups = drawing_offsets(fig_text, target)
        # 1) 精确 id/class 匹配到叶形状
        for m in _SHAPE_RE.finditer(fig_text):
            if m.start() not in eligible:
                continue
            a = _attr_dict(m.group(2))
            if _tag_ident(a) == target:
                bbox = _shape_bbox(m.group(1), a)
                if bbox:
                    slots.append((m.start(), m.end(), m.group(0), bbox))
        # A named group may identify one anonymous drawable. Explicitly
        # named children are already handled above and must not be counted twice.
        ambiguous = 0
        for children in groups.values():
            m = _SHAPE_RE.match(fig_text, children[0]) if len(children) == 1 else None
            if m:
                attrs = _attr_dict(m.group(2))
                ident = _tag_ident(attrs)
                bbox = _shape_bbox(m.group(1), attrs)
                if bbox and ident == target:
                    continue
                if bbox and not ident:
                    slots.append((m.start(), m.end(), m.group(), bbox))
                    continue
            ambiguous += 1
        if slots or groups:
            issue = None
            if ambiguous:
                issue = {'status': 'unlocated', 'detail': f'ambiguous group placeholder x{ambiguous}'}
            return sorted(slots), issue
        replacement = None
        # 2) text 标注 -> 前最近的叶形状
        if replacement is None:
            text_positions = []
            for m in _TEXT_RE.finditer(fig_text):
                if m.start() not in eligible:
                    continue
                label = _text_inner(m.group(2))
                if label == target:
                    text_positions.append(m.start())
            if text_positions:
                nearest = None
                for sm in _SHAPE_RE.finditer(fig_text):
                    if sm.start() not in eligible:
                        continue
                    # Match.end() is exclusive, including in minified SVG.
                    if sm.end() > text_positions[0]:
                        break
                    a = _attr_dict(sm.group(2))
                    bbox = _shape_bbox(sm.group(1), a)
                    if bbox:
                        nearest = (sm.start(), sm.end(), sm.group(0), bbox)
                if nearest:
                    replacement = nearest
        if replacement is None:
            return [], {'status': 'unlocated', 'detail': 'target identifier not matched reliably'}
        return [replacement], None

    def place(fig_text, asset_name, replacement):
        info = assets_cache[asset_name]
        s, e, _, (cx, cy, w, h) = replacement
        aw, ah = info['aw'], info['ah']
        if not aw or not ah or aw <= 0 or ah <= 0:
            return fig_text, {'status': 'skipped', 'detail': 'asset viewBox 缺失，无尺寸可缩放'}
        scale = min(w / aw, h / ah)
        tx = cx - aw * scale / 2
        ty = cy - ah * scale / 2
        wrapper = ('<g data-asset="%s" transform="translate(%g %g) scale(%g)">%s</g>'
                   % (asset_name, tx, ty, scale, scope_asset_ids(info['inner'], fig_text)))
        # Preserve host references and apply placement outside the asset fit.
        host = replacement[2]
        metadata = ''
        if not host.rstrip().endswith('/>'):
            # Keep plain accessible labels on the host, outside the fit transform.
            label = r"""<(title|desc)(?:\s+[^<>]*?)?>[^<]*</\2\s*>"""
            close = re.match(r'\s*((?:' + label + r'\s*)*)</' +
                             re.escape(host[1:].split()[0]) + r'\s*>', fig_text[e:])
            if not close:
                return fig_text, {'status': 'skipped', 'detail': 'nonempty placeholder'}
            metadata = close.group(1)
            e += close.end()
        outer = re.findall(r"""\s(?:id|transform|clip-path|mask|opacity)\s*=\s*(?:"[^"]*"|'[^']*')""", host)
        if outer or metadata:
            wrapper = '<g' + ''.join(outer) + '>' + metadata + wrapper + '</g>'
        return fig_text[:s] + wrapper + fig_text[e:], {
            'status': 'embedded',
            'detail': 'replaced %s with asset %s at (%.1f,%.1f)' % (replacement[2][:16], asset_name, cx, cy)}

    for asset_name, target_id in pairs:
        for fname in figures:
            slots, issue = locate_all(figures[fname], asset_name, target_id)
            results = [issue] if issue else []
            # Offsets refer to the original markup. Keep the log in document order.
            for slot in reversed(slots):
                figures[fname], res = place(figures[fname], asset_name, slot)
                results.append(res)
            for res in reversed(results):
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
    rules.id_priority = set()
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
                if re.fullmatch(r'#[A-Za-z_][\w-]*', sel):
                    rules.id_priority.update((sel[1:], k) for k, val in props.items()
                                             if re.search(r'!\s*important\s*$', val, re.I))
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
    """普通声明按内联、类规则、展示属性的顺序取值。"""
    sm = _style_field(attrs, 'style')
    if sm:
        inline = _parse_inline_style(sm.group(2))
        if name in inline:
            return inline[name]
    value = _class_css_value(attrs, css_rules, name)
    if value is not None:
        return value
    m = _style_field(attrs, name)
    return m.group(2) if m else None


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


def _paint_key(value):
    return paint_parts(value) if is_color(value) else (value, None)


def _protected_paint(value):
    # A hollow marker or paint server is not a competing solid colour.
    return bool(value and re.match(r'^(?:none$|url\s*\()', value.strip(), re.I))


def _vote_paint(values, palette):
    import collections
    # Count equivalent pigments together, retaining the first original spelling.
    pool = [v for v in values if _paint_key(v) in palette] or values
    winner = collections.Counter(map(_paint_key, pool)).most_common(1)[0][0]
    return next(v for v in pool if _paint_key(v) == winner)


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


def _role_of_tag(tag):
    """元素自身 data-series-role 精确原文；缺省返回 None（不折叠大小写、不读 aria-label）。"""
    m = re.search(r"""\sdata-series-role\s*=\s*(["'])(.*?)\1""", tag)
    return m.group(2) if m else None


def _role_groups(flat, tag_of, min_figures=2):
    """按元素自身 data-series-role 精确值分组；默认返回跨 ≥2 张图的分组。"""
    groups = {}
    for fname, rec in flat:
        groups.setdefault(_role_of_tag(tag_of(rec)), []).append((fname, rec))
    for group in groups.values():
        if len({fname for fname, _ in group}) < min_figures:
            continue
        yield group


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
    pal_norm = {_paint_key(c) for c in palette if is_color(c)}
    global_ff = spec.get("font_family")

    enlargements = {}
    pending = {}  # (fname, start, end) -> {'token': 原始开标签, 'style': {attr: value}}
    n = 0

    def most_common(items):
        return collections.Counter(items).most_common(1)[0][0]

    def canon_color(vals, label, obj_attr=None):
        if obj_attr and any(map(_protected_paint, vals)):
            return None
        vals = [v for v in vals if v is not None and str(v).lower() != 'none']
        if not vals:
            return None
        if obj_attr:
            obj = obj_styles.get(label)
            if isinstance(obj, dict) and is_color(obj.get(obj_attr)):
                return obj[obj_attr]
        # Different opacity levels may encode data. Do not vote them away.
        if len({paint_parts(v)[1] for v in vals}) > 1:
            return None
        return _vote_paint(vals, pal_norm)

    def text_open_tag(tm):
        return '<text' + tm.group(1) + '>'

    def queue(fname, ss, se, token, attr, val):
        # 同一元素的多处属性改动合并成一条编辑，避免「改 fill 的编辑被改 stroke 的编辑覆写」这类错位
        key = (fname, ss, se)
        ent = pending.setdefault(key, {'token': token, 'style': {}})
        ent['style'][attr] = val

    for label, byfig in label_occ.items():
        flat_all = [(fname, v) for fname, lst in byfig.items() for v in lst]
        # 按形状自身的 data-series-role 精确值分组：同 ID/同名跨角色不互改样式；
        # 缺省 role 自成一组，保留无 role 的 v8 行为。
        for flat in _role_groups(flat_all, lambda rec: rec['shape'][0].group(0), 1):
            # A shared caption does not imply a shared scientific identity.
            # Keep typography common, but vote on paint only within each identity.
            identities = {}
            for fname, rec in flat:
                tag = rec['shape'][0].group(0)
                ident = element_identity(tag)
                fields = _attr_dict(tag)
                link = fields.get('data-id', '').strip()
                if link:
                    # Link across document-local IDs only for unconfigured objects.
                    scoped = (spec.get('role_styles') or {}).get(_role_of_tag(tag), {})
                    keys = [ident, *fields.get('class', '').split()]
                    if fields.get('id') not in scoped and not any(k in obj_styles for k in keys):
                        ident = ('data-id', link)
                identities.setdefault(ident, []).append((fname, rec))
            for ident, members in identities.items():
                count = len({name for name, _ in members})
                key = None
                if isinstance(ident, tuple) and count == len(members) and label not in obj_styles:
                    role = _role_of_tag(members[0][1]['shape'][0].group(0))
                    key = json.dumps([label, role, ident[1]], ensure_ascii=False)
                for index, attr in ((1, 'fill'), (2, 'stroke')):
                    values = [rec['shape'][index] for _, rec in members]
                    field = 'linked_fills' if attr == 'fill' else 'linked_strokes'
                    # A missing or disabled stroke is intentional, not a colour vote.
                    if key and attr == 'stroke' and not all(map(is_color, values)):
                        continue
                    saved = (spec.get(field) or {}).get(key) if key else None
                    if is_color(saved) and all(is_color(v) and paint_parts(v)[1] == paint_parts(saved)[1] for v in values):
                        canon = saved
                    elif count < 2:
                        continue
                    elif len({_norm(v) for v in values}) < 2:
                        # An unchanged series still supplies a reusable reference.
                        if key and all(map(is_color, values)):
                            spec.setdefault(field, {}).setdefault(key, values[0])
                        continue
                    else:
                        canon = canon_color(values, label, attr)
                        if (key and all(map(is_color, values)) and is_color(canon)
                                and sum(_paint_key(v) == _paint_key(canon) for v in values) > count / 2):
                            spec.setdefault(field, {}).setdefault(key, canon)
                    if canon:
                        for fname, rec in members:
                            shape = rec['shape']
                            if _norm(shape[index]) != _norm(canon):
                                queue(fname, shape[3], shape[4], shape[0].group(0), attr, canon)

            if len({name for name, _ in flat}) < 2:
                continue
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
    pal_norm = {_paint_key(c) for c in palette if is_color(c)}
    global_sw = spec.get("stroke_width")
    global_dash = spec.get("stroke_dasharray")

    pending = {}
    n = 0

    def most_common(items):
        return collections.Counter(items).most_common(1)[0][0]

    def canon_color(vals, key, attr):
        if any(map(_protected_paint, vals)):
            return None
        vals = [v for v in vals if v is not None and str(v).lower() != 'none']
        if not vals:
            return None
        obj = obj_styles.get(key)
        if isinstance(obj, dict) and is_color(obj.get(attr)):
            return obj[attr]
        # Different opacity levels may encode data. Do not vote them away.
        if len({paint_parts(v)[1] for v in vals}) > 1:
            return None
        return _vote_paint(vals, pal_norm)

    def queue(fname, ss, se, token, attr, val):
        key = (fname, ss, se)
        ent = pending.setdefault(key, {'token': token, 'style': {}})
        ent['style'][attr] = val

    for ident, byfig in occ.items():
        if len(byfig) < 2:
            continue
        flat_all = [(fname, rec) for fname, recs in byfig.items() for rec in recs]
        role_count = len({_role_of_tag(rec[2]) for _, rec in flat_all})
        # A role can occur in just one panel. Learn only unambiguous contrasts.
        if global_dash is None and role_count > 1 and len(flat_all) == len(byfig):
            patterns = {}
            ids = set()
            for _, rec in flat_all:
                role = _role_of_tag(rec[2])
                match = re.search(r'\sid="([^"]+)"', rec[2])
                if not role or not match or not rec[6]:
                    break
                ids.add(match[1])
                if patterns.setdefault(role, rec[6]) != rec[6]:
                    break
            else:
                if len(ids) == 1 and len(set(patterns.values())) > 1:
                    key = ids.pop()
                    for role, dash in patterns.items():
                        scoped = spec.setdefault("role_styles", {}).setdefault(role, {})
                        scoped.setdefault(key, {}).setdefault("stroke-dasharray", dash)
        # 按元素自身 data-series-role 精确值分组：同 ID 跨角色不互改 fill/stroke/线宽/虚实线；
        # 缺省 role 自成一组，保留无 role 的 v8 行为。
        for flat in _role_groups(flat_all, lambda rec: rec[2]):
            fills = [v[3] for _, v in flat]
            if len({_norm(f) for f in fills}) >= 2:
                canon = canon_color(fills, ident, 'fill')
                if canon:
                    for fname, v in flat:
                        if _norm(v[3]) != _norm(canon):
                            queue(fname, v[0], v[1], v[2], 'fill', canon)
                    # Persist only unambiguous, repeated stable IDs with a real majority;
                    # never export a generic ID for a mixed-role batch.
                    if ((role_count == 1 or _role_of_tag(flat[0][1][2]) is not None)
                            and isinstance(obj_styles, dict) and is_color(canon)
                            and sum(_paint_key(f) == _paint_key(canon) for f in fills) > len(flat) / 2
                            and len(flat) == len({fname for fname, _ in flat})
                            and all(re.search(r'\sid="' + re.escape(ident) + '"', rec[2])
                                    for _, rec in flat)):
                        role = _role_of_tag(flat[0][1][2])
                        if role is not None:
                            ids = {re.search(r'\sid="([^"]+)"', rec[2])[1] for _, rec in flat}
                            if len(ids) == 1:
                                by_id = spec.setdefault("role_styles", {}).setdefault(role, {})
                                by_id.setdefault(ids.pop(), {}).setdefault("fill", canon)
                            styles = None
                        else:
                            styles = spec.setdefault("object_styles", {})
                        if isinstance(styles, dict):
                            key = ident
                            entry = styles.setdefault(key, {})
                            if isinstance(entry, dict):
                                entry.setdefault("fill", canon)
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
    if isinstance(contract, list):
        return [name for name in contract if isinstance(name, str)]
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
        listed = isinstance(contract, list)
        schema = {} if listed else contract.get('properties', contract)
        declaration = schema.get(fname) if isinstance(schema, dict) else None
        kind = declaration.get('type') if isinstance(declaration, dict) else declaration
        if fname.lower() == 'figures':
            val = svg_files
        if key in ('style_config', 'asset_map') and (listed or kind in ('string', 'path', 'filename')):
            path = key + '.json'
            val = path if path in produced else None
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
    ap.add_argument('--require-png', action='store_true', help='任务要求每张图提供 PNG')
    ap.add_argument('--series', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--spec', default=None)
    ap.add_argument('--figures', nargs='+', help='本批全部图稿的文件名，不含素材。其余 SVG 视作候选素材')
    args = ap.parse_args()
    if args.spec and not os.path.isfile(args.spec):
        ap.error('指定的样式配置不存在: ' + args.spec)
    if args.figures:
        available = set(os.listdir(args.series))
        stems = set()
        for name in args.figures:
            stem, ext = os.path.splitext(name)
            if (name not in available or ext.lower() != '.svg'
                    or not os.path.isfile(os.path.join(args.series, name))):
                ap.error('图稿必须是系列目录中的 SVG 文件名: ' + name)
            if stem in stems:
                ap.error('图稿或预览文件名重复: ' + name)
            stems.add(stem)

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

    series_svgs = ([os.path.join(args.series, name) for name in args.figures]
                   if args.figures else locate_series_svgs(args.series))
    if not series_svgs:
        report["errors"].append("未发现任何系列 SVG")
    am, asset_names = read_assets(args.series, args.figures)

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
        new_text, n_obj = apply_object_styles(new_text, spec.get("object_styles"), spec.get("role_styles"))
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
        required_png = args.require_png or any(str(k).lower() in ('png_files', 'previews')
                                                for k in contract_fields(contract))
        if render_png(out_svg, os.path.join(args.out, png_name), browser=required_png):
            produced.append(png_name)
            report["steps"].append(f"{name} -> {png_name} (rendered)")
        else:
            if required_png:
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
    print(json.dumps(result_json, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
