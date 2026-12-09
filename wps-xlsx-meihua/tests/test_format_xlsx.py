from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.table import Table


SCRIPT = Path(__file__).parents[1] / "scripts" / "format_xlsx.py"
SPEC = importlib.util.spec_from_file_location("format_xlsx", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


def create_summary_fixture(path: Path) -> None:
    workbook = Workbook()
    titles = workbook.active
    titles.title = "泰文标题总汇总"
    titles.append(["批次", "产品编号", "序号", "泰文标题", "字符数", "关键词侧重", "中文翻译", "标题组成结构"])
    titles.append(["20260727", "6-7-1", 1, "ชื่อสินค้า ทดสอบ", 16, "คีย์เวิร์ด", "测试商品", "核心词 + 功能词"])
    titles.append(["20260727", "6-7-1", 2, "ชื่อสินค้า รุ่นใหม่", 19, "คีย์เวิร์ด", "新款商品", "核心词 + 场景词"])
    titles.append(["20260810", "6-8-1", 1, "สินค้าอีกชิ้น", 12, "คีย์เวิร์ด", "另一商品", "核心词 + 材质词"])
    titles.add_table(Table(displayName="TitlesTable", ref="A1:H4"))

    products = workbook.create_sheet("产品统计总汇总")
    products.append(["批次", "产品编号", "素材文件名", "标题数量"])
    products.append(["20260727", "6-7-1", "6-7-1_泰文上架素材.xlsx", 20])
    products.append(["20260810", "6-8-1", "6-8-1_泰文上架素材.xlsx", 20])

    batches = workbook.create_sheet("批次统计")
    batches.append(["批次", "产品数", "标题数", "批次汇总文件"])
    batches.append(["20260727", 1, 20, "20260727\\汇总.xlsx"])
    batches.append(["20260810", 1, 20, "20260810\\汇总.xlsx"])
    batches.append(["合计", "=SUM(B2:B3)", "=SUM(C2:C3)", ""])
    workbook.save(path)
    workbook.close()


class FormatXlsxTests(unittest.TestCase):
    def test_detects_title_summary_preset(self) -> None:
        self.assertEqual(MODULE.detect_preset("批次_泰文标题汇总.xlsx"), "title-summary")
        self.assertEqual(MODULE.detect_preset("全部_泰文标题总汇总.xlsx"), "title-summary")

    def test_title_summary_style_preserves_data_and_formulas(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            source = Path(temporary_dir) / "000盘货单_泰文标题总汇总.xlsx"
            create_summary_fixture(source)

            ok, output_path, message = MODULE.beautify_file(source, output_suffix="_美化测试")

            self.assertTrue(ok, message)
            workbook = load_workbook(output_path, data_only=False)
            titles = workbook["泰文标题总汇总"]
            products = workbook["产品统计总汇总"]
            batches = workbook["批次统计"]

            self.assertEqual(titles.max_row, 4)
            self.assertEqual(products.max_row, 3)
            self.assertEqual(len(titles.tables), 0)
            self.assertTrue(titles["A1"].fill.fgColor.rgb.endswith(MODULE.SUMMARY_NAVY))
            self.assertTrue(titles["A2"].fill.fgColor.rgb.endswith(MODULE.SUMMARY_GROUP))
            self.assertTrue(titles["A3"].fill.fgColor.rgb.endswith("FFFFFF"))
            self.assertEqual(titles["D2"].font.name, "Tahoma")
            self.assertEqual(titles.freeze_panes, "C2")
            self.assertFalse(titles.sheet_view.showGridLines)
            self.assertEqual(titles.column_dimensions["D"].width, 52)
            self.assertEqual(titles.row_dimensions[2].height, 46)
            self.assertEqual(batches["B4"].value, "=SUM(B2:B3)")
            self.assertEqual(batches["C4"].value, "=SUM(C2:C3)")
            self.assertTrue(batches["A4"].fill.fgColor.rgb.endswith(MODULE.SUMMARY_TOTAL))
            workbook.close()


if __name__ == "__main__":
    unittest.main()
