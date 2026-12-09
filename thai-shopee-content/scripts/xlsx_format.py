"""Format the fixed four-sheet Thai listing workbook before saving."""

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from workbook_schema import CHINESE_FONT, COLORS, KEYWORD_COLORS, ROW_HEIGHTS, THAI_FONT, WIDTHS

THIN = Side(style="thin", color=COLORS["border"])
DATA_BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEADER_SIDE = Side(style="medium", color=COLORS["header"])
HEADER_BORDER = Border(left=HEADER_SIDE, right=HEADER_SIDE, top=HEADER_SIDE, bottom=HEADER_SIDE)


def _has_thai(value):
    return any("\u0E00" <= ch <= "\u0E7F" for ch in str(value or ""))


def _empty(value):
    return value is None or (isinstance(value, str) and not value.strip())


def apply_format(wb):
    for ws in wb.worksheets:
        while ws.max_row > 1 and all(_empty(ws.cell(ws.max_row, c).value) for c in range(1, ws.max_column + 1)):
            ws.delete_rows(ws.max_row)
        for cell in ws[1]:
            cell.font = Font(name=CHINESE_FONT, size=11, bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor=COLORS["header"])
            cell.border = HEADER_BORDER
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for row in ws.iter_rows(min_row=2):
            fill = PatternFill("solid", fgColor=COLORS["even"] if row[0].row % 2 == 0 else COLORS["odd"])
            for cell in row:
                cell.font = Font(name=THAI_FONT if _has_thai(cell.value) else CHINESE_FONT, size=10)
                cell.fill, cell.border = fill, DATA_BORDER
                cell.alignment = Alignment(horizontal="center" if cell.column == 1 else "left", vertical="top", wrap_text=True)
        if ws.title == "泰文关键词":
            for row in range(2, ws.max_row + 1):
                value = str(ws.cell(row, 4).value or "")
                for marker, color in KEYWORD_COLORS.items():
                    if marker in value:
                        ws.cell(row, 4).fill = PatternFill("solid", fgColor=color)
                        break
        if ws.title == "商品详情页":
            for merged in ws.merged_cells.ranges:
                if merged.min_col == merged.max_col == 4:
                    anchor = ws.cell(merged.min_row, 4)
                    anchor.fill = PatternFill("solid", fgColor=COLORS["merge"])
                    anchor.border = HEADER_BORDER
        for column, width in WIDTHS.get(ws.title, {}).items():
            ws.column_dimensions[column].width = width
        ws.row_dimensions[1].height = 28
        for row in range(2, ws.max_row + 1):
            base = ROW_HEIGHTS.get(ws.title, 22)
            lines = max(str(ws.cell(row, c).value or "").count("\n") + 1 for c in range(1, ws.max_column + 1))
            ws.row_dimensions[row].height = max(base, min(90, 15 * lines))
