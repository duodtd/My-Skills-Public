"""Offline regression tests for refresh, product scoping and fill dry-run plans."""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prep = load('prepare_variant_images')
fill = load('fill_variant_images')


class RefreshTests(unittest.TestCase):
    def test_cached_download_does_not_fetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'sku.jpg'
            target.write_bytes(b'old')
            with patch.object(prep, 'urlopen') as fetch:
                self.assertEqual(prep.download_one('https://example.invalid/a.jpg', target), ('cached', None))
                fetch.assert_not_called()

    def test_refresh_replaces_cache_and_requests_revalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'sku.jpg'
            target.write_bytes(b'old')
            with patch.object(prep, 'urlopen', return_value=io.BytesIO(b'new')) as fetch:
                self.assertEqual(prep.download_one('https://example.invalid/a.jpg', target, True), ('downloaded', None))
                self.assertEqual(fetch.call_args.args[0].get_header('Cache-control'), 'no-cache')
            self.assertEqual(target.read_bytes(), b'new')
            self.assertFalse(target.with_suffix('.jpg.part').exists())

    def test_refresh_failure_preserves_old_but_is_not_cached_success(self):
        for response in [OSError('offline'), io.BytesIO(b'')]:
            with self.subTest(response=response), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / 'sku.jpg'
                target.write_bytes(b'old')
                kwargs = {'side_effect': response} if isinstance(response, Exception) else {'return_value': response}
                with patch.object(prep, 'urlopen', **kwargs):
                    status, error = prep.download_one('https://example.invalid/a.jpg', target, True)
                self.assertEqual(status, 'failed')
                self.assertTrue(error)
                self.assertEqual(target.read_bytes(), b'old')
                self.assertFalse(target.with_suffix('.jpg.part').exists())

    def test_selected_scope_preserves_full_manifest_and_other_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = root / '20260810'
            for product in ['6-8-020', '6-8-108']:
                (batch / '文档' / product).mkdir(parents=True)
            (batch / '图片链接20260810.xlsx').touch()
            work = root / 'work'; work.mkdir()
            full = work / 'variant_image_manifest_20260810.json'
            full.write_text('{"previous":"full"}')
            other = work / '6-8-108'; other.mkdir(); (other / 'sku.jpg').write_bytes(b'unchanged')
            selected = work / '6-8-020'; selected.mkdir(); (selected / '001_sku.jpg').write_bytes(b'old')
            args = SimpleNamespace(batch='20260810', batch_root=root, work_dir=work, workers=1,
                                   products=['6-8-020'], refresh=True)
            links = {p: [{'name':'sku', 'url':f'https://example.invalid/{p}.jpg'}] for p in ['6-8-020','6-8-108']}
            with patch.object(prep,'parse_args',return_value=args), patch.object(prep,'read_image_links',return_value=links), \
                 patch.object(prep,'read_variants',return_value=([{'sku':'exact','variant_name':'one'}],None)), \
                 patch.object(prep,'urlopen',return_value=io.BytesIO(b'new')) as fetch, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(prep.main(), 0)
            fetch.assert_called_once()
            report = json.loads((work/'variant_image_manifest_20260810_selected.json').read_text(encoding='utf-8'))
            self.assertEqual(list(report['products']), ['6-8-020'])
            self.assertEqual(report['scope_products'], ['6-8-020'])
            self.assertTrue(report['products']['6-8-020']['images'][0]['content_changed'])
            self.assertEqual(full.read_text(), '{"previous":"full"}')
            self.assertEqual((other/'sku.jpg').read_bytes(), b'unchanged')
            args.products = ['6-8-999']
            with patch.object(prep,'parse_args',return_value=args), patch.object(prep,'read_image_links',return_value=links), \
                 patch.object(prep,'urlopen') as fetch, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(prep.main(), 2)
                fetch.assert_not_called()


class PlanTests(unittest.TestCase):
    def test_analyze_reports_exact_updates_and_conflicts(self):
        def row(sku, existing):
            values = [None] * 15
            values[3], values[9], values[14] = '6-8-020', sku, existing
            return values
        rows = [row('new', None), row('same','https://example.invalid/same'), row('change','https://example.invalid/old')]
        sheet = SimpleNamespace(cell=lambda r,c:SimpleNamespace(value={4:'Parent SKU',10:'SKU',15:'变种图'}[c]),
                                iter_rows=lambda **kw:iter(rows))
        book = SimpleNamespace(active=sheet,close=lambda:None)
        exact = {key:'https://example.invalid/'+key for key in ['new','same','change']}
        mapping = {'6-8-020':{'exact':exact,'aliases':{}}}
        with patch.object(fill.openpyxl,'load_workbook',return_value=book):
            report = fill.analyze_file(Path('unused.xlsx'), mapping, False)
            overwrite = fill.analyze_file(Path('unused.xlsx'), mapping, True)
        self.assertEqual(report['update_details'][0]['sku'], 'new')
        self.assertEqual(report['update_details'][0]['row'], 2)
        self.assertEqual(report['conflicts'][0]['sku'], 'change')
        self.assertEqual(report['already'], 1)
        self.assertEqual(len(overwrite['update_details']), 2)
        self.assertEqual(overwrite['update_details'][1]['existing'], 'https://example.invalid/old')

    def test_show_plan_is_read_only_even_when_conflicts_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); book = root/'shop-Import-batch.xlsx';book.write_bytes(b'original')
            args = SimpleNamespace(batch='batch', asset_dir=root, output_dir=root, mapping=root/'map.json',
                                   dry_run=True, show_plan=True, overwrite=False, require_all=False)
            conflict = {'row':2,'sku':'exact','product':'6-8-020','existing':'old','new':'new'}
            report = {'updates':[], 'update_details':[], 'unmatched':[], 'conflicts':[conflict], 'already':0}
            output = io.StringIO()
            with patch.object(fill,'parse_args',return_value=args), patch.object(fill,'load_mapping',return_value={}), \
                 patch.object(fill,'analyze_file',return_value=report), patch.object(fill,'commit_files') as commit, \
                 contextlib.redirect_stdout(output):
                self.assertEqual(fill.main(), 2)
                commit.assert_not_called()
            self.assertIn('"sku": "exact"', output.getvalue())
            self.assertEqual(book.read_bytes(), b'original')
            self.assertFalse((root/'variant_image_report_batch.json').exists())


if __name__ == '__main__':
    unittest.main()
