#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
泰文上架素材一键质检脚本
扫描已生成的 {编号}_泰文上架素材.xlsx，执行7大类质检，输出报告xlsx和JSON摘要。
用法: py -X utf8 qc_check.py <目录或文件路径>
"""

import sys
import os
import re
import json
import glob
from datetime import datetime
from collections import defaultdict

try:
    from openpyxl import load_workbook, Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
except ImportError:
    print("ERROR: openpyxl not installed. Run: pip install openpyxl")
    sys.exit(1)

# ============================================================
# 配置
# ============================================================

PYTHON_EXE = r"C:\Users\ExampleUser\AppData\Local\Programs\Python\Python314\python.exe"

# 中文字符正则
CN_REGEX = re.compile(r'[\u4e00-\u9fff]+')

# 泰文字符正则（用于检查中文翻译列是否误含泰文）
TH_REGEX = re.compile(r'[\u0E00-\u0E7F]+')

# 标题字符数范围
TITLE_MIN_LEN = 100
TITLE_MAX_LEN = 120

# 标题数量
EXPECTED_TITLE_COUNT = 20

# 标题差异化阈值（Jaccard相似度）
SIMILARITY_THRESHOLD = 0.6

# 禁用词表
BANNED_WORDS = {
    "品牌相关": ["แบรนด์", "แท้", "ของแท้", "original", "authentic", "genuine"],
    "绝对化词": ["ดีที่สุด", "ที่สุด", "100%", "No.1", "อันดับ1", "อันดับหนึ่ง", "best"],
    "医疗功效": ["รักษา", "เพื่อการรักษา", "ทางการแพทย์", "ใช้รักษา"],  # "ยา"已加入白名单（产品名常见）
    "买家提醒": ["สั่งซื้อด่วน", "จำกัด", "เหลือน้อย", "รีบสั่ง", "ลดพิเศษ"],
    "SKU变体": ["เลือกขนาด", "เลือกสี", "เลือกแบบ", "เลือกชนิด"],
}

# 颜色定义
COLOR_CRITICAL = "FF4444"   # 红色
COLOR_ERROR = "FF8800"      # 橙色
COLOR_WARNING = "FFDD00"    # 黄色
COLOR_PASS = "00CC44"       # 绿色
COLOR_HEADER = "1F4E79"     # 深蓝
COLOR_HEADER_TEXT = "FFFFFF" # 白色

# ============================================================
# 工具函数
# ============================================================

def extract_product_id(filename):
    """从文件名提取产品编号，如 6-7-090_泰文上架素材.xlsx -> 6-7-090"""
    base = os.path.basename(filename)
    match = re.match(r'(\d+-\d+-\d+)', base)
    return match.group(1) if match else base.replace('_泰文上架素材.xlsx', '').replace('.xlsx', '')

def tokenize_thai(text):
    """简单泰文分词：按空格和常见分隔符切分"""
    if not text:
        return set()
    # 按空格、逗号、竖线、斜杠切分
    tokens = re.split(r'[\s,|/]+', text.strip())
    return set(t for t in tokens if len(t) > 0)

def jaccard_similarity(set1, set2):
    """计算Jaccard相似度"""
    if not set1 and not set2:
        return 1.0
    union = set1 | set2
    if not union:
        return 0.0
    intersection = set1 & set2
    return len(intersection) / len(union)

def safe_str(val):
    """安全转字符串"""
    if val is None:
        return ""
    return str(val).strip()

# ============================================================
# 质检检查函数
# ============================================================

def check_chinese_contamination(wb, product_id):
    """1. 中文混入检查"""
    issues = []
    
    # Sheet 2 标题列 B列（索引2），跳过表头行1
    if "泰文标题" in wb.sheetnames or len(wb.sheetnames) >= 2:
        sheet_name = wb.sheetnames[1] if len(wb.sheetnames) >= 2 else "泰文标题"
        if sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            for row in range(2, ws.max_row + 1):
                title = safe_str(ws.cell(row, 2).value)  # B列
                if title and CN_REGEX.search(title):
                    cn_matches = CN_REGEX.findall(title)
                    issues.append({
                        "product_id": product_id,
                        "check": "中文混入",
                        "severity": "Critical",
                        "location": f"{sheet_name}!B{row}",
                        "content": title[:80] + ("..." if len(title) > 80 else ""),
                        "issue": f"标题混入中文: {''.join(cn_matches[:3])}",
                        "suggestion": "替换为对应泰文（适配→ใช้กับ、材质→วัสดุ、规格→ขนาดจำเพาะ）"
                    })
    
    # Sheet 3 详情页 C列（A列模块名允许中文，B列中文内容允许中文，只检查C列泰文内容）
    if len(wb.sheetnames) >= 3:
        sheet_name = wb.sheetnames[2]
        if sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            for row in range(2, ws.max_row + 1):
                content = safe_str(ws.cell(row, 3).value)  # C列（泰文内容）
                if content and CN_REGEX.search(content):
                    cn_matches = CN_REGEX.findall(content)
                    issues.append({
                        "product_id": product_id,
                        "check": "中文混入",
                        "severity": "Critical",
                        "location": f"{sheet_name}!C{row}",
                        "content": content[:80] + ("..." if len(content) > 80 else ""),
                        "issue": f"详情页C列混入中文: {''.join(cn_matches[:3])}",
                        "suggestion": "替换为对应泰文"
                    })
    
    # Sheet 4 产品规格 C列
    if len(wb.sheetnames) >= 4:
        sheet_name = wb.sheetnames[3]
        if sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            for row in range(2, ws.max_row + 1):
                translation = safe_str(ws.cell(row, 3).value)  # C列
                if translation and CN_REGEX.search(translation):
                    cn_matches = CN_REGEX.findall(translation)
                    issues.append({
                        "product_id": product_id,
                        "check": "中文混入",
                        "severity": "Critical",
                        "location": f"{sheet_name}!C{row}",
                        "content": translation[:80],
                        "issue": f"规格翻译混入中文: {''.join(cn_matches[:3])}",
                        "suggestion": "替换为对应泰文"
                    })
    
    return issues

def check_title_length(wb, product_id):
    """2. 标题字符数检查"""
    issues = []
    if len(wb.sheetnames) < 2:
        return issues
    
    sheet_name = wb.sheetnames[1]
    ws = wb[sheet_name]
    
    for row in range(2, ws.max_row + 1):
        title = safe_str(ws.cell(row, 2).value)  # B列
        if not title:
            continue
        
        char_count = len(title)
        if char_count < TITLE_MIN_LEN:
            issues.append({
                "product_id": product_id,
                "check": "标题字符数",
                "severity": "Error",
                "location": f"{sheet_name}!B{row}",
                "content": title[:80] + ("..." if len(title) > 80 else ""),
                "issue": f"字符数={char_count}，低于最小值{TITLE_MIN_LEN}",
                "suggestion": f"补充尾部关键词，增加{TITLE_MIN_LEN - char_count}个字符"
            })
        elif char_count > TITLE_MAX_LEN:
            issues.append({
                "product_id": product_id,
                "check": "标题字符数",
                "severity": "Error",
                "location": f"{sheet_name}!B{row}",
                "content": title[:80] + ("..." if len(title) > 80 else ""),
                "issue": f"字符数={char_count}，超过最大值{TITLE_MAX_LEN}",
                "suggestion": f"删减尾部词，减少{char_count - TITLE_MAX_LEN}个字符"
            })
    
    return issues

def check_banned_words(wb, product_id):
    """3. 禁用词检查"""
    issues = []
    
    # 检查标题列
    if len(wb.sheetnames) >= 2:
        sheet_name = wb.sheetnames[1]
        ws = wb[sheet_name]
        for row in range(2, ws.max_row + 1):
            title = safe_str(ws.cell(row, 2).value)
            if not title:
                continue
            title_lower = title.lower()
            for category, words in BANNED_WORDS.items():
                for word in words:
                    if word.lower() in title_lower:
                        issues.append({
                            "product_id": product_id,
                            "check": "禁用词",
                            "severity": "Error",
                            "location": f"{sheet_name}!B{row}",
                            "content": title[:80] + ("..." if len(title) > 80 else ""),
                            "issue": f"{category}禁用词: {word}",
                            "suggestion": f"删除或替换该{category}词汇"
                        })
    
    # 检查详情页C列（泰文内容列）
    if len(wb.sheetnames) >= 3:
        sheet_name = wb.sheetnames[2]
        ws = wb[sheet_name]
        for row in range(2, ws.max_row + 1):
            content = safe_str(ws.cell(row, 3).value)  # C列（泰文内容）
            if not content:
                continue
            content_lower = content.lower()
            for category, words in BANNED_WORDS.items():
                for word in words:
                    if word.lower() in content_lower:
                        issues.append({
                            "product_id": product_id,
                            "check": "禁用词",
                            "severity": "Error",
                            "location": f"{sheet_name}!C{row}",
                            "content": content[:80] + ("..." if len(content) > 80 else ""),
                            "issue": f"{category}禁用词: {word}",
                            "suggestion": f"删除或替换该{category}词汇"
                        })
    
    return issues

def check_title_differentiation(wb, product_id):
    """4. 标题差异化检查"""
    issues = []
    if len(wb.sheetnames) < 2:
        return issues
    
    sheet_name = wb.sheetnames[1]
    ws = wb[sheet_name]
    
    titles = []
    for row in range(2, ws.max_row + 1):
        title = safe_str(ws.cell(row, 2).value)
        if title:
            titles.append((row, title))
    
    if len(titles) < 2:
        return issues
    
    # 计算两两相似度
    token_sets = [(r, t, tokenize_thai(t)) for r, t in titles]
    similar_pairs = []
    
    for i in range(len(token_sets)):
        for j in range(i + 1, len(token_sets)):
            row_i, title_i, tokens_i = token_sets[i]
            row_j, title_j, tokens_j = token_sets[j]
            sim = jaccard_similarity(tokens_i, tokens_j)
            if sim > SIMILARITY_THRESHOLD:
                similar_pairs.append((row_i, row_j, sim, title_i, title_j))
    
    # 取相似度最高的前5对
    similar_pairs.sort(key=lambda x: x[2], reverse=True)
    for row_i, row_j, sim, title_i, title_j in similar_pairs[:5]:
        issues.append({
            "product_id": product_id,
            "check": "标题差异化",
            "severity": "Warning",
            "location": f"{sheet_name}!B{row_i} & B{row_j}",
            "content": f"标题{row_i-1}: {title_i[:50]}... | 标题{row_j-1}: {title_j[:50]}...",
            "issue": f"Jaccard相似度={sim:.2f}，超过阈值{SIMILARITY_THRESHOLD}",
            "suggestion": "增加两条标题的关键词差异，降低相似度"
        })
    
    return issues

def check_keyword_focus(wb, product_id):
    """5. 关键词侧重填写检查"""
    issues = []
    if len(wb.sheetnames) < 2:
        return issues
    
    sheet_name = wb.sheetnames[1]
    ws = wb[sheet_name]
    
    for row in range(2, ws.max_row + 1):
        title = safe_str(ws.cell(row, 2).value)
        focus = safe_str(ws.cell(row, 4).value)  # D列
        
        if title and not focus:
            issues.append({
                "product_id": product_id,
                "check": "关键词侧重",
                "severity": "Error",
                "location": f"{sheet_name}!D{row}",
                "content": f"标题: {title[:50]}...",
                "issue": "关键词侧重(D列)为空",
                "suggestion": "填写关键词类型描述，如'核心词+规格词+场景词'"
            })
    
    return issues

def check_translation_sync(wb, product_id):
    """6. 翻译与结构同步检查"""
    issues = []
    if len(wb.sheetnames) < 2:
        return issues
    
    sheet_name = wb.sheetnames[1]
    ws = wb[sheet_name]
    
    for row in range(2, ws.max_row + 1):
        title = safe_str(ws.cell(row, 2).value)     # B列 泰文标题
        translation = safe_str(ws.cell(row, 5).value) # E列 中文翻译
        structure = safe_str(ws.cell(row, 6).value)   # F列 结构标签
        
        if not title:
            continue
        
        # B有内容但E为空
        if title and not translation:
            issues.append({
                "product_id": product_id,
                "check": "翻译同步",
                "severity": "Warning",
                "location": f"{sheet_name}!E{row}",
                "content": f"标题: {title[:50]}...",
                "issue": "中文翻译(E列)为空",
                "suggestion": "填写与泰文标题对应的中文翻译"
            })
        
        # B有内容但F为空
        if title and not structure:
            issues.append({
                "product_id": product_id,
                "check": "翻译同步",
                "severity": "Warning",
                "location": f"{sheet_name}!F{row}",
                "content": f"标题: {title[:50]}...",
                "issue": "结构标签(F列)为空",
                "suggestion": "填写标题组成结构，如'核心词+规格词+场景词'"
            })
        
        # E列中文翻译中包含泰文字符
        if translation and TH_REGEX.search(translation):
            issues.append({
                "product_id": product_id,
                "check": "翻译同步",
                "severity": "Error",
                "location": f"{sheet_name}!E{row}",
                "content": translation[:80],
                "issue": "中文翻译(E列)中包含泰文字符",
                "suggestion": "检查翻译列是否误填入泰文内容"
            })
        
        # F列结构标签中包含泰文字符
        if structure and TH_REGEX.search(structure):
            issues.append({
                "product_id": product_id,
                "check": "翻译同步",
                "severity": "Error",
                "location": f"{sheet_name}!F{row}",
                "content": structure[:80],
                "issue": "结构标签(F列)中包含泰文字符",
                "suggestion": "结构标签应使用中文描述，如'核心词+规格词'"
            })
    
    return issues

def check_sheet_structure(wb, product_id):
    """7. Sheet结构完整性检查"""
    issues = []
    
    expected_sheets = 4
    actual_sheets = len(wb.sheetnames)
    
    # Sheet数量
    if actual_sheets != expected_sheets:
        issues.append({
            "product_id": product_id,
            "check": "Sheet结构",
            "severity": "Error",
            "location": "整个工作簿",
            "content": f"Sheet名: {wb.sheetnames}",
            "issue": f"Sheet数量={actual_sheets}，期望{expected_sheets}个",
            "suggestion": "确保4个Sheet: 关键词/标题/详情页/产品规格"
        })
    
    # Sheet 2 标题数量
    if actual_sheets >= 2:
        sheet_name = wb.sheetnames[1]
        ws = wb[sheet_name]
        title_count = 0
        for row in range(2, ws.max_row + 1):
            if safe_str(ws.cell(row, 2).value):
                title_count += 1
        
        if title_count != EXPECTED_TITLE_COUNT:
            issues.append({
                "product_id": product_id,
                "check": "Sheet结构",
                "severity": "Error",
                "location": f"{sheet_name}",
                "content": f"实际标题数: {title_count}",
                "issue": f"标题数量={title_count}，期望{EXPECTED_TITLE_COUNT}条",
                "suggestion": f"{'补充' if title_count < EXPECTED_TITLE_COUNT else '删减'}{abs(title_count - EXPECTED_TITLE_COUNT)}条标题"
            })
        
        # Sheet 2 列数
        if ws.max_column < 6:
            issues.append({
                "product_id": product_id,
                "check": "Sheet结构",
                "severity": "Error",
                "location": f"{sheet_name}",
                "content": f"实际列数: {ws.max_column}",
                "issue": f"列数={ws.max_column}，期望6列",
                "suggestion": "确保6列: 序号/泰文标题/字符数/关键词侧重/中文翻译/标题组成结构"
            })
    
    # Sheet 4 产品规格 C列长度和分隔符
    if actual_sheets >= 4:
        sheet_name = wb.sheetnames[3]
        ws = wb[sheet_name]
        for row in range(2, ws.max_row + 1):
            translation = safe_str(ws.cell(row, 3).value)  # C列
            if not translation:
                continue
            
            if len(translation) > 20:
                issues.append({
                    "product_id": product_id,
                    "check": "Sheet结构",
                    "severity": "Warning",
                    "location": f"{sheet_name}!C{row}",
                    "content": translation,
                    "issue": f"泰文翻译长度={len(translation)}，超过20字符",
                    "suggestion": "精简翻译，每个变体只写一个翻译"
                })
            
            if '/' in translation:
                issues.append({
                    "product_id": product_id,
                    "check": "Sheet结构",
                    "severity": "Warning",
                    "location": f"{sheet_name}!C{row}",
                    "content": translation,
                    "issue": "泰文翻译包含'/'分隔符",
                    "suggestion": "每个变体只写一个翻译，不要用/分隔多个"
                })
    
    # Sheet 1 关键词数量
    if actual_sheets >= 1:
        sheet_name = wb.sheetnames[0]
        ws = wb[sheet_name]
        keyword_count = 0
        for row in range(2, ws.max_row + 1):
            if safe_str(ws.cell(row, 2).value):
                keyword_count += 1
        
        if keyword_count < 10:
            issues.append({
                "product_id": product_id,
                "check": "Sheet结构",
                "severity": "Warning",
                "location": f"{sheet_name}",
                "content": f"实际关键词数: {keyword_count}",
                "issue": f"关键词数量={keyword_count}，建议至少10个",
                "suggestion": "补充更多关键词：核心词、长尾词、规格词等"
            })
    
    return issues

# ============================================================
# 主质检函数
# ============================================================

def run_qc_on_file(filepath):
    """对单个xlsx文件执行全部质检"""
    product_id = extract_product_id(filepath)
    all_issues = []
    
    try:
        wb = load_workbook(filepath, data_only=True, read_only=False)
    except Exception as e:
        return [{
            "product_id": product_id,
            "check": "文件读取",
            "severity": "Critical",
            "location": filepath,
            "content": str(e)[:100],
            "issue": f"无法读取文件: {e}",
            "suggestion": "检查文件是否被WPS锁定，尝试taskkill关闭wps.exe/et.exe"
        }]
    
    # 执行7大类检查
    all_issues.extend(check_chinese_contamination(wb, product_id))
    all_issues.extend(check_title_length(wb, product_id))
    all_issues.extend(check_banned_words(wb, product_id))
    all_issues.extend(check_title_differentiation(wb, product_id))
    all_issues.extend(check_keyword_focus(wb, product_id))
    all_issues.extend(check_translation_sync(wb, product_id))
    all_issues.extend(check_sheet_structure(wb, product_id))
    
    wb.close()
    return all_issues

def generate_report(all_results, output_dir):
    """生成质检报告xlsx和JSON摘要"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # 汇总数据
    summary = []
    details = []
    
    for filepath, issues in all_results.items():
        product_id = extract_product_id(filepath)
        critical = sum(1 for i in issues if i["severity"] == "Critical")
        error = sum(1 for i in issues if i["severity"] == "Error")
        warning = sum(1 for i in issues if i["severity"] == "Warning")
        passed = 7 - (1 if critical else 0) - (1 if error else 0)  # 粗略计算通过项
        
        status = "PASS" if critical == 0 and error == 0 else "FAIL"
        
        summary.append({
            "product_id": product_id,
            "filename": os.path.basename(filepath),
            "critical": critical,
            "error": error,
            "warning": warning,
            "status": status
        })
        
        for issue in issues:
            details.append(issue)
    
    # 按产品编号排序
    summary.sort(key=lambda x: x["product_id"])
    details.sort(key=lambda x: (x["product_id"], x["severity"], x["check"]))
    
    # 写JSON摘要
    json_path = os.path.join(output_dir, f"qc_result_{timestamp}.json")
    json_data = {
        "generated_at": datetime.now().isoformat(),
        "total_files": len(all_results),
        "passed": sum(1 for s in summary if s["status"] == "PASS"),
        "failed": sum(1 for s in summary if s["status"] == "FAIL"),
        "total_critical": sum(s["critical"] for s in summary),
        "total_error": sum(s["error"] for s in summary),
        "total_warning": sum(s["warning"] for s in summary),
        "summary": summary,
        "details": details
    }
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(json_data, f, ensure_ascii=False, indent=2)
    
    # 写xlsx报告
    report_path = os.path.join(output_dir, f"质检报告_{timestamp}.xlsx")
    wb = Workbook()
    
    # 样式
    header_font = Font(name='Calibri', bold=True, color=COLOR_HEADER_TEXT, size=11)
    header_fill = PatternFill(start_color=COLOR_HEADER, end_color=COLOR_HEADER, fill_type="solid")
    normal_font = Font(name='Calibri', size=10)
    border = Border(
        left=Side(style='thin', color='CCCCCC'),
        right=Side(style='thin', color='CCCCCC'),
        top=Side(style='thin', color='CCCCCC'),
        bottom=Side(style='thin', color='CCCCCC')
    )
    
    severity_colors = {
        "Critical": PatternFill(start_color=COLOR_CRITICAL, end_color=COLOR_CRITICAL, fill_type="solid"),
        "Error": PatternFill(start_color=COLOR_ERROR, end_color=COLOR_ERROR, fill_type="solid"),
        "Warning": PatternFill(start_color=COLOR_WARNING, end_color=COLOR_WARNING, fill_type="solid"),
        "PASS": PatternFill(start_color=COLOR_PASS, end_color=COLOR_PASS, fill_type="solid"),
    }
    severity_fonts = {
        "Critical": Font(name='Calibri', size=10, bold=True, color="FFFFFF"),
        "Error": Font(name='Calibri', size=10, bold=True, color="FFFFFF"),
        "Warning": Font(name='Calibri', size=10, color="333333"),
        "PASS": Font(name='Calibri', size=10, bold=True, color="FFFFFF"),
    }
    
    # Sheet 1: 汇总
    ws1 = wb.active
    ws1.title = "汇总"
    headers1 = ["产品编号", "文件名", "Critical", "Error", "Warning", "状态"]
    for col, header in enumerate(headers1, 1):
        cell = ws1.cell(1, col, header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal='center')
        cell.border = border
    
    for i, s in enumerate(summary, 2):
        ws1.cell(i, 1, s["product_id"]).font = normal_font
        ws1.cell(i, 2, s["filename"]).font = normal_font
        ws1.cell(i, 3, s["critical"]).font = normal_font
        ws1.cell(i, 4, s["error"]).font = normal_font
        ws1.cell(i, 5, s["warning"]).font = normal_font
        status_cell = ws1.cell(i, 6, s["status"])
        status_cell.font = severity_fonts.get(s["status"], normal_font)
        status_cell.fill = severity_colors.get(s["status"], PatternFill())
        status_cell.alignment = Alignment(horizontal='center')
        
        for col in range(1, 7):
            ws1.cell(i, col).border = border
    
    # 列宽
    ws1.column_dimensions['A'].width = 15
    ws1.column_dimensions['B'].width = 35
    ws1.column_dimensions['C'].width = 12
    ws1.column_dimensions['D'].width = 10
    ws1.column_dimensions['E'].width = 12
    ws1.column_dimensions['F'].width = 10
    
    # Sheet 2: 明细
    ws2 = wb.create_sheet("明细")
    headers2 = ["产品编号", "检查项", "严重级别", "位置", "内容", "问题描述", "建议"]
    for col, header in enumerate(headers2, 1):
        cell = ws2.cell(1, col, header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal='center')
        cell.border = border
    
    for i, d in enumerate(details, 2):
        ws2.cell(i, 1, d["product_id"]).font = normal_font
        ws2.cell(i, 2, d["check"]).font = normal_font
        
        sev_cell = ws2.cell(i, 3, d["severity"])
        sev_cell.font = severity_fonts.get(d["severity"], normal_font)
        sev_cell.fill = severity_colors.get(d["severity"], PatternFill())
        sev_cell.alignment = Alignment(horizontal='center')
        
        ws2.cell(i, 4, d["location"]).font = normal_font
        ws2.cell(i, 5, d["content"]).font = normal_font
        ws2.cell(i, 6, d["issue"]).font = normal_font
        ws2.cell(i, 7, d["suggestion"]).font = normal_font
        
        for col in range(1, 8):
            ws2.cell(i, col).border = border
            if col not in (3,):
                ws2.cell(i, col).alignment = Alignment(vertical='top', wrap_text=True)
    
    # 列宽
    ws2.column_dimensions['A'].width = 15
    ws2.column_dimensions['B'].width = 15
    ws2.column_dimensions['C'].width = 12
    ws2.column_dimensions['D'].width = 20
    ws2.column_dimensions['E'].width = 50
    ws2.column_dimensions['F'].width = 40
    ws2.column_dimensions['G'].width = 40
    
    # 冻结表头
    ws1.freeze_panes = 'A2'
    ws2.freeze_panes = 'A2'
    
    wb.save(report_path)
    wb.close()
    
    return report_path, json_path, json_data

