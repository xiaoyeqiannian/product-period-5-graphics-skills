#!/usr/bin/env python3
"""Deterministic SVG text-label replacement for figure text correction.

Only target <text> elements are rewritten; every other byte of the SVG is left
untouched, so non-target graphics are preserved exactly.

Usage:
    python3 fix_svg_text.py --edits edits.json --src in.svg --out out.svg

edits.json shape:
{
  "lang": "zh|en|bilingual",            # informational
  "edits": [
    {"match": "old text or substring",   # matched against the rendered text content
     "replace": "new text",              # may contain "\n" for an explicit line break
     "wrap": 12,                         # optional: soft-wrap limit (chars)
     "font": "Noto Sans CJK SC",         # optional: force font-family on the element
     "fallback_style": false},           # keep original style by default
    ...
  ]
}

Matching rule: `match` is searched as a substring of each text element's
rendered text (tags stripped). The FIRST element whose content contains the
match wins; keep matches unambiguous (use enough of the original text).
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys

TEXT_BLOCK = re.compile(r"<text\b[^>]*>.*?</text>", re.DOTALL)
TAG_STRIP = re.compile(r"<[^>]+>")
OPEN_TAG = re.compile(r"^(<text\b[^>]*>)")


def rendered_text(inner: str) -> str:
    """Strip tags to get the visible text of a <text> element."""
    return html.unescape(TAG_STRIP.sub("", inner))


def wrap_text(text: str, limit: int):
    """Character-aware soft wrap. Splits on existing newlines and on spaces for
    Latin, breaking long runs at `limit` if no better break exists."""
    if not limit or limit <= 0:
        return [line for line in text.split("\n") if line != ""] or [text]

    lines = []
    for raw_line in text.split("\n"):
        if len(raw_line) <= limit:
            lines.append(raw_line)
            continue
        # Prefer space breaks; fall back to hard cut.
        buf = raw_line
        while len(buf) > limit:
            cut = buf.rfind(" ", 0, limit)
            if cut <= 0:
                cut = limit
            lines.append(buf[:cut].rstrip())
            buf = buf[cut:].lstrip()
        if buf:
            lines.append(buf)
    return [ln for ln in lines if ln != ""] or [text]


def make_inner(replace: str, wrap: int, lang: str, font: str | None,
               open_tag: str) -> str:
    """Rebuild the inside of a <text> element for the corrected label."""
    lines = wrap_text(replace, wrap)
    esc = [html.escape(ln, quote=False) for ln in lines]

    # Preserve the parent x so wrapped lines stay anchored at the original spot.
    mx = re.search(r'\bx="(-?[0-9]*\.?[0-9]+)"', open_tag)
    x_attr = (' x="%s"' % mx.group(1)) if mx else ""

    if len(lines) == 1:
        inner = esc[0]
    else:
        # First line inherits the parent position; following lines continue
        # with a relative dy at the same x.
        parts = [esc[0]]
        for ln in esc[1:]:
            parts.append('<tspan%s dy="1.15em">%s</tspan>' % (x_attr, ln))
        inner = "".join(parts)

    if font:
        if 'font-family="' in open_tag:
            open_tag = re.sub(r'font-family="[^"]*"',
                              'font-family="%s"' % font, open_tag, count=1)
        elif "font-family='" in open_tag:
            open_tag = re.sub(r"font-family='[^']*'",
                              "font-family='%s'" % font, open_tag, count=1)
        else:
            open_tag = open_tag[:-1] + ' font-family="%s">' % font
    return open_tag, inner


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edits", required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    with open(a.edits, encoding="utf-8") as f:
        spec = json.load(f)
    edits = spec.get("edits", [])
    lang = spec.get("lang", "")
    wrap = int(spec.get("wrap", 0) or 0)

    with open(a.src, encoding="utf-8") as f:
        svg = f.read()

    matched = {e.get("match") or e.get("id"): False for e in edits}

    def repl(m):
        open_tag = m.group(0)[:m.group(0).find(">") + 1]
        inner = m.group(0)[len(open_tag):-len("</text>")]
        text = rendered_text(inner)
        for e in edits:
            key = e.get("match") or e.get("id")
            needle = str(e.get("match") or "")
            if needle and needle in text and not matched.get(key):
                new_open, new_inner = make_inner(
                    e.get("replace", ""), e.get("wrap", wrap), lang,
                    e.get("font"), open_tag)
                matched[key] = True
                return new_open + new_inner + "</text>"
        return m.group(0)

    out = TEXT_BLOCK.sub(repl, svg)

    with open(a.out, "w", encoding="utf-8") as f:
        f.write(out)

    missing = [k for k, v in matched.items() if not v]
    print("replaced: %d/%d" % (sum(matched.values()), len(edits)))
    if missing:
        print("WARN unmatched:", missing)
        sys.exit(2)
    print("ok:", a.out)


if __name__ == "__main__":
    main()