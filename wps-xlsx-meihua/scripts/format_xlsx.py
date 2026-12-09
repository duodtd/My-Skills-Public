# -*- coding: utf-8 -*-
"""
xlsx 表格排版美化脚本
对工具箱生成的 xlsx 文件进行专业排版美化
支持 WPS 和 Microsoft Office 双兼容

用法:
  py -X utf8 format_xlsx.py <文件路径或目录路径> [--preset 预设名]

预设:
  default       通用美化（默认）
  thai-listing  泰文上架素材专用
  title-summary 泰文标题汇总专用（现代简洁风格）
  import-table  批量导入表专用
  qc-report     质检报告专用（保留颜色标记）
"""

import sys
import os
import re
import argparse
from pathlib import Path

try:
    from openpyxl import load_workbook
    from openpyxl.styles import (
        Font, PatternFill, Alignment, Border, Side, NamedStyle
    )
    from openpyxl.utils import get_column_letter
except ImportError:
    print("ERROR: openpyxl 未安装，请执行: pip install openpyxl")
    sys.exit(1)


# ── 颜色常量（RGB，WPS/Office 双兼容） ──────────────────────────────
HEADER_BG = "1F4E79"       # 深蓝表头背景
HEADER_FG = "FFFFFF"       # 白色表头字体
ZEBRA_BG  = "D6E4F0"       # 斑马纹偶数行浅蓝
THAI_HEADER_BG = "2E75B6"  # 泰文素材表头（稍亮的蓝）
IMPORT_HEADER_BG = "1F4E79" # 导入表表头
QC_HEADER_BG = "1F4E79"    # 质检报告表头

# 质检报告保留色（不覆盖）
QC_CRITICAL_BG = "FF0000"  # 红
QC_ERROR_BG    = "FFA500"  # 橙
QC_WARNING_BG  = "FFFF00"  # 黄
QC_PASS_BG     = "92D050"  # 绿

# 边框
THIN_BORDER = Border(
    left=Side(style='thin'),
    right=Side(style='thin'),
    top=Side(style='thin'),
    bottom=Side(style='thin')
)

# 字体
FONT_HEADER = Font(name='Calibri', size=11, bold=True, color=HEADER_FG)
FONT_BODY   = Font(name='Calibri', size=11)
FONT_THAI   = Font(name='Tahoma', size=11)
FONT_THAI_HEADER = Font(name='Tahoma', size=11, bold=True, color=HEADER_FG)

# 对齐
ALIGN_HEADER = Alignment(horizontal='center', vertical='center', wrap_text=True)
ALIGN_BODY   = Alignment(vertical='center', wrap_text=True)
ALIGN_NUMBER = Alignment(horizontal='right', vertical='center')
ALIGN_CENTER = Alignment(horizontal='center', vertical='center', wrap_text=True)

# 填充
FILL_HEADER = PatternFill(start_color=HEADER_BG, end_color=HEADER_BG, fill_type='solid')
FILL_ZEBRA  = PatternFill(start_color=ZEBRA_BG, end_color=ZEBRA_BG, fill_type='solid')
FILL_NONE   = PatternFill(fill_type=None)

# 标题汇总现代风格
SUMMARY_NAVY = "1F4E78"
SUMMARY_ACCENT = "2F75B5"
SUMMARY_TEXT = "243447"
SUMMARY_MUTED = "657180"
SUMMARY_ALT = "F5F7FA"
SUMMARY_GROUP = "EAF1F8"
SUMMARY_TOTAL = "DCE6F1"
SUMMARY_LINE = "D7DEE8"


# ── 工具函数 ──────────────────────────────────────────────────────────

def is_thai_text(text):
    """检测是否包含泰文字符"""
    if not text:
        return False
    return bool(re.search(r'[\u0E00-\u0E7F]', str(text)))


def is_number_cell(value):
    """检测单元格是否为数字类型"""
    if value is None:
        return False
    return isinstance(value, (int, float))


