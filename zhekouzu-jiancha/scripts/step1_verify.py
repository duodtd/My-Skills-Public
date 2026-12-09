# -*- coding: utf-8 -*-
"""步骤1独立校验：来源总行数、连续行号、dimension、ZIP/XML及可读性。"""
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


def group_files(store: Path) -> list[Path]:
    result: dict[int, Path] = {}
    for path in store.iterdir():
        match = re.fullmatch(r"(?:(\d+)折扣组|折扣组(\d+))\.xlsx", path.name)
        if path.is_file() and not path.name.startswith("~$") and match:
            number = int(match.group(1) or match.group(2))
            if number in result:
                raise ValueError(f"同编号折扣组文件冲突: {result[number].name} 与 {path.name}")
            result[number] = path
    return [result[number] for number in sorted(result)]


def row_count(path: Path) -> int:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read(SHEET).decode("utf-8")
    return len(re.findall(r"<row\b", xml))


def verify(store: Path) -> tuple[bool, str]:
    sources = group_files(store)
    output = store / "折扣组总表.xlsx"
    if not sources:
        return True, "跳过：无折扣组文件"
    if not output.is_file():
        return False, "缺折扣组总表.xlsx"
    expected = 1 + sum(max(0, row_count(path) - 1) for path in sources)
    with zipfile.ZipFile(output) as archive:
        bad_member = archive.testzip()
        if bad_member:
            return False, f"ZIP损坏:{bad_member}"
        raw = archive.read(SHEET)
        ET.fromstring(raw)
        xml = raw.decode("utf-8")
    rows = [int(x) for x in re.findall(r'<row\b[^>]*\br="(\d+)"', xml)]
    continuous = rows == list(range(1, len(rows) + 1))
    dimension = re.search(r'<dimension\b[^>]*\bref="([^"]+)"', xml)
    dimension_ok = bool(dimension and re.search(rf"1:[A-Z]+{len(rows)}$", dimension.group(1)))
    pd.read_excel(output, engine="calamine", dtype=object, header=None)
    ok = len(rows) == expected and continuous and dimension_ok
    return ok, f"行={len(rows)}/{expected} 连续={continuous} dimension={dimension_ok} 文件可读"


def main() -> int:
    parser = argparse.ArgumentParser(description="校验步骤1输出")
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
        try:
            ok, detail = verify(store)
        except Exception as exc:
            ok, detail = False, f"异常:{exc}"
        failures += not ok
        print(f"{store.name:<14}{'OK' if ok else 'FAIL'}  {detail}")
    print(f"失败数: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
