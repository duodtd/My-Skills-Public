#!/usr/bin/env python3
"""Merge each TK-* folder's exported XLSX files into one formatted workbook."""

from __future__ import annotations

import argparse
import copy
import hashlib
import os
import shutil
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

import openpyxl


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


def copy_cell(src, dst) -> None:
    dst.value = src.value
    if src.has_style:
        # Copy components so cross-workbook style registries remain valid.
        dst.font = copy.copy(src.font)
        dst.fill = copy.copy(src.fill)
        dst.border = copy.copy(src.border)
        dst.alignment = copy.copy(src.alignment)
        dst.protection = copy.copy(src.protection)
        dst.number_format = src.number_format
    dst.hyperlink = copy.copy(src.hyperlink)
    dst.comment = copy.copy(src.comment)


def source_files(folder: Path, output: Path) -> list[Path]:
    return sorted(
        p for p in folder.glob("*.xlsx")
        if p != output
        and not p.name.startswith("~$")
        and "_backup" not in p.stem.lower()
        and ".codex_tmp" not in p.name
    )


def backup_once(path: Path) -> Path | None:
    """Back up the current output without duplicating identical backups."""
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


def vertical_a1_merge(ws):
    for merged in ws.merged_cells.ranges:
        if merged.min_row == 1 and merged.min_col == 1 and merged.max_col == 1:
            return str(merged)
    return None


def append_workbook(target_ws, source_path: Path) -> int:
    source_wb = openpyxl.load_workbook(source_path, data_only=False)
    try:
        source_ws = source_wb[source_wb.sheetnames[0]]
        appended = 0
        target_cols = max(target_ws.max_column, source_ws.max_column)
        target_row = target_ws.max_row
        for source_row in range(2, source_ws.max_row + 1):
            values = [source_ws.cell(source_row, col).value for col in range(2, source_ws.max_column + 1)]
            if not any(value is not None and str(value).strip() for value in values):
                continue
            target_row += 1
            for col in range(2, target_cols + 1):
                if col <= source_ws.max_column:
                    copy_cell(source_ws.cell(source_row, col), target_ws.cell(target_row, col))
            if source_row in source_ws.row_dimensions:
                target_ws.row_dimensions[target_row] = copy.copy(source_ws.row_dimensions[source_row])
                target_ws.row_dimensions[target_row].index = target_row
            appended += 1
        return appended
    finally:
        source_wb.close()


def merge_shop(folder: Path) -> dict[str, int | float]:
    started = time.perf_counter()
    output = folder / f"{folder.name}.xlsx"
    sources = source_files(folder, output)
    if not sources:
        raise RuntimeError("没有可合并的源 xlsx")
    if output.exists():
        backup = backup_once(output)
        if backup:
            log(f"  [备份] {backup.name}")
        else:
            log("  [备份] 当前文件已有相同备份，跳过重复备份")

    tmp = folder / f".{folder.name}.codex_tmp.xlsx"
    if tmp.exists():
        tmp.unlink()
    shutil.copy2(sources[0], tmp)
    wb = openpyxl.load_workbook(tmp, data_only=False)
    try:
        ws = wb[wb.sheetnames[0]]
        if ws.max_column < 8:
            raise RuntimeError(f"基底列数不足，无法读取 F/H列: {sources[0].name}")
        merge_ref = vertical_a1_merge(ws)
        if merge_ref:
            ws.unmerge_cells(merge_ref)
        base_data_rows = max(0, ws.max_row - 1)
        appended = 0
        for source in sources[1:]:
            appended += append_workbook(ws, source)
        final_row = ws.max_row
        if merge_ref and final_row >= 2:
            ws.merge_cells(f"A1:A{final_row}")
        wb.save(tmp)
    finally:
        wb.close()
    try:
        check = openpyxl.load_workbook(tmp, data_only=False, read_only=True)
        try:
            check_ws = check[check.sheetnames[0]]
            expected = base_data_rows + appended
            actual = max(0, check_ws.max_row - 1)
            if actual != expected:
                raise RuntimeError(f"合并核验失败: 数据行 {actual} != 预期 {expected}")
        finally:
            check.close()
        os.replace(tmp, output)
    finally:
        if tmp.exists():
            tmp.unlink()
    return {
        "sources": len(sources),
        "base": base_data_rows,
        "appended": appended,
        "remaining": base_data_rows + appended,
        "seconds": time.perf_counter() - started,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="按店铺合并 TK/TikTok 导出工作簿")
    parser.add_argument("root", nargs="?", default=".", help="工作根目录，默认当前目录")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"工作根目录不存在: {root}")
    shops = sorted(p for p in root.glob("TK-*") if p.is_dir())
    if not shops:
        raise SystemExit(f"未找到 TK-* 店铺目录: {root}")
    failures: list[str] = []
    total_sources = 0
    total_rows = 0
    started = time.perf_counter()
    for folder in shops:
        log(f"[合并] {folder.name}")
        try:
            stats = merge_shop(folder)
            total_sources += int(stats["sources"])
            total_rows += int(stats["remaining"])
            log(
                f"  [完成] 源文件={stats['sources']} 基底数据行={stats['base']} "
                f"追加={stats['appended']} 合计={stats['remaining']} "
                f"耗时={stats['seconds']:.1f}秒 核验=通过"
            )
        except Exception as exc:
            failures.append(f"{folder}: {exc}")
            log(f"  [失败] {exc}", error=True)
    if failures:
        log("\n失败店铺:", error=True)
        for item in failures:
            log(f"- {item}", error=True)
        return 1
    log(
        f"\n全部 TK 店铺合并并核验通过：店铺={len(shops)} "
        f"源文件={total_sources} 数据行={total_rows} 总耗时={time.perf_counter() - started:.1f}秒"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
