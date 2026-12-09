---
name: wps-xlsx-meihua
description: 美化独立 xlsx 工作簿，统一字体、表头、颜色、边框、列宽、行高、冻结窗格和筛选，并保持 WPS/Office 兼容。适用于泰文素材、泰文标题汇总、Import 表、质检报告、盘货单等；用户说“排版美化”“表格美化”“xlsx 美化”“统一格式”或“排版优化”时使用。
metadata:
  version: "1.1.0"
---

# ⭐ [表格] WPS 美化

使用确定性脚本美化用户指定的单个工作簿或目录。原文件不修改，在同目录输出 `{原文件名}_美化.xlsx`；跳过 `~$` 临时文件和已有 `_美化.xlsx` 文件。

## 执行

```powershell
& "C:\Users\ExampleUser\AppData\Local\Programs\Python\Python314\python.exe" -X utf8 `
  "C:\Users\ExampleUser\.codex\skills\wps-xlsx-meihua\scripts\format_xlsx.py" `
  "<文件或目录>" [--preset <预设>]
```

未指定预设时按文件名自动识别：

- `泰文上架素材` → `thai-listing`
- `标题汇总` 或 `标题总汇总` → `title-summary`
- `Import` 或 `导入表` → `import-table`
- `质检报告` 或 `qc` → `qc-report`
- 其他 → `default`

## title-summary 标题汇总预设

这是泰文标题汇总表的默认样式，适用于单批次和跨批次汇总：

- 深蓝 `#1F4E78` 表头、白字、27pt 行高，数据区使用白色/浅灰 `#F5F7FA` 交替行。
- 批次或产品切换行使用浅蓝 `#EAF1F8` 和蓝色上分隔线；“合计”行使用 `#DCE6F1` 并加粗。
- 正文使用 Calibri 10pt；含泰文的单元格使用 Tahoma 10pt。
- 只使用细水平分隔线，避免大面积蓝色底纹和密集全边框。
- 标题类行高 46pt；产品统计 23pt；批次统计 25pt。
- 典型列宽：泰文标题 52、中文翻译 38、关键词侧重 28、标题结构 32、素材文件名 42。
- 标题明细冻结前两列和首行；产品统计按结构冻结关键标识列；所有页签启用筛选并隐藏网格线。
- 删除 Excel Table 样式，改用固定 RGB 手动样式，避免 WPS 与 Office 渲染差异。
- 保留原数据、公式和数值格式；产品数/标题数显示千分位。

## 其他预设

- `default`：通用深蓝表头、斑马纹、细边框、自动列宽。
- `thai-listing`：泰文素材专用，Tahoma 字体并增加泰文行高。
- `import-table`：批量导入表，保持 SKU 等关键列的数据类型。
- `qc-report`：保留 Critical/Error/Warning/通过等现有状态颜色，不覆盖质检标记。

## 完成标准

- 输出文件能够被 WPS 和 Microsoft Office 打开。
- 公式保持为公式，工作表数量和数据行数不变。
- 表头、列宽、行高、冻结窗格和筛选符合所选预设。
- 对排版反馈类任务至少视觉检查每个页签的代表区域；发现文字截断、过宽或颜色过重时再做一次小幅调整。
- 文件被占用时报告具体文件，不得强制关闭 WPS/Excel。
