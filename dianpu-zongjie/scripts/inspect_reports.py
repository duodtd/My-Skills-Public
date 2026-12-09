"""Read-only report inventory and structural preview; does not compute business totals."""
import argparse
import csv
import io
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook

PERIOD = re.compile(r'^\d{8}-\d{8}$')
STORE = re.compile(r'^(SP|LZD|TK)-(.+)-([^-]+)$')
KINDS = ('销售额', '广告费', '联盟营销', '对账单')


def csv_text(path):
    raw = path.read_bytes()
    encodings = ['utf-16'] if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else ['utf-8-sig', 'gb18030', 'cp874']
    for enc in encodings:
        try:
            text = raw.decode(enc)
            if '\x00' in text:
                raise ValueError('Unexpected NUL characters; inspect encoding')
            return text, enc
        except UnicodeError:
            continue
    raise ValueError('Cannot decode CSV with supported encodings')


def inspect_rows(rows, preview_rows):
    count, nonempty, width, preview = 0, 0, 0, []
    for count, row in enumerate(rows, 1):
        row = list(row)
        while row and row[-1] in (None, ''):
            row.pop()
        width = max(width, len(row))
        if any(v not in (None, '') for v in row):
            nonempty += 1
            if count <= preview_rows:
                preview.append({'row': count, 'values': row})
    return {'last_row': count, 'nonempty_rows': nonempty, 'actual_max_columns': width,
            'preview': preview, 'note': 'Counts include headers and totals; previews are not full data.'}


def inspect_file(path, preview_rows):
    result = {'path': str(path), 'bytes': path.stat().st_size,
              'modified': datetime.fromtimestamp(path.stat().st_mtime).isoformat(), 'sheets': []}
    try:
        if path.suffix.lower() == '.xlsx':
            wb = load_workbook(path, read_only=True, data_only=True)
            try:
                for ws in wb:
                    declared = [ws.max_row, ws.max_column]
                    ws.reset_dimensions()  # Real exports in this directory have incorrect dimensions.
                    info = inspect_rows(ws.iter_rows(values_only=True), preview_rows)
                    info.update(name=ws.title, declared_dimensions=declared)
                    result['sheets'].append(info)
            finally:
                wb.close()
        elif path.suffix.lower() == '.csv':
            content, encoding = csv_text(path)
            try:
                dialect = csv.Sniffer().sniff(content[:65536], delimiters=',\t;')
            except csv.Error:
                dialect = csv.excel
            result['encoding'] = encoding
            result['delimiter'] = dialect.delimiter
            info = inspect_rows(csv.reader(io.StringIO(content, newline=''), dialect), preview_rows)
            info['name'] = 'CSV'
            result['sheets'].append(info)
        else:
            result['error'] = 'Unsupported file type; inspect separately'
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
    return result


def scan(root, preview_rows=20, store_filter=None):
    if not root.is_dir():
        raise ValueError(f'Directory does not exist: {root}')
    if STORE.fullmatch(root.name):
        folders = [root]
    elif PERIOD.fullmatch(root.name):
        folders = [p for p in root.iterdir() if p.is_dir() and STORE.fullmatch(p.name)]
    else:
        folders = [s for p in root.iterdir() if p.is_dir() and PERIOD.fullmatch(p.name)
                   for s in p.iterdir() if s.is_dir() and STORE.fullmatch(s.name)]
    if store_filter:
        folders = [p for p in folders if p.name == store_filter]
    if not folders:
        raise ValueError('No matching period/store folders found')
    result = {'root': str(root), 'scanned_at': datetime.now().isoformat(), 'stores': []}
    for folder in sorted(folders):
        platform, shop, owner = STORE.fullmatch(folder.name).groups()
        files = [p for p in sorted(folder.iterdir()) if p.is_file() and not p.name.startswith('~$')]
        categories = {k: [p.name for p in files if p.stem == k and p.suffix.lower() in ('.xlsx', '.csv', '.xls')] for k in KINDS}
        result['stores'].append({'period': folder.parent.name, 'folder': folder.name,
                                 'platform': platform, 'shop': shop, 'owner': owner,
                                 'missing_standard_names': [k for k, names in categories.items() if not names],
                                 'duplicate_category_files': {k: names for k, names in categories.items() if len(names) > 1},
                                 'files': [inspect_file(p, preview_rows) for p in files]})
    result['counts'] = {'store_periods': len(folders),
                        'platforms': dict(Counter(s['platform'] for s in result['stores'])),
                        'files': sum(len(s['files']) for s in result['stores']),
                        'read_errors': sum('error' in f for s in result['stores'] for f in s['files'])}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default=r'E:\店铺报告')
    parser.add_argument('--store', help='Exact store folder name, optional')
    parser.add_argument('--preview-rows', type=int, default=20)
    parser.add_argument('--out', required=True, help='Intermediate JSON outside source directory')
    args = parser.parse_args()
    if args.preview_rows < 0:
        parser.error('--preview-rows must be nonnegative')
    root, target = Path(args.root).resolve(), Path(args.out).resolve()
    if target == root or root in target.parents:
        parser.error('Write inspection output outside the source directory')
    if target.exists():
        parser.error('Output already exists; choose a new name')
    result = scan(root, args.preview_rows, args.store)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    print(json.dumps(result['counts'], ensure_ascii=False))
    for s in result['stores']:
        if s['missing_standard_names'] or s['duplicate_category_files']:
            print(json.dumps({k: s[k] for k in ('period', 'folder', 'missing_standard_names', 'duplicate_category_files')}, ensure_ascii=False))
    for s in result['stores']:
        for f in s['files']:
            if 'error' in f:
                print(json.dumps({'path': f['path'], 'error': f['error']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
