# -*- coding: utf-8 -*-
from __future__ import annotations

import copy
import argparse
import math
import os
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd


parser = argparse.ArgumentParser(description="按上库存匹配表筛选商品汇总并回填库存")
parser.add_argument("root", nargs="?", default=r"E:\折扣组检查", help="数据根目录")
args = parser.parse_args()
ROOT = Path(args.root).resolve()
STOCK_FILE = ROOT / "上库存-匹配库存.xlsx"
SUMMARY_NAME = "商品汇总.xlsx"
TEMP_NAME = ".商品汇总-库存匹配.work.xlsx"

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"m": MAIN_NS, "r": REL_NS, "pr": PKG_REL_NS}

ET.register_namespace("", MAIN_NS)
ET.register_namespace("r", REL_NS)


def norm(value) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text or None


def equal_stock(left, right) -> bool:
    if left is None and right is None:
        return True
    if left is None or right is None:
        return False
    return abs(float(left) - float(right)) <= 1e-9


def build_stock_map() -> tuple[dict[str, float | None], int]:
    frame = pd.read_excel(STOCK_FILE, sheet_name=0, dtype=object, engine="calamine")
    if frame.shape[1] < 10 or frame.columns[8] != "唯一SKU" or frame.columns[9] != "整仓可用":
        raise ValueError("上库存-匹配库存.xlsx 结构不符：要求 I列=唯一SKU、J列=整仓可用")
    mapping: dict[str, float | None] = {}
    duplicates = 0
    conflicts = []
    for sku_value, stock_value in zip(frame.iloc[:, 8], frame.iloc[:, 9]):
        sku = norm(sku_value)
        if not sku:
            continue
        stock = None if pd.isna(stock_value) else float(stock_value)
        if sku in mapping:
            if equal_stock(mapping[sku], stock):
                duplicates += 1
            else:
                conflicts.append((sku, mapping[sku], stock))
        else:
            mapping[sku] = stock
    if conflicts:
        sample = "; ".join(f"{sku}: {old} vs {new}" for sku, old, new in conflicts[:10])
        raise ValueError(f"上库存-匹配库存.xlsx 存在 {len(conflicts)} 个冲突重复SKU：{sample}")
    return mapping, duplicates


def read_xml(archive: zipfile.ZipFile, name: str) -> ET.Element:
    return ET.fromstring(archive.read(name))


def first_sheet_path(archive: zipfile.ZipFile) -> str:
    workbook = read_xml(archive, "xl/workbook.xml")
    rels = read_xml(archive, "xl/_rels/workbook.xml.rels")
    targets = {
        rel.attrib["Id"]: rel.attrib["Target"]
        for rel in rels.findall(f"{{{PKG_REL_NS}}}Relationship")
    }
    sheet = workbook.find("m:sheets/m:sheet", NS)
    if sheet is None:
        raise ValueError("工作簿没有工作表")
    target = targets[sheet.attrib[f"{{{REL_NS}}}id"]].replace("\\", "/")
    if target.startswith("/"):
        return target.lstrip("/")
    return target if target.startswith("xl/") else "xl/" + target.lstrip("/")


def shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = read_xml(archive, "xl/sharedStrings.xml")
    except KeyError:
        return []
    return ["".join(node.text or "" for node in si.iter(f"{{{MAIN_NS}}}t")) for si in root.findall("m:si", NS)]


def cell_value(row: ET.Element, column: str, strings: list[str]):
    for cell in row.findall("m:c", NS):
        reference = cell.attrib.get("r", "")
        if re.match(rf"^{column}\d+$", reference):
            cell_type = cell.attrib.get("t")
            if cell_type == "inlineStr":
                return "".join(node.text or "" for node in cell.findall(".//m:t", NS))
            value = cell.find("m:v", NS)
            if value is None or value.text is None:
                return None
            if cell_type == "s":
                try:
                    return strings[int(value.text)]
                except (ValueError, IndexError):
                    return None
            return value.text
    return None


def set_numeric_cell(row: ET.Element, column: str, row_number: int, value: float | None) -> None:
    cells = list(row.findall("m:c", NS))
    target = None
    insert_at = len(cells)
    target_col_num = ord(column) - 64
    for index, cell in enumerate(cells):
        reference = cell.attrib.get("r", "")
        match = re.match(r"([A-Z]+)", reference)
        if not match:
            continue
        col_num = 0
        for char in match.group(1):
            col_num = col_num * 26 + ord(char) - 64
        if match.group(1) == column:
            target = cell
            break
        if col_num > target_col_num:
            insert_at = index
            break
    if target is None:
        target = ET.Element(f"{{{MAIN_NS}}}c", {"r": f"{column}{row_number}", "s": "0"})
        row.insert(insert_at, target)
    else:
        target.attrib["r"] = f"{column}{row_number}"
        target.attrib.pop("t", None)
        for child in list(target):
            target.remove(child)
    if value is not None:
        number = float(value)
        text = str(int(number)) if number.is_integer() else format(number, ".15g")
        ET.SubElement(target, f"{{{MAIN_NS}}}v").text = text


def renumber_row(row: ET.Element, new_row: int) -> None:
    row.attrib["r"] = str(new_row)
    for cell in row.findall("m:c", NS):
        if cell.find("m:f", NS) is not None:
            raise ValueError(f"数据行 {cell.attrib.get('r')} 存在公式，拒绝在删行后保留错误引用")
        reference = cell.attrib.get("r", "")
        match = re.match(r"([A-Z]+)", reference)
        if not match:
            raise ValueError(f"无法解析单元格地址：{reference}")
        cell.attrib["r"] = f"{match.group(1)}{new_row}"


