# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import argparse
import os
import re
import shutil
import zipfile
from html import escape, unescape
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd


parser = argparse.ArgumentParser(description="用库存清单生成上库存匹配结果")
parser.add_argument("root", nargs="?", default=r"E:\折扣组检查", help="数据根目录")
args = parser.parse_args()
ROOT = Path(args.root).resolve()
SOURCE = ROOT / "上库存.xlsx"
INVENTORY = ROOT / "库存清单" / "库存清单.xlsx"
OUTPUT = ROOT / "上库存-匹配库存.xlsx"
WORK = ROOT / ".上库存-匹配库存.work.xlsx"

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
ROW_RE = re.compile(r"<row\b[^>]*>.*?</row>", re.S)
CELL_RE = re.compile(r"<c\b[^>]*/>|<c\b[^>]*>.*?</c>", re.S)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def norm(value) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text or None


def fmt_num(value) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else format(number, ".15g")


def build_inventory_map() -> tuple[dict[str, float], int]:
    mapping: dict[str, float] = {}
    duplicate_same = 0
    conflicts: list[tuple[str, float, float]] = []
    for sheet_name in ("单个SKU", "组合SKU"):
        frame = pd.read_excel(INVENTORY, sheet_name=sheet_name, dtype=object, engine="calamine")
        if frame.columns[1] != "SKU编号" or frame.columns[12] != "整仓可用":
            raise ValueError(f"库存清单页签 {sheet_name} 结构不符：要求 B列=SKU编号、M列=整仓可用")
        for sku_value, stock_value in zip(frame.iloc[:, 1], frame.iloc[:, 12]):
            sku = norm(sku_value)
            if not sku or pd.isna(stock_value):
                continue
            stock = float(stock_value)
            if sku in mapping:
                if abs(mapping[sku] - stock) > 1e-9:
                    conflicts.append((sku, mapping[sku], stock))
                else:
                    duplicate_same += 1
            else:
                mapping[sku] = stock
    if conflicts:
        sample = "; ".join(f"{sku}: {a} vs {b}" for sku, a, b in conflicts[:10])
        raise ValueError(f"库存清单存在 {len(conflicts)} 个库存冲突的重复SKU：{sample}")
    return mapping, duplicate_same


def shared_strings(data: dict[str, bytes]) -> list[str]:
    raw = data.get("xl/sharedStrings.xml")
    if raw is None:
        return []
    root = ET.fromstring(raw)
    return ["".join(node.text or "" for node in si.iter(f"{NS}t")) for si in root.findall(f"{NS}si")]


def first_sheet_path(data: dict[str, bytes]) -> str:
    workbook = ET.fromstring(data["xl/workbook.xml"])
    rels = ET.fromstring(data["xl/_rels/workbook.xml.rels"])
    targets = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels.findall(f"{PKG_REL_NS}Relationship")}
    sheet = workbook.find(f"{NS}sheets/{NS}sheet")
    rid = sheet.attrib[f"{REL_NS}id"]
    target = targets[rid].replace("\\", "/")
    if target.startswith("/"):
        return target.lstrip("/")
    return target if target.startswith("xl/") else "xl/" + target.lstrip("/")


def col_value(row_xml: str, column: str, strings: list[str]):
    match = next(
        (item for item in CELL_RE.finditer(row_xml) if re.search(rf'\br="{column}\d+"', item.group(0))),
        None,
    )
    if not match or match.group(0).rstrip().endswith("/>"):
        return None
    cell = match.group(0)
    tag = re.match(r"<c\b[^>]*>", cell).group(0)
    if 't="inlineStr"' in tag:
        texts = re.findall(r"<t[^>]*>(.*?)</t>", cell, re.S)
        return unescape("".join(texts))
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


def replace_j_cell(row_xml: str, row_number: int, stock: float | None) -> str:
    existing = next(
        (item for item in CELL_RE.finditer(row_xml) if re.search(rf'\br="J{row_number}"', item.group(0))),
        None,
    )
    if stock is None:
        return row_xml
    style = "0"
    if existing:
        style_match = re.search(r'\bs="(\d+)"', existing.group(0))
        if style_match:
            style = style_match.group(1)
    new_cell = f'<c r="J{row_number}" s="{style}"><v>{escape(fmt_num(stock))}</v></c>'
    if existing:
        return row_xml[: existing.start()] + new_cell + row_xml[existing.end() :]
    return row_xml.replace("</row>", new_cell + "</row>", 1)


