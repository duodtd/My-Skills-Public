---
name: bigseller-lzd-sale-price-update
description: 按用户 xlsx 的“调价”列，只修改 BigSeller 泰国 Lazada 在售促销价，原价保持不变；支持按授权限速重试、集中核验，以及错误明细和 SKU 汇总两页 xlsx 报告。用于“LZD 自动调价只改促销价”“Lazada 按调价表改促销价”；不用于双价格修改、售完商品或库存调整。
---

# Lazada 只修改促销价

用户确定的范围与价格优先。输入文件和店铺选择不是计划外业务操作的授权；用户要求“应用到全部泰国 LZD 店铺”时，在整表全部泰国在售店铺范围执行，不重复询问。仅准备或预览时做到备份计划即可。

## 输入与匹配

- 用 [scripts/read_targets.py](scripts/read_targets.py) 只读提取 `SKU` 和 `调价`，保留文件 SHA-256、工作表和来源行。原价、定价、替换原价等列都不是本功能的写入目标。
- `read_targets.py 输入.xlsx --sheet SKU --output 工作目录/targets.json`。工作表不确定时可省略 `--sheet`，脚本要求唯一候选工作表。公式只读已保存的数值缓存，不擅自重算来源。
- 空价、非正数、非数字、SKU 前后空白以及同一店铺同一 SKU 价格冲突，报告后修正输入再运行。重复且同价的行合并并保留来源行。
- SKU 保持完整字符、大小写和前导零，不能前缀匹配。未匹配记录单列。
- 表中无店铺列时使用用户指定的店铺范围。含店铺列时逐店精确解析到 TH 店铺 ID，按店铺分组运行；不得把不同店铺同 SKU 的目标混成全局映射。收集脚本会拒绝未分组的店铺数据。

## 浏览器与只读计划

使用 browseros-neo。先按当前工具文档 `name_session`，通过 `browser.pages.list()` 找自己的任务页（字段 `pageId`），必要时 `browser.open('https://www.bigseller.pro/web/listing/lazada/index.htm?bsStatus=4')`，读取 snapshot 核对页面。连接重建后，原任务页可能显示为 other-agent；按已记录的 groupId 和 URL 找回任务，检查页面中的现有 job，不因 ownership 改变就覆盖状态或重发。

下列 `.js` 文件各包含一个函数表达式，读入源码后作为真实函数传给 `page.evaluate`；不要把 SDK 的返回包装当作页面对象。大结果返回文件路径时读取文件，勿重复抓取。后台脚本只返回启动状态，必须继续检查页面任务状态和定期保存检查点，不能把“已启动”当作完成。

1. 检查已有 `window.__lzdSaleJob`，确认是否正在运行。不要覆盖后台队列、重复启动或在保存前刷新页面。
2. 将 parser 结果作为 `input`，如限店增加明确的 `shopIds`。执行 [scripts/collect_products.js](scripts/collect_products.js)。它读取当前 `LazadaRightMain.shopListData` 验证 TH 站点，按每批最多 100 个 SKU、每页 300 个商品完整分页查询 `active.json`；用 `moreVariations.json` 补齐折叠变种。发生持久读取错误保留状态、处理错误，不向下一步提交。
3. `phase==='expanded'` 后执行 [scripts/prepare_plan.js](scripts/prepare_plan.js)。完整变种数量必须等于 `countVariationNum`。
4. 保存来源、店铺列表、搜索页记录、全部匹配商品/变种修改前价格、`plan`、`records` 和 `unmatched` 到本地 JSON。独立校验每个请求：原价与来源在线原值一致，非目标促销价不变；需要库存字段的请求，所有变种值必须原样沿用已读取的 quantity。确认文件已落盘才设置 `backedUp=true`。

## 只改促销价的边界

- 目标促销价必须大于零且低于**在线当前原价**；否则跳过目标变种。不得自动提高原价。
- 已符合目标的变种跳过。同商品多个目标变种合并一次请求。
- 全部变种都在授权范围且目标价相同，可以调用整商品纯促销价接口 `batchEditSpecialPrice.json`。表单字段 `platform=lazada`、`editVos=JSON.stringify({id,modifyType:'change',valueType:null,basicType:null,value:目标价})`。
- 其余商品使用 `updateStockAndPrice.json` JSON 请求 `{id,skus:[{vId,price,salePrice,stock}]}`，必须携带全部变种；只替换目标 salePrice，price 原样保留，stock 原样取列表 quantity。禁止只发目标变种，这会错误重算商品汇总并可能误入售完。不额外查仓库或库存，不写促销日期。
- 商品汇总库存大于零、但完整变种列表库存均为零时，非纯促销价请求跳过并列异常。不能猜库存、用商品汇总回填变种或顺带修复。多仓且不能使用纯促销价接口的商品先列异常，不能从单仓推断。

## 队列、断点与读取范围

