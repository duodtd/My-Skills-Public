#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Safely fill Shopee variant-image column O for one explicit batch."""

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlparse

import openpyxl


def parse_args():
    parser = argparse.ArgumentParser(description="填充指定批次 Shopee 导入表 O 列变种图")
    parser.add_argument("batch", help="批次号，例如 20260727")
    parser.add_argument(
        "--asset-dir", type=Path, default=Path(r"W:\TH1\自动素材"),
        help="固定素材目录",
    )
    parser.add_argument("--output-dir", type=Path, help="导入表目录，默认为 <asset-dir>\生成文件")
    parser.add_argument(
        "--mapping", type=Path,
        help="o_match JSON，默认为 <asset-dir>/workspace/o_match_<批次>.json",
    )
    parser.add_argument("--dry-run", action="store_true", help="只预检，不修改文件")
    parser.add_argument("--show-plan", action="store_true", help="配合 --dry-run 输出每个待改行及冲突，核对局部授权范围")
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖 O 列中不同的现有 URL")
    parser.add_argument("--require-all", action="store_true", help="只要有 SKU 未匹配就停止")
    args = parser.parse_args()
    if args.show_plan and not args.dry_run:
        parser.error('--show-plan 必须配合 --dry-run')
    return args


def normalize_product_code(value):
    if value is None:
        return ''
    match = re.search(r'(\d+-\d+-\d+)', str(value).strip())
    return match.group(1) if match else str(value).strip()


def sku_alias(value):
    value = str(value).strip()
    return value[1:] if value[:1] in ('Y', 'H', 'y', 'h') else value


def valid_http_url(value):
    parsed = urlparse(str(value).strip())
    return parsed.scheme in ('http', 'https') and bool(parsed.netloc)


def write_json_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(temp_path, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def load_mapping(path):
    if not path.exists():
        raise FileNotFoundError(f"o_match JSON 不存在: {path}")
    with open(path, 'r', encoding='utf-8') as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict) or not raw:
        raise ValueError("o_match JSON 顶层必须是非空对象")

    mapping = {}
    errors = []
    for raw_product, raw_product_map in raw.items():
        product = normalize_product_code(raw_product)
        if not product or not isinstance(raw_product_map, dict):
            errors.append(f"无效产品映射: {raw_product!r}")
            continue
        if product in mapping:
            errors.append(f"产品编号归一化后重复: {raw_product!r} -> {product}")
            continue
        exact = {}
        alias_candidates = defaultdict(list)
        for raw_sku, raw_url in raw_product_map.items():
            sku = str(raw_sku).strip()
            url = str(raw_url).strip()
            if not sku or not valid_http_url(url):
                errors.append(f"{product} 的 SKU/URL 无效: {raw_sku!r} -> {raw_url!r}")
                continue
            if sku in exact and exact[sku] != url:
                errors.append(f"{product} 的 SKU 重复且 URL 冲突: {sku}")
                continue
            exact[sku] = url
            alias_candidates[sku_alias(sku)].append((sku, url))
        aliases = {
            alias: entries[0][1]
            for alias, entries in alias_candidates.items()
            if len({url for _, url in entries}) == 1
        }
        mapping[product] = {'exact': exact, 'aliases': aliases}
    if errors:
        raise ValueError('; '.join(errors[:20]))
    return mapping


def lookup_url(mapping, parent_sku, sku):
    product = normalize_product_code(parent_sku)
    sku = str(sku).strip()
    product_map = mapping.get(product)
    if not product_map:
        return '', product
    if sku in product_map['exact']:
        return product_map['exact'][sku], product
    return product_map['aliases'].get(sku_alias(sku), ''), product


def analyze_file(path, mapping, overwrite):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    headers = [ws.cell(1, col).value for col in (4, 10, 15)]
    if headers != ['Parent SKU', 'SKU', '变种图']:
        wb.close()
        raise ValueError(f"表头 D/J/O 不符合预期: {path.name} -> {headers}")

    updates = []
    update_details = []
    unmatched = []
    conflicts = []
    already = 0
    for row_idx, row in enumerate(ws.iter_rows(min_row=2, max_col=15, values_only=True), 2):
        parent_sku, sku, existing = row[3], row[9], row[14]
        if not parent_sku or not sku:
            continue
        url, product = lookup_url(mapping, parent_sku, sku)
        if not url:
            unmatched.append({'row': row_idx, 'product': product, 'sku': str(sku).strip()})
            continue
        existing = str(existing).strip() if existing not in (None, '') else ''
        if existing == url:
            already += 1
        elif existing and not overwrite:
            conflicts.append({
                'row': row_idx, 'product': product, 'sku': str(sku).strip(),
                'existing': existing, 'new': url,
            })
        else:
            updates.append((row_idx, url))
            update_details.append({
                'row': row_idx, 'product': product, 'sku': str(sku).strip(),
                'existing': existing, 'new': url,
            })
    wb.close()
    return {
        'updates': updates, 'update_details': update_details,
        'unmatched': unmatched, 'conflicts': conflicts, 'already': already,
    }


