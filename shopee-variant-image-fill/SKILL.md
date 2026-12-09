---
name: shopee-variant-image-fill
description: 兼容旧的 Shopee “填充变种图/识图填充O列/SKU图匹配”调用；该能力已合并到 shopee-piliang-shangjia 全流程，本技能仅用于将旧请求路由到合并后的批量生成、识图、填O列和验证流程。
metadata:
  version: 2.1.0
---

# ⭐ [Shopee] 变种图片填充（兼容入口）

变种图功能已合并到 `shopee-piliang-shangjia`。不再执行旧的“扫描生成目录中所有 `*-Import.xlsx`”流程，也不使用历史硬编码 `o_match.json` 路径。

读取并完整执行 `../shopee-piliang-shangjia/SKILL.md`。用户未给批次号时，不得扫描多批次猜测，必须请用户指定批次。

如指定批次已有经验证的 `report_{批次}.json` 且状态为 `generated_o_blank`，可在重跑生成阶段 `--dry-run` 确认输入未变后，从 SKU 图整理阶段恢复；这是全流程的恢复点，不是独立第二模式。

如用户更新已交付批次中的某个产品图片或补图，转到主技能的 `references/targeted-updates.md`，仅局部更新。不得重新生成整批或清空已有 O 列；用户说图片已更新时按主技能的 `--products ... --refresh` 刷新缓存后再识图。

`scripts/fill_variant_images.py` 仅是兼容包装，会转调合并后的正式脚本。
