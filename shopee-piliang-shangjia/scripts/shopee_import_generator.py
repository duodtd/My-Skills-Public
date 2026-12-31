#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Shopee批量导入表生成工具（通用版本）
=====================================
用法: python shopee_import_generator.py <批次号>
示例: python shopee_import_generator.py 20260727

目录约定:
  盘货单目录:  W:\TH1\000盘货单\{批次号}\
    图片链接:    图片链接{批次号}.xlsx
    文档目录:    文档\{产品编号}\
      泰文素材:    {产品编号}_泰文上架素材.xlsx
      导出文件:    {产品编号}_导出.xlsx
  固定素材:   W:\TH1\自动素材\
    模板:       import_template_CN.xlsx
    店铺、价格、类目只读金山文档《新品导入信息表》，见 kdocs_inputs.py
    分类覆盖:   workspace\category_override.json
  输出目录:   W:\TH1\自动素材\生成文件\

分类匹配优先级:
  1. category_override.json 手动指定
  2. 导出文件 D列的完整路径唯一精确匹配
  3. 素材文件产品规格 D列的唯一精确匹配
  重名、冲突或未匹配都会停止生成，由用户确认后写入覆盖表。
"""

import argparse
import sys
import os
import re
import json
import shutil
import random
import tempfile
import openpyxl
from pathlib import Path
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_CEILING

# ============================================================
# 路径配置
# ============================================================

def parse_args():
    parser = argparse.ArgumentParser(description="生成 Shopee 批量导入表")
    parser.add_argument("batch", help="批次号，例如 20260727")
    parser.add_argument(
        "--batch-root", type=Path, default=Path(r"W:\TH1\000盘货单"),
        help="盘货单批次根目录",
    )
    parser.add_argument(
        "--asset-dir", type=Path, default=Path(r"W:\TH1\自动素材"),
        help="固定素材目录",
    )
    parser.add_argument("--output-dir", type=Path, help="输出目录，默认为 <asset-dir>\生成文件")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="只执行前置检查，不生成或修改文件",
    )
    return parser.parse_args()


ARGS = parse_args()
BATCH_NO = ARGS.batch

# 批次相关路径（根据批次号自动构建）
BATCH_DIR = ARGS.batch_root / BATCH_NO
MATERIAL_DIR = BATCH_DIR / "文档"
IMAGE_LINK_FILE = BATCH_DIR / f"图片链接{BATCH_NO}.xlsx"

# 固定素材路径
ASSET_DIR = ARGS.asset_dir
TEMPLATE_FILE = ASSET_DIR / "import_template_CN.xlsx"
OUTPUT_DIR = ARGS.output_dir or (ASSET_DIR / "生成文件")
CATEGORY_OVERRIDE_FILE = ASSET_DIR / "workspace" / "category_override.json"

EXPECTED_HEADERS = [
    '分类ID*', '产品名称*', '供应商链接', 'Parent SKU', '产品描述*', '变种名称1',
    '变种选项1', '变种名称2', '变种选项2', 'SKU', '库存*', '价格*', '折扣活动ID',
    '促销价', '变种图', '产品主图*', '产品附属图1', '产品附属图2', '产品附属图3',
    '产品附属图4', '产品附属图5', '产品附属图6', '产品附属图7', '产品附属图8',
    '尺码表ID / 尺码图', '重量（g）*', '长（cm）', '宽（cm）', '高（cm）', '发货期（天）', '物品状况',
]


# ============================================================
# 数据读取函数
# ============================================================

def load_category_override():
    """加载分类覆盖配置 (产品编号 -> 分类ID)"""
    if CATEGORY_OVERRIDE_FILE.exists():
        with open(CATEGORY_OVERRIDE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError(f"分类覆盖文件顶层必须是 JSON 对象: {CATEGORY_OVERRIDE_FILE}")
        normalized = {
            str(product).strip(): str(category_id).strip()
            for product, category_id in data.items()
            if str(product).strip() and str(category_id).strip()
        }
        print(f"[INFO] 已加载分类覆盖配置: {len(normalized)} 条")
        return normalized
    else:
        print(f"[INFO] 分类覆盖配置文件不存在，将使用自动匹配")
        return {}


def read_store_table(rows):
    """读取店铺表，返回店铺信息列表"""

    stores = []
    seen_names = set()
    for row_idx, row in enumerate(rows[1:], start=2):
        if not row[0]:
            continue
        if len(row) < 2 or not row[1]:
            raise ValueError(f"店铺表第 {row_idx} 行缺少店铺名")
        store_name = str(row[1]).strip()
        if re.search(r'[<>:"/\\|?*]', store_name):
            raise ValueError(f"店铺名含 Windows 非法字符: {store_name}")
        if store_name.casefold() in seen_names:
            raise ValueError(f"店铺名重复: {store_name}")
        seen_names.add(store_name.casefold())
        stores.append({
            'idx': len(stores) + 1,
            'source_row': row_idx,
            'main_img_key': str(row[0]).strip(),
            'store_name': store_name,
            'prefix': str(row[2]).strip() if row[2] else '',
            'suffix': str(row[3]).strip() if row[3] else '',
            'discount_id': str(row[4]).strip() if row[4] else '',
        })
    return stores


def import_dimension(raw):
    """包装尺寸逐项向上取整；无有效数值时沿用缺失尺寸预检。"""
    try:
        value = Decimal(str(raw).strip())
        return int(value.to_integral_value(rounding=ROUND_CEILING)) if value.is_finite() else None
    except InvalidOperation:
        return None


def read_price_table(table):
    """读取价格表，返回 (prices_dict, not_sell_list)"""

    prices = {}
    not_sell = []
    rows = iter(table)
    headers = [str(value).strip() for value in next(rows)]
    fields = ['SKU', '定价', '重量（g）*', '长（cm）', '宽（cm）', '高（cm）']
    invalid = [name for name in fields if headers.count(name) != 1]
    if invalid:
        raise ValueError(f"价格表必需表头缺失或重复: {invalid}")
    columns = [headers.index(name) for name in fields]
    seen = set()
    for line, row in enumerate(rows, 2):
        raw_sku, price, weight, length, width, height = (row[i] for i in columns)
        if not raw_sku:
            continue
        sku = str(raw_sku).strip()
        if sku in seen:
            raise ValueError(f"价格表第 {line} 行 SKU 重复: {sku}")
        seen.add(sku)

        if isinstance(price, str) and '不卖' in price:
            not_sell.append(sku)
            continue
        prices[sku] = {
            'source_row': line,
            'price': price,
            'weight': weight,
            'length': import_dimension(length),
            'width': import_dimension(width),
            'height': import_dimension(height),
        }
    return prices, not_sell


def read_categories(rows):
    """读取分类表，建立多层索引映射。

    返回 dict:
      leaf_to_entries: 末级名 -> 全部候选 ID/路径
      path_to_ids:     完整路径 -> 全部 ID
      id_to_path:      分类ID -> 完整路径字符串
      all_cats:        全部记录列表
    """
    leaf_to_entries = defaultdict(list)
    path_to_ids = defaultdict(list)
    id_to_path = {}
    id_to_english = {}
    all_cats = []

    # kdocs_inputs 已按表头提取泰文五级、ID、英文五级，不含预售列。
    for line, row in enumerate(rows[1:], 2):
        if not any(row):
            continue
        if not row[5]:
            raise ValueError(f"类目表第 {line} 行缺少类目ID")
        cat_id = str(row[5]).strip()
        if not cat_id.isdigit() or cat_id in id_to_path:
            raise ValueError(f"类目表第 {line} 行类目ID无效或重复: {cat_id}")
        english = ' > '.join(str(x).strip() for x in row[6:11] if x and str(x).strip() != '—')
        if not english or not row[0] or str(row[0]).strip() == '—':
            raise ValueError(f"类目表第 {line} 行缺少泰文或英文路径")
        id_to_english[cat_id] = english
        path_parts = []
        for cell in row[:5]:
            if cell and str(cell).strip() and str(cell).strip() != '—':
                path_parts.append(str(cell).strip())
        if path_parts:
            leaf = path_parts[-1]
            path_str = ' > '.join(path_parts)
            leaf_to_entries[leaf].append({'id': cat_id, 'path': path_str, 'path_en': english})
            path_to_ids[path_str].append(cat_id)
            id_to_path[cat_id] = path_str
            all_cats.append({
                'id': cat_id,
                'leaf': leaf,
                'path': path_str,
                'path_parts': path_parts,
                'path_en': english,
            })
    duplicate_leaves = sum(1 for entries in leaf_to_entries.values() if len(entries) > 1)
    print(
        f"[INFO] 读取到 {len(leaf_to_entries)} 个末级分类, "
        f"{len(all_cats)} 条完整记录, {duplicate_leaves} 个重名末级"
    )
    return {
        'leaf_to_entries': dict(leaf_to_entries),
        'path_to_ids': dict(path_to_ids),
        'id_to_path': id_to_path,
        'id_to_english': id_to_english,
        'all_cats': all_cats,
    }


def read_image_links():
    """读取图片链接表，返回 {产品编号: [{name, url}, ...]}"""
    if not IMAGE_LINK_FILE.exists():
        print(f"[ERROR] 图片链接文件不存在: {IMAGE_LINK_FILE}")
        return {}

    wb = openpyxl.load_workbook(str(IMAGE_LINK_FILE), read_only=True)
    ws = wb.active

    image_links = defaultdict(list)
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row[0]:
            continue
        sub_dir = str(row[1]).strip() if row[1] else ''
        img_name = str(row[2]).strip() if row[2] else ''
        img_url = str(row[3]).strip() if row[3] else ''
        match = re.search(r'(\d+-\d+-\d+)', sub_dir)
        product_code = match.group(1) if match else sub_dir
        if product_code and img_name and img_url:
            image_links[product_code].append({'name': img_name, 'url': img_url})
    wb.close()
    return image_links


def read_product_material(product_code):
    """读取单个产品的泰文上架素材 (产品规格/泰文标题/商品详情页)"""
    product_dir = MATERIAL_DIR / product_code
    material_file = product_dir / f"{product_code}_泰文上架素材.xlsx"

    if not material_file.exists():
        return None

    wb = openpyxl.load_workbook(str(material_file), read_only=True)
    material = {'specs': [], 'titles': [], 'desc_parts': []}

    if '产品规格' in wb.sheetnames:
        ws = wb['产品规格']
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row[0]:
                continue
            material['specs'].append({
                'sku': str(row[0]).strip(),
                'variant_name': str(row[2]).strip() if row[2] else '',
                'category': str(row[3]).strip() if row[3] else '',
            })

    if '泰文标题' in wb.sheetnames:
        ws = wb['泰文标题']
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row[1]:
                continue
            material['titles'].append(str(row[1]).strip())

    if '商品详情页' in wb.sheetnames:
        ws = wb['商品详情页']
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row[3]:
                continue
            material['desc_parts'].append(str(row[3]).strip())

    wb.close()
    return material


def extract_category_from_export(product_code):
    """从导出文件的 D列 读取完整分类路径（素材文件可能被截断）

    返回有序的分类层级列表，或 None
    """
    export_file = MATERIAL_DIR / product_code / f"{product_code}_导出.xlsx"
    if not export_file.exists():
        return None

    wb = openpyxl.load_workbook(str(export_file), read_only=True)
    ws = wb.active
    d_val = ws.cell(2, 4).value
    wb.close()

    if not d_val:
        return None

    lines = [l.strip() for l in str(d_val).split('\n') if l.strip()]
    meaningful = [l for l in lines if l not in ('หมวดหมู่', 'Shopee')]
    return meaningful if meaningful else None


# ============================================================
# 分类匹配
# ============================================================

def match_category(cat_text, categories_map):
    """保守分类匹配，返回 (category_id, candidates)。

    cat_text: 多行文本(str) 或 已解析的层级列表(list)
    categories_map: read_categories() 返回的 dict
    """
    if not cat_text:
        return None, []

    # 统一处理为列表
    if isinstance(cat_text, str):
        lines = [l.strip() for l in cat_text.split('\n') if l.strip()]
        meaningful = [l for l in lines if l not in ('หมวดหมู่', 'Shopee')]
    else:
        meaningful = cat_text

    if not meaningful:
        return None, []

    last = meaningful[-1]
    full_path = ' > '.join(meaningful)

    # 策略1: 完整路径唯一精确匹配
    path_ids = categories_map['path_to_ids'].get(full_path, [])
    if len(path_ids) == 1:
        return path_ids[0], []

    # 策略2: 末级名只有唯一分类时才自动匹配
    exact_entries = categories_map['leaf_to_entries'].get(last, [])
    if len(exact_entries) == 1:
        return exact_entries[0]['id'], []
    if len(exact_entries) > 1:
        return None, exact_entries

    # 策略3: 清理替换字符后仍必须唯一
    last_clean = last.replace('\ufffd', '').strip()
    cleaned_matches = []
    for leaf, entries in categories_map['leaf_to_entries'].items():
        leaf_clean = leaf.replace('\ufffd', '').strip()
        if leaf_clean == last_clean:
            cleaned_matches.extend(entries)
    unique_ids = {entry['id'] for entry in cleaned_matches}
    if len(unique_ids) == 1:
        return next(iter(unique_ids)), []
    if cleaned_matches:
        return None, cleaned_matches

    # 不做包含或关键词猜测，避免在重名类目中选错。
    return None, []


# ============================================================
# 图片分类
# ============================================================

def classify_images(img_list):
    """将图片列表分类为 sku/主图/尺寸图/A+图/场景图/其他"""
    result = {
        'sku': [],
        'main': {},
        'size': [],
        'aplus': [],
        'scene': [],
        'other': [],
    }
    for img in img_list:
        name = img['name']
        name_lower = name.lower()
        name_bare = re.sub(r'\.(jpg|jpeg|png)$', '', name, flags=re.IGNORECASE).strip()

        if (name_lower.startswith('sku') or name_lower == 'sku'
                or re.match(r'^sku-\d+', name_bare) or name_bare == 'SKU-SET'):
            result['sku'].append(img)
        elif re.match(r'^主图\d+$', name_bare) or re.match(r'^主图\s*\(\d+\)$', name_bare):
            # 归一化: "主图 (1)" -> "主图1"，与店铺表主图编号格式对齐
            m = re.match(r'^主图\s*\((\d+)\)$', name_bare)
            key = f"主图{m.group(1)}" if m else name_bare
            result['main'][key] = img['url']
        elif '尺寸' in name_bare:
            result['size'].append(img)
        elif 'A+' in name_bare:
            result['aplus'].append(img)
        elif '场景' in name_bare:
            result['scene'].append(img)
        else:
            result['other'].append(img)
    return result


def natural_key(value):
    """用数字自然顺序排序：图2 在 图10 之前。"""
    return [int(part) if part.isdigit() else part.casefold()
            for part in re.split(r'(\d+)', str(value))]


def dedupe_images(images, excluded_urls=None):
    """按 URL 去重，并排除主图等已使用 URL。"""
    excluded = set(excluded_urls or [])
    seen = set(excluded)
    result = []
    for img in images:
        url = img.get('url', '')
        if not url or url in seen:
            continue
        seen.add(url)
        result.append(img)
    return result


# ============================================================
# 标题 & 价格
# ============================================================

def get_title_for_store(titles, store_idx, used_titles_map, product_code):
    """为店铺选择不重复的标题"""
    key = product_code
    if key not in used_titles_map:
        used_titles_map[key] = set()

    idx = (store_idx - 1) % len(titles)
    title = titles[idx]
    attempts = 0
    while title in used_titles_map[key] and attempts < len(titles):
        idx = (idx + 1) % len(titles)
        title = titles[idx]
        attempts += 1
    used_titles_map[key].add(title)
    return title


def calculate_price(price_str):
    """计算价格: ceil(促销价 / 0.5)"""
    try:
        value = Decimal(str(price_str).strip())
        if not value.is_finite() or value <= 0:
            raise ValueError("促销价必须是正数")
        return int((value / Decimal('0.5')).to_integral_value(rounding=ROUND_CEILING))
    except (InvalidOperation, ValueError, AttributeError) as exc:
        raise ValueError(f"无效促销价: {price_str!r}") from exc


# ============================================================
# 生成导入表
# ============================================================

def generate_import_for_store(
        store, product_info_map, prices, not_sell_skus, used_titles_map, output_dir):
    """为单个店铺生成导入表，返回写入行数"""
    output_file = output_dir / f"{store['store_name']}-Import-{BATCH_NO}.xlsx"
    shutil.copy2(str(TEMPLATE_FILE), str(output_file))

    wb = openpyxl.load_workbook(str(output_file))
    ws = wb.active

    if ws.max_row > 1:
        ws.delete_rows(2, ws.max_row - 1)

    current_row = 2
    row_count = 0

    for product_code in sorted(product_info_map.keys()):
        product = product_info_map[product_code]
        cat_id = product['cat_id']
        if not cat_id:
            continue

        title = get_title_for_store(product['titles'], store['idx'], used_titles_map, product_code)

        # 描述: 店铺开头 + 产品详情 + 店铺结尾
        desc_text = '\n'.join(product['desc_parts']) if product['desc_parts'] else ''
        desc_parts = []
        if store['prefix']:
            desc_parts.append(store['prefix'])
        if desc_text:
            desc_parts.append(desc_text)
        if store['suffix']:
            desc_parts.append(store['suffix'])
        description = '\n'.join(desc_parts)

        main_img_url = product['imgs']['main'].get(store['main_img_key'], '')

        size_imgs = sorted(product['imgs']['size'], key=lambda x: natural_key(x['name']))
        aplus_imgs = sorted(product['imgs']['aplus'], key=lambda x: natural_key(x['name']))
        other_imgs = sorted(product['imgs']['other'], key=lambda x: natural_key(x['name']))
        scene_imgs = sorted(product['imgs']['scene'], key=lambda x: natural_key(x['name']))

        # 每个“店铺×产品”只选一次附属图，同 Parent SKU 的所有变体复用。
        rng = random.Random(f"{BATCH_NO}|{store['store_name']}|{product_code}")
        scene_subset = scene_imgs if len(scene_imgs) <= 3 else rng.sample(scene_imgs, 3)
        secondary_imgs = dedupe_images(
            size_imgs + aplus_imgs + other_imgs + scene_subset,
            excluded_urls=[main_img_url],
        )
        if len(secondary_imgs) < 8:
            main_pool = [
                {'name': key, 'url': url}
                for key, url in sorted(
                    product['imgs']['main'].items(), key=lambda item: natural_key(item[0])
                )
            ]
            secondary_imgs = dedupe_images(
                secondary_imgs + main_pool,
                excluded_urls=[main_img_url],
            )
        secondary_imgs = secondary_imgs[:8]

        for spec in product['specs']:
            sku = spec['sku']
            if sku in not_sell_skus:
                continue
            if sku not in prices:
                continue

            price_data = prices[sku]
            if any(price_data[field] is None for field in ('weight', 'length', 'width', 'height')):
                raise ValueError(f"SKU {sku} 的重量/长/宽/高不完整")

            calc_price = calculate_price(price_data['price'])

            # 写入 31 列 (A-AE)
            ws.cell(current_row, 1, cat_id)          # A 分类ID
            ws.cell(current_row, 2, title)            # B 标题
            ws.cell(current_row, 3, '')               # C 供应商链接
            ws.cell(current_row, 4, product_code)     # D Parent SKU
            ws.cell(current_row, 5, description)      # E 描述
            ws.cell(current_row, 6, 'Spec')           # F 变种1名称
            ws.cell(current_row, 7, spec['variant_name'])  # G 变种1选项
            ws.cell(current_row, 8, '')               # H 变种2
            ws.cell(current_row, 9, '')               # I 变种2
            ws.cell(current_row, 10, sku)             # J SKU
            ws.cell(current_row, 11, 0)               # K 库存
            ws.cell(current_row, 12, calc_price)      # L 定价
            ws.cell(current_row, 13, store['discount_id'])  # M 折扣活动ID
            ws.cell(current_row, 14, price_data['price'])   # N 促销价
            ws.cell(current_row, 15, '')              # O 生成阶段暂留空，后续视觉匹配后填充
            ws.cell(current_row, 16, main_img_url)    # P 主图

            for i in range(8):                        # Q-X 附属图
                if i < len(secondary_imgs):
                    ws.cell(current_row, 17 + i, secondary_imgs[i]['url'])
                else:
                    ws.cell(current_row, 17 + i, '')

            ws.cell(current_row, 25, '')              # Y 留空
            ws.cell(current_row, 26, price_data['weight'])  # Z 重量
            ws.cell(current_row, 27, price_data['length'])  # AA 长
            ws.cell(current_row, 28, price_data['width'])   # AB 宽
            ws.cell(current_row, 29, price_data['height'])  # AC 高
            ws.cell(current_row, 30, '')              # AD 留空
            ws.cell(current_row, 31, 1)               # AE 物品状况

            current_row += 1
            row_count += 1

    wb.save(str(output_file))
    wb.close()
    return row_count


# ============================================================
# 主流程
# ============================================================

def validate_template():
    wb = openpyxl.load_workbook(str(TEMPLATE_FILE), read_only=True, data_only=False)
    ws = wb.active
    headers = [ws.cell(1, col).value for col in range(1, 32)]
    max_column = ws.max_column
    wb.close()
    if max_column != 31 or headers != EXPECTED_HEADERS:
        raise ValueError(
            f"模板表头不符合 31 列 A-AE 契约: {TEMPLATE_FILE}"
        )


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


def validate_generated_file(path, expected_rows):
    """回读生成文件，验证核心不变量。"""
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    ws = wb.active
    headers = [ws.cell(1, col).value for col in range(1, 32)]
    errors = []
    warnings = []
    row_count = 0
    product_signatures = defaultdict(set)
    if ws.max_column != 31 or headers != EXPECTED_HEADERS:
        errors.append("表头或列数不符合 A-AE 契约")
    for row_idx, row in enumerate(ws.iter_rows(min_row=2, max_col=31, values_only=True), 2):
        if not any(value is not None for value in row):
            continue
        row_count += 1
        required = {
            'A分类ID': row[0], 'B标题': row[1], 'D Parent SKU': row[3],
            'E描述': row[4], 'J SKU': row[9], 'L价格': row[11],
            'N促销价': row[13], 'P主图': row[15], 'Z重量': row[25],
        }
        missing = [name for name, value in required.items() if value in (None, '')]
        if missing:
            errors.append(f"第 {row_idx} 行必填缺失: {', '.join(missing)}")
        if any(type(v) is not int for v in row[26:29]):
            errors.append(f"第 {row_idx} 行 AA–AC 长宽高必须为数值整数")
        if row[14] not in (None, ''):
            errors.append(f"第 {row_idx} 行 O 列应在生成阶段留空")
        secondary = [url for url in row[16:24] if url]
        if len(secondary) < 8:
            warnings.append(f"第 {row_idx} 行附属图仅 {len(secondary)} 张")
        if len(secondary) != len(set(secondary)):
            errors.append(f"第 {row_idx} 行 Q-X 存在重复 URL")
        if row[15] and row[15] in secondary:
            errors.append(f"第 {row_idx} 行 P 主图在 Q-X 中重复")
        product_signatures[row[3]].add((row[4], row[15], tuple(row[16:24])))
    if row_count != expected_rows:
        errors.append(f"行数 {row_count} 与预期 {expected_rows} 不一致")
    for product_code, signatures in product_signatures.items():
        if len(signatures) > 1:
            errors.append(f"{product_code} 的变体行 E/P/Q-X 不一致")
    wb.close()
    return errors, warnings


def commit_staged_files(staged_files):
    """提交已完整验证的文件；失败时恢复本次已替换的旧文件。"""
    backup_dir = staged_files[0].parent / 'backups'
    backup_dir.mkdir(exist_ok=True)
    committed = []
    backups = {}
    try:
        for staged in staged_files:
            final_path = OUTPUT_DIR / staged.name
            if final_path.exists():
                backup_path = backup_dir / staged.name
                shutil.copy2(final_path, backup_path)
                backups[final_path] = backup_path
            os.replace(staged, final_path)
            committed.append(final_path)
    except Exception:
        for final_path in reversed(committed):
            backup_path = backups.get(final_path)
            if backup_path and backup_path.exists():
                os.replace(backup_path, final_path)
            elif final_path.exists():
                final_path.unlink()
        raise


def main():
    print(f"\n{'='*60}")
    print(f"Shopee批量导入表生成工具")
    print(f"批次: {BATCH_NO}")
    print(f"{'='*60}\n")

    # 1. 前置检查
    required_paths = [
        MATERIAL_DIR, IMAGE_LINK_FILE, TEMPLATE_FILE,
    ]
    missing_paths = [str(path) for path in required_paths if not path.exists()]
    if missing_paths:
        for path in missing_paths:
            print(f"[ERROR] 必需输入不存在: {path}")
        return 2
    validate_template()

    # 2. 读取所有输入数据
    category_override = load_category_override()

    from kdocs_inputs import read_online, LINK
    print(f"[INFO] 正在只读金山文档《新品导入信息表》 {LINK}", flush=True)
    try:
        tables, online_source = read_online()
        stores = read_store_table(tables['店铺表'])
        prices, not_sell_skus = read_price_table(tables['价格表'])
        categories_map = read_categories(tables['类目表'])
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        print(f"[ERROR] 在线输入读取或校验失败，已停止，未回退本地表。{exc}")
        return 2
    print(f"[INFO] 金山文档版本 {online_source['version']}，有效记录 {online_source['rows']}")
    if not stores:
        print("[ERROR] 店铺表没有可用店铺")
        return 2

    print(f"[INFO] 共 {len(prices)} 个SKU，{len(not_sell_skus)} 个'单个不卖'")

    print("[INFO] 读取图片链接...")
    image_links = read_image_links()
    print(f"[INFO] 共 {len(image_links)} 个产品的图片")

    # 3. 读取产品素材 + 匹配分类
    print("[INFO] 读取产品素材...")
    product_info_map = {}
    skipped_products = []
    unmatched_categories = []
    category_conflicts = []
    category_selections = {}
    data_errors = []
    warnings = []

    for product_code in sorted(os.listdir(str(MATERIAL_DIR))):
        product_dir = MATERIAL_DIR / product_code
        if not product_dir.is_dir():
            continue

        material = read_product_material(product_code)
        if not material:
            skipped_products.append({'product': product_code, 'reason': '缺少泰文上架素材'})
            continue
        if not material['specs'] or not material['titles']:
            skipped_products.append({'product': product_code, 'reason': '缺少产品规格或泰文标题'})
            continue

        spec_skus = [spec['sku'] for spec in material['specs']]
        duplicate_skus = sorted({sku for sku in spec_skus if spec_skus.count(sku) > 1})
        if duplicate_skus:
            data_errors.append({'product': product_code, 'reason': '素材 SKU 重复', 'skus': duplicate_skus})

        # 分类匹配: 覆盖配置优先；自动匹配只接受唯一结果。
        cat_id = category_override.get(product_code)
        category_source = 'override' if cat_id else None
        export_cats = extract_category_from_export(product_code)
        export_id, export_candidates = match_category(export_cats, categories_map)
        mat_cat = material['specs'][0]['category'] if material['specs'] else ''
        material_id, material_candidates = match_category(mat_cat, categories_map)

        if cat_id and cat_id not in categories_map['id_to_path']:
            data_errors.append({
                'product': product_code,
                'reason': '分类覆盖 ID 不在类目表中',
                'category_id': cat_id,
            })
            cat_id = None
        elif not cat_id:
            if export_id and material_id and export_id != material_id:
                category_conflicts.append({
                    'product': product_code,
                    'export_id': export_id,
                    'export_path': categories_map['id_to_path'].get(export_id),
                    'export_path_en': categories_map['id_to_english'].get(export_id),
                    'material_id': material_id,
                    'material_path': categories_map['id_to_path'].get(material_id),
                    'material_path_en': categories_map['id_to_english'].get(material_id),
                })
            else:
                cat_id = export_id or material_id
                category_source = 'export+material' if export_id and material_id else (
                    'export' if export_id else ('material' if material_id else None)
                )

        if not cat_id:
            candidates = export_candidates or material_candidates
            unmatched_categories.append({
                'product': product_code,
                'hint': export_cats[-1] if export_cats else mat_cat,
                'candidates': candidates[:10],
            })
            continue

        category_selections[product_code] = {
            'id': cat_id,
            'path': categories_map['id_to_path'].get(cat_id),
            'path_en': categories_map['id_to_english'].get(cat_id),
            'source': category_source,
            'requires_semantic_review': category_source != 'override',
        }

        # 分类图片
        imgs = classify_images(image_links.get(product_code, []))

        product_info_map[product_code] = {
            'specs': material['specs'],
            'titles': material['titles'],
            'desc_parts': material['desc_parts'],
            'cat_id': cat_id,
            'imgs': imgs,
        }

        if len(material['titles']) < len(stores):
            warnings.append({
                'product': product_code,
                'reason': '标题数少于店铺数，部分店铺将复用标题',
                'titles': len(material['titles']),
                'stores': len(stores),
            })
        missing_main = [
            store['store_name'] for store in stores
            if store['main_img_key'] not in imgs['main']
        ]
        if missing_main:
            data_errors.append({
                'product': product_code,
                'reason': '缺少店铺主图',
                'stores': missing_main,
            })
        available_secondary_urls = {
            img['url'] for group in ('size', 'aplus', 'other', 'scene') for img in imgs[group]
        } | set(imgs['main'].values())
        if len(available_secondary_urls) < 9:
            warnings.append({
                'product': product_code,
                'reason': '可用图片可能不足主图+8张附属图',
                'unique_urls': len(available_secondary_urls),
            })

        for spec in material['specs']:
            sku = spec['sku']
            if sku in not_sell_skus:
                continue
            if sku not in prices:
                data_errors.append({'product': product_code, 'sku': sku, 'reason': '价格表无此 SKU'})
                continue
            price_data = prices[sku]
            try:
                calculate_price(price_data['price'])
            except ValueError as exc:
                data_errors.append({'product': product_code, 'sku': sku,
                                    '价格表行号': price_data['source_row'], 'reason': str(exc)})
            missing_dims = [
                field for field in ('weight', 'length', 'width', 'height')
                if price_data[field] is None
            ]
            if missing_dims:
                data_errors.append({
                    'product': product_code, 'sku': sku,
                    '价格表行号': price_data['source_row'],
                    'reason': '重量/长/宽/高不完整', 'missing': missing_dims,
                })

    print(f"[INFO] 共 {len(product_info_map)} 个产品就绪")
    if skipped_products:
        print(f"[WARN] 跳过 {len(skipped_products)} 个产品: {skipped_products}")

    hard_errors = []
    hard_errors.extend(data_errors)
    hard_errors.extend({'reason': '分类未唯一匹配', **item} for item in unmatched_categories)
    hard_errors.extend({'reason': '导出分类与素材分类冲突', **item} for item in category_conflicts)

    preflight = {
        'online_source': online_source,
        'status': 'failed' if hard_errors else 'passed',
        'batch': BATCH_NO,
        'products_ready': len(product_info_map),
        'stores': len(stores),
        'skipped_products': skipped_products,
        'category_selections': category_selections,
        'errors': hard_errors,
        'warnings': warnings,
    }
    print(f"[INFO] 前置检查: {len(hard_errors)} 个错误, {len(warnings)} 个警告")
    if hard_errors:
        for issue in hard_errors[:20]:
            print(f"[ERROR] {issue}")
        print(f"[提示] 价格或包装请核对在线价格表 {LINK}，分类问题核对类目与覆盖配置 {CATEGORY_OVERRIDE_FILE}")
        return 2

    if not product_info_map:
        print("[ERROR] 没有可用的产品数据，无法生成")
        return 2

    if ARGS.dry_run:
        print("[DONE] dry-run 前置检查通过，未写入任何文件")
        return 0

    # 4. 为每个店铺生成导入表
    print("\n[INFO] 开始生成导入表...")
    os.makedirs(str(OUTPUT_DIR), exist_ok=True)

    used_titles_map = {}
    store_results = {}
    validation_warnings = {}
    staged_files = []
    save_failures = []

    with tempfile.TemporaryDirectory(prefix=f".shopee-{BATCH_NO}-", dir=OUTPUT_DIR) as temp_dir:
        staging_dir = Path(temp_dir)
        for store in stores:
            print(f"[INFO] 生成 {store['store_name']}...", end='')
            try:
                row_count = generate_import_for_store(
                    store, product_info_map, prices, not_sell_skus, used_titles_map, staging_dir
                )
                staged = staging_dir / f"{store['store_name']}-Import-{BATCH_NO}.xlsx"
                errors, file_warnings = validate_generated_file(staged, row_count)
                if errors:
                    raise ValueError('; '.join(errors[:20]))
                validation_warnings[store['store_name']] = file_warnings
                staged_files.append(staged)
                store_results[store['store_name']] = row_count
                print(f" {row_count} 行")
            except (PermissionError, OSError, ValueError) as exc:
                save_failures.append({'store': store['store_name'], 'error': str(exc)})
                print(f" [FAILED] {exc}")

        if save_failures:
            failure_report = {**preflight, 'status': 'generation_failed', 'save_failures': save_failures}
            write_json_atomic(OUTPUT_DIR / f"report_{BATCH_NO}_failed.json", failure_report)
            print("[ERROR] 生成或验证失败，正式文件未提交")
            return 3

        try:
            commit_staged_files(staged_files)
        except (PermissionError, OSError) as exc:
            failure_report = {
                **preflight, 'status': 'commit_failed',
                'save_failures': [{'store': '*', 'error': str(exc)}],
            }
            write_json_atomic(OUTPUT_DIR / f"report_{BATCH_NO}_failed.json", failure_report)
            print(f"[ERROR] 提交失败，已尝试恢复旧文件: {exc}")
            return 3

    # 5. 保存报告
    report = {
        'online_source': online_source,
        'status': 'generated_o_blank',
        'batch': BATCH_NO,
        'stores': store_results,
        'total_stores': len(store_results),
        'total_products': len(product_info_map),
        'total_rows_per_store': next(iter(store_results.values()), 0),
        'skipped_products': skipped_products,
        'unmatched_categories': unmatched_categories,
        'category_conflicts': category_conflicts,
        'category_selections': category_selections,
        'warnings': warnings,
        'errors': [],
        'validation_warnings': validation_warnings,
        'not_sell_skus': sorted(not_sell_skus),
        'save_failures': save_failures,
    }

    report_file = OUTPUT_DIR / f"report_{BATCH_NO}.json"
    write_json_atomic(report_file, report)

    # 6. 汇总
    print(f"\n{'='*60}")
    print(f"[DONE] 生成完成!")
    print(f"  批次号:       {BATCH_NO}")
    print(f"  产品数:       {len(product_info_map)}")
    print(f"  店铺数:       {len(store_results)}")
    first_store = list(store_results.values())[0] if store_results else 0
    print(f"  每店行数:     {first_store}")
    print(f"  输出目录:     {OUTPUT_DIR}")
    print(f"  报告文件:     {report_file}")
    print("  O 列状态:     已按生成阶段约定留空")
    review_count = sum(1 for item in category_selections.values() if item['requires_semantic_review'])
    if review_count:
        print(f"  [REVIEW] {review_count} 个自动分类需按标题语义复核")
    print(f"{'='*60}\n")
    return 0


if __name__ == '__main__':
    sys.exit(main())
