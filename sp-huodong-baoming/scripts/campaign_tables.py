"""Shopee campaign XLSX operations. Dry-run by default. openpyxl is read-only here."""
from __future__ import annotations
import argparse
from copy import deepcopy
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
from pathlib import Path
import posixpath
import re
import shutil
import sys
import uuid
import xml.etree.ElementTree as ET
import zipfile
import openpyxl

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
ET.register_namespace('', NS)
ROW = re.compile(rb'<row\b[^>]*(?:/>|>.*?</row>)', re.S)
CELL = re.compile(rb'<c\b[^>]*(?:/>|>.*?</c>)', re.S)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ident(v):
    if v is None:
        return ''
    if isinstance(v, (int, float, Decimal)):
        check(not isinstance(v, float) or abs(v) < 1e15, 'Unsafe floating-point ID')
        d = Decimal(str(v))
        return format(d.quantize(Decimal(1)), 'f') if d == d.to_integral() else format(d, 'f')
    return str(v).strip()


def price(v):
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        raise ValueError(f'Invalid Discount price: {v!r}') from None
    check(d.is_finite(), f'Non-finite Discount price: {v!r}')
    return d


def normal(v):
    return None if v == '' else v


class Book:
    def __init__(self, data, label):
        self.data, self.label = data, str(label)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.infos = z.infolist()
            self.parts = {i.filename: z.read(i.filename) for i in self.infos}
        w = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
        check(len(w.worksheets) == 1, f'{label}: requires one worksheet')
        check(not list(w.defined_names), f'{label}: named ranges are unsupported')
        self.sheet = w.active
        self.count, self.cols = self.sheet.max_row, self.sheet.max_column
        self.values = [tuple(normal(v) for v in row) for row in self.sheet.values]
        check(not any(c.data_type in ('f', 'e') for row in self.sheet for c in row),
              f'{label}: formula/error cells require a feature-aware editor')
        wb = ET.fromstring(self.parts['xl/workbook.xml'])
        sh = wb.find(f'{{{NS}}}sheets')[0]
        rels = ET.fromstring(self.parts['xl/_rels/workbook.xml.rels'])
        target = next(r.attrib['Target'] for r in rels if r.attrib['Id'] == sh.attrib[f'{{{REL}}}id'])
        self.path = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
        self.xml = self.parts[self.path]
        tags = {e.tag.split('}')[-1] for e in ET.fromstring(self.xml)}
        unsupported = {'mergeCells', 'autoFilter', 'dataValidations', 'conditionalFormatting',
                       'drawing', 'legacyDrawing', 'tableParts', 'extLst', 'hyperlinks', 'rowBreaks', 'colBreaks'}
        check(not tags & unsupported, f'{label}: unsupported row-linked features: {tags & unsupported}')
        check(not any('/externalLinks/' in p or '/comments' in p for p in self.parts),
              f'{label}: comments/external links are unsupported')
        self.rows = {}
        for m in ROW.finditer(self.xml):
            rn = int(re.search(rb'\br="(\d+)"', m[0])[1])
            self.rows[rn] = m[0]
        check(self.rows and max(self.rows) == self.count, f'{label}: unsupported worksheet row layout')
        self.strings = list(ET.fromstring(self.parts['xl/sharedStrings.xml'])) if 'xl/sharedStrings.xml' in self.parts else []
        w.close()

    def column(self, name):
        matches = [i for i, v in enumerate(self.values[0]) if str(v).replace('\u00a0', ' ').strip() == name]
        check(len(matches) == 1, f'{self.label}: missing/ambiguous column {name}')
        return matches[0]

    def campaign(self):
        self.column('Variation ID'); c = self.column('Campaign Price')
        check(self.count >= 3 and str(self.values[1][c]).lower() == 'mandatory' and self.values[2][c],
              f'{self.label}: expected three campaign header rows')
        return c

    def build(self, source_rows, updates=None):
        updates = updates or {}
        chunks, expected = [], []
        for new, (src, old) in enumerate(source_rows, 1):
            raw = src.rows.get(old, f'<row r="{old}"/>'.encode())
            values = list(src.values[old - 1])
            if src is not self:
                e = ET.fromstring(b'<wrap xmlns="' + NS.encode() + b'">' + raw + b'</wrap>')[0]
                for c in e:
                    if c.get('t') == 's':
                        shared = deepcopy(src.strings[int(c.find(f'{{{NS}}}v').text)])
                        shared.tag = f'{{{NS}}}is'
                        for child in list(c): c.remove(child)
                        c.set('t', 'inlineStr'); c.append(shared)
                raw = ET.tostring(e, encoding='utf-8')
            raw = re.sub(rb'(<row\b[^>]*\br=")\d+("[^>]*>)',
                         lambda m: m[1] + str(new).encode() + m[2], raw, count=1)
            raw = re.sub(rb'(<c\b[^>]*\br="[A-Z]+)\d+("[^>]*>)',
                         lambda m: m[1] + str(new).encode() + m[2], raw)
            if new in updates:
                col, val = updates[new]; addr = f'{openpyxl.utils.get_column_letter(col + 1)}{new}'.encode(); found = [False]
                def replace(m):
                    cell = m[0]
                    if re.search(rb'\br="([^"]+)"', cell)[1] != addr: return cell
                    found[0] = True
                    attrs = re.sub(rb'\s+t="[^"]*"', b'', cell[2:cell.index(b'>')].rstrip(b'/ '))
                    return b'<c' + attrs + b' t="n"><v>' + format(val, 'f').encode() + b'</v></c>'
                raw = CELL.sub(replace, raw)
                check(found[0], f'{self.label}: absent price cell {addr.decode()}')
                values[col] = int(val) if val == val.to_integral() else float(val)
            chunks.append(raw); expected.append(tuple(values))
        xml, n = re.subn(rb'<sheetData\b[^>]*>.*?</sheetData>',
                         lambda _: b'<sheetData>' + b''.join(chunks) + b'</sheetData>', self.xml, flags=re.S)
        check(n == 1, 'Unsupported sheetData XML')
        dim = f'<dimension ref="A1:{openpyxl.utils.get_column_letter(self.cols)}{len(source_rows)}"/>'.encode()
        xml = re.sub(rb'<dimension\b[^>]*/>', lambda _: dim, xml)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for item in self.infos: z.writestr(item, xml if item.filename == self.path else self.parts[item.filename])
        result = Book(buf.getvalue(), self.label + ' [output]')
        check(result.values == expected, f'{self.label}: output values differ from plan')
        for new, (src, old) in enumerate(source_rows, 1):
            for col in range(1, self.cols + 1):
                check(result.sheet.cell(new, col)._style == src.sheet.cell(old, col)._style, f'Style mismatch at {new},{col}')
            before, after = src.sheet.row_dimensions[old], result.sheet.row_dimensions[new]
            check(before.height == after.height and before.hidden == after.hidden and before.outlineLevel == after.outlineLevel,
                  f'Row format mismatch at {new}')
        for name in self.parts:
            if name != self.path: check(self.parts[name] == result.parts[name], f'Unexpected package change: {name}')
        return result


