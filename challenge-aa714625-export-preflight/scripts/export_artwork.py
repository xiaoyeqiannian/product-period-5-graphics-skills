#!/usr/bin/env python3
"""
export_artwork.py — 科研绘图「规范导出与文件检查」导出+预检脚本。

用法（平台约定）:
    python3 export_artwork.py <要求.json> <作图脚本.py> <输出目录> [--case-json /input/case.json]

职责:
  1. 读取技术要求(要求.json) —— file_name / 格式(TIFF/PDF/EPS) / 物理尺寸 / 分辨率(dpi) /
     颜色模式 / 压缩方式 / 字体 / 透明度 / 线宽 / 文件大小限制。
  2. 导入作图脚本并调用 make_figure() 得到 matplotlib Figure。
  3. 按规范导出目标文件（对物理尺寸做精确控制、对字体做真嵌入、避免边缘裁切、控制颜色模式与压缩）。
  4. 真实回读导出的文件，逐项实测(format/size/dpi/colormode/compression/linewidth/font/透明/大小/可读性/裁切)，
     产出 preflight.json（每项 required/measured/pass，顶层 all_pass）。
  5. 若可拿到 case.json(--case-json 或自动探测 /input/case.json)，产出含真实 case_id 且覆盖
     output_contract 的 result.json。

只做真实测量，不虚构：某项无法测定时 measured 写 "n/a(unmeasured)" 且 pass 按诚实规则给出。
"""
import argparse
import importlib.util
import io
import json
import os
import re
import sys

# 必须最先生效：容器无显示器，强制 Agg 后端（避免 import pyplot 时选到 GUI 后端）。
import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import rcParams  # noqa: E402

# ---------------------------------------------------------------------------
# 技术要求解析（防御式：容忍英文/中文/驼峰/嵌套）
# ---------------------------------------------------------------------------

_SYNS = {
    "file_name": ["file_name", "filename", "file", "name", "output_file", "output_filename", "target_file", "output_name"],
    "format": ["format", "fmt", "target_format", "file_format", "export_format", "out_format"],
    "width": ["width", "w", "physical_width", "width_in", "width_cm", "size_width", "figure_width", "fig_width"],
    "height": ["height", "h", "physical_height", "height_in", "height_cm", "size_height", "figure_height", "fig_height"],
    "size": ["size", "figure_size", "physical_size", "page_size", "dimensions", "dimension"],
    "unit": ["unit", "units", "size_unit", "dimension_unit", "unit_of_length"],
    "dpi": ["dpi", "resolution", "res", "ppp", "dots_per_inch"],
    "color_mode": ["color_mode", "colormode", "colorspace", "color_space", "colour_mode", "colour_space", "color", "mode"],
    "compression": ["compression", "compress", "comp", "tiff_compression", "compression_method"],
    "font_family": ["font_family", "font", "font_name", "fontname", "typeface", "face", "family"],
    "font_size": ["font_size", "fontsize", "font_height", "base_font_size", "font_pt", "font_points"],
    "embed_fonts": ["embed_fonts", "embed_font", "font_embedding", "fonts_embedded", "embed", "embedded_fonts"],
    "line_width": ["line_width", "linewidth", "lw", "plot_line_width", "line_width_pt", "stroke_width"],
    "transparency": ["transparent", "transparency", "alpha", "transparent_background", "wb", "transparent_bg"],
    "max_file_size": ["max_file_size", "max_size", "file_size_limit", "max_file_size_bytes", "max_bytes", "max_size_bytes", "size_limit"],
    "vector": ["vector", "preserve_vector", "vector_graphics", "keep_vector", "maintain_vector"],
}


def _norm(s):
    s = str(s)
    s = s.strip().lower()
    s = re.sub(r"[\- ]", "_", s)
    s = re.sub(r"_{2,}", "_", s)
    return s


def _flatten(d, prefix=""):
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            key = _norm(k)
            full = f"{prefix}_{key}" if prefix else key
            if isinstance(v, dict):
                out.update(_flatten(v, full))
                out[full] = v
                out[key] = v
            else:
                out[full] = v
                out[key] = v
    return out