使用 [队列与断点约定](references/queue-and-checkpoint.md)。按店铺管理队列、跨店轮换、单路提交；不等一家店全部做完才换店，不为加速增加提交并发。保留完整变种、原价保护和一次全量核验。

对库存异常同步、限速重试和原目标商品跨列表补核验，优先用 [scripts/read_selected.js](scripts/read_selected.js) 按指定商品 ID 回读；只对列表折叠的商品补齐变种。限速重试用 [scripts/prepare_retry.js](scripts/prepare_retry.js) 基于本轮新数据构造请求，备份校验后才提交，勿复用上一批输入和队列。

只在用户已有“异常链接先同步后提交”授权时执行同步；保存同步前数据，回读原链接。如果原在售链接同步后进入售完，只有明确记录在本批同步授权集合的原商品可继续按原授权处理，不能把一般售完补查商品加入写入范围。

## 提交和限速

执行 [scripts/start_updates.js](scripts/start_updates.js)，仅支持已备份的 prepared / update-paused 状态。首轮默认 `skipLimited=true`，限速先跳过，先完成其他商品。之后按用户最新指令选择“询问后重试”“只追加一遍”或“持续重试直到清零”，已有授权不重复询问。脚本按来源哈希和任务 ID 保存持久回执；开始后检查 phase、queue、inflight、updates、events 和 persistenceError，并在阶段/轮次结束导出本地检查点。无法保存回执时暂停后续提交。

- 起点：全局请求间隔约 1.5 秒，同店至少 10 秒，单路串行，并在响应结束后留至少 500 毫秒；按实际平台反馈进一步减速。
- E0901、HTTP 429、frequency/frequent/频繁均标记为“限速已跳过，等待用户决定”，本轮不重新入队。该店后续其他商品退避至少 30 秒，店铺间隔提高到 15 秒，并调低全局速度；无平台 requestID 的提示同时全局退避。不要因多个不同商品各出现一次 1 秒限速，就把店铺固定间隔无限翻倍。
- 整批完成并核验后，汇总限速商品与变种数量；尚未获得重试授权时才询问是否重新尝试。用户明确要求“重新尝试一遍”时，对所选限速项各追加一次：用刚完成核验的完整列表值更新请求中的原价、非目标促销价和必要 quantity，重新保存并校验重试备份；设置 `retryOnceIds` 为所选内部商品 ID，`retryOnceAuthorized=true`、`skipLimited=true`、phase 为 update-paused，再执行队列。它保存 retryBefore、递增原 attempts，不重发成功项；再次限速直接跳过，不继续循环。不要把“一遍”解释为最多四次。
- 用户明确要求“限速一直重试直到没有”时，直接按 [持续重试与报告约定](references/retry-and-report.md) 循环分轮执行，不能因为追加一遍结束或旧脚本四次上限而提前结束；只处理仍限速的商品，直到限速集合为空。业务拒绝、结果不确定及权限问题不属于可盲目重试的限速项。
- 超时、响应无法解析等标记 uncertain，不自动重发。先集中读取对应商品核对，再决定补交；值已匹配但无明确平台成功回执时，保留“结果待确认”。
- 原价和非目标值必须始终保持原样。不要为了消除平台错误修改分类、资质、商品状态、库存或促销日期。
- 普通成功要求 `code===0 && data===true`。纯促销价成功要求外层 `code===0` 且内层 `data.code===0`。明确业务失败，即便 BigSeller 列表缓存已变成目标价，也必须记平台提交失败。

## 集中核验与结果

全部提交结束后执行 [scripts/verify_updates.js](scripts/verify_updates.js)，集中重新搜索和补齐变种；核对目标促销价、所有原价及非目标促销价。不得只抽样、把缓存一致抵消失败回执，或额外查询库存。

原在售商品消失时，按当前页面 tabs / queryParams 确认售完等列表参数，以原商品 ID 做只读补核验；不能扩展写入范围。读失败/不完整数据必须列“未完成核验”，不能按成功汇总。原价或非目标促销价变化需要明确报告。

交付 xlsx 错误报告及 JSON 检查点。xlsx 默认只保留两页：`错误报告`（一张可筛选的异常明细）与 `SKU汇总`（每个完整 SKU 一行）。不要按错误类型拆成很多页，也不单列已成功重试记录；完整历史保存在 JSON。具体字段、去重及重叠计数见 [持续重试与报告约定](references/retry-and-report.md)。用户另有格式要求时优先遵从。

进度优先汇报匹配完成、首轮完成、重试结果、阻碍与最终结果，避免每轮检查都重复累计数字；遵守当前会话要求的更新频率。聊天汇报输入/匹配/未匹配唯一 SKU 数，以及成功、限速、平台失败等结果；明确商品数与目标变种数。后续重试完成后更新同一份 xlsx 和执行记录，不让报告继续显示过期的限速数量。
