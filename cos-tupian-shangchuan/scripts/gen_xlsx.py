# -*- coding: utf-8 -*-
"""
生成xlsx图片链接清单（带核查/跳过机制）
用法: py gen_xlsx.py <盘货单目录路径> [COS桶名]

核查机制:
1. 启动时若合并xlsx 图片链接{date}.xlsx 已存在，则读取行数与预期比较，一致则跳过全部生成。
2. 逐产品生成前检查 产品编号.xlsx 是否已存在，存在且行数匹配则跳过。
3. 提取产品编号时自动去除前导分隔符（-、—、_、空格）。

生成:
- 每个产品文件夹内: 产品编号.xlsx
- 盘货单目录下: 图片链接+盘货单日期.xlsx (合并所有产品)
"""
import os
import sys
import re
import json
from urllib.parse import quote
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side

CONFIG_PATH = r"C:\Users\ExampleUser\Desktop\图床只读服务\config.json"
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif'}
SKIP_DIRS = {'文档'}


def extract_product_number(folder_name):
    """提取纯数字产品编号，如 '6-7-090'，去除前导分隔符"""
    m = re.search(r'编号(.+)', folder_name)
    raw = m.group(1) if m else folder_name
    return raw.strip().lstrip('-—_ ')


def extract_date(base_dir):
    """从目录路径提取日期（最后8位数字）"""
    dirname = os.path.basename(base_dir)
    m = re.search(r'(\d{8})', dirname)
    return m.group(1) if m else dirname


def collect_images(item_path):
    """收集产品文件夹根目录的图片（不递归子文件夹）"""
    images = []
    for f in sorted(os.listdir(item_path)):
        fp = os.path.join(item_path, f)
        if not os.path.isfile(fp):
            continue
        if os.path.splitext(f)[1].lower() not in IMAGE_EXTS:
            continue
        if f.startswith('~$'):
            continue
        images.append(f)
    return images


def cos_url(bucket, region, date, product_number, filename):
    """生成COS公网URL"""
    path = "{d}/{p}/{f}".format(d=date, p=product_number, f=filename)
    parts = path.split('/')
    encoded = '/'.join(quote(p, safe='') for p in parts)
    return "https://{b}.cos.{r}.myqcloud.com/{e}".format(b=bucket, r=region, e=encoded)


def write_xlsx(ws, start_row, cos_date, product_number, images, bucket, region):
    """写入xlsx数据行，返回下一行行号"""
    thin = Side(style='thin', color='CCCCCC')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for fname in images:
        url = cos_url(bucket, region, cos_date, product_number, fname)
        name_without_ext = os.path.splitext(fname)[0]
        ws.cell(row=start_row, column=1, value=cos_date).border = border
        ws.cell(row=start_row, column=2, value=product_number).border = border
        ws.cell(row=start_row, column=3, value=name_without_ext).border = border
        url_cell = ws.cell(row=start_row, column=4, value=url)
        url_cell.border = border
        url_cell.font = Font(color='0563C1', underline='single')
        start_row += 1
    return start_row


def create_header(ws):
    """创建表头"""
    headers = ['盘货单日期', '产品编号', '图片名称', '图片URL']
    header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
    header_font = Font(color='FFFFFF', bold=True, size=11)
    thin = Side(style='thin', color='CCCCCC')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        cell.border = border

    ws.column_dimensions['A'].width = 14
    ws.column_dimensions['B'].width = 16
    ws.column_dimensions['C'].width = 35
    ws.column_dimensions['D'].width = 90


def xlsx_data_rows(xlsx_path):
    """返回xlsx中数据行数（不含表头），失败返回None"""
    try:
        wb = load_workbook(xlsx_path, read_only=True, data_only=True)
        ws = wb.active
        max_row = ws.max_row or 0
        wb.close()
        return max(0, max_row - 1)
    except Exception:
        return None


def main():
    if len(sys.argv) < 2:
        print("用法: py gen_xlsx.py <盘货单目录路径> [COS桶名]")
        sys.exit(1)

    base_dir = sys.argv[1]
    cos_date = extract_date(base_dir)

    # 加载COS配置
    with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
        cfg = json.load(f)

    if len(sys.argv) >= 3:
        cfg['bucket'] = sys.argv[2]

    bucket = cfg['bucket']
    region = cfg['region']

    print(f"盘货单目录: {base_dir}")
    print(f"盘货单日期: {cos_date}")
    print(f"COS桶: {bucket}")
    print()

    # 扫描产品文件夹
    products = []
    for item in sorted(os.listdir(base_dir)):
        item_path = os.path.join(base_dir, item)
        if not os.path.isdir(item_path):
            continue
        if item in SKIP_DIRS or item.startswith('~$'):
            continue
        product_number = extract_product_number(item)
        images = collect_images(item_path)
        if images:
            products.append((product_number, item_path, images))

    total = sum(len(p[2]) for p in products)
    print(f"共 {len(products)} 个产品, {total} 张图片")
    print()

    # ====== 核查1: 合并xlsx整体核查 ======
    merged_path = os.path.join(base_dir, "图片链接{}.xlsx".format(cos_date))
    if os.path.isfile(merged_path):
        rows = xlsx_data_rows(merged_path)
        if rows is not None and rows == total:
            print("[核查] 检测到 图片链接{}.xlsx 已存在且数据行数匹配（{}行），跳过全部生成。".format(cos_date, rows))
            return

    # ====== 生成每个产品的xlsx（带跳过核查） ======
    product_skipped = 0
    product_written = 0
    for product_number, item_path, images in products:
        xlsx_path = os.path.join(item_path, "{}.xlsx".format(product_number))
        # ====== 核查2: 逐产品xlsx存在性+行数核查 ======
        if os.path.isfile(xlsx_path):
            rows = xlsx_data_rows(xlsx_path)
            if rows is not None and rows == len(images):
                print(f"  [跳过] {product_number}.xlsx  已存在，{rows}行匹配")
                product_skipped += 1
                continue

        wb = Workbook()
        ws = wb.active
        ws.title = "图片链接"
        create_header(ws)
        write_xlsx(ws, 2, cos_date, product_number, images, bucket, region)
        wb.save(xlsx_path)
        print(f"  [生成] {product_number}.xlsx  ({len(images)} 行)")
        product_written += 1

    print(f"\n产品xlsx: 生成 {product_written}, 跳过 {product_skipped}")

    # ====== 生成合并xlsx ======
    wb_merged = Workbook()
    ws_merged = wb_merged.active
    ws_merged.title = "图片链接"
    create_header(ws_merged)

    row_idx = 2
    for product_number, item_path, images in products:
        row_idx = write_xlsx(ws_merged, row_idx, cos_date, product_number, images, bucket, region)

    wb_merged.save(merged_path)
    print(f"\n合并文件: 图片链接{cos_date}.xlsx  ({total} 行)")
    print(f"保存到: {merged_path}")


if __name__ == '__main__':
    main()
