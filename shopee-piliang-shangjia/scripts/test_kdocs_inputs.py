"""Offline regression tests. Never open or update business files."""
import runpy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import kdocs_inputs as cloud

with patch.object(sys, "argv", ["generator", "test", "--dry-run"]):
    gen = runpy.run_path(str(Path(__file__).with_name("shopee_import_generator.py")))


class InputTests(unittest.TestCase):
    def test_english_is_review_only(self):
        rows = [cloud.COLUMNS["类目表"],
                ["เสื้อ", "อื่นๆ", "—", "—", "—", "100003", "Shirts", "Others", "—", "—", "—"],
                ["หมวก", "อื่นๆ", "—", "—", "—", "100004", "Hats", "Others", "—", "—", "—"]]
        cats = gen["read_categories"](rows)
        match = gen["match_category"]
        self.assertEqual(match(["เสื้อ", "อื่นๆ"], cats)[0], "100003")
        self.assertEqual(len(match("อื่นๆ", cats)[1]), 2)
        self.assertEqual(cats["id_to_english"]["100003"], "Shirts > Others")
        self.assertIsNone(match(["Shirts", "Others"], cats)[0])
        self.assertIsNone(match("Others", cats)[0])

    def test_sparse_prices_and_reordered_headers(self):
        headers = ["定价", "SKU", "长（cm）", "宽（cm）", "高（cm）", "重量（g）*"]
        source = [headers, [65, "ABC", 2.2, 3, 4, 8.5], ["单个不卖", "DEF"], [None,"XYZ"]]
        cells = [dict(rowFrom=i, colFrom=j, understandableType=dict(type="double", value=v))
                 if isinstance(v, (int,float)) else dict(rowFrom=i,colFrom=j,cellText=v)
                 for i,r in enumerate(source) for j,v in enumerate(r) if v is not None]
        with patch.object(cloud, "_read", return_value={"rangeData":cells}):
            data=cloud._rows("价格表", dict(sheetId=17,rowTo=3,colTo=5))
        prices, excluded=gen["read_price_table"](data)
        self.assertEqual(excluded, ["DEF"])
        self.assertEqual(prices["ABC"]["length"], 3)
        self.assertEqual(prices["ABC"]["weight"], 8.5)
        self.assertIsNone(prices["XYZ"]["price"])
        with self.assertRaises(ValueError):
            gen["read_price_table"](data+[data[1]])

    def test_version_change_stops(self):
        meta = dict(id=cloud.FILE_ID,mtime=1,version=1)
        sheets = {"sheetsInfo":[dict(sheetName="店铺表",sheetId=17)]}
        with patch.object(cloud,"_read",side_effect=[meta,sheets,dict(meta, version=2)]), \
             patch.object(cloud,"_rows",return_value=[]):
            with self.assertRaisesRegex(ValueError,"发生变化"):
                cloud.read_online(["店铺表"])

    def test_missing_sheet_stops(self):
        with patch.object(cloud,"_read",side_effect=[dict(id=cloud.FILE_ID),{"sheetsInfo":[]}]):
            with self.assertRaisesRegex(ValueError,"店铺表"):
                cloud.read_online()

    def test_text_activity_id_preserved(self):
        cell = {"cellText":"9.00000E+14", "originalCellValue":"900000000000001",
                "understandableType":{"type":"string"}}
        self.assertEqual(cloud._raw(cell),"900000000000001")

