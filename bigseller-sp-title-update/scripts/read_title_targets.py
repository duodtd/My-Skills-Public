#!/usr/bin/env python3
"""Read and validate BigSeller Shopee title targets without modifying the source."""

from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any, Iterable


def text_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def utf16_units(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def find_header_row(sheet: Any, required: set[str], scan_rows: int) -> tuple[int, dict[str, int]]:
    for row_number, row in enumerate(
        sheet.iter_rows(min_row=1, max_row=min(scan_rows, sheet.max_row), values_only=True), start=1
    ):
        headers = {text_value(value): index for index, value in enumerate(row) if text_value(value)}
        if required.issubset(headers):
            return row_number, headers
    raise ValueError(f"前 {scan_rows} 行未找到完整表头：{', '.join(sorted(required))}")


def read_xlsx(path: Path, sheet_name: str | None, columns: dict[str, str], scan_rows: int) -> list[dict[str, Any]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("缺少 openpyxl；请先加载工作区 Python 依赖。") from exc
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet_name:
            if sheet_name not in workbook.sheetnames:
                raise ValueError(f"找不到工作表 {sheet_name!r}；现有：{workbook.sheetnames}")
            sheet = workbook[sheet_name]
        else:
            sheet = workbook[workbook.sheetnames[0]]
        header_row, headers = find_header_row(sheet, set(columns.values()), scan_rows)
        records: list[dict[str, Any]] = []
        for row_number, row in enumerate(sheet.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
            record = {
                key: text_value(row[headers[column]]) if headers[column] < len(row) else ""
                for key, column in columns.items()
            }
            if any(record.values()):
                record["row"] = row_number
                records.append(record)
        return records
    finally:
        workbook.close()


def unwrap_json(value: Any) -> Iterable[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("records", "targets", "data"):
            if isinstance(value.get(key), list):
                return value[key]
    raise ValueError("JSON 必须是记录数组，或包含 records/targets/data 数组。")


def read_json(path: Path) -> list[dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    records: list[dict[str, Any]] = []
    for index, item in enumerate(unwrap_json(raw), start=1):
        if not isinstance(item, dict):
            raise ValueError(f"JSON 第 {index} 项不是对象。")
        records.append({
            "sku": text_value(item.get("sku", item.get("产品编号"))),
            "shop": text_value(item.get("shop", item.get("店铺名"))),
            "title": text_value(item.get("title", item.get("泰文标题"))),
            "row": item.get("row", index),
        })
    return records


def validate(records: list[dict[str, Any]], shop_prefix: str, max_units: int) -> list[dict[str, Any]]:
    unique: OrderedDict[tuple[str, str], dict[str, Any]] = OrderedDict()
    errors: list[str] = []
    for record in records:
        sku = text_value(record.get("sku"))
        shop = text_value(record.get("shop"))
        title = text_value(record.get("title"))
        row = record.get("row", "?")
        # Summary workbooks can contain product notes or spacer rows between
        # store-title blocks. When a prefix filter is requested, ignore those
        # non-store rows before enforcing required fields.
        if shop_prefix and not shop.casefold().startswith(shop_prefix.casefold()):
            continue
        if not sku or not shop or not title:
            errors.append(f"第 {row} 行缺少 SKU、店铺名或泰文标题。")
            continue
        units = utf16_units(title)
        if units > max_units:
            errors.append(f"第 {row} 行 {sku}/{shop} 标题为 {units} 个 UTF-16 单元，超过 {max_units}。")
            continue
        key = (sku.casefold(), shop.casefold())
        normalized = {"row": row, "sku": sku, "shop": shop, "title": title, "titleUnits": units}
        prior = unique.get(key)
        if prior and prior["title"] != title:
            errors.append(f"{sku}/{shop} 在第 {prior['row']} 与第 {row} 行标题冲突。")
        elif not prior:
            unique[key] = normalized
    if errors:
        raise ValueError("\n".join(errors))
    if not unique:
        raise ValueError("没有可用的标题记录。")
    return list(unique.values())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help=".xlsx 或 .json 标题来源")
    parser.add_argument("--sheet", default=None, help="xlsx 工作表；省略时读取第一个工作表")
    parser.add_argument("--sku-column", default="产品编号")
    parser.add_argument("--shop-column", default="店铺名")
    parser.add_argument("--title-column", default="泰文标题")
    parser.add_argument("--shop-prefix", default="SP-", help="只保留此前缀的店铺；传空字符串表示不过滤")
    parser.add_argument("--max-title-units", type=int, default=120)
    parser.add_argument("--scan-header-rows", type=int, default=20)
    parser.add_argument("--output", required=True, help="规范化 JSON 输出路径")
    args = parser.parse_args()
    source = Path(args.source).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if source.suffix.casefold() == ".xlsx":
        raw = read_xlsx(source, args.sheet, {"sku": args.sku_column, "shop": args.shop_column, "title": args.title_column}, args.scan_header_rows)
    elif source.suffix.casefold() == ".json":
        raw = read_json(source)
    else:
        raise ValueError("仅支持 .xlsx 和 .json。")
    records = validate(raw, args.shop_prefix, args.max_title_units)
    sku_order = list(dict.fromkeys(record["sku"] for record in records))
    payload = {
        "source": str(source),
        "summary": {"skuCount": len(sku_order), "recordCount": len(records)},
        "skuOrder": sku_order,
        "records": records,
    }
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
