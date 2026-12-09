# -*- coding: utf-8 -*-
"""步骤1：将各店铺的 N折扣组.xlsx 合并为折扣组总表.xlsx。

只改工作表行号、单元格坐标和 shared-string 单元格的表示方式；数值、
公式、样式编号及其他单元格属性保持不变。所有输出先写临时文件，ZIP
自检通过后再原子替换正式输出。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import zipfile
from html import escape
from pathlib import Path
from xml.etree import ElementTree as ET

DEFAULT_ROOT = Path(r"e:\折扣组检查")
OUT_NAME = "折扣组总表.xlsx"
SHEET = "xl/worksheets/sheet1.xml"
SST = "xl/sharedStrings.xml"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
ROW_RE = re.compile(r"<row\b[^>]*>.*?</row>", re.S)
CELL_RE = re.compile(r"<c\b[^>]*/>|<c\b[^>]*>.*?</c>", re.S)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="合并店铺折扣组表")
    parser.add_argument("root", nargs="?", default=str(DEFAULT_ROOT), help="数据根目录")
    return parser.parse_args()


def stores(root: Path):
    for path in sorted(root.iterdir(), key=lambda p: p.name):
        if path.is_dir() and path.name.startswith(("SP-", "TK-")):
            yield path


def group_files(store_dir: Path) -> list[Path]:
    found: dict[int, Path] = {}
    for path in store_dir.iterdir():
        if not path.is_file() or path.name.startswith("~$"):
            continue
        match = re.fullmatch(r"(?:(\d+)折扣组|折扣组(\d+))\.xlsx", path.name)
        if match:
            number = int(match.group(1) or match.group(2))
            if number in found:
                raise ValueError(f"同编号折扣组文件冲突: {found[number].name} 与 {path.name}")
            found[number] = path
    return [found[number] for number in sorted(found)]


def shared_strings(raw: bytes | None) -> list[str]:
    if not raw:
        return []
    root = ET.fromstring(raw)
    return ["".join(node.text or "" for node in si.iter(f"{NS}t")) for si in root.findall(f"{NS}si")]


def inline_text(value: str) -> str:
    # WPS/Calamine 读取 sharedStrings 时丢弃末尾的换行/制表符（及换行前的
    # 填充空格）；inlineStr 不会，因此只清理这些控制字符，保留有意义的尾随空格。
    value = re.sub(r"[ \t]*[\r\n][ \t\r\n]*$", "", value).rstrip("\t")
    preserve = ' xml:space="preserve"' if value != value.strip(" \t") else ""
    return f"<is><t{preserve}>{escape(value)}</t></is>"


def convert_shared_cell(cell: str, strings: list[str], source: Path) -> str:
    open_tag = re.match(r"<c\b[^>]*>", cell)
    if not open_tag or not re.search(r'\bt="s"', open_tag.group(0)):
        return cell
    value_match = re.search(r"<v>(\d+)</v>", cell)
    if not value_match:
        raise ValueError(f"{source.name}: shared-string 单元格缺少索引")
    index = int(value_match.group(1))
    if index >= len(strings):
        raise ValueError(f"{source.name}: shared-string 索引越界 {index}")
    tag = re.sub(r'\s+t="s"', ' t="inlineStr"', open_tag.group(0), count=1)
    return tag + inline_text(strings[index]) + "</c>"


def rewrite_row(row: str, new_row: int, strings: list[str], source: Path) -> str:
    row = re.sub(
        r'(<row\b[^>]*?)\br="\d+"',
        lambda m: m.group(1) + f'r="{new_row}"',
        row,
        count=1,
    )

    def replace_cell(match: re.Match) -> str:
        cell = convert_shared_cell(match.group(0), strings, source)
        return re.sub(
            r'(<c\b[^>]*?\br="[A-Z]+)\d+("[^>]*>)',
            lambda m: m.group(1) + str(new_row) + m.group(2),
            cell,
            count=1,
        )

    return CELL_RE.sub(replace_cell, row)


def source_rows(path: Path) -> tuple[list[str], list[str]]:
    with zipfile.ZipFile(path) as archive:
        sheet = archive.read(SHEET).decode("utf-8")
        strings = shared_strings(archive.read(SST) if SST in archive.namelist() else None)
    start = sheet.index("<sheetData>") + len("<sheetData>")
    end = sheet.index("</sheetData>")
    return [m.group(0) for m in ROW_RE.finditer(sheet[start:end])], strings


def last_column(rows: list[str]) -> str:
    columns = re.findall(r'<c\b[^>]*\br="([A-Z]+)\d+"', "".join(rows))
    if not columns:
        raise ValueError("合并后没有单元格")
    return max(columns, key=lambda col: (len(col), col))


def write_atomic(base_file: Path, output: Path, sheet_xml: str) -> None:
    temp = output.with_name(output.name + ".tmp")
    try:
        with zipfile.ZipFile(base_file) as source, zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as target:
            for info in source.infolist():
                payload = sheet_xml.encode("utf-8") if info.filename == SHEET else source.read(info.filename)
                target.writestr(info, payload)
        with zipfile.ZipFile(temp) as check:
            if check.testzip() is not None:
                raise ValueError("输出 ZIP 自检失败")
            ET.fromstring(check.read(SHEET))
        os.replace(temp, output)
    finally:
        if temp.exists():
            temp.unlink()


def merge_store(store_dir: Path, files: list[Path]) -> tuple[int, int]:
    with zipfile.ZipFile(files[0]) as base:
        base_sheet = base.read(SHEET).decode("utf-8")

    merged: list[str] = []
    data_count = 0
    for file_index, source in enumerate(files):
        rows, strings = source_rows(source)
        if not rows:
            raise ValueError(f"{source.name}: 没有工作表行")
        for row_index, row in enumerate(rows):
            if row_index == 0 and file_index > 0:
                continue
            if not (row_index == 0 and file_index == 0):
                data_count += 1
            merged.append(rewrite_row(row, len(merged) + 1, strings, source))

    expected = data_count + 1
    if len(merged) != expected:
        raise ValueError(f"行数不符: actual={len(merged)} expected={expected}")
    end_col = last_column(merged)
    dimension = f'<dimension ref="A1:{end_col}{len(merged)}"></dimension>'
    sheet = re.sub(
        r"<dimension[^>]*/>|<dimension[^>]*>.*?</dimension>",
        dimension,
        base_sheet,
        count=1,
        flags=re.S,
    )
    sheet_data = "<sheetData>" + "".join(merged) + "</sheetData>"
    # 行内容可能含反斜杠；用回调避免 re.sub 把它解释成替换转义。
    sheet = re.sub(r"<sheetData[^>]*>.*?</sheetData>", lambda _: sheet_data, sheet, count=1, flags=re.S)
    sheet = re.sub(r"<sheetProtection[^>]*/>", "", sheet)
    sheet = re.sub(r"<sheetProtection[^>]*>.*?</sheetProtection>", "", sheet, flags=re.S)
    write_atomic(files[0], store_dir / OUT_NAME, sheet)
    return len(merged), data_count


def main() -> int:
    args = parse_args()
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"错误: 数据根目录不存在: {root}", file=sys.stderr)
        return 2

    failures = 0
    print(f"数据根目录: {root}")
    print(f"{'店铺':<14}{'份数':<6}{'总表行数':<12}状态")
    for store_dir in stores(root):
        files = group_files(store_dir)
        if not files:
            print(f"{store_dir.name:<14}{0:<6}{0:<12}跳过：无折扣组文件")
            continue
        try:
            rows, data_rows = merge_store(store_dir, files)
            status = "OK" if rows == data_rows + 1 else "FAIL"
            failures += status != "OK"
            print(f"{store_dir.name:<14}{len(files):<6}{rows:<12}{status}")
        except Exception as exc:
            failures += 1
            print(f"{store_dir.name:<14}{len(files):<6}{0:<12}失败：{exc}")
    print(f"完成：失败 {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
