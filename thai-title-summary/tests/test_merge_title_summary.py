from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import openpyxl


SCRIPT = Path(__file__).parents[1] / "scripts" / "merge_title_summary.py"
SPEC = importlib.util.spec_from_file_location("merge_title_summary", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def make_material(
    batch: Path,
    folder_name: str,
    code: str,
    *,
    title_count: int = 20,
    formula: bool = False,
    extra_column: bool = False,
) -> Path:
    product_dir = batch / "文档" / folder_name
    product_dir.mkdir(parents=True, exist_ok=True)
    path = product_dir / f"{code}_泰文上架素材.xlsx"
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = MODULE.TITLE_SHEET
    worksheet.append(MODULE.SOURCE_HEADER)
    for number in range(1, title_count + 1):
        title = f"ชื่อสินค้า {number}"
        length = f"=LEN(B{number + 1})" if formula and number == 1 else len(title)
        row = [number, title, length, "关键词", "中文", "结构"]
        if extra_column and number == 1:
            row.append("额外数据")
        worksheet.append(row)
    workbook.save(path)
    workbook.close()
    return path


def make_stores(root: Path, rows=None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / MODULE.STORE_TABLE_NAME
    workbook = openpyxl.Workbook()
    workbook.active.append(["序号", "店铺名"])
    for row in (rows if rows is not None else [[13, "TK-新店"], [1, "SP-甲"], [14, "TK-新店"], [18, "LZD-乙"], [19, None]]):
        workbook.active.append(row)
    workbook.create_sheet("空白")
    workbook.save(path)
    workbook.close()
    return path


class MergeTitleSummaryTests(unittest.TestCase):
    def test_generates_verified_workbook_in_natural_product_order(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            batch = Path(temporary_dir) / "20260803-B"
            make_material(batch, "产品 6-7-10", "6-7-10")
            make_material(batch, "产品 6-7-2", "6-7-2")
            output_dir = Path(temporary_dir) / "output"

            result = MODULE.generate_summary(batch, output_dir)

            self.assertEqual(result.product_count, 2)
            self.assertEqual(result.title_count, 40)
            self.assertEqual(result.warnings, ())
            self.assertTrue(result.output_path.is_file())
            workbook = openpyxl.load_workbook(result.output_path)
            summary = workbook["泰文标题汇总"]
            statistics = workbook["产品统计"]
            self.assertEqual(statistics["A2"].value, "6-7-2")
            self.assertEqual(statistics["A3"].value, "6-7-10")
            self.assertEqual(summary.max_column, 8)
            self.assertEqual(summary.freeze_panes, "D2")
            self.assertIsNone(summary["C2"].value)
            self.assertIsNone(summary["C13"].value)
            self.assertIsNone(summary["C14"].value)
            original_rows = list(summary.values)
            MODULE.add_batch_store_column_after_generation(workbook)
            self.assertEqual(list(summary.values), original_rows)
            self.assertEqual(statistics.freeze_panes, "B2")
            self.assertFalse(summary.sheet_view.showGridLines)
            self.assertEqual(summary["A1"].fill.fgColor.rgb[-6:], MODULE.SUMMARY_NAVY)
            self.assertEqual(summary["A2"].fill.fgColor.rgb[-6:], MODULE.SUMMARY_GROUP)
            self.assertEqual(summary["A2"].border.top.style, "medium")
            self.assertIsNone(getattr(summary["A3"].border.left, "style", None))
            self.assertEqual(summary["D2"].font.name, "Tahoma")
            self.assertEqual(summary.column_dimensions["C"].width, 14)
            self.assertEqual(summary.column_dimensions["D"].width, 52)
            self.assertEqual(statistics.column_dimensions["B"].width, 42)
            self.assertEqual(summary.row_dimensions[1].height, 27)
            self.assertEqual(summary.row_dimensions[2].height, 46)
            self.assertEqual(statistics.row_dimensions[2].height, 23)
            workbook.close()

    def test_missing_material_stops_generation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            batch = Path(temporary_dir) / "batch"
            (batch / "文档" / "产品 6-7-1").mkdir(parents=True)

            with self.assertRaises(MODULE.ValidationError) as context:
                MODULE.generate_summary(batch, check_only=True)

            self.assertIn("缺少", str(context.exception))

    def test_duplicate_product_code_stops_generation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            batch = Path(temporary_dir) / "batch"
            make_material(batch, "产品 6-7-1 A", "6-7-1-a")
            make_material(batch, "产品 6-7-1 B", "6-7-1-b")

            with self.assertRaises(MODULE.ValidationError) as context:
                MODULE.generate_summary(batch, check_only=True)

            self.assertIn("产品编号重复", str(context.exception))

    def test_formula_and_extra_column_are_rejected(self) -> None:
        scenarios = ((True, False, "含公式"), (False, True, "额外数据"))
        for formula, extra_column, expected_message in scenarios:
            with self.subTest(formula=formula, extra_column=extra_column):
                with tempfile.TemporaryDirectory() as temporary_dir:
                    batch = Path(temporary_dir) / "batch"
                    make_material(
                        batch,
                        "产品 6-7-1",
                        "6-7-1",
                        formula=formula,
                        extra_column=extra_column,
                    )

                    with self.assertRaises(MODULE.ValidationError) as context:
                        MODULE.generate_summary(batch, check_only=True)

                    self.assertIn(expected_message, str(context.exception))

    def test_non_twenty_title_count_is_reported_as_warning(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            batch = Path(temporary_dir) / "batch"
            make_material(batch, "产品 6-7-1", "6-7-1", title_count=19)

            result = MODULE.generate_summary(batch, check_only=True)

            self.assertEqual(result.product_count, 1)
            self.assertEqual(result.title_count, 19)
            self.assertTrue(any("标题数=19" in warning for warning in result.warnings))
            self.assertIsNone(result.output_path)

    def test_store_name_uses_only_supplied_map(self) -> None:
        mapping = {1: "SP-甲", 13: "TK-乙", 19: None}
        self.assertIsNone(MODULE.store_name_for_sequence(1))
        self.assertEqual(MODULE.store_name_for_sequence(1, mapping), "SP-甲")
        self.assertEqual(MODULE.store_name_for_sequence("13", mapping), "TK-乙")
        for value in (2, 19, 20, 1.5, None, True):
            self.assertIsNone(MODULE.store_name_for_sequence(value, mapping))

    def test_combines_batch_summaries_before_store_fill(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir) / "000盘货单"
            first_batch = root / "20260803-B"
            second_batch = root / "20260810-A"
            make_material(first_batch, "产品 6-7-2", "6-7-2")
            make_material(second_batch, "产品 6-7-10", "6-7-10")
            MODULE.generate_summary(first_batch)
            MODULE.generate_summary(second_batch)
            output_dir = Path(temporary_dir) / "output"

            title_rows, product_rows, batch_rows = MODULE.collect_root_rows(root)
            self.assertEqual(len(title_rows[0]), 8)
            self.assertEqual(title_rows[0][3], "ชื่อสินค้า 1")
            base_workbook = MODULE.build_root_workbook_base(title_rows, product_rows, batch_rows)
            base_summary = base_workbook["泰文标题总汇总"]
            self.assertEqual(base_summary.max_column, 8)
            self.assertEqual(
                [base_summary.cell(1, column).value for column in range(1, 9)],
                MODULE.ROOT_BASE_SUMMARY_HEADER,
            )
            MODULE.add_store_column_after_generation(base_workbook)
            self.assertEqual(base_summary.max_column, 9)
            self.assertEqual(base_summary["D1"].value, "店铺名")
            self.assertIsNone(base_summary["D2"].value)
            base_workbook.close()

            result = MODULE.generate_root_summary(root, output_dir)

            self.assertEqual(result.batch_count, 2)
            self.assertEqual(result.product_count, 2)
            self.assertEqual(result.title_count, 40)
            self.assertTrue(result.output_path.is_file())
            self.assertFalse((root / "店铺表.xlsx").exists())

            workbook = openpyxl.load_workbook(result.output_path)
            self.assertEqual(workbook.sheetnames, ["泰文标题总汇总", "产品统计总汇总", "批次统计"])
            summary = workbook["泰文标题总汇总"]
            products = workbook["产品统计总汇总"]
            batches = workbook["批次统计"]
            headers = [summary.cell(1, column).value for column in range(1, 10)]
            self.assertEqual(headers, MODULE.ROOT_SUMMARY_HEADER)
            self.assertIsNone(summary["D2"].value)
            self.assertIsNone(summary["D13"].value)
            self.assertIsNone(summary["D14"].value)
            self.assertIsNone(summary["D21"].value)
            self.assertIsNone(summary["D22"].value)
            self.assertEqual(summary.freeze_panes, "E2")
            self.assertEqual(products.freeze_panes, "C2")
            self.assertEqual(summary.column_dimensions["D"].width, 14)
            self.assertEqual(summary.column_dimensions["E"].width, 52)
            self.assertEqual(summary["E2"].font.name, "Tahoma")
            self.assertEqual(batches.max_row, 4)
            self.assertEqual([batches.cell(4, column).value for column in range(1, 5)], ["合计", 2, 40, None])
            workbook.close()

    def test_full_flow_reads_table_only_after_all_outputs_exist(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir) / "root"
            sources = [make_material(root / batch, "产品 6-7-1", "6-7-1") for batch in ("batch1", "batch2")]
            original_sources = [path.read_bytes() for path in sources]
            table = make_stores(root)
            original_table = table.read_bytes()
            outputs = [root / batch / f"{batch}_泰文标题汇总.xlsx" for batch in ("batch1", "batch2")]
            outputs.append(root / "root_泰文标题总汇总.xlsx")
            reader = MODULE.read_store_map

            def assert_generation_finished(path):
                for output in outputs:
                    self.assertTrue(output.is_file())
                    workbook = openpyxl.load_workbook(output)
                    sheet = workbook.worksheets[0]
                    col = 4 if output == outputs[-1] else 3
                    self.assertTrue(all(sheet.cell(row, col).value is None for row in range(2, sheet.max_row + 1)))
                    workbook.close()
                return reader(path)

            with patch.object(MODULE, "read_store_map", side_effect=assert_generation_finished) as mocked:
                result = MODULE.generate_full_summary(root)
                mocked.assert_called_once_with(table.resolve())
            self.assertEqual((result.batch_count, result.product_count, result.title_count), (2, 2, 40))
            self.assertEqual(table.read_bytes(), original_table)
            self.assertEqual([path.read_bytes() for path in sources], original_sources)
            snapshots = []
            for output in outputs:
                workbook = openpyxl.load_workbook(output)
                sheet = workbook.worksheets[0]
                col = 4 if output == outputs[-1] else 3
                self.assertEqual(sheet.cell(2, col).value, "SP-甲")
                self.assertIsNone(sheet.cell(3, col).value)
                self.assertEqual(sheet.cell(14, col).value, "TK-新店")
                self.assertEqual(sheet.cell(15, col).value, "TK-新店")
                self.assertEqual(sheet.cell(19, col).value, "LZD-乙")
                self.assertIsNone(sheet.cell(20, col).value)
                snapshots.append([[list(row[:col - 1]) + list(row[col:]) for row in sheet.values],
                                  [list(ws.values) for ws in workbook.worksheets[1:]]])
                workbook.close()
            make_stores(root, [[1, None], [2, "没有前缀的新店"]])
            MODULE.fill_store_columns(root)
            MODULE.fill_store_columns(root)
            for output, snapshot in zip(outputs, snapshots):
                workbook = openpyxl.load_workbook(output)
                sheet = workbook.worksheets[0]
                col = 4 if output == outputs[-1] else 3
                self.assertEqual(sheet.max_column, 9 if col == 4 else 8)
                self.assertIsNone(sheet.cell(2, col).value)
                self.assertEqual(sheet.cell(3, col).value, "没有前缀的新店")
                self.assertIsNone(sheet.cell(14, col).value)
                self.assertEqual([[list(row[:col - 1]) + list(row[col:]) for row in sheet.values],
                                  [list(ws.values) for ws in workbook.worksheets[1:]]], snapshot)
                workbook.close()

    def test_invalid_store_tables_are_rejected(self) -> None:
        scenarios = ([[1, "甲"], [1, "乙"]], [[1, "=A1"]], [[None, "甲"]],
                     [[1.5, "甲"]], [[True, "甲"]], [])
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            with self.assertRaises(MODULE.ValidationError):
                MODULE.read_store_map(root / "missing.xlsx")
            for rows in scenarios:
                with self.subTest(rows=rows):
                    with self.assertRaises(MODULE.ValidationError):
                        MODULE.read_store_map(make_stores(root, rows))

    def test_full_check_only_does_not_write_summaries(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            make_material(root / "batch", "产品 6-7-1", "6-7-1")
            make_stores(root)
            result = MODULE.generate_full_summary(root, check_only=True)
            self.assertEqual(result.title_count, 20)
            self.assertIsNone(result.output_path)
            self.assertFalse(list(root.rglob("*标题汇总.xlsx")))


if __name__ == "__main__":
    unittest.main()
