---
name: shopee-piliang-shangjia
description: 生成和局部更新泰国 Shopee 批量导入表：按店铺生成 31 列 Import xlsx、复核/修改分类、刷新并视觉匹配 SKU 图、填充 O 列、回读验证。用户说“生成导入表”“批量上架表”“Import表”“填充变种图”，或对已有批次要求修改分类、更新 SKU 图时使用；不用于 BigSeller 发布或泰文素材生成。
metadata:
  version: 2.1.3
---

# ⭐ [Shopee] 批量上架表

这是一个对外单一的全流程。内部先生成 O 列留空的导入表，再视觉匹配 SKU 图并填充 O 列；O 留空只是可恢复的中间态，不是正常交付结果。

已有导入表时，用户只要求改某个分类、更新某个产品的图片或补图，按 [references/targeted-updates.md](references/targeted-updates.md) 局部更新，不重新生成整批。用户只问分类或候选时只读展示，不推断为修改授权。

## 固定输入与输出

- 批次：`W:\TH1\000盘货单\{批次}\`
- 模板/店铺/价格/类目：`W:\TH1\自动素材\`
- 分类覆盖：`W:\TH1\自动素材\workspace\category_override.json`
- 许可反馈记录：`W:\TH1\自动素材\workspace\category_license_registry.json`
- 变种图映射：`W:\TH1\自动素材\workspace\o_match_{批次}.json`
- 成品：`W:\TH1\自动素材\生成文件\{店铺}-Import-{批次}.xlsx`
- 报告：同目录的 `report_{批次}.json` 和 `variant_image_report_{批次}.json`

需要核对列契约或图片排序时读取 [references/import-schema.md](references/import-schema.md)。执行视觉匹配时必须读取 [references/variant-image-matching.md](references/variant-image-matching.md)。

每次选择/复核分类及接收用户许可反馈时，读取 [references/category-selection.md](references/category-selection.md) 和许可反馈记录，包括已有分类覆盖与名称含“其他”的类目。记录是用户反馈，不是官方全店规则；命中时不得继续套用“其他默认无需许可”的假设。

## 执行流程

### 1. 确认批次并预检

批次号就是用户给定目录的最后一段，包含 `-B` 时必须保留。先运行：

```powershell
python scripts/shopee_import_generator.py <批次号> --dry-run
```

预检任何错误都是停止条件，不得跳过产品继续生成。常见需处理项：

- SKU 不在价格表，或促销价/重量/长/宽/高缺失：请用户保存或修正价格表后重跑。
- 分类未唯一匹配或来源冲突：先按 [references/category-selection.md](references/category-selection.md) 核对同一 ID 的泰文/英文路径、商品详情与实际用途。细分类不确定但父分类明确时，按用户约定选对应父分类下的“其他”；父分类或“其他”路径也无法确定时才给候选确认。不得仅按包含词、最短路径或“其他”两个字猜 ID。
- 模板不是精确 31 列、店铺名非法/重复、缺少店铺主图：修正源文件后重跑。

### 2. 生成并复核中间表

预检通过后运行：

```powershell
python scripts/shopee_import_generator.py <批次号>
```

脚本在临时目录生成全部店铺文件，回读验证后才替换正式文件；失败时报告 `save_failures` 并尝试恢复旧文件。

读取 `report_{批次}.json`：

- `status` 必须是 `generated_o_blank`；
- 各店行数必须一致；
- AA–AC 的包装长、宽、高必须逐项向上取整，写入数值整数；Z 列重量保留原值；
- `errors`/`save_failures` 必须为空；
- 对 `category_selections` 中 `requires_semantic_review=true` 的产品，结合商品详情、用途及同一 ID 的泰文/英文路径复核。发现语义不符时依分类规则处理；首次生成期间修正覆盖 ID 后重跑，已交付文件的单项修改走局部更新。

### 3. 整理 SKU 图并视觉匹配

使用当前任务的 `work/` 目录，不把临时图片写入批次或成品目录：

```powershell
python scripts/prepare_variant_images.py <批次号> --work-dir <当前任务work目录>\variant-images-<批次号>
```

读取 manifest，按产品逐张使用图像查看工具观察颜色、款式、尺寸和图案，与素材“产品规格”C列对照。将可靠结果写入 `o_match_{批次}.json`。

用户说图片已更新时，重新读取链接表并对指定产品运行 `--products <产品编号...> --refresh`，不复用旧图片缓存。尺寸难区分时先对照尺寸图及结构比例；用户明确允许按缩放比例选择时，依其指定范围处理并记录依据。详见视觉匹配参考。

不得为了填满 O 列猜测；无 SKU 图或视觉无法区分的变体保留未匹配，并在最终报告中列出。

### 4. 预检并填充 O 列

```powershell
python scripts/fill_variant_images.py <批次号> --dry-run
python scripts/fill_variant_images.py <批次号>
```

脚本只匹配 `*-Import-{批次}.xlsx`，不会扫描其他批次。如 O 列已有不同 URL，默认停止且不修改任何文件；只有用户明确要覆盖时才使用 `--overwrite`。

### 5. 交付验证

`variant_image_report_{批次}.json` 必须是 `variant_images_filled`。确认：

- 处理文件数等于店铺数，各店的填充数和未匹配数一致；
- 所有已映射 SKU 的 O 列 URL 回读一致；
- 未匹配行均能归因为无 SKU 图或无法可靠识别；
- P 主图及 Q–X 附属图不因 O 列填充而改变。

最终简要报告批次、店铺数、每店行数、分类复核结果、O 列填充/未匹配数和成品位置。局部修改只报告产品、改动、影响文件/行数及保留项，不重复整批分类或脚本日志；无需额外铺开 12 个路径（执行环境如强制要求文件引用，仍按其要求）。全部验证通过才算完成。

## 恢复原则

全流程中断时不需要重复已通过阶段。但恢复前必须读取对应报告并重跑该阶段的 `--dry-run`，确认批次和输入未变。图片局部更新只做目标图片/填图预检，不把生成器预检或重新生成作为前置条件。生成报告的 `generated_o_blank` 是历史生成阶段状态；当前 O 列结果以回读和最新图片报告为准。
