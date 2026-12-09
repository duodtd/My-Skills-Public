#!/usr/bin/env python3
"""Safely update SP store workbooks from a SKU-to-price workbook."""

from __future__ import annotations

import argparse
import copy
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

import openpyxl

SKU_COL = 6
PRICE_COL = 8
TARGET_NAME_RE = re.compile(r"^\d+\.xlsx$", re.IGNORECASE)


def sku_key(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def resolve_price_file(root: Path, supplied: str | None) -> Path:
    if supplied:
        path = Path(supplied)
        if not path.is_absolute():
            path = root / path
        path = path.resolve()
        if not path.is_file():
            raise SystemExit(f"调价表不存在: {path}")
        return path
    candidates = sorted(
        p for p in root.glob("*.xlsx")
        if "调价" in p.name and not p.name.startswith("~$")
        and not p.stem.lower().endswith("_backup")
    )
    if len(candidates) != 1:
        names = ", ".join(p.name for p in candidates) or "无"
        raise SystemExit(f"根目录必须恰好有一个候选调价表，当前: {names}；请使用 --price-xlsx 指定")
    return candidates[0].resolve()


def load_prices(path: Path, sheet_name: str) -> dict[str, Any]:
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        if sheet_name not in wb.sheetnames:
            raise SystemExit(f"调价表缺少工作表 {sheet_name!r}: {path}；现有工作表: {wb.sheetnames}")
        ws = wb[sheet_name]
        prices: dict[str, Any] = {}
        for row in ws.iter_rows(min_row=2, min_col=1, max_col=4, values_only=True):
            key, price = sku_key(row[0]), row[3]
            if not key or price is None or str(price).strip() == "":
                continue
            if key in prices and prices[key] != price:
                raise SystemExit(f"调价表存在同 SKU 不同价格: {key!r} -> {prices[key]!r}, {price!r}")
            prices[key] = price
        if not prices:
            raise SystemExit(f"调价表没有有效的 SKU/价格数据: {path}")
        return prices
    finally:
        wb.close()


def copy_cell(src, dst) -> None:
    dst.value = src.value
    if src.has_style:
        dst.font = copy.copy(src.font)
        dst.fill = copy.copy(src.fill)
        dst.border = copy.copy(src.border)
        dst.alignment = copy.copy(src.alignment)
        dst.protection = copy.copy(src.protection)
        dst.number_format = src.number_format
    dst.hyperlink = copy.copy(src.hyperlink)
    dst.comment = copy.copy(src.comment)


def compact_rows(ws, keep_rows: list[int]) -> None:
    max_col = ws.max_column
    original_last = ws.max_row
    for dest_row, src_row in enumerate(keep_rows, start=2):
        if dest_row == src_row:
            continue
        for col in range(1, max_col + 1):
            copy_cell(ws.cell(src_row, col), ws.cell(dest_row, col))
        if src_row in ws.row_dimensions:
            ws.row_dimensions[dest_row] = copy.copy(ws.row_dimensions[src_row])
            ws.row_dimensions[dest_row].index = dest_row
    first_empty = 2 + len(keep_rows)
    for row in range(first_empty, original_last + 1):
        for col in range(1, max_col + 1):
            ws.cell(row, col).value = None
            ws.cell(row, col).hyperlink = None
            ws.cell(row, col).comment = None
    if original_last >= first_empty:
        ws.delete_rows(first_empty, original_last - first_empty + 1)


def clean_xlsx_rows(path: Path) -> None:
    tmp = path.with_suffix(path.suffix + ".rowclean.tmp")
    try:
        with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", item.filename):
                    text = data.decode("utf-8")
                    dim = re.search(r'<dimension ref="[A-Z]+\d*:([A-Z]+)(\d+)"', text)
                    last = int(dim.group(2)) if dim else 0
                    text = re.sub(
                        r'<row r="(\d+)"[^>]*?(?:/>|>.*?</row>)',
                        lambda m: "" if int(m.group(1)) > last else m.group(0),
                        text,
                        flags=re.DOTALL,
                    )
                    data = text.encode("utf-8")
                zout.writestr(item, data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def verify(path: Path, prices: dict[str, Any], expected_header: list[Any]) -> tuple[int, list[str]]:
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    errors: list[str] = []
    try:
        ws = wb[wb.sheetnames[0]]
        header = [ws.cell(1, c).value for c in range(1, len(expected_header) + 1)]
        if header != expected_header:
            errors.append("表头发生变化")
        checked = 0
        for row_no, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            key = sku_key(row[SKU_COL - 1] if len(row) >= SKU_COL else None)
            actual = row[PRICE_COL - 1] if len(row) >= PRICE_COL else None
            if not key or key not in prices:
                errors.append(f"R{row_no} 残留未匹配 SKU: {key!r}")
            elif actual != prices[key]:
                errors.append(f"R{row_no} {key}: H={actual!r}, 期望={prices[key]!r}")
            checked += 1
        return checked, errors
    finally:
        wb.close()


def target_files(root: Path) -> list[Path]:
    """Return only numbered SP price workbooks such as 1.xlsx or 12.xlsx."""
    targets: list[Path] = []
    for shop in sorted(p for p in root.glob("SP-*") if p.is_dir()):
        files = sorted(
            p for p in shop.glob("*.xlsx")
            if not p.name.startswith("~$")
            and not p.stem.lower().endswith("_backup")
            and ".codex_tmp" not in p.name
            and TARGET_NAME_RE.fullmatch(p.name)
        )
        if not files:
            print(f"[跳过] 空店铺目录: {shop.name}")
        targets.extend(files)
    return targets


def process(path: Path, prices: dict[str, Any]) -> dict[str, int]:
    if not TARGET_NAME_RE.fullmatch(path.name):
        raise RuntimeError(f"拒绝处理非数字命名的调价文件: {path.name}")
    backup = path.with_name(f"{path.stem}_backup{path.suffix}")
    if not backup.exists():
        shutil.copy2(path, backup)
        print(f"  [备份] {backup.name}")

    wb = openpyxl.load_workbook(path, data_only=False)
    ws = wb[wb.sheetnames[0]]
    if ws.max_column < PRICE_COL:
        wb.close()
        raise RuntimeError(f"列数不足，无法读取 F/H列: {path}")
    header = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    cleared = 0
    written = 0
    keep_rows: list[int] = []
    for row in range(2, ws.max_row + 1):
        if ws.cell(row, PRICE_COL).value is not None:
            cleared += 1
        ws.cell(row, PRICE_COL).value = None
    for row in range(2, ws.max_row + 1):
        key = sku_key(ws.cell(row, SKU_COL).value)
        if key in prices:
            ws.cell(row, PRICE_COL).value = prices[key]
            written += 1
            keep_rows.append(row)
    original_rows = max(0, ws.max_row - 1)
    compact_rows(ws, keep_rows)

    tmp = path.with_name(f".{path.stem}.codex_tmp{path.suffix}")
    try:
        wb.save(tmp)
    finally:
        wb.close()
    try:
        clean_xlsx_rows(tmp)
        checked, errors = verify(tmp, prices, header)
        if checked != len(keep_rows):
            errors.append(f"核验行数 {checked} != 预期 {len(keep_rows)}")
        if errors:
            raise RuntimeError("；".join(errors[:10]))
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return {"cleared": cleared, "written": written, "deleted": original_rows - len(keep_rows), "remaining": len(keep_rows)}


def main() -> int:
    parser = argparse.ArgumentParser(description="批量处理 SP 店铺调价表")
    parser.add_argument("root", nargs="?", default=".", help="工作根目录，默认当前目录")
    parser.add_argument("--price-xlsx", help="调价表路径；相对路径按工作根目录解析")
    parser.add_argument("--price-sheet", default="Sheet1", help="调价数据工作表名称，默认 Sheet1")
    parser.add_argument("--list-targets", action="store_true", help="仅列出将被调价的目标文件，不读取或修改工作簿")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"工作根目录不存在: {root}")
    if args.list_targets:
        targets = target_files(root)
        if not targets:
            raise SystemExit(f"未找到数字命名的 SP 调价目标 xlsx: {root}")
        print(f"[预检] {len(targets)} 个调价目标；仅接受 1.xlsx、2.xlsx 等纯数字文件名")
        for path in targets:
            print(f"- {path.parent.name}/{path.name}")
        return 0
    price_file = resolve_price_file(root, args.price_xlsx)
    prices = load_prices(price_file, args.price_sheet)
    targets = target_files(root)
    if not targets:
        raise SystemExit(f"未找到 SP-* 目录中的目标 xlsx: {root}")
    print(f"[调价表] {price_file}，工作表 {args.price_sheet!r}，有效映射 {len(prices)} 条")
    print(f"[目标] {len(targets)} 个文件")
    failures: list[str] = []
    for path in targets:
        print(f"[处理] {path.parent.name}/{path.name}")
        try:
            stats = process(path, prices)
            print(f"  [完成] 清空={stats['cleared']} 写入={stats['written']} 删除={stats['deleted']} 剩余={stats['remaining']} 核验=通过")
        except Exception as exc:
            failures.append(f"{path}: {exc}")
            print(f"  [失败] {exc}", file=sys.stderr)
    if failures:
        print("\n失败文件:", file=sys.stderr)
        for item in failures:
            print(f"- {item}", file=sys.stderr)
        return 1
    print("\n全部 SP 文件处理并核验通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
