from __future__ import annotations

import argparse
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook


DEFAULT_EXCLUDES = {"文档", "素材"}
NUMBER_SUFFIX_RE = re.compile(r"-编号([^\\/]+)$")
SEQ_PREFIX_RE = re.compile(r"^\s*\d+[.．、]\s*")
TAG_SUFFIX_RE = re.compile(r"\s+(?:HYQ|LHL)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Match:
    folder: Path
    number: str
    product_name: str
    existing: bool


def as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def normalize(value: str) -> str:
    return re.sub(
        r"[\s._·•,，。:：;；/\\()（）\[\]【】{}<>《》'\"“”‘’\-—–]+",
        "",
        value,
    ).lower()


def extract_product_name(value: str) -> str:
    head = re.split(r"[（(]", value, maxsplit=1)[0].strip()
    return head.split("-", 1)[0].strip()


def folder_product_name(folder_name: str) -> str:
    name = NUMBER_SUFFIX_RE.sub("", folder_name).strip()
    name = SEQ_PREFIX_RE.sub("", name).strip()
    name = TAG_SUFFIX_RE.sub("", name).strip()
    return name


def existing_number(folder_name: str) -> str | None:
    match = NUMBER_SUFFIX_RE.search(folder_name)
    return match.group(1).strip() if match else None


def match_score(folder_name: str, product_name: str) -> tuple[int, int] | None:
    folder_key = normalize(folder_product_name(folder_name))
    product_key = normalize(product_name)
    if not folder_key or not product_key:
        return None
    if folder_key == product_key:
        return 2, len(product_key)
    if product_key in folder_key or folder_key in product_key:
        return 1, min(len(folder_key), len(product_key))
    return None


def workbook_has_th(path: Path) -> bool:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        return "TH" in workbook.sheetnames
    finally:
        workbook.close()


def find_inventory_workbook(base_dir: Path) -> Path:
    matches: list[Path] = []
    unreadable: list[tuple[str, str]] = []
    for path in sorted(base_dir.glob("*.xlsx")):
        if path.name.startswith("~$"):
            continue
        try:
            if workbook_has_th(path):
                matches.append(path)
        except Exception as exc:
            unreadable.append((path.name, str(exc)))

    if len(matches) == 1:
        return matches[0]
    if not matches:
        details = "；".join(f"{name}: {error}" for name, error in unreadable)
        raise RuntimeError("未找到包含 TH 工作表的 xlsx" + (f"；无法读取：{details}" if details else ""))
    names = "、".join(path.name for path in matches)
    raise RuntimeError(f"发现多份包含 TH 工作表的 xlsx，请仅保留或明确一份盘货单：{names}")


def find_header(worksheet) -> tuple[int, int, int, int]:
    rows = worksheet.iter_rows(min_row=1, max_row=100, values_only=True)
    for row_number, values in enumerate(rows, start=1):
        headers = [as_text(value) for value in values]
        positions: dict[str, int] = {}
        for column_number, header in enumerate(headers, start=1):
            if header == "产品编号":
                positions["number"] = column_number
            elif header.upper() == "SKU":
                positions["sku"] = column_number
            elif header == "中英SKU":
                positions["bilingual"] = column_number
        if positions.keys() >= {"number", "sku", "bilingual"}:
            return (
                row_number,
                positions["number"],
                positions["sku"],
                positions["bilingual"],
            )
    raise RuntimeError("TH 工作表前 100 行未找到表头：产品编号、SKU、中英SKU")


def read_products(path: Path) -> tuple[dict[str, set[str]], int, int]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        worksheet = workbook["TH"]
        header_row, number_col, sku_col, bilingual_col = find_header(worksheet)
        products: dict[str, set[str]] = defaultdict(set)
        sku_rows = 0
        first_col = min(number_col, sku_col, bilingual_col)
        last_col = max(number_col, sku_col, bilingual_col)
        rows = worksheet.iter_rows(
            min_row=header_row + 1,
            min_col=first_col,
            max_col=last_col,
            values_only=True,
        )
        for values in rows:
            number = as_text(values[number_col - first_col])
            _sku = as_text(values[sku_col - first_col])
            bilingual_sku = as_text(values[bilingual_col - first_col])
            if not number or not bilingual_sku:
                continue
            product_name = extract_product_name(bilingual_sku)
            if not product_name:
                continue
            products[number].add(product_name)
            sku_rows += 1
        if not products:
            raise RuntimeError("TH 工作表未提取到有效产品编号和中英SKU")
        return dict(products), sku_rows, header_row
    finally:
        workbook.close()


def scan_product_dirs(base_dir: Path, excludes: set[str]) -> list[Path]:
    return sorted(
        (path for path in base_dir.iterdir() if path.is_dir() and path.name not in excludes),
        key=lambda path: path.name.casefold(),
    )


def best_candidates(folder_name: str, products: dict[str, set[str]]) -> list[tuple[str, str]]:
    scored: dict[str, tuple[tuple[int, int], str]] = {}
    for number, product_names in products.items():
        best: tuple[tuple[int, int], str] | None = None
        for product_name in product_names:
            score = match_score(folder_name, product_name)
            if score is not None and (best is None or score > best[0]):
                best = score, product_name
        if best is not None:
            scored[number] = best
    if not scored:
        return []
    top_score = max(value[0] for value in scored.values())
    return sorted(
        (number, product_name)
        for number, (score, product_name) in scored.items()
        if score == top_score
    )


def preflight(
    base_dir: Path,
    products: dict[str, set[str]],
    folders: list[Path],
) -> tuple[list[Match], list[str]]:
    matches: list[Match] = []
    blockers: list[str] = []

    for folder in folders:
        number = existing_number(folder.name)
        if number is not None:
            if number not in products:
                blockers.append(f"已有编号不在盘货单：{folder.name} -> {number}")
                continue
            valid_names = [name for name in products[number] if match_score(folder.name, name) is not None]
            if not valid_names:
                blockers.append(f"已有编号与产品名不匹配：{folder.name} -> {number}")
                continue
            matches.append(Match(folder, number, sorted(valid_names)[0], True))
            continue

        candidates = best_candidates(folder.name, products)
        if not candidates:
            blockers.append(f"产品文件夹无匹配：{folder.name}")
            continue
        if len(candidates) > 1:
            numbers = "、".join(number for number, _name in candidates)
            blockers.append(f"产品文件夹匹配歧义：{folder.name} -> {numbers}")
            continue
        number, product_name = candidates[0]
        matches.append(Match(folder, number, product_name, False))

    by_number: dict[str, list[str]] = defaultdict(list)
    for item in matches:
        by_number[item.number].append(item.folder.name)
    for number, names in sorted(by_number.items()):
        if len(names) > 1:
            blockers.append(f"一个编号对应多个文件夹：{number} -> {' | '.join(sorted(names))}")

    for item in matches:
        if item.existing:
            continue
        target = item.folder.with_name(f"{item.folder.name}-编号{item.number}")
        if target.exists():
            blockers.append(f"改名目标已存在：{target.name}")
        if target.parent != base_dir:
            blockers.append(f"改名目标超出批次目录：{target}")

    return matches, blockers


def print_blockers(blockers: list[str]) -> None:
    print(f"阻断项: {len(blockers)}")
    for blocker in blockers:
        print(f"  {blocker}")


def apply_renames(matches: list[Match]) -> list[tuple[Path, Path]]:
    completed: list[tuple[Path, Path]] = []
    try:
        for item in sorted(matches, key=lambda match: match.folder.name.casefold()):
            if item.existing:
                continue
            target = item.folder.with_name(f"{item.folder.name}-编号{item.number}")
            os.rename(item.folder, target)
            completed.append((item.folder, target))
            print(f"  {item.folder.name} -> {target.name}")
        return completed
    except Exception as exc:
        rollback_errors: list[str] = []
        for source, target in reversed(completed):
            try:
                if target.exists() and not source.exists():
                    os.rename(target, source)
            except Exception as rollback_exc:
                rollback_errors.append(f"{target.name} -> {source.name}: {rollback_exc}")
        message = f"改名失败，已尝试回滚：{exc}"
        if rollback_errors:
            message += "；回滚失败：" + "；".join(rollback_errors)
        raise RuntimeError(message) from exc


def verify(
    products: dict[str, set[str]],
    folders: list[Path],
) -> tuple[dict[str, object], list[str]]:
    by_number: dict[str, list[str]] = defaultdict(list)
    no_number: list[str] = []
    unknown_number: list[str] = []
    name_mismatch: list[str] = []

    for folder in folders:
        number = existing_number(folder.name)
        if number is None:
            no_number.append(folder.name)
            continue
        if number not in products:
            unknown_number.append(f"{folder.name} -> {number}")
            continue
        by_number[number].append(folder.name)
        if not any(match_score(folder.name, name) is not None for name in products[number]):
            name_mismatch.append(f"{folder.name} -> {number}")

    duplicate_numbers = [
        f"{number} -> {' | '.join(sorted(names))}"
        for number, names in sorted(by_number.items())
        if len(names) > 1
    ]
    inventory_without_folder = sorted(set(products) - set(by_number))
    blockers = [
        *(f"仍无编号：{name}" for name in no_number),
        *(f"未知编号：{item}" for item in unknown_number),
        *(f"名称错配：{item}" for item in name_mismatch),
        *(f"重复编号：{item}" for item in duplicate_numbers),
    ]
    summary: dict[str, object] = {
        "covered_numbers": len(by_number),
        "inventory_without_folder": inventory_without_folder,
        "no_number": no_number,
        "unknown_number": unknown_number,
        "name_mismatch": name_mismatch,
        "duplicate_numbers": duplicate_numbers,
    }
    return summary, blockers


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="为盘货单产品文件夹安全补写产品编号")
    parser.add_argument("base_dir", type=Path, help="盘货单批次根目录")
    parser.add_argument("--dry-run", action="store_true", help="只预检并显示计划，不改名")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="NAME",
        help="额外排除的根目录直接子文件夹名称，可重复使用",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    base_dir = args.base_dir.resolve()
    if not base_dir.is_dir():
        raise FileNotFoundError(f"批次目录不存在：{base_dir}")

    excludes = DEFAULT_EXCLUDES | set(args.exclude)
    workbook = find_inventory_workbook(base_dir)
    products, sku_rows, header_row = read_products(workbook)
    folders_before = scan_product_dirs(base_dir, excludes)
    matches, blockers = preflight(base_dir, products, folders_before)
    planned = [item for item in matches if not item.existing]
    existing = [item for item in matches if item.existing]

    print(f"盘货单: {workbook.name}")
    print(f"TH表头行: {header_row}")
    print(f"SKU数据行: {sku_rows}")
    print(f"去重产品编号: {len(products)}")
    print(f"产品文件夹: {len(folders_before)}")
    print(f"已有正确编号: {len(existing)}")
    print(f"计划新增编号: {len(planned)}")
    for item in sorted(planned, key=lambda match: match.folder.name.casefold()):
        print(f"  {item.folder.name} -> {item.folder.name}-编号{item.number}")

    if blockers:
        print_blockers(blockers)
        print("预检状态: 未通过，未执行任何改名")
        return 2
    print("预检状态: 通过")

    if args.dry_run:
        print("运行模式: dry-run，未执行改名")
        return 0

    print("执行改名:")
    completed = apply_renames(matches)
    folders_after = scan_product_dirs(base_dir, excludes)
    summary, verification_blockers = verify(products, folders_after)

    print("验证结果:")
    print(f"  新增编号: {len(completed)}")
    print(f"  已有正确编号: {len(existing)}")
    print(f"  编号文件夹覆盖数: {summary['covered_numbers']}")
    print(f"  盘货单中无本目录文件夹: {len(summary['inventory_without_folder'])}（允许存在）")
    print(f"  无编号文件夹: {len(summary['no_number'])}")
    print(f"  未知编号: {len(summary['unknown_number'])}")
    print(f"  名称错配: {len(summary['name_mismatch'])}")
    print(f"  重复编号: {len(summary['duplicate_numbers'])}")

    if verification_blockers:
        print_blockers(verification_blockers)
        print("验证状态: 未通过")
        return 3
    print("验证状态: 通过")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"错误: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
