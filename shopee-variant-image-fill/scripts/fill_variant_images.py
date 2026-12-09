#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compatibility wrapper for the merged Shopee full-flow skill."""

import runpy
from pathlib import Path


CANONICAL_SCRIPT = (
    Path(__file__).resolve().parents[2]
    / 'shopee-piliang-shangjia'
    / 'scripts'
    / 'fill_variant_images.py'
)

if not CANONICAL_SCRIPT.exists():
    raise FileNotFoundError(f"合并后的变种图脚本不存在: {CANONICAL_SCRIPT}")

runpy.run_path(str(CANONICAL_SCRIPT), run_name='__main__')
