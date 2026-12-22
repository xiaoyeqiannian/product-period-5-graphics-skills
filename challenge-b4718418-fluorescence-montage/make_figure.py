#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根目录便捷入口：等价于 scripts/make_figure.py <输入目录> <输出目录>。"""
import os
import runpy
import sys

_here = os.path.dirname(os.path.abspath(__file__))
_target = os.path.join(_here, "scripts", "make_figure.py")
sys.argv[0] = _target
runpy.run_path(_target, run_name="__main__")
