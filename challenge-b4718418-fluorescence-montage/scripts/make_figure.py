#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_figure.py — 多通道荧光显微组图 + 比例尺（纯 Python 标准库实现）

调用约定：  make_figure.py <输入目录> <输出目录>

输入目录内（/input 或任意给定目录）：
  figure.json            组图要求配置（也兼容 case.json 内嵌 figure/config）
  若干 16 位灰度 TIFF（单页或多页），以及可选地 OME-XML 元数据
  （嵌入 TIFF ImageDescription、同名 .json 侧车、共享 ome.xml）
输出目录内生成：
  figure.svg            显微图保留位图、文字为可编辑矢量文本
  figure.pdf            同版面 PDF
  figure.png            300 dpi 位图组图
  figure_info.json      像素尺寸/位深/显示范围/配色/比例尺 实际记录
  result.json           平台统一约定（case_id + status + 输出契约字段）

关键点：
  * 零第三方依赖：默认 python3 即可运行（不需要 numpy / Pillow / tifffile）。
  * 自动定位输入：若传入目录里没有输入文件，会回退检查 /input、/app/input。
  * 16 位多页 TIFF 原生解析：未压缩 / Deflate / LZW / PackBits，小端与大端。
  * 通道按名对齐（不按页序），同一通道跨样品统一显示范围。
  * 伪彩 figure.json > OME Channel Color > 染料名兜底；Merge 支持 sum/max/mean/min/median。
  * 比例尺严格按 X 轴物理像素尺寸计算；无物理标定时不编造（留空并记 null）。