def merge(books):
    base = books[0]; base.column('Variation ID'); base.column('Discount price'); rows = [(base, 1)]
    for b in books:
        check(b.values[0] == base.values[0], f'{b.label}: inconsistent headers')
        for part in ('xl/styles.xml', 'xl/theme/theme1.xml'):
            check(b.parts.get(part) == base.parts.get(part), f'{b.label}: incompatible style/theme; use a feature-aware editor')
        rows.extend((b, r) for r in range(2, b.count + 1))
    return base.build(rows)


def lookup(b, with_price):
    ic = b.column('Variation ID'); pc = b.column('Discount price') if with_price else None
    mapping, duplicates = {}, 0
    for rn, row in enumerate(b.values[1:], 2):
        k = ident(row[ic]); check(k, f'{b.label}: empty Variation ID at row {rn}')
        p = price(row[pc]) if with_price else None
        if k in mapping:
            duplicates += 1
            check(mapping[k] == p, f'{b.label}: conflicting Discount price for Variation ID {k}')
        mapping[k] = p
    return mapping, duplicates


def execute(args):
    root = Path(args.root).resolve(); check(root.is_dir(), f'Not a directory: {root}')
    files = lambda d: [p for p in d.glob('*.xlsx') if not p.name.startswith('~$')]
    is_store = lambda d: any(p.name in ('活动.xlsx', '折扣组表.xlsx') or re.fullmatch(r'[1-9]\d*\.xlsx', p.name) for p in files(d))
    if args.store:
        dirs = [root if root.name == name and is_store(root) else (root / name).resolve() for name in args.store]
        check(all(d.is_dir() and (d == root or d.parent == root) for d in dirs), 'Invalid store selection')
        dirs = list(dict.fromkeys(dirs))
    else:
        dirs = [root] if is_store(root) else sorted(d for d in root.iterdir() if d.is_dir() and is_store(d))
    check(dirs, 'No store folders found')
    if args.stage == 'scan': return [{'store': d.name, 'files': sorted(p.name for p in files(d))} for d in dirs]
    check(args.max_rows >= 4, '--max-rows must include three headers and at least one data row')
    outputs, snapshots, reports = {}, {}, []
    selected = set(args.numbers.split(',')) if args.numbers else None
    def load(path):
        check(path.is_file(), f'Missing input: {path}')
        data = path.read_bytes(); snapshots[path] = digest(data); return Book(data, path)
    def emit(path, b, update=False):
        check(update or args.overwrite or not path.exists(), f'Output exists: {path}; authorized regeneration needs --overwrite')
        if path.exists() and path not in snapshots: snapshots[path] = digest(path.read_bytes())
        outputs[path] = b.data
    for directory in dirs:
        source = campaign = None; report = {'store': directory.name}
        steps = ['merge', 'fill', 'filter', 'split'] if args.stage == 'all' else [args.stage]
        for step in steps:
            if step == 'merge':
                paths = sorted((p for p in files(directory) if re.fullmatch(r'[1-9]\d*\.xlsx', p.name)
                                and (selected is None or p.stem in selected)), key=lambda p: int(p.stem))
                check(paths, f'{directory}: no numbered input files')
                source = merge([load(p) for p in paths]); emit(directory / '折扣组表.xlsx', source)
                report['merge'] = {'inputs': [p.name for p in paths], 'data_rows': source.count - 1,
                                   'missing_numbers': sorted(selected - {p.stem for p in paths}, key=int) if selected else []}
            elif step in ('fill', 'filter'):
                source = source or load(directory / '折扣组表.xlsx'); campaign = campaign or load(directory / '活动.xlsx')
                pc = campaign.campaign(); ic = campaign.column('Variation ID'); mapping, duplicates = lookup(source, step == 'fill')
                matched = [r for r in range(4, campaign.count + 1) if ident(campaign.values[r - 1][ic]) in mapping]
                missing = campaign.count - 3 - len(matched)
                if step == 'fill':
                    updates = {r: (pc, mapping[ident(campaign.values[r - 1][ic])]) for r in matched}
                    campaign = campaign.build([(campaign, r) for r in range(1, campaign.count + 1)], updates)
                else: campaign = campaign.build([(campaign, r) for r in [1, 2, 3] + matched])
                emit(directory / '活动.xlsx', campaign, update=True)
                report[step] = {'matched': len(matched), 'unmatched': missing, 'duplicate_source_ids': duplicates}
            else:
                campaign = campaign or load(directory / '活动.xlsx'); campaign.campaign(); parts, combined = [], []
                for i, start in enumerate(range(4, campaign.count + 1, args.max_rows - 3), 1):
                    end = min(start + args.max_rows - 3, campaign.count + 1)
                    part = campaign.build([(campaign, r) for r in [1, 2, 3] + list(range(start, end))])
                    check(part.count <= args.max_rows, 'Maximum rows exceeded')
                    name = f'活动{i}.xlsx'; emit(directory / name, part); combined.extend(part.values[3:])
                    parts.append({'file': name, 'total_rows': part.count, 'data_rows': part.count - 3})
                check(combined == campaign.values[3:], 'Split reconciliation failed')
                report['split'] = parts; names = {p['file'] for p in parts}
                report['old_parts_not_touched'] = sorted(p.name for p in files(directory) if re.fullmatch(r'活动\d+\.xlsx', p.name) and p.name not in names)
        reports.append(report)
    if not args.apply: return {'mode': 'dry-run', 'reports': reports}
    check(args.work_dir, '--work-dir is required with --apply')
    work = Path(args.work_dir).resolve(); check(work != root and root not in work.parents, '--work-dir must be outside business root')
    run = work / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8]); run.mkdir(parents=True)
    for path, sig in snapshots.items(): check(path.is_file() and digest(path.read_bytes()) == sig, f'Source changed: {path}')
    for path, data in outputs.items():
        stage = run / 'staged' / path.parent.name / path.name; stage.parent.mkdir(parents=True, exist_ok=True); stage.write_bytes(data)
        if path.exists():
            backup = run / 'backup' / path.parent.name / path.name; backup.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(path, backup)
    written = []
    try:
        for path, data in outputs.items():
            check((path.is_file() and digest(path.read_bytes()) == snapshots[path]) if path in snapshots else not path.exists(), f'Target changed: {path}')
            tmp = path.with_name('.' + path.name + '.' + uuid.uuid4().hex + '.tmp')
            try: tmp.write_bytes(data); tmp.replace(path)
            finally:
                if tmp.exists(): tmp.unlink()
            written.append(str(path)); check(digest(path.read_bytes()) == digest(data), f'Write verification failed: {path}')
    except Exception as exc: raise RuntimeError(f'{exc}; written={written}; backups/staged={run}') from exc
    return {'mode': 'applied', 'reports': reports, 'written': written, 'work_run': str(run)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', required=True); p.add_argument('--stage', required=True, choices=['scan', 'merge', 'fill', 'filter', 'split', 'all'])
    p.add_argument('--store', action='append'); p.add_argument('--numbers'); p.add_argument('--max-rows', type=int, default=5000)
    p.add_argument('--work-dir'); p.add_argument('--apply', action='store_true'); p.add_argument('--overwrite', action='store_true')
    args = p.parse_args()
    try:
        if args.numbers: check(all(re.fullmatch(r'[1-9]\d*', n) for n in args.numbers.split(',')), 'Invalid --numbers')
        print(json.dumps(execute(args), ensure_ascii=False, indent=2)); return 0
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr); return 1


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8'); sys.stderr.reconfigure(encoding='utf-8')
    sys.exit(main())
