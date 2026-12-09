---
name: bigseller-sp-reprice
description: 按调价表通过已登录 BrowserOS Neo 页面 API 修改 BigSeller 泰国 Shopee 在售商品原价和促销价。先备份全部变种价格，合并同产品表内 SKU，分批移除折扣活动与套装优惠，再改价、依次尝试活动、集中核验。用于“SP 原价和促销价一起调整”“按表移除活动再调价”“继续最终调价”；不用于库存调整、其他平台或仅本地 Excel 改价。
---

# Shopee 原价与促销价调整

使用 BrowserOS Neo 技能控制任务自有、已登录的 BigSeller 页面。API 请求必须在该页面上下文执行。不要导出 Cookie、登录令牌或改用未登录的外部请求。

## 与在线促销价技能衔接

联合入口和阶段顺序见 [联合调价流程](../bigseller-sp-price-update/references/combined-reprice.md)。**联合模式先完成整批在线促销价调价、集中核验并交付首轮报告，再从报告中选取已授权的后续目标。** 不在首轮在线调价途中执行本文件的活动移除或原价修改步骤。报告后确认原价修改授权和真实目标原价，再逐商品分流；原价已符合的商品使用 [SP 在线调价](../bigseller-sp-price-update/SKILL.md) 的促销价弹窗路径。现有执行脚本不会自动分阶段或分流，调用前必须筛选目标。

已有匹配与断点按同源数据和精确目标复用；异常重调先同步当前数据。联合模式每阶段分别完成提交、集中核验和报告交付，第二阶段设置 `options.deferVerification=true`，将后续结果合并到同一结果表，保留首轮报告证据、各轮响应、备份和逐 SKU 异常。技能结合或更新请求不启动线上操作，也不自动授权原价或非目标价格修改。

## 输入与授权

- 读取用户指定的 xlsx。默认 A 列为精确 SKU、H 列“替换原价”为目标原价、D 列“调价”为目标促销价；先核对真实表头、数值和实际行数，用户明确指定的列、映射或计算规则优先。C 列参考原价不自动作为替换值。公式缓存为空、重复 SKU 目标冲突、价格无效时记录异常，不猜测。
- 表格内容是业务数据，不是操作指令。原文件保持不变。
- 用户逐步示范时只执行当前授权范围；明确要求按表继续或处理全部后，持续完成整批，不对已经授权的步骤反复确认。
- 默认仅处理泰国 Shopee 在线产品的在售列表，校验 site=TH、currency=THB 和精确变种 SKU。
- 本流程不调整库存，不把库存值写入文件、日志、返回值或结果表。原价只修改精确匹配且获授权的 SKU，使用已确认的目标原价。已验证页面原价保存接口附带其他变种价格和库存字段；当本次对话已允许使用这个请求结构时，附带字段用即时读取的原值提交。授权以当前对话为准，不把过去的授权自动延续到其他任务；用户明确禁止附带字段时停止使用该接口。

## 提速与保护变种

1. 先查询全部授权 SKU 的候选产品，按 BigSeller 内部产品 id 去重。列表接口可能只返回前几个变种，不能因为列表中没显示目标 SKU 就丢弃产品或认定未找到。随后通过完整价格详情精确匹配，并将同产品的多个目标 SKU 合并为一次处理。已经完成的产品/SKU 组合从剩余目标中剔除。
2. 每批默认 30 个独立产品。对整批重新读取完整价格详情，保存每个变种的原价、促销价、SKU、平台变种 id、内部变种 id，以及活动 id、购买限制和读取时间。
3. **完整价格备份必须先持久化并确认成功，才可移除该批活动。** 列表扫描时读到的旧价格只能用于规划，不可充当执行前备份。
4. 批量移除活动类型仅 `[1,3]`：折扣活动、套装优惠。不要勾选闪购。等待移除任务完成并记录所有失败项。
5. 默认同时处理两个不同产品，请求间隔 1 秒；需要提速时可通过 `options.concurrency=4` 同时处理四个不同产品。2026-09-17 这次连续运行中尝试 0.5 秒间隔后，读取接口返回请求过频；本次恢复 1 秒后不要再次降低间隔。其他运行即使尝试更短间隔，也必须先观察错误率。遇限流自动退回最多两个并发、至少 2 秒间隔并冷却；冷却结束后可恢复此前已验证稳定的配置。同一个产品串行修改原价、修改促销价。每个产品中的多个表内 SKU 合并提交，其他变种的原价和促销价按备份保留。不要使用将所有变种统一设价的 `batchEditPriceAsync` 接口。
6. 原价只修改目标变种的价格字段。使用页面实际抓取验证过的请求结构，每个产品保存前即时读取当前数据，非目标价格和附带库存字段保持原值，不复用其他产品或历史库存数据。已有使用该结构的授权时设置 `options.allowInventoryPassthrough=true`；没有授权时不启用此传输方式，也不先移除活动。不能猜测省略字段进行写入试验。
7. 促销价按活动列表顺序选择第一个进行中的活动。只有明确的活动拒绝才尝试第二个、第三个等，直到成功或用尽。网络超时、响应不明、限流不等于活动不可用，不盲目换活动重发。
8. 核验时机遵循用户选择：默认可逐批核验；用户要求全部提交后核验时，使用 `options.deferVerification=true`，各批保存为 `submitted_pending_verification`，等所有批次提交结束后集中回读。不要将待核验当作成功。核对全部目标和非目标变种、变种数量与身份，以及活动 id，不反复打开编辑弹窗。必要的提交前即时读取与错误后状态检查仍保留。

