---
name: bigseller-sp-scheduled-publish
description: BigSeller 泰国 Shopee 草稿定时发布的兼容入口，统一使用 bigseller-shopee-batch 的只定时发布模式。用于“SP 草稿箱定时发布”“各店铺定时发布”“按示范安排剩余店铺”；不用于立即发布、其他平台或顺带重配商品。
---

# ⭐ [BigSeller] SP 定时发布（兼容入口）

定时发布已合并到 `bigseller-shopee-batch`，旧名称继续可用，不在此维护第二套操作步骤。

1. 完整读取 [主技能](../bigseller-shopee-batch/SKILL.md)，采用“只定时发布”模式。用户同时明确要求配置才采用“配置并定时发布”；不能因路由到主技能而重跑品牌、物流或属性写入。
2. 完整读取 [定时发布流程](../bigseller-shopee-batch/references/scheduled-publish.md)，沿用其中的 Neo 页面操作、授权、范围、整批门槛与续跑规则。
3. 默认逐店安排 THA (Bangkok)、“此刻”、每 3 分钟一个产品；本次用户参数优先。正常以最终结果弹窗统计任务提交成功/失败，不回读每个产品的发布时间，不把提交成功称作实际上架成功。

仅询问、检查或更新此技能不提交任务。保留已有成功记录，未知提交先核实，不因技能合并重新发布。