# ============================================================
# 主入口
# ============================================================

def main():
    if len(sys.argv) < 2:
        print("用法: py -X utf8 qc_check.py <目录或文件路径>")
        print("示例: py -X utf8 qc_check.py W:\\TH1\\000盘货单\\20260811\\文档")
        print("示例: py -X utf8 qc_check.py W:\\TH1\\000盘货单\\20260811\\文档\\6-7-090_泰文上架素材.xlsx")
        sys.exit(1)
    
    input_path = sys.argv[1]
    
    if not os.path.exists(input_path):
        print(f"ERROR: 路径不存在: {input_path}")
        sys.exit(1)
    
    # 收集待检查文件
    xlsx_files = []
    if os.path.isfile(input_path):
        if input_path.endswith('.xlsx') and not input_path.startswith('~$'):
            xlsx_files.append(input_path)
        else:
            print(f"ERROR: 文件不是xlsx格式: {input_path}")
            sys.exit(1)
    elif os.path.isdir(input_path):
        # 递归搜索所有 _泰文上架素材.xlsx 文件
        for root, dirs, files in os.walk(input_path):
            for f in files:
                if f.endswith('_泰文上架素材.xlsx') and not f.startswith('~$'):
                    xlsx_files.append(os.path.join(root, f))
    
    if not xlsx_files:
        print("未找到泰文上架素材xlsx文件")
        sys.exit(0)
    
    # 排序
    xlsx_files.sort()
    
    print(f"找到 {len(xlsx_files)} 个待检查文件")
    print("-" * 60)
    
    # 执行质检
    all_results = {}
    for filepath in xlsx_files:
        product_id = extract_product_id(filepath)
        print(f"检查中: {product_id} ...", end=" ")
        
        issues = run_qc_on_file(filepath)
        all_results[filepath] = issues
        
        critical = sum(1 for i in issues if i["severity"] == "Critical")
        error = sum(1 for i in issues if i["severity"] == "Error")
        warning = sum(1 for i in issues if i["severity"] == "Warning")
        status = "PASS" if critical == 0 and error == 0 else "FAIL"
        
        print(f"Critical={critical} Error={error} Warning={warning} -> {status}")
    
    print("-" * 60)
    
    # 生成报告
    output_dir = os.path.dirname(xlsx_files[0]) if os.path.isfile(input_path) else input_path
    report_path, json_path, json_data = generate_report(all_results, output_dir)
    
    # 打印汇总
    print(f"\n质检完成!")
    print(f"总文件数: {json_data['total_files']}")
    print(f"通过: {json_data['passed']} | 不通过: {json_data['failed']}")
    print(f"Critical: {json_data['total_critical']} | Error: {json_data['total_error']} | Warning: {json_data['total_warning']}")
    print(f"\n报告文件: {report_path}")
    print(f"JSON摘要: {json_path}")
    
    # 打印所有Critical和Error
    if json_data['total_critical'] > 0 or json_data['total_error'] > 0:
        print(f"\n{'='*60}")
        print("Critical 和 Error 问题列表:")
        print(f"{'='*60}")
        for d in json_data['details']:
            if d['severity'] in ('Critical', 'Error'):
                print(f"  [{d['severity']}] {d['product_id']} - {d['check']}")
                print(f"    位置: {d['location']}")
                print(f"    问题: {d['issue']}")
                print(f"    建议: {d['suggestion']}")
                print()

if __name__ == "__main__":
    main()
