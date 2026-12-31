"""Per-batch local records only. No network access or image operations."""
import argparse
import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
import sqlite3
import tempfile

import xlsxwriter
from openpyxl import load_workbook


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_float=Decimal)


def parse_rows(source):
    data = read_json(source)
    warehouse = data["warehouse"].strip()
    currency = data.get("currency", "THB").strip()
    if not warehouse or not currency or not data["rows"]:
        raise ValueError("仓库、币种和扣减前记录不能为空")
    unique = {}
    for item in data["rows"]:
        sku = item["sku"]
        locked, qty = item["locked"], item["available"]
        price = Decimal(str(item["cost"]))
        if not isinstance(sku, str) or not sku or sku.strip() != sku or sku.splitlines() != [sku]:
            raise ValueError(f"请核对 SKU {sku!r}")
        if any(type(n) is not int or n < 0 for n in (locked, qty)):
            raise ValueError(f"请核对 {sku} 的库存")
        if not price.is_finite() or price <= 0:
            raise ValueError(f"请核对 {sku} 的加权成本价")
        row = (sku, locked, qty, format(price, "f"), "ready" if qty else "zero")
        if unique.setdefault(sku, row) != row:
            raise ValueError(f"{sku} 的重复记录存在冲突")
    return warehouse, currency, list(unique.values())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def export(directory, warehouse, currency, rows, final):
    name = "扣库存记录.xlsx" if final else "扣减前备份.xlsx"
    target = directory / name
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".xlsx", delete=False) as f:
        temp = Path(f.name)
    try:
        with xlsxwriter.Workbook(temp) as book:
            sheet = book.add_worksheet("扣减前记录")
            sheet.hide_gridlines(2)
            sheet.freeze_panes(2, 1)
            header = book.add_format({"bg_color": "#173B56", "font_color": "white",
                                      "bold": True, "valign": "vcenter"})
            band = book.add_format({"bg_color": "#DAF0EB", "bold": True, "valign": "vcenter"})
            amount = book.add_format({"num_format": "#,##0.00"})
            total_fmt = book.add_format({"num_format": "#,##0.00", "bold": True,
                                         "bg_color": "#DAF0EB"})
            precision = max(2, max(-Decimal(row["cost"]).as_tuple().exponent for row in rows))
            price_fmt = book.add_format({"num_format": "#,##0." + "0" * precision})
            confirmed = final and all(r["state"] in ("done", "zero") for r in rows)
            label = "扣减成本" if confirmed else "预计扣减成本"
            sheet.merge_range("A1:F1", f"{warehouse} 仓库  |  扣减前数据  |  {currency}", header)
            sheet.set_row(0, 26)
            sheet.set_row(1, 23)
            sheet.write_row(1, 0, ["SKU", "订单已锁", "整仓可用", "加权成本价", label,
                                   "最新供应商盘货单"], band)
            for i, width in enumerate([40, 14, 14, 18, 20, 32]):
                sheet.set_column(i, i, width)
            costs = []
            for i, r in enumerate(rows, 2):
                sheet.write_string(i, 0, r["sku"])
                sheet.write_number(i, 1, r["locked"])
                sheet.write_number(i, 2, r["qty"])
                sheet.write_number(i, 3, Decimal(r["cost"]), price_fmt)
                cost = Decimal(r["cost"]) * r["qty"]
                costs.append(cost)
                sheet.write_formula(i, 4, f"=C{i+1}*D{i+1}", amount, float(cost))
                sheet.write_string(i, 5, r["supplier"])
            end = len(rows) + 2
            sheet.autofilter(1, 0, end - 1, 5)
            sheet.write(end, 0, "合计", band)
            for col, field in (("B", "locked"), ("C", "qty")):
                sheet.write_formula(f"{col}{end+1}", f"=SUM({col}3:{col}{end})", band,
                                    sum(r[field] for r in rows))
            sheet.write_formula(f"E{end+1}", f"=SUM(E3:E{end})", total_fmt, float(sum(costs)))
        check = load_workbook(temp, read_only=True, data_only=True)
        try:
            values = list(check.active.values)[2:]
            if len(values) != len(rows) + 1:
                raise ValueError("备份行数不符")
            for row, value in zip(rows, values):
                expected = (row["sku"], row["locked"], row["qty"], Decimal(row["cost"]))
                if (*value[:3], Decimal(str(value[3]))) != expected:
                    raise ValueError("备份与原值不符")
        finally:
            check.close()
        os.replace(temp, target)
        return target
    finally:
        temp.unlink(missing_ok=True)


def run(args, db):
    db.row_factory = sqlite3.Row
    directory = args.batch
    backup = directory / "扣减前备份.xlsx"
    if args.action == "init":
        warehouse, currency, records = parse_rows(args.value)
        db.execute("CREATE TABLE batch (warehouse, currency, backup_hash)")
        db.execute("""CREATE TABLE items (sku TEXT UNIQUE, locked INTEGER, qty INTEGER,
                   cost TEXT, state TEXT, supplier TEXT DEFAULT '', evidence TEXT DEFAULT '')""")
        db.executemany("INSERT INTO items (sku,locked,qty,cost,state) VALUES (?,?,?,?,?)", records)
        rows = db.execute("SELECT * FROM items ORDER BY rowid").fetchall()
        export(directory, warehouse, currency, rows, False)
        db.execute("INSERT INTO batch VALUES (?,?,?)", (warehouse, currency, digest(backup)))
    warehouse, currency, backup_hash = db.execute("SELECT * FROM batch").fetchone()
    if args.action in ("pending", "done", "release"):
        old, new = {"pending": ("ready", "pending"), "done": ("pending", "done"),
                    "release": ("pending", "ready")}[args.action]
        if args.action == "pending" and digest(backup) != backup_hash:
            raise ValueError("扣减前备份已变化，先核实原值")
        if args.action == "release" and not args.evidence.strip():
            raise ValueError("解除待核实状态需提供确认上次未生效的依据")
        result = db.execute("UPDATE items SET state=?,evidence=? WHERE sku=? AND state=?",
                            (new, args.evidence, args.value, old))
        if result.rowcount != 1:
            raise ValueError("SKU 或进度不匹配，先查看本批记录")
    if args.action == "report":
        suppliers = read_json(args.value)
        for sku, supplier in suppliers.items():
            if not isinstance(supplier, str) or not supplier.strip():
                raise ValueError(f"{sku} 缺少盘货单或异常说明")
            if not db.execute("UPDATE items SET supplier=? WHERE sku=?", (supplier, sku)).rowcount:
                raise ValueError(f"盘货单出现批次外 SKU {sku}")
    if args.action in ("show", "report", "init"):
        rows = db.execute("SELECT * FROM items ORDER BY rowid").fetchall()
        if args.action == "report":
            export(directory, warehouse, currency, rows, True)
        print(json.dumps({"warehouse": warehouse, "currency": currency,
                          "search": ",".join(row["sku"] for row in rows if "," not in row["sku"]),
                          "rows": [dict(row) for row in rows]}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("action", choices=["init", "show", "pending", "done", "release", "report"])
    parser.add_argument("value", nargs="?")
    parser.add_argument("--evidence", default="")
    args = parser.parse_args()
    if args.action == "init":
        args.batch.mkdir(parents=True, exist_ok=False)
    path = args.batch / "进度.sqlite"
    if args.action != "init" and not path.is_file():
        parser.error("未找到本批记录，请核对目录")
    with sqlite3.connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        run(args, db)
    db.close()
