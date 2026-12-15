#!/usr/bin/env python3
"""Post-edit verification for figure text correction.

Checks:
  1. Every required replacement string is present in the output figure.
  2. (SVG only) Non-text elements are byte-identical to the source, proving
     the graphics/结构/颜色 were not disturbed by the text edit.
  3. Required language markers are present when `--lang zn|en|bilingual` is set
     (a coarse heuristic the calling agent refines by reading the output).

Usage:
    python3 verify_figure.py --edits edits.json --src in.svg --out out.svg [--lang bilingual]

Exit codes: 0 = all checks pass, 1 = a check failed, 2 = input error.
"""
import argparse
import json
import re
import sys

TAG_STRIP = re.compile(r"<[^>]+>")
TEXT_OPEN = re.compile(r"<text\b", re.IGNORECASE)


def strip_tags(s: str) -> str:
    return TAG_STRIP.sub("", s)


def norm(s: str) -> str:
    """Whitespace-insensitive form for presence checks (text may be line-wrapped)."""
    return re.sub(r"\s+", "", s)


def non_text_bytes(svg: str) -> bytes:
    """Everything except <text>...</text> blocks; used to prove preservation."""
    return re.sub(r"<text\b[^>]*>.*?</text>", "", svg, flags=re.DOTALL).encode("utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edits", required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--lang", default="")
    a = ap.parse_args()

    with open(a.edits, encoding="utf-8") as f:
        spec = json.load(f)
    edits = spec.get("edits", [])

    src = open(a.src, encoding="utf-8").read()
    out = open(a.out, encoding="utf-8").read()

    failures = []

    # 1. every replacement present (whitespace-insensitive, since labels may wrap)
    rendered_out = strip_tags(out)
    checks = [e.get("replace") for e in edits if e.get("replace")]
    for c in checks:
        if norm(c) not in norm(rendered_out):
            failures.append("missing replacement text: %s" % c)

    # 2. SVG non-text preservation
    is_svg = bool(TEXT_OPEN.search(src))
    if is_svg:
        if non_text_bytes(src) != non_text_bytes(out):
            failures.append("non-text elements changed (graphics not preserved)")
        else:
            print("preservation: non-text bytes identical")

    # 3. language marker heuristic (informational only)
    if a.lang == "bilingual":
        has_cjk = bool(re.search(r"[\u4e00-\u9fff]", out))
        has_ascii = bool(re.search(r"[A-Za-z]{2,}", out))
        if has_cjk and has_ascii:
            print("lang heuristic: bilingual (cjk+ascii present)")
        else:
            failures.append("lang bilingual marker not met (cjk=%s ascii=%s)"
                            % (has_cjk, has_ascii))
    elif a.lang == "zh":
        if not re.search(r"[\u4e00-\u9fff]", out):
            failures.append("lang zh: no CJK text found")
    elif a.lang == "en":
        pass  # pure-ASCII check is unreliable with scientific symbols

    if failures:
        for f in failures:
            print("FAIL:", f)
        sys.exit(1)
    print("verify: all checks passed")


if __name__ == "__main__":
    main()