# TK 批量执行与恢复

## 本地输入

每批使用独立 `work/` 目录。只读提取调价表，创建 `records.json`：

```json
{
  "source": "当前源表绝对路径",
  "source_sha256": "实际文件摘要",
  "scope": {"all_shops": true},
  "records": [{"source_row": 2, "SKU": "完整SKU", "调价": 39}],
  "excluded": [{"source_row": 3, "SKU": "低价SKU", "调价": 29, "reason": "目标调价低于30"}]
}
```

使用当前用户已授权店铺范围：全部店铺才写 `all_shops:true`，指定店铺则用 `scope:{"shop_ids":[实际店铺编号]}`。`records` 只包含唯一有效 SKU 和不低于30的目标价格。批次不能复用别的源表摘要。

## 连接与命令

脚本目录为本技能 `scripts/`。Python/Node 使用 `load_workspace_dependencies` 返回的路径。

`neo_mcp.py` 是 Neo MCP 桥接，读取 Codex 配置中 `mcp_servers.browseros-neo.url`，全部网页请求仍通过 Neo `run` / `page.evaluate` 执行。每次调用用 `browser.pages.list()` 确认页面仍属于当前任务，再取 `browser.page(pageId)`；单次 run 不超过30秒。调用时设置 `BIGSELLER_PRICING_WORK_DIR` 为当前批次目录。

先 `tools/list` 获取工具 schema，调用 `name_session`，再通过 `run` 打开自己的 TK 在线页。保留返回的页面编号；会话元数据保存在批次目录。不要复用关闭了的页号。

将下列占位符换成实际路径与页号后执行：

```text
<python> <scripts>/pricing_all.py search --work-dir <batch> --page <page> --resume
<python> <scripts>/pricing_all.py full --work-dir <batch> --page <page> --resume
```

搜索与提交按顺序执行，不能同时运行两个修改同一状态文件的驱动。搜索完成后复用结果，不重复全表搜索。`full` 先完成逐商品读取与提交，再集中回读明确成功的商品。

搜索同时保留完整列表变种价格。`full` 先检查完整变种数与全部授权目标价：确已一致的商品直接归入 equal，并保存列表响应证据。其余商品按编辑详情读取、提交，不使用搜索时的库存写入。

读取和提交分别排队：正常读取间隔约250毫秒，提交间隔初始约1秒，恢复时继承页面已有的提交降速设置。最多4个不同商品并发，限流状态下最多2个。限流跳过当前记录、共同冷却约30秒；受限队列逐级延长间隔，提交至少2秒，后续按1.5倍增加，上限6秒。恢复队列保留页面中的降速状态。已一致、已完成核验和异常记录不重复提交。

用户明确指定不降速时，在当次批次目录设置 `execution-options.json`，例如 `{"fixed_submit_interval_ms":1000,"rate_limit_policy":"skip_without_backoff"}`。驱动仅在该显式配置存在时使用固定提交间隔、2个商品并发、限流跳过且不自动冷却；登录失效、连续传输故障与不确定写入的保护仍生效。不要替其他未授权批次默认添加这一配置。

分离读写等待和合并最终核验已通过离线测试，并于2026-09-16完成线上整批验证。提速不能保证平台接受全部请求；报告区分明确成功且回读一致、平台拒绝、读取失败。用户要求固定间隔时，按当前批次显式配置执行。

Neo MCP 桥接的每次 JSON-RPC 请求使用唯一 ID，避免驱动与并行只读检查复用请求编号造成响应等待异常。

最终核验使用已验证的 `pageList.json` 完整 SKU 查询，同一 SKU 查询可覆盖多个店铺商品，查询只在全部提交结束后发起，包含所有分页并检查返回数量。只有商品身份、币种、在售状态、完整变种数均通过校验时才使用列表数据；数据不完整或查询失败则回退最新编辑详情。核验仍要求原提交明确成功、全部目标价格吻合、其他原有变种价格未改变；保存实际读取时间与核验来源。缓存仅在当次最终核验队列内共享，不复用提交前搜索结果。

