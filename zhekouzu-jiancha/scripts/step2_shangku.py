# -*- coding: utf-8 -*-
"""步骤2：复制根级上库存表，匹配库存并写本行差额公式。"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from html import escape, unescape
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd

DEFAULT_ROOT = Path(r"e:\折扣组检查")
SHEET = "xl/worksheets/sheet1.xml"
SST = "xl/sharedStrings.xml"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
ROW_RE = re.compile(r"<row\b[^>]*>.*?</row>", re.S)
CELL_RE = re.compile(r"<c\b[^>]*/>|<c\b[^>]*>.*?</c>", re.S)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="上库存匹配与差额处理")
    parser.add_argument("root", nargs="?", default=str(DEFAULT_ROOT), help="数据根目录")
    parser.add_argument("--soffice", help="soffice.exe 路径；默认自动查找")
    parser.add_argument("--no-recalc", action="store_true", help="跳过 LibreOffice 重算")
    return parser.parse_args()


def norm(value):
    if value is None or pd.isna(value):
        return None
    try:
        return str(int(float(str(value).strip())))
    except (ValueError, TypeError):
        text = str(value).strip()
        return text or None


def fmt_num(value):
    if value is None or pd.isna(value):
        return None
    number = float(value)
    return str(int(number)) if number.is_integer() else format(number, ".15g")


def find_source(store: Path) -> Path | None:
    for name in ("商品信息.xlsx", "产品信息.xlsx"):
        path = store / name
        if path.is_file():
            return path
    return None


def validate_root_sheet(path: Path) -> None:
    frame = pd.read_excel(path, engine="calamine", dtype=object, header=None)
    if frame.shape[1] < 3 or str(frame.iloc[0, 0]).strip() != "SKU" or str(frame.iloc[0, 2]).strip() != "总数量":
        raise ValueError("根级上库存表结构不符：要求 A1=SKU、C1=总数量")
    if frame.shape[1] >= 5 and frame.iloc[:, 4].notna().any():
        raise ValueError("根级上库存表 E 列已有内容，拒绝覆盖")
    if frame.shape[1] >= 6 and frame.iloc[:, 5].notna().any():
        raise ValueError("根级上库存表 F 列已有内容，拒绝覆盖")


def build_stock_map(source: Path) -> dict[str, object]:
    frame = pd.read_excel(source, engine="calamine", dtype=object, header=None)
    if frame.shape[0] < 3 or frame.shape[1] < 9:
        raise ValueError(f"{source.name} 列数不足")
    if str(frame.iloc[2, 5]).strip() != "SKU" or str(frame.iloc[2, 8]).strip() != "Stock":
        raise ValueError(f"{source.name} 结构不符：要求 F3=SKU、I3=Stock")
    result = {}
    for _, row in frame.iloc[6:].iterrows():
        key = norm(row.iloc[5])
        if key and key not in result:
            result[key] = row.iloc[8]
    return result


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


def remove_column(row: str, column: str) -> str:
    return CELL_RE.sub(lambda match: "" if re.search(rf'\br="{column}\d+"', match.group(0)) else match.group(0), row)


def column_number(column: str) -> int:
    result = 0
    for char in column:
        result = result * 26 + ord(char) - 64
    return result


def insert_cells(row: str, cells: str, after_column: str) -> str:
    threshold = column_number(after_column)
    for match in CELL_RE.finditer(row):
        reference = re.search(r'\br="([A-Z]+)\d+"', match.group(0))
        if reference and column_number(reference.group(1)) > threshold:
            return row[:match.start()] + cells + row[match.start():]
    return row.replace("</row>", cells + "</row>", 1)


def renumber(row: str, new_row: int) -> str:
    row = re.sub(r'(<row\b[^>]*?)\br="\d+"', lambda m: m.group(1) + f'r="{new_row}"', row, count=1)
    return re.sub(r'(<c\b[^>]*?\br="[A-Z]+)\d+("[^>]*>)', lambda m: m.group(1) + str(new_row) + m.group(2), row)


def add_output_cells(row: str, new_row: int, stock, difference, store_name: str, header: bool) -> str:
    row = remove_column(remove_column(row, "E"), "F")
    row = re.sub(r'spans="\d+:\d+"', 'spans="1:6"', row, count=1)
    if header:
        e_cell = f'<c r="E{new_row}" s="4" t="inlineStr"><is><t>{escape(store_name)}</t></is></c>'
        f_cell = f'<c r="F{new_row}" s="4" t="inlineStr"><is><t>差额</t></is></c>'
    else:
        e_cell = f'<c r="E{new_row}" s="0"><v>{stock}</v></c>' if stock is not None else f'<c r="E{new_row}" s="0"/>'
        # WPS/LibreOffice 对此来源的公式缓存需要保留等号前缀；否则部分空 C
        # 单元格会按相邻 D 列参与重算。
        f_cell = f'<c r="F{new_row}" s="0"><f>=E{new_row}-C{new_row}</f><v>{difference}</v></c>'
    return insert_cells(row, e_cell + f_cell, "F")


def resolve_soffice(explicit: str | None) -> str | None:
    candidates = [explicit, os.environ.get("SOFFICE_PATH"), shutil.which("soffice"), shutil.which("libreoffice")]
    candidates += [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        r"C:\Users\ExampleUser\AppData\Roaming\TRAE SOLO CN\ModularData\ai-agent\vm\tools\bin\soffice.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate))
    return None


def recalculate(path: Path, soffice: str) -> None:
    with tempfile.TemporaryDirectory(prefix=".step2-recalc-", dir=path.parent) as folder:
        subprocess.run(
            [soffice, "--headless", "--convert-to", "xlsx", "--outdir", folder, str(path)],
            check=True,
            capture_output=True,
            timeout=180,
        )
        converted = Path(folder) / path.name
        if not converted.is_file():
            raise RuntimeError("LibreOffice 未生成重算文件")
        os.replace(converted, path)


def formula_audit(xml: str, expected_rows: int) -> tuple[int, int]:
    formulas = []
    for row, inner in re.findall(r'<c\b[^>]*\br="F(\d+)"[^>]*>(.*?)</c>', xml, re.S):
        match = re.search(r"<f[^>]*>(.*?)</f>", inner, re.S)
        if match:
            formulas.append((row, match.group(1).strip()))
    errors = sum(1 for row, formula in formulas if not re.fullmatch(r"(?:of:)?=?E" + row + r"-C" + row, formula))
    if len(formulas) != expected_rows:
        errors += abs(len(formulas) - expected_rows)
    return len(formulas), errors


def verify(path: Path, store_name: str) -> tuple[int, int, int]:
    frame = pd.read_excel(path, engine="calamine", dtype=object, header=None)
    value_errors = 0
    for index in range(1, len(frame)):
        e_val, c_val, f_val = frame.iloc[index, 4], frame.iloc[index, 2], frame.iloc[index, 5]
        e_num = float(e_val) if pd.notna(e_val) else 0.0
        c_num = float(c_val) if pd.notna(c_val) else 0.0
        if pd.isna(f_val) or abs(float(f_val) - (e_num - c_num)) > 0.001:
            value_errors += 1
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError("ZIP 自检失败")
        xml = archive.read(SHEET).decode("utf-8")
    _, formula_errors = formula_audit(xml, len(frame) - 1)
    if frame.iloc[0, 4] != store_name or frame.iloc[0, 5] != "差额":
        value_errors += 1
    unmatched = int(frame.iloc[1:, 4].isna().sum())
    return value_errors, formula_errors, unmatched


def process_store(root_sheet: Path, store: Path, source: Path, soffice: str | None, no_recalc: bool):
    output = store / "上库存.xlsx"
    work = store / ".step2-上库存.work.xlsx"
    repacked = store / ".step2-上库存.repacked.xlsx"
    for temp in (work, repacked):
        if temp.exists():
            temp.unlink()
    try:
        shutil.copy2(root_sheet, work)
        stock_map = build_stock_map(source)
        with zipfile.ZipFile(work) as archive:
            infos = archive.infolist()
            data = {info.filename: archive.read(info.filename) for info in infos}
        strings = parse_sharedstrings(data)
        xml = data[SHEET].decode("utf-8")
        start = xml.index("<sheetData>") + len("<sheetData>")
        end = xml.index("</sheetData>")
        rows = [m.group(0) for m in ROW_RE.finditer(xml[start:end])]
        kept = []
        matched = unmatched = deleted = 0
        for row in rows:
            old_row = int(re.search(r'<row\b[^>]*\br="(\d+)"', row).group(1))
            sku = col_value(row, "A", strings)
            quantity = col_value(row, "C", strings)
            if old_row != 1 and not norm(sku):
                deleted += 1
                continue
            new_row = len(kept) + 1
            if old_row == 1:
                kept.append(renumber(add_output_cells(row, new_row, None, None, store.name, True), new_row))
                continue
            stock_value = stock_map.get(norm(sku))
            matched += stock_value is not None and not pd.isna(stock_value)
            unmatched += stock_value is None or pd.isna(stock_value)
            stock = fmt_num(stock_value)
            try:
                difference = fmt_num(float(stock or 0) - float(quantity or 0))
            except (ValueError, TypeError):
                raise ValueError(f"SKU {sku}: C列总数量不是数值")
            kept.append(renumber(add_output_cells(row, new_row, stock, difference, store.name, False), new_row))
        xml = xml[:start] + "".join(kept) + xml[end:]
        xml = re.sub(r'<dimension\b[^>]*\bref="[^"]+"', f'<dimension ref="A1:F{len(kept)}"', xml, count=1)
        if "<cols>" in xml:
            # WPS 源表已有 A-D 的列定义。显式登记新增的 E/F，避免 LibreOffice
            # 按物理单元格顺序错误重算 F=E-C。
            if not re.search(r'<col\b[^>]*\bmin="5"[^>]*\bmax="5"', xml):
                xml = re.sub(r"(</cols>)", r'<col min="5" max="5" width="14" customWidth="1"/>\1', xml, count=1)
            if not re.search(r'<col\b[^>]*\bmin="6"[^>]*\bmax="6"', xml):
                xml = re.sub(r"(</cols>)", r'<col min="6" max="6" width="14" customWidth="1"/>\1', xml, count=1)
        data[SHEET] = xml.encode("utf-8")
        with zipfile.ZipFile(repacked, "w", zipfile.ZIP_DEFLATED) as target:
            for info in infos:
                target.writestr(info, data[info.filename])
        os.replace(repacked, work)
        if not no_recalc:
            if not soffice:
                raise RuntimeError("未找到 LibreOffice soffice；可用 --soffice 指定")
            recalculate(work, soffice)
        value_errors, formula_errors, verified_unmatched = verify(work, store.name)
        if value_errors or formula_errors or verified_unmatched != unmatched:
            raise ValueError(f"校验失败: 值错误={value_errors} 公式错误={formula_errors}")
        os.replace(work, output)
        return matched, unmatched, deleted, len(kept), "跳过重算" if no_recalc else "重算OK"
    finally:
        for temp in (work, repacked):
            if temp.exists():
                temp.unlink()


def main() -> int:
    args = parse_args()
    root = Path(args.root).resolve()
    root_sheet = root / "上库存.xlsx"
    if not root.is_dir() or not root_sheet.is_file():
        print(f"错误: 缺少数据根目录或根级上库存.xlsx: {root}", file=sys.stderr)
        return 2
    try:
        validate_root_sheet(root_sheet)
    except Exception as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    no_recalc = args.no_recalc or os.environ.get("STEP2_NO_RECALC") == "1"
    soffice = None if no_recalc else resolve_soffice(args.soffice)
    failures = 0
    for store in sorted(root.iterdir(), key=lambda p: p.name):
        if not store.is_dir() or not store.name.startswith(("SP-", "TK-")):
            continue
        source = find_source(store)
        if not source:
            print(f"{store.name:<14}跳过：无商品信息文件")
            continue
        try:
            matched, unmatched, deleted, rows, recalc_status = process_store(root_sheet, store, source, soffice, no_recalc)
            print(f"{store.name:<14}匹配{matched:<4} 未匹配{unmatched:<4} 删空SKU{deleted:<3} 行数{rows:<5} 校验OK {recalc_status}")
        except Exception as exc:
            failures += 1
            print(f"{store.name:<14}失败：{exc}")
    print(f"完成：失败 {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
