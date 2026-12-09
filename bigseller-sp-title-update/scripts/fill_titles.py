#!/usr/bin/env python3
"""Fill and verify titles in one loaded BigSeller editor; never submit."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SHOP_RE = re.compile(r" ((?:TH-)?SP-\S+)$", re.I)
CELL_RE = re.compile(r'^(\s*)cell ("(?:[^"\\]|\\.)*")')
CONTROL_RE = re.compile(r'(@e\d+) (button|textbox) ("(?:[^"\\]|\\.)*")')
PERSON_SUFFIX_RE = re.compile(r"-[\u3400-\u9fff]+$")


def load_records(path: Path, sku: str) -> list[dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    records = raw.get("records") if isinstance(raw, dict) else raw
    if not isinstance(records, list):
        raise ValueError("targets 必须是记录数组或包含 records 数组。")
    selected = [item for item in records if str(item.get("sku", "")).casefold() == sku.casefold()]
    if not selected:
        raise ValueError(f"targets 中没有 SKU {sku}。")
    return selected


def load_aliases(path: Path | None) -> dict[str, str]:
    path = path or Path(__file__).resolve().parent.parent / "references" / "store-aliases.json"
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("别名文件必须是 JSON 对象。")
    return {str(key).casefold(): str(value) for key, value in raw.items()}


def normalize_shop(shop: str, aliases: dict[str, str]) -> str:
    value = aliases.get(shop.strip().casefold(), shop.strip())
    if value.casefold().startswith("th-"):
        value = value[3:]
    return PERSON_SUFFIX_RE.sub("", value).casefold()


def page_shops(snapshot: str) -> list[str]:
    shops: list[str] = []
    for line in snapshot.splitlines():
        match = re.match(r'^\s+cell ("(?:[^"\\]|\\.)*")', line)
        if match:
            tail = SHOP_RE.search(json.loads(match.group(1)))
            if tail:
                shops.append(tail.group(1))
    return shops


def title_control(snapshot: str, shop: str) -> tuple[str | None, str, str]:
    lines = snapshot.splitlines()
    cells: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        match = CELL_RE.match(line)
        if match:
            label = json.loads(match.group(2))
            if label.endswith(" " + shop):
                cells.append((index, len(match.group(1)), label))
    if len(cells) != 1:
        raise ValueError(f"页面店铺 {shop!r} 的标题单元格数量为 {len(cells)}。")
    start, indent, label = cells[0]
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > indent):
        end += 1
    controls: list[tuple[str, str, str]] = []
    for line in lines[start + 1 : end]:
        match = CONTROL_RE.search(line)
        if match:
            value = json.loads(match.group(3))
            if any("\u0e00" <= char <= "\u0e7f" for char in value):
                controls.append((match.group(1), match.group(2), value))
    if not controls:
        return None, "static", label[: -(len(shop) + 1)].strip()
    if len(controls) != 1:
        raise ValueError(f"页面店铺 {shop!r} 的标题控件数量为 {len(controls)}。")
    return controls[0]


def build_rows(snapshot: str, sku: str, records: list[dict[str, Any]], aliases: dict[str, str]) -> list[dict[str, Any]]:
    shops = page_shops(snapshot)
    if not shops or len(shops) != len(set(shops)):
        raise ValueError(f"编辑页店铺为空或重复：{shops}")
    sku_cells = len(re.findall(r'^\s+cell "' + re.escape(sku) + r'"$', snapshot, re.M))
    if sku_cells != len(shops):
        raise ValueError(f"页面 SKU 单元格为 {sku_cells}，店铺行为 {len(shops)}；页面可能未加载完或包含其他 SKU。")
    lookup: dict[str, dict[str, Any]] = {}
    for record in records:
        key = normalize_shop(str(record["shop"]), aliases)
        if key in lookup:
            raise ValueError(f"来源店铺规范化后重复：{record['shop']}")
        lookup[key] = record
    rows: list[dict[str, Any]] = []
    for shop in shops:
        key = normalize_shop(shop, aliases)
        if key not in lookup:
            raise ValueError(f"页面店铺 {shop!r} 没有精确来源匹配；不执行模糊匹配。")
        record = lookup[key]
        _, _, current = title_control(snapshot, shop)
        rows.append({
            "sku": sku,
            "shopName": shop,
            "sourceShop": record["shop"],
            "sourceRow": record.get("row"),
            "oldTitle": current,
            "newTitle": record["title"],
        })
    return rows


class Browser:
    def __init__(self, session: str, tab_id: str, snapshot_dir: Path | None, sku: str):
        self.session, self.tab_id, self.snapshot_dir, self.sku = session, tab_id, snapshot_dir, sku
        self.counter = 0
        self.bsk = shutil.which("bsk")
        if not self.bsk:
            raise RuntimeError("找不到 bsk 命令。")

    def run(self, *args: str) -> str:
        result = subprocess.run(
            [self.bsk, *args, "--session", self.session, "--tab-id", self.tab_id],
            capture_output=True, text=True, encoding="utf-8", timeout=45,
        )
        if result.returncode:
            raise RuntimeError((result.stderr + result.stdout).strip())
        return result.stdout

    def snapshot(self) -> str:
        value = self.run("snapshot")
        if self.snapshot_dir:
            self.snapshot_dir.mkdir(parents=True, exist_ok=True)
            self.counter += 1
            (self.snapshot_dir / f"{self.sku}-{self.counter:03d}.txt").write_text(value, encoding="utf-8")
        return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sku", required=True)
    parser.add_argument("--targets", required=True)
    parser.add_argument("--aliases")
    parser.add_argument("--session")
    parser.add_argument("--tab-id")
    parser.add_argument("--snapshot-file", help="离线检查已保存 snapshot")
    parser.add_argument("--snapshot-dir", help="保存 live snapshot 的目录")
    parser.add_argument("--audit", help="写入标题替换对照 JSON")
    parser.add_argument("--check-only", action="store_true", help="只检查页面映射，不填写")
    args = parser.parse_args()
    records = load_records(Path(args.targets), args.sku)
    aliases = load_aliases(Path(args.aliases) if args.aliases else None)
    browser: Browser | None = None
    if args.snapshot_file:
        snapshot = Path(args.snapshot_file).read_text(encoding="utf-8")
    else:
        if not args.session or not args.tab_id:
            raise ValueError("live 模式必须同时提供 --session 和 --tab-id。")
        browser = Browser(args.session, args.tab_id, Path(args.snapshot_dir) if args.snapshot_dir else None, args.sku)
        snapshot = browser.snapshot()
    rows = build_rows(snapshot, args.sku, records, aliases)
    if args.audit:
        audit = Path(args.audit).expanduser().resolve()
        audit.parent.mkdir(parents=True, exist_ok=True)
        audit.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.check_only:
        print(json.dumps({"sku": args.sku, "matched": len(rows), "changed": 0, "submitted": False}, ensure_ascii=False))
        return 0
    if browser is None:
        raise ValueError("离线 snapshot 只能与 --check-only 一起使用。")

    changed = 0
    for index, row in enumerate(rows, start=1):
        ref, kind, current = title_control(snapshot, row["shopName"])
        if current != row["newTitle"]:
            if current != row["oldTitle"]:
                raise ValueError(f"{row['shopName']} 当前标题已变化，停止以避免覆盖。")
            if kind != "textbox":
                shop_json = json.dumps(row["shopName"], ensure_ascii=False)
                expression = ('(()=>{const a=Array.from(document.querySelectorAll("div.line_ellipsis.mb_10"))'
                    '.filter(e=>e.closest("td")?.innerText.split("\\n").map(x=>x.trim()).includes(' + shop_json + '));'
                    'if(a.length!==1)throw new Error("Ambiguous title cell");'
                    'a[0].scrollIntoView({block:"center",inline:"nearest"});return true})()')
                result = json.loads(browser.run("evaluate", expression, "--json"))
                if not result.get("ok") or result.get("value") is not True:
                    raise RuntimeError(result)
                snapshot = browser.snapshot()
                ref, kind, current = title_control(snapshot, row["shopName"])
                browser.run("click", str(ref), "--json")
                snapshot = browser.snapshot()
                ref, kind, current = title_control(snapshot, row["shopName"])
                if kind == "button":
                    browser.run("click", str(ref), "--json")
                    snapshot = browser.snapshot()
                    ref, kind, current = title_control(snapshot, row["shopName"])
            if kind != "textbox" or ref is None:
                raise ValueError(f"{row['shopName']} 未进入标题编辑状态。")
            browser.run("fill", ref, "--value", row["newTitle"], "--json")
            browser.run("press", "Tab", "--json")
            snapshot = browser.snapshot()
            if title_control(snapshot, row["shopName"])[2] != row["newTitle"]:
                raise ValueError(f"{row['shopName']} 填写后回读不一致。")
            changed += 1
        print(json.dumps({"completed": index, "shop": row["shopName"]}, ensure_ascii=False), flush=True)
    if not all(title_control(snapshot, row["shopName"])[2] == row["newTitle"] for row in rows):
        raise ValueError("最终回读并非全部一致。")
    print(json.dumps({"sku": args.sku, "matched": len(rows), "changed": changed, "submitted": False}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