## 搜索覆盖检查

- `variations` 可能只含部分变种。用 `countVariationNum` 判断完整性；只过滤当前显示的 SKU 会漏掉整条商品链接。
- 搜索脚本保存授权店铺内的待补查商品。对列表未显示目标且变种不完整的候选，逐商品调用 `getVarStockPrice`，核对内部商品ID、店铺、平台itemId、在售状态、TH及THB，再按完整SKU匹配。一次工具调用仅补查一个商品，避免大量详情读取超过30秒。
- 同一批搜索可按商品身份复用完整详情匹配证据。该缓存仅用于发现SKU；实际提交仍读取最新详情，不能用搜索库存写入。
- 补查进度写入断点。详情返回失败、超时或身份不符，保留未解决候选并记查询失败；没有完成完整候选检查，不能记无在售。新队列不能在待补查状态下开始修改。
- 对旧脚本结果，优先审查 `totalAllShops > total` 且存在不完整列表的搜索；只补查受影响记录。合并实际匹配和 `targets` 后更新 SKU 的无在售分类；已经处理过的商品不要重发。

## 售完补查

1. 从当前批次 `all-pricing-state.json` 的 `searches` 选择已完成分页及必要变种补查、状态为 `no_active` 的 SKU，回到本批 `records` 取对应记录。沿用 `source_sha256` 和 `scope`；不包含低于30、无效目标或 `search_failed` / `search_incomplete`，也不因部分店铺没匹配而扩大到所有 SKU。
2. 在任务所属 TK 页面确认「售完」标签，按 [售完列表查询](api-and-state.md#售完列表查询) 构造独立只读请求。当前 `pricing_all.py search/full` 是在售流程，售完补查单独运行；不要改写在售搜索的默认参数或将售完结果传给 `full`。
3. 每页查询带 `soldOut:1`，完成全部分页，核对总数并按授权店铺过滤。按完整 `sellerSku` 相等匹配；未显示目标且变种不完整的候选，按商品身份去重后读取 `getVarStockPrice` 补查，保留原售完列表的匹配范围证据。
4. 将结果保存到本批独立的 `soldout-match/soldout-results.json`，保留源表摘要、店铺范围、查询时间、SKU、目标价、商品ID、店铺和匹配证据。区分“售完匹配到”“售完未匹配”“查询未完成”；查询失败不能当作零匹配，不覆盖原在售查询或提交证据。
5. 这一步只匹配，不提交价格、改库存、同步或上下架。发现售完商品时，只有当前授权明确包含售完调价才进入另行核对后的修改流程；普通在售调价或只读匹配不能自动授权售完修改。

## 暂停与恢复

`all-pricing-state.json` 持久化搜索、商品状态、提交前参数、明确响应及核验结果。启动前先保存队列 ID，浏览器队列 `window.__codexPricingQueueV2` 用同 ID 保存增量事件。驱动每约10秒续租与保存，每约60秒打印进度。

暂停命令：

```text
<python> <scripts>/pricing_all.py stop --work-dir <batch> --page <page>
```

45秒租约到期阻止新请求；已发出的请求可能完成。通信失联、授权失效或连续传输故障时停止新增操作，保留断点。

恢复时先按已保存的队列 ID 停止旧队列、等待 done、取回 `events.slice(cursor)` 并通过 `apply_events` 合并。提交已开始但无明确结果的记录保留为未知、不得重发。只恢复证据证明未处理的商品，不删除状态或重建队列来绕过恢复要求。

## 离线验证

```text
<node> <scripts>/test_tk_pricing.cjs
<node> <scripts>/test_search_coverage.cjs
<python> <scripts>/test_pricing_driver.py
```

检查目标合并、30边界、保留库存和其他变种价格、身份与重复SKU、多仓跳过、分页精确匹配、隐藏变种与部分店铺匹配、详情失败不判无在售、失败不重试、租约、回读以及断点选择。测试均为离线模拟，不提交线上价格。
