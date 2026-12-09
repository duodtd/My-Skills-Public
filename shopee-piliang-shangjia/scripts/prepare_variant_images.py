#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prepare a local manifest and image set for visual SKU-to-variant matching."""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import openpyxl


def parse_args():
    parser = argparse.ArgumentParser(description="整理并下载指定批次的 SKU 变种图")
    parser.add_argument("batch", help="批次号，例如 20260727")
    parser.add_argument(
        "--batch-root", type=Path, default=Path(r"W:\TH1\000盘货单"),
        help="盘货单批次根目录",
    )
    parser.add_argument(
        "--work-dir", type=Path,
        help="临时工作目录，默认为当前目录/work/variant-images-<批次>",
    )
    parser.add_argument("--workers", type=int, default=6, help="并发下载数，默认 6")
    parser.add_argument("--products", nargs='+', help="只整理这些完整产品编号，局部 manifest 不覆盖整批记录")
    parser.add_argument("--refresh", action='store_true', help="强制重新下载，不复用旧图片缓存")
    return parser.parse_args()


def normalize_product_code(value):
    match = re.search(r'(\d+-\d+-\d+)', str(value or '').strip())
    return match.group(1) if match else ''


def is_sku_image(name):
    bare = re.sub(r'\.(jpg|jpeg|png|webp)$', '', str(name), flags=re.IGNORECASE).strip()
    return 'sku' in bare.casefold() and bare.casefold().replace(' ', '-') != 'sku-set'


def safe_filename(index, name, url):
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix not in ('.jpg', '.jpeg', '.png', '.webp'):
        suffix = Path(str(name)).suffix.lower()
    if suffix not in ('.jpg', '.jpeg', '.png', '.webp'):
        suffix = '.jpg'
    stem = re.sub(r'[^0-9A-Za-z._-]+', '_', Path(str(name)).stem).strip('._') or 'SKU'
    return f"{index:03d}_{stem}{suffix}"


def write_json_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(temporary, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def read_image_links(path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    grouped = {}
    for row in ws.iter_rows(min_row=2, max_col=4, values_only=True):
        product = normalize_product_code(row[1])
        name = str(row[2]).strip() if row[2] else ''
        url = str(row[3]).strip() if row[3] else ''
        if product and name and url and is_sku_image(name):
            grouped.setdefault(product, []).append({'name': name, 'url': url})
    wb.close()
    return grouped


def read_variants(material_dir, product):
    path = material_dir / product / f"{product}_泰文上架素材.xlsx"
    if not path.exists():
        return [], f"素材不存在: {path}"
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if '产品规格' not in wb.sheetnames:
        wb.close()
        return [], '缺少产品规格 sheet'
    ws = wb['产品规格']
    variants = []
    for row in ws.iter_rows(min_row=2, max_col=4, values_only=True):
        if row[0]:
            variants.append({
                'sku': str(row[0]).strip(),
                'variant_name': str(row[2]).strip() if row[2] else '',
            })
    wb.close()
    return variants, None


def download_one(url, destination, refresh=False):
    if not refresh and destination.exists() and destination.stat().st_size > 0:
        return 'cached', None
    temporary = destination.with_suffix(destination.suffix + '.part')
    headers = {'User-Agent': 'Codex-Shopee-Variant-Image/2.1'}
    if refresh:
        headers.update({'Cache-Control': 'no-cache', 'Pragma': 'no-cache'})
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=30) as response, open(temporary, 'wb') as target:
            shutil.copyfileobj(response, target)
        if temporary.stat().st_size == 0:
            raise ValueError('下载文件为空')
        os.replace(temporary, destination)
        return 'downloaded', None
    except Exception as exc:
        if temporary.exists():
            temporary.unlink()
        return 'failed', str(exc)


def main():
    args = parse_args()
    if args.workers < 1 or args.workers > 16:
        print('[ERROR] --workers 必须在 1-16 之间')
        return 2
    batch_dir = args.batch_root / args.batch
    material_dir = batch_dir / '文档'
    image_link_file = batch_dir / f'图片链接{args.batch}.xlsx'
    work_dir = args.work_dir or (Path.cwd() / 'work' / f'variant-images-{args.batch}')
    if not material_dir.exists() or not image_link_file.exists():
        print(f"[ERROR] 批次输入不完整: {batch_dir}")
        return 2

    grouped = read_image_links(image_link_file)
    material_products = {
        path.name for path in material_dir.iterdir()
        if path.is_dir() and re.fullmatch(r'\d+-\d+-\d+', path.name)
    }
    selected = set(args.products) if args.products else None
    if selected:
        invalid = sorted(p for p in selected if not re.fullmatch(r'\d+-\d+-\d+', p))
        missing = sorted(selected - material_products)
        if invalid or missing:
            print(f"[ERROR] 产品编号无效或素材目录不存在: {sorted(set(invalid + missing))}")
            return 2
        material_products &= selected
        grouped = {p: images for p, images in grouped.items() if p in selected}
    work_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        'batch': args.batch,
        'scope_products': sorted(selected) if selected else None,
        'refresh': args.refresh,
        'products': {},
        'products_without_sku_images': sorted(material_products - set(grouped)),
        'errors': [],
    }
    jobs = []
    for product in sorted(grouped):
        variants, error = read_variants(material_dir, product)
        if error:
            manifest['errors'].append({'product': product, 'error': error})
            continue
        product_dir = work_dir / product
        product_dir.mkdir(parents=True, exist_ok=True)
        images = []
        for index, image in enumerate(grouped[product], 1):
            local_path = product_dir / safe_filename(index, image['name'], image['url'])
            record = {**image, 'local_path': str(local_path), 'status': 'pending'}
            if args.refresh and local_path.exists():
                record['previous_sha256'] = hashlib.sha256(local_path.read_bytes()).hexdigest()
            images.append(record)
            jobs.append((record, image['url'], local_path))
        manifest['products'][product] = {'variants': variants, 'images': images}

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(download_one, url, destination, args.refresh): record
            for record, url, destination in jobs
        }
        for future in as_completed(futures):
            record = futures[future]
            status, error = future.result()
            record['status'] = status
            if error:
                record['error'] = error
            else:
                record['sha256'] = hashlib.sha256(Path(record['local_path']).read_bytes()).hexdigest()
                if 'previous_sha256' in record:
                    record['content_changed'] = record['sha256'] != record['previous_sha256']

    suffix = '_selected' if selected else ''
    manifest_path = work_dir / f'variant_image_manifest_{args.batch}{suffix}.json'
    write_json_atomic(manifest_path, manifest)
    downloaded = sum(
        image['status'] in ('downloaded', 'cached')
        for product in manifest['products'].values() for image in product['images']
    )
    failed = sum(
        image['status'] == 'failed'
        for product in manifest['products'].values() for image in product['images']
    )
    print(
        f"[DONE] {len(manifest['products'])} 个产品, {downloaded} 张 SKU 图可用, "
        f"{failed} 张失败; manifest: {manifest_path}"
    )
    return 3 if failed or manifest['errors'] else 0


if __name__ == '__main__':
    sys.exit(main())