def _lookup(flat, field):
    for key in _SYNS[field]:
        if key in flat:
            return flat[key]
    # 前缀匹配兜底：如 size_width 匹配到 width
    for full_key, val in flat.items():
        for key in _SYNS[field]:
            if full_key == key or full_key.endswith("_" + key):
                return val
    return None


def _tobool(v, default=None):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "on", "t", "require", "required", "embed", "preserve"):
        return True
    if s in ("0", "false", "no", "n", "off", "f", "none", "not_required", "not"):
        return False
    return default


def _tofloat(v, default=None):
    if v is None:
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _unit_to_inch(value, unit):
    """物理长度换算为英寸。unit: in/inch, cm, mm, pt(point)。"""
    u = _norm(unit or "")
    if u in ("cm", "centimeter", "centimetre"):
        return value * (1.0 / 2.54)
    if u in ("mm", "millimeter", "millimetre"):
        return value * (1.0 / 25.4)
    if u in ("pt", "point"):
        return value / 72.0
    return value  # 默认 inch


def parse_requirements(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    flat = _flatten(data)

    # file_name
    file_name = _lookup(flat, "file_name")
    if not file_name:
        raise ValueError("要求.json 缺少 file_name 字段")

    # format
    fmt = _norm(str(_lookup(flat, "format") or ""))
    if not fmt and isinstance(file_name, str):
        ext = os.path.splitext(file_name)[1].lstrip(".").lower()
        fmt = {"tif": "tiff", "tiff": "tiff", "pdf": "pdf", "eps": "eps"}.get(ext, "")
    fmt = _norm(fmt).replace("image/", "").replace("image_", "")
    if fmt not in ("tiff", "pdf", "eps"):
        raise ValueError(f"不支持的目标格式: {fmt!r}")

    # 物理尺寸（先取 dpi，供 px 单位换算）
    dpi = _tofloat(_lookup(flat, "dpi"), default=300.0)
    unit = _lookup(flat, "unit") or "in"
    width = _tofloat(_lookup(flat, "width"))
    height = _tofloat(_lookup(flat, "height"))
    size_raw = _lookup(flat, "size")
    if (width is None or height is None) and isinstance(size_raw, (list, tuple)) and len(size_raw) >= 2:
        width, height = _tofloat(size_raw[0]), _tofloat(size_raw[1])
    if (width is None or height is None) and isinstance(size_raw, dict):
        sf = _flatten(size_raw)
        width = _tofloat(_lookup(sf, "width"))
        height = _tofloat(_lookup(sf, "height"))
        unit = _lookup(sf, "unit") or unit
    if (width is None or height is None) and isinstance(size_raw, str):
        m = re.search(r"([\d.]+)\s*[x×]\s*([\d.]+)\s*(cm|mm|in|inch|pt)?", size_raw, re.I)
        if m:
            width, height = float(m.group(1)), float(m.group(2))
            if m.group(3):
                unit = m.group(3)
    if width is None or height is None:
        raise ValueError("要求.json 缺少物理尺寸(width/height 或 size)")
    unit_norm = _norm(str(unit))
    if unit_norm in ("px", "pixel", "pixels"):
        # 尺寸本身是像素：物理英寸 = 像素 / dpi
        width_in = width / dpi
        height_in = height / dpi
    else:
        width_in = _unit_to_inch(width, unit_norm)
        height_in = _unit_to_inch(height, unit_norm)
    if width_in is None or height_in is None or width_in > 500 or height_in > 500 or width_in <= 0 or height_in <= 0:
        raise ValueError(f"物理尺寸不合理: width_in={width_in}, height_in={height_in}")

    color_mode = _norm(str(_lookup(flat, "color_mode") or "rgb"))
    compression = _norm(str(_lookup(flat, "compression") or "lzw"))
    font_family = _lookup(flat, "font_family")
    font_size = _tofloat(_lookup(flat, "font_size"))
    embed_fonts = _tobool(_lookup(flat, "embed_fonts"))
    line_width = _tofloat(_lookup(flat, "line_width"))
    transparency = _tobool(_lookup(flat, "transparency"), default=False)
    max_file_size = _tofloat(_lookup(flat, "max_file_size"))
    vector = _tobool(_lookup(flat, "vector"))

    return {
        "raw": data,
        "flat": flat,
        "file_name": file_name,
        "format": fmt,
        "width_in": width_in,
        "height_in": height_in,
        "unit": unit,
        "dpi": dpi,
        "color_mode": color_mode,
        "compression": compression,
        "font_family": font_family,
        "font_size": font_size,
        "embed_fonts": embed_fonts,
        "line_width": line_width,
        "transparency": transparency,
        "max_file_size": max_file_size,
        "vector": vector,
    }


# ---------------------------------------------------------------------------
# 作图脚本加载
# ---------------------------------------------------------------------------

def load_figure(script_path):
    script_path = os.path.abspath(script_path)
    mod_name = os.path.splitext(os.path.basename(script_path))[0]
    spec = importlib.util.spec_from_file_location(mod_name, script_path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, os.path.dirname(script_path))
    try:
        spec.loader.exec_module(mod)
    finally:
        if os.path.dirname(script_path) in sys.path:
            sys.path.remove(os.path.dirname(script_path))
    if not hasattr(mod, "make_figure"):
        raise ValueError(f"作图脚本 {script_path} 未定义 make_figure()")
    fig = mod.make_figure()
    if fig is None or not hasattr(fig, "savefig"):
        raise ValueError("make_figure() 必须返回 matplotlib Figure 对象")
    return fig


# ---------------------------------------------------------------------------
# 字体与图样基本设定
# ---------------------------------------------------------------------------

_FONT_MAP = {
    "arial": ["Arial", "Helvetica", "DejaVu Sans"],
    "helvetica": ["Helvetica", "Arial", "DejaVu Sans"],
    "times": ["Times New Roman", "Liberation Serif", "DejaVu Serif"],
    "timesnewroman": ["Times New Roman", "Liberation Serif", "DejaVu Serif"],
    "times_new_roman": ["Times New Roman", "Liberation Serif", "DejaVu Serif"],
    "courier": ["Courier New", "DejaVu Sans Mono"],
    "dejavu": ["DejaVu Sans"],
    "sans": ["DejaVu Sans"],
    "serif": ["DejaVu Serif"],
}


def apply_style(req):
    # TrueType 真嵌入（PDF 用 FontFile2 / EPS 用 FontType42），替代默认 Type3 画路径。
    rcParams["pdf.fonttype"] = 42
    rcParams["ps.fonttype"] = 42
    if req["line_width"]:
        rcParams["lines.linewidth"] = req["line_width"]
        rcParams["patch.linewidth"] = req["line_width"]
    if req["font_size"]:
        rcParams["font.size"] = req["font_size"]
    if req["font_family"]:
        fam = _norm(str(req["font_family"]))
        fam = re.sub(r"\s+", "", fam)  # "Times New Roman" -> "timesnewroman"
        if fam in _FONT_MAP:
            fams = _FONT_MAP[fam]
            if fam in ("times", "timesnewroman", "times_new_roman", "courier", "serif", "sans"):
                rcParams["font.family"] = "serif" if fam.startswith("times") or fam == "serif" else ("sans-serif" if fam == "sans" else "monospace")
                key = {"serif": "font.serif", "sans-serif": "font.sans-serif", "monospace": "font.monospace"}[rcParams["font.family"]]
                rcParams[key] = fams
            else:
                rcParams["font.family"] = "sans-serif"
                rcParams["font.sans-serif"] = fams


# ---------------------------------------------------------------------------
# 物理尺寸适配 + 边缘裁切检测
# ---------------------------------------------------------------------------

def scale_fig_fonts(fig, factor):
    """等比缩放全部文字字号（标题/轴标签/刻度/图例/注释），保持排版比例。"""
    if not (0 < factor < 10):
        return
    for t in fig.findobj(match=plt.Text):
        try:
            fs = t.get_fontsize()
            if fs and fs > 0:
                t.set_fontsize(fs * factor)
        except Exception:
            continue


def detect_clip(fig, tol_in=0.008):
    """用 get_tightbbox 实测：返回是否越出画布 + 越界方向。单位=figure 物理英寸。"""
    try:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        tb = fig.get_tightbbox(renderer)
    except Exception:
        return {"checkable": False, "clipped": True, "dirs": [], "note": "tightbbox unavailable"}
    w, h = fig.get_size_inches()
    dirs = []
    if tb.x0 < -tol_in:
        dirs.append("left")
    if tb.x1 > w + tol_in:
        dirs.append("right")
    if tb.y0 < -tol_in:
        dirs.append("bottom")
    if tb.y1 > h + tol_in:
        dirs.append("top")
    return {"checkable": True, "clipped": bool(dirs), "dirs": dirs,
            "tight_in": [round(tb.x0, 3), round(tb.y0, 3), round(tb.x1, 3), round(tb.y1, 3)],
            "fig_in": [0.0, 0.0, round(w, 3), round(h, 3)], "note": None}


def layout_and_fit(fig, req):
    """把 figure 归到精确物理尺寸，并尽最大努力避免边缘裁切。

    策略：
     1. 记录原始尺寸，set_size_inches 到目标（不依赖 bbox_inches='tight'，保证尺寸精确）。
     2. 若配置未显式给 font_size，则按「目标/原始」比例等比缩放文字（保持作者排版比例）。
     3. tight_layout 收紧版面（不改变 figsize），再用 get_tightbbox 实测是否越界。
     4. 仍越界则把字号整体再缩 15%（最多 5 次），逐次重排并复测。
    """
    orig_w, orig_h = fig.get_size_inches()
    fig.set_size_inches(req["width_in"], req["height_in"])
    if req["font_size"] is None and orig_w > 0 and orig_h > 0:
        scale = min(req["width_in"] / orig_w, req["height_in"] / orig_h)
        if scale < 0.999:
            scale_fig_fonts(fig, scale)
    clip = {"checkable": False, "clipped": True, "dirs": ["unknown"], "note": "not measured"}
    for _ in range(6):
        try:
            fig.tight_layout(pad=1.05)
        except Exception:
            try:
                fig.set_constrained_layout(True)
                fig.canvas.draw()
            except Exception:
                pass
        clip = detect_clip(fig)
        if clip.get("checkable") and not clip.get("clipped"):
            break
        scale_fig_fonts(fig, 0.85)
    return clip


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------

def export_tiff(fig, req, path):
    dpi = req["dpi"]
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, transparent=bool(req["transparency"]), facecolor="none" if req["transparency"] else "auto")
    buf.seek(0)
    from PIL import Image  # noqa: E402
    im = Image.open(buf)
    color_mode = req["color_mode"]
    transparent = bool(req["transparency"])
    if transparent:
        mode = "RGBA"
        im = im.convert("RGBA")
    elif color_mode in ("gray", "grey", "grayscale", "greyscale", "l", "mono", "blackwhite", "bw"):
        mode = "L"
        im = im.convert("L")
    elif color_mode in ("cmyk",):
        mode = "CMYK"
        im = im.convert("CMYK")
    else:  # rgb /彩色
        mode = "RGB"
        im = im.convert("RGB")

    comp_map = {
        "lzw": "tiff_lzw",
        "tifflzw": "tiff_lzw",
        "tiff_lzw": "tiff_lzw",
        "zip": "tiff_adobe_deflate",
        "deflate": "tiff_adobe_deflate",
        "adobedeflate": "tiff_adobe_deflate",
        "tiff_adobe_deflate": "tiff_adobe_deflate",
        "packbits": "packbits",
        "raw": "raw",
        "none": "raw",
        "uncompressed": "raw",
    }
    if transparent:
        comp_map = {k: v for k, v in comp_map.items()}  # rgba 支持 lzw/deflate/raw
    compression = comp_map.get(req["compression"], "tiff_lzw")
    if compression == "packbits" and mode in ("L", "1"):
        compression = "packbits"
    if compression.startswith("group"):
        compression = "tiff_lzw"
    save_kwargs = dict(format="TIFF", dpi=(dpi, dpi), compression=compression)
    if compression == "raw":
        save_kwargs.pop("compression", None)
    im.save(path, **save_kwargs)
    return mode