def estimate_column_width(ws, col_idx, max_rows=100):
    """根据内容估算列宽"""
    max_len = 0
    for row_idx in range(1, min(ws.max_row + 1, max_rows + 1)):
        cell = ws.cell(row=row_idx, column=col_idx)
        if cell.value is not None:
            val = str(cell.value)
            # 泰文字符宽度系数 1.2
            if is_thai_text(val):
                char_len = len(val) * 1.2
            elif re.search(r'[\u4e00-\u9fff]', val):
                # 中文字符宽度系数 2.0
                char_len = len(val) * 2.0
            else:
                char_len = len(val)
            max_len = max(max_len, char_len)

    # 根据内容长度映射列宽
    if max_len <= 5:
        return 10
    elif max_len <= 15:
        return 16
    elif max_len <= 30:
        return 22
    elif max_len <= 50:
        return 40
    elif max_len <= 80:
        return 55
    else:
        return 70


def detect_preset(filename):
    """根据文件名自动检测预设"""
    name = os.path.basename(filename)
    if '泰文上架素材' in name:
        return 'thai-listing'
    elif '标题汇总' in name or '标题总汇总' in name:
        return 'title-summary'
    elif 'Import' in name or '导入表' in name:
        return 'import-table'
    elif '质检报告' in name or 'qc' in name.lower():
        return 'qc-report'
    else:
        return 'default'


def has_existing_fill(cell):
    """检测单元格是否已有背景色（非白色）"""
    if cell.fill and cell.fill.start_color and cell.fill.fill_type == 'solid':
        color = cell.fill.start_color.rgb
        if color and color not in ('00000000', 'FFFFFFFF', '0'):
            return True
    return False


def _remove_tables(ws):
    """标题汇总使用手动样式，避免 WPS 对 Table 样式的差异。"""
    for table_name in list(ws.tables.keys()):
        del ws.tables[table_name]


def beautify_title_summary_sheet(ws):
    """应用标题汇总专用的现代简洁排版。"""
    if not ws.max_row or not ws.max_column:
        return

    _remove_tables(ws)
    headers = {
        str(ws.cell(1, col).value).strip(): col
        for col in range(1, ws.max_column + 1)
        if ws.cell(1, col).value is not None
    }
    is_title_sheet = '泰文标题' in headers
    is_product_sheet = '素材文件名' in headers
    has_batch = '批次' in headers

    width_by_header = {
        '批次': 13,
        '产品编号': 14,
        '序号': 7,
        '泰文标题': 52,
        '字符数': 9,
        '关键词侧重': 28,
        '中文翻译': 38,
        '标题组成结构': 32,
        '素材文件名': 42,
        '标题数量': 12,
        '产品数': 13,
        '标题数': 13,
        '批次汇总文件': 46,
    }
    centered_headers = {
        '批次', '产品编号', '序号', '字符数', '标题数量', '产品数', '标题数'
    }
    numeric_headers = {'序号', '字符数', '标题数量', '产品数', '标题数'}

    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 90
    ws.sheet_properties.tabColor = SUMMARY_ACCENT
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
    if is_title_sheet:
        ws.freeze_panes = 'C2'
    elif is_product_sheet and has_batch:
        ws.freeze_panes = 'C2'
    elif is_product_sheet:
        ws.freeze_panes = 'B2'
    else:
        ws.freeze_panes = 'A2'

    ws.row_dimensions[1].height = 27
    for col in range(1, ws.max_column + 1):
        header = str(ws.cell(1, col).value or '').strip()
        cell = ws.cell(1, col)
        cell.fill = PatternFill('solid', fgColor=SUMMARY_NAVY)
        cell.font = Font(name='Calibri', size=11, bold=True, color='FFFFFF')
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = Border(bottom=Side(style='medium', color=SUMMARY_NAVY))
        ws.column_dimensions[get_column_letter(col)].width = width_by_header.get(
            header, estimate_column_width(ws, col)
        )

    group_col = None
    if has_batch:
        group_col = headers['批次']
    elif is_title_sheet and '产品编号' in headers:
        group_col = headers['产品编号']

    previous_group = object()
    for row in range(2, ws.max_row + 1):
        first_value = str(ws.cell(row, 1).value or '').strip()
        is_total = first_value == '合计'
        group_value = ws.cell(row, group_col).value if group_col else None
        is_group_start = group_col is not None and group_value != previous_group

        if is_total:
            fill_color = SUMMARY_TOTAL
        elif is_group_start:
            fill_color = SUMMARY_GROUP
        else:
            fill_color = SUMMARY_ALT if row % 2 == 0 else 'FFFFFF'

        ws.row_dimensions[row].height = 46 if is_title_sheet else (23 if is_product_sheet else 25)
        for col in range(1, ws.max_column + 1):
            header = str(ws.cell(1, col).value or '').strip()
            cell = ws.cell(row, col)
            thai = is_thai_text(cell.value)
            is_key = header in {'批次', '产品编号'}
            cell.fill = PatternFill('solid', fgColor=fill_color)
            cell.font = Font(
                name='Tahoma' if thai else 'Calibri',
                size=10,
                color=SUMMARY_MUTED if is_key else SUMMARY_TEXT,
                bold=is_total or (is_group_start and is_key),
            )
            cell.alignment = Alignment(
                horizontal='center' if header in centered_headers else 'left',
                vertical='center',
                wrap_text=header in {'泰文标题', '关键词侧重', '中文翻译', '标题组成结构', '批次汇总文件'},
            )
            cell.border = Border(
                top=Side(style='medium', color=SUMMARY_ACCENT) if (is_total or is_group_start) else Side(style=None),
                bottom=Side(style='thin', color=SUMMARY_LINE),
            )
            if header in numeric_headers:
                cell.number_format = '#,##0' if header in {'产品数', '标题数'} else '0'

        if group_col:
            previous_group = group_value


