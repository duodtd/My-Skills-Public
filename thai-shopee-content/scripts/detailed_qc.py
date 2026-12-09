"""QC one workbook, one product directory, or a batch directory."""

import argparse
from collections import Counter
import re
import sys
from pathlib import Path

import openpyxl
from sku_filter import sku_row_status

from detail_alignment import missing_detail_anchors
from title_text_rules import buyer_visible_text_issues, title_text_issues, title_text_warnings
from title_similarity import normalize_title, similarity_findings
from workbook_schema import AUDIT_TYPES, HEADERS, SHEETS, TITLE_COUNT, TITLE_MAX_LEN, TITLE_MIN_LEN

CN = re.compile(r"[\u4e00-\u9fff]")
TH = re.compile(r"[\u0E00-\u0E7F]")
SKU = re.compile(
    r"(?:\b\d+-\d+-\d+\b|\b(?:Style|Model)[-_]?[A-Za-z0-9]+\b|\b[A-Z]\d+-\d+-\d+(?:[-_][A-Za-z0-9]+)*\b)",
    re.I,
)
INTERNAL_PHRASES = ("根据图片", "资料显示", "source", "待确认", "未知", "ตามข้อมูลภาพ", "อ้างอิงจากภาพ")
CORE_KEYWORD_TYPES = {"核心词", "同义核心词"}


def _audit(value):
    text = str(value or "")
    return any(marker in text for marker in AUDIT_TYPES)


def _focus_fields(value):
    fields = {}
    for line in str(value or "").splitlines():
        if ":" not in line:
            continue
        key, item = line.split(":", 1)
        fields[key.strip()] = item.strip()
    return fields


def _discover(target):
    path = Path(target)
    if path.is_file():
        return [path] if path.suffix.lower() == ".xlsx" else []
    if not path.is_dir():
        return []
    direct = sorted(path.glob("*_泰文上架素材.xlsx"))
    return direct or sorted(path.glob("*/*_泰文上架素材.xlsx"))


def _source_rows(output):
    sources = sorted(output.parent.glob("*导出.xlsx"))
    if not sources:
        return None
    wb = openpyxl.load_workbook(sources[0], read_only=True, data_only=True)
    ws = wb.active
    headers = [str(cell.value or "").strip() for cell in ws[1]]
    aliases = {"规格": "规格", "规格信息": "规格信息", "分类": "分类"}
    indexes = {name: headers.index(header) for name, header in aliases.items() if header in headers}
    rows = []
    for values in ws.iter_rows(min_row=2, values_only=True):
        if any(values):
            normalized = {name: str(values[index] or "").strip() for name, index in indexes.items()}
            status, _ = sku_row_status(normalized.get("规格"), normalized.get("规格信息"))
            if status != "sellable":
                continue
            rows.append(tuple(normalized[name] for name in indexes))
    wb.close()
    return rows, list(indexes)


