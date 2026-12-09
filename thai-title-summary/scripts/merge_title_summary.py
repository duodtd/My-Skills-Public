# -*- coding: utf-8 -*-
"""合并盘货单批次中的泰文标题素材，并生成经过校验的汇总工作簿。"""

from __future__ import annotations

import argparse
import ctypes
import os
import re
import shutil
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


TITLE_SHEET = "泰文标题"
SOURCE_HEADER = ["序号", "泰文标题", "字符数", "关键词侧重", "中文翻译", "标题组成结构"]
SUMMARY_HEADER = ["产品编号", *SOURCE_HEADER]
BATCH_SUMMARY_HEADER = ["产品编号", "序号", "店铺名", *SOURCE_HEADER[1:]]
STATS_HEADER = ["产品编号", "素材文件名", "标题数量"]
ROOT_BASE_SUMMARY_HEADER = ["批次", *SUMMARY_HEADER]
ROOT_SUMMARY_HEADER = ["批次", "产品编号", "序号", "店铺名", "泰文标题", "字符数", "关键词侧重", "中文翻译", "标题组成结构"]
ROOT_STATS_HEADER = ["批次", *STATS_HEADER]
BATCH_STATS_HEADER = ["批次", "产品数", "标题数", "批次汇总文件"]
FILE_PATTERN = "*泰文上架素材.xlsx"
EXPECTED_TITLES = 20
PRODUCT_CODE_RE = re.compile(r"(?<!\d)\d+-\d+-\d+(?!\d)")
THAI_TEXT_RE = re.compile(r"[\u0E00-\u0E7F]")
STORE_TABLE_NAME = "店铺表.xlsx"

SUMMARY_NAVY = "1F4E78"
SUMMARY_ACCENT = "2F75B5"
SUMMARY_TEXT = "243447"
SUMMARY_MUTED = "657180"
SUMMARY_ALT = "F5F7FA"
SUMMARY_GROUP = "EAF1F8"
SUMMARY_TOTAL = "DCE6F1"
SUMMARY_LINE = "D7DEE8"

WIDTH_BY_HEADER = {
    "批次": 13,
    "产品编号": 14,
    "序号": 7,
    "店铺名": 14,
    "泰文标题": 52,
    "字符数": 9,
    "关键词侧重": 28,
    "中文翻译": 38,
    "标题组成结构": 32,
    "素材文件名": 42,
    "标题数量": 12,
    "产品数": 13,
    "标题数": 13,
    "批次汇总文件": 46,
}
CENTERED_HEADERS = {"批次", "产品编号", "序号", "店铺名", "字符数", "标题数量", "产品数", "标题数"}
WRAPPED_HEADERS = {"泰文标题", "关键词侧重", "中文翻译", "标题组成结构", "批次汇总文件"}


class ValidationError(Exception):
    """输入数据不满足生成完整汇总表所需的结构。"""

    def __init__(self, messages: Sequence[str]):
        self.messages = list(messages)
        super().__init__("；".join(self.messages))


@dataclass(frozen=True)
class SummaryResult:
    source_description: str
    product_count: int
    title_count: int
    warnings: tuple[str, ...]
    output_path: Path | None


@dataclass(frozen=True)
class RootSummaryResult:
    batch_count: int
    product_count: int
    title_count: int
    output_path: Path | None


