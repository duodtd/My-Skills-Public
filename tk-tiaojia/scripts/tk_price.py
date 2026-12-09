#!/usr/bin/env python3
"""Safely update merged TK workbooks from a SKU-to-price workbook."""

from __future__ import annotations

import argparse
import copy
import hashlib
import math
import os
import re
import shutil
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl

SKU_COL = 6
PRICE_COL = 8


def log(message: str = "", *, error: bool = False) -> None:
    print(message, file=sys.stderr if error else sys.stdout, flush=True)


def xlsx_digest(path: Path) -> bytes:
    """Hash workbook contents while ignoring volatile document timestamps."""
    digest = hashlib.sha256()
    with zipfile.ZipFile(path, "r") as archive:
        for name in sorted(archive.namelist()):
            if name == "docProps/core.xml":
                continue
            digest.update(name.encode("utf-8"))
            digest.update(b"\0")
            digest.update(archive.read(name))
    return digest.digest()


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
        and "_backup" not in p.stem.lower()
        and ".codex_tmp" not in p.name
    )
    if len(candidates) != 1:
        names = ", ".join(p.name for p in candidates) or "无"
        raise SystemExit(f"根目录必须恰好有一个候选调价表，当前: {names}；请使用 --price-xlsx 指定")
    return candidates[0].resolve()


def select_price_sheet(wb, requested: str | None) -> str:
    def has_expected_headers(name: str) -> bool:
        ws = wb[name]
        return sku_key(ws.cell(1, 1).value).lower() == "sku" and ws.cell(1, 4).value not in (None, "")

    if requested:
        if requested not in wb.sheetnames:
            names = ", ".join(wb.sheetnames)
            raise SystemExit(f"调价表缺少指定页签 {requested!r}；现有页签: {names}")
        if not has_expected_headers(requested):
            raise SystemExit(f"调价页签 {requested!r} 表头不符：要求 A1=SKU 且 D1 为非空价格表头")
        return requested
    candidates = [name for name in wb.sheetnames if has_expected_headers(name)]
    if len(candidates) == 1:
        return candidates[0]
    names = ", ".join(wb.sheetnames)
    if not candidates:
        raise SystemExit(f"未找到符合 A1=SKU 且 D1 非空的调价页签；现有页签: {names}")
    raise SystemExit(f"存在多个候选调价页签: {', '.join(candidates)}；请使用 --price-sheet 指定")


def numeric_price(value: Any, key: str) -> int | float:
    if isinstance(value, bool):
        raise SystemExit(f"调价表价格不是数值: SKU={key!r}, 价格={value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SystemExit(f"调价表价格不是数值: SKU={key!r}, 价格={value!r}")
    if not math.isfinite(number):
        raise SystemExit(f"调价表价格不是有限数值: SKU={key!r}, 价格={value!r}")
    return int(number) if number.is_integer() else number


def load_prices(path: Path, requested_sheet: str | None) -> tuple[dict[str, int | float], str]:
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        sheet_name = select_price_sheet(wb, requested_sheet)
        ws = wb[sheet_name]
        prices: dict[str, int | float] = {}
        for row in ws.iter_rows(min_row=2, min_col=1, max_col=4, values_only=True):
            key, price = sku_key(row[0]), row[3]
            if not key or price is None or str(price).strip() == "":
                continue
            normalized = numeric_price(price, key)
            if key in prices and prices[key] != normalized:
                raise SystemExit(f"调价表存在同 SKU 不同价格: {key!r} -> {prices[key]!r}, {normalized!r}")
            prices[key] = normalized
        if not prices:
            raise SystemExit(f"调价表没有有效的 SKU/价格数据: {path}")
        return prices, sheet_name
    finally:
        wb.close()


def backup_once(path: Path) -> Path | None:
    """Back up the current workbook without duplicating identical backups."""
    candidates = sorted(path.parent.glob(f"{path.stem}_backup*.xlsx"))
    current_digest = xlsx_digest(path)
    for candidate in candidates:
        if xlsx_digest(candidate) == current_digest:
            return None
    backup = path.with_name(f"{path.stem}_backup{path.suffix}")
    if backup.exists():
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = path.with_name(f"{path.stem}_backup_{stamp}{path.suffix}")
        counter = 2
        while backup.exists():
            backup = path.with_name(f"{path.stem}_backup_{stamp}_{counter}{path.suffix}")
            counter += 1
    shutil.copy2(path, backup)
    return backup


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
        for col in range(2, max_col + 1):
            copy_cell(ws.cell(src_row, col), ws.cell(dest_row, col))
        if src_row in ws.row_dimensions:
            ws.row_dimensions[dest_row] = copy.copy(ws.row_dimensions[src_row])
            ws.row_dimensions[dest_row].index = dest_row
    first_empty = 2 + len(keep_rows)
    for row in range(first_empty, original_last + 1):
        for col in range(2, max_col + 1):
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
                    dim = re.search(r'<dimension ref="([^"]+)"', text)
                    row_numbers = re.findall(r"\d+", dim.group(1)) if dim else []
                    if row_numbers:
                        last = int(row_numbers[-1])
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


def verify_xml_bounds(path: Path) -> list[str]:
    errors: list[str] = []
    with zipfile.ZipFile(path, "r") as archive:
        for name in archive.namelist():
            if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name):
                continue
            text = archive.read(name).decode("utf-8")
            dim = re.search(r'<dimension ref="([^"]+)"', text)
            row_numbers = re.findall(r"\d+", dim.group(1)) if dim else []
            if not row_numbers:
                continue
            last = int(row_numbers[-1])
            residual = [int(value) for value in re.findall(r'<row r="(\d+)"', text) if int(value) > last]
            if residual:
                errors.append(f"{name} 存在超出有效范围的残留行: {residual[:5]}")
    return errors


