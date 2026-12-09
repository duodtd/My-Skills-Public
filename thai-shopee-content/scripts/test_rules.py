from __future__ import annotations

import unittest

from production import policy_scope_text
from title_similarity import char_ngram_similarity, similarity_findings, title_similarity, tokenize_title
from title_text_rules import buyer_visible_text_issues, title_text_issues, title_text_warnings


class TitleTextRulesTests(unittest.TestCase):
    def test_accepted_local_ecommerce_forms(self) -> None:
        title = "ขนาด 10*10ซม. แพค10ชิ้น สุทธิ4 กรัมต่อหลอด วัสดุPP"
        self.assertEqual(title_text_issues(title), [])

    def test_rejects_internal_and_nonpreferred_forms(self) -> None:
        cases = {
            "SKU สีแดง": "SKU",
            "pack10ชิ้น": "英文pack",
            "แพ็ก10ชิ้น": "统一写แพค",
            "แพค 10 ชิ้น": "连写",
            "ขนาด 10x10ซม.": "乘号",
            "ขนาด 10×10ซม.": "乘号",
            "ขนาด 10*10cm": "尺寸单位",
            "ขนาด 10*10ซม.&#x20;": "HTML实体",
            "อย่างละ 4 กรัมสุทธิ": "净含量语序",
            "4 กรัมสุทธิ": "净含量语序",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertTrue(any(expected in issue for issue in title_text_issues(value)))

    def test_pack_substring_is_not_a_false_positive(self) -> None:
        self.assertEqual(title_text_issues("กระเป๋า backpack แบบพกพา"), [])

    def test_punctuation_is_warning_only(self) -> None:
        self.assertEqual(title_text_issues("กล่องเก็บของ, แบบพกพา"), [])
        self.assertTrue(title_text_warnings("กล่องเก็บของ, แบบพกพา"))

    def test_buyer_visible_sku_is_rejected(self) -> None:
        self.assertTrue(buyer_visible_text_issues("เลือกตาม SKU สีแดง"))
        self.assertEqual(buyer_visible_text_issues("เลือกตามตัวเลือกสีแดง"), [])

    def test_concise_variant_phrases_are_accepted(self) -> None:
        for title in (
            "กล่องเก็บของ วัสดุABS 2ช่อง 3ช่อง",
            "กระเป๋า สีใส มีซิป แบบพกพา สำหรับเดินทาง",
            "เทป สีดำ สีขาว 1ม้วน/2ม้วน ความยาว10ม. กว้าง10ซม./20ซม.",
        ):
            with self.subTest(title=title):
                self.assertEqual(title_text_issues(title), [])
                self.assertEqual(title_text_warnings(title), [])

    def test_meter_units_only_in_explicit_dimension_context(self) -> None:
        for title in ("ความยาว10M กว้าง10CM/20CM", "ยาว 10m", "ขนาด10M"):
            self.assertTrue(any("尺寸单位" in x for x in title_text_issues(title)))
        for title in ("รุ่น M10", "รุ่น 10M", "ความจุ500ML", "ขนาด10ม."):
            self.assertEqual(title_text_issues(title), [])

    def test_contextual_style_findings_do_not_block_or_rewrite(self) -> None:
        for title in (
            "ขนาดตามที่ระบุในภาพ", "สีตามภาพ", "เหมาะสำหรับเดินทาง",
            "กระเป๋าซิปใส", "วัสดุABS ไม่ใช่พลาสติก", "ไม่ได้ทำจากไม้",
        ):
            with self.subTest(title=title):
                self.assertEqual(title_text_issues(title), [])
                self.assertTrue(title_text_warnings(title))

    def test_meaningful_features_are_not_blanket_banned(self) -> None:
        for title in ("ไม่ต้องเจาะรู", "เพื่อการศึกษา", "กรอบรูป วัสดุABS", "วัสดุPP"):
            self.assertEqual(title_text_issues(title), [])
            self.assertEqual(title_text_warnings(title), [])

    def test_sales_scope_phrases_are_title_errors_including_spacing(self) -> None:
        for phrase in (
            "เฉพาะของเล่นไม่รวมเก้าอี้", "เฉพาะอุปกรณ์เสริม", "ไม่รวมเก้าอี้โยก",
            "เฉพาะของเล่น1ชิ้น", "แบบอุปกรณ์เสริม1ชิ้น", "จำหน่ายเฉพาะคาน",
            "เฉพาะ ของเล่น 1 ชิ้น", "ไม่รวม\nเก้าอี้โยก",
        ):
            with self.subTest(phrase=phrase):
                title = "คานของเล่น " + phrase
                self.assertTrue(any("禁用销售范围" in issue for issue in title_text_issues(title)))
                self.assertFalse(any("疑似销售范围" in warning for warning in title_text_warnings(title)))
                self.assertEqual(buyer_visible_text_issues(phrase), [])

    def test_other_sales_scope_wording_needs_contextual_review(self) -> None:
        for title in ("ขายเฉพาะตัวสินค้า", "จำหน่ายแต่ของเล่น", "ไม่รวมตัวเครื่อง", "ไม่แถมของตกแต่ง"):
            with self.subTest(title=title):
                self.assertEqual(title_text_issues(title), [])
                self.assertTrue(any("疑似销售范围" in warning for warning in title_text_warnings(title)))

    def test_product_identity_features_and_fit_are_preserved(self) -> None:
        for title in (
            "ของเล่นติดเก้าอี้โยกเด็กทารก คานของเล่น ลูกปัดไม้",
            "อุปกรณ์เสริมเก้าอี้โยก", "ที่แขวนไม่ต้องเจาะรู", "สูตรไม่มีน้ำหอม",
            "เคสสำหรับรุ่นA1เท่านั้น", "สำหรับใช้เฉพาะภายในบ้าน",
        ):
            with self.subTest(title=title):
                self.assertEqual(title_text_issues(title), [])
                self.assertEqual(title_text_warnings(title), [])
        self.assertEqual(title_text_issues("คานของเล่น", "ไม่รวมเก้าอี้โยก"), [])


class SimilarityTests(unittest.TestCase):
    def test_near_copy_is_blocking(self) -> None:
        left = "กล่องเก็บของอเนกประสงค์แบบพกพาสำหรับใช้ในบ้าน"
        right = "กล่องเก็บของอเนกประสงค์แบบพกพาง่ายสำหรับใช้ในบ้าน"
        self.assertGreaterEqual(char_ngram_similarity(left, right), 0.70)
        findings = similarity_findings([left, right])
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity, "error")
        self.assertEqual(findings[0].kind, "near_copy")

    def test_exact_duplicate_after_space_normalization_is_blocking(self) -> None:
        findings = similarity_findings([
            "กล่องเก็บของ  แบบพกพา",
            "กล่องเก็บของ แบบพกพา",
        ])
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].kind, "exact")

    def test_reordered_accurate_words_are_not_blocking(self) -> None:
        left = "กล่องเก็บของ วัสดุPP แบบพกพา กันฝุ่น สำหรับบ้าน"
        right = "สำหรับบ้าน กันฝุ่น แบบพกพา วัสดุPP กล่องเก็บของ"
        findings = similarity_findings(
            [left, right],
            [["กล่องเก็บของ"], ["กล่องเก็บของ"]],
        )
        self.assertTrue(findings)
        self.assertTrue(all(finding.severity == "warning" for finding in findings))

    def test_small_reorder_above_near_copy_threshold_is_not_blocking(self) -> None:
        left = "กล่องเก็บของอเนกประสงค์ วัสดุPP แบบพกพา กันฝุ่น มีฝาปิด ใช้ในบ้าน สวน ห้องน้ำ"
        right = "กล่องเก็บของอเนกประสงค์ วัสดุPP แบบพกพา กันฝุ่น มีฝาปิด ใช้ในสวน บ้าน ห้องน้ำ"
        findings = similarity_findings([left, right])
        self.assertTrue(findings)
        self.assertTrue(all(finding.severity == "warning" for finding in findings))

    def test_latin_protected_term_does_not_damage_longer_word(self) -> None:
        tokens = tokenize_title("support วัสดุPP กล่องเก็บของ", ["PP"])
        self.assertIn("support", tokens)

    def test_mandatory_core_term_is_excluded_from_optional_overlap(self) -> None:
        left = "สเปรย์ฆ่าแมลง สูตรน้ำ กลิ่นอ่อน สำหรับใช้ภายในบ้าน"
        right = "สเปรย์ฆ่าแมลง แบบพกพา ใช้งานง่าย สำหรับเดินทาง"
        protected = ["สเปรย์ฆ่าแมลง"]
        self.assertEqual(title_similarity(left, right, protected), 0.0)
        self.assertEqual(similarity_findings([left, right], [protected, protected]), [])

    def test_distinct_titles_are_not_flagged(self) -> None:
        left = "กล่องเก็บเครื่องประดับสองชั้นมีช่องแบ่งสำหรับโต๊ะเครื่องแป้ง"
        right = "ตะกร้าใส่ผ้าพับได้แบบพกพาสำหรับห้องนอน"
        self.assertEqual(similarity_findings([left, right]), [])


class PolicyScopeTests(unittest.TestCase):
    def test_buyer_scope_excludes_source_text(self) -> None:
        self.assertEqual(policy_scope_text("买家端全部字段", "喷枪", "หัวฉีดน้ำ"), "หัวฉีดน้ำ")

    def test_source_scope_excludes_buyer_text(self) -> None:
        self.assertEqual(policy_scope_text("商品名称+中文SKU", "喷枪", "หัวฉีดน้ำ"), "喷枪")

    def test_unknown_scope_uses_conservative_fallback(self) -> None:
        self.assertEqual(policy_scope_text("", "source", "buyer"), "source\nbuyer")


if __name__ == "__main__":
    unittest.main()
