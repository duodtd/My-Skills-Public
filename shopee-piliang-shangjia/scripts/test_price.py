"""Regression checks for import pricing; never generates business files."""
import runpy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


with patch.object(sys, 'argv', ['shopee_import_generator.py', 'test', '--dry-run']):
    calculate_price = runpy.run_path(
        str(Path(__file__).with_name('shopee_import_generator.py'))
    )['calculate_price']


class PriceTests(unittest.TestCase):
    def test_divide_by_half_and_round_up(self):
        for price, expected in [(65, 130), ('65.5', 131), ('65.01', 131),
                                ('0.01', 1), (' 100 ', 200)]:
            with self.subTest(price=price):
                self.assertEqual(calculate_price(price), expected)

    def test_invalid_prices_rejected(self):
        for price in [0, -1, '', None, 'NaN', 'Infinity', 'abc']:
            with self.subTest(price=price):
                with self.assertRaises(ValueError):
                    calculate_price(price)


if __name__ == '__main__':
    unittest.main()
