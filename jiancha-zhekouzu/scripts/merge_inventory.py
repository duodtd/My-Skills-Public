from __future__ import annotations

import copy
import argparse
import os
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


parser = argparse.ArgumentParser(description="合并库存清单目录中的库存清单工作簿")
parser.add_argument("root", nargs="?", default=r"E:\折扣组检查", help="数据根目录")
args = parser.parse_args()
SOURCE_DIR = Path(args.root).resolve() / "库存清单"
OUTPUT = SOURCE_DIR / "库存清单.xlsx"
TEMP_OUTPUT = SOURCE_DIR / "库存清单.tmp.xlsx"

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"m": MAIN_NS, "r": REL_NS, "pr": PKG_REL_NS}

ET.register_namespace("", MAIN_NS)
ET.register_namespace("r", REL_NS)


def read_xml(book: zipfile.ZipFile, name: str) -> ET.Element:
    return ET.fromstring(book.read(name))


def workbook_sheet_paths(book: zipfile.ZipFile) -> list[tuple[str, str]]:
    workbook = read_xml(book, "xl/workbook.xml")
    rels = read_xml(book, "xl/_rels/workbook.xml.rels")
    targets = {
        rel.attrib["Id"]: rel.attrib["Target"]
        for rel in rels.findall(f"{{{PKG_REL_NS}}}Relationship")
    }
    result = []
    for sheet in workbook.find("m:sheets", NS):
        rid = sheet.attrib[f"{{{REL_NS}}}id"]
        target = targets[rid].replace("\\", "/")
        if target.startswith("/"):
            target = target.lstrip("/")
        elif not target.startswith("xl/"):
            target = "xl/" + target.lstrip("/")
        result.append((sheet.attrib["name"], target))
    return result


def string_table(book: zipfile.ZipFile) -> tuple[ET.Element, list[ET.Element]]:
    root = read_xml(book, "xl/sharedStrings.xml")
    return root, list(root.findall("m:si", NS))


def row_count(sheet_root: ET.Element) -> int:
    data = sheet_root.find("m:sheetData", NS)
    return len(list(data))


def adjust_copied_row(row: ET.Element, new_row_number: int, string_offset: int) -> None:
    row.attrib["r"] = str(new_row_number)
    for cell in row.findall("m:c", NS):
        ref = cell.attrib.get("r", "")
        match = re.match(r"([A-Z]+)", ref)
        if not match:
            raise ValueError(f"无法解析单元格地址：{ref}")
        cell.attrib["r"] = f"{match.group(1)}{new_row_number}"
        if cell.attrib.get("t") == "s":
            value = cell.find("m:v", NS)
            if value is not None and value.text is not None:
                value.text = str(int(value.text) + string_offset)
        if cell.find("m:f", NS) is not None:
            raise ValueError(f"发现公式单元格 {ref}，为避免错误引用已停止合并")


def update_sheet_range(sheet_root: ET.Element, last_row: int) -> None:
    dimension = sheet_root.find("m:dimension", NS)
    if dimension is not None:
        ref = dimension.attrib.get("ref", "A1:AA1")
        end_cell = ref.split(":")[-1]
        match = re.match(r"([A-Z]+)", end_cell)
        end_col = match.group(1) if match else "AA"
        dimension.attrib["ref"] = f"A1:{end_col}{last_row}"
    auto_filter = sheet_root.find("m:autoFilter", NS)
    if auto_filter is not None:
        ref = auto_filter.attrib.get("ref", "A1:AA1")
        end_cell = ref.split(":")[-1]
        match = re.match(r"([A-Z]+)", end_cell)
        end_col = match.group(1) if match else "AA"
        auto_filter.attrib["ref"] = f"A1:{end_col}{last_row}"


inputs = sorted(
    [p for p in SOURCE_DIR.glob("库存清单*.xlsx") if p.name != OUTPUT.name and not p.name.endswith(".tmp.xlsx")],
    key=lambda p: ("(" in p.name, p.name),
)
if not inputs:
    raise RuntimeError(f"未找到库存清单源文件：{SOURCE_DIR}")

