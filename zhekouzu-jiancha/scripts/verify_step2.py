# -*- coding: utf-8 -*-
"""步骤2独立校验：表头、缓存值、本行公式、ZIP及文件可读性。"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

import pandas as pd

DEFAULT_ROOT = Path(r"e:\折扣组检查")
SHEET = "xl/worksheets/sheet1.xml"


def has_product(store: Path) -> bool:
    return any((store / name).is_file() for name in ("商品信息.xlsx", "产品信息.xlsx"))


def audit(path: Path, store_name: str) -> tuple[bool, str]:
    frame = pd.read_excel(path, engine="calamine", dtype=object, header=None)
    if frame.shape[1] < 6:
        return False, "少于6列"
    value_errors = 0
    for index in range(1, len(frame)):
        e_val, c_val, f_val = frame.iloc[index, 4], frame.iloc[index, 2], frame.iloc[index, 5]
        e_num = float(e_val) if pd.notna(e_val) else 0.0
        c_num = float(c_val) if pd.notna(c_val) else 0.0
        if pd.isna(f_val) or abs(float(f_val) - (e_num - c_num)) > 0.001:
            value_errors += 1
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None:
            return False, "ZIP损坏"
        xml = archive.read(SHEET).decode("utf-8")
    formulas = []
    for row, inner in re.findall(r'<c\b[^>]*\br="F(\d+)"[^>]*>(.*?)</c>', xml, re.S):
        formula = re.search(r"<f[^>]*>(.*?)</f>", inner, re.S)
        if formula:
            formulas.append((row, formula.group(1).strip()))
    formula_errors = sum(1 for row, formula in formulas if not re.fullmatch(r"(?:of:)?=?E" + row + r"-C" + row, formula))
    formula_errors += abs(len(formulas) - (len(frame) - 1))
    header_ok = frame.iloc[0, 4] == store_name and frame.iloc[0, 5] == "差额"
    e_empty = int(frame.iloc[1:, 4].isna().sum())
    ok = header_ok and value_errors == 0 and formula_errors == 0
    return ok, f"行={len(frame)} E空={e_empty} 值错误={value_errors} 公式={len(formulas)} 公式错误={formula_errors} 表头={header_ok}"


def main() -> int:
    parser = argparse.ArgumentParser(description="校验步骤2输出")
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
        output = store / "上库存.xlsx"
        if not output.is_file():
            if has_product(store):
                failures += 1
                print(f"{store.name:<14}FAIL  缺上库存.xlsx")
            else:
                print(f"{store.name:<14}SKIP  无商品信息文件")
            continue
        try:
            ok, detail = audit(output, store.name)
        except Exception as exc:
            ok, detail = False, f"异常:{exc}"
        failures += not ok
        print(f"{store.name:<14}{'OK' if ok else 'FAIL'}  {detail}")
    print(f"失败数: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