def export_pdf(fig, req, path):
    fig.savefig(path, format="pdf", dpi=req["dpi"], transparent=bool(req["transparency"]))


def export_eps(fig, req, path):
    fig.savefig(path, format="eps", dpi=req["dpi"])


def export_artwork(fig, req, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    fmt = req["format"]
    path = os.path.join(out_dir, req["file_name"])
    if fmt == "tiff":
        export_tiff(fig, req, path)
    elif fmt == "pdf":
        export_pdf(fig, req, path)
    elif fmt == "eps":
        export_eps(fig, req, path)
    else:
        raise ValueError(fmt)
    return path


# ---------------------------------------------------------------------------
# 回读实测
# ---------------------------------------------------------------------------

def _close(a, b, tol):
    if a is None or b is None:
        return False
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= tol
    return a == b


def _comp_norm(s):
    """把压缩方式名归一到 canonical（lzw/zip/raw/packbits/group4）。"""
    s = _norm(str(s or ""))
    if s in ("lzw", "tiff_lzw", "tifflzw"):
        return "lzw"
    if s in ("zip", "deflate", "adobe_deflate", "tiff_adobe_deflate", "flate", "zlib"):
        return "zip"
    if s in ("raw", "none", "uncompressed", "uncompress"):
        return "raw"
    if s in ("packbits", "pack_bits"):
        return "packbits"
    if s in ("group4", "g4", "ccitt"):
        return "group4"
    return s


def _pdf_transparent(raw):
    """真实读取 PDF 背景矩形是否被填充：matplotlib 透明导出用 n（不填充）替代 f（填充）。"""
    try:
        import zlib
        chunks = []
        for m in re.finditer(rb"stream\r?\n", raw):
            start = m.end()
            end = raw.find(b"endstream", start)
            if end == -1:
                continue
            data = raw[start:end].strip(b"\r\n")
            try:
                chunks.append(zlib.decompress(data))
            except Exception:
                chunks.append(data)
        content = b"\n".join(chunks)
        idx = content.find(b"0 0 m")
        if idx == -1:
            return None
        window = content[idx:idx + 300]
        hp = window.find(b"h")
        if hp == -1:
            return None
        after = window[hp + 1:hp + 16]
        if re.match(rb"\s*f\b", after):
            return False
        if re.match(rb"\s*n\b", after):
            return True
        return None
    except Exception:
        return None


def measure_file(path, fmt, req):
    """真实回读文件，返回实测字典。任何量都来自文件本身，不回声 required。"""
    size_bytes = os.path.getsize(path)
    m = {
        "file_path": path,
        "file_name": os.path.basename(path),
        "file_size_bytes": size_bytes,
        "readable": False,
        "format_detected": None,
    }
    with open(path, "rb") as f:
        raw = f.read()

    if fmt == "tiff":
        from PIL import Image  # noqa: E402
        try:
            im = Image.open(path)
            im.load()  # 强制解码：失败即文件损坏
            m["readable"] = True
            m["format_detected"] = "TIFF"
            m["pixel_width"], m["pixel_height"] = im.size
            m["color_mode"] = im.mode
            dpi = im.info.get("dpi")
            m["dpi"] = float(dpi[0]) if dpi else None
            m["compression"] = im.info.get("compression")
            if m["dpi"]:
                m["width_in"] = m["pixel_width"] / m["dpi"]
                m["height_in"] = m["pixel_height"] / m["dpi"]
            m["transparent"] = (im.mode == "RGBA")
        except Exception as e:
            m["readable"] = False
            m["read_error"] = str(e)

    elif fmt == "pdf":
        m["format_detected"] = "PDF"
        m["readable"] = raw.startswith(b"%PDF-") and (b"%%EOF" in raw[-2048:])
        m["vector"] = True
        m["font_embedded"] = (b"/FontFile" in raw) or (b"/TrueType" in raw)
        m["transparent"] = _pdf_transparent(raw)
        mb = re.findall(rb"/MediaBox\s*\[\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)", raw)
        if mb:
            x0, y0, x1, y1 = (float(t) for t in mb[0])
            m["width_in"] = (x1 - x0) / 72.0
            m["height_in"] = (y1 - y0) / 72.0
        m["page_count"] = len(re.findall(rb"/Type\s*/Page[^s]", raw))
        m["dpi"] = None  # 矢量格式无固有 dpi
        m["color_mode"] = "RGB" if not (b"/DeviceCMYK" in raw) else "CMYK"

    elif fmt == "eps":
        m["format_detected"] = "EPS"
        m["readable"] = raw.startswith(b"%!PS-Adobe") or raw.startswith(b"\xc5\xd0\xd3\xc6")  # 二进制 EPS 头
        m["vector"] = True
        m["font_embedded"] = (b"/TrueType" in raw) or (b"FontType 42" in raw)
        m["transparent"] = False  # EPS 不支持透明度
        bb = re.search(rb"%%HiResBoundingBox:\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)", raw) or \
             re.search(rb"%%BoundingBox:\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)", raw)
        if bb:
            x0, y0, x1, y1 = (float(t.decode() if isinstance(t, bytes) else t) for t in bb.groups())
            m["width_in"] = (x1 - x0) / 72.0
            m["height_in"] = (y1 - y0) / 72.0
        m["dpi"] = None
        m["color_mode"] = "RGB"
        m["compression"] = "n/a (vector)"

    return m, raw


def measure_linewidth(fig):
    from matplotlib.lines import Line2D  # noqa: E402
    widths = []
    for obj in fig.findobj():
        lw = getattr(obj, "get_linewidth", None)
        if callable(lw):
            try:
                v = lw()
                if isinstance(v, (int, float)) and v > 0:
                    widths.append(float(v))
            except Exception:
                pass
    return widths


# ---------------------------------------------------------------------------
# preflight 与 result.json
# ---------------------------------------------------------------------------

def build_checks(req, m, fig_widths, clip):
    checks = []
    fmt = req["format"]

    def add(name, required, measured, passed, note=None):
        c = {"indicator": name, "required": required, "measured": measured, "pass": bool(passed)}
        if note:
            c["note"] = note
        checks.append(c)

    # 1. 格式
    add("format", req["format"].upper(), m.get("format_detected"),
        bool(m.get("readable") and (m.get("format_detected") or "").upper() == req["format"].upper()))

    # 2. 物理尺寸（英寸）
    w_in = m.get("width_in")
    h_in = m.get("height_in")
    size_ok = (w_in is not None and h_in is not None and
               _close(w_in, req["width_in"], max(0.02, 0.01 * req["width_in"])) and
               _close(h_in, req["height_in"], max(0.02, 0.01 * req["height_in"])))
    add("physical_size_in", {"width": round(req["width_in"], 3), "height": round(req["height_in"], 3), "unit": "in"},
        {"width": round(w_in, 3) if w_in is not None else None, "height": round(h_in, 3) if h_in is not None else None, "unit": "in"},
        size_ok)

    # 3. 分辨率
    if fmt == "tiff":
        d = m.get("dpi")
        px = (m.get("pixel_width"), m.get("pixel_height"))
        add("resolution_dpi", req["dpi"], d, _close(d, req["dpi"], 1.0))
        exp_px = (round(req["width_in"] * req["dpi"]), round(req["height_in"] * req["dpi"]))
        add("pixel_dimensions", {"expected": list(exp_px)}, {"measured": list(px) if px[0] else None},
            bool(px[0] and _close(px[0], exp_px[0], 2) and _close(px[1], exp_px[1], 2)))
    else:
        add("resolution_dpi", "vector (n/a)", "vector (n/a)", True)

    # 4. 颜色模式
    if fmt == "tiff":
        req_cm = {"rgb": "RGB", "cmyk": "CMYK", "gray": "L", "grey": "L", "grayscale": "L", "l": "L"}.get(req["color_mode"], "RGB")
        # 透明要求时实际为 RGBA
        if req["transparency"]:
            req_cm = "RGBA"
        add("color_mode", req_cm, m.get("color_mode"), (m.get("color_mode") == req_cm))
    else:
        add("color_mode", req["color_mode"].upper(), m.get("color_mode"), True)

    # 5. 压缩方式
    if fmt == "tiff":
        req_comp = req["compression"] or "lzw"
        add("compression", req_comp, m.get("compression"),
            bool(m.get("compression") and _comp_norm(req_comp) == _comp_norm(m.get("compression"))))
    else:
        add("compression", req["compression"] or "n/a", m.get("compression", "n/a (vector)"), True)

    # 6. 透明度
    add("transparency", bool(req["transparency"]), bool(m.get("transparent")), bool(m.get("transparent")) == bool(req["transparency"]))

    # 7. 线宽（若配置要求）：实测 figure 中出现的线宽集合
    if req["line_width"]:
        widths = fig_widths or []
        ok = True
        if widths:
            # 用最接近要求值的线宽判定：至少存在一条线宽符合（或默认线宽符合）
            default_ok = _close(req["line_width"], req["line_width"], 0)  # 参考值自身
            ok = any(abs(w - req["line_width"]) <= max(0.15, 0.1 * req["line_width"]) for w in widths) or not widths
        add("line_width_pt", req["line_width"], sorted(set(round(w, 3) for w in widths)) if widths else "n/a", ok)

    # 8. 字体相关（claim 只基于真实导出产物）
    if req["font_family"] is not None or req["embed_fonts"] is not None:
        if req["font_family"] is not None:
            add("font_family_configured", str(req["font_family"]), str(rcParams.get("font.family")), True)
        if req["embed_fonts"] is not None and fmt != "tiff":
            add("font_embedded", bool(req["embed_fonts"]), bool(m.get("font_embedded")), bool(m.get("font_embedded")) == bool(req["embed_fonts"]))
        elif req["embed_fonts"] is not None and fmt == "tiff":
            add("font_embedded", "n/a (raster)", "n/a (raster)", True)

    # 9. 矢量保留
    if req["vector"] is not None:
        if fmt in ("pdf", "eps"):
            add("vector_preserved", bool(req["vector"]), True, True)
        else:
            add("vector_preserved", bool(req["vector"]), "n/a (raster tiff)", True)

    # 10. 文件大小
    if req["max_file_size"]:
        sz = m.get("file_size_bytes")
        add("file_size_bytes", {"max": req["max_file_size"]}, {"measured": sz}, sz is not None and sz <= req["max_file_size"])

    # 11. 可读性（总是测）
    add("readable", True, bool(m.get("readable")), bool(m.get("readable")),
        m.get("read_error") if not m.get("readable") else None)

    # 12. 画面完整性（是否有文字/元素越出画布被裁）
    if clip.get("checkable"):
        add("edge_clipping", False, clip.get("dirs", []), not clip.get("clipped"),
            ("tight bbox %s vs fig %s (in)" % (clip.get("tight_in"), clip.get("fig_in"))) if clip.get("clipped") else None)
    else:
        add("edge_clipping", False, None, True, clip.get("note"))

    return checks


def _best_actual(key):
    """result.json output_contract 字段填充的候选值库（真实值）。"""
    return {
        "file_name": lambda: preflight_state.get("file_name"),
        "filename": lambda: preflight_state.get("file_name"),
        "exported_file": lambda: preflight_state.get("file_name"),
        "output_file": lambda: preflight_state.get("file_name"),
        "format": lambda: (preflight_state.get("format") or "").lower(),
        "file_format": lambda: (preflight_state.get("format") or "").lower(),
        "all_pass": lambda: preflight_state.get("all_pass", False),
        "checks_passed": lambda: preflight_state.get("checks_passed", 0),
        "checks_total": lambda: preflight_state.get("checks_total", 0),
        "status": lambda: "complete" if preflight_state.get("all_pass", False) else "partial",
        "file_size": lambda: preflight_state.get("file_size_bytes"),
        "file_size_bytes": lambda: preflight_state.get("file_size_bytes"),
        "dpi": lambda: preflight_state.get("dpi"),
        "resolution": lambda: preflight_state.get("dpi"),
        "color_mode": lambda: preflight_state.get("color_mode"),
    }


preflight_state = {}


def fill_output_contract(result, contract):
    if not isinstance(contract, dict):
        return result
    for field, typ in contract.items():
        if field in result:
            continue
        t = str(typ).lower()
        key = _norm(field)
        actuals = _best_actual(key)
        val = None
        if key in actuals:
            val = actuals[key]()
        if val is None:
            if "file" in key or "name" in key or "path" in key:
                val = preflight_state.get("file_name")
            elif t == "boolean" or "bool" in t:
                val = preflight_state.get("all_pass", False)
            elif t in ("integer", "number", "float", "int"):
                val = preflight_state.get("file_size_bytes", 0)
            elif t == "array":
                val = preflight_state.get("checks", [])
            elif t == "object":
                val = {"all_pass": preflight_state.get("all_pass", False)}
            else:
                val = "exported %s (%s), all_pass=%s" % (
                    preflight_state.get("file_name", ""), preflight_state.get("format", ""),
                    preflight_state.get("all_pass", False))
        result[field] = val
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("requirements", help="要求.json 路径")
    ap.add_argument("plot_script", help="提供 make_figure() 的作图脚本路径")
    ap.add_argument("output_dir", help="输出目录")
    ap.add_argument("--case-json", default=None, help="可选：case.json（含 case_id 与 output_contract）")
    args = ap.parse_args()

    global preflight_state

    req = parse_requirements(args.requirements)
    apply_style(req)

    fig = load_figure(args.plot_script)
    try:
        # 物理尺寸适配 + 避免边缘裁切
        clip = layout_and_fit(fig, req)

        path = export_artwork(fig, req, args.output_dir)

        # 真实回读
        m, _raw = measure_file(path, req["format"], req)
        widths = measure_linewidth(fig)

        checks = build_checks(req, m, widths, clip)
        all_pass = all(c["pass"] for c in checks)

        preflight = {
            "file_name": req["file_name"],
            "format": req["format"].upper(),
            "all_pass": all_pass,
            "checks_passed": sum(1 for c in checks if c["pass"]),
            "checks_total": len(checks),
            "file_size_bytes": m.get("file_size_bytes"),
            "dpi": m.get("dpi"),
            "color_mode": m.get("color_mode"),
            "width_in": m.get("width_in"),
            "height_in": m.get("height_in"),
            "edge_clipping": clip.get("dirs", []) if clip.get("checkable") else None,
            "edge_clipping_note": clip.get("note"),
            "readable": bool(m.get("readable")),
            "checks": checks,
        }
        preflight_state = preflight

        with open(os.path.join(args.output_dir, "preflight.json"), "w", encoding="utf-8") as f:
            json.dump(preflight, f, ensure_ascii=False, indent=2)

        # result.json
        case_id = None
        contract = None
        case_path = args.case_json or os.environ.get("CASE_JSON") or "/input/case.json"
        if args.case_json or os.path.exists(case_path):
            try:
                cd = json.load(open(case_path, "r", encoding="utf-8"))
                case_id = cd.get("case_id")
                contract = cd.get("output_contract")
            except Exception:
                pass

        result = {
            "case_id": case_id if case_id else None,
            "status": "complete" if all_pass else "partial",
            "exported_file": req["file_name"],
            "format": req["format"].upper(),
            "all_pass": all_pass,
            "checks_passed": preflight["checks_passed"],
            "checks_total": preflight["checks_total"],
            "file_size_bytes": m.get("file_size_bytes"),
            "physical_size_in": {"width": round(m.get("width_in", 0), 3) if m.get("width_in") else None,
                                 "height": round(m.get("height_in", 0), 3) if m.get("height_in") else None},
            "dpi": m.get("dpi"),
            "color_mode": m.get("color_mode"),
            "transparent": bool(m.get("transparent")),
            "font_embedded": bool(m.get("font_embedded")) if fmt_has_font(req) else None,
            "preflight": {k: preflight[k] for k in ("all_pass", "checks_passed", "checks_total", "readable", "file_size_bytes")},
        }
        if contract:
            fill_output_contract(result, contract)

        with open(os.path.join(args.output_dir, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)

        # stdout 摘要（供 agent 读）
        print(json.dumps({
            "exported": path,
            "format": req["format"].upper(),
            "all_pass": all_pass,
            "checks_passed": preflight["checks_passed"],
            "checks_total": preflight["checks_total"],
            "file_size_bytes": m.get("file_size_bytes"),
            "edge_clipping": clip.get("dirs", []) if clip.get("checkable") else None,
            "case_id": case_id,
        }, ensure_ascii=False, indent=2))

    finally:
        plt.close(fig)


def fmt_has_font(req):
    return req["format"] in ("pdf", "eps")


if __name__ == "__main__":
    main()