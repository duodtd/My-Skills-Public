"""Single source of truth for Thai listing workbooks."""

SHEETS = ["泰文关键词", "泰文标题", "商品详情页", "产品规格"]
HEADERS = {
    "泰文关键词": ["序号", "泰文关键词", "中文释义", "关键词类型"],
    "泰文标题": ["序号", "泰文标题", "字符数", "关键词侧重", "中文翻译", "标题组成结构"],
    "商品详情页": ["模块", "中文内容", "泰文内容", "泰文合并复制"],
    "产品规格": ["规格", "规格信息", "泰文翻译", "分类"],
}
WIDTHS = {
    "泰文关键词": {"A": 8, "B": 42, "C": 30, "D": 48},
    "泰文标题": {"A": 8, "B": 65, "C": 10, "D": 42, "E": 42, "F": 32},
    "商品详情页": {"A": 16, "B": 50, "C": 85, "D": 85},
    "产品规格": {"A": 25, "B": 30, "C": 30, "D": 40},
}
ROW_HEIGHTS = {"泰文关键词": 36, "泰文标题": 64, "商品详情页": 80, "产品规格": 22}
TITLE_MIN_LEN, TITLE_MAX_LEN, TITLE_COUNT = 90, 120, 20
COLORS = {
    "header": "2F5496", "even": "F2F6FC", "odd": "FFFFFF",
    "border": "B4C6E7", "merge": "E8F0FE",
}
KEYWORD_COLORS = {
    "核心词": "DBEEF4", "精准入口": "DBEEF4", "强长尾": "E2EFDA",
    "长尾词": "E2EFDA", "属性词": "FCE4D6", "材质词": "FCE4D6",
    "规格词": "FCE4D6", "场景词": "EDEDED", "适用人群": "EDEDED",
    "blocked": "F4CCCC", "rejected": "F4CCCC", "合规处理记录": "FFF2CC",
    "运行记录": "D9EAD3", "internal_only": "D9D9D9",
}
AUDIT_TYPES = {"合规处理记录", "运行记录", "blocked", "rejected", "internal_only"}
CHINESE_FONT, THAI_FONT = "微软雅黑", "Tahoma"
