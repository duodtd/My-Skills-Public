"""Fast, deterministic production pipeline for Thai Shopee content workbooks.

The script never interprets product images. It scans root-level evidence, exposes a
JSON contract for AI-authored content, and deterministically builds, formats, and
checks the final workbook.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl import Workbook

from detail_alignment import missing_detail_anchors
from detailed_qc import CN, INTERNAL_PHRASES, TH, check_file
from title_text_rules import buyer_visible_text_issues, title_text_issues, title_text_warnings
from title_similarity import similarity_findings
from sku_filter import sku_row_status
from workbook_schema import HEADERS, SHEETS, TITLE_COUNT, TITLE_MAX_LEN, TITLE_MIN_LEN
from xlsx_format import apply_format

SCRIPT_DIR = Path(__file__).resolve().parent
REFERENCE_DIR = SCRIPT_DIR.parent / "references"
HOT_KEYWORD_CSV = REFERENCE_DIR / "TH热搜词表.csv"
POLICY_CSV = REFERENCE_DIR / "platform_policy_terms.csv"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
OUTPUT_SUFFIX = "_泰文上架素材.xlsx"
PAYLOAD_VERSION = 2

ALIASES = {
    "product_id": ("产品编号", "商品编号", "产品ID", "商品ID"),
    "spec": ("规格", "SKU", "商家SKU", "卖家SKU"),
    "spec_info": ("规格信息", "变体", "变种", "选项", "规格名称"),
    "category": ("分类", "类目", "商品分类"),
    "title": ("标题", "商品标题", "产品标题"),
    "detail": ("详情", "商品详情", "产品详情"),
    "notes": ("备注", "商品备注"),
    "title_requirements": ("标题要求",),
    "detail_requirements": ("详情要求",),
    "detail_special_requirements": ("详情特殊要求",),
    "image_notes": ("图片处理备注",),
    "supplier_title": ("1688标题",),
    "competitor_title": ("竞品标题", "参考标题"),
    "competitor_detail": ("竞品详情", "参考详情"),
}

AUDIT_TYPES = {"合规处理记录", "运行记录", "blocked", "rejected", "internal_only"}
CORE_KEYWORD_TYPES = {"核心词", "同义核心词"}


class ProductionError(RuntimeError):
    """User-actionable production failure."""


@dataclass(frozen=True)
class SourceTable:
    path: Path
    sheet_name: str
    headers: list[str]
    mapping: dict[str, int]
    rows: list[dict[str, Any]]


def text(value: Any) -> str:
    return str(value or "").strip()


def normalize(value: Any) -> str:
    value = unicodedata.normalize("NFC", text(value))
    value = value.replace("\u0e4d\u0e32", "\u0e33")
    return re.sub(r"\s+", " ", value).casefold()


def resolve_mapping(headers: list[str]) -> dict[str, int]:
    normalized = {normalize(header): index for index, header in enumerate(headers) if text(header)}
    mapping: dict[str, int] = {}
    for canonical, names in ALIASES.items():
        for name in names:
            if normalize(name) in normalized:
                mapping[canonical] = normalized[normalize(name)]
                break
    return mapping


def read_source(export_path: Path) -> SourceTable:
    wb = openpyxl.load_workbook(export_path, read_only=True, data_only=True)
    try:
        ws = wb.active
        headers = [text(cell.value) for cell in ws[1]]
        mapping = resolve_mapping(headers)
        missing = [name for name in ("spec", "spec_info") if name not in mapping]
        if missing:
            raise ProductionError(f"导出表缺少必需字段映射: {', '.join(missing)}；表头={headers}")
        rows: list[dict[str, Any]] = []
        for excel_row, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            if not any(value is not None and text(value) for value in values):
                continue
            canonical = {
                key: text(values[index]) if index < len(values) else "" for key, index in mapping.items()
            }
            mapped_indexes = set(mapping.values())
            extra = {
                headers[index] or f"列{index + 1}": text(value)
                for index, value in enumerate(values)
                if index not in mapped_indexes and text(value)
            }
            rows.append({"excel_row": excel_row, "canonical": canonical, "extra": extra})
        if not rows:
            raise ProductionError("导出表没有有效数据行")
        return SourceTable(export_path, ws.title, headers, mapping, rows)
    finally:
        wb.close()


def root_files(product_dir: Path) -> list[Path]:
    return sorted((path for path in product_dir.iterdir() if path.is_file()), key=lambda item: item.name.casefold())


def find_export(files: list[Path]) -> Path:
    exports = [
        path for path in files
        if not path.name.startswith("~$") and path.suffix.lower() == ".xlsx" and path.stem.endswith("导出")
    ]
    if not exports:
        raise ProductionError("产品根目录缺少 *导出.xlsx")
    if len(exports) > 1:
        raise ProductionError("产品根目录存在多个 *导出.xlsx，请人工确认: " + ", ".join(path.name for path in exports))
    return exports[0]


def product_id_from(source: SourceTable, product_dir: Path) -> str:
    for row in source.rows:
        value = row["canonical"].get("product_id", "")
        if value:
            return value
    return product_dir.name


def input_signature(export_path: Path, images: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in [export_path, *images]:
        stat = path.stat()
        digest.update(f"{path.name}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode("utf-8"))
    return digest.hexdigest()


def scan_product(product_dir: Path) -> dict[str, Any]:
    product_dir = product_dir.resolve()
    if not product_dir.is_dir():
        raise ProductionError(f"产品目录不存在: {product_dir}")
    files = root_files(product_dir)
    export_path = find_export(files)
    images = [path for path in files if path.suffix.lower() in IMAGE_EXTENSIONS]
    if not images:
        raise ProductionError("产品根目录没有可用图片")
    source = read_source(export_path)
    product_id = product_id_from(source, product_dir)
    output = product_dir / f"{product_id}{OUTPUT_SUFFIX}"
    newest_input = max(path.stat().st_mtime_ns for path in [export_path, *images])
    if not output.exists():
        status = "missing"
    elif newest_input > output.stat().st_mtime_ns:
        status = "stale"
    else:
        status = "current"
    specs = []
    content_rows = []
    excluded_specs = []
    for row in source.rows:
        canonical = row["canonical"]
        spec = canonical.get("spec", "")
        spec_info = canonical.get("spec_info", "")
        status, reason = sku_row_status(spec, spec_info)
        if status == "reference":
            content_rows.append(row)
            continue
        if status == "excluded":
            excluded_specs.append({"source_row": row["excel_row"], "spec": spec, "reason": reason})
            continue
        content_rows.append(row)
        specs.append({
            "source_row": row["excel_row"],
            "spec": spec,
            "spec_info": spec_info,
            "category": canonical.get("category", ""),
        })
    return {
        "product_dir": str(product_dir),
        "product_id": product_id,
        "status": status,
        "output_path": str(output),
        "export_path": str(export_path),
        "images": [
            {"name": path.name, "path": str(path), "size": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}
            for path in images
        ],
        "input_signature": input_signature(export_path, images),
        "source": {
            "sheet": source.sheet_name,
            "headers": source.headers,
            "mapping": source.mapping,
            "rows": content_rows,
            "specs": specs,
            "excluded_specs": excluded_specs,
        },
    }


def scan_product_status(product_dir: Path) -> dict[str, Any]:
    """Fast status-only scan; source workbook parsing is deferred to inspect."""
    product_dir = product_dir.resolve()
    if not product_dir.is_dir():
        raise ProductionError(f"产品目录不存在: {product_dir}")
    files = root_files(product_dir)
    export_path = find_export(files)
    images = [path for path in files if path.suffix.lower() in IMAGE_EXTENSIONS]
    if not images:
        raise ProductionError("产品根目录没有可用图片")
    outputs = [path for path in files if path.name.endswith(OUTPUT_SUFFIX) and not path.name.startswith("~$")]
    if len(outputs) > 1:
        raise ProductionError("产品根目录存在多个泰文素材输出，请人工确认")
    output = outputs[0] if outputs else product_dir / f"{product_dir.name}{OUTPUT_SUFFIX}"
    product_id = output.name[: -len(OUTPUT_SUFFIX)] if outputs else product_dir.name
    newest_input = max(path.stat().st_mtime_ns for path in [export_path, *images])
    status = "missing" if not output.exists() else ("stale" if newest_input > output.stat().st_mtime_ns else "current")
    return {
        "product_dir": str(product_dir),
        "product_id": product_id,
        "status": status,
        "output_path": str(output),
        "export_path": str(export_path),
        "image_count": len(images),
    }


def payload_template(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": PAYLOAD_VERSION,
        "product_id": context["product_id"],
        "input_signature": context["input_signature"],
        "evidence": {
            "product_identity": "",
            "confirmed_facts": [],
            "conflicts": [],
            "excluded_claims": [],
        },
        "keywords": [],
        "titles": [],
        "details": [],
        "spec_translations": {row["spec"]: "" for row in context["source"]["specs"]},
    }


def inspect_product(product_dir: Path) -> dict[str, Any]:
    context = scan_product(product_dir)
    context["payload_template"] = payload_template(context)
    return context


def product_dirs(target: Path) -> list[Path]:
    target = target.resolve()
    if not target.is_dir():
        raise ProductionError(f"目录不存在: {target}")
    direct_files = root_files(target)
    if any(
        not path.name.startswith("~$") and path.suffix.lower() == ".xlsx" and path.stem.endswith("导出")
        for path in direct_files
    ):
        return [target]
    return sorted(
        (path for path in target.iterdir() if path.is_dir() and path.name.casefold() != "listing参考".casefold()),
        key=lambda item: item.name.casefold(),
    )


def scan_target(target: Path, limit: int | None) -> dict[str, Any]:
    records = []
    for directory in product_dirs(target):
        try:
            records.append(scan_product_status(directory))
        except ProductionError as exc:
            records.append({"product_dir": str(directory), "product_id": directory.name, "status": "error", "error": str(exc)})
    candidates = [record for record in records if record["status"] in {"missing", "stale"}]
    selected = candidates if limit is None else candidates[:limit]
    return {
        "target": str(target.resolve()),
        "products": records,
        "selected": [{key: item.get(key) for key in ("product_id", "product_dir", "status", "output_path")} for item in selected],
        "counts": {
            "total": len(records),
            "missing": sum(item["status"] == "missing" for item in records),
            "stale": sum(item["status"] == "stale" for item in records),
            "current": sum(item["status"] == "current" for item in records),
            "error": sum(item["status"] == "error" for item in records),
            "selected": len(selected),
            "remaining": max(0, len(candidates) - len(selected)),
        },
    }


def require(condition: bool, message: str, errors: list[str]) -> None:
    if not condition:
        errors.append(message)


def buyer_text(payload: dict[str, Any]) -> str:
    values = []
    values.extend(text(item.get("thai")) for item in payload.get("titles", []))
    values.extend(text(item.get("thai")) for item in payload.get("details", []))
    values.extend(text(value) for value in payload.get("spec_translations", {}).values())
    return "\n".join(value for value in values if value)


def source_text(context: dict[str, Any]) -> str:
    fields = {"product_id", "spec", "spec_info", "title", "notes"}
    values = []
    for row in context["source"]["rows"]:
        values.extend(text(value) for key, value in row["canonical"].items() if key in fields)
    return "\n".join(value for value in values if value)


def is_match(haystack: str, needle: str, method: str) -> bool:
    left, right = normalize(haystack), normalize(needle)
    if not right:
        return False
    if "完全相等" in method:
        return any(normalize(line) == right for line in haystack.splitlines())
    return right in left


def policy_scope_text(scope: str, source_blob: str, buyer_blob: str) -> str:
    scoped_blobs: list[str] = []
    if "买家端" in scope:
        scoped_blobs.append(buyer_blob)
    if "商品名称" in scope or "中文SKU" in scope:
        scoped_blobs.append(source_blob)
    # 未知或空白范围采用保守回退，避免词表格式变化导致漏检。
    return "\n".join(scoped_blobs) if scoped_blobs else f"{source_blob}\n{buyer_blob}"


def scan_policy(context: dict[str, Any], payload: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    blockers: list[dict[str, str]] = []
    notices: list[dict[str, str]] = []
    source_blob, buyer_blob = source_text(context), buyer_text(payload)
    with POLICY_CSV.open("r", encoding="utf-8-sig", newline="") as handle:
        for rule in csv.DictReader(handle):
            if "Shopee" not in text(rule.get("适用平台")):
                continue
            term = text(rule.get("匹配词"))
            category = text(rule.get("处理分类"))
            scope = text(rule.get("适用字段"))
            target_blob = policy_scope_text(scope, source_blob, buyer_blob)
            if not is_match(target_blob, term, text(rule.get("匹配方式"))):
                continue
            hit = {
                "rule_id": text(rule.get("规则编号")),
                "category": category,
                "term": term,
                "action": text(rule.get("处理动作")),
                "message": text(rule.get("用户提示")),
            }
            if category in {"产品禁止销售", "词语禁止使用", "需要人工确认"} or "停止生成" in hit["action"]:
                blockers.append(hit)
            else:
                notices.append(hit)
    return blockers, notices


def hot_matches(keywords: list[dict[str, Any]]) -> list[dict[str, str]]:
    wanted = {normalize(item.get("thai")): text(item.get("thai")) for item in keywords if text(item.get("thai"))}
    matches: list[dict[str, str]] = []
    if not wanted:
        return matches
    with HOT_KEYWORD_CSV.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            normalized = normalize(row.get("关键词"))
            if normalized in wanted:
                matches.append({
                    "keyword": text(row.get("关键词")),
                    "chinese": text(row.get("关键字中文")),
                    "category": text(row.get("类目")),
                    "search_volume": text(row.get("搜索量")),
                })
    return matches


def validate_payload(context: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    require(payload.get("schema_version") == PAYLOAD_VERSION, f"schema_version必须为{PAYLOAD_VERSION}", errors)
    require(text(payload.get("product_id")) == context["product_id"], "payload产品编号与导出表不一致", errors)
    require(text(payload.get("input_signature")) == context["input_signature"], "输入图片或导出表已变化，请重新inspect", errors)

    evidence = payload.get("evidence") if isinstance(payload.get("evidence"), dict) else {}
    require(bool(text(evidence.get("product_identity"))), "evidence.product_identity不能为空", errors)
    require(bool(evidence.get("confirmed_facts")), "evidence.confirmed_facts不能为空", errors)
    for field in ("conflicts", "excluded_claims"):
        require(isinstance(evidence.get(field), list), f"evidence.{field}必须为数组", errors)

    keywords = payload.get("keywords") if isinstance(payload.get("keywords"), list) else []
    require(8 <= len(keywords) <= 40, "关键词应为8–40条", errors)
    seen_keywords = set()
    approved_core_terms = set()
    for index, item in enumerate(keywords, start=1):
        thai = text(item.get("thai")) if isinstance(item, dict) else ""
        require(bool(TH.search(thai)) and not CN.search(thai), f"关键词{index}必须是泰文且不得含中文", errors)
        require(bool(text(item.get("chinese"))), f"关键词{index}缺少中文释义", errors)
        require(bool(text(item.get("type"))), f"关键词{index}缺少主类型", errors)
        require(text(item.get("type")) not in AUDIT_TYPES, f"关键词{index}不得手写审计类型，运行记录由脚本自动生成", errors)
        key = normalize(thai)
        require(key not in seen_keywords, f"关键词{index}重复: {thai}", errors)
        seen_keywords.add(key)
        if text(item.get("type")) in CORE_KEYWORD_TYPES and bool(item.get("front")):
            approved_core_terms.add(key)
    require(bool(approved_core_terms), "关键词池至少需要一个front为true的核心词或同义核心词", errors)

    titles = payload.get("titles") if isinstance(payload.get("titles"), list) else []
    require(len(titles) == TITLE_COUNT, f"标题必须正好{TITLE_COUNT}条", errors)
    title_texts = []
    title_protected_terms = []
    title_translations = []
    title_structures = []
    for index, item in enumerate(titles, start=1):
        thai = text(item.get("thai")) if isinstance(item, dict) else ""
        title_texts.append(thai)
        require(bool(thai), f"标题{index}为空", errors)
        require(len(thai) <= TITLE_MAX_LEN, f"标题{index}长度{len(thai)}，不得超过{TITLE_MAX_LEN}", errors)
        require(len(thai) >= TITLE_MIN_LEN, f"标题{index}长度{len(thai)}，不得少于{TITLE_MIN_LEN}", errors)
        require(not CN.search(thai), f"标题{index}含中文", errors)
        entry_1 = text(item.get("entry_1"))
        entry_2 = text(item.get("entry_2"))
        required_core_term = text(item.get("required_core_term"))
        promoted_variant = text(item.get("promoted_variant"))
        title_protected_terms.append([required_core_term, promoted_variant])
        for field_name, value in (
            ("entry_1", entry_1),
            ("entry_2", entry_2),
            ("required_core_term", required_core_term),
        ):
            require(bool(value), f"标题{index}缺少{field_name}", errors)
            if value:
                require(not CN.search(value), f"标题{index}.{field_name}不得含中文", errors)
                require(normalize(value) in normalize(thai), f"标题{index}.{field_name}未出现在泰文标题中", errors)
        if required_core_term:
            require(
                normalize(required_core_term) in approved_core_terms,
                f"标题{index}.required_core_term必须匹配关键词池中front为true的核心词或同义核心词",
                errors,
            )
        if entry_1 and entry_2:
            require(normalize(entry_1) != normalize(entry_2), f"标题{index}两个搜索入口不得相同", errors)
        title_normalized = normalize(thai)
        half = len(title_normalized) / 2
        for field_name, value in (("entry_1", entry_1), ("entry_2", entry_2)):
            if value:
                position = title_normalized.find(normalize(value))
                require(position >= 0 and position <= half, f"标题{index}.{field_name}应位于标题前半部分", errors)
        if promoted_variant:
            require(not CN.search(promoted_variant), f"标题{index}.promoted_variant不得含中文", errors)
            require(normalize(promoted_variant) in title_normalized, f"标题{index}.promoted_variant未出现在泰文标题中", errors)
        focus = text(item.get("focus"))
        require(bool(focus), f"标题{index}缺少关键词侧重", errors)
        chinese = text(item.get("chinese"))
        title_translations.append(chinese)
        require(bool(chinese), f"标题{index}缺少中文翻译", errors)
        missing = missing_detail_anchors(thai, chinese)
        require(not missing, f"标题{index}中泰数字或型号锚点不同步: {', '.join(missing)}", errors)
        structure = text(item.get("structure"))
        title_structures.append(structure)
        require(len(re.findall(r"【[^】]+】", structure)) >= 2, f"标题{index}结构标签不足", errors)
        for issue in title_text_issues(thai, focus, chinese):
            errors.append(f"标题{index}{issue}")
        for warning in title_text_warnings(thai):
            warnings.append(f"标题{index}{warning}")
    if len(titles) == TITLE_COUNT:
        translation_counts = Counter(title_translations)
        most_repeated = max(translation_counts.values(), default=0)
        require(
            most_repeated < TITLE_COUNT // 2,
            "标题中文翻译大面积复用同一文本，必须逐条对应泰文标题",
            errors,
        )
        duplicate_translation_count = sum(count - 1 for count in translation_counts.values() if count > 1)
        if duplicate_translation_count:
            warnings.append(
                f"标题中文翻译存在{duplicate_translation_count}条重复；词序不同但含义相同时允许，"
                "其余情况请按泰文事实逐条复核"
            )
        require(
            len(set(title_structures)) >= 2,
            "标题结构整组复用同一模板，必须按每条标题实际构成填写",
            errors,
        )
    similarity_warnings = []
    for finding in similarity_findings(title_texts, title_protected_terms):
        if finding.kind == "exact":
            errors.append(f"标题{finding.left}与标题{finding.right}完全重复")
        elif finding.severity == "error":
            errors.append(
                f"标题{finding.left}与标题{finding.right}保持原顺序的大段内容近乎复制"
                f"{finding.score:.1%}，必须自然重写其中至少一条"
            )
        else:
            similarity_warnings.append(finding)
    if similarity_warnings:
        involved = sorted({index for item in similarity_warnings for index in (item.left, item.right)})
        examples = "、".join(
            f"{item.left}-{item.right}({item.score:.0%})"
            for item in sorted(similarity_warnings, key=lambda item: item.score, reverse=True)[:5]
        )
        warnings.append(
            f"标题差异化内容高重合共{len(similarity_warnings)}组，涉及标题"
            f"{','.join(map(str, involved))}；最高5组示例: {examples}。"
            "准确用词优先，仅在不改变商品含义时优化"
        )

    details = payload.get("details") if isinstance(payload.get("details"), list) else []
    require(len(details) >= 4, "详情至少需要4个有效模块", errors)
    detail_chinese = []
    for index, item in enumerate(details, start=1):
        module = text(item.get("module")) if isinstance(item, dict) else ""
        thai = text(item.get("thai")) if isinstance(item, dict) else ""
        chinese = text(item.get("chinese")) if isinstance(item, dict) else ""
        require(bool(module), f"详情{index}缺少模块名", errors)
        require(bool(chinese), f"详情{index}缺少中文审核内容", errors)
        detail_chinese.append(chinese)
        require(bool(TH.search(thai)) and not CN.search(thai), f"详情{index}泰文为空或含中文", errors)
        require(not any(phrase.casefold() in thai.casefold() for phrase in INTERNAL_PHRASES), f"详情{index}含内部来源话术", errors)
        for issue in buyer_visible_text_issues(thai):
            errors.append(f"详情{index}{issue}")
        missing = missing_detail_anchors(thai, chinese)
        require(not missing, f"详情{index}中泰数字或型号锚点不同步: {', '.join(missing)}", errors)
    if len(detail_chinese) > 1:
        require(
            len(set(detail_chinese)) == len(detail_chinese),
            "详情中文审核内容存在重复，必须逐行对应同行泰文内容",
            errors,
        )

    translations = payload.get("spec_translations") if isinstance(payload.get("spec_translations"), dict) else {}
    source_specs = [row["spec"] for row in context["source"]["specs"]]
    require(len(source_specs) == len(set(source_specs)), "导出表规格值重复，无法用映射安全生成", errors)
    require(set(translations) == set(source_specs), "spec_translations必须逐项覆盖导出表规格，且不得增加额外规格", errors)
    for spec in source_specs:
        translated = text(translations.get(spec))
        require(bool(TH.search(translated)) and not CN.search(translated), f"规格{spec}泰文翻译为空或含中文", errors)
        for issue in buyer_visible_text_issues(translated):
            errors.append(f"规格{spec}{issue}")

    hot = hot_matches(keywords)
    blockers, notices = scan_policy(context, payload)
    if blockers:
        errors.extend(
            f"合规阻断 {item['rule_id']} {item['category']} 命中“{item['term']}”: {item['action']}"
            for item in blockers
        )
    return {"errors": errors, "warnings": warnings, "hot_matches": hot, "policy_blockers": blockers, "policy_notices": notices}


def keyword_kind(item: dict[str, Any]) -> str:
    lines = [text(item.get("type"))]
    if text(item.get("source")):
        lines.append(f"source: {text(item.get('source'))}")
    if "front" in item:
        lines.append(f"front: {'yes' if bool(item.get('front')) else 'no'}")
    if text(item.get("note")):
        lines.append(f"note: {text(item.get('note'))}")
    return "\n".join(lines)


def title_focus(item: dict[str, Any]) -> str:
    lines = [
        f"入口1: {text(item.get('entry_1'))}",
        f"入口2: {text(item.get('entry_2'))}",
        f"核心词: {text(item.get('required_core_term'))}",
    ]
    if text(item.get("promoted_variant")):
        lines.append(f"高阶选项: {text(item.get('promoted_variant'))}")
    lines.append(f"侧重: {text(item.get('focus'))}")
    return "\n".join(lines)


def make_workbook(context: dict[str, Any], payload: dict[str, Any], report: dict[str, Any]) -> Workbook:
    wb = Workbook()
    wb.remove(wb.active)
    for sheet_name in SHEETS:
        ws = wb.create_sheet(sheet_name)
        ws.append(HEADERS[sheet_name])

    kw = wb["泰文关键词"]
    for index, item in enumerate(payload["keywords"], start=1):
        kw.append([index, text(item.get("thai")), text(item.get("chinese")), keyword_kind(item)])
    hot = report["hot_matches"]
    hot_note = "；".join(f"{item['keyword']}({item['search_volume']})" for item in hot) if hot else "无精确命中；已完成本地词表扫描"
    kw.append([kw.max_row, "HOT_KEYWORD 热搜运行记录", hot_note, "运行记录"])
    policy = report["policy_notices"]
    policy_note = "；".join(f"{item['rule_id']}:{item['term']}" for item in policy) if policy else "已扫描platform_policy_terms.csv；无阻断命中"
    kw.append([kw.max_row, "POLICY 合规处理记录", policy_note, "合规处理记录"])

    title_ws = wb["泰文标题"]
    for index, item in enumerate(payload["titles"], start=1):
        thai = text(item.get("thai"))
        title_ws.append([
            index, thai, len(thai), title_focus(item), text(item.get("chinese")), text(item.get("structure")),
        ])

    detail_ws = wb["商品详情页"]
    thai_parts = []
    for item in payload["details"]:
        thai = text(item.get("thai")); thai_parts.append(thai)
        detail_ws.append([text(item.get("module")), text(item.get("chinese")), thai, ""])
    detail_ws["D2"] = "\n\n".join(thai_parts)
    detail_ws.merge_cells(start_row=2, start_column=4, end_row=detail_ws.max_row, end_column=4)

    spec_ws = wb["产品规格"]
    translations = payload["spec_translations"]
    for source_spec in context["source"]["specs"]:
        spec_ws.append([
            source_spec["spec"], source_spec["spec_info"], text(translations[source_spec["spec"]]), source_spec["category"],
        ])
    apply_format(wb)
    return wb


def build_product(product_dir: Path, payload_path: Path, output: Path | None, force: bool, dry_run: bool) -> dict[str, Any]:
    started = time.perf_counter()
    context = scan_product(product_dir)
    output_path = output.resolve() if output else Path(context["output_path"])
    if not dry_run and output_path.exists() and context["status"] == "current" and not force and output_path == Path(context["output_path"]):
        raise ProductionError("现有输出仍是最新；如需覆盖请显式使用 --force")
    payload = json.loads(payload_path.read_text(encoding="utf-8-sig"))
    report = validate_payload(context, payload)
    if report["errors"]:
        raise ProductionError("内容JSON验证失败:\n- " + "\n- ".join(report["errors"]))
    result = {
        "product_id": context["product_id"],
        "output_path": str(output_path),
        "hot_matches": report["hot_matches"],
        "policy_notices": report["policy_notices"],
        "content_warnings": report["warnings"],
        "dry_run": dry_run,
    }
    if dry_run:
        result["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
        return result

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp = output_path.with_name(f".{output_path.stem}.{uuid.uuid4().hex}.tmp.xlsx")
    wb = make_workbook(context, payload, report)
    try:
        wb.save(temp)
        issues = check_file(temp)
        errors = [issue for issue in issues if not issue.startswith("[警告]")]
        if errors:
            raise ProductionError("生成后QC失败:\n- " + "\n- ".join(issues))
        try:
            os.replace(temp, output_path)
        except PermissionError as exc:
            raise ProductionError("输出文件可能被WPS或Office锁定，请关闭文件后重试") from exc
        result["qc"] = {"status": "pass" if not issues else "warn", "issues": issues}
    finally:
        wb.close()
        if temp.exists():
            temp.unlink()
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
    return result


def write_json(data: dict[str, Any], output: str | None) -> None:
    serialized = json.dumps(data, ensure_ascii=False, indent=2)
    if not output or output == "-":
        sys.stdout.write(serialized + "\n")
        return
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(serialized + "\n", encoding="utf-8")
    print(json.dumps({"saved": str(path.resolve())}, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="扫描产品或批次状态，不读取任何子目录素材")
    scan.add_argument("target")
    scan.add_argument("--limit", type=int, default=5, help="选择缺失/过期产品数量；0表示不限")
    scan.add_argument("--output", default="-")

    inspect = sub.add_parser("inspect", help="提取单产品源表、根部图片清单与内容JSON模板")
    inspect.add_argument("product_dir")
    inspect.add_argument("--output", default="-")

    build = sub.add_parser("build", help="从AI生成的内容JSON构建、排版并QC工作簿")
    build.add_argument("product_dir")
    build.add_argument("payload_json")
    build.add_argument("--output")
    build.add_argument("--force", action="store_true")
    build.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "scan":
            write_json(scan_target(Path(args.target), None if args.limit == 0 else max(0, args.limit)), args.output)
        elif args.command == "inspect":
            write_json(inspect_product(Path(args.product_dir)), args.output)
        else:
            result = build_product(
                Path(args.product_dir), Path(args.payload_json), Path(args.output) if args.output else None,
                args.force, args.dry_run,
            )
            write_json(result, "-")
        return 0
    except (ProductionError, json.JSONDecodeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
