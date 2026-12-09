# 通用生产管线

本管线把确定性工作交给 `scripts/production.py`，AI只负责逐图理解和泰文内容。上下文JSON与内容JSON是临时工作文件，放在当前任务的工作目录，不得写入产品目录；产品目录最终只新增 `{产品编号}_泰文上架素材.xlsx`。

## 1. 批次扫描

```powershell
py -X utf8 scripts/production.py scan "<产品或批次目录>" --limit 5 --output "<临时scan.json>"
```

- `--limit 5` 对应“正常执行”；`--limit N` 对应“处理N个”；`--limit 0` 对应“全部跑完”。
- 只选 `missing` 或 `stale`；`current` 跳过。
- 批次只扫描直接子产品目录；不会递归进入 `listing参考`。

## 2. 单产品上下文

```powershell
py -X utf8 scripts/production.py inspect "<产品目录>" --output "<临时context.json>"
```

输出包含：

- 根目录导出表与图片清单；
- 输入签名，用于阻止“看图后输入又变化”的竞态；
- 导出表表头映射、可售SKU行、不可售SKU审计记录和控制字段；
- `payload_template` 内容JSON骨架。

执行 `inspect` 后仍必须逐一查看 `images` 中的全部根目录图片。脚本不做视觉判断，也不得用它跳过图片理解。

## 3. 内容JSON契约

从 `payload_template` 复制后填写，固定结构：

```json
{
  "schema_version": 2,
  "product_id": "产品编号",
  "input_signature": "原样保留inspect值",
  "evidence": {
    "product_identity": "中文商品身份",
    "confirmed_facts": ["已确认事实"],
    "conflicts": ["来源冲突及采用结论"],
    "excluded_claims": ["不采用的内容及原因"]
  },
  "keywords": [
    {
      "thai": "泰文词",
      "chinese": "中文释义",
      "type": "核心词",
      "source": "图片+导出表",
      "front": true,
      "note": "采用理由"
    }
  ],
  "titles": [
    {
      "thai": "90–120字符的泰文标题",
      "entry_1": "标题前半部分的搜索入口1",
      "entry_2": "标题前半部分的搜索入口2",
      "required_core_term": "标题中必须保留的完整核心商品词",
      "promoted_variant": "仅在链接含层级不同选项时填写高阶选项，否则留空",
      "focus": "两个入口及本条侧重",
      "chinese": "完整中文翻译",
      "structure": "【核心词】...【强长尾词】..."
    }
  ],
  "details": [
    {"module": "模块名", "chinese": "中文审核内容", "thai": "泰文买家内容"}
  ],
  "spec_translations": {
    "导出表规格原值": "泰文变体名"
  }
}
```

约束：

- `input_signature`、`product_id` 和 `spec_translations` 的键不得自行修改。
- 关键词8–40条；审计行不手写，由脚本自动生成。
- 标题正好20条；每条90–120字符，不足90或超过120均阻止构建。AI须根据确认事实补全有价值信息，不得为凑长度编造；证据不足则暂停该产品。脚本验证中文、完全重复、保持原顺序的大段近乎复制、文本规则、结构标签，以及 `entry_1`、`entry_2`、`required_core_term` 和适用时的 `promoted_variant` 是否真实存在于标题中。`required_core_term` 必须匹配关键词池中 `front: true` 的 `核心词` 或 `同义核心词`。重复度评估会排除已核验的核心词与高阶选项；纯换序和其余高重合只汇总提示，不得为通过检查改用不准确词。中文翻译按数字和型号锚点逐条核对，仅词序不同且含义相同时允许重复。
- `details` 至少4个有效模块；信息密度仍按内容规则执行，不能用4个空泛模块过关。
- 规格翻译逐项覆盖全部可售规格；A/B/D由脚本从源表原样写入。“规格信息”为空、为“不卖”或“单个不卖”的SKU已在inspect阶段排除，不得出现在标题、详情和规格翻译中。

## 4. 验证与构建

先做无写入验证：

```powershell
py -X utf8 scripts/production.py build "<产品目录>" "<临时payload.json>" --dry-run
```

通过后正式构建：

```powershell
py -X utf8 scripts/production.py build "<产品目录>" "<临时payload.json>"
```

- 脚本自动匹配本地热搜词、按词表适用字段扫描平台规则、添加审计记录、创建四页签、调用统一排版并运行QC。硬错误（包括标题不足90字符）阻止构建；非缩写标点等警告会保留并报告。
- 构建使用同目录临时文件；QC通过后再原子替换最终文件，避免中途留下损坏xlsx。
- 现有输出仍为最新时默认拒绝覆盖；用户明确要求重建时使用 `--force`。
- 文件被WPS或Office锁定时停止，不结束进程。

## 5. AI仍需负责的判断

- 商品身份、图片是否混款、SKU映射与证据冲突；
- 卖点是否被当前商品直接证据支持；
- 泰文关键词相关性、20条标题的自然差异和前段双入口；
- 按内容规则精简名词/材质/功能等短语，核验颜色与特点的修饰关系、数量及尺寸选项映射；共享长度必须真实相同，删除来源话术或冗余连接词不能丢失商品事实或新增卖点；
- 详情自然度、事实边界和敏感品类的保守表达。

脚本验证结构与明确规则，不替代这些语义判断。
