from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from openpyxl import Workbook, load_workbook

from detailed_qc import check_file
from production import build_product, inspect_product, validate_payload
from workbook_schema import SHEETS


class PipelineRoundTripTests(unittest.TestCase):
    def test_unsellable_and_blank_spec_info_rows_are_excluded(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            product_dir = Path(temporary) / "TEST-FILTER"
            product_dir.mkdir()
            export = Workbook()
            ws = export.active
            ws.append(["产品编号", "规格", "规格信息", "分类", "标题"])
            ws.append(["TEST-FILTER", "SELL-A", "红色", "测试分类", "可售商品"])
            ws.append(["TEST-FILTER", "NO-A", "不卖", "测试分类", "不可售款"])
            ws.append(["TEST-FILTER", "NO-B", "单个不卖", "测试分类", "不可售单件"])
            ws.append(["TEST-FILTER", "NO-C", "", "测试分类", "空白规格信息"])
            ws.append(["TEST-FILTER", "", "", "", "参考文本"])
            export.save(product_dir / "TEST-FILTER_导出.xlsx")
            export.close()
            (product_dir / "main.jpg").write_bytes(b"test-image-placeholder")

            context = inspect_product(product_dir)
            self.assertEqual([item["spec"] for item in context["source"]["specs"]], ["SELL-A"])
            self.assertEqual(set(context["payload_template"]["spec_translations"]), {"SELL-A"})
            self.assertEqual(
                {item["spec"] for item in context["source"]["excluded_specs"]},
                {"NO-A", "NO-B", "NO-C"},
            )
            content_blob = json.dumps(context["source"]["rows"], ensure_ascii=False)
            self.assertNotIn("不可售款", content_blob)
            self.assertNotIn("不可售单件", content_blob)
            self.assertNotIn("空白规格信息", content_blob)
            self.assertIn("参考文本", content_blob)

    def test_payload_builds_and_round_trips_through_workbook_qc(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            product_dir = Path(temporary) / "TEST-001"
            product_dir.mkdir()
            export = Workbook()
            ws = export.active
            ws.title = "TEST-001"
            ws.append(["产品编号", "规格", "规格信息", "分类", "标题"])
            ws.append(["TEST-001", "TEST-A1", "透明款", "测试分类", "家用收纳盒"])
            export.save(product_dir / "TEST-001_导出.xlsx")
            export.close()
            (product_dir / "main.jpg").write_bytes(b"test-image-placeholder")

            context = inspect_product(product_dir)
            keywords = [
                {"thai": "กล่องเก็บของ", "chinese": "收纳盒", "type": "核心词", "front": True},
                {"thai": "ตะกร้าจัดระเบียบ", "chinese": "整理篮", "type": "精准入口词", "front": True},
                {"thai": "แบบพกพา", "chinese": "便携", "type": "功能词", "front": False},
                {"thai": "มีฝาปิด", "chinese": "带盖", "type": "结构词", "front": False},
                {"thai": "สำหรับห้องนอน", "chinese": "卧室用", "type": "场景词", "front": False},
                {"thai": "สำหรับห้องน้ำ", "chinese": "浴室用", "type": "场景词", "front": False},
                {"thai": "วางบนโต๊ะ", "chinese": "桌面摆放", "type": "场景词", "front": False},
                {"thai": "จัดเก็บง่าย", "chinese": "易于整理", "type": "功能词", "front": False},
            ]
            features = [
                "สำหรับห้องนอนและตู้เสื้อผ้า",
                "ใช้บนโต๊ะทำงานและชั้นวาง",
                "จัดเก็บของใช้ในห้องน้ำ",
                "เหมาะกับของชิ้นเล็กในบ้าน",
                "มีฝาปิดช่วยจัดพื้นที่เป็นระเบียบ",
                "แบบพกพาสำหรับย้ายตำแหน่ง",
                "วางในตู้และมุมห้องได้สะดวก",
                "ช่วยแยกของใช้ประจำวัน",
                "เหมาะสำหรับโต๊ะเครื่องแป้ง",
                "ใช้เก็บอุปกรณ์บนโต๊ะเรียน",
                "จัดมุมทำงานให้หยิบของง่าย",
                "ใช้ในห้องรับแขกอย่างเป็นระเบียบ",
                "เหมาะกับชั้นวางของภายในบ้าน",
                "ช่วยรวมของกระจุกกระจิกไว้ด้วยกัน",
                "เคลื่อนย้ายสะดวกเมื่อต้องการ",
                "ใช้แยกของใช้ส่วนตัวในตู้",
                "เหมาะกับพื้นที่ขนาดกะทัดรัด",
                "จัดเก็บเครื่องเขียนบนโต๊ะ",
                "ใช้วางของใช้ข้างเตียง",
                "ช่วยให้ค้นหาของได้สะดวก",
            ]
            titles = []
            for index, feature in enumerate(features, start=1):
                titles.append({
                    "thai": f"กล่องเก็บของ ตะกร้าจัดระเบียบ {feature} แบบใส มีฝาปิด สำหรับจัดเก็บสิ่งของภายในบ้าน",
                    "entry_1": "กล่องเก็บของ",
                    "entry_2": "ตะกร้าจัดระเบียบ",
                    "required_core_term": "กล่องเก็บของ",
                    "promoted_variant": "",
                    "focus": feature,
                    "chinese": "收纳盒和整理篮，适合居家使用" if index <= 2 else f"收纳盒和整理篮，场景说明{index}",
                    "structure": "【核心词】+【精准入口词】+【场景词】" if index % 2 else "【精准入口词】+【核心词】+【功能词】",
                })
            payload = {
                "schema_version": 2,
                "product_id": context["product_id"],
                "input_signature": context["input_signature"],
                "evidence": {
                    "product_identity": "家用收纳盒",
                    "confirmed_facts": ["透明款"],
                    "conflicts": [],
                    "excluded_claims": [],
                },
                "keywords": keywords,
                "titles": titles,
                "details": [
                    {"module": "产品特点", "chinese": "帮助整理日常用品", "thai": "ช่วยจัดเก็บของใช้ประจำวันให้เป็นระเบียบ"},
                    {"module": "使用场景", "chinese": "适合卧室和桌面", "thai": "เหมาะสำหรับห้องนอนและโต๊ะทำงาน"},
                    {"module": "使用方法", "chinese": "将物品分类后放入盒内", "thai": "แยกประเภทสิ่งของแล้ววางลงในกล่อง"},
                    {"module": "包装内容", "chinese": "包装内含收纳盒", "thai": "ภายในบรรจุกล่องเก็บของ"},
                ],
                "spec_translations": {"TEST-A1": "แบบใส"},
            }

            # Synthetic boundary strings test counting, not buyer-copy naturalness.
            for length in (89, 90, 99, 100, 120, 121):
                candidate = deepcopy(payload)
                candidate["titles"][0]["thai"] = "  " + "ก" * length + "  "
                length_errors = [
                    item for item in validate_payload(context, candidate)["errors"]
                    if "标题1长度" in item
                ]
                self.assertEqual(bool(length_errors), length not in range(90, 121), length)

            invalid_core = deepcopy(payload)
            invalid_core["titles"][0]["required_core_term"] = "ตะกร้าจัดระเบียบ"
            self.assertTrue(any(
                "required_core_term必须匹配关键词池" in item
                for item in validate_payload(context, invalid_core)["errors"]
            ))

            repeated_translation = deepcopy(payload)
            for item in repeated_translation["titles"]:
                item["chinese"] = "统一产品摘要"
            self.assertTrue(any(
                "中文翻译大面积复用" in item
                for item in validate_payload(context, repeated_translation)["errors"]
            ))

            payload_path = product_dir / "payload.json"
            invalid_scope = deepcopy(payload)
            invalid_scope["titles"][0]["thai"] += " เฉพาะอุปกรณ์เสริม"
            self.assertTrue(any(
                "禁用销售范围" in item
                for item in validate_payload(context, invalid_scope)["errors"]
            ))
            # Packaging explanation remains valid outside the title.
            payload["details"][-1]["thai"] += " ไม่รวมเก้าอี้โยกที่ใช้จัดแสดง"
            payload["details"][-1]["chinese"] += "，不含展示用摇椅"
            payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            result = build_product(product_dir, payload_path, None, False, False)
            output = Path(result["output_path"])
            self.assertTrue(output.exists())
            self.assertTrue(any("中文翻译存在1条重复" in item for item in result["content_warnings"]))
            self.assertLessEqual(
                sum("标题差异化内容高重合共" in item for item in result["content_warnings"]),
                1,
            )
            self.assertFalse([item for item in check_file(output) if not item.startswith("[警告]")])

            workbook = load_workbook(output, read_only=True, data_only=True)
            self.assertEqual(workbook.sheetnames, SHEETS)
            focus = str(workbook["泰文标题"]["D2"].value or "")
            self.assertIn("入口1: กล่องเก็บของ", focus)
            self.assertIn("核心词: กล่องเก็บของ", focus)
            workbook.close()

            workbook = load_workbook(output)
            workbook["泰文标题"]["B2"].value += " เฉพาะอุปกรณ์เสริม"
            workbook["泰文标题"]["C2"] = len(workbook["泰文标题"]["B2"].value)
            scope_path = product_dir / "invalid-scope.xlsx"
            workbook.save(scope_path)
            workbook.close()
            self.assertTrue(any(
                "标题R2含标题禁用销售范围" in item and not item.startswith("[警告]")
                for item in check_file(scope_path)
            ))

            for length in (89, 90, 99, 100, 120, 121):
                workbook = load_workbook(output)
                workbook["泰文标题"]["B2"] = "  " + "ก" * length + "  "
                workbook["泰文标题"]["C2"] = length
                candidate_path = product_dir / f"boundary-{length}.xlsx"
                workbook.save(candidate_path)
                workbook.close()
                length_issues = [item for item in check_file(candidate_path) if "标题R2长度" in item]
                self.assertEqual(bool(length_issues), length not in range(90, 121), length)
                self.assertTrue(all(not item.startswith("[警告]") for item in length_issues))


if __name__ == "__main__":
    unittest.main()
