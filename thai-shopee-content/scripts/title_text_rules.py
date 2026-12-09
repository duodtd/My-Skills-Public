from __future__ import annotations

import re


SKU_TOKEN = re.compile(r"(?<![A-Za-z])SKU(?![A-Za-z])", re.I)
ENGLISH_PACK = re.compile(r"(?<![A-Za-z])PACK(?![A-Za-z])", re.I)
NONPREFERRED_THAI_PACK = re.compile(r"แพ็ก|แพ็ค")
AWKWARD_NET_WEIGHT = re.compile(r"(?:อย่างละ\s*)?\d+(?:[.,]\d+)?\s*กรัม\s*สุทธิ", re.I)
HTML_ENTITY = re.compile(r"&#(?:x[0-9a-f]+|\d+);", re.I)
LATIN_DIMENSION_UNIT = re.compile(r"\d+(?:[.,]\d+)?\s*(?:cm|mm)\b", re.I)
LATIN_METER_IN_DIMENSION = re.compile(
    r"(?:ความยาว|ยาว|ความกว้าง|กว้าง|ความสูง|สูง|ขนาด)\s*\d+(?:[.,]\d+)?\s*m(?![A-Za-z0-9])", re.I
)
NONPREFERRED_DIMENSION_SIGN = re.compile(r"\d+(?:[.,]\d+)?\s*[x×]\s*\d", re.I)
PACK_SPACING = re.compile(r"แพค\s+\d|แพค\d+\s+ชิ้น")
BREAK_PUNCTUATION = re.compile(r"[,，;；。！？、]")
IMAGE_ATTRIBUTION = re.compile(r"ตาม(?:ที่ระบุ|ที่แสดง)?ใน(?:ภาพ|รูป)|ตาม(?:ภาพ|รูป)|(?:ภาพ|รูป)(?:ระบุ|แสดง)")
NEGATIVE_MATERIAL = re.compile(r"(?:ไม่ใช่|ไม่ใช่วัสดุ|ไม่ได้ทำจาก)\s*(?:วัสดุ\s*)?(?:ABS|PP|PVC|PET|พลาสติก|สแตนเลส|เหล็ก|ไม้|แก้ว)", re.I)
# Explicitly rejected title wording; whitespace variants have the same meaning.
SALES_SCOPE_PHRASES = (
    "เฉพาะของเล่นไม่รวมเก้าอี้",
    "เฉพาะอุปกรณ์เสริม",
    "ไม่รวมเก้าอี้โยก",
    "เฉพาะของเล่น1ชิ้น",
    "แบบอุปกรณ์เสริม1ชิ้น",
    "จำหน่ายเฉพาะคาน",
)
# Other sales-scope wording requires context, not a blanket ban on ไม่ / เฉพาะ.
SALES_SCOPE_REVIEW = re.compile(
    r"(?:ขาย|จำหน่าย)\s*(?:เฉพาะ|แต่)"
    r"|เฉพาะ\s*(?:ตัวสินค้า|ตัวเครื่อง|ของเล่น|อุปกรณ์เสริม|คาน)"
    r"|(?:ไม่รวม|ไม่แถม)\s*(?:เก้าอี้|ตัวเครื่อง|สินค้าในภาพ|ของตกแต่ง|อุปกรณ์ประกอบฉาก|สินค้าที่ใช้จัดแสดง)"
)


def sales_scope_matches(thai: str) -> list[str]:
    compact = re.sub(r"\s+", "", thai)
    return [phrase for phrase in SALES_SCOPE_PHRASES if phrase in compact]


def title_text_issues(thai: str, focus: str = "", chinese: str = "") -> list[str]:
    """Return deterministic buyer-title wording violations."""
    issues = []
    audit_text = "\n".join((thai, focus, chinese))
    if SKU_TOKEN.search(audit_text):
        issues.append("含内部词SKU")
    if ENGLISH_PACK.search(thai):
        issues.append("数量包装使用英文pack，应写แพค")
    if NONPREFERRED_THAI_PACK.search(thai):
        issues.append("数量包装应统一写แพค")
    if AWKWARD_NET_WEIGHT.search(thai):
        issues.append("净含量语序不自然，应写สุทธิN กรัมต่อหลอด或สุทธิN กรัม")
    if HTML_ENTITY.search(thai):
        issues.append("含HTML实体，应写普通空格")
    if LATIN_DIMENSION_UNIT.search(thai) or LATIN_METER_IN_DIMENSION.search(thai):
        issues.append("尺寸单位应使用泰语ม.、ซม.或มม.")
    if NONPREFERRED_DIMENSION_SIGN.search(thai):
        issues.append("尺寸乘号应统一使用*")
    if PACK_SPACING.search(thai):
        issues.append("包装数量应连写为แพคNชิ้น")
    scope_matches = sales_scope_matches(thai)
    if scope_matches:
        issues.append("含标题禁用销售范围说明（" + "、".join(scope_matches) + "），移至详情包装内容，并用已确认卖点重写标题")
    return issues


def title_text_warnings(thai: str) -> list[str]:
    """Return stylistic findings that need review but are not universal errors."""
    warnings = []
    if BREAK_PUNCTUATION.search(thai):
        warnings.append("使用了断句标点，通常应改为空格自然断句")
    if IMAGE_ATTRIBUTION.search(thai):
        warnings.append("疑似图片来源话术，应直接写已确认事实；款式图案标识需结合商品复核")
    if "เหมาะสำหรับ" in thai:
        warnings.append("适用表达可精简为สำหรับ，需保持原适用范围和自然语序")
    if "ซิปใส" in thai:
        warnings.append("复核透明与拉链的修饰关系；透明商品带拉链可写สีใส มีซิป，透明拉链商品不可机械替换")
    if NEGATIVE_MATERIAL.search(thai):
        warnings.append("疑似多余的否定材质说明，通常只写实际วัสดุ+材质，内部排除证据另行保留")
    if not sales_scope_matches(thai) and SALES_SCOPE_REVIEW.search(thai):
        warnings.append("疑似销售范围说明，复核是否为仅售配件或不含展示主体；此类说明移至详情，保留必要商品身份与适配区别")
    return warnings


def buyer_visible_text_issues(thai: str) -> list[str]:
    """Return internal terminology that must not appear in buyer-facing Thai text."""
    return ["买家端泰文含内部词SKU，应改用ตัวเลือก、รุ่น、สี、ขนาด或แบบ"] if SKU_TOKEN.search(thai) else []
