# -*- coding: utf-8 -*-
from __future__ import annotations

import copy
import argparse
import hashlib
import os
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd


parser = argparse.ArgumentParser(description="逐个SP店铺合并商品表为商品汇总")
parser.add_argument("root", nargs="?", default=r"E:\折扣组检查", help="数据根目录")
args = parser.parse_args()
ROOT = Path(args.root).resolve()
OUTPUT_NAME = "商品汇总.xlsx"
TEMP_NAME = ".商品汇总.work.xlsx"

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"m": MAIN_NS, "r": REL_NS, "pr": PKG_REL_NS}

ET.register_namespace("", MAIN_NS)
ET.register_namespace("r", REL_NS)


def eligible_files(store: Path) -> list[Path]:
    return sorted(
        [
            path
            for path in store.glob("*.xlsx")
            if not path.name.startswith("~$")
            and path.name not in {OUTPUT_NAME, TEMP_NAME}
            and (
                path.name.startswith("shopee_edit_price_stock")
                or re.fullmatch(r"商品信息\d*\.xlsx", path.name)
            )
        ],
        key=lambda path: path.name,
    )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_xml(archive: zipfile.ZipFile, name: str) -> ET.Element:
    return ET.fromstring(archive.read(name))


def first_sheet_path(archive: zipfile.ZipFile) -> tuple[str, str]:
    workbook = read_xml(archive, "xl/workbook.xml")
    rels = read_xml(archive, "xl/_rels/workbook.xml.rels")
    targets = {
        rel.attrib["Id"]: rel.attrib["Target"]
        for rel in rels.findall(f"{{{PKG_REL_NS}}}Relationship")
    }
    sheet = workbook.find("m:sheets/m:sheet", NS)
    if sheet is None:
        raise ValueError("工作簿没有工作表")
    rid = sheet.attrib[f"{{{REL_NS}}}id"]
    target = targets[rid].replace("\\", "/")
    if target.startswith("/"):
        target = target.lstrip("/")
    elif not target.startswith("xl/"):
        target = "xl/" + target.lstrip("/")
    return sheet.attrib["name"], target


def shared_string_root(archive: zipfile.ZipFile) -> tuple[ET.Element | None, list[ET.Element]]:
    try:
        root = read_xml(archive, "xl/sharedStrings.xml")
    except KeyError:
        return None, []
    return root, list(root.findall("m:si", NS))


def adjust_row(row: ET.Element, new_row: int, string_offset: int) -> None:
    row.attrib["r"] = str(new_row)
    for cell in row.findall("m:c", NS):
        reference = cell.attrib.get("r", "")
        match = re.match(r"([A-Z]+)", reference)
        if not match:
            raise ValueError(f"无法解析单元格地址：{reference}")
        cell.attrib["r"] = f"{match.group(1)}{new_row}"
        if cell.attrib.get("t") == "s":
            value = cell.find("m:v", NS)
            if value is not None and value.text is not None:
                value.text = str(int(value.text) + string_offset)
        if cell.find("m:f", NS) is not None:
            raise ValueError(f"数据区发现公式单元格 {reference}，已停止以避免引用错位")


def update_range(root: ET.Element, last_row: int) -> str:
    dimension = root.find("m:dimension", NS)
    end_col = "H"
    if dimension is not None:
        old_ref = dimension.attrib.get("ref", "A1:H1")
        end_cell = old_ref.split(":")[-1]
        match = re.match(r"([A-Z]+)", end_cell)
        if match:
            end_col = match.group(1)
        dimension.attrib["ref"] = f"A1:{end_col}{last_row}"
    auto_filter = root.find("m:autoFilter", NS)
    if auto_filter is not None:
        auto_filter.attrib["ref"] = f"A1:{end_col}{last_row}"
    return end_col