def natural_key(value: str) -> tuple[object, ...]:
    """按数字片段自然排序，使 6-7-2 排在 6-7-10 前。"""
    return tuple(int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", value))


def _is_usable(path: Path) -> bool:
    name = path.name
    return not name.startswith("~$") and "标题汇总" not in name


def extract_product_code(path: Path) -> str:
    """优先从产品文件夹名提取编号，再从文件名提取；否则使用文件夹名。"""
    for candidate in (path.parent.name, path.name):
        match = PRODUCT_CODE_RE.search(candidate)
        if match:
            return match.group(0)
    return path.parent.name


def discover_source_files(batch_dir: Path) -> tuple[list[Path], str]:
    """定位源文件，并在标准「文档/产品文件夹」结构下强制一对一对应。"""
    doc_dir = batch_dir / "文档"
    if doc_dir.is_dir():
        product_dirs = sorted((path for path in doc_dir.iterdir() if path.is_dir()), key=lambda p: natural_key(p.name))
        errors: list[str] = []
        files: list[Path] = []

        if not product_dirs:
            errors.append(f"「{doc_dir}」下没有产品子文件夹")

        for product_dir in product_dirs:
            matches = sorted(
                (path for path in product_dir.glob(FILE_PATTERN) if path.is_file() and _is_usable(path)),
                key=lambda p: natural_key(p.name),
            )
            if not matches:
                errors.append(f"{product_dir.name}: 缺少 {FILE_PATTERN}")
            elif len(matches) > 1:
                names = "、".join(path.name for path in matches)
                errors.append(f"{product_dir.name}: 找到多个素材文件（{names}）")
            else:
                files.append(matches[0])

        if errors:
            raise ValidationError(errors)
        return files, "文档文件夹"

    files = sorted(
        (path for path in batch_dir.rglob(FILE_PATTERN) if path.is_file() and _is_usable(path)),
        key=lambda p: natural_key(str(p)),
    )
    if not files:
        raise ValidationError([f"在「{batch_dir}」中未找到 {FILE_PATTERN}"])
    return files, "批次目录递归扫描"


def _normalized_header(ws: openpyxl.worksheet.worksheet.Worksheet) -> list[object]:
    values = [ws.cell(1, column).value for column in range(1, len(SOURCE_HEADER) + 1)]
    return [value.strip() if isinstance(value, str) else value for value in values]


def read_title_sheet(path: Path) -> tuple[list[list[object]], list[str]]:
    """读取并验证单个「泰文标题」页，只返回 A:F 六列。"""
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    except Exception as exc:
        raise ValidationError([f"{path.parent.name}: 无法读取「{path.name}」（{exc}）"]) from exc

    try:
        if TITLE_SHEET not in workbook.sheetnames:
            raise ValidationError([f"{path.parent.name}: 缺少「{TITLE_SHEET}」页签"])

        worksheet = workbook[TITLE_SHEET]
        if worksheet.max_row is None or worksheet.max_column is None:
            # 部分由 WPS 生成的工作表不写 dimension 元数据；强制扫描一次边界。
            worksheet.calculate_dimension(force=True)
        actual_header = _normalized_header(worksheet)
        if actual_header != SOURCE_HEADER:
            raise ValidationError([f"{path.parent.name}: 「{TITLE_SHEET}」表头不符，实际为 {actual_header}"])

        if (worksheet.max_column or 0) > len(SOURCE_HEADER):
            for row in worksheet.iter_rows(
                min_row=1,
                min_col=len(SOURCE_HEADER) + 1,
                max_col=worksheet.max_column,
                values_only=True,
            ):
                if any(value is not None and value != "" for value in row):
                    raise ValidationError([f"{path.parent.name}: 「{TITLE_SHEET}」第 G 列以后存在额外数据"])

        rows: list[list[object]] = []
        errors: list[str] = []
        warnings: list[str] = []
        for row_number, raw_row in enumerate(
            worksheet.iter_rows(min_row=2, max_col=len(SOURCE_HEADER), values_only=True),
            start=2,
        ):
            row = list(raw_row)
            if not any(value is not None and value != "" for value in row):
                continue
            if any(isinstance(value, str) and value.startswith("=") for value in row):
                errors.append(f"{path.parent.name}: 第 {row_number} 行含公式，请先将公式转为值")
                continue
            if row[0] is None or row[0] == "":
                errors.append(f"{path.parent.name}: 第 {row_number} 行缺少序号")
            if row[1] is None or str(row[1]).strip() == "":
                errors.append(f"{path.parent.name}: 第 {row_number} 行缺少泰文标题")
            if row[1] is not None and str(row[1]).strip() != "" and row[2] not in (None, ""):
                try:
                    recorded_length = int(row[2])
                except (TypeError, ValueError):
                    warnings.append(f"{path.parent.name}: 第 {row_number} 行字符数不是整数")
                else:
                    actual_length = len(str(row[1]))
                    if recorded_length != actual_length:
                        warnings.append(
                            f"{path.parent.name}: 第 {row_number} 行字符数={recorded_length}，实际={actual_length}"
                        )
            rows.append(row)

        if errors:
            raise ValidationError(errors)
        if len(rows) != EXPECTED_TITLES:
            warnings.append(f"{path.parent.name}: 标题数={len(rows)}（应为 {EXPECTED_TITLES}）")
        return rows, warnings
    finally:
        workbook.close()


def collect_rows(batch_dir: Path) -> tuple[list[list[object]], list[list[object]], list[str], str]:
    files, source_description = discover_source_files(batch_dir)
    codes = [extract_product_code(path) for path in files]
    duplicates = sorted(code for code, count in Counter(codes).items() if count > 1)
    if duplicates:
        raise ValidationError([f"产品编号重复: {code}" for code in duplicates])

    indexed_files = sorted(zip(codes, files), key=lambda item: natural_key(item[0]))
    all_rows: list[list[object]] = []
    stats: list[list[object]] = []
    warnings: list[str] = []
    errors: list[str] = []

    for code, path in indexed_files:
        try:
            rows, file_warnings = read_title_sheet(path)
        except ValidationError as exc:
            errors.extend(exc.messages)
            continue
        all_rows.extend([[code, *row] for row in rows])
        stats.append([code, path.name, len(rows)])
        warnings.extend(file_warnings)

    if errors:
        raise ValidationError(errors)
    return all_rows, stats, warnings, source_description


def _is_thai_text(value: object) -> bool:
    return value is not None and bool(THAI_TEXT_RE.search(str(value)))


def _style_table(worksheet: openpyxl.worksheet.worksheet.Worksheet) -> None:
    """直接应用标题汇总的现代简洁排版，不依赖二次美化。"""
    headers = {
        str(worksheet.cell(1, column).value).strip(): column
        for column in range(1, worksheet.max_column + 1)
        if worksheet.cell(1, column).value is not None
    }
    is_title_sheet = "泰文标题" in headers
    group_column = headers.get("产品编号") if is_title_sheet else None
    batch_column = headers.get("批次") if is_title_sheet else None
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    worksheet.sheet_view.showGridLines = False
    worksheet.sheet_view.zoomScale = 90
    worksheet.sheet_properties.tabColor = SUMMARY_ACCENT
    worksheet.sheet_properties.pageSetUpPr.fitToPage = True
    worksheet.page_setup.orientation = "landscape"
    worksheet.page_setup.fitToWidth = 1
    worksheet.page_setup.fitToHeight = 0
    if is_title_sheet:
        worksheet.freeze_panes = f"{get_column_letter(headers['泰文标题'])}2"
    elif "批次" in headers and "产品编号" in headers:
        worksheet.freeze_panes = "C2"
    else:
        worksheet.freeze_panes = "B2"
    worksheet.auto_filter.ref = f"A1:{get_column_letter(worksheet.max_column)}{worksheet.max_row}"

    worksheet.row_dimensions[1].height = 27
    for column in range(1, worksheet.max_column + 1):
        header = str(worksheet.cell(1, column).value or "").strip()
        cell = worksheet.cell(1, column)
        cell.fill = PatternFill("solid", fgColor=SUMMARY_NAVY)
        cell.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        cell.alignment = center
        cell.border = Border(bottom=Side(style="medium", color=SUMMARY_NAVY))
        worksheet.column_dimensions[get_column_letter(column)].width = WIDTH_BY_HEADER[header]

    previous_group: object = object()
    for row_number in range(2, worksheet.max_row + 1):
        if group_column and batch_column:
            group_value = (
                worksheet.cell(row_number, batch_column).value,
                worksheet.cell(row_number, group_column).value,
            )
        else:
            group_value = worksheet.cell(row_number, group_column).value if group_column else None
        is_group_start = group_column is not None and group_value != previous_group
        is_total = worksheet.cell(row_number, 1).value == "合计"
        fill_color = (
            SUMMARY_TOTAL
            if is_total
            else SUMMARY_GROUP
            if is_group_start
            else SUMMARY_ALT
            if row_number % 2 == 0
            else "FFFFFF"
        )
        worksheet.row_dimensions[row_number].height = 46 if is_title_sheet else 25 if "产品数" in headers else 23

        for column in range(1, worksheet.max_column + 1):
            header = str(worksheet.cell(1, column).value or "").strip()
            cell = worksheet.cell(row_number, column)
            is_key = header == "产品编号"
            cell.fill = PatternFill("solid", fgColor=fill_color)
            cell.font = Font(
                name="Tahoma" if _is_thai_text(cell.value) else "Calibri",
                size=10,
                color=SUMMARY_MUTED if is_key else SUMMARY_TEXT,
                bold=is_total or (is_group_start and is_key),
            )
            cell.alignment = Alignment(
                horizontal="center" if header in CENTERED_HEADERS else "left",
                vertical="center",
                wrap_text=header in WRAPPED_HEADERS,
            )
            cell.border = Border(
                top=Side(style="medium", color=SUMMARY_ACCENT) if is_group_start else Side(style=None),
                bottom=Side(style="thin", color=SUMMARY_LINE),
            )
            if header in {"序号", "字符数", "标题数量"}:
                cell.number_format = "0"
            elif header in {"产品数", "标题数"}:
                cell.number_format = "#,##0"

        if group_column:
            previous_group = group_value


def build_workbook(all_rows: Sequence[Sequence[object]], stats: Sequence[Sequence[object]]) -> openpyxl.Workbook:
    workbook = openpyxl.Workbook()
    summary = workbook.active
    summary.title = "泰文标题汇总"
    summary.append(SUMMARY_HEADER)
    for row in all_rows:
        summary.append(list(row))

    statistics = workbook.create_sheet("产品统计")
    statistics.append(STATS_HEADER)
    for row in stats:
        statistics.append(list(row))
    _style_table(statistics)
    add_batch_store_column_after_generation(workbook)
    return workbook


def store_name_for_sequence(value: object, store_map: dict[int, str | None] | None = None) -> str | None:
    """只使用当前店铺表映射；生成阶段没有映射时保持空白。"""
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    if isinstance(value, str) and value.strip() != str(number):
        return None
    return (store_map or {}).get(number)


def add_batch_store_column_after_generation(
    workbook: openpyxl.Workbook, store_map: dict[int, str | None] | None = None,
) -> None:
    """批次表生成后统一补 C 列店铺名；再次执行只刷新值，不重复插列。"""
    if workbook.sheetnames != ["泰文标题汇总", "产品统计"]:
        raise ValidationError([f"批次店铺列后处理前页签异常: {workbook.sheetnames}"])
    summary = workbook["泰文标题汇总"]
    header = [cell.value for cell in summary[1]]
    if header == SUMMARY_HEADER:
        summary.insert_cols(3)
        summary.cell(1, 3).value = "店铺名"
    elif header != BATCH_SUMMARY_HEADER:
        raise ValidationError([f"批次店铺列后处理前表头异常: {header}"])
    for row_number in range(2, summary.max_row + 1):
        summary.cell(row_number, 3).value = store_name_for_sequence(summary.cell(row_number, 2).value, store_map)
    _style_table(summary)


def discover_batch_summaries(root_dir: Path) -> list[tuple[str, Path]]:
    """只读取根目录直属批次文件夹内的标准批次汇总文件。"""
    summaries: list[tuple[str, Path]] = []
    for batch_dir in sorted((path for path in root_dir.iterdir() if path.is_dir()), key=lambda p: natural_key(p.name)):
        summary_path = batch_dir / f"{batch_dir.name}_泰文标题汇总.xlsx"
        if summary_path.is_file() and not summary_path.name.startswith("~$"):
            summaries.append((batch_dir.name, summary_path))
    if not summaries:
        raise ValidationError([f"在「{root_dir}」的直属批次文件夹中未找到 *_泰文标题汇总.xlsx"])
    return summaries


def _read_exact_rows(
    worksheet: openpyxl.worksheet.worksheet.Worksheet,
    expected_header: Sequence[str],
    context: str,
) -> list[list[object]]:
    actual_header = [worksheet.cell(1, column).value for column in range(1, len(expected_header) + 1)]
    if actual_header != list(expected_header):
        raise ValidationError([f"{context}: 表头不符，实际为 {actual_header}"])
    if worksheet.max_column != len(expected_header):
        raise ValidationError([f"{context}: 列数={worksheet.max_column}，预期={len(expected_header)}"])

    rows: list[list[object]] = []
    for row_number, raw_row in enumerate(
        worksheet.iter_rows(min_row=2, max_col=len(expected_header), values_only=True),
        start=2,
    ):
        row = list(raw_row)
        if not any(value not in (None, "") for value in row):
            continue
        if any(isinstance(value, str) and value.startswith("=") for value in row):
            raise ValidationError([f"{context}: 第 {row_number} 行含公式，请先将公式转为值"])
        rows.append(row)
    return rows


def read_batch_summary(path: Path, batch_name: str) -> tuple[list[list[object]], list[list[object]]]:
    """读取批次汇总并核对产品统计与标题明细是否一致。"""
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    except Exception as exc:
        raise ValidationError([f"{batch_name}: 无法读取「{path.name}」（{exc}）"]) from exc

    try:
        required = ["泰文标题汇总", "产品统计"]
        missing = [sheet_name for sheet_name in required if sheet_name not in workbook.sheetnames]
        if missing:
            raise ValidationError([f"{batch_name}: 缺少页签：{'、'.join(missing)}"])
        summary = workbook["泰文标题汇总"]
        # 兼容旧七列表和新八列表；统一去掉店铺列后交给根目录后处理。
        if summary.cell(1, 3).value == "店铺名":
            stored_rows = _read_exact_rows(summary, BATCH_SUMMARY_HEADER, f"{batch_name}/泰文标题汇总")
            title_rows = [[*row[:2], *row[3:]] for row in stored_rows]
        else:
            title_rows = _read_exact_rows(summary, SUMMARY_HEADER, f"{batch_name}/泰文标题汇总")
        stats_rows = _read_exact_rows(workbook["产品统计"], STATS_HEADER, f"{batch_name}/产品统计")

        title_counts = Counter(str(row[0]).strip() for row in title_rows if row[0] not in (None, ""))
        stats_counts: dict[str, int] = {}
        errors: list[str] = []
        for row_number, row in enumerate(stats_rows, start=2):
            code = str(row[0]).strip() if row[0] not in (None, "") else ""
            if not code:
                errors.append(f"{batch_name}/产品统计: 第 {row_number} 行缺少产品编号")
                continue
            if code in stats_counts:
                errors.append(f"{batch_name}/产品统计: 产品编号重复：{code}")
                continue
            try:
                stats_counts[code] = int(row[2])
            except (TypeError, ValueError):
                errors.append(f"{batch_name}/产品统计: {code} 的标题数量不是整数")
        if dict(title_counts) != stats_counts:
            errors.append(f"{batch_name}: 标题明细与产品统计数量不一致")
        if errors:
            raise ValidationError(errors)
        return title_rows, stats_rows
    finally:
        workbook.close()


def collect_root_rows(
    root_dir: Path,
) -> tuple[list[list[object]], list[list[object]], list[list[object]]]:
    title_rows: list[list[object]] = []
    product_rows: list[list[object]] = []
    batch_rows: list[list[object]] = []
    errors: list[str] = []

    for batch_name, path in discover_batch_summaries(root_dir):
        try:
            batch_titles, batch_stats = read_batch_summary(path, batch_name)
        except ValidationError as exc:
            errors.extend(exc.messages)
            continue
        for row in batch_titles:
            # 标题合并阶段只复制批次汇总原始列；店铺名在工作簿完整生成后统一插入。
            title_rows.append([batch_name, *row])
        product_rows.extend([[batch_name, *row] for row in batch_stats])
        batch_rows.append([batch_name, len(batch_stats), len(batch_titles), f"{batch_name}\\{path.name}"])

    if errors:
        raise ValidationError(errors)
    return title_rows, product_rows, batch_rows


def build_root_workbook_base(
    title_rows: Sequence[Sequence[object]],
    product_rows: Sequence[Sequence[object]],
    batch_rows: Sequence[Sequence[object]],
) -> openpyxl.Workbook:
    """先完整生成不含店铺列的根目录总汇总工作簿。"""
    workbook = openpyxl.Workbook()
    summary = workbook.active
    summary.title = "泰文标题总汇总"
    summary.append(ROOT_BASE_SUMMARY_HEADER)
    for row in title_rows:
        summary.append(list(row))

    products = workbook.create_sheet("产品统计总汇总")
    products.append(ROOT_STATS_HEADER)
    for row in product_rows:
        products.append(list(row))

    batches = workbook.create_sheet("批次统计")
    batches.append(BATCH_STATS_HEADER)
    for row in batch_rows:
        batches.append(list(row))
    batches.append(["合计", len(product_rows), len(title_rows), None])
    return workbook


def add_store_column_after_generation(
    workbook: openpyxl.Workbook, store_map: dict[int, str | None] | None = None,
) -> None:
    """在根目录工作簿全部生成后插入 D 列店铺名，并完成最终排版。"""
    expected_sheets = ["泰文标题总汇总", "产品统计总汇总", "批次统计"]
    if workbook.sheetnames != expected_sheets:
        raise ValidationError([f"店铺列后处理前页签异常: {workbook.sheetnames}"])

    summary = workbook["泰文标题总汇总"]
    actual_header = [cell.value for cell in summary[1]]
    if actual_header == ROOT_BASE_SUMMARY_HEADER:
        summary.insert_cols(4, 1)
        summary.cell(1, 4).value = "店铺名"
    elif actual_header != ROOT_SUMMARY_HEADER:
        raise ValidationError([f"店铺列后处理前表头异常: {actual_header}"])
    for row_number in range(2, summary.max_row + 1):
        summary.cell(row_number, 4).value = store_name_for_sequence(summary.cell(row_number, 3).value, store_map)

    _style_table(summary)
    _style_table(workbook["产品统计总汇总"])
    _style_table(workbook["批次统计"])


def build_root_workbook(
    title_rows: Sequence[Sequence[object]],
    product_rows: Sequence[Sequence[object]],
    batch_rows: Sequence[Sequence[object]],
) -> openpyxl.Workbook:
    workbook = build_root_workbook_base(title_rows, product_rows, batch_rows)
    add_store_column_after_generation(workbook)
    return workbook


def _color_ends_with(value: object, expected: str) -> bool:
    return isinstance(value, str) and value.upper().endswith(expected)


def _verify_modern_style(
    summary: openpyxl.worksheet.worksheet.Worksheet,
    statistics: openpyxl.worksheet.worksheet.Worksheet,
    expected_titles: int,
) -> None:
    checks = [
        (_color_ends_with(summary["A1"].fill.fgColor.rgb, SUMMARY_NAVY), "汇总表头底色异常"),
        (summary["A1"].font.name == "Calibri" and summary["A1"].font.bold, "汇总表头字体异常"),
        (str(summary.freeze_panes) == "D2", "汇总冻结窗格异常"),
        (str(statistics.freeze_panes) == "B2", "统计冻结窗格异常"),
        (summary.sheet_view.showGridLines is False, "汇总网格线未隐藏"),
        (statistics.sheet_view.showGridLines is False, "统计网格线未隐藏"),
        (summary.row_dimensions[1].height == 27, "汇总表头行高异常"),
        (statistics.row_dimensions[1].height == 27, "统计表头行高异常"),
        (summary.column_dimensions["C"].width == 14, "批次店铺名列宽异常"),
        (summary.column_dimensions["D"].width == 52, "泰文标题列宽异常"),
        (statistics.column_dimensions["B"].width == 42, "素材文件名列宽异常"),
    ]
    if expected_titles:
        checks.extend(
            [
                (summary.row_dimensions[2].height == 46, "标题数据行高异常"),
                (_color_ends_with(summary["A2"].fill.fgColor.rgb, SUMMARY_GROUP), "产品分组底色异常"),
                (summary["A2"].border.top.style == "medium", "产品分组线异常"),
                (summary["D2"].font.name == "Tahoma", "泰文标题字体异常"),
            ]
        )
    errors = [message for passed, message in checks if not passed]
    if errors:
        raise ValidationError(errors)


def verify_output(
    path: Path, expected_products: int, expected_titles: int,
    store_map: dict[int, str | None] | None = None,
) -> None:
    workbook = openpyxl.load_workbook(path, read_only=False, data_only=False)
    try:
        if workbook.sheetnames != ["泰文标题汇总", "产品统计"]:
            raise ValidationError([f"输出页签异常: {workbook.sheetnames}"])
        summary = workbook["泰文标题汇总"]
        statistics = workbook["产品统计"]
        summary_header = [summary.cell(1, column).value for column in range(1, 9)]
        stats_header = [statistics.cell(1, column).value for column in range(1, 4)]
        if summary_header != BATCH_SUMMARY_HEADER:
            raise ValidationError([f"输出汇总表头异常: {summary_header}"])
        if stats_header != STATS_HEADER:
            raise ValidationError([f"输出统计表头异常: {stats_header}"])
        if summary.max_row - 1 != expected_titles:
            raise ValidationError([f"输出标题数={summary.max_row - 1}，预期={expected_titles}"])
        if statistics.max_row - 1 != expected_products:
            raise ValidationError([f"输出产品数={statistics.max_row - 1}，预期={expected_products}"])
        if summary.max_column != len(BATCH_SUMMARY_HEADER):
            raise ValidationError([f"输出汇总列数={summary.max_column}，预期={len(BATCH_SUMMARY_HEADER)}"])
        for row_number in range(2, summary.max_row + 1):
            if summary.cell(row_number, 3).value != store_name_for_sequence(summary.cell(row_number, 2).value, store_map):
                raise ValidationError([f"批次汇总第 {row_number} 行店铺名映射异常"])
        _verify_modern_style(summary, statistics, expected_titles)
    finally:
        workbook.close()


def verify_root_output(
    path: Path, expected_batches: int, expected_products: int, expected_titles: int,
    store_map: dict[int, str | None] | None = None,
) -> None:
    workbook = openpyxl.load_workbook(path, read_only=False, data_only=False)
    try:
        expected_sheets = ["泰文标题总汇总", "产品统计总汇总", "批次统计"]
        if workbook.sheetnames != expected_sheets:
            raise ValidationError([f"根目录输出页签异常: {workbook.sheetnames}"])
        summary = workbook["泰文标题总汇总"]
        products = workbook["产品统计总汇总"]
        batches = workbook["批次统计"]
        errors: list[str] = []

        summary_header = [summary.cell(1, column).value for column in range(1, len(ROOT_SUMMARY_HEADER) + 1)]
        product_header = [products.cell(1, column).value for column in range(1, len(ROOT_STATS_HEADER) + 1)]
        batch_header = [batches.cell(1, column).value for column in range(1, len(BATCH_STATS_HEADER) + 1)]
        if summary_header != ROOT_SUMMARY_HEADER:
            errors.append(f"根目录汇总表头异常: {summary_header}")
        if product_header != ROOT_STATS_HEADER:
            errors.append(f"根目录产品统计表头异常: {product_header}")
        if batch_header != BATCH_STATS_HEADER:
            errors.append(f"根目录批次统计表头异常: {batch_header}")
        if summary.max_row - 1 != expected_titles:
            errors.append(f"根目录输出标题数={summary.max_row - 1}，预期={expected_titles}")
        if products.max_row - 1 != expected_products:
            errors.append(f"根目录输出产品数={products.max_row - 1}，预期={expected_products}")
        if batches.max_row - 2 != expected_batches:
            errors.append(f"根目录输出批次数={batches.max_row - 2}，预期={expected_batches}")
        if summary.max_column != len(ROOT_SUMMARY_HEADER):
            errors.append(f"根目录汇总列数={summary.max_column}，预期={len(ROOT_SUMMARY_HEADER)}")

        for row_number in range(2, summary.max_row + 1):
            expected_store = store_name_for_sequence(summary.cell(row_number, 3).value, store_map)
            actual_store = summary.cell(row_number, 4).value
            if actual_store != expected_store:
                errors.append(
                    f"根目录汇总第 {row_number} 行店铺名={actual_store!r}，预期={expected_store!r}"
                )
                if len(errors) >= 20:
                    break

        total_row = [batches.cell(batches.max_row, column).value for column in range(1, 5)]
        expected_total = ["合计", expected_products, expected_titles, None]
        if total_row != expected_total:
            errors.append(f"批次统计合计行异常: {total_row}")

        style_checks = [
            (_color_ends_with(summary["A1"].fill.fgColor.rgb, SUMMARY_NAVY), "根目录汇总表头底色异常"),
            (str(summary.freeze_panes) == "E2", "根目录汇总冻结窗格异常"),
            (str(products.freeze_panes) == "C2", "根目录产品统计冻结窗格异常"),
            (str(batches.freeze_panes) == "B2", "根目录批次统计冻结窗格异常"),
            (summary.sheet_view.showGridLines is False, "根目录汇总网格线未隐藏"),
            (summary.column_dimensions["D"].width == 14, "店铺名列宽异常"),
            (summary.column_dimensions["E"].width == 52, "根目录泰文标题列宽异常"),
        ]
        if expected_titles:
            style_checks.extend(
                [
                    (summary.row_dimensions[2].height == 46, "根目录标题数据行高异常"),
                    (summary["E2"].font.name == "Tahoma", "根目录泰文标题字体异常"),
                ]
            )
        errors.extend(message for passed, message in style_checks if not passed)
        if errors:
            raise ValidationError(errors)
    finally:
        workbook.close()


def _copy_file_preserving_hidden(source_path: Path, output_path: Path) -> None:
    """覆盖 Windows 隐藏文件时临时清除隐藏属性，写入后再恢复。"""
    hidden_flag = 0x2
    invalid_attributes = 0xFFFFFFFF
    original_attributes: int | None = None
    kernel32 = None

    if os.name == "nt" and output_path.exists():
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
        kernel32.GetFileAttributesW.restype = ctypes.c_uint32
        kernel32.SetFileAttributesW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
        kernel32.SetFileAttributesW.restype = ctypes.c_int
        original_attributes = kernel32.GetFileAttributesW(str(output_path))
        if original_attributes == invalid_attributes:
            original_attributes = None
        elif original_attributes & hidden_flag:
            if not kernel32.SetFileAttributesW(str(output_path), original_attributes & ~hidden_flag):
                raise OSError(ctypes.get_last_error(), f"无法临时清除隐藏属性: {output_path}")

    try:
        shutil.copyfile(source_path, output_path)
    finally:
        if kernel32 is not None and original_attributes is not None and original_attributes & hidden_flag:
            current_attributes = kernel32.GetFileAttributesW(str(output_path))
            if current_attributes != invalid_attributes:
                kernel32.SetFileAttributesW(str(output_path), current_attributes | hidden_flag)


def _save_workbook_atomically(
    workbook: openpyxl.Workbook,
    output_path: Path,
    verifier: Callable[[Path], None],
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt" and str(output_path).startswith("\\\\"):
        descriptor, temporary_name = tempfile.mkstemp(suffix=".tmp.xlsx")
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        try:
            workbook.save(temporary_path)
            verifier(temporary_path)
            try:
                _copy_file_preserving_hidden(temporary_path, output_path)
            except PermissionError as exc:
                raise ValidationError(
                    [f"无法写入「{output_path}」；文件可能正被 WPS/Excel 占用，请关闭该文件后重试"]
                ) from exc
            # SMB 目标已由本地临时文件完成结构验证；避免复制后立即回读触发网络缓存长等待。
        finally:
            workbook.close()
            if temporary_path.exists():
                temporary_path.unlink()
        return

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{output_path.stem}_",
        suffix=".tmp.xlsx",
        dir=output_path.parent,
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    replaced = False
    try:
        workbook.save(temporary_path)
        verifier(temporary_path)
        try:
            os.replace(temporary_path, output_path)
            replaced = True
        except PermissionError as exc:
            raise ValidationError(
                [f"无法写入「{output_path}」；文件可能正被 WPS/Excel 占用，请关闭该文件后重试"]
            ) from exc
    finally:
        workbook.close()
        # 网络盘在重命名后可能短暂缓存旧路径；成功替换后不要再探测并删除旧路径。
        if not replaced and temporary_path.exists():
            temporary_path.unlink()


def save_workbook_atomically(
    workbook: openpyxl.Workbook,
    output_path: Path,
    expected_products: int,
    expected_titles: int,
    store_map: dict[int, str | None] | None = None,
) -> None:
    _save_workbook_atomically(
        workbook,
        output_path,
        lambda path: verify_output(path, expected_products, expected_titles, store_map),
    )


def save_root_workbook_atomically(
    workbook: openpyxl.Workbook,
    output_path: Path,
    expected_batches: int,
    expected_products: int,
    expected_titles: int,
    store_map: dict[int, str | None] | None = None,
) -> None:
    _save_workbook_atomically(
        workbook,
        output_path,
        lambda path: verify_root_output(path, expected_batches, expected_products, expected_titles, store_map),
    )


def generate_summary(batch_dir: Path, output_dir: Path | None = None, check_only: bool = False) -> SummaryResult:
    batch_dir = batch_dir.expanduser().resolve()
    if not batch_dir.is_dir():
        raise ValidationError([f"目录不存在: {batch_dir}"])
    if batch_dir.name == "文档":
        raise ValidationError([f"请输入批次根目录，不要输入「文档」目录: {batch_dir}"])

    all_rows, stats, warnings, source_description = collect_rows(batch_dir)
    output_path: Path | None = None
    if not check_only:
        resolved_output_dir = (output_dir or batch_dir).expanduser().resolve()
        output_path = resolved_output_dir / f"{batch_dir.name}_泰文标题汇总.xlsx"
        workbook = build_workbook(all_rows, stats)
        save_workbook_atomically(workbook, output_path, len(stats), len(all_rows))

    return SummaryResult(
        source_description=source_description,
        product_count=len(stats),
        title_count=len(all_rows),
        warnings=tuple(warnings),
        output_path=output_path,
    )


def generate_root_summary(
    root_dir: Path,
    output_dir: Path | None = None,
    check_only: bool = False,
) -> RootSummaryResult:
    root_dir = root_dir.expanduser().resolve()
    if not root_dir.is_dir():
        raise ValidationError([f"目录不存在: {root_dir}"])

    title_rows, product_rows, batch_rows = collect_root_rows(root_dir)
    output_path: Path | None = None
    if not check_only:
        resolved_output_dir = (output_dir or root_dir).expanduser().resolve()
        output_path = resolved_output_dir / f"{root_dir.name}_泰文标题总汇总.xlsx"
        workbook = build_root_workbook(title_rows, product_rows, batch_rows)
        save_root_workbook_atomically(
            workbook,
            output_path,
            len(batch_rows),
            len(product_rows),
            len(title_rows),
        )
    return RootSummaryResult(
        batch_count=len(batch_rows),
        product_count=len(product_rows),
        title_count=len(title_rows),
        output_path=output_path,
    )


def read_store_map(path: Path) -> dict[int, str | None]:
    """读取明确序号，允许不同序号使用同一店铺，禁止旧固定映射回退。"""
    if not path.is_file():
        raise ValidationError([f"店铺表不存在: {path}；店铺列尚未完成"])
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        candidates = []
        for sheet in workbook:
            header = [cell.value for cell in next(sheet.iter_rows(), ())]
            if "序号" in header and "店铺名" in header:
                if header.count("序号") != 1 or header.count("店铺名") != 1:
                    raise ValidationError([f"店铺表表头重复: {path} / {sheet.title}"])
                candidates.append((sheet, header.index("序号"), header.index("店铺名")))
        if len(candidates) != 1:
            raise ValidationError([f"店铺表必须恰有一个含「序号/店铺名」表头的工作表: {path}"])
        sheet, sequence_column, name_column = candidates[0]
        mapping: dict[int, str | None] = {}
        for row_number, row in enumerate(sheet.iter_rows(min_row=2), 2):
            sequence, name = row[sequence_column], row[name_column]
            value, store = sequence.value, name.value
            if value is None and store is None:
                continue
            context = f"{path} / {sheet.title} 第 {row_number} 行"
            if sequence.data_type in {"f", "e"} or name.data_type in {"f", "e"}:
                raise ValidationError([f"店铺表含公式或错误值: {context}"])
            try:
                number = int(value)
            except (TypeError, ValueError, OverflowError):
                raise ValidationError([f"店铺表序号必须为正整数: {context}"])
            if (isinstance(value, bool) or number <= 0
                    or (isinstance(value, float) and not value.is_integer())
                    or (isinstance(value, str) and value.strip() != str(number))):
                raise ValidationError([f"店铺表序号必须为正整数: {context}"])
            if number in mapping:
                raise ValidationError([f"店铺表序号重复 {number}: {context}"])
            if store is not None and not isinstance(store, str):
                raise ValidationError([f"店铺名必须为文本或空白: {context}"])
            mapping[number] = store if store and store.strip() else None
        if not mapping:
            raise ValidationError([f"店铺表没有有效序号: {path}"])
        return mapping
    finally:
        workbook.close()


def fill_store_columns(root_dir: Path, check_only: bool = False) -> list[Path]:
    """最后读取一次店铺表，统一更新已生成的批次表和总表。"""
    root_dir = root_dir.expanduser().resolve()
    mapping = read_store_map(root_dir / STORE_TABLE_NAME)
    targets = [path for _, path in discover_batch_summaries(root_dir)]
    root_path = root_dir / f"{root_dir.name}_泰文标题总汇总.xlsx"
    targets.append(root_path)
    prepared = []
    try:
        for path in targets:
            if not path.is_file():
                raise ValidationError([f"请先完成所有汇总表生成，缺少: {path}"])
            workbook = openpyxl.load_workbook(path, data_only=False)
            prepared.append((path, workbook))
            if path == root_path:
                add_store_column_after_generation(workbook, mapping)
                _read_exact_rows(workbook["泰文标题总汇总"], ROOT_SUMMARY_HEADER, str(path))
                _read_exact_rows(workbook["产品统计总汇总"], ROOT_STATS_HEADER, str(path))
                _read_exact_rows(workbook["批次统计"], BATCH_STATS_HEADER, str(path))
            else:
                read_batch_summary(path, path.parent.name)
                add_batch_store_column_after_generation(workbook, mapping)
        if not check_only:
            for path, workbook in prepared:
                if path == root_path:
                    save_root_workbook_atomically(
                        workbook, path, workbook["批次统计"].max_row - 2,
                        workbook["产品统计总汇总"].max_row - 1,
                        workbook["泰文标题总汇总"].max_row - 1, mapping,
                    )
                else:
                    save_workbook_atomically(
                        workbook, path, workbook["产品统计"].max_row - 1,
                        workbook["泰文标题汇总"].max_row - 1, mapping,
                    )
                print(f"店铺列已更新: {path}", flush=True)
        return targets
    finally:
        for _, workbook in prepared:
            workbook.close()


def generate_full_summary(root_dir: Path, check_only: bool = False) -> RootSummaryResult:
    """源素材 → 所有批次表 → 总表 → 读取店铺表并统一填店铺列。"""
    root_dir = root_dir.expanduser().resolve()
    if not root_dir.is_dir():
        raise ValidationError([f"目录不存在: {root_dir}"])
    batches = [path for path in root_dir.iterdir() if path.is_dir() and (
        (path / "文档").is_dir()
        or (path / f"{path.name}_泰文标题汇总.xlsx").is_file()
        or any(path.rglob(FILE_PATTERN))
    )]
    batches.sort(key=lambda path: natural_key(path.name))
    if not batches:
        raise ValidationError([f"未找到可汇总的批次: {root_dir}"])
    # 全部源数据先通过校验，再开始覆盖任何汇总表。
    collected = [(batch, collect_rows(batch)) for batch in batches]
    if check_only:
        read_store_map(root_dir / STORE_TABLE_NAME)
        return RootSummaryResult(len(batches), sum(len(data[1]) for _, data in collected),
                                 sum(len(data[0]) for _, data in collected), None)
    for batch, (rows, stats, warnings, _) in collected:
        for warning in warnings:
            print(f"警告: {batch.name}: {warning}", flush=True)
        path = batch / f"{batch.name}_泰文标题汇总.xlsx"
        save_workbook_atomically(build_workbook(rows, stats), path, len(stats), len(rows))
        print(f"批次汇总已生成（店铺列待填）: {path}", flush=True)
    result = generate_root_summary(root_dir)
    print(f"总汇总已生成（店铺列待填）: {result.output_path}", flush=True)
    fill_store_columns(root_dir)
    return result


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="合并并校验盘货单批次或根目录中的泰文标题")
    parser.add_argument("batch_dir", type=Path, help="批次根目录；使用 --combine-root 时为盘货单总根目录")
    parser.add_argument("output_dir", nargs="?", type=Path, help="可选输出目录，默认使用输入目录")
    parser.add_argument("--check-only", action="store_true", help="仅校验源文件，不生成汇总表")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--combine-root", action="store_true", help="仅生成总汇总，店铺列留空")
    modes.add_argument("--full-root", action="store_true", help="素材生成批次表及总表，最后按店铺表填列")
    modes.add_argument("--fill-stores", action="store_true", help="只按根目录店铺表更新已有各汇总表店铺列")
    args = parser.parse_args(argv)
    if args.output_dir and (args.full_root or args.fill_stores):
        parser.error("--full-root / --fill-stores 使用原目录，不支持第二个输出目录参数")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.fill_stores:
            targets = fill_store_columns(args.batch_dir, args.check_only)
            print(f"店铺列{'校验' if args.check_only else '处理'}完成: {len(targets)} 个汇总表")
            return 0
        if args.full_root:
            root_result = generate_full_summary(args.batch_dir, args.check_only)
        elif args.combine_root:
            root_result = generate_root_summary(args.batch_dir, args.output_dir, args.check_only)
        else:
            result = generate_summary(args.batch_dir, args.output_dir, args.check_only)
    except ValidationError as exc:
        print("错误:")
        for message in exc.messages:
            print(" -", message)
        return 2
    except Exception as exc:
        print(f"错误: 未预期失败（{exc}）")
        return 1

    if args.combine_root or args.full_root:
        print("数据来源: 产品上架素材全流程" if args.full_root else "数据来源: 根目录直属批次汇总表")
        print(f"批次数: {root_result.batch_count}")
        print(f"产品数: {root_result.product_count}")
        print(f"总标题数: {root_result.title_count}")
        output_path = root_result.output_path
    else:
        print(f"数据来源: {result.source_description}")
        print(f"产品数: {result.product_count}")
        print(f"总标题数: {result.title_count}")
        if result.warnings:
            print("警告:")
            for warning in result.warnings:
                print(" -", warning)
        output_path = result.output_path
    if args.check_only:
        print("校验完成: 未生成文件")
    else:
        print(f"已保存: {output_path}")
        if not args.full_root:
            print("店铺列暂为空；所有汇总生成后请对盘货单根目录执行 --fill-stores")
    return 0


if __name__ == "__main__":
    sys.exit(main())