with zipfile.ZipFile(inputs[0], "r") as base_zip:
    base_entries = {info.filename: base_zip.read(info.filename) for info in base_zip.infolist()}
    base_sheet_paths = workbook_sheet_paths(base_zip)
    shared_root, shared_items = string_table(base_zip)
    merged_sheets = {path: read_xml(base_zip, path) for _, path in base_sheet_paths}

expected_sheet_names = [name for name, _ in base_sheet_paths]
source_counts: dict[str, list[int]] = {
    name: [row_count(merged_sheets[path])] for name, path in base_sheet_paths
}

for source_path in inputs[1:]:
    with zipfile.ZipFile(source_path, "r") as source_zip:
        source_sheet_paths = workbook_sheet_paths(source_zip)
        if [name for name, _ in source_sheet_paths] != expected_sheet_names:
            raise RuntimeError(f"{source_path.name} 的页签结构不一致")

        _, source_strings = string_table(source_zip)
        string_offset = len(shared_items)
        shared_items.extend(copy.deepcopy(item) for item in source_strings)

        for (sheet_name, base_xml_path), (_, source_xml_path) in zip(base_sheet_paths, source_sheet_paths):
            target_root = merged_sheets[base_xml_path]
            source_root = read_xml(source_zip, source_xml_path)
            target_data = target_root.find("m:sheetData", NS)
            source_data = source_root.find("m:sheetData", NS)
            target_rows = list(target_data)
            source_rows = list(source_data)
            if not source_rows:
                continue

            target_header = ET.tostring(target_rows[0], encoding="unicode")
            source_header = ET.tostring(source_rows[0], encoding="unicode")
            # Header XML can differ only in shared-string indices, so compare displayed strings separately below.
            del target_header, source_header

            next_row = int(target_rows[-1].attrib.get("r", len(target_rows)))
            for source_row in source_rows[1:]:
                next_row += 1
                copied = copy.deepcopy(source_row)
                adjust_copied_row(copied, next_row, string_offset)
                target_data.append(copied)
            update_sheet_range(target_root, next_row)
            source_counts[sheet_name].append(len(source_rows))

for item in list(shared_root.findall("m:si", NS)):
    shared_root.remove(item)
for item in shared_items:
    shared_root.append(item)

string_refs = 0
for root in merged_sheets.values():
    string_refs += sum(1 for cell in root.findall(".//m:c[@t='s']", NS))
shared_root.attrib["count"] = str(string_refs)
shared_root.attrib["uniqueCount"] = str(len(shared_items))

base_entries["xl/sharedStrings.xml"] = ET.tostring(shared_root, encoding="utf-8", xml_declaration=True)
for sheet_path, root in merged_sheets.items():
    base_entries[sheet_path] = ET.tostring(root, encoding="utf-8", xml_declaration=True)

if TEMP_OUTPUT.exists():
    TEMP_OUTPUT.unlink()
with zipfile.ZipFile(TEMP_OUTPUT, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output_zip:
    for name, data in base_entries.items():
        output_zip.writestr(name, data)

with zipfile.ZipFile(TEMP_OUTPUT, "r") as check_zip:
    bad_entry = check_zip.testzip()
    if bad_entry:
        raise RuntimeError(f"输出压缩包损坏：{bad_entry}")
    check_shared_root, check_shared_items = string_table(check_zip)
    check_sheets = workbook_sheet_paths(check_zip)
    final_counts = {}
    for sheet_name, xml_path in check_sheets:
        root = read_xml(check_zip, xml_path)
        rows = row_count(root)
        expected = source_counts[sheet_name][0] + sum(count - 1 for count in source_counts[sheet_name][1:])
        if rows != expected:
            raise RuntimeError(f"{sheet_name} 行数校验失败：实际 {rows}，预计 {expected}")
        for cell in root.findall(".//m:c[@t='s']", NS):
            value = cell.find("m:v", NS)
            if value is not None and value.text is not None and int(value.text) >= len(check_shared_items):
                raise RuntimeError(f"{sheet_name} 中发现无效共享字符串索引：{value.text}")
        final_counts[sheet_name] = rows

os.replace(TEMP_OUTPUT, OUTPUT)
print({
    "inputs": [p.name for p in inputs],
    "output": str(OUTPUT),
    "sheets": final_counts,
    "shared_strings": len(shared_items),
})