def check_file(path):
    issues = []
    wb = openpyxl.load_workbook(path, data_only=False)
    if wb.sheetnames != SHEETS:
        issues.append(f"[结构] 页签为 {wb.sheetnames}，应为 {SHEETS}")
        wb.close()
        return issues
    for name in SHEETS:
        ws = wb[name]
        headers = [str(ws.cell(1, c).value or "") for c in range(1, len(HEADERS[name]) + 1)]
        if ws.max_column != len(HEADERS[name]) or headers != HEADERS[name]:
            issues.append(f"[结构] {name} 列数或表头不符")

    kw = wb["泰文关键词"]
    has_hot = has_policy = False
    approved_core_terms = set()
    for row in range(2, kw.max_row + 1):
        term, kind = str(kw.cell(row, 2).value or "").strip(), str(kw.cell(row, 4).value or "").strip()
        audit = _audit(kind)
        if term and not audit and (not TH.search(term) or SKU.search(term)):
            issues.append(f"[内容] 关键词R{row}无泰文或含SKU")
        joined = f"{term} {kind} {kw.cell(row, 3).value or ''}".lower()
        has_hot |= "热搜" in joined or "hot_keyword" in joined
        has_policy |= "合规处理记录" in joined or "policy" in joined
        kind_lines = [line.strip() for line in kind.splitlines() if line.strip()]
        primary_kind = kind_lines[0] if kind_lines else ""
        is_front = any(line.casefold() == "front: yes" for line in kind_lines[1:])
        if not audit and primary_kind in CORE_KEYWORD_TYPES and is_front:
            approved_core_terms.add(normalize_title(term))
    if not has_hot:
        issues.append("[警告] 未找到本地热搜运行记录")
    if not has_policy:
        issues.append("[警告] 未找到平台合规扫描记录")

    title_ws = wb["泰文标题"]
    titles = []
    title_rows = []
    title_protected_terms = []
    translations = []
    structures = []
    for row in range(2, title_ws.max_row + 1):
        raw = str(title_ws.cell(row, 2).value or "")
        if not raw.strip():
            continue
        title = raw.strip(); titles.append(title); title_rows.append(row)
        if len(title) > TITLE_MAX_LEN:
            issues.append(f"[内容] 标题R{row}长度{len(title)}，不得超过{TITLE_MAX_LEN}")
        elif len(title) < TITLE_MIN_LEN:
            issues.append(f"[内容] 标题R{row}长度{len(title)}，不得少于{TITLE_MIN_LEN}")
        try:
            recorded = int(title_ws.cell(row, 3).value)
        except (TypeError, ValueError):
            recorded = -1
        if recorded != len(title):
            issues.append(f"[内容] 标题R{row}字符数记录不符")
        if CN.search(title):
            issues.append(f"[内容] 标题R{row}混入中文")
        focus_text = str(title_ws.cell(row, 4).value or "").strip()
        if not focus_text:
            issues.append(f"[内容] 标题R{row} D列关键词侧重为空")
        focus_fields = _focus_fields(focus_text)
        title_normalized = normalize_title(title)
        half = len(title_normalized) / 2
        for label in ("入口1", "入口2", "核心词"):
            value = focus_fields.get(label, "")
            if not value:
                issues.append(f"[内容] 标题R{row} D列缺少{label}")
                continue
            position = title_normalized.find(normalize_title(value))
            if position < 0:
                issues.append(f"[内容] 标题R{row} D列{label}未出现在B列标题中")
            elif label.startswith("入口") and position > half:
                issues.append(f"[内容] 标题R{row} {label}应位于标题前半部分")
        core_term = normalize_title(focus_fields.get("核心词", ""))
        if core_term and core_term not in approved_core_terms:
            issues.append(f"[内容] 标题R{row}核心词未匹配关键词页中front为yes的核心词或同义核心词")
        if focus_fields.get("入口1") and normalize_title(focus_fields["入口1"]) == normalize_title(focus_fields.get("入口2", "")):
            issues.append(f"[内容] 标题R{row}两个搜索入口不得相同")
        promoted_variant = focus_fields.get("高阶选项", "")
        title_protected_terms.append([focus_fields.get("核心词", ""), promoted_variant])
        if promoted_variant and normalize_title(promoted_variant) not in title_normalized:
            issues.append(f"[内容] 标题R{row}高阶选项未出现在B列标题中")
        translation = str(title_ws.cell(row, 5).value or "").strip()
        if not translation:
            issues.append(f"[内容] 标题R{row} E列中文翻译为空")
        missing = missing_detail_anchors(title, translation)
        if missing:
            issues.append(f"[内容] 标题R{row} B/E列数字或型号锚点不同步: {', '.join(missing)}")
        translations.append(translation)
        structure = str(title_ws.cell(row, 6).value or "").strip()
        structures.append(structure)
        if not structure or len(re.findall(r"【[^】]+】", structure)) < 2:
            issues.append(f"[内容] 标题R{row} F列结构标签不足")
        for issue in title_text_issues(title, focus_text, translation):
            issues.append(f"[内容] 标题R{row}{issue}")
        for warning in title_text_warnings(title):
            issues.append(f"[警告] 标题R{row}{warning}")
    if len(titles) != TITLE_COUNT:
        issues.append(f"[内容] 标题{len(titles)}条，应为{TITLE_COUNT}条")
    if len(translations) == TITLE_COUNT:
        translation_counts = Counter(translations)
        most_repeated = max(translation_counts.values(), default=0)
        if most_repeated >= TITLE_COUNT // 2:
            issues.append("[内容] 标题E列大面积复用同一文本，必须逐条对应B列标题")
        duplicate_translation_count = sum(count - 1 for count in translation_counts.values() if count > 1)
        if duplicate_translation_count and most_repeated < TITLE_COUNT // 2:
            issues.append(
                f"[警告] 标题E列存在{duplicate_translation_count}条重复翻译；"
                "词序不同但含义相同时允许，其余情况请按B列事实逐条复核"
            )
    if len(structures) == TITLE_COUNT and len(set(structures)) < 2:
        issues.append("[内容] 标题F列整组复用同一结构，必须按每条标题实际构成填写")
    similarity_warnings = []
    for finding in similarity_findings(titles, title_protected_terms):
        left_row, right_row = title_rows[finding.left - 1], title_rows[finding.right - 1]
        if finding.kind == "exact":
            issues.append(f"[内容] 标题R{left_row}与R{right_row}完全重复")
        elif finding.severity == "error":
            issues.append(
                f"[内容] 标题R{left_row}与R{right_row}保持原顺序的大段内容近乎复制"
                f"{finding.score:.1%}，必须自然重写其中至少一条"
            )
        else:
            similarity_warnings.append((finding, left_row, right_row))
    if similarity_warnings:
        involved = sorted({row for _, left_row, right_row in similarity_warnings for row in (left_row, right_row)})
        examples = "、".join(
            f"R{left_row}-R{right_row}({finding.score:.0%})"
            for finding, left_row, right_row in sorted(
                similarity_warnings, key=lambda item: item[0].score, reverse=True,
            )[:5]
        )
        issues.append(
            f"[警告] 标题差异化内容高重合共{len(similarity_warnings)}组，涉及行"
            f"{','.join(map(str, involved))}；最高5组示例: {examples}。"
            "准确用词优先，仅在不改变商品含义时优化"
        )

    detail = wb["商品详情页"]
    thai_parts = []
    detail_chinese = []
    for row in range(2, detail.max_row + 1):
        text = str(detail.cell(row, 3).value or "").strip()
        chinese = str(detail.cell(row, 2).value or "").strip()
        if not str(detail.cell(row, 1).value or "").strip() or not chinese or not text:
            issues.append(f"[内容] 详情R{row}模块名、中文审核内容或泰文为空")
        if chinese:
            detail_chinese.append(chinese)
        if CN.search(text) or any(phrase.lower() in text.lower() for phrase in INTERNAL_PHRASES):
            issues.append(f"[内容] 详情R{row}含中文或内部话术")
        for issue in buyer_visible_text_issues(text):
            issues.append(f"[内容] 详情R{row}{issue}")
        missing = missing_detail_anchors(text, chinese)
        if missing:
            issues.append(f"[内容] 详情R{row} B/C列数字或型号锚点不同步: {', '.join(missing)}")
        if text: thai_parts.append(text)
    if len(detail_chinese) > 1 and len(set(detail_chinese)) != len(detail_chinese):
        issues.append("[内容] 详情B列存在重复审核内容，必须逐行对应同行C列")
    expected_merge = f"D2:D{detail.max_row}"
    if expected_merge not in {str(item) for item in detail.merged_cells.ranges}:
        issues.append(f"[结构] 详情合并区域应为{expected_merge}")
    if str(detail["D2"].value or "").strip() != "\n\n".join(thai_parts):
        issues.append("[内容] 详情D2与C列合并内容不一致")

    spec = wb["产品规格"]
    for row in range(2, spec.max_row + 1):
        translated = str(spec.cell(row, 3).value or "").strip()
        if not str(spec.cell(row, 1).value or "").strip():
            issues.append(f"[内容] 规格R{row} A列为空")
        if CN.search(translated):
            issues.append(f"[内容] 规格R{row}泰文翻译含中文")
        for issue in buyer_visible_text_issues(translated):
            issues.append(f"[内容] 规格R{row}{issue}")
        if len(translated) > 20:
            issues.append(f"[警告] 规格R{row}泰文翻译超过20字符")
    source = _source_rows(Path(path))
    if source:
        rows, fields = source
        actual = [tuple(str(spec.cell(r, {"规格": 1, "规格信息": 2, "分类": 4}[f]).value or "").strip() for f in fields) for r in range(2, spec.max_row + 1)]
        if rows != actual:
            issues.append("[内容] 产品规格A/B/D与导出表行数、顺序或值不一致")
    else:
        issues.append("[警告] 未找到*导出.xlsx，无法交叉验证规格")
    wb.close()
    return issues


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="xlsx、产品目录或批次文档目录")
    args = parser.parse_args(argv)
    files = _discover(args.target)
    if not files:
        parser.error("未找到泰文上架素材xlsx")
    failed = 0
    for file in files:
        issues = check_file(file)
        errors = [issue for issue in issues if not issue.startswith("[警告]")]
        if errors:
            failed += 1; print(f"[FAIL] {file}")
            for issue in issues: print(f"  - {issue}")
        elif issues:
            print(f"[WARN] {file}")
            for issue in issues: print(f"  - {issue}")
        else:
            print(f"[PASS] {file}")
    print(f"汇总: {len(files)}个文件，{failed}个不通过")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
