#!/usr/bin/env python3
"""Raster figure text-label replacement (best effort, PIL).

Paints over the target label region with its surrounding background color and
re-renders the corrected text. Designed to touch only the specified box, so
non-target pixels outside the box stay unchanged.

Usage:
    python3 fix_raster_text.py --edits edits.json --src in.png --out out.png

edits.json shape (raster branch):
{
  "edits": [
    {"match": "old text", "replace": "new text",
     "box": [x, y, w, h],               # required: target label bounding box
     "fill": [r, g, b],                 # optional background colour (auto-sampled from border)
     "color": [r, g, b],                # text colour (defaults near-black)
     "size": 18,                        # font size
     "font": "/usr/share/fonts/...",    # optional TTF path (CJK font for Chinese)
     "anchor": "lm|lt"},                # default left-middle
    ...
  ]
}

If PIL or a CJK font is unavailable, this exits non-zero with a clear message
so the calling agent falls back to its documented in-painting strategy instead
of silently producing a wrong image.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception as e:  # pragma: no cover
    print("FATAL: PIL unavailable:", e)
    sys.exit(3)

CJK_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "C:/Windows/Fonts/msyh.ttc",
]


def has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def find_font(preferred: str | None, needs_cjk: bool):
    if preferred and os.path.exists(preferred):
        return preferred
    if not needs_cjk:
        return None
    for p in CJK_CANDIDATES:
        if os.path.exists(p):
            return p
    return None


def sample_fill(img, box):
    x, y, w, h = box
    # Average pixels along the 4 border edges just outside the box.
    pts = []
    for xx in range(max(0, x - 2), x):
        for yy in range(y, min(y + h, img.height)):
            pts.append(img.getpixel((xx, yy)))
    for xx in range(x, min(x + w, img.width)):
        for yy in range(max(0, y - 2), y):
            pts.append(img.getpixel((xx, yy)))
    pts = pts or [img.getpixel((min(x, img.width - 1), min(y, img.height - 1)))]
    n = len(pts)
    return tuple(sum(p[i] for p in pts) // n for i in range(3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edits", required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    with open(a.edits, encoding="utf-8") as f:
        spec = json.load(f)
    img = Image.open(a.src).convert("RGB")
    draw = ImageDraw.Draw(img)

    for e in spec.get("edits", []):
        box = e.get("box")
        if not box or len(box) != 4:
            print("FATAL: each raster edit needs a 4-number box [x,y,w,h]")
            sys.exit(2)
        x, y, w, h = [int(v) for v in box]
        text = e.get("replace", "")
        fill = tuple(int(v) for v in e.get("fill", ())) if e.get("fill") else None
        if fill is None:
            fill = sample_fill(img, (x, y, w, h))
        color = tuple(int(v) for v in e.get("color", (20, 20, 20)))
        size = int(e.get("size", 18))

        # Paint over the box only.
        draw.rectangle([x, y, x + w, y + h], fill=fill)

        # Fit font size to the box (shrink until it fits or floor reached).
        fsize = size
        font_path = find_font(e.get("font"), has_cjk(text))
        if has_cjk(text) and not font_path:
            print("FATAL: CJK text present but no CJK font found; "
                  "do not render garbled glyphs.")
            sys.exit(3)
        while fsize >= 7:
            try:
                font = ImageFont.truetype(font_path, fsize) if font_path else ImageFont.load_default()
            except Exception:
                font = ImageFont.load_default()
            tb = draw.textbbox((0, 0), text, font=font, anchor="lm")
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            if tw <= w and th <= h:
                break
            fsize -= 2
        tx = x + max(2, (w - tw) // 2)
        ty = y + h // 2
        draw.text((tx, ty), text, font=font, fill=color, anchor="lm")

    img.save(a.out)
    print("raster edit ok:", a.out)


if __name__ == "__main__":
    main()