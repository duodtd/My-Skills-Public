# -*- coding: utf-8 -*-
"""步骤3独立校验：内容、行号、dimension、隐藏状态、ZIP/XML及可读性。"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd

DEFAULT_ROOT = Path(r"e:\折扣组检查")
SHEET = "xl/worksheets/sheet1.xml"


def is_zero(value) -> bool:
    try:
        return float(str(value).strip()) == 0
    except (ValueError, TypeError):
        return False


def inputs_complete(store: Path) -> bool:
    product = any((store / name).is_file() for name in ("商品信息.xlsx", "产品信息.xlsx"))
    return product and (store / "折扣组总表.xlsx").is_file()


def audit(path: Path) -> tuple[bool, str]:
    frame = pd.read_excel(path, engine="calamine", dtype=object, header=None)
    if frame.empty or frame.shape[1] < 9:
        return False, "输出缺少必要列"
    header_ok = str(frame.iloc[0, 7]).strip() == "Discount price"
    zero_count = sum(is_zero(value) for value in frame.iloc[1:, 8])
    bad_h = sum(str(value).strip() != "不在折扣组" for value in frame.iloc[1:, 7])
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None:
            return False, "ZIP损坏"
        raw = archive.read(SHEET)
        ET.fromstring(raw)
        xml = raw.decode("utf-8")
    rows = [int(value) for value in re.findall(r'<row\b[^>]*\br="(\d+)"', xml)]
    continuous = rows == list(range(1, len(rows) + 1))
    hidden = bool(re.search(r'\bhidden="(?:true|1)"', xml))
    dimension = re.search(r'<dimension\b[^>]*\bref="([^"]+)"', xml)
    dimension_ok = bool(dimension and re.search(rf"1:[A-Z]+{len(rows)}$", dimension.group(1)))
    protected = bool(re.search(r"<(?:sheet|workbook)Protection\b", xml))
    ok = header_ok and zero_count == 0 and bad_h == 0 and continuous and not hidden and dimension_ok and not protected
    return ok, f"行={len(rows)} H异常={bad_h} I零值={zero_count} 连续={continuous} 隐藏={hidden} dimension={dimension_ok} 表头={header_ok}"


def main() -> int:
    parser = argparse.ArgumentParser(description="校验步骤3输出")
    parser.add_argument("root", nargs="?", default=str(DEFAULT_ROOT))
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"错误: 数据根目录不存在: {root}", file=sys.stderr)
        return 2
    failures = 0
    for store in sorted(root.iterdir(), key=lambda p: p.name):
        if not store.is_dir() or not store.name.startswith(("SP-", "TK-")):
            continue
        output = store / "检查折扣组.xlsx"
        if not output.is_file():
            if inputs_complete(store):
                failures += 1
                print(f"{store.name:<14}FAIL  输入完整但缺检查折扣组.xlsx")
            else:
                print(f"{store.name:<14}SKIP  输入不完整")
            continue
        try:
            ok, detail = audit(output)
        except Exception as exc:
            ok, detail = False, f"异常:{exc}"
        failures += not ok
        print(f"{store.name:<14}{'OK' if ok else 'FAIL'}  {detail}")
    print(f"失败数: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
