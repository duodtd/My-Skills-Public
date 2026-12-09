# -*- coding: utf-8 -*-
"""步骤3：生成仅含“不在折扣组且 Stock 非0”产品的检查表。"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import zipfile
from html import escape, unescape
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd

DEFAULT_ROOT = Path(r"e:\折扣组检查")
OUT_NAME = "检查折扣组.xlsx"
SHEET = "xl/worksheets/sheet1.xml"
SST = "xl/sharedStrings.xml"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
ROW_RE = re.compile(r"<row\b[^>]*>.*?</row>", re.S)
CELL_RE = re.compile(r"<c\b[^>]*/>|<c\b[^>]*>.*?</c>", re.S)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成检查折扣组.xlsx")
    parser.add_argument("root", nargs="?", default=str(DEFAULT_ROOT), help="数据根目录")
    return parser.parse_args()


def find_source(store: Path) -> Path | None:
    for name in ("商品信息.xlsx", "产品信息.xlsx"):
        path = store / name
        if path.is_file():
            return path
    return None


def norm(value):
    if value is None or pd.isna(value):
        return None
    try:
        return str(int(float(str(value).strip())))
    except (ValueError, TypeError):
        text = str(value).strip()
        return text or None


def is_zero(value) -> bool:
    if value is None:
        return False
    try:
        return float(str(value).strip()) == 0
    except (ValueError, TypeError):
        return False


def build_variation_ids(total: Path) -> set[str]:
    frame = pd.read_excel(total, engine="calamine", dtype=object, header=None)
    if frame.shape[1] < 4:
        raise ValueError("折扣组总表少于4列，无法读取D列 Variation ID")
    # 总表第一行是列标题；若把 "Variation ID" 纳入集合，会误删商品信息的
    # 显示表头行，进而把第一条真实商品错当成检查表表头。
    return {value for raw in frame.iloc[1:, 3] if (value := norm(raw))}


def parse_sharedstrings(data: dict[str, bytes]) -> list[str]:
    if SST not in data:
        return []
    root = ET.fromstring(data[SST])
    return ["".join(node.text or "" for node in si.iter(f"{NS}t")) for si in root.findall(f"{NS}si")]


def col_value(row: str, column: str, strings: list[str]):
    match = next((item for item in CELL_RE.finditer(row) if re.search(rf'\br="{column}\d+"', item.group(0))), None)
    if not match or match.group(0).rstrip().endswith("/>"):
        return None
    cell = match.group(0)
    tag = re.match(r"<c\b[^>]*>", cell).group(0)
    if 't="inlineStr"' in tag:
        return unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>", cell, re.S)))
    value = re.search(r"<v>(.*?)</v>", cell, re.S)
    if not value:
        return None
    raw = unescape(value.group(1))
    if 't="s"' in tag:
        try:
            return strings[int(raw)]
        except (ValueError, IndexError):
            return None
    return raw


def column_number(column: str) -> int:
    result = 0
    for char in column:
        result = result * 26 + ord(char) - 64
    return result


def set_text_cell(row: str, column: str, value: str) -> str:
    row_number = re.search(r'<row\b[^>]*\br="(\d+)"', row).group(1)
    existing = next((item for item in CELL_RE.finditer(row) if re.search(rf'\br="{column}{row_number}"', item.group(0))), None)
    style = ""
    if existing:
        style_match = re.search(r'\bs="([^"]+)"', existing.group(0))
        if style_match:
            style = f' s="{style_match.group(1)}"'
    cell = f'<c r="{column}{row_number}"{style} t="inlineStr"><is><t>{escape(value)}</t></is></c>'
    if existing:
        return row[:existing.start()] + cell + row[existing.end():]
    target = column_number(column)
    for match in CELL_RE.finditer(row):
        reference = re.search(r'\br="([A-Z]+)\d+"', match.group(0))
        if reference and column_number(reference.group(1)) > target:
            return row[:match.start()] + cell + row[match.start():]
    return row.replace("</row>", cell + "</row>", 1)


def renumber(row: str, new_row: int) -> str:
    row = re.sub(r'(<row\b[^>]*?)\br="\d+"', lambda m: m.group(1) + f'r="{new_row}"', row, count=1)
    return re.sub(r'(<c\b[^>]*?\br="[A-Z]+)\d+("[^>]*>)', lambda m: m.group(1) + str(new_row) + m.group(2), row)


def set_freeze_header(xml: str) -> str:
    pane = '<pane activePane="bottomLeft" state="frozen" topLeftCell="A2" ySplit="1"></pane>'
    selection = '<selection activeCell="A2" pane="bottomLeft" sqref="A2"></selection>'
    pane_pattern = re.compile(r"<pane\b[^>]*(?:/>|>.*?</pane>)", re.S)
    selection_pattern = re.compile(r"<selection\b[^>]*(?:/>|>.*?</selection>)", re.S)
    short_view = re.search(r"<sheetView\b([^>]*)/>", xml)
    if short_view:
        replacement = f"<sheetView{short_view.group(1)}>" + pane + selection + "</sheetView>"
        return xml[:short_view.start()] + replacement + xml[short_view.end():]
    if pane_pattern.search(xml):
        xml = pane_pattern.sub(pane, xml, count=1)
    else:
        view = re.search(r"<sheetView\b[^>]*>", xml)
        if view:
            xml = xml[:view.end()] + pane + xml[view.end():]
    if selection_pattern.search(xml):
        xml = selection_pattern.sub(selection, xml, count=1)
    else:
        pane_pos = xml.find(pane)
        if pane_pos >= 0:
            xml = xml[:pane_pos + len(pane)] + selection + xml[pane_pos + len(pane):]
    return xml


def strip_protection(data: dict[str, bytes]) -> None:
    for name, payload in list(data.items()):
        if not name.endswith(".xml"):
            continue
        text = payload.decode("utf-8", errors="ignore")
        updated = re.sub(r"<sheetProtection[^>]*/>", "", text)
        updated = re.sub(r"<sheetProtection[^>]*>.*?</sheetProtection>", "", updated, flags=re.S)
        updated = re.sub(r"<workbookProtection[^>]*/>", "", updated)
        updated = re.sub(r"<workbookProtection[^>]*>.*?</workbookProtection>", "", updated, flags=re.S)
        if updated != text:
            data[name] = updated.encode("utf-8")


def verify_output(path: Path) -> tuple[bool, str]:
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
    ok = header_ok and zero_count == 0 and bad_h == 0 and continuous and not hidden and dimension_ok
    return ok, f"行={len(rows)} H异常={bad_h} I零值={zero_count} 连续={continuous} 隐藏={hidden} dimension={dimension_ok}"


def process_store(store: Path, source: Path, total: Path):
    variation_ids = build_variation_ids(total)
    output = store / OUT_NAME
    work = store / ".step3-检查折扣组.work.xlsx"
    repacked = store / ".step3-检查折扣组.repacked.xlsx"
    for temp in (work, repacked):
        if temp.exists():
            temp.unlink()
    try:
        shutil.copy2(source, work)
        with zipfile.ZipFile(work) as archive:
            infos = archive.infolist()
            data = {info.filename: archive.read(info.filename) for info in infos}
        strings = parse_sharedstrings(data)
        xml = data[SHEET].decode("utf-8")
        start = xml.index("<sheetData>") + len("<sheetData>")
        end = xml.index("</sheetData>")
        rows = [m.group(0) for m in ROW_RE.finditer(xml[start:end])]
        kept = []
        deleted_meta = deleted_match = deleted_zero = 0
        for row in rows:
            row_number = int(re.search(r'<row\b[^>]*\br="(\d+)"', row).group(1))
            if row_number in (1, 2, 4, 5, 6):
                deleted_meta += 1
                continue
            variation_id = norm(col_value(row, "C", strings))
            stock = col_value(row, "I", strings)
            if variation_id and variation_id in variation_ids:
                deleted_match += 1
                continue
            if is_zero(stock):
                deleted_zero += 1
                continue
            kept.append(set_text_cell(row, "H", "不在折扣组"))
        kept = [renumber(row, index + 1) for index, row in enumerate(kept)]
        if not kept:
            raise ValueError("处理后没有表头行")
        kept[0] = set_text_cell(kept[0], "H", "Discount price")
        # 直接拼接而非正则替换，保留用户文本中的反斜杠等字面字符。
        xml = xml[:start] + "".join(kept) + xml[end:]
        end_columns = re.findall(r'<c\b[^>]*\br="([A-Z]+)\d+"', "".join(kept))
        end_column = max(end_columns, key=lambda col: (len(col), col))
        xml = re.sub(r'<dimension\b[^>]*\bref="[^"]+"', f'<dimension ref="A1:{end_column}{len(kept)}"', xml, count=1)
        xml = re.sub(r'\s+hidden="(?:true|1)"', "", xml)
        xml = set_freeze_header(xml)
        data[SHEET] = xml.encode("utf-8")
        strip_protection(data)
        with zipfile.ZipFile(repacked, "w", zipfile.ZIP_DEFLATED) as target:
            for info in infos:
                target.writestr(info, data[info.filename])
        os.replace(repacked, work)
        ok, detail = verify_output(work)
        if not ok:
            raise ValueError("校验失败: " + detail)
        os.replace(work, output)
        return deleted_meta, deleted_match, deleted_zero, len(kept), detail
    finally:
        for temp in (work, repacked):
            if temp.exists():
                temp.unlink()


def main() -> int:
    args = parse_args()
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"错误: 数据根目录不存在: {root}", file=sys.stderr)
        return 2
    failures = 0
    for store in sorted(root.iterdir(), key=lambda p: p.name):
        if not store.is_dir() or not store.name.startswith(("SP-", "TK-")):
            continue
        source = find_source(store)
        total = store / "折扣组总表.xlsx"
        missing = []
        if not source:
            missing.append("商品/产品信息.xlsx")
        if not total.is_file():
            missing.append("折扣组总表.xlsx")
        if missing:
            print(f"{store.name:<14}跳过：缺少{'、'.join(missing)}；现有输出未改动")
            continue
        try:
            meta, matched, zero, rows, _ = process_store(store, source, total)
            print(f"{store.name:<14}删元数据{meta} 删折扣组{matched} 删0库存{zero} 保留{rows}行 校验OK")
        except Exception as exc:
            failures += 1
            print(f"{store.name:<14}失败：{exc}")
    print(f"完成：失败 {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
