# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


parser = argparse.ArgumentParser(description="执行 SP 库存商品汇总全流程")
parser.add_argument("root", nargs="?", default=r"E:\折扣组检查", help="数据根目录")
args = parser.parse_args()

script_dir = Path(__file__).resolve().parent
steps = [
    "merge_inventory.py",
    "match_root_stock.py",
    "merge_product_summaries.py",
    "filter_product_summaries.py",
]

for index, script_name in enumerate(steps, start=1):
    print(f"\n=== 步骤 {index}/{len(steps)}: {script_name} ===")
    subprocess.run(
        [sys.executable, "-X", "utf8", str(script_dir / script_name), str(Path(args.root).resolve())],
        check=True,
    )

print("\n全流程完成")