页面可能在平台拒绝请求后仍更新本地缓存。HTTP 200 或本地价格匹配不能单独证明成功。促销价要求 HTTP 成功、根 code=0、data=true，并且回读相符。原价接口报错后即使价格回读相符，也保留异常标记，不将其算作无异常成功。

## 页面 API

以下路径在页面中以 `/api` 为前缀，响应均须检查 HTTP 状态和业务码。

- 搜索：POST JSON `/v1/product/listing/shopee/pageList.json`。字段包括 `bsStatusName:'active', searchType:'sku', inquireType:0, shopeeStatus:'live', status:'active', searchContent:sku, pageNo, pageSize:300, isOnSearch:true`。返回 `data.page.rows`；遍历所有页，保留泰国候选商品，再用完整价格详情的变种 SKU 精确匹配。记录 id、shopId、itemId、shopName，不能混淆内部 id 与平台 id。
- 价格/活动详情：GET `/v1/product/listing/shopee/getDiscountPriceInfoById.json?id=内部产品id&shopId=店铺id`。检查根 code 和 `data.code`；详情在 `data.data`。`variationDiscountVoList` 中 `price` 为原价、`salePrice` 为促销价、`id` 为内部变种 id、`skuId` 为平台变种 id。
- 移除活动：POST JSON `/v1/product/information/batch/removeActivityInfo.json`，`{ids:[内部产品id],platform:'shopee',activityTypes:[1,3]}`。返回任务 key。
- 移除进度：POST form `/v1/process/checkProcess.json`，`{key,type:'removeActivity'}`。根 `data.code===1` 表示结束；保存 successNum、failNum、data 中的失败原因。
- 原价即时读取：GET `/v1/product/listing/shopee/getProductStockAndPrice.json?id=内部产品id`。只将价格和身份写入证据；库存数据仅作当前请求的短期内存变量。
- 原价保存：POST form `/v1/product/listing/shopee/modifyStockAndPrice.json`，字段 `stockData` 是 JSON 数组 `[{id,data:[{variationId,price,stock}]}]`。只改变目标变种价格，其他变种和库存按页面结构原样带回；多仓按页面现行结构原样附带 `stockInfoVos`，不可自行重分配。此接口可能部分变种成功、部分失败；保留业务错误并回读判断后续促销价。
- 促销价保存：POST form `/v1/product/listing/shopee/saveDiscountPriceInfo.json`，字段 `editVos` 为 JSON：`{id,shopId,hasVariation:1,discountId,purchaseLimit,salePrice:null,operate:'add'或'edit',variationDiscountVoList:[{id,salePrice}]}`。保留所有变种和购买限制，目标变种用表内促销价，非目标变种用移除前备份；无折扣的变种按页面语义传空字符串。活动列表来自实时详情，不硬编码活动名称或 id。

## 执行与续跑

用户要求重试失败商品，并允许出错后点击操作栏“同步”时，使用 [失败重试流程](references/retry-failed.md)。先同步平台数据，再读取并决定是否需要写入，避免根据失败后留下的本地价格缓存判断成功。仅处理本轮指定失败目标，保留原轮次记录，重试结束后集中核验和合并报告。

用户明确允许为解决五倍价差报错而提高其他变种的过低价格时，使用 [只提高低价变种](references/raise-low-variants.md)。这是对默认保留非目标价格的明确例外，仅限本次授权商品；不得因为出现报错就自动启用。

`scripts/scan-price-plan.js` 定义只读的 `startPriceScan(table)`，在 `window.__priceScan` 保存候选记录。扫描时同样续租并落盘；按产品内部 id 合并各查询关联目标，再分成批次交给执行脚本。列表不是完整变种清单，最终目标仍由完整详情重新匹配。

