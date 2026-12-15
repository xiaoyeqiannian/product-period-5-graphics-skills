#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Thin entry point so the mandated `plot_cycles.py <data.csv> <req.json> <out>`
invocation works from the skill root. The implementation lives in scripts/."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))

from plot_cycles import main  # noqa: E402

if __name__ == "__main__":
    main()