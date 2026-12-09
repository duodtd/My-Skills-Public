---
name: inventory-folder-creator
description: 从盘货单xlsx读取产品编号，去重后在文档文件夹下按编号创建子文件夹。用于盘货单目录初始化。
metadata:
  version: "1.0.0"
---

# ⭐ [盘货] 创建产品文件夹

## 适用场景
用户给出盘货单目录路径（如 W:\TH1\000盘货单\YYYYMMDD 或 YYYYMMDD-B），需要读取 xlsx 中的产品编号并按编号创建文件夹。

## 步骤

1. 用 `ls` 列出目录内容，找到"泰印桥联YYYYMMDD[-B]盘货单 - 美工.xlsx"文件
2. 用 Python+openpyxl 读取 xlsx，sheet 名为 "TH"，产品编号在第3列（C列，min_col=3, max_col=3），从第2行开始（跳过表头）
3. 去重得到唯一产品编号列表
4. 在目录下创建"文档"子文件夹（如不存在），在其中为每个编号创建同名文件夹
5. 报告：总行数、唯一编号数、已创建/已存在数量

## Python 脚本模板

### 读取产品编号
```python
import openpyxl, json
wb = openpyxl.load_workbook(r"<xlsx路径>", data_only=True, read_only=True)
ws = wb["TH"]
product_ids = []
for row in ws.iter_rows(min_row=2, min_col=3, max_col=3, values_only=True):
    val = row[0]
    if val and str(val).strip():
        product_ids.append(str(val).strip())
wb.close()
unique_ids = sorted(set(product_ids))
# Windows终端cp936编码问题：写JSON文件再用Read工具读取
with open(r"<工作目录>\product_ids.json", "w", encoding="utf-8") as f:
    json.dump({"total_rows": len(product_ids), "unique_count": len(unique_ids), "unique_ids": unique_ids}, f, ensure_ascii=False, indent=2)
```

### 创建文件夹
```python
import os
base = r"<目录路径>\文档"
for pid in unique_ids:
    path = os.path.join(base, pid)
    if not os.path.exists(path):
        os.makedirs(path)
```

## 注意事项
- Python 路径：/c/Users/ExampleUser/AppData/Local/Programs/Python/Python314/python.exe
- Windows 终端用 cp936，Python print 中文会乱码；结果写 JSON 文件再用 Read 工具读取
- WPS 打开 xlsx 时可能锁文件，需先 taskkill /f /im wps.exe; taskkill /f /im et.exe
- 文件名可能含 -B 后缀（如 20260713-B），需从实际目录名提取

## 验证
- 创建后用 ls 确认文件夹数量与唯一编号数一致