def verify(path: Path, prices: dict[str, int | float], minimum: float, expected_header: list[Any]) -> tuple[int, list[str]]:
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
            elif float(actual) < minimum:
                errors.append(f"R{row_no} {key}: 价格 {actual!r} 低于 {minimum:g}")
            checked += 1
        errors.extend(verify_xml_bounds(path))
        return checked, errors
    finally:
        wb.close()


def analyze(path: Path, prices: dict[str, int | float], minimum: float) -> dict[str, Any]:
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        total = matched = unmatched = low = remaining = 0
        present_skus: set[str] = set()
        for row in ws.iter_rows(min_row=2, values_only=True):
            total += 1
            key = sku_key(row[SKU_COL - 1] if len(row) >= SKU_COL else None)
            if key:
                present_skus.add(key)
            if key not in prices:
                unmatched += 1
                continue
            matched += 1
            if float(prices[key]) < minimum:
                low += 1
                continue
            remaining += 1
        return {
            "total": total,
            "matched": matched,
            "unmatched": unmatched,
            "low": low,
            "remaining": remaining,
            "unmatched_rate": unmatched / total if total else 0.0,
            "present_skus": present_skus,
        }
    finally:
        wb.close()


def process(path: Path, prices: dict[str, int | float], minimum: float) -> dict[str, int | float]:
    started = time.perf_counter()
    backup = backup_once(path)
    if backup:
        log(f"  [备份] {backup.name}")
    else:
        log("  [备份] 当前文件已有相同备份，跳过重复备份")
    wb = openpyxl.load_workbook(path, data_only=False)
    ws = wb[wb.sheetnames[0]]
    if ws.max_column < PRICE_COL:
        wb.close()
        raise RuntimeError(f"列数不足，无法读取 F/H列: {path}")
    header = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    a1_merge = None
    for merged in list(ws.merged_cells.ranges):
        if merged.min_row == 1 and merged.min_col == 1 and merged.max_col == 1:
            a1_merge = str(merged)
        ws.unmerge_cells(str(merged))

    cleared = 0
    written = 0
    unmatched = 0
    low = 0
    keep_rows: list[int] = []
    for row in range(2, ws.max_row + 1):
        if ws.cell(row, PRICE_COL).value is not None:
            cleared += 1
        ws.cell(row, PRICE_COL).value = None
    for row in range(2, ws.max_row + 1):
        key = sku_key(ws.cell(row, SKU_COL).value)
        if key not in prices:
            unmatched += 1
            continue
        value = prices[key]
        ws.cell(row, PRICE_COL).value = value
        written += 1
        if float(value) < minimum:
            low += 1
            continue
        keep_rows.append(row)
    compact_rows(ws, keep_rows)
    if a1_merge and keep_rows:
        ws.merge_cells(f"A1:A{1 + len(keep_rows)}")

    tmp = path.with_name(f".{path.stem}.codex_tmp{path.suffix}")
    try:
        wb.save(tmp)
    finally:
        wb.close()
    try:
        clean_xlsx_rows(tmp)
        checked, errors = verify(tmp, prices, minimum, header)
        if checked != len(keep_rows):
            errors.append(f"核验行数 {checked} != 预期 {len(keep_rows)}")
        if errors:
            raise RuntimeError("；".join(errors[:10]))
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return {
        "cleared": cleared,
        "written": written,
        "unmatched": unmatched,
        "low": low,
        "remaining": len(keep_rows),
        "seconds": time.perf_counter() - started,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="批量处理合并后的 TK/TikTok 店铺调价表")
    parser.add_argument("root", nargs="?", default=".", help="工作根目录，默认当前目录")
    parser.add_argument("--price-xlsx", help="调价表路径；相对路径按工作根目录解析")
    parser.add_argument("--price-sheet", help="调价表页签；默认按表头自动识别")
    parser.add_argument("--min-price", type=float, default=30, help="保留的最低价格，默认 30")
    parser.add_argument("--dry-run", action="store_true", help="只预检匹配情况，不备份、不修改文件")
    parser.add_argument("--warn-unmatched-rate", type=float, default=0.9, help="未匹配率达到该比例时警告，默认 0.9")
    parser.add_argument("--max-unmatched-rate", type=float, help="未匹配率超过该比例时停止；默认不阻止")
    args = parser.parse_args()
    if args.min_price < 0:
        raise SystemExit("--min-price 不能小于 0")
    if not 0 <= args.warn_unmatched_rate <= 1:
        raise SystemExit("--warn-unmatched-rate 必须在 0 到 1 之间")
    if args.max_unmatched_rate is not None and not 0 <= args.max_unmatched_rate <= 1:
        raise SystemExit("--max-unmatched-rate 必须在 0 到 1 之间")
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"工作根目录不存在: {root}")
    price_file = resolve_price_file(root, args.price_xlsx)
    prices, price_sheet = load_prices(price_file, args.price_sheet)
    targets = sorted(
        folder / f"{folder.name}.xlsx"
        for folder in root.glob("TK-*") if folder.is_dir() and (folder / f"{folder.name}.xlsx").is_file()
    )
    if not targets:
        raise SystemExit(f"未找到 TK-* 目录中的合并工作簿，请先运行 tk_merge.py: {root}")
    log(f"[调价表] {price_file}，页签={price_sheet}，有效映射={len(prices)}，最低价格={args.min_price:g}")
    analyses: dict[Path, dict[str, Any]] = {}
    all_present_skus: set[str] = set()
    blocked: list[str] = []
    for path in targets:
        stats = analyze(path, prices, args.min_price)
        analyses[path] = stats
        all_present_skus.update(stats["present_skus"])
        rate = stats["unmatched_rate"]
        log(
            f"[预检] {path.parent.name}: 总行={stats['total']} 匹配={stats['matched']} "
            f"未匹配={stats['unmatched']}({rate:.1%}) 低价={stats['low']} 预计剩余={stats['remaining']}"
        )
        if rate >= args.warn_unmatched_rate:
            log(f"  [警告] 未匹配率 {rate:.1%} 达到警告阈值 {args.warn_unmatched_rate:.1%}", error=True)
        if args.max_unmatched_rate is not None and rate > args.max_unmatched_rate:
            blocked.append(f"{path.parent.name}={rate:.1%}")
    unused = set(prices) - all_present_skus
    total_pre = sum(int(item["total"]) for item in analyses.values())
    total_unmatched = sum(int(item["unmatched"]) for item in analyses.values())
    total_remaining = sum(int(item["remaining"]) for item in analyses.values())
    log(
        f"[预检汇总] 店铺={len(targets)} 总行={total_pre} 未匹配={total_unmatched}"
        f"({total_unmatched / total_pre:.1%}) 预计剩余={total_remaining} 调价表未出现SKU={len(unused)}"
        if total_pre else f"[预检汇总] 店铺={len(targets)} 总行=0"
    )
    if blocked:
        raise SystemExit(
            "未匹配率超过 --max-unmatched-rate，已在写入前停止: " + ", ".join(blocked)
        )
    if args.dry_run:
        log("\n只读预检完成：未创建备份，未修改任何工作簿")
        return 0
    failures: list[str] = []
    total_written = total_unmatched = total_low = total_remaining = 0
    started = time.perf_counter()
    for path in targets:
        log(f"[处理] {path.parent.name}/{path.name}")
        try:
            stats = process(path, prices, args.min_price)
            total_written += int(stats["written"])
            total_unmatched += int(stats["unmatched"])
            total_low += int(stats["low"])
            total_remaining += int(stats["remaining"])
            log(
                f"  [完成] 清空={stats['cleared']} 写入={stats['written']} "
                f"未匹配删除={stats['unmatched']} 低价删除={stats['low']} "
                f"剩余={stats['remaining']} 耗时={stats['seconds']:.1f}秒 核验=通过"
            )
        except Exception as exc:
            failures.append(f"{path}: {exc}")
            log(f"  [失败] {exc}", error=True)
    if failures:
        log("\n失败文件:", error=True)
        for item in failures:
            log(f"- {item}", error=True)
        return 1
    log(
        f"\n全部 TK 文件调价并核验通过：店铺={len(targets)} 写入={total_written} "
        f"未匹配删除={total_unmatched} 低价删除={total_low} 剩余={total_remaining} "
        f"总耗时={time.perf_counter() - started:.1f}秒"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