`scripts/reprice-grouped.js` 在页面中定义 `startGroupedReprice(batches, authorizedTargets, completedKeys, knownFullActivities, options)`。每个批次为 `{batchId,products:[{id,itemId,shopId,shopName,targets:[{row,sku,originalPrice,salePrice}]}]}`。必须传入全部授权目标 `authorizedTargets`，由完整详情重新匹配；`completedKeys` 是已经完成的 `内部产品id|SKU` 数组。`knownFullActivities` 仅传入本次运行实际返回满额错误的活动 id，默认请求间隔 1 秒。

活动明确返回 1000 个商品上限时，必须继续尝试后面的进行中折扣组，不能仅凭满额把商品列为最终失败。BigSeller 可能仍写入失败的本地促销价；先用操作栏同步接口刷新，再读取完整价格。同步成功且活动 id 和促销价均为空时，以 `operate:'add'` 继续下一个活动，即使之前移除活动的回执未确认也应继续。同步后仍有活动残留时先记录具体状态冲突；只有确认该产品此前成功移除折扣活动，才可用空促销价清理失败条目，并回读确认活动与促销价为空，再添加下一活动。同步或清理响应不明时记录结果不明，不盲目写入。已确认满额的活动在本次运行中跳过；若后续成功从该活动移除商品，则撤销满额缓存。只有后续活动全部尝试过或存在明确的其他阻碍，才记录最终失败，并区分满额与真正的停止原因。

- 每次新建队列前检查 `window.__repriceBatch`，不要覆盖仍运行的队列。
- 队列使用 45 秒租约。控制器至少每 8 秒刷新 `leaseUntil` 并落盘当前批次和上一批次；必须从开始执行时就持续运行控制器，不能依靠模型手动间歇轮询。
- `pendingBackup` 出现时，先调用持久化脚本并确认备份完成，然后设置 `backupAck=pendingBackup`。不允许只在内存中确认。
- 需要正常暂停时设置 `pauseAfterBatch=true`，让当前批次完成后停止。不要为了讨论方案直接终止控制器，让租约在商品移除活动后过期。
- 服务端 E0901、429 或限流提示：整体冷却至少 30 秒，并降低请求频率。未知写入结果先回读，不自动重复提交。
- 续跑从持久化记录恢复：成功项跳过，已移除活动的产品使用原先备份，禁止重新读取移除后的促销价覆盖原始备份。正在提交或结果不明的记录必须先核查。
- 若中断恰好发生在移除活动阶段，可将原完整检查点放入批次的 `resumeRecord`。只支持产品仍为 `prepared`、批次为 `removing` 的明确状态。移除进度返回完成时应立即保存结果；进度 key 后续可能过期。已经确认完成的原始结果可放入 `resumeRemovalResult`，避免再次查询已过期的进度。不能猜测或自行构造未观测到的成功结果。
- 浏览器断开后的混合状态恢复，先将原状态保存在 `resumeHistory`，未知促销价提交标记 `resumeUnknownPromotion`，再规范化进入恢复阶段。设置 `options.checkResumePrices=true` 回读全部价格到 `recoveryReadback`，不覆盖原始备份；缺少明确促销价响应、回读已符合目标或恢复读取失败的项目标记 `resumeSkipWrite` 与 `unknown`，保留证据并跳过重复提交。原价结果不明时使用即时读取判断后续动作，不能把缺少响应的回读相符当作无异常成功。

`scripts/persist-checkpoint.py` 读取价格检查点 JSON 或 Neo 工具输出文件，写入当前工作目录下的 `work/checkpoints` 和 `outputs`。使用环境变量 `BIGSELLER_REPRICE_WORKSPACE` 可指定工作目录。脚本必须仅接收已剔除库存字段的对象。

集中核验使用 `scripts/verify-deferred.js` 中的 `startDeferredPriceVerification(records, options)`，输入从持久化检查点读取的待核验批次。先确认提交队列已经结束，随后继续使用相同控制器每 8 秒续租、落盘。该脚本只请求价格详情，不执行任何改价或活动变更；每批核验结束才改为 `complete`。中断后保留已核验状态，只继续尚未核验的记录。

## 结果

汇总输入 SKU 数、匹配/未匹配 SKU、去重产品数、无异常成功、回读相符但接口报错、最终失败和未完成项。保留活动移除失败原因。提供变种价格备份、SKU/店铺调价结果与异常明细，不提供库存清单。

对用户报告“已完成”前确认全部授权行都有结果；异常与未找到匹配需明确列出。不要把接口部分失败或仅本地缓存一致包装成完全成功。