def merge_store(store: Path, files: list[Path]) -> dict:
    headers = []
    for file in files:
        frame = pd.read_excel(file, sheet_name=0, header=None, dtype=object, engine="calamine", nrows=1)
        headers.append(tuple(None if pd.isna(value) else str(value) for value in frame.iloc[0].tolist()))
    if len(set(headers)) != 1:
        raise ValueError("源文件首行表头不一致")
    if len(headers[0]) != 8:
        raise ValueError(f"源文件不是 8 列，实际为 {len(headers[0])} 列")

    with zipfile.ZipFile(files[0], "r") as base_zip:
        infos = base_zip.infolist()
        entries = {info.filename: base_zip.read(info.filename) for info in infos}
        sheet_name, sheet_path = first_sheet_path(base_zip)
        merged_root = read_xml(base_zip, sheet_path)
        shared_root, shared_items = shared_string_root(base_zip)
        base_style_hash = sha256_bytes(entries["xl/styles.xml"])

    sheet_data = merged_root.find("m:sheetData", NS)
    rows = list(sheet_data)
    if not rows:
        raise ValueError("第一份源文件没有数据行")
    input_row_counts = [len(rows)]
    next_row = int(rows[-1].attrib.get("r", len(rows)))

    for source_path in files[1:]:
        with zipfile.ZipFile(source_path, "r") as source_zip:
            if sha256_bytes(source_zip.read("xl/styles.xml")) != base_style_hash:
                raise ValueError(f"{source_path.name} 样式定义与首份文件不同")
            source_sheet_name, source_sheet_path = first_sheet_path(source_zip)
            if source_sheet_name != sheet_name:
                raise ValueError(f"{source_path.name} 页签名不一致：{source_sheet_name} != {sheet_name}")
            source_root = read_xml(source_zip, source_sheet_path)
            source_data = source_root.find("m:sheetData", NS)
            source_rows = list(source_data)
            if not source_rows:
                input_row_counts.append(0)
                continue
            input_row_counts.append(len(source_rows))
            source_shared_root, source_shared_items = shared_string_root(source_zip)
            if (shared_root is None) != (source_shared_root is None):
                raise ValueError(f"{source_path.name} 的共享字符串结构与首份文件不同")
            string_offset = len(shared_items)
            shared_items.extend(copy.deepcopy(item) for item in source_shared_items)
            for source_row in source_rows[1:]:
                next_row += 1
                copied = copy.deepcopy(source_row)
                adjust_row(copied, next_row, string_offset)
                sheet_data.append(copied)

    end_col = update_range(merged_root, next_row)
    entries[sheet_path] = ET.tostring(merged_root, encoding="utf-8", xml_declaration=True)

    if shared_root is not None:
        for item in list(shared_root.findall("m:si", NS)):
            shared_root.remove(item)
        for item in shared_items:
            shared_root.append(item)
        string_refs = sum(1 for cell in merged_root.findall(".//m:c[@t='s']", NS))
        shared_root.attrib["count"] = str(string_refs)
        shared_root.attrib["uniqueCount"] = str(len(shared_items))
        entries["xl/sharedStrings.xml"] = ET.tostring(shared_root, encoding="utf-8", xml_declaration=True)

    temp_path = store / TEMP_NAME
    output_path = store / OUTPUT_NAME
    if temp_path.exists():
        temp_path.unlink()
    with zipfile.ZipFile(temp_path, "w", zipfile.ZIP_DEFLATED) as output_zip:
        for info in infos:
            output_zip.writestr(info, entries[info.filename])

    expected_rows = input_row_counts[0] + sum(count - 1 for count in input_row_counts[1:] if count)
    try:
        with zipfile.ZipFile(temp_path, "r") as check_zip:
            if check_zip.testzip() is not None:
                raise ValueError("ZIP 完整性校验失败")
            _, check_sheet_path = first_sheet_path(check_zip)
            check_root = read_xml(check_zip, check_sheet_path)
            check_rows = list(check_root.find("m:sheetData", NS))
            row_numbers = [int(row.attrib.get("r", 0)) for row in check_rows]
            if len(check_rows) != expected_rows:
                raise ValueError(f"输出行数 {len(check_rows)} != 预计 {expected_rows}")
            if row_numbers != list(range(1, expected_rows + 1)):
                raise ValueError("输出行号不连续")
            dimension = check_root.find("m:dimension", NS)
            if dimension is None or dimension.attrib.get("ref") != f"A1:{end_col}{expected_rows}":
                raise ValueError("dimension 范围校验失败")
            check_sst_root, check_sst_items = shared_string_root(check_zip)
            if check_sst_root is not None:
                for cell in check_root.findall(".//m:c[@t='s']", NS):
                    value = cell.find("m:v", NS)
                    if value is not None and value.text is not None and int(value.text) >= len(check_sst_items):
                        raise ValueError(f"无效共享字符串索引：{value.text}")
        frame = pd.read_excel(temp_path, sheet_name=0, header=None, dtype=object, engine="calamine")
        if frame.shape != (expected_rows, 8):
            raise ValueError(f"工作簿读取尺寸 {frame.shape} != 预计 {(expected_rows, 8)}")
        final_header = tuple(None if pd.isna(value) else str(value) for value in frame.iloc[0].tolist())
        if final_header != headers[0]:
            raise ValueError("输出表头与源文件不一致")
        os.replace(temp_path, output_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()

    return {
        "store": store.name,
        "source_files": len(files),
        "source_rows": input_row_counts,
        "output_rows": expected_rows,
        "data_rows": expected_rows - 1,
        "output": str(output_path),
    }


results = []
failures = []
skipped = []
for store in sorted(path for path in ROOT.iterdir() if path.is_dir() and path.name.startswith("SP-")):
    sources = eligible_files(store)
    if not sources:
        skipped.append(store.name)
        continue
    try:
        results.append(merge_store(store, sources))
    except Exception as exc:
        failures.append({"store": store.name, "error": str(exc)})

for item in results:
    print(
        f"{item['store']}: 源文件={item['source_files']} 输出行={item['output_rows']} "
        f"数据行={item['data_rows']} 校验=OK"
    )
for store in skipped:
    print(f"{store}: 跳过（无符合名称的源文件）")
for item in failures:
    print(f"{item['store']}: 失败（{item['error']}）")
print(f"汇总: 成功={len(results)} 跳过={len(skipped)} 失败={len(failures)}")
if failures:
    raise SystemExit(1)
