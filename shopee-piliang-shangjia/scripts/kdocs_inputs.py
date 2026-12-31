"""只读金山文档《新品导入信息表》。不下载工作簿，不跨运行缓存。"""
import json
import os
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path

FILE_ID = os.environ.get("KDOCS_PRODUCT_FILE_ID", "").strip()
LINK = os.environ.get("KDOCS_PRODUCT_URL", "").strip()
LEVELS = "一二三四五"
COLUMNS = {
    "店铺表": ["主图编号", "店铺名", "开头", "结尾", "折扣活动"],
    "价格表": ["SKU", "定价", "重量（g）*", "长（cm）", "宽（cm）", "高（cm）"],
    "类目表": [f"泰文{i}级类目" for i in LEVELS] + ["类目ID"] + [f"英文{i}级类目" for i in LEVELS],
}


def _read(action, **params):
    if not FILE_ID:
        raise ValueError("请先设置 KDOCS_PRODUCT_FILE_ID")
    service = "drive" if action == "get-file-info" else "sheet"
    # 临时文件仅传递只读查询参数，不保存云端返回数据或凭据。
    with tempfile.TemporaryDirectory(prefix="shopee-query-") as temp:
        path = Path(temp) / "query.json"
        path.write_text(json.dumps(dict(file_id=FILE_ID, **params)), encoding="utf-8")
        try:
            p = subprocess.run(["kdocs-cli", service, action, "--file", str(path),
                                "--timeout", "90000"], encoding="utf-8",
                               capture_output=True, timeout=105)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"金山文档 {action} 无法执行，请检查 kdocs-cli 和网络") from exc
    if p.returncode:
        raise ValueError(f"金山文档 {action} 失败，请检查登录、网络及文档读取权限")
    reply = json.loads(p.stdout)
    if reply.get("code") or reply.get("result", "ok") != "ok":
        raise ValueError(f"金山文档 {action} 返回异常，未使用本地数据")
    data = reply.get("data", reply)
    return data.get("detail", data)


def _raw(cell):
    kind = cell.get("understandableType") or {}
    if kind.get("type") in ("double", "integer", "number"):
        # ID 可能以科学计数法显示。使用原始数值，整型不带 .0。
        value = Decimal(str(kind["value"]))
        if not value.is_finite():
            raise ValueError("云端表格数值异常")
        return int(value) if value == value.to_integral_value() else float(value)
    value = cell.get("cellText") if cell.get("fmlaText") else cell.get("originalCellValue")
    if value is None:
        value = cell.get("cellText")
    return value if value is not None and str(value).strip() else None


def _rows(name, info):
    last, right = info["rowTo"], info["colTo"]
    if last < 1 or info.get("isEmpty"):
        raise ValueError(f"在线{name}没有数据")
    result = []
    # 选区零基坐标，起止均含。用实际坐标补空白，保留云端行号。
    block_size = max(1, min(500, 6500 // (right + 1)))
    for start in range(0, last + 1, block_size):
        end = min(last, start + block_size - 1)
        data = _read("get-range-data", worksheet_id=info["sheetId"],
                     response_mode="structured", range=dict(rowFrom=start, rowTo=end,
                                                           colFrom=0, colTo=right))
        block = [[None] * (right + 1) for _ in range(end - start + 1)]
        for c in data["rangeData"] or []:
            i, j = c["rowFrom"], c["colFrom"]
            if not (start <= i <= end and 0 <= j <= right):
                raise ValueError(f"在线{name}返回的单元格超出查询范围")
            block[i-start][j] = _raw(c)
        if start == 0:
            headers = [str(x or "").strip() for x in block[0]]
            bad = [key for key in COLUMNS[name] if headers.count(key) != 1]
            if bad:
                raise ValueError(f"在线{name}表头缺失或重复 {bad}")
            indices = [headers.index(key) for key in COLUMNS[name]]
        for i, raw in enumerate(block, start):
            row = [raw[j] for j in indices]
            if i and any(v is not None for v in row) and row[0] is None:
                raise ValueError(f"在线{name}第 {i+1} 行缺少{COLUMNS[name][0]}")
            result.append(row)
        if not any(row[0] for row in result[start:]):
            raise ValueError(f"在线{name}第 {start+1}–{end+1} 行读取为空，请核对")
    if not any(row[0] for row in result[1:]):
        raise ValueError(f"在线{name}无有效记录")
    return result


def read_online(names=None):
    """一个批次只取一次三表，版本变化时不混用不同时间的数据。"""
    before = _read("get-file-info")
    if before["id"] != FILE_ID:
        raise ValueError("在线文档 ID 与新品导入信息表不一致")
    sheets = _read("get-sheets-info")["sheetsInfo"]
    tables = {}
    for name in names or COLUMNS:
        match = [s for s in sheets if s["sheetName"] == name]
        if len(match) != 1:
            raise ValueError(f"在线文档中找不到唯一的「{name}」")
        tables[name] = _rows(name, match[0])
    after = _read("get-file-info")
    if any(before[k] != after[k] for k in ("id", "version", "mtime")):
        raise ValueError("在线文档在读取期间发生变化，请重新运行")
    return tables, {"url": LINK, "version": before["version"], "mtime": before["mtime"],
                    "rows": {k: sum(bool(r[0]) for r in t[1:]) for k, t in tables.items()}}

