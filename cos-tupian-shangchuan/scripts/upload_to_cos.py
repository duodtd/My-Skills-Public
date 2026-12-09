# -*- coding: utf-8 -*-
"""
COS图片批量上传脚本（带核查/跳过机制）
用法: py upload_to_cos.py <盘货单目录路径> [COS桶名]

核查机制:
1. 逐张图片上传前，先 head_object 检查COS是否已有该文件，若存在且Content-Length与本地一致则跳过。
2. 提取产品编号时自动去除前导分隔符（-、—、_、空格）。
3. 不生成任何结果文件，完全依赖COS端核查。
"""
import os
import sys
import re
import json
import mimetypes
from qcloud_cos import CosConfig, CosS3Client
from qcloud_cos.cos_exception import CosServiceError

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


def cos_object_exists(client, bucket, cos_key, expected_size):
    """检查COS上对象是否存在且大小匹配"""
    try:
        resp = client.head_object(Bucket=bucket, Key=cos_key)
        remote_len = int(resp.get('Content-Length', 0) or 0)
        if expected_size is not None and remote_len != expected_size:
            return False
        return True
    except CosServiceError as e:
        if e.get_status_code() == 404:
            return False
        raise


def upload_file(client, bucket, local_path, cos_key, max_retries=3):
    """上传单个文件，带重试"""
    content_type = mimetypes.guess_type(local_path)[0] or 'application/octet-stream'
    for attempt in range(max_retries):
        try:
            with open(local_path, 'rb') as fp:
                client.put_object(
                    Bucket=bucket,
                    Body=fp,
                    Key=cos_key,
                    ContentType=content_type,
                )
            return True, None
        except Exception as e:
            if attempt < max_retries - 1:
                continue
            return False, str(e)


def main():
    if len(sys.argv) < 2:
        print("用法: py upload_to_cos.py <盘货单目录路径> [COS桶名]")
        sys.exit(1)

    base_dir = sys.argv[1]
    cos_date = extract_date(base_dir)

    # 加载COS配置
    with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
        cfg = json.load(f)

    if len(sys.argv) >= 3:
        cfg['bucket'] = sys.argv[2]

    config = CosConfig(Region=cfg['region'], SecretId=cfg['secret_id'], SecretKey=cfg['secret_key'])
    client = CosS3Client(config)
    bucket = cfg['bucket']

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
            print(f"  {product_number}: {len(images)} 张图片")

    total = sum(len(p[2]) for p in products)
    print(f"\n共 {len(products)} 个产品, {total} 张图片")
    print()

    # ====== 上传（带逐图核查跳过） ======
    success = 0
    skipped = 0
    failed = 0
    failed_list = []
    done = 0

    for product_number, item_path, images in products:
        for fname in images:
            local_path = os.path.join(item_path, fname)
            cos_key = "{d}/{p}/{f}".format(d=cos_date, p=product_number, f=fname)
            try:
                local_size = os.path.getsize(local_path)
            except OSError:
                local_size = None

            # ====== 逐图COS存在性核查 ======
            try:
                if cos_object_exists(client, bucket, cos_key, local_size):
                    skipped += 1
                    done += 1
                    if done % 50 == 0:
                        print(f"  进度: 已处理 {done}/{total} (上传{success} 跳过{skipped} 失败{failed})")
                    continue
            except Exception as e:
                # head_object 异常不阻断上传，直接进入上传流程
                pass

            ok, err = upload_file(client, bucket, local_path, cos_key)
            done += 1
            if ok:
                success += 1
                if done % 50 == 0:
                    print(f"  进度: 已处理 {done}/{total} (上传{success} 跳过{skipped} 失败{failed})")
            else:
                failed += 1
                failed_list.append({'key': cos_key, 'error': err})
                print(f"  FAIL: {cos_key} -> {err}")

    print(f"\n处理完成: 新上传 {success}, 已存在跳过 {skipped}, 失败 {failed}")


if __name__ == '__main__':
    main()
