"""Read Lazada target prices without changing the source workbook."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import openpyxl


def extract(path, sheet=None):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    candidates = [wb[sheet]] if sheet else wb.worksheets
    selected = None
    for ws in candidates:
        rows = ws.iter_rows(values_only=True)
        header = next(rows, ())
        names = {str(v).strip(): i for i, v in enumerate(header) if v is not None}
        if all(k in names for k in ('SKU', '替换原价', '调价')):
            if selected is not None:
                raise ValueError('多个工作表包含所需列，请使用 --sheet 明确选择')
            selected = (ws.title, names, list(rows))
    if selected is None:
        raise ValueError('找不到包含 SKU、替换原价、调价 的工作表')
    title, names, rows = selected
    result, seen, errors = [], {}, []
    for rownum, row in enumerate(rows, 2):
        if not any(v is not None for v in row):
            continue
        sku = row[names['SKU']]
        if not isinstance(sku, str) or not sku.strip():
            errors.append({'row': rownum, 'error': 'SKU 必须为非空文本'})
            continue
        sku = sku.strip()
        price, sale = row[names['替换原价']], row[names['调价']]
        valid = all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (price, sale))
        if not valid or not price > sale > 0:
            errors.append({'row': rownum, 'sku': sku, 'error': '价格缺失、非数字，或不满足 原价 > 促销价 > 0'})
            continue
        entry = {'row': rownum, 'sku': sku, 'price': price, 'salePrice': sale}
        if sku in seen:
            if (seen[sku]['price'], seen[sku]['salePrice']) != (price, sale):
                errors.append({'row': rownum, 'sku': sku, 'error': '重复 SKU 的目标价格冲突'})
            else:
                seen[sku].setdefault('duplicateRows', []).append(rownum)
            continue
        seen[sku] = entry
        result.append(entry)
    wb.close()
    if errors:
        raise ValueError(json.dumps(errors, ensure_ascii=False))
    if not result:
        raise ValueError('没有有效目标 SKU')
    return {'source': str(path.resolve()), 'sheet': title, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'targets': result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('input', type=Path)
    parser.add_argument('--sheet')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error('输出不能覆盖来源工作簿')
    result = extract(args.input, args.sheet)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'sheet': result['sheet'], 'uniqueSku': len(result['targets']), 'sha256': result['sha256']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