def apply_updates(source, staged, updates):
    shutil.copy2(source, staged)
    wb = openpyxl.load_workbook(staged)
    ws = wb.active
    for row_idx, url in updates:
        ws.cell(row_idx, 15, url)
    wb.save(staged)
    wb.close()

    wb = openpyxl.load_workbook(staged, read_only=True, data_only=True)
    ws = wb.active
    failed = [row_idx for row_idx, url in updates if ws.cell(row_idx, 15).value != url]
    wb.close()
    if failed:
        raise ValueError(f"写入后回读验证失败，行: {failed[:20]}")


def commit_files(staged_to_final):
    if not staged_to_final:
        return
    backup_dir = next(iter(staged_to_final)).parent / 'backups'
    backup_dir.mkdir(exist_ok=True)
    committed = []
    backups = {}
    try:
        for staged, final_path in staged_to_final.items():
            backup_path = backup_dir / final_path.name
            shutil.copy2(final_path, backup_path)
            backups[final_path] = backup_path
            os.replace(staged, final_path)
            committed.append(final_path)
    except Exception:
        for final_path in reversed(committed):
            backup_path = backups.get(final_path)
            if backup_path and backup_path.exists():
                os.replace(backup_path, final_path)
        raise


def main():
    args = parse_args()
    output_dir = args.output_dir or (args.asset_dir / '生成文件')
    mapping_path = args.mapping or (args.asset_dir / 'workspace' / f'o_match_{args.batch}.json')
    report_path = output_dir / f'variant_image_report_{args.batch}.json'

    try:
        mapping = load_mapping(mapping_path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"[ERROR] {exc}")
        return 2

    import_files = sorted(output_dir.glob(f'*-Import-{args.batch}.xlsx'))
    if not import_files:
        print(f"[ERROR] 未找到指定批次导入表: {output_dir}/*-Import-{args.batch}.xlsx")
        return 2

    analyses = {}
    try:
        for path in import_files:
            analyses[path] = analyze_file(path, mapping, args.overwrite)
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}")
        return 2

    total_conflicts = sum(len(item['conflicts']) for item in analyses.values())
    total_unmatched = sum(len(item['unmatched']) for item in analyses.values())
    total_updates = sum(len(item['updates']) for item in analyses.values())
    if args.show_plan:
        print('[PLAN] ' + json.dumps({path.name: {
            'updates': item['update_details'], 'conflicts': item['conflicts'],
            'unmatched': item['unmatched'], 'already_matching': item['already'],
        } for path, item in analyses.items()}, ensure_ascii=False))
    if total_conflicts:
        print(f"[ERROR] O 列有 {total_conflicts} 个不同的现有值；未修改文件。确认后可显式使用 --overwrite")
        return 2
    if args.require_all and total_unmatched:
        print(f"[ERROR] 有 {total_unmatched} 行 SKU 未匹配；--require-all 要求全部匹配")
        return 2

    summary = {
        'status': 'dry_run' if args.dry_run else 'variant_images_filled',
        'batch': args.batch,
        'mapping': str(mapping_path),
        'files': {},
        'total_updates': total_updates,
        'total_unmatched': total_unmatched,
        'total_conflicts': total_conflicts,
    }
    for path, item in analyses.items():
        summary['files'][path.name] = {
            'filled': len(item['updates']), 'already_matching': item['already'],
            'unmatched_count': len(item['unmatched']), 'unmatched': item['unmatched'],
        }

    print(f"[INFO] 批次 {args.batch}: {len(import_files)} 个文件, 待填 {total_updates} 行, 未匹配 {total_unmatched} 行")
    if args.dry_run:
        print("[DONE] dry-run 完成，未修改文件")
        return 0

    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix=f'.variant-{args.batch}-', dir=output_dir) as temp_dir:
            temp_dir = Path(temp_dir)
            staged_to_final = {}
            for source, item in analyses.items():
                if not item['updates']:
                    continue
                staged = temp_dir / source.name
                apply_updates(source, staged, item['updates'])
                staged_to_final[staged] = source
            commit_files(staged_to_final)
    except (PermissionError, OSError, ValueError) as exc:
        summary['status'] = 'failed'
        summary['error'] = str(exc)
        write_json_atomic(output_dir / f'variant_image_report_{args.batch}_failed.json', summary)
        print(f"[ERROR] 写入失败，已尝试保留/恢复原文件: {exc}")
        return 3

    write_json_atomic(report_path, summary)
    print(f"[DONE] 已填充 {total_updates} 行；报告: {report_path}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