def read_output_frame(path: Path) -> pd.DataFrame:
    return pd.read_excel(path, sheet_name=0, header=None, dtype=object, engine="calamine")


if not SOURCE.is_file() or not INVENTORY.is_file():
    raise FileNotFoundError("缺少 上库存.xlsx 或 库存清单/库存清单.xlsx")

source_hash_before = sha256(SOURCE)
inventory_map, duplicate_same = build_inventory_map()

source_frame = read_output_frame(SOURCE)
if source_frame.shape[1] < 10 or source_frame.iloc[0, 8] != "唯一SKU" or source_frame.iloc[0, 9] != "整仓可用":
    raise ValueError("上库存.xlsx 结构不符：要求 I1=唯一SKU、J1=整仓可用")

with zipfile.ZipFile(SOURCE, "r") as archive:
    infos = archive.infolist()
    data = {info.filename: archive.read(info.filename) for info in infos}

sheet_path = first_sheet_path(data)
strings = shared_strings(data)
xml = data[sheet_path].decode("utf-8")
start = xml.index("<sheetData>") + len("<sheetData>")
end = xml.index("</sheetData>")
rows = [match.group(0) for match in ROW_RE.finditer(xml[start:end])]

matched = 0
unmatched = 0
blank_sku = 0
updated_rows = []
for row_xml in rows:
    row_match = re.search(r'<row\b[^>]*\br="(\d+)"', row_xml)
    row_number = int(row_match.group(1))
    if row_number == 1:
        updated_rows.append(row_xml)
        continue
    sku = norm(col_value(row_xml, "I", strings))
    if not sku:
        blank_sku += 1
        updated_rows.append(row_xml)
        continue
    stock = inventory_map.get(sku)
    if stock is None:
        unmatched += 1
    else:
        matched += 1
    updated_rows.append(replace_j_cell(row_xml, row_number, stock))

xml = xml[:start] + "".join(updated_rows) + xml[end:]
data[sheet_path] = xml.encode("utf-8")

if WORK.exists():
    WORK.unlink()
with zipfile.ZipFile(WORK, "w", zipfile.ZIP_DEFLATED) as target:
    for info in infos:
        target.writestr(info, data[info.filename])

with zipfile.ZipFile(WORK, "r") as archive:
    bad = archive.testzip()
    if bad:
        raise ValueError(f"输出ZIP校验失败：{bad}")

check = read_output_frame(WORK)
if check.shape != source_frame.shape:
    raise ValueError(f"输出结构变化：原 {source_frame.shape}，现 {check.shape}")
if check.iloc[0, 8] != "唯一SKU" or check.iloc[0, 9] != "整仓可用":
    raise ValueError("输出表头校验失败")

value_errors = 0
verified_matched = 0
verified_unmatched = 0
for index in range(1, len(check)):
    sku = norm(check.iloc[index, 8])
    actual = check.iloc[index, 9]
    expected = inventory_map.get(sku) if sku else None
    if expected is None:
        verified_unmatched += bool(sku)
        if pd.notna(actual):
            value_errors += 1
    else:
        verified_matched += 1
        if pd.isna(actual) or abs(float(actual) - expected) > 1e-9:
            value_errors += 1
if value_errors or verified_matched != matched or verified_unmatched != unmatched:
    raise ValueError(
        f"匹配值校验失败：值错误={value_errors}，匹配={verified_matched}/{matched}，未匹配={verified_unmatched}/{unmatched}"
    )

if sha256(SOURCE) != source_hash_before:
    raise ValueError("原始上库存.xlsx 被意外修改")

os.replace(WORK, OUTPUT)
print(
    f"输出={OUTPUT}\n"
    f"总数据行={len(check)-1}\n"
    f"匹配={matched}\n"
    f"未匹配={unmatched}\n"
    f"空唯一SKU={blank_sku}\n"
    f"库存映射={len(inventory_map)}\n"
    f"同值重复SKU={duplicate_same}\n"
    f"校验=OK\n"
    f"原文件未修改=OK"
)