# ── 核心美化逻辑 ──────────────────────────────────────────────────────

def beautify_sheet(ws, preset='default', is_first_sheet=False):
    """
    美化单个工作表

    Args:
        ws: openpyxl worksheet 对象
        preset: 预设名称
        is_first_sheet: 是否是第一个Sheet（用于决定冻结窗格策略）
    """
    if preset == 'title-summary':
        beautify_title_summary_sheet(ws)
        return

    if ws.max_row is None or ws.max_row < 1:
        return

    max_row = ws.max_row
    max_col = ws.max_column

    if max_col is None or max_col < 1:
        return

    # ── 1. 表头行样式 ──────────────────────────────────────────────
    header_row = 1
    for col_idx in range(1, max_col + 1):
        cell = ws.cell(row=header_row, column=col_idx)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = ALIGN_HEADER
        cell.border = THIN_BORDER

    # ── 2. 数据区域样式 ────────────────────────────────────────────
    row_height = 18  # 默认行高

    # 泰文素材行高加大
    if preset == 'thai-listing':
        row_height = 20

    for row_idx in range(2, max_row + 1):
        # 设置行高
        ws.row_dimensions[row_idx].height = row_height

        for col_idx in range(1, max_col + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.border = THIN_BORDER

            # qc-report 预设：保留已有颜色标记
            if preset == 'qc-report' and has_existing_fill(cell):
                # 保留原有背景色，只设置边框和字体
                if is_number_cell(cell.value):
                    cell.alignment = ALIGN_NUMBER
                else:
                    cell.alignment = ALIGN_BODY
                continue

            # 斑马纹（qc-report 不添加）
            if preset != 'qc-report':
                if row_idx % 2 == 0:
                    cell.fill = FILL_ZEBRA
                else:
                    cell.fill = FILL_NONE

            # 字体选择
            cell_value = str(cell.value) if cell.value else ''
            if is_thai_text(cell_value):
                cell.font = FONT_THAI
            elif is_number_cell(cell.value):
                cell.font = FONT_BODY
                cell.alignment = ALIGN_NUMBER
                continue
            else:
                cell.font = FONT_BODY

            # 对齐方式
            cell.alignment = ALIGN_BODY

    # 表头行高
    ws.row_dimensions[1].height = 22

    # ── 3. 列宽自动调整 ────────────────────────────────────────────
    for col_idx in range(1, max_col + 1):
        width = estimate_column_width(ws, col_idx)
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = width

    # ── 4. 冻结窗格 ────────────────────────────────────────────────
    if max_col > 1:
        ws.freeze_panes = 'A2'  # 冻结首行
    else:
        ws.freeze_panes = 'A2'

    # ── 5. 自动筛选 ────────────────────────────────────────────────
    from openpyxl.worksheet.filters import AutoFilter
    from openpyxl.utils.cell import range_boundaries

    min_col, min_row, max_c, max_r = 1, 1, max_col, max_row
    filter_range = f"{get_column_letter(min_col)}{min_row}:{get_column_letter(max_c)}{max_r}"
    ws.auto_filter.ref = filter_range


def beautify_file(filepath, preset=None, output_suffix='_美化'):
    """
    美化单个 xlsx 文件

    Args:
        filepath: xlsx 文件路径
        preset: 预设名称，None 时自动检测
        output_suffix: 输出文件后缀

    Returns:
        (success: bool, output_path: str, message: str)
    """
    filepath = str(filepath)

    if not os.path.exists(filepath):
        return False, '', f'文件不存在: {filepath}'

    if not filepath.lower().endswith('.xlsx'):
        return False, '', f'非 xlsx 文件，跳过: {filepath}'

    # 跳过临时文件
    basename = os.path.basename(filepath)
    if basename.startswith('~$'):
        return False, '', f'临时文件，跳过: {filepath}'

    # 跳过已美化文件
    if output_suffix in basename:
        return False, '', f'已是美化文件，跳过: {filepath}'

    # 自动检测预设
    if preset is None:
        preset = detect_preset(filepath)

    try:
        wb = load_workbook(filepath)
    except PermissionError:
        return False, '', f'文件被锁定，跳过: {filepath}'
    except Exception as e:
        return False, '', f'打开失败: {filepath} ({e})'

    # 逐 Sheet 美化
    for idx, sheet_name in enumerate(wb.sheetnames):
        ws = wb[sheet_name]
        beautify_sheet(ws, preset=preset, is_first_sheet=(idx == 0))

    # 生成输出路径
    base, ext = os.path.splitext(filepath)
    output_path = f"{base}{output_suffix}{ext}"

    try:
        wb.save(output_path)
        return True, output_path, f'OK {basename} -> {os.path.basename(output_path)} [{preset}]'
    except PermissionError:
        return False, '', f'保存失败（文件被锁定）: {output_path}'
    except Exception as e:
        return False, '', f'保存失败: {output_path} ({e})'


def beautify_directory(dirpath, preset=None):
    """
    批量美化目录下所有 xlsx 文件

    Args:
        dirpath: 目录路径
        preset: 预设名称，None 时每个文件自动检测

    Returns:
        (success_count, fail_count, results_list)
    """
    dirpath = str(dirpath)
    results = []
    success = 0
    fail = 0

    # 递归扫描 xlsx 文件
    xlsx_files = []
    for root, dirs, files in os.walk(dirpath):
        for f in sorted(files):
            if f.lower().endswith('.xlsx') and not f.startswith('~$'):
                base_name = os.path.splitext(f)[0]
                if '_美化' not in base_name:
                    xlsx_files.append(os.path.join(root, f))

    if not xlsx_files:
        print(f"目录下未找到可处理的 xlsx 文件: {dirpath}")
        return 0, 0, []

    print(f"找到 {len(xlsx_files)} 个 xlsx 文件，开始美化...\n")

    for filepath in xlsx_files:
        file_preset = preset if preset else None  # None = 自动检测
        ok, out_path, msg = beautify_file(filepath, preset=file_preset)
        results.append(msg)
        if ok:
            success += 1
        else:
            fail += 1
        print(msg)

    print(f"\n美化完成: 共 {len(xlsx_files)} 个文件, 成功 {success}, 跳过/失败 {fail}")
    return success, fail, results


# ── 主入口 ────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description='xlsx 表格排版美化工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
预设说明:
  default       通用美化（深蓝表头+斑马纹+边框+冻结首行）
  thai-listing  泰文上架素材专用（Tahoma字体+加大行高）
  title-summary 泰文标题汇总专用（浅灰数据行+批次/产品分组+冻结关键列）
  import-table  批量导入表专用（31列优化+自动筛选）
  qc-report     质检报告专用（保留颜色标记，仅美化表头/边框/列宽）

示例:
  py format_xlsx.py report.xlsx
  py format_xlsx.py 标题汇总.xlsx --preset title-summary
  py format_xlsx.py report.xlsx --preset qc-report
  py format_xlsx.py ./products/
  py format_xlsx.py ./products/ --preset thai-listing
        """
    )
    parser.add_argument('path', help='xlsx 文件路径或目录路径')
    parser.add_argument('--preset', '-p',
                        choices=['default', 'thai-listing', 'title-summary', 'import-table', 'qc-report'],
                        default=None,
                        help='美化预设（默认自动检测）')

    args = parser.parse_args()
    target = args.path

    if os.path.isdir(target):
        beautify_directory(target, preset=args.preset)
    elif os.path.isfile(target):
        ok, out_path, msg = beautify_file(target, preset=args.preset)
        print(msg)
        if not ok:
            sys.exit(1)
    else:
        print(f"ERROR: 路径不存在: {target}")
        sys.exit(1)


if __name__ == '__main__':
    main()