def update_ranges(root: ET.Element, last_row: int) -> None:
    dimension = root.find("m:dimension", NS)
    if dimension is not None:
        dimension.attrib["ref"] = f"A1:H{last_row}"
    auto_filter = root.find("m:autoFilter", NS)
    if auto_filter is not None:
        auto_filter.attrib["ref"] = f"A1:H{last_row}"


def process_store(store: Path, stock_map: dict[str, float | None]) -> dict:
    source = store / SUMMARY_NAME
    temp = store / TEMP_NAME
    source_frame = pd.read_excel(source, sheet_name=0, header=None, dtype=object, engine="calamine", nrows=1)
    if source_frame.shape[1] != 8 or source_frame.iloc[0, 5] != "SKU" or source_frame.iloc[0, 6] != "库存":
        raise ValueError("商品汇总结构不符：要求 F1=SKU、G1=库存，且总计8列")

    with zipfile.ZipFile(source, "r") as archive:
        infos = archive.infolist()
        entries = {info.filename: archive.read(info.filename) for info in infos}
        sheet_path = first_sheet_path(archive)
        strings = shared_strings(archive)
        root = read_xml(archive, sheet_path)

    sheet_data = root.find("m:sheetData", NS)
    original_rows = list(sheet_data)
    if not original_rows:
        raise ValueError("商品汇总没有表头")

    kept_rows = [copy.deepcopy(original_rows[0])]
    matched = 0
    removed = 0
    blank_sku = 0
    blank_stock = 0
    zero_stock = 0
    for row in original_rows[1:]:
        sku = norm(cell_value(row, "F", strings))
        if not sku:
            blank_sku += 1
            removed += 1
            continue
        if sku not in stock_map:
            removed += 1
            continue
        stock = stock_map[sku]
        new_row = len(kept_rows) + 1
        copied = copy.deepcopy(row)
        renumber_row(copied, new_row)
        set_numeric_cell(copied, "G", new_row, stock)
        kept_rows.append(copied)
        matched += 1
        if stock is None:
            blank_stock += 1
        elif abs(stock) <= 1e-9:
            zero_stock += 1

    for row in list(sheet_data):
        sheet_data.remove(row)
    for row in kept_rows:
        sheet_data.append(row)
    update_ranges(root, len(kept_rows))
    entries[sheet_path] = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    if temp.exists():
        temp.unlink()
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as output_zip:
        for info in infos:
            output_zip.writestr(info, entries[info.filename])

    try:
        with zipfile.ZipFile(temp, "r") as archive:
            if archive.testzip() is not None:
                raise ValueError("ZIP/XML 完整性校验失败")
            check_sheet_path = first_sheet_path(archive)
            check_root = read_xml(archive, check_sheet_path)
            check_rows = list(check_root.find("m:sheetData", NS))
            row_numbers = [int(row.attrib.get("r", 0)) for row in check_rows]
            if len(check_rows) != matched + 1:
                raise ValueError(f"输出行数 {len(check_rows)} != 预计 {matched + 1}")
            if row_numbers != list(range(1, matched + 2)):
                raise ValueError("输出行号不连续")
            dimension = check_root.find("m:dimension", NS)
            if dimension is None or dimension.attrib.get("ref") != f"A1:H{matched + 1}":
                raise ValueError("dimension 校验失败")

        check = pd.read_excel(temp, sheet_name=0, dtype=object, engine="calamine")
        if check.shape != (matched, 8):
            raise ValueError(f"读取尺寸 {check.shape} != 预计 {(matched, 8)}")
        if check.columns[5] != "SKU" or check.columns[6] != "库存":
            raise ValueError("输出表头校验失败")
        value_errors = 0
        for sku_value, stock_value in zip(check.iloc[:, 5], check.iloc[:, 6]):
            sku = norm(sku_value)
            if sku not in stock_map:
                value_errors += 1
                continue
            expected = stock_map[sku]
            actual = None if pd.isna(stock_value) else float(stock_value)
            if not equal_stock(expected, actual):
                value_errors += 1
        if value_errors:
            raise ValueError(f"库存值校验失败：{value_errors} 行")
        os.replace(temp, source)
    finally:
        if temp.exists():
            temp.unlink()

    return {
        "store": store.name,
        "original": len(original_rows) - 1,
        "kept": matched,
        "removed": removed,
        "blank_sku": blank_sku,
        "blank_stock": blank_stock,
        "zero_stock": zero_stock,
    }


if not STOCK_FILE.is_file():
    raise FileNotFoundError(f"缺少匹配文件：{STOCK_FILE}")

stock_map, duplicate_count = build_stock_map()
results = []
skipped = []
failures = []
for store in sorted(path for path in ROOT.iterdir() if path.is_dir() and path.name.startswith("SP-")):
    if not (store / SUMMARY_NAME).is_file():
        skipped.append(store.name)
        continue
    try:
        results.append(process_store(store, stock_map))
    except Exception as exc:
        failures.append({"store": store.name, "error": str(exc)})

print(f"库存映射SKU={len(stock_map)} 重复同值SKU={duplicate_count}")
for item in results:
    print(
        f"{item['store']}: 原数据={item['original']} 保留={item['kept']} 删除={item['removed']} "
        f"空SKU删除={item['blank_sku']} 零库存={item['zero_stock']} 空库存={item['blank_stock']} 校验=OK"
    )
for store in skipped:
    print(f"{store}: 跳过（无商品汇总.xlsx）")
for item in failures:
    print(f"{item['store']}: 失败（{item['error']}）")
print(f"汇总: 成功={len(results)} 跳过={len(skipped)} 失败={len(failures)}")
if failures:
    raise SystemExit(1)