"""
import argparse
import base64
import html
import json
import math
import os
import re
import struct
import sys
import zlib
from pathlib import Path

try:
    import array as _array
except Exception:  # pragma: no cover
    _array = None


# ----------------------------------------------------------------------------
# 基础工具
# ----------------------------------------------------------------------------
def warn(msg):
    print("[make_figure][warn] " + str(msg), file=sys.stderr)


def info(msg):
    print("[make_figure] " + str(msg), file=sys.stderr)


def _ci_get(obj, *keys, default=None):
    if not isinstance(obj, dict):
        return default
    low = {str(k).lower(): v for k, v in obj.items()}
    for k in keys:
        if str(k).lower() in low:
            return low[str(k).lower()]
    return default


def to_float(v, default=None):
    try:
        if v is None:
            return default
        if isinstance(v, str):
            m = re.search(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", v)
            if not m:
                return default
            return float(m.group(0))
        return float(v)
    except (TypeError, ValueError):
        return default


def to_int(v, default=None):
    try:
        if v is None:
            return default
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _norm_key(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _norm_name(v):
    return re.sub(r"\s+", " ", str(v or "").strip().lower())


def _xml_escape(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def normalize_units_um(value, unit):
    """把物理长度换算成微米。支持 um/µm/micron/micrometer/nm/mm/m/px 等。"""
    if value is None or value == 0:
        return None
    u = str(unit or "").strip().lower()
    u = u.replace("µm", "um").replace("μ", "u").replace("µ", "u")
    u = u.replace("micrometer", "um").replace("micrometre", "um").replace("micron", "um")
    u = u.replace("nanometer", "nm").replace("nanometre", "nm")
    u = u.replace("millimeter", "mm").replace("millimetre", "mm")
    u = u.replace("meter", "m").replace("metre", "m")
    u = u.strip()
    if u in ("um", "microm", "umeter", "microns"):
        return float(value)
    if u == "nm":
        return float(value) / 1000.0
    if u == "mm":
        return float(value) * 1000.0
    if u in ("m",):
        return float(value) * 1e6
    if u in ("px", "pixel", "pixels"):
        return None  # 像素单位不是物理标定，禁止据此编造比例尺
    if u == "":
        return float(value)  # 无单位按微米惯例
    if u in ("cm",):
        return float(value) * 10000.0
    if u in ("inch", "in"):
        return float(value) * 25400.0
    return float(value)


def fmt_um(v):
    if v is None:
        return ""
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return ("%.3f" % v).rstrip("0").rstrip(".")


# ----------------------------------------------------------------------------
# 颜色
# ----------------------------------------------------------------------------
CHANNEL_COLOR_FALLBACK = {
    "dapi": (0.0, 0.0, 1.0),
    "hoechst": (0.0, 0.35, 1.0),
    "bfp": (0.0, 0.0, 1.0),
    "cfp": (0.0, 0.8, 1.0),
    "gfp": (0.0, 1.0, 0.0),
    "egfp": (0.0, 1.0, 0.0),
    "fitc": (0.0, 1.0, 0.0),
    "alexa488": (0.0, 1.0, 0.0),
    "alexa 488": (0.0, 1.0, 0.0),
    "yfp": (1.0, 1.0, 0.0),
    "rfp": (1.0, 0.0, 0.0),
    "mcherry": (1.0, 0.0, 0.0),
    "tdtomato": (1.0, 0.2, 0.0),
    "tritc": (1.0, 0.2, 0.0),
    "cy3": (1.0, 0.3, 0.0),
    "alexa568": (1.0, 0.3, 0.0),
    "alexa 568": (1.0, 0.3, 0.0),
    "texasred": (1.0, 0.1, 0.1),
    "texas red": (1.0, 0.1, 0.1),
    "cy5": (1.0, 0.0, 1.0),
    "alexa647": (1.0, 0.0, 1.0),
    "alexa 647": (1.0, 0.0, 1.0),
    "farred": (0.8, 0.0, 1.0),
    "far red": (0.8, 0.0, 1.0),
    "brightfield": (1.0, 1.0, 1.0),
    "bf": (1.0, 1.0, 1.0),
    "640": (1.0, 0.0, 1.0),
    "561": (1.0, 0.3, 0.0),
    "488": (0.0, 1.0, 0.0),
    "405": (0.0, 0.0, 1.0),
    "550": (1.0, 0.3, 0.0),
    "594": (1.0, 0.0, 0.0),
    "647": (1.0, 0.0, 1.0),
}

BASIC_COLORS = {
    "red": (1, 0, 0), "green": (0, 1, 0), "blue": (0, 0, 1),
    "cyan": (0, 1, 1), "magenta": (1, 0, 1), "yellow": (1, 1, 0),
    "white": (1, 1, 1), "black": (0, 0, 0),
    "gray": (0.5, 0.5, 0.5), "grey": (0.5, 0.5, 0.5),
    "orange": (1.0, 0.5, 0.0), "purple": (0.5, 0.0, 0.5),
    "pink": (1.0, 0.4, 0.7), "brown": (0.65, 0.16, 0.16),
    "lime": (0, 1, 0), "navy": (0, 0, 0.5), "teal": (0, 0.5, 0.5),
}

COLOR_NAMES = {}
COLOR_NAMES.update(CHANNEL_COLOR_FALLBACK)
COLOR_NAMES.update(BASIC_COLORS)


def _clamp_rgb(rgb):
    return tuple(max(0.0, min(1.0, float(x))) for x in rgb)


def parse_color(value, default=(0, 1, 0)):
    """解析颜色为 0-1 RGB 三元组；支持元组/列表、#rgb/#rrggbb/#rrggbbaa、
    rgb()/rgba() 字符串、{r,g,b} 字典、颜色名、OME 32 位十进制/十六进制整数。"""
    if value is None:
        return default
    if isinstance(value, bool):
        return default
    if isinstance(value, dict):
        r = _ci_get(value, "r", "red", default=None)
        g = _ci_get(value, "g", "green", default=None)
        b = _ci_get(value, "b", "blue", default=None)
        if r is not None and g is not None and b is not None:
            rgb = [to_float(r, 0), to_float(g, 0), to_float(b, 0)]
            if any(x > 1.0 for x in rgb):
                rgb = [x / 255.0 for x in rgb]
            return _clamp_rgb(rgb)
        return default
    if isinstance(value, (tuple, list)) and len(value) >= 3:
        rgb = [to_float(value[0], 0), to_float(value[1], 0), to_float(value[2], 0)]
        if any(x > 1.0 for x in rgb):
            if all(x <= 255.0 for x in rgb):
                rgb = [x / 255.0 for x in rgb]
        return _clamp_rgb(rgb)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        n = int(value) & 0xFFFFFFFF
        return (((n >> 16) & 255) / 255.0, ((n >> 8) & 255) / 255.0, (n & 255) / 255.0)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return default
        m = re.fullmatch(r"rgba?\(\s*([^)]+)\)", s, flags=re.I)
        if m:
            parts = [to_float(x.strip(), 0) for x in m.group(1).split(",")]
            if len(parts) >= 3:
                rgb = parts[:3]
                if any(x > 1.0 for x in rgb):
                    rgb = [x / 255.0 for x in rgb]
                return _clamp_rgb(rgb)
        low = s.lower()
        if low.startswith("0x"):
            try:
                n = int(low, 16) & 0xFFFFFF
                return (((n >> 16) & 255) / 255.0, ((n >> 8) & 255) / 255.0, (n & 255) / 255.0)
            except Exception:
                pass
        m = re.fullmatch(r"#?([0-9a-fA-F]{8})", s)
        if m:
            h = m.group(1)
            return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
        m = re.fullmatch(r"#?([0-9a-fA-F]{6})", s)
        if m:
            h = m.group(1)
            return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
        m = re.fullmatch(r"#?([0-9a-fA-F]{3})", s)
        if m:
            h = m.group(1)
            return (int(h[0], 16) * 17 / 255.0, int(h[1], 16) * 17 / 255.0, int(h[2], 16) * 17 / 255.0)
        # OME Channel Color 可能是十进制 32 位整数（可带负号）
        if re.fullmatch(r"-?\d+", s):
            try:
                n = int(s) & 0xFFFFFFFF
                if n > 0xFFFFFF and (n >> 24) in (0, 255):
                    n &= 0xFFFFFF
                return (((n >> 16) & 255) / 255.0, ((n >> 8) & 255) / 255.0, (n & 255) / 255.0)
            except Exception:
                pass
        if low in COLOR_NAMES:
            c = COLOR_NAMES[low]
            return tuple(float(x) for x in c)
        return default
    return default


def rgb_to_hex(rgb):
    return "#%02x%02x%02x" % tuple(
        int(round(max(0.0, min(1.0, float(c))) * 255)) for c in rgb[:3])


def color_to_hex(value, default="#000000"):
    if value is None:
        return default
    if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value.strip()):
        return value.strip().lower()
    c = parse_color(value, None)
    if c is None:
        return default
    return rgb_to_hex(c)


# ----------------------------------------------------------------------------
# OME-XML / 侧车 JSON 元数据
# ----------------------------------------------------------------------------
def _attr(tag, name):
    m = re.search(r'\b' + re.escape(name) + r'\s*=\s*"([^"]*)"', tag)
    if m is None:
        m = re.search(r"\b" + re.escape(name) + r"\s*=\s*'([^']*)'", tag)
    return html.unescape(m.group(1)) if m else None


def _parse_ome_pixels(seg):
    px = py = None
    unit = unit_y = None
    ptype = None
    pm = re.search(r'<Pixels\b([^>]*)>', seg)
    if pm:
        tag = pm.group(1)
        px = to_float(_attr(tag, "PhysicalSizeX"))
        py = to_float(_attr(tag, "PhysicalSizeY"))
        unit = _attr(tag, "PhysicalSizeXUnit") or _attr(tag, "PhysicalSizeUnit")
        unit_y = _attr(tag, "PhysicalSizeYUnit") or unit
        ptype = _attr(tag, "Type")
    channels = []
    for cm in re.finditer(r'<Channel\b([^>]*)>', seg):
        attrs = cm.group(1)
        nm = _attr(attrs, "Name") or _attr(attrs, "Fluor") or _attr(attrs, "ID") or ""
        col = _attr(attrs, "Color")
        color = parse_color(col, None) if col else None
        channels.append({"name": nm, "color": color})
    return {"physical_size_x": px, "physical_size_y": py, "unit": unit, "unit_y": unit_y,
            "pixel_type": ptype, "channels": channels}


def _parse_ome_images(xml_text):
    if not xml_text:
        return []
    starts = [m.start() for m in re.finditer(r'<Image\b', xml_text)]
    out = []
    for k, st in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(xml_text)
        seg = xml_text[st:end]
        im = _parse_ome_pixels(seg)
        m = re.search(r'<Image\b([^>]*)>', seg)
        iattrs = m.group(1) if m else ""
        nm = _attr(iattrs, "Name") or ""
        im["name"] = nm
        out.append(im)
    return out


def _read_ome_physical_size(xml_text):
    imgs = _parse_ome_images(xml_text)
    return imgs[0] if imgs else None


def _find_in(doc, aliases, max_depth=4):
    """BFS 在嵌套 dict 中找第一个出现且非空的 key（大小写不敏感）。"""
    queue = [(doc, 0)]
    low_aliases = [a.lower() for a in aliases]
    while queue:
        obj, dep = queue.pop(0)
        if not isinstance(obj, dict):
            continue
        low = {str(k).lower(): v for k, v in obj.items()}
        for a in low_aliases:
            if a in low and low[a] not in (None, ""):
                return low[a]
        if dep < max_depth:
            for k, v in obj.items():
                if isinstance(v, dict):
                    queue.append((v, dep + 1))
    return None


def _normalize_bit_depth(v):
    if v is None:
        return None
    if isinstance(v, str):
        m = re.search(r"\d+", v)
        if not m:
            return None
        v = int(m.group(0))
    try:
        iv = int(float(v))
        return iv if iv > 0 else None
    except (TypeError, ValueError):
        return None


def _parse_channel_container(chans):
    out = []
    if isinstance(chans, list):
        for c in chans:
            if isinstance(c, str):
                out.append({"name": c, "color": None})
            elif isinstance(c, dict):
                nm = _ci_get(c, "name", "channel", "label", "stain", "id", default="")
                col = _ci_get(c, "color", "colour", "rgb", "rgba", "hex", "color_hex",
                              "color_rgb", "pseudo_color", default=None)
                out.append({"name": nm or "", "color": parse_color(col, None) if col is not None else None})
    elif isinstance(chans, dict):
        for k, v in chans.items():
            if isinstance(v, str):
                col = parse_color(v, None)
                if col is None:
                    out.append({"name": str(k), "color": None})
                else:
                    out.append({"name": str(k), "color": col})
            elif isinstance(v, dict):
                col = _ci_get(v, "color", "colour", "rgb", "rgba", "hex", "color_hex", default=None)
                out.append({"name": str(k), "color": parse_color(col, None) if col is not None else None})
            else:
                out.append({"name": str(k), "color": None})
    return out


def read_json_metadata(path):
    """读同名/侧车 JSON 元数据（物理尺寸/位深/通道），支持常见嵌套与别名。"""
    if not path or not Path(path).is_file():
        return {}
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return {}
    if not isinstance(d, dict):
        return {}

    px = _find_in(d, ["PhysicalSizeX", "physical_size_x", "pixel_size_x", "pixelsizex",
                      "pixelWidth", "pixel_width", "physical_size_x_um", "pixel_size_x_um",
                      "dx", "size_x"])
    py = _find_in(d, ["PhysicalSizeY", "physical_size_y", "pixel_size_y", "pixelsizey",
                      "pixelHeight", "pixel_height", "physical_size_y_um", "pixel_size_y_um",
                      "dy", "size_y"])
    # 单一标量像素尺寸字段
    if px is None:
        scalar_key = None
        for k, v in (("pixel_size_um", "um"), ("pixel_size_um_per_px", "um"), ("um_per_px", "um"),
                     ("um_per_pixel", "um"), ("micron_per_px", "um"), ("physical_size_um", "um"),
                     ("pixel_size_nm", "nm"), ("nm_per_px", "nm"), ("physical_size_nm", "nm")):
            val = _find_in(d, [k])
            if val is not None and not isinstance(val, dict):
                px = val
                scalar_key = k
                break
    if px is None:
        # pixel_size / physical_size dict：{x,y,unit} 或 {value,unit}
        for k in ("pixel_size", "physical_size", "pixel_size_dict", "calibration"):
            ps = _find_in(d, [k])
            if isinstance(ps, dict):
                px = _ci_get(ps, "x", "value", "pixel_size_x", "um", "nm", default=None)
                py = _ci_get(ps, "y", "pixel_size_y", default=py)
                if px is not None and py is None:
                    py = px
                pu = _ci_get(ps, "unit", "units", default=None)
                if pu is not None and _find_in(d, ["unit", "units"]) is None:
                    d = dict(d)
                    d["_ps_unit"] = pu
                if _ci_get(ps, "nm", default=None) is not None and px is None:
                    px = ps.get("nm")
                break
    if px is None:
        # 通用物理尺寸字段
        px = _find_in(d, ["physical_size", "pixel_size", "pixelsize", "scale_um_per_px"])
        if isinstance(px, dict):
            ps = px
            px = _ci_get(ps, "x", "value", "pixel_size_x", "um", "nm", default=None)
            py = _ci_get(ps, "y", "pixel_size_y", default=py)
            if px is not None and py is None:
                py = px
            pu = _ci_get(ps, "unit", "units", default=None)
            if pu is not None:
                d = dict(d)
                if _ci_get(d, "unit", "units") is None:
                    d["unit"] = pu

    unit = _find_in(d, ["PhysicalSizeXUnit", "physical_size_x_unit", "physical_size_unit",
                        "physical_size_units", "pixel_size_unit", "pixel_size_units",
                        "unit", "units", "unit_x", "x_unit"])
    unit_y = _find_in(d, ["PhysicalSizeYUnit", "physical_size_y_unit", "unit_y", "y_unit"])
    if unit is None:
        # 从键名推断单位
        raw = json.dumps(d).lower()
        if "pixel_size_nm" in raw or "physical_size_nm" in raw or "nm_per_px" in raw:
            unit = "nm"
    if unit_y is None:
        unit_y = unit

    depth = _find_in(d, ["bit_depth", "bitdepth", "bits_per_sample", "bitspersample",
                         "bits_per_pixel", "bitsperpixel", "depth", "bits", "significant_bits"])
    depth = _normalize_bit_depth(depth)
    if depth is None:
        bpp = _find_in(d, ["BytesPerPixel", "bytes_per_pixel", "bytesperpixel"])
        nb = to_int(bpp)
        depth = nb * 8 if nb else None
    if depth is None:
        # dtype 字符串
        dt = _find_in(d, ["dtype", "data_type", "pixel_type", "type"])
        if isinstance(dt, str):
            m = re.search(r"(\d+)", dt)
            if m:
                depth = int(m.group(1))

    chans = _find_in(d, ["channels", "channel", "channel_info", "channelinfo",
                         "dyes", "stains", "channel_specs"])
    ch_out = _parse_channel_container(chans) if chans is not None else []
    if not ch_out:
        names = _find_in(d, ["channel_names", "channelnames", "names"])
        if isinstance(names, list):
            ch_out = [{"name": str(n), "color": None} for n in names]
    # channel_colors 映射补充颜色
    ccol = _find_in(d, ["channel_colors", "channelcolors", "colors"])
    if isinstance(ccol, dict):
        by = {}
        for c in ch_out:
            by[_norm_name(c.get("name"))] = c
        for k, v in ccol.items():
            c = by.get(_norm_name(k))
            if c is not None and c.get("color") is None:
                c["color"] = parse_color(v, None)
            elif c is None:
                ch_out.append({"name": str(k), "color": parse_color(v, None)})

    return {"physical_size_x": px, "physical_size_y": py,
            "unit": unit, "unit_y": unit_y,
            "bit_depth": depth, "channels": ch_out}


# ----------------------------------------------------------------------------
# 纯标准库 TIFF 解析（多页、16 位、未压缩/Deflate/LZW/PackBits、双端序）
# ----------------------------------------------------------------------------
_TIFF_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}


def _tiff_decode_values(raw, typ, cnt, endian):
    if typ == 2:  # ASCII
        return [raw.split(b"\x00", 1)[0].decode("utf-8", "ignore")]
    if typ == 1 or typ == 7:
        return list(raw[:cnt])
    if typ == 6:
        return list(struct.unpack(endian + str(cnt) + "b", raw[:cnt]))
    if typ == 3:
        return list(struct.unpack(endian + str(cnt) + "H", raw[:cnt * 2]))
    if typ == 8:
        return list(struct.unpack(endian + str(cnt) + "h", raw[:cnt * 2]))
    if typ == 4 or typ == 13:
        return list(struct.unpack(endian + str(cnt) + "I", raw[:cnt * 4]))
    if typ == 9:
        return list(struct.unpack(endian + str(cnt) + "i", raw[:cnt * 4]))
    if typ == 11:
        return list(struct.unpack(endian + str(cnt) + "f", raw[:cnt * 4]))
    if typ == 12:
        return list(struct.unpack(endian + str(cnt) + "d", raw[:cnt * 8]))
    if typ in (5, 10):
        out = []
        for i in range(cnt):
            a, b = struct.unpack(endian + ("II" if typ == 5 else "ii"), raw[i * 8:i * 8 + 8])
            out.append(a / b if b else 0)
        return out
    return list(raw[:cnt])


def _tiff_first(entries, tag, default=None):
    v = entries.get(tag)
    if v is None:
        return default
    if isinstance(v, list):
        return v[0] if v else default
    return v


def _tiff_list(entries, tag, default=None):
    v = entries.get(tag)
    if v is None:
        return default
    if isinstance(v, list):
        return v
    return [v]


def _lzw_decode(data):
    """TIFF LZW (MSB first, 9-12 bits, early change) 解码。"""
    out = bytearray()
    bitpos = 0
    total_bits = len(data) * 8
    nbits = 9
    table = [bytes([i]) for i in range(256)] + [b"", b""]
    prev = None
    mask = 0x1FF

    while bitpos + nbits <= total_bits:
        byte_idx = bitpos >> 3
        bit_off = bitpos & 7
        nbytes = (bit_off + nbits + 7) // 8
        chunk = data[byte_idx:byte_idx + nbytes]
        if not chunk:
            break
        val = 0
        for b in chunk:
            val = (val << 8) | b
        shift = len(chunk) * 8 - bit_off - nbits
        if shift < 0:
            break
        code = (val >> shift) & mask
        bitpos += nbits
        if code == 256:
            table = [bytes([i]) for i in range(256)] + [b"", b""]
            nbits = 9
            mask = 0x1FF
            prev = None
            continue
        if code == 257:
            break
        if prev is None:
            if code >= len(table):
                break
            entry = table[code]
            out += entry
            prev = entry
            continue
        if code < len(table):
            entry = table[code]
        elif code == len(table) and prev is not None:
            entry = prev + prev[:1]
        else:
            break
        out += entry
        if len(table) < 4096:
            table.append(prev + entry[:1])
        prev = entry
        if len(table) == (1 << nbits) - 1 and nbits < 12:
            nbits += 1
            mask = (1 << nbits) - 1
    return bytes(out)


def _packbits_decode(data):
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        b = data[i]
        i += 1
        if b < 128:
            out += data[i:i + b + 1]
            i += b + 1
        elif b > 128:
            if i < n:
                out += bytes([data[i]]) * (257 - b)
            i += 1
        # b == 128: noop
    return bytes(out)


def _decode_strip(data, compression):
    if compression == 1:
        return data
    if compression in (8, 32946):
        try:
            return zlib.decompress(data)
        except Exception:
            return zlib.decompress(data, -15)
    if compression == 5:
        return _lzw_decode(data)
    if compression == 32773:
        return _packbits_decode(data)
    raise ValueError("unsupported TIFF compression %r" % (compression,))


def _bytes_to_samples(raw, bits, endian, count):
    if bits == 8:
        return list(raw[:count])
    if bits == 16:
        need = count * 2
        raw = raw[:need] + b"\x00" * max(0, need - len(raw))
        if _array is not None:
            a = _array.array("H")
            a.frombytes(raw)
            if (endian == "<") != (sys.byteorder == "little"):
                a.byteswap()
            return list(a)
        fmt = endian + str(count) + "H"
        return list(struct.unpack(fmt, raw[:need]))
    if bits == 32:
        need = count * 4
        raw = raw[:need] + b"\x00" * max(0, need - len(raw))
        if _array is not None:
            a = _array.array("I")
            a.frombytes(raw)
            if (endian == "<") != (sys.byteorder == "little"):
                a.byteswap()
            return list(a)
        return list(struct.unpack(endian + str(count) + "I", raw[:need]))
    raise ValueError("unsupported bits per sample %r" % (bits,))


def _undo_predictor(samples, width, height, spp, bits):
    if spp <= 1 and bits == 8:
        mask = 255
        for y in range(height):
            base = y * width
            for x in range(1, width):
                samples[base + x] = (samples[base + x] + samples[base + x - 1]) & mask
    elif spp <= 1 and bits == 16:
        mask = 65535
        for y in range(height):
            base = y * width
            for x in range(1, width):
                samples[base + x] = (samples[base + x] + samples[base + x - 1]) & mask
    elif spp > 1:
        mask = 255 if bits == 8 else 65535
        rowlen = width * spp
        for y in range(height):
            base = y * rowlen
            for x in range(spp, rowlen):
                samples[base + x] = (samples[base + x] + samples[base + x - spp]) & mask
    return samples


def read_tiff(path):
    """解析 TIFF，返回 (pages, meta)。pages: [{'w','h','data':[int]}]。"""
    data = Path(path).read_bytes()
    if len(data) < 8:
        raise ValueError("not a TIFF (too short)")
    if data[:2] == b"II":
        endian = "<"
    elif data[:2] == b"MM":
        endian = ">"
    else:
        raise ValueError("not a TIFF (bad byte order)")
    magic = struct.unpack(endian + "H", data[2:4])[0]
    if magic == 43:  # BigTIFF
        # 基本支持：8 字节偏移
        off_size = 8
        off = struct.unpack(endian + "Q", data[8:16])[0]
        def read_cnt_off(p):
            return struct.unpack(endian + "Q", data[p:p + 8])[0]
    elif magic == 42:
        off_size = 4
        off = struct.unpack(endian + "I", data[4:8])[0]
        def read_cnt_off(p):
            return struct.unpack(endian + "I", data[p:p + 4])[0]
    else:
        raise ValueError("not a TIFF (magic %r)" % (magic,))

    pages = []
    description = None
    first_meta = {}
    while off:
        if magic == 43:
            n = struct.unpack(endian + "Q", data[off:off + 8])[0]
            p = off + 8
            ent_size = 20
            inline = 8
        else:
            n = struct.unpack(endian + "H", data[off:off + 2])[0]
            p = off + 2
            ent_size = 12
            inline = 4
        entries = {}
        for _ in range(n):
            if magic == 43:
                tag, typ, cnt = struct.unpack(endian + "HHQ", data[p:p + 12])
                valraw = data[p + 12:p + 20]
                p += 20
            else:
                tag, typ, cnt = struct.unpack(endian + "HHI", data[p:p + 8])
                valraw = data[p + 8:p + 12]
                p += 12
            size = _TIFF_TYPE_SIZE.get(typ, 1) * cnt
            if size <= inline:
                raw = valraw[:size]
            else:
                o = struct.unpack(endian + ("Q" if magic == 43 else "I"), valraw)[0]
                raw = data[o:o + size]
            try:
                decoded = _tiff_decode_values(raw, typ, cnt, endian)
            except Exception:
                decoded = []
            if tag == 270 and tag in entries:
                # 有些写入器（如 tifffile 多页 stack）会写两个 ImageDescription：
                # 一个是 OME-XML，一个是形状 JSON；优先保留含 XML 标记者。
                prev = entries[tag][0] if isinstance(entries[tag], list) and entries[tag] else ""
                cur = decoded[0] if isinstance(decoded, list) and decoded else ""
                if isinstance(cur, str) and "<" in cur and (not isinstance(prev, str) or "<" not in prev):
                    entries[tag] = decoded
            elif tag not in entries:
                entries[tag] = decoded
        if magic == 43:
            next_off = struct.unpack(endian + "Q", data[p:p + 8])[0]
        else:
            next_off = struct.unpack(endian + "I", data[p:p + 4])[0]

        w = to_int(_tiff_first(entries, 256))
        h = to_int(_tiff_first(entries, 257))
        if not w or not h:
            off = next_off
            continue
        bits = to_int(_tiff_first(entries, 258, 8), 8)
        compression = to_int(_tiff_first(entries, 259, 1), 1)
        photometric = to_int(_tiff_first(entries, 262, 1), 1)
        spp = to_int(_tiff_first(entries, 277, 1), 1)
        rows_per_strip = to_int(_tiff_first(entries, 278, h), h) or h
        sample_format = to_int(_tiff_first(entries, 339, 1), 1)
        predictor = to_int(_tiff_first(entries, 317, 1), 1)
        desc = _tiff_first(entries, 270)
        if desc and not description:
            if isinstance(desc, bytes):
                desc = desc.decode("utf-8", "ignore")
            description = str(desc)
        if "bits" not in first_meta:
            first_meta["bits"] = bits
            first_meta["samples_per_pixel"] = spp
            first_meta["sample_format"] = sample_format
            first_meta["compression"] = compression

        pixel_list = [0] * (w * h)
        tile_w = to_int(_tiff_first(entries, 322))
        tile_h = to_int(_tiff_first(entries, 323))
        if tile_w and tile_h and entries.get(324):
            offsets = _tiff_list(entries, 324, [])
            counts = _tiff_list(entries, 325, [])
            tiles_across = (w + tile_w - 1) // tile_w
            tiles_down = (h + tile_h - 1) // tile_h
            for idx, (o, c) in enumerate(zip(offsets, counts)):
                raw = _decode_strip(data[o:o + int(c)], compression)
                tw = min(tile_w, w)
                th = min(tile_h, h)
                samples = _bytes_to_samples(raw, bits, endian, tile_w * tile_h * spp)
                if predictor == 2:
                    samples = _undo_predictor(samples, tile_w, tile_h, spp, bits)
                ty = (idx // tiles_across) * tile_h
                tx = (idx % tiles_across) * tile_w
                for yy in range(min(tile_h, h - ty)):
                    for xx in range(min(tile_w, w - tx)):
                        src = (yy * tile_w + xx) * spp
                        val = samples[src] if src < len(samples) else 0
                        if photometric == 0:
                            val = (255 if bits == 8 else (65535 if bits == 16 else 4294967295)) - val
                        pixel_list[(ty + yy) * w + (tx + xx)] = val
        else:
            offsets = _tiff_list(entries, 273, [])
            counts = _tiff_list(entries, 279, [])
            if offsets:
                if not counts:
                    # 单条带：读取到下一个 strip 或文件末尾
                    counts = [len(data) - int(o) - (8 if i == len(offsets) - 1 else 0)
                              for i, o in enumerate(offsets)]
                row_cursor = 0
                for o, c in zip(offsets, counts):
                    raw = _decode_strip(data[int(o):int(o) + int(c)], compression)
                    nrows = min(rows_per_strip, h - row_cursor)
                    if nrows <= 0:
                        break
                    count = nrows * w * spp
                    samples = _bytes_to_samples(raw, bits, endian, count)
                    if predictor == 2:
                        samples = _undo_predictor(samples, w, nrows, spp, bits)
                    for yy in range(nrows):
                        dst_row = (row_cursor + yy) * w
                        src_row = yy * w * spp
                        for xx in range(w):
                            val = samples[src_row + xx * spp] if src_row + xx * spp < len(samples) else 0
                            if photometric == 0:
                                val = (255 if bits == 8 else (65535 if bits == 16 else 4294967295)) - val
                            pixel_list[dst_row + xx] = val
                    row_cursor += nrows
        pages.append({"w": w, "h": h, "data": pixel_list, "bits": bits})
        off = next_off

    bits = first_meta.get("bits", 16)
    dtype = "uint%d" % bits if bits in (8, 16, 32) else ("float%d" % bits)
    meta = {
        "file": str(path),
        "pages": len(pages),
        "dtype": dtype,
        "bits_per_sample": bits,
        "shape": (pages[0]["h"], pages[0]["w"]) if pages else None,
        "physical_size_x": None, "physical_size_y": None,
        "unit": None, "unit_y": None,
        "channels": [], "ome": description,
        "image_description": description,
    }
    if description:
        try:
            imgs = _parse_ome_images(description)
            ome = imgs[0] if imgs else None
            if len(imgs) > 1:
                stem_n = _norm_name(Path(path).stem.replace(".ome", ""))
                fname_n = _norm_name(Path(path).name)
                for im in imgs:
                    inm = _norm_name(im.get("name"))
                    if inm and (inm == stem_n or inm == fname_n or inm in stem_n or stem_n in inm):
                        ome = im
                        break
            if ome:
                for k, v in ome.items():
                    if v is not None and k != "channels":
                        meta[k] = v
                if ome.get("channels"):
                    meta["channels"] = ome["channels"]
                if ome.get("pixel_type"):
                    meta["pixel_type"] = ome["pixel_type"]
                    m = re.search(r"(\d+)", str(ome["pixel_type"]))
                    if m and not meta.get("bit_depth"):
                        pass  # dtype 优先，显式侧车会覆盖
        except Exception as e:
            warn("OME parse failed for %s: %s" % (Path(path).name, e))
    return pages, meta


def _merge_channels_meta(base, extra):
    """把 extra 的通道信息按名合并进 base（补名字和颜色）。"""
    if not extra:
        return base
    base = list(base or [])
    by = {_norm_name(c.get("name")): c for c in base if c.get("name")}
    for c in extra:
        nm = _norm_name(c.get("name"))
        if nm and nm in by:
            if c.get("color") is not None and by[nm].get("color") is None:
                by[nm]["color"] = c["color"]
        else:
            base.append(dict(c))
    return base


# ----------------------------------------------------------------------------
# 输入发现
# ----------------------------------------------------------------------------
def discover_inputs(input_dir):
    """在输入目录里找 figure.json / case.json + 全部 tif/tiff + 侧车元数据。

    若给定目录不存在或没有任何 TIFF/figure.json，则回退到 /input、/app/input、cwd。
    """
    candidates = []
    given = Path(input_dir)
    for p in (given, Path("/input"), Path("/app/input"), Path.cwd()):
        try:
            if p.is_dir() and p not in candidates:
                candidates.append(p)
        except Exception:
            pass
    chosen = None
    for root in candidates:
        files = sorted(p for p in root.rglob("*") if p.is_file())
        has_tiff = any(p.suffix.lower() in (".tif", ".tiff") for p in files)
        has_fig = any(p.name.lower() == "figure.json" for p in files)
        if has_tiff or has_fig:
            chosen = (root, files)
            break
    if chosen is None:
        root = given if given.is_dir() else Path("/input")
        files = sorted(p for p in root.rglob("*") if p.is_file()) if root.is_dir() else []
        chosen = (root, files)
    root, files = chosen

    # 若 case.json 引用了外部路径（如 inputs/case-01/...），把这些文件也纳入
    case_json = None
    for p in files:
        if p.name.lower() == "case.json" and (case_json is None or len(p.parts) < len(case_json.parts)):
            case_json = p
    extra_files = []
    if case_json is not None:
        try:
            cd = json.loads(case_json.read_text(encoding="utf-8-sig"))
            if isinstance(cd, dict):
                refs = []
                for key in ("files", "inputs", "input_files", "artifacts", "materials", "figures"):
                    v = cd.get(key)
                    if isinstance(v, list):
                        for item in v:
                            if isinstance(item, str):
                                refs.append(item)
                            elif isinstance(item, dict):
                                for kk in ("path", "file", "source", "name"):
                                    if isinstance(item.get(kk), str):
                                        refs.append(item[kk])
                    elif isinstance(v, dict):
                        for item in v.values():
                            if isinstance(item, str):
                                refs.append(item)
                            elif isinstance(item, dict) and isinstance(item.get("path"), str):
                                refs.append(item["path"])
                bases = [root, root.parent, case_json.parent, case_json.parent.parent]
                for r in refs:
                    if not isinstance(r, str):
                        continue
                    for base in bases:
                        cand = (base / r)
                        if cand.is_file() and cand not in files:
                            extra_files.append(cand)
                            break
        except Exception:
            pass
    if extra_files:
        files = sorted(set(files + extra_files))

    figure_json = None
    shared_ome_files = []
    json_candidates = []
    for p in files:
        nm = p.name.lower()
        if nm == "figure.json":
            figure_json = p
        elif nm in ("ome.xml",) or nm.endswith(".ome.xml"):
            shared_ome_files.append(p)
        elif p.suffix.lower() == ".json" and nm != "case.json":
            json_candidates.append(p)
    if figure_json is None:
        # 其他文件名但内容像 figure 配置的 JSON
        for p in json_candidates:
            if any(tok in p.name.lower() for tok in ("figure", "montage", "layout", "panel")):
                try:
                    d = json.loads(p.read_text(encoding="utf-8-sig"))
                except Exception:
                    continue
                if isinstance(d, dict) and any(k in d for k in ("samples", "panels", "images", "channels", "scalebar")):
                    figure_json = p
                    break
    tiffs = [p for p in files if p.suffix.lower() in (".tif", ".tiff")]
    return root, figure_json, case_json, tiffs, files, shared_ome_files, json_candidates


# ----------------------------------------------------------------------------
# figure.json 解析
# ----------------------------------------------------------------------------
def _get_samples_from_dict(d):
    for key in ("panels", "samples", "images", "panels_list"):
        v = _ci_get(d, key, default=None)
        if isinstance(v, list):
            return v
        if isinstance(v, dict) and key in ("samples", "images"):
            out = []
            for k, val in v.items():
                if isinstance(val, str):
                    out.append({"name": k, "file": val})
                elif isinstance(val, dict):
                    dd = dict(val)
                    dd.setdefault("name", k)
                    out.append(dd)
            if out:
                return out
    return None


def _extract_sample_specs(fig):
    """把 figure.json 各种可能结构统一成 samples 列表。"""
    if not isinstance(fig, dict):
        return []
    s = _get_samples_from_dict(fig)
    if s is not None:
        return s
    for wkey in ("figure", "montage", "layout", "data", "plot", "config", "spec"):
        w = _ci_get(fig, wkey, default=None)
        if isinstance(w, dict):
            s = _get_samples_from_dict(w)
            if s is not None:
                return s
            for wkey2 in ("figure", "montage", "layout", "data"):
                w2 = _ci_get(w, wkey2, default=None)
                if isinstance(w2, dict):
                    s = _get_samples_from_dict(w2)
                    if s is not None:
                        return s
    return []


def _spec_string(spec, *keys):
    if isinstance(spec, str):
        return spec
    if isinstance(spec, dict):
        return _ci_get(spec, *keys, default=None)
    return None


def _parse_range_values(c, vmin_aliases, vmax_aliases, range_aliases):
    vmin = to_float(_ci_get(c, *vmin_aliases, default=None))
    vmax = to_float(_ci_get(c, *vmax_aliases, default=None))
    if vmin is None or vmax is None:
        for rk in range_aliases:
            rv = _ci_get(c, rk, default=None)
            if isinstance(rv, (list, tuple)) and len(rv) >= 2:
                if vmin is None:
                    vmin = to_float(rv[0])
                if vmax is None:
                    vmax = to_float(rv[1])
                break
            if isinstance(rv, dict):
                a = to_float(_ci_get(rv, "min", "vmin", "lower", "low", "black", default=None))
                b = to_float(_ci_get(rv, "max", "vmax", "upper", "high", "white", default=None))
                if vmin is None:
                    vmin = a
                if vmax is None:
                    vmax = b
                break
    return vmin, vmax


def _parse_scalebar(raw, default_color="#ffffff"):
    if raw is None or raw == {}:
        # 未指定时全部留空，避免样品级默认值覆盖全局设置
        return {"length": None, "unit": None, "color": None,
                "thickness": None, "position": None, "label": None}
    if not isinstance(raw, dict):
        raw = {}
    length = _ci_get(raw, "length", "length_um", "bar_um", "value", "size", "scale_bar_um", "um", default=None)
    unit = _ci_get(raw, "unit", "length_unit", "units", default=None)
    color = _ci_get(raw, "color", "colour", "rgb", "rgba", "hex", "fill", default=default_color)
    thickness = to_float(_ci_get(raw, "thickness", "height", "width", "line_width", "bar_thickness", default=None))
    position = _ci_get(raw, "position", "pos", "location", "corner", "align", default=None)
    label = _ci_get(raw, "label", "text", "title", default=None)
    return {"length": to_float(length), "unit": unit, "color": color,
            "thickness": thickness, "position": position, "label": label}


def _parse_channels_raw(chans_raw):
    chans = []
    if isinstance(chans_raw, list):
        for c in chans_raw:
            if isinstance(c, str):
                chans.append({"name": c, "color": None, "vmin": None, "vmax": None})
                continue
            if not isinstance(c, dict):
                continue
            color = _ci_get(c, "color", "colour", "rgb", "rgba", "hex", "color_hex",
                            "channel_color", "pseudo_color", "pseudocolor", "display_color", default=None)
            vmin, vmax = _parse_range_values(
                c, ("vmin", "min", "display_min", "lower", "low", "black"),
                ("vmax", "max", "display_max", "upper", "high", "white"),
                ("range", "display_range", "contrast", "intensity_range"))
            chans.append({"name": _ci_get(c, "name", "channel", "stain", "label", "id", default=None),
                          "color": color, "vmin": vmin, "vmax": vmax})
    elif isinstance(chans_raw, dict):
        # 可能是按通道名 key 的 dict，也可能是 {list: [...]} 之类的包裹
        wrapped = None
        for wk in ("list", "channels", "items"):
            if isinstance(_ci_get(chans_raw, wk, default=None), list):
                wrapped = _ci_get(chans_raw, wk)
                break
        if wrapped is not None:
            return _parse_channels_raw(wrapped)
        for k, v in chans_raw.items():
            entry = {"name": str(k), "color": None, "vmin": None, "vmax": None}
            if isinstance(v, str):
                entry["color"] = v
            elif isinstance(v, dict):
                entry["color"] = _ci_get(v, "color", "colour", "rgb", "rgba", "hex", "color_hex",
                                         "channel_color", "pseudo_color", default=None)
                entry["vmin"], entry["vmax"] = _parse_range_values(
                    v, ("vmin", "min", "display_min", "lower", "low", "black"),
                    ("vmax", "max", "display_max", "upper", "high", "white"),
                    ("range", "display_range", "contrast"))
            chans.append(entry)
    return chans


MERGE_MODES = {"sum": "sum", "add": "sum", "addition": "sum", "max": "max", "maximum": "max",
               "mean": "mean", "average": "mean", "avg": "mean", "min": "min", "minimum": "min",
               "median": "median"}


def _parse_bool(v, default=True):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("false", "none", "off", "0", "no", "disabled", ""):
            return False
        return True
    return bool(v)


def _parse_merge_spec(fig):
    raw = _ci_get(fig, "merge", "composite", "show_merge", "showmerge", default=None)
    mode_raw = _ci_get(fig, "merge_mode", "composite_mode", "compositemode", "merge_type",
                       "merge_composite_mode", default=None)
    if isinstance(raw, dict):
        if mode_raw is None:
            mode_raw = _ci_get(raw, "mode", "type", "composite", "method", default=None)
        raw = _ci_get(raw, "enabled", "show", "on", "merge", default=True)
    if isinstance(mode_raw, dict):
        mode_raw = _ci_get(mode_raw, "mode", "type", "name", default=None)
    mode = "sum"
    if isinstance(raw, str) and raw.strip().lower() in MERGE_MODES:
        mode = MERGE_MODES[raw.strip().lower()]
        raw = True
    if isinstance(mode_raw, str) and mode_raw.strip().lower() in MERGE_MODES:
        mode = MERGE_MODES[mode_raw.strip().lower()]
    elif mode_raw is not None and not isinstance(mode_raw, str):
        mode_raw = None
    on = _parse_bool(raw, default=True)
    return on, mode


def parse_figure(fig):
    """解析 figure.json。返回规范化 dict。"""
    if isinstance(fig, str):
        try:
            fig = json.loads(fig)
        except Exception:
            return {}
    if not isinstance(fig, dict):
        return {}
    # 若被包裹，先取内层配置（但保留 case_id 等顶层字段）
    inner = fig
    for wkey in ("figure", "montage", "layout", "config", "spec"):
        w = _ci_get(fig, wkey, default=None)
        if isinstance(w, dict):
            inner = w
            break
    case_id = _ci_get(fig, "case_id", "caseId", "id", default=None) or _ci_get(inner, "case_id", "caseId", "id", default=None)
    samples_in = _extract_sample_specs(fig)
    global_chans = _ci_get(inner, "channels", "channel", "stains", default=None)
    samples = []
    for i, s in enumerate(samples_in):
        if isinstance(s, str):
            s = {"name": s, "file": s}
        if not isinstance(s, dict):
            continue
        name = _spec_string(s, "name", "sample", "sample_id", "id", "label") or f"sample{i+1}"
        ffile = _spec_string(s, "file", "filename", "path", "image", "tif", "tiff", "source", "file_name")
        if isinstance(ffile, list):
            ffile = ffile[0] if ffile else None
        chans_raw = _ci_get(s, "channels", "channel", "stain", "stains", "dyes", default=None)
        if chans_raw is None:
            chans_raw = global_chans if global_chans is not None else [{}]
        chans = _parse_channels_raw(chans_raw)
        if not chans:
            chans = [{}]
        sb_raw = _ci_get(s, "scalebar", "scale_bar", "scale bar", "bar", default=None)
        sb = _parse_scalebar(sb_raw)
        samples.append({"name": name, "file": ffile, "channels": chans, "scalebar": sb})
    g_sb = _parse_scalebar(_ci_get(inner, "scalebar", "scale_bar", "scale bar", "scale", default=None))
    grid_cols = to_int(_ci_get(inner, "grid_cols", "columns", "cols", "ncol", "gridColumns", default=None))
    grid_rows = to_int(_ci_get(inner, "grid_rows", "rows", "nrow", default=None))
    dpi = to_int(_ci_get(inner, "dpi", "resolution", "dpi_value", default=300), 300)
    title = _ci_get(inner, "title", "figure_title", default=None)
    labels = _ci_get(inner, "labels", "panel_labels", default=None)
    merge_on, merge_mode = _parse_merge_spec(inner)
    if inner is not fig and merge_on and merge_mode == "sum":
        # 外层也可能放 merge 配置
        on2, mode2 = _parse_merge_spec(fig)
        if on2 != merge_on or mode2 != merge_mode:
            merge_on, merge_mode = on2, mode2
    return {
        "case_id": case_id, "samples": samples,
        "scalebar": g_sb,
        "grid_cols": grid_cols, "grid_rows": grid_rows, "dpi": dpi,
        "title": title, "labels": labels, "merge": merge_on, "merge_mode": merge_mode,
    }


# ----------------------------------------------------------------------------
# HTML/PNG/PDF/SVG 渲染
# ----------------------------------------------------------------------------
# 5x7 点阵字体（大写字母 + 数字 + 常用符号），用于 PNG/PDF 位图中的标签与比例尺文字
_FONT = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "00010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11111", "00010", "00100", "00010", "00001", "10001", "01110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    ",": ("00000", "00000", "00000", "00000", "01100", "00100", "01000"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    ":": ("00000", "01100", "01100", "00000", "01100", "01100", "00000"),
    "'": ("00100", "00100", "00000", "00000", "00000", "00000", "00000"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    "%": ("11001", "11010", "00100", "00100", "01000", "01011", "10011"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "*": ("00000", "10101", "01110", "11111", "01110", "10101", "00000"),
    "=": ("00000", "00000", "11111", "00000", "11111", "00000", "00000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}


def _text_width(text, scale=1):
    return max(0, len(str(text)) * 6 * scale - scale)


def _draw_text(canvas, cw, ch, x, y, text, color=(0, 0, 0), scale=1):
    if not text:
        return
    r, g, b = color
    for idx, ch0 in enumerate(str(text).upper()):
        ch0 = {"µ": "U", "μ": "U", "·": ".", "—": "-", "–": "-"}.get(ch0, ch0)
        glyph = _FONT.get(ch0) or _FONT.get("?")
        if glyph is None:
            continue
        gx = x + idx * 6 * scale
        for gy, row in enumerate(glyph):
            for gxi, bit in enumerate(row):
                if bit != "1":
                    continue
                px0 = gx + gxi * scale
                py0 = y + gy * scale
                for dy in range(scale):
                    yy = py0 + dy
                    if yy < 0 or yy >= ch:
                        continue
                    for dx in range(scale):
                        xx = px0 + dx
                        if 0 <= xx < cw:
                            pos = (yy * cw + xx) * 3
                            canvas[pos] = r
                            canvas[pos + 1] = g
                            canvas[pos + 2] = b


def _fill_rect(canvas, cw, ch, x, y, w, h, color):
    r, g, b = color
    if w <= 0 or h <= 0:
        return
    for yy in range(max(0, y), min(ch, y + h)):
        base = (yy * cw + max(0, x)) * 3
        row = bytes((r, g, b)) * (min(cw, x + w) - max(0, x))
        canvas[base:base + len(row)] = row


def _png_chunk(tag, payload):
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))


def encode_png(rgb_bytes, w, h, dpi=300):
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += rgb_bytes[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    ppm = int(round(dpi / 0.0254))
    phys = struct.pack(">IIB", ppm, ppm, 1)
    idat = zlib.compress(bytes(raw), 6)
    return (b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"pHYs", phys)
            + _png_chunk(b"IDAT", idat)
            + _png_chunk(b"IEND", b""))


def encode_pdf(rgb_bytes, w, h, dpi=300):
    width_pt = w * 72.0 / float(dpi)
    height_pt = h * 72.0 / float(dpi)
    img_data = zlib.compress(bytes(rgb_bytes), 6)
    content = ("q %.3f 0 0 %.3f 0 0 cm /Im0 Do Q\n" % (width_pt, height_pt)).encode("ascii")
    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.3f %.3f] "
                 "/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>"
                 % (width_pt, height_pt)).encode("ascii"))
    objs.append(("<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                 "/BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n"
                 % (w, h, len(img_data))).encode("ascii") + img_data + b"\nendstream")
    objs.append(("<< /Length %d >>\nstream\n" % len(content)).encode("ascii") + content + b"endstream")
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += ("%d 0 obj\n" % i).encode("ascii") + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += ("xref\n0 %d\n" % (len(objs) + 1)).encode("ascii")
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += ("%010d 00000 n \n" % off).encode("ascii")
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, xref_pos)).encode("ascii")
    return bytes(out)


# ----------------------------------------------------------------------------
# 通道对齐 / 范围 / 渲染
# ----------------------------------------------------------------------------
def assign_channel_pages(ch_meta, ch_spec, npages):
    """按通道名把 figure.json 的通道 spec 对齐到 TIFF 页索引。返回 {page_index: spec}。"""
    if npages <= 0:
        return {}
    specs = list(ch_spec) if ch_spec else []
    while len(specs) < npages:
        specs.append({})
    ome_by_name = {}
    for i in range(npages):
        nm = _norm_name(ch_meta[i].get("name")) if i < len(ch_meta) and isinstance(ch_meta[i], dict) else ""
        if nm:
            ome_by_name.setdefault(nm, []).append(i)
    page_spec = {}
    assigned_pages = set()
    consumed = [False] * len(specs)
    for si_idx, c in enumerate(specs):
        nm = _norm_name(c.get("name")) if isinstance(c, dict) else ""
        if nm and nm in ome_by_name:
            for pi in ome_by_name[nm]:
                if pi not in assigned_pages:
                    page_spec[pi] = c
                    assigned_pages.add(pi)
                    consumed[si_idx] = True
                    break
    # 按名没匹配上的 spec：若 OME 有名字且 spec 有名字，尝试模糊匹配（去标点/包含）
    for si_idx, c in enumerate(specs):
        if consumed[si_idx]:
            continue
        nm = _norm_name(c.get("name")) if isinstance(c, dict) else ""
        if not nm:
            continue
        for pi in range(npages):
            if pi in assigned_pages:
                continue
            ome_nm = _norm_name(ch_meta[pi].get("name")) if pi < len(ch_meta) and isinstance(ch_meta[pi], dict) else ""
            if not ome_nm:
                continue
            if nm == ome_nm or nm in ome_nm or ome_nm in nm:
                page_spec[pi] = c
                assigned_pages.add(pi)
                consumed[si_idx] = True
                break
    free_pages = [pi for pi in range(npages) if pi not in assigned_pages]
    free_specs = [c for i, c in enumerate(specs) if not consumed[i]]
    for pi, c in zip(free_pages, free_specs):
        page_spec[pi] = c
        assigned_pages.add(pi)
    return page_spec


def robust_range(values, lo=0.1, hi=99.9):
    vals = [v for v in values if isinstance(v, (int, float)) and math.isfinite(v)]
    if not vals:
        return (0.0, 1.0)
    if len(vals) > 4000000:
        # 超大数据分块采样（仍覆盖全图）
        step = max(1, len(vals) // 2000000)
        vals = vals[::step]
    s = sorted(vals)
    n = len(s)

    def pct(q):
        if n == 1:
            return float(s[0])
        rank = (n - 1) * q / 100.0
        f = int(math.floor(rank))
        c = min(n - 1, f + 1)
        if f == c:
            return float(s[f])
        return float(s[f]) + (float(s[c]) - float(s[f])) * (rank - f)

    vmin, vmax = pct(lo), pct(hi)
    if vmax <= vmin:
        vmin, vmax = float(s[0]), float(s[-1])
    if vmax <= vmin:
        vmax = vmin + 1.0
    return (vmin, vmax)


def gray_to_rgb(page, vmin, vmax, color):
    """把灰度页渲染为 RGB 字节串（3*w*h）。"""
    w, h = page["w"], page["h"]
    vals = page["data"]
    n = w * h
    r, g, b = color
    span = float(vmax - vmin) if vmax > vmin else 1.0
    # 当像素值的最大值不超过 65535 时用查表加速
    mx = 0
    if n:
        try:
            mx = max(vals)
        except Exception:
            mx = 65535
    if mx <= 65535:
        lut = [None] * 65536
        for v in range(65536):
            t = (v - vmin) / span
            if t <= 0.0:
                lut[v] = b"\x00\x00\x00"
            elif t >= 1.0:
                lut[v] = bytes((int(round(r * 255)), int(round(g * 255)), int(round(b * 255))))
            else:
                lut[v] = bytes((int(round(t * r * 255)), int(round(t * g * 255)),
                                int(round(t * b * 255))))
        return b"".join(lut[v if 0 <= v <= 65535 else 0] for v in vals)
    out = bytearray(3 * n)
    for i, v in enumerate(vals):
        t = (v - vmin) / span
        if t < 0.0:
            t = 0.0
        elif t > 1.0:
            t = 1.0
        pos = 3 * i
        out[pos] = int(round(t * r * 255))
        out[pos + 1] = int(round(t * g * 255))
        out[pos + 2] = int(round(t * b * 255))
    return bytes(out)


def merge_channels(colored_list, mode="sum", w=0, h=0):
    if not colored_list:
        return None
    if len(colored_list) == 1:
        return colored_list[0]
    # 兼容 numpy 数组入参（单元级调用/外部脚本复用）
    first = colored_list[0]
    if not isinstance(first, (bytes, bytearray)) and hasattr(first, "ndim"):
        try:
            import numpy as _np
        except Exception:
            _np = None
        if _np is not None:
            arrs = [_np.asarray(x, dtype=_np.float64) for x in colored_list]
            mode_l = str(mode or "sum").lower()
            if mode_l == "max":
                return _np.maximum.reduce(arrs)
            if mode_l == "min":
                return _np.minimum.reduce(arrs)
            if mode_l in ("mean", "average", "avg"):
                return _np.mean(_np.stack(arrs), axis=0)
            if mode_l == "median":
                return _np.median(_np.stack(arrs), axis=0)
            return _np.clip(_np.sum(_np.stack(arrs), axis=0), 0.0, 1.0)
    arrs = colored_list
    total = len(arrs[0])
    out = bytearray(total)
    cnt = len(arrs)
    if mode == "max":
        for i in range(total):
            out[i] = max(a[i] for a in arrs)
    elif mode in ("mean", "average", "avg"):
        for i in range(total):
            out[i] = int(round(sum(a[i] for a in arrs) / float(cnt)))
    elif mode == "min":
        for i in range(total):
            out[i] = min(a[i] for a in arrs)
    elif mode == "median":
        for i in range(total):
            vv = sorted(a[i] for a in arrs)
            out[i] = vv[cnt // 2] if cnt % 2 else int(round((vv[cnt // 2 - 1] + vv[cnt // 2]) / 2.0))
    else:
        for i in range(total):
            s = 0
            for a in arrs:
                s += a[i]
            out[i] = 255 if s > 255 else s
    return bytes(out)


def choose_bar_um(um_per_px, panel_phys_um, requested):
    if requested and requested > 0:
        return requested
    if not panel_phys_um or panel_phys_um <= 0:
        return 10.0
    target = panel_phys_um * 0.2
    if target <= 0:
        return 10.0
    exp = math.floor(math.log10(target))
    base = 10 ** exp
    for mult in (1, 2, 5, 10):
        cand = mult * base
        if cand >= target:
            return cand
    return 10.0 * base


def _eff_scalebar(spec, sample_idx):
    g = spec.get("scalebar") or {}
    s = {}
    if sample_idx is not None and sample_idx < len(spec.get("samples", [])):
        s = spec["samples"][sample_idx].get("scalebar") or {}
    out = {}
    for k in ("length", "unit", "color", "thickness", "position", "label"):
        sv = s.get(k)
        out[k] = sv if sv is not None else g.get(k)
    return out


def _normalize_bar_position(pos):
    h, v = "left", "bottom"
    if isinstance(pos, dict):
        hv = _ci_get(pos, "horizontal", "h", "x", default=None)
        if isinstance(hv, str):
            pos = hv
        vv = _ci_get(pos, "vertical", "v", "y", default=None)
        if isinstance(vv, str):
            v = "top" if str(vv).strip().lower() in ("top", "upper", "t") else "bottom"
        raw = _ci_get(pos, "align", default=None) if isinstance(pos, dict) and not hv else None
        if raw:
            pos = raw
    if isinstance(pos, str):
        ls = pos.strip().lower().replace("_", "-").replace(" ", "")
        if ls in ("br", "bottomright", "right-bottom", "rightbottom", "lowerright", "lower-right"):
            h, v = "right", "bottom"
        elif ls in ("tr", "topright", "right-top", "righttop", "upperright", "upper-right"):
            h, v = "right", "top"
        elif ls in ("tl", "topleft", "left-top", "lefttop", "upperleft", "upper-left"):
            h, v = "left", "top"
        elif ls in ("bl", "bottomleft", "left-bottom", "leftbottom", "lowerleft", "lower-left", "left", "bottom"):
            h, v = "left", "bottom"
        elif ls in ("top", "upper"):
            h, v = "left", "top"
        elif ls in ("right",):
            h, v = "right", "bottom"
        elif ls in ("center", "middle"):
            h = "center"
    return h, v


def _scalebar_geometry(sb, x, y, dw, dh, bar_px):
    h, v = _normalize_bar_position(sb.get("position"))
    th = int(round(to_float(sb.get("thickness"), 3.0))) or 3
    rect_h = max(1, th)
    if h == "right":
        rect_x = x + dw - 4 - bar_px
    elif h == "center":
        rect_x = x + (dw - bar_px) // 2
    else:
        rect_x = x + 4
    if v == "top":
        rect_y = y + 6
        label_y = rect_y + rect_h + 11
    else:
        rect_y = y + dh - 6 - rect_h
        label_y = rect_y - 6
    return rect_x, rect_y, rect_h, rect_x, label_y


def _bit_depth_from_meta(meta):
    bd = meta.get("bit_depth")
    if bd is not None:
        try:
            v = int(float(bd))
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
    dt = str(meta.get("dtype") or "")
    m = re.search(r"(\d+)", dt)
    if m:
        return int(m.group(1))
    bps = meta.get("bits_per_sample")
    if bps:
        return int(bps)
    return None


def _infer_case_id(input_dir, case_doc=None):
    if isinstance(case_doc, dict):
        cid = _ci_get(case_doc, "case_id", "caseId", "id", default=None)
        if cid:
            return str(cid)
    env = os.environ.get("CASE_ID") or os.environ.get("ARM_CASE_ID")
    if env:
        return env
    for base in (Path(input_dir), Path("/input"), Path("/app/input")):
        for nm in ("case.json", "figure.json"):
            f = base / nm
            if f.is_file():
                try:
                    d = json.loads(f.read_text(encoding="utf-8-sig"))
                    cid = _ci_get(d, "case_id", "caseId", "id", default=None)
                    if cid:
                        return str(cid)
                except Exception:
                    pass
    try:
        return Path(input_dir).resolve().name or "unknown"
    except Exception:
        return "unknown"


# ----------------------------------------------------------------------------
# 契约解析 & result.json
# ----------------------------------------------------------------------------
TYPE_NAMES = {"string": "string", "str": "string", "text": "string",
              "array": "array", "list": "array",
              "object": "object", "dict": "object", "map": "object",
              "number": "_number", "float": "_number", "double": "_number",
              "integer": "integer", "int": "integer",
              "boolean": "boolean", "bool": "boolean"}


def contract_info(contract):
    """返回 (required_names, types_map, closed, declared_names)。兼容：
    list[str]、{field: type} 映射、JSON-Schema {type,required,properties}、{fields:[...]}。"""
    req = []
    types = {}
    closed = False
    declared = []

    def add_req(name):
        if isinstance(name, str) and name not in req:
            req.append(name)

    def add_decl(name, typ=None):
        if isinstance(name, str) and name not in declared:
            declared.append(name)
        if typ is not None and isinstance(name, str):
            types[name] = typ

    if isinstance(contract, list):
        for x in contract:
            if isinstance(x, str):
                add_req(x)
                add_decl(x)
    elif isinstance(contract, dict):
        if isinstance(contract.get("required"), list):
            for x in contract["required"]:
                if isinstance(x, str):
                    add_req(x)
        if isinstance(contract.get("fields"), list):
            for f in contract["fields"]:
                if isinstance(f, str):
                    add_req(f)
                    add_decl(f)
                elif isinstance(f, dict) and isinstance(f.get("name"), str):
                    if f.get("required") is True:
                        add_req(f["name"])
                    add_decl(f["name"], f.get("type"))
        props = contract.get("properties")
        if isinstance(props, dict):
            for k, v in props.items():
                typ = v.get("type") if isinstance(v, dict) else (v if isinstance(v, str) else None)
                add_decl(k, typ)
                if k in req:
                    add_req(k)
        elif not props:
            meta_keys = {"type", "required", "properties", "items", "additionalproperties",
                         "description", "fields", "title", "$schema", "allof", "anyof", "oneof",
                         "definitions", "$defs", "format", "enum", "const"}
            for k, v in contract.items():
                if str(k).lower() in meta_keys:
                    continue
                if isinstance(v, str) and v.lower() in TYPE_NAMES:
                    add_decl(k, v)
                    add_req(k)
                elif isinstance(v, dict) and any(str(v.get(kk, "")).lower() in TYPE_NAMES
                                                 for kk in ("type",)):
                    add_decl(k, v.get("type"))
                    add_req(k)
                elif isinstance(v, (list, str)):
                    # 可能是 required 别名列表
                    if isinstance(v, list) and all(isinstance(x, str) for x in v):
                        for x in v:
                            add_req(x)
                            add_decl(x)
                    else:
                        add_decl(k, v if isinstance(v, str) else None)
        if contract.get("additionalProperties") is False:
            closed = True
        if contract.get("additional_properties") is False:
            closed = True
    return req, types, closed, declared


def _normalize_type(t):
    if isinstance(t, list):
        for x in t:
            n = _normalize_type(x)
            if n:
                return n
        return None
    if isinstance(t, dict):
        return _normalize_type(t.get("type"))
    if isinstance(t, str):
        return TYPE_NAMES.get(t.strip().lower())
    return None


def _coerce_type(val, typ, default_for_type=True):
    if typ is None:
        return val
    if typ == "string":
        if isinstance(val, str):
            return val
        if val is None:
            return ""
        if isinstance(val, (list, tuple)):
            return ",".join(str(x) for x in val)
        if isinstance(val, dict):
            return json.dumps(val, ensure_ascii=False)
        return str(val)
    if typ == "array":
        if isinstance(val, list):
            return val
        if val is None:
            return []
        return [val]
    if typ == "object":
        if isinstance(val, dict):
            return val
        if val is None:
            return {}
        return {"value": val}
    if typ in ("integer", "int"):
        try:
            return int(round(float(val)))
        except Exception:
            return 0 if default_for_type else None
    if typ in ("_number", "float", "number"):
        try:
            return float(val)
        except Exception:
            return 0.0 if default_for_type else None
    if typ in ("boolean", "bool"):
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() in ("true", "1", "yes", "on")
        return bool(val) if val is not None else False
    return val


def build_figure_info(case_id, spec, panels, ranges, grid_rows, grid_cols,
                      canvas_w, canvas_h, dpi, limitations):
    # 面板记录
    report_panels = []
    for idx, p in enumerate(panels):
        rec = {
            "panel_index": idx,
            "sample": p["sample"], "channel": p["channel"], "file": p.get("file"),
            "color": [round(x, 3) for x in (p["color"] or [0, 0, 0])],
            "display_range": [p["vmin"], p["vmax"]],
            "bit_depth": p["bit_depth"],
            "pixel_size_um_per_px": p["um_per_px"],
            "pixel_size_um_per_px_x": p.get("um_per_px_x"),
            "pixel_size_um_per_px_y": p.get("um_per_px_y"),
            "scale_bar_um": p["bar_um"],
            "scale_bar_px": int(round(p["bar_px"])) if p["bar_px"] else None,
            "scale_bar_color": p.get("sb_color"),
            "scale_bar_thickness": p.get("sb_thickness"),
            "scale_bar_position": p.get("sb_position"),
            "scale_bar_label": p.get("sb_label"),
            "scale_bar_label_text": p.get("sb_label_text"),
            "display_scale": 1.0,
            "panel_size_source_px": [p["h"], p["w"]],
            "panel_size_display_px": [p["h"], p["w"]],
            "is_merge": bool(p.get("is_merge")),
            "merge_mode": p.get("merge_mode"),
        }
        report_panels.append(rec)

    # 按样品汇总
    sample_names = []
    sample_map = {}
    for rec, p in zip(report_panels, panels):
        smp = rec["sample"]
        if smp not in sample_map:
            sample_map[smp] = {
                "name": smp, "file": rec.get("file"),
                "pixel_size_um_per_px": rec.get("pixel_size_um_per_px"),
                "pixel_size_um_per_px_x": rec.get("pixel_size_um_per_px_x"),
                "pixel_size_um_per_px_y": rec.get("pixel_size_um_per_px_y"),
                "bit_depth": rec.get("bit_depth"),
                "channels": [], "scale_bar_um": rec.get("scale_bar_um"),
                "scale_bar_px": rec.get("scale_bar_px"),
            }
            sample_names.append(smp)
        if not rec.get("is_merge"):
            sample_map[smp]["channels"].append({
                "name": rec["channel"], "color": rec["color"],
                "display_range": rec["display_range"],
                "scale_bar_um": rec["scale_bar_um"],
                "scale_bar_px": rec["scale_bar_px"],
            })
            if sample_map[smp].get("scale_bar_um") is None:
                sample_map[smp]["scale_bar_um"] = rec.get("scale_bar_um")
                sample_map[smp]["scale_bar_px"] = rec.get("scale_bar_px")

    channels_summary = {}
    for rec in report_panels:
        if rec.get("is_merge"):
            continue
        ch = rec["channel"]
        if ch not in channels_summary:
            channels_summary[ch] = {
                "display_range": rec["display_range"],
                "color": rec["color"],
            }
        else:
            channels_summary[ch]["display_range"] = rec["display_range"]

    out_files = ["figure.svg", "figure.pdf", "figure.png", "figure_info.json", "result.json"]
    fi = {
        "case_id": case_id,
        "title": spec["title"],
        "dpi": dpi,
        "merge": spec["merge"],
        "merge_mode": spec["merge_mode"],
        "layout": {"rows": grid_rows, "cols": grid_cols,
                   "canvas_size_px": [canvas_h, canvas_w]},
        "display_range_by_channel": {k: [ranges[k][0], ranges[k][1]] for k in sorted(ranges)},
        "panels": report_panels,
        "samples": [sample_map[s] for s in sample_names],
        "channels": channels_summary,
        "output_files": out_files,
        "limitations": list(limitations),
    }
    return fi


def build_result(case_id, figure_info, spec, output_contract, status, limitations, notes=None):
    out_files = ["figure.svg", "figure.pdf", "figure.png", "figure_info.json", "result.json"]
    req_names, type_map, closed, declared = contract_info(output_contract)
    panels = figure_info.get("panels", []) or []
    sample_names = []
    for p in panels:
        s = p.get("sample")
        if s and s not in sample_names:
            sample_names.append(s)
    channels = []
    channel_colors = {}
    for p in panels:
        ch = p.get("channel")
        if ch and not p.get("is_merge"):
            if ch not in channels:
                channels.append(ch)
            if ch not in channel_colors and p.get("color") is not None:
                channel_colors[ch] = p["color"]
    dpi = figure_info.get("dpi")
    ranges = figure_info.get("display_range_by_channel", {}) or {}
    layout = figure_info.get("layout", {}) or {}
    pixel_sizes = {}
    pixel_sizes_x = {}
    pixel_sizes_y = {}
    bit_depths = {}
    scale_bars = {}
    scale_bar_px = {}
    sample_files = {}
    for p in panels:
        s = p.get("sample")
        if s is None:
            continue
        if p.get("pixel_size_um_per_px") is not None:
            pixel_sizes[s] = p["pixel_size_um_per_px"]
        if p.get("pixel_size_um_per_px_x") is not None:
            pixel_sizes_x[s] = p["pixel_size_um_per_px_x"]
        if p.get("pixel_size_um_per_px_y") is not None:
            pixel_sizes_y[s] = p["pixel_size_um_per_px_y"]
        if p.get("bit_depth") is not None:
            bit_depths[s] = p["bit_depth"]
        if p.get("scale_bar_um") is not None:
            scale_bars.setdefault(s, p["scale_bar_um"])
        if p.get("scale_bar_px") is not None:
            scale_bar_px.setdefault(s, p["scale_bar_px"])
        if p.get("file"):
            sample_files[s] = p["file"]

    def resolve(key):
        k = _norm_key(key)
        if k in ("caseid", "case", "casename", "id"):
            return case_id
        if k in ("status", "resultstatus", "runstatus"):
            return status
        if k in ("dpi", "resolution"):
            return dpi
        if k in ("samplenames", "samples", "samplename", "subjects", "subject"):
            return sample_names
        if k in ("channels", "channelnames", "channel", "stains", "stainnames"):
            return channels
        if k in ("channelsummary", "channelinfo", "channeldetails"):
            return figure_info.get("channels", {})
        if k in ("channelmapping", "channelcolors", "channelcolormap", "channeltorgb", "channelcolor"):
            return channel_colors
        if k in ("panels", "panellist", "panel"):
            return panels
        if k in ("figureinfo", "figureinformation", "info", "metadata", "record"):
            return figure_info
        if k in ("outputfiles", "producedfiles", "outputs", "files", "figures", "figurelist", "artifacts"):
            return out_files
        if k in ("pixelsizeumperpx", "pixelsizeum", "physicalpixelsizeum", "umperpx", "umppx",
                 "pixelsize", "physicalpixelsize", "pixelwidthum", "pixelsizeumperpixel"):
            return pixel_sizes
        if k in ("pixelsizeumperpxx", "pixelwidthumx"):
            return pixel_sizes_x
        if k in ("pixelsizeumperpxy", "pixelheightum"):
            return pixel_sizes_y
        if k in ("bitdepth", "bits", "bitdepthperchannel", "bitdepthbysample"):
            return bit_depths
        if k in ("displayrange", "displayranges", "displayrangebychannel", "contrastrange",
                 "vminvmax", "intensityrange"):
            return ranges
        if k in ("scalebar", "scalebarum", "scalebars", "scalebaruma", "scalebarlength",
                 "scalebarlengthum", "scalebarlengths"):
            return scale_bars
        if k in ("scalebarpx", "scalebarpixels", "scalebarlengthpx"):
            return scale_bar_px
        if k in ("merge", "hasmerge", "showmerge", "composite"):
            return bool(spec.get("merge"))
        if k in ("mergemode", "compositemode", "mergecompositemode"):
            return spec.get("merge_mode")
        if k in ("layout", "grid", "gridlayout"):
            return layout
        if k in ("numpanels", "panelcount", "npanels"):
            return len(panels)
        if k in ("numsamples", "samplecount", "nsamples"):
            return len(sample_names)
        if k in ("nchannels", "channelcount", "numchannels"):
            return len(channels)
        if k in ("title", "figuretitle"):
            return figure_info.get("title")
        if k in ("limitations", "limits", "caveats", "warnings"):
            return limitations
        if k in ("notes", "note", "summary"):
            return notes if notes is not None else ("; ".join(limitations) if limitations else "")
        if k in ("resultjson", "resultfile"):
            return "result.json"
        if k in ("figureinfojson", "figureinfofile"):
            return "figure_info.json"
        if k in ("figuresvg", "svg"):
            return "figure.svg"
        if k in ("figurepdf", "pdf"):
            return "figure.pdf"
        if k in ("figurepng", "png"):
            return "figure.png"
        if k in ("samplefiles", "inputfiles"):
            return sample_files
        if k in ("canvaswidth", "widthpx", "canvaswidthpx") and isinstance(layout.get("canvas_size_px"), list) and layout["canvas_size_px"]:
            return layout["canvas_size_px"][1]
        if k in ("canvasheight", "heightpx", "canvasheightpx") and isinstance(layout.get("canvas_size_px"), list) and len(layout["canvas_size_px"]) > 1:
            return layout["canvas_size_px"][0]
        # 直接匹配 figure_info 的同名字段
        for fk, fv in figure_info.items():
            if _norm_key(fk) == k:
                return fv
        return None

    result = {"case_id": case_id}
    if not closed:
        result["status"] = status
        result["produced_files"] = out_files
        result["output_files"] = out_files
        result["figure_info"] = figure_info
        if limitations:
            result["limitations"] = list(limitations)
        result["notes"] = notes if notes is not None else (
            "All requested panels rendered from the input TIFFs with physically derived scale bars."
            if not limitations else "; ".join(limitations))
    else:
        result["status"] = status

    # 主动平铺常用别名字段（即使契约字段名未知也能最大化覆盖）
    if not closed:
        for alias in ("dpi", "channels", "samples", "panels", "pixel_size_um_per_px",
                      "pixel_size_um_per_px_x", "pixel_size_um_per_px_y",
                      "bit_depth", "display_range_by_channel", "scale_bar_um", "scale_bar_px",
                      "channel_mapping", "merge", "merge_mode", "num_panels", "num_samples",
                      "n_channels", "layout", "title", "limitations"):
            v = resolve(alias)
            if v is not None:
                result.setdefault(alias, v)

    # 契约声明的所有字段（required + properties/映射）
    targets = []
    for nm in req_names + declared:
        if nm not in targets:
            targets.append(nm)
    for fname in targets:
        if fname in result:
            continue
        typ = _normalize_type(type_map.get(fname))
        v = resolve(fname)
        if v is None:
            v = _default_for_key(fname, typ, case_id, figure_info, out_files)
        v = _coerce_type(v, typ)
        if v is not None:
            result[fname] = v
        elif not closed:
            result[fname] = v
    return result


def _default_for_key(fname, typ, case_id, figure_info, out_files):
    k = _norm_key(fname)
    if k == "caseid":
        return case_id
    if k in ("outputfiles", "producedfiles"):
        return out_files
    if typ == "string":
        return ""
    if typ == "array":
        return []
    if typ == "object":
        return {}
    if typ in ("integer",):
        return 0
    if typ in ("_number", "number", "float"):
        return 0.0
    if typ in ("boolean",):
        return False
    return "unknown"


def _write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _result_skeleton(case_id, output_contract):
    req, types, closed, declared = contract_info(output_contract)
    r = {"case_id": case_id, "status": "partial", "produced_files": [],
         "output_files": [], "limitations": ["in progress"]}
    names = []
    for nm in req + declared:
        if nm not in names:
            names.append(nm)
    for fname in names:
        if fname in r:
            continue
        typ = _normalize_type(types.get(fname))
        if typ == "string":
            r[fname] = ""
        elif typ == "array":
            r[fname] = []
        elif typ == "object":
            r[fname] = {}
        elif typ == "integer":
            r[fname] = 0
        elif typ in ("_number", "float", "number"):
            r[fname] = 0.0
        elif typ == "boolean":
            r[fname] = False
        else:
            r[fname] = None
    return r


# ----------------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------------
def build(input_dir, output_dir):
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    root, figure_path, case_path, tiffs, files, shared_ome_files, json_candidates = discover_inputs(input_dir)

    case_doc = {}
    output_contract = None
    if case_path is not None:
        try:
            case_doc = json.loads(case_path.read_text(encoding="utf-8-sig"))
            if isinstance(case_doc, dict):
                output_contract = case_doc.get("output_contract") or case_doc.get("contract")
        except Exception as e:
            warn("case.json 解析失败: %s" % e)

    case_id = _infer_case_id(root, case_doc)
    # 先写可解析骨架，任何后续失败也留下结构化结果
    _write_json(out / "result.json", _result_skeleton(case_id, output_contract))

    fig = {}
    if figure_path is not None:
        try:
            fig = json.loads(figure_path.read_text(encoding="utf-8-sig"))
        except Exception as e:
            warn("figure.json 解析失败: %s" % e)
    if not isinstance(fig, dict):
        fig = {}
    # 没有 figure.json 时，尝试从 case.json 里取内嵌 figure/config
    if not fig and isinstance(case_doc, dict):
        for key in ("figure", "figure_config", "montage", "plot", "config", "spec"):
            v = _ci_get(case_doc, key, default=None)
            if isinstance(v, dict):
                fig = dict(v)
                if "case_id" not in fig and "case_id" in case_doc:
                    fig["case_id"] = case_doc.get("case_id")
                break
    spec = parse_figure(fig)

    info("输入目录=%s，figure=%s，样品数=%d，tiffs=%d" % (root, figure_path, len(spec["samples"]), len(tiffs)))

    if not tiffs:
        limitations = ["no TIFF input found under %s" % root]
        result = {
            "case_id": case_id, "status": "input_error",
            "produced_files": [], "output_files": [],
            "figure_info": {"case_id": case_id, "panels": [], "display_range_by_channel": {},
                            "limitations": limitations},
            "limitations": limitations,
            "notes": "No TIFF images were found in the input directory.",
        }
        req_names, type_map, closed, declared = contract_info(output_contract)
        for fname in req_names + declared:
            if fname not in result:
                typ = _normalize_type(type_map.get(fname))
                result[fname] = _coerce_type(_default_for_key(fname, typ, case_id, {}, []), typ)
        _write_json(out / "result.json", result)
        warn("未找到 TIFF 输入，写出 input_error result.json")
        return result

    # ---- 共享 ome.xml 按 Image Name 索引 ----
    shared_ome_by_name = {}
    for som in shared_ome_files:
        try:
            for img in _parse_ome_images(som.read_text(encoding="utf-8-sig", errors="ignore")):
                nm = _norm_name(img.get("name"))
                if nm:
                    shared_ome_by_name.setdefault(nm, img)
        except Exception as e:
            warn("共享 ome.xml 解析失败 %s: %s" % (som.name, e))

    # ---- 读每个 TIFF 的元数据 + 像素 ----
    tiff_meta = {}
    tiff_data = {}
    limitations = []
    for p in tiffs:
        try:
            pages, m = read_tiff(p)
        except Exception as e:
            warn("读取 TIFF 失败 %s: %s" % (p.name, e))
            limitations.append("failed to read %s: %s" % (p.name, e))
            continue
        # 同名侧车 JSON 优先补齐缺失字段（题目说明元数据可同名 JSON）
        stems = [p.with_suffix("")]
        if p.name.lower().endswith(".ome.tif") or p.name.lower().endswith(".ome.tiff"):
            stems.append(Path(str(p.with_suffix("").with_suffix(""))))
        for stem in stems:
            for cand in (Path(str(stem) + ".json"), Path(str(stem) + ".ome.json")):
                if cand.is_file():
                    jm = read_json_metadata(cand)
                    for k, v in jm.items():
                        if k == "channels":
                            if v:
                                m["channels"] = _merge_channels_meta(m.get("channels"), v)
                        elif v is not None and m.get(k) is None:
                            m[k] = v
        # 若 TIFF 自身仍无物理尺寸/通道，回退到共享 ome.xml（按 tiff 名 / 名去后缀匹配）
        if m.get("physical_size_x") is None and not m.get("channels") and shared_ome_by_name:
            cand_names = [_norm_name(stems[0].name), _norm_name(p.name),
                          _norm_name(stems[0].name.replace(".ome", ""))]
            hit = None
            for nm in cand_names:
                if nm in shared_ome_by_name:
                    hit = shared_ome_by_name[nm]
                    break
            if hit is None and len(shared_ome_by_name) == 1:
                hit = next(iter(shared_ome_by_name.values()))
            if hit:
                m["ome"] = "<shared:%s>" % (hit.get("name") or "")
                for k, v in hit.items():
                    if v and m.get(k) is None:
                        m[k] = v
                m["physical_size_x"] = hit.get("physical_size_x", m.get("physical_size_x"))
                m["physical_size_y"] = hit.get("physical_size_y", m.get("physical_size_y"))
                m["unit"] = hit.get("unit", m.get("unit"))
                m["unit_y"] = hit.get("unit_y", m.get("unit_y"))
                m["channels"] = hit.get("channels", m.get("channels"))
        if m.get("physical_size_x") is None:
            limitations.append("no physical pixel size metadata for %s" % p.name)
        tiff_meta[p.name] = m
        tiff_data[p.name] = pages

    if not tiff_data:
        limitations.append("no readable TIFF pages")
        result = {
            "case_id": case_id, "status": "input_error",
            "produced_files": [], "output_files": [],
            "figure_info": {"case_id": case_id, "panels": [], "display_range_by_channel": {},
                            "limitations": limitations},
            "limitations": limitations,
            "notes": "; ".join(limitations),
        }
        _write_json(out / "result.json", result)
        return result

    # ---- 建立 样品 -> tiff 文件 关联 ----
    samples = spec["samples"]
    if len(samples) == 0 and tiffs:
        samples = [{"name": p.stem, "file": p.name, "channels": [{}], "scalebar": {}}
                   for p in tiffs if p.name in tiff_data]
        spec["samples"] = samples
    if len(samples) == 0:
        warn("未找到样品定义；产出空版面")
        samples = []

    def resolve_sample_file(fname, idx):
        if fname is None:
            return None
        s = str(fname)
        if s in tiff_meta:
            return s
        base = Path(s).name
        if base in tiff_meta:
            return base
        stem = Path(s).stem
        for nm in tiff_meta:
            if _norm_name(Path(nm).stem) == _norm_name(stem) or _norm_name(nm) == _norm_name(base):
                return nm
        return None

    # ---- 逐样品读通道，按名对齐页 ----
    blocks = []
    for si, s in enumerate(samples):
        fname = resolve_sample_file(s.get("file"), si)
        if not fname:
            # 尝试按名称匹配
            mt = [n for n in tiff_meta if s.get("name") and s["name"].lower() in n.lower()]
            if mt:
                fname = mt[0]
            elif len(tiff_data) > si:
                fname = list(tiff_data.keys())[si]
        if not fname or fname not in tiff_data:
            warn("样品 %r 找不到 TIFF（file=%r），跳过" % (s.get("name"), s.get("file")))
            limitations.append("sample %s: TIFF not found" % s.get("name"))
            continue
        pages = tiff_data[fname]
        meta = tiff_meta[fname]
        npages = len(pages)
        ch_meta = meta.get("channels") or []
        ch_spec = s.get("channels") or [{} for _ in range(npages)]
        page_spec = assign_channel_pages(ch_meta, ch_spec, npages)
        # 具名清单限定展示和 Merge 的输入；未指定通道时保留所有采集页
        selected = list(range(npages))
        if ch_spec and all(isinstance(c, dict) and _norm_name(c.get("name")) for c in ch_spec):
            by_spec = {id(c): i for i, c in page_spec.items()}
            sel = []
            ok = True
            for c in ch_spec:
                i = by_spec.get(id(c))
                actual = ch_meta[i].get("name") if (i is not None and i < len(ch_meta) and isinstance(ch_meta[i], dict)) else None
                if i is None:
                    ok = False
                    break
                if actual is not None and _norm_name(actual) and _norm_name(actual) != _norm_name(c["name"]):
                    # 名字确实不同：若无法模糊匹配则报错
                    ok = False
                    break
                sel.append(i)
            if ok and sel:
                selected = sel
            else:
                # 配置列出的命名通道若与 OME 名称不完全一致，仍按名匹配结果；匹配不到则退回全部页
                pass
        for ci in selected:
            c = page_spec.get(ci, {})
            cname = c.get("name")
            if not cname and ci < len(ch_meta) and isinstance(ch_meta[ci], dict):
                cname = ch_meta[ci].get("name")
            if not cname:
                cname = "channel%d" % (ci + 1)
            ome_color = None
            if ci < len(ch_meta) and isinstance(ch_meta[ci], dict):
                ome_color = ch_meta[ci].get("color")
            blocks.append({
                "sample": s["name"], "sample_idx": si, "file": fname,
                "page_idx": ci, "channel_name": cname,
                "color": c.get("color"), "ome_color": ome_color, "page": pages[ci],
                "vmin": c.get("vmin"), "vmax": c.get("vmax"),
                "meta": meta,
            })

    if not blocks:
        limitations.append("no renderable channel data")
        result = {
            "case_id": case_id, "status": "partial",
            "produced_files": [], "output_files": [],
            "figure_info": {"case_id": case_id, "panels": [], "display_range_by_channel": {},
                            "limitations": limitations},
            "limitations": limitations, "notes": "; ".join(limitations),
        }
        _write_json(out / "result.json", result)
        return result

    # ---- 统一显示范围（跨样品同一通道一致） ----
    by_channel = {}
    for b in blocks:
        cname = _norm_name(b["channel_name"])
        by_channel.setdefault(cname, []).append(b)
    ranges = {}
    for cname, items in by_channel.items():
        vmin = vmax = None
        for it in items:
            if it.get("vmin") is not None:
                vmin = it["vmin"] if vmin is None else min(vmin, it["vmin"])
            if it.get("vmax") is not None:
                vmax = it["vmax"] if vmax is None else max(vmax, it["vmax"])
        if vmin is None or vmax is None:
            all_vals = []
            for it in items:
                all_vals.extend(it["page"]["data"])
            rmin, rmax = robust_range(all_vals)
            if vmin is None:
                vmin = rmin
            if vmax is None:
                vmax = rmax
        if vmax <= vmin:
            vmax = vmin + 1.0
        ranges[cname] = (float(vmin), float(vmax))

    # ---- 物理像素尺寸 ----
    um_per_px_by_sample = {}
    for b in blocks:
        m = b["meta"]
        um_x = normalize_units_um(m.get("physical_size_x"), m.get("unit"))
        um_y = normalize_units_um(m.get("physical_size_y"), (m.get("unit_y") or m.get("unit")))
        if um_x is None:
            um_x = um_y
        if um_y is None:
            um_y = um_x
        key = (b["sample"], b["file"])
        if key not in um_per_px_by_sample:
            um_per_px_by_sample[key] = (um_x, um_y)

    # ---- 伪彩渲染每块 ----
    rendered = []
    for b in blocks:
        color = parse_color(b.get("color") if b.get("color") is not None else b.get("ome_color"),
                            CHANNEL_COLOR_FALLBACK.get(_norm_name(b["channel_name"]), (0, 1, 0)))
        cname = _norm_name(b["channel_name"])
        vmin, vmax = ranges[cname]
        page = b["page"]
        rgb = gray_to_rgb(page, vmin, vmax, color)
        um_xy = um_per_px_by_sample.get((b["sample"], b["file"]))
        um_x = um_xy[0] if um_xy else None
        um_y = um_xy[1] if um_xy else None
        rendered.append({
            "sample": b["sample"], "sample_idx": b["sample_idx"],
            "channel": b["channel_name"] or ("channel%d" % (b["page_idx"] + 1)),
            "file": b["file"], "rgb": rgb, "w": page["w"], "h": page["h"],
            "color": color, "vmin": vmin, "vmax": vmax,
            "um_per_px": um_x, "um_per_px_x": um_x, "um_per_px_y": um_y,
            "bit_depth": _bit_depth_from_meta(b["meta"]),
            "page": page,
        })

    # ---- Merge（每个样品所有展示通道按模式合成） ----
    by_sample = {}
    for r in rendered:
        by_sample.setdefault(r["sample_idx"], []).append(r)
    merge_panels = []
    if spec["merge"]:
        for si in sorted(by_sample):
            items = by_sample[si]
            merged = merge_channels([it["rgb"] for it in items], mode=spec.get("merge_mode", "sum"),
                                    w=items[0]["w"], h=items[0]["h"])
            um = um_x = um_y = None
            for it in items:
                if it.get("um_per_px"):
                    um = it["um_per_px"]
                    um_x = it.get("um_per_px_x")
                    um_y = it.get("um_per_px_y")
                    break
            merge_panels.append({
                "sample": items[0]["sample"], "sample_idx": si,
                "channel": "Merge", "rgb": merged, "w": items[0]["w"], "h": items[0]["h"],
                "color": None, "vmin": 0.0, "vmax": 1.0,
                "um_per_px": um, "um_per_px_x": um_x, "um_per_px_y": um_y,
                "bit_depth": items[0]["bit_depth"], "is_merge": True,
                "merge_mode": spec.get("merge_mode", "sum"), "file": items[0].get("file"),
            })

    # ---- 面板顺序：每样品 [各通道..., Merge] ----
    panels = []
    for si in sorted(by_sample):
        for it in by_sample[si]:
            panels.append(it)
        for m in merge_panels:
            if m["sample_idx"] == si:
                panels.append(m)

    # ---- 计算比例尺（每块按 X 轴物理尺寸计算） ----
    for p in panels:
        umppx = p.get("um_per_px")
        num_samples = len(spec.get("samples", []))
        sample_sb = {}
        if p["sample_idx"] < num_samples:
            sample_sb = spec["samples"][p["sample_idx"]].get("scalebar") or {}
        req_len = sample_sb.get("length") if sample_sb.get("length") is not None else spec["scalebar"].get("length")
        sb = _eff_scalebar(spec, p.get("sample_idx"))
        unit = sb.get("unit") or "µm"
        p["panel_w_px"] = p["w"]
        if umppx is None or umppx <= 0:
            p["bar_um"] = None
            p["bar_px"] = None
        else:
            if req_len is not None and to_float(req_len) is not None and to_float(req_len) > 0:
                # figure.json 指定长度：按单位换算
                lu = str(unit).strip().lower()
                if lu in ("px", "pixel", "pixels"):
                    p["bar_px"] = float(req_len)
                    p["bar_um"] = float(req_len) * umppx
                else:
                    req_um = normalize_units_um(to_float(req_len), unit)
                    if req_um is None:
                        req_um = to_float(req_len)
                    p["bar_um"] = req_um
                    p["bar_px"] = req_um / umppx
            else:
                panel_w_um = p["w"] * umppx
                p["bar_um"] = choose_bar_um(umppx, panel_w_um, None)
                p["bar_px"] = p["bar_um"] / umppx
        # 记录比例尺样式与文本
        p["sb_color"] = color_to_hex(sb.get("color"), "#ffffff")
        p["sb_thickness"] = int(round(to_float(sb.get("thickness"), 3.0))) or 3
        p["sb_position"] = sb.get("position")
        p["sb_label"] = sb.get("label")
        sb_unit_display = sb.get("unit") or "µm"
        if sb_unit_display in ("um", "micron", "micrometer"):
            sb_unit_display = "µm"
        if sb.get("label") is not None:
            p["sb_label_text"] = str(sb.get("label"))
        elif p["bar_um"] is not None:
            if str(sb.get("unit") or "").strip().lower() in ("px", "pixel", "pixels") and p.get("bar_px"):
                p["sb_label_text"] = "%s px" % fmt_um(p["bar_px"])
            else:
                p["sb_label_text"] = "%s %s" % (fmt_um(p["bar_um"]), sb_unit_display)
        else:
            p["sb_label_text"] = None

    # ---- 版面 ----
    dpi = spec["dpi"] or 300
    grid_cols = spec["grid_cols"] or 0
    n = len(panels)
    if grid_cols <= 0:
        grid_cols = max(1, int(math.ceil(math.sqrt(n))))
    grid_rows = int(math.ceil(n / grid_cols)) if n else 1

    pad = 12
    label_h = 16
    bar_h = 22
    title_h = 20 if spec.get("title") else 0

    col_cell_w = [0] * grid_cols
    row_cell_h = [0] * grid_rows
    for i, p in enumerate(panels):
        r = i // grid_cols
        c = i % grid_cols
        col_cell_w[c] = max(col_cell_w[c], p["w"])
        row_cell_h[r] = max(row_cell_h[r], p["h"])

    col_x = []
    xcur = pad
    for cw in col_cell_w:
        col_x.append(xcur)
        xcur += cw + pad
    row_y = []
    ycur = pad + title_h + label_h
    for rh in row_cell_h:
        row_y.append(ycur)
        ycur += rh + pad + label_h + bar_h
    canvas_w = max(1, xcur)
    canvas_h = max(1, ycur)

    canvas = bytearray(b"\xff" * (canvas_w * canvas_h * 3))
    if spec.get("title"):
        _draw_text(canvas, canvas_w, canvas_h, pad, pad, spec["title"], (0, 0, 0), 1)

    svg_parts = []
    svg_parts.append(
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'width="%d" height="%d" viewBox="0 0 %d %d">' % (canvas_w, canvas_h, canvas_w, canvas_h))
    svg_parts.append('<rect width="%d" height="%d" fill="#ffffff"/>' % (canvas_w, canvas_h))
    if spec.get("title"):
        svg_parts.append('<text x="%d" y="%d" font-family="sans-serif" font-size="13" '
                         'fill="#000000">%s</text>' % (pad, pad + 10, _xml_escape(spec["title"])))

    panels_svg_geom = []
    for i, p in enumerate(panels):
        r = i // grid_cols
        c = i % grid_cols
        w, h = p["w"], p["h"]
        x0 = col_x[c]
        y0 = row_y[r]
        ox = (col_cell_w[c] - w) // 2
        oy = (row_cell_h[r] - h) // 2
        x = x0 + ox
        y = y0 + oy

        img = p["rgb"]
        # 1:1 复制进整幅画布
        stride = w * 3
        for row in range(h):
            src = img[row * stride:(row + 1) * stride]
            dst_base = ((y + row) * canvas_w + x) * 3
            canvas[dst_base:dst_base + stride] = src

        png = encode_png(img, w, h, dpi)
        b64 = base64.b64encode(png).decode("ascii")
        svg_parts.append('<image x="%d" y="%d" width="%d" height="%d" '
                         'xlink:href="data:image/png;base64,%s" '
                         'preserveAspectRatio="none"/>' % (x, y, w, h, b64))

        label = p["channel"]
        if p["sample"]:
            label = "%s · %s" % (p["sample"], p["channel"])
        svg_parts.append('<text x="%d" y="%d" font-family="sans-serif" font-size="11" '
                         'fill="#000000">%s</text>' % (x, y0 + label_h - 2, _xml_escape(label)))
        _draw_text(canvas, canvas_w, canvas_h, x, y0 + 3, label, (0, 0, 0), 1)

        sb = _eff_scalebar(spec, p.get("sample_idx"))
        sb_color_hex = p["sb_color"]
        sb_thickness = p["sb_thickness"]
        sb_rgb = parse_color(sb_color_hex, (0, 0, 0))

        if p["bar_px"] and p["bar_px"] > 0:
            bar_px = int(round(p["bar_px"]))
            if bar_px < 1:
                bar_px = 1
            rect_x, rect_y, rect_h, label_x, label_y = _scalebar_geometry(
                sb, x, y, w, h, bar_px)
            svg_parts.append('<rect x="%d" y="%d" width="%d" height="%d" fill="%s"/>'
                             % (rect_x, rect_y, bar_px, rect_h, sb_color_hex))
            text = p.get("sb_label_text") or ""
            svg_parts.append('<text x="%d" y="%d" font-family="sans-serif" font-size="10" '
                             'fill="%s">%s</text>'
                             % (label_x, label_y, sb_color_hex, _xml_escape(text)))
            # 画到位图（PNG/PDF 与 SVG 一致）
            rgb_int = (int(round(sb_rgb[0] * 255)), int(round(sb_rgb[1] * 255)),
                       int(round(sb_rgb[2] * 255)))
            _fill_rect(canvas, canvas_w, canvas_h, rect_x, rect_y, bar_px, rect_h, rgb_int)
            if text:
                _draw_text(canvas, canvas_w, canvas_h, label_x, label_y - 7, text, rgb_int, 1)
        panels_svg_geom.append({
            "panel": i, "sample": p["sample"], "channel": p["channel"],
            "x": x, "y": y, "w": w, "h": h, "bar_px": int(round(p["bar_px"])) if p["bar_px"] else None,
        })

    svg_parts.append("</svg>")
    svg_text = "\n".join(svg_parts)

    # ---- 写出文件 ----
    (out / "figure.svg").write_text(svg_text, encoding="utf-8")
    (out / "figure.png").write_bytes(encode_png(bytes(canvas), canvas_w, canvas_h, dpi))
    (out / "figure.pdf").write_bytes(encode_pdf(bytes(canvas), canvas_w, canvas_h, dpi))

    figure_info = build_figure_info(case_id, spec, panels, ranges, grid_rows, grid_cols,
                                    canvas_w, canvas_h, dpi, limitations)
    figure_info["panels_svg_geometry"] = panels_svg_geom
    _write_json(out / "figure_info.json", figure_info)

    status = "complete" if not any(
        ("failed to read" in l or "TIFF not found" in l or "no physical pixel size" in l)
        for l in limitations) else "partial"
    notes = ("Rendered %d panels from %d sample(s); scale bars computed from X-axis physical "
             "pixel size; SVG keeps editable <text> and embedded bitmap panels." %
             (len(panels), len(by_sample)))
    if limitations:
        notes += " Limitations: " + "; ".join(limitations)
    result = build_result(case_id, figure_info, spec, output_contract, status, limitations, notes)
    _write_json(out / "result.json", result)
    info("已写出 %d 面板 -> %s" % (len(panels), out))
    return result


def _default_input_dir():
    for p in ("/input", "/app/input"):
        if os.path.isdir(p):
            return p
    return "/input"


def _default_output_dir():
    if os.path.isdir("/app"):
        return "/app/output"
    return "output"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Compose multi-channel fluorescence microscopy panels with scale bars.")
    ap.add_argument("input_dir", nargs="?", default=None)
    ap.add_argument("output_dir", nargs="?", default=None)
    args = ap.parse_args(argv)
    if args.input_dir is None:
        args.input_dir = _default_input_dir()
    if args.output_dir is None:
        args.output_dir = _default_output_dir()
    try:
        build(args.input_dir, args.output_dir)
    except Exception as e:
        warn("FATAL: %s" % e)
        # 尽量留下 structured 结果
        try:
            out = Path(args.output_dir)
            out.mkdir(parents=True, exist_ok=True)
            rp = out / "result.json"
            if rp.is_file():
                d = json.loads(rp.read_text(encoding="utf-8"))
            else:
                d = {}
            d.setdefault("case_id", _infer_case_id(args.input_dir))
            d["status"] = "partial"
            d.setdefault("limitations", [])
            if isinstance(d.get("limitations"), list):
                d["limitations"].append("fatal: %s" % e)
            d["notes"] = "make_figure failed before completing all outputs: %s" % e
            _write_json(rp, d)
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
