# BigSeller 页面库存 API

在 BrowserOS neo 当前已登录的 `https://www.bigseller.pro` 任务页面里，通过 `browser.evaluate(page, {func: "async () => {...}"})` 执行同源 `fetch`。不导出Cookie，不把认证信息写入文件。以下接口和字段来自2026-09-08真实页面请求与API回读。

## 请求与结果判定

```js
async function request(path, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(path, {
      credentials: 'same-origin', cache: 'no-store',
      ...options, signal: controller.signal
    });
    const result = await response.json();
    if (!response.ok || result.code !== 0) {
      throw new Error(JSON.stringify({http: response.status, code: result.code, msg: result.msg}));
    }
    return result.data;
  } finally {
    clearTimeout(timer);
  }
}
```

HTTP 200不等于业务成功，必须检查JSON `code===0`。超时、中断、登录页或非JSON响应为结果未知/失败，不归为无数据。写请求超时后先查询详情及列表确定是否落地，再决定重试或回退页面，不盲目重复提交。

## 1. 在线产品查询

`POST /api/v1/product/listing/shopee/pageList.json`

Content-Type：`application/json`。实际页面搜索请求模板：

```js
const query = {
  bsStatusName: 'active', orderBy: 'create_time', desc: true,
  timeType: 'create_time', startDateStr: '', endDateStr: '',
  searchType: 'sku', inquireType: 0, shopeeStatus: 'live', status: 'active',
  pageNo: 1, pageSize: 300, searchContent: sku, isOnSearch: true
};
const result = await request('/api/v1/product/listing/shopee/pageList.json', {
  method: 'POST', headers: {'Content-Type': 'application/json'},
  body: JSON.stringify(query)
});
```

- 分页对象为 `result.page`，包含 `rows`、`totalPage`、`totalSize`。完整遍历页数并按内部产品ID去重；查询成功且总数0才可判定无数据。
- 上述模板是全部店铺。在用户限定店铺时，对结果按已核实的 `shopId` 精确限定，不猜测服务器的筛选参数。
- 每个产品 `p`：`p.id` 是 **BigSeller内部产品ID**；`p.itemId` 是平台Item ID；`p.shopId`、`p.shopName`标识店铺。
- 变种 `v`：`v.variationSku`是完整SKU；`v.id`是内部变种ID；`v.variationId`是平台SKU ID；`v.stock`是该变种在线库存。
- `p.stock`是产品层库存，不能替代变种库存。对每条产品在 `p.variations` 中使用 `v.variationSku === sku` 精确匹配。
- 页面最初加载还可能请求 `active.json`；已经验证的搜索接口是 `pageList.json`。

- 无数据扩搜最多一次：原SKU的请求成功且 `totalSize===0` 后，用 `sku.slice(0, sku.lastIndexOf('-'))` 作为第二次 `searchContent`（索引必须大于0）。仍使用 `searchType:'sku'`，不得继续去掉第二段，不因接口错误扩搜。扩搜结果是候选，必须保留原SKU并读取完整在线变种和包装规格；不能把不同包装数量的SKU直接写成同一仓库数量。

- 扩搜命中后，以 `actualSku===searchTerm || actualSku.startsWith(searchTerm+'-')` 筛选候选完整变种SKU，去重后分别使用 `searchContent:actualSku` 查询库存清单，并按 `r.sku===actualSku` 精确匹配。在线核对同样改用实际完整SKU。2026-09-08 示例 `S-5-12-055-2411#-5PCS` 在TH仓为组合SKU，接口直接返回 `available=70`，12家在线库存也均70；使用该实际字段，不按原1PC库存自行除以5。

### 复用已验证的SKU对应关系

读取 `../assets/sku-mappings.json`。仅缓存原SKU、缩短搜索词、实际完整SKU和验证时间；库存目标、价格、产品ID及变种ID必须取本次页面/API数据。缓存用于省掉已验证关系的原SKU无数据查询和缩短搜索，不能免除实际SKU在线查询或当批仓库查询。缓存不绑定已确认的账户ID，因此切换账户或不能确认范围一致时绕过缓存。实际SKU必须在当前在线结果和指定仓库精确匹配；任何候选失效时对该原SKU重新执行完整查询及最多一次缩短，不递归缩短缓存SKU。查询错误不等于缓存失效或无数据。重新发现的映射仅在在线与仓库均核实后更新；用户要求重新匹配时忽略缓存，重新发现完整候选集合。

本批用实际SKU作去重键，多个原SKU指向同一实际SKU时复用当批仓库结果和在线处理进度，保留所有源行关系；不能跨批复用库存数值。

## 2. 库存清单查询

`POST /api/v1/inventory/pageList.json`

Content-Type：`application/x-www-form-urlencoded`，使用 `URLSearchParams`编码，不能直接拼接包含 `#`、`+`、`&` 等字符的SKU。

```js
const inventoryQuery = new URLSearchParams({
  pageNo: '1', pageSize: '50', searchType: 'skuName', searchContent: sku,
  inquireType: '0', stockStatus: '', isGroup: '', orderBy: '', desc: '',
  fullCid: '', queryDistribution: '1', saleState: '', zoneId: '',
  openFlag: 'false', hideZeroInventorySku: '0', warehouseIds: String(warehouseId)
});
const inventory = await request('/api/v1/inventory/pageList.json', {
  method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
  body: inventoryQuery.toString()
});
```

- UI显示的「SKU编号」对应实际参数 `searchType=skuName`，不要凭字面改成未验证的参数值。
- 分页在 `inventory.page`。最终按 `r.sku === sku`、`r.warehouseId`及`r.warehouseName`匹配；存在重复歧义或缺失时暂停该SKU写入。
- 本次现场 TH 仓 ID 为 `10001`；后续运行需核实当前仓库名称/ID，不把此值当作所有账户的通用常量。
- **`r.available` = 整仓可用**，已由实际页面列配置 `field=available, title=整仓可用`确认。
- `r.onhand` = 现有库存；`r.allocated` = 订单已锁；`r.promoReservedStock` = 活动预留；`r.onTheWay` = 在途中。
- 不使用恰好相等的 `common`、`newAvailable`、货位明细值或合计值来替代 `available`。目标必须是有限、非负、安全整数；不合法则报告，禁止自动取整或变为0。

## 3. 保存前读取产品库存详情

`GET /api/v1/product/listing/shopee/getProductStockAndPrice.json?id=<内部产品ID>`

响应 `data`：`id`、`hasVariation`、`multiLocation`、`data`变种数组。

**详情接口命名与列表接口不同：**

|含义|在线列表|库存详情|
|---|---|---|
|内部变种ID|`v.id`|`v.variationId`|
|平台SKU ID|`v.variationId`|`v.skuId`|
|SKU文本|`v.variationSku`|`v.sku`|
|库存|`v.stock`|`v.stock`|

写请求所需的 `variationId` 必须来自库存详情中的内部变种ID。保存前再次确认产品属于已授权店铺、完整SKU和平台SKU ID对应；取新的详情以保留当前价格及其他变种库存。

## 4. 保存库存

`POST /api/v1/product/listing/shopee/modifyStockAndPrice.json`

Content-Type：`application/x-www-form-urlencoded`。唯一已验证的表单字段为 `stockData`，值是JSON字符串：

```js
const rows = detail.data;
const matches = rows.filter(v => v.sku === sku);
if (detail.multiLocation || !detail.hasVariation || matches.length !== 1) {
  throw new Error('该产品请求形态未验证或SKU匹配有歧义，转页面核对');
}
if (!Number.isSafeInteger(target) || target < 0) throw new Error('整仓可用无效');
// 生产运行中，相等时返回无需修改；同值写入仅用于本次接口验证。
if (matches[0].stock !== target) {
  const stockData = [{
    id: detail.id,
    data: rows.map(v => ({
      variationId: v.variationId,
      price: v.price,
      stock: v.sku === sku ? target : v.stock
    }))
  }];
  const saved = await request('/api/v1/product/listing/shopee/modifyStockAndPrice.json', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: new URLSearchParams({stockData: JSON.stringify(stockData)}).toString()
  });
}
```

`target`必须来自本次查询的 `available`，不得接受来自页面最高库存的目标。发送前检查所有内部ID、价格和库存类型有效，拒绝非安全整数ID。上面是已验证的单目标模板，保留真实页面的完整变种数组：价格使用详情的当前 `price`，不能使用列表的促销价。同产品合并使用下述脚本，对多个精确目标分别填写自身 `available`。

成功响应已观察为 `{"code":0,"errorType":0,"msg":"Successfully","data":"操作成功"}`。每个保存请求只提交一个产品；全批最多并发2个不同产品，所有请求共享至少约1秒的启动间隔，同一产品互斥。多个产品放入一次请求、只发送部分变种数组、无变种和多仓模式尚未验证，不能自行推广。

### 同一产品多个目标SKU合并保存

在已登录任务页面加载 `../scripts/merge-product-stock.js`，得到 `globalThis.BigSellerStockMerge`；脚本加载本身不发送请求。每批只创建一个 `createProcessor({request, record})` 实例供所有SKU任务复用。`request` 必须接入现有全局限速与业务码检查，成功时返回JSON的 `data`；`record` 必须在返回前将进度持久化到工作目录。文件写入通过已有浏览器到宿主的进度桥接完成，不把仅内存数组当持久化。适配器未就绪时不要调用写入入口。

`process(context, resolveTargets)` 的 `context` 为 `{batchId, productId, shopId, warehouseId}`。`batchId` 每轮唯一，补改另起一轮。`productId` 与 `shopId` 来自本次在线结果，已核实属于当前授权店铺。脚本取一次新的完整详情后调用 `resolveTargets(detail, context)`；回调以详情中的完整SKU与本批已确认实际SKU集合求交集，只选存在本轮指定仓库有效快照的目标，返回：

```js
{
  ...context,
  sku: variant.sku,
  variationId: variant.variationId, // 新详情内部变种ID
  skuId: variant.skuId,           // 新详情平台SKU ID
  available: warehouse.available,
  checkedAt: warehouse.checkedAt
}
```

不能用前缀或包装数量推断回调目标，也不能把详情全部变种自动纳入目标。未知/歧义仓库项单独标记并排除，其库存保留原值；本批同SKU出现冲突目标时暂停相关产品，不择一写入。脚本对目标ID、仓库、批次、SKU唯一性和库存类型再次校验。`prepare(detail, targets, context)` 返回完整 `stockData`、`changed`、`equal` 和保存前 `before`；只改变选中变种库存，所有价格及其他库存保留刚读取的详情值。没有差异则不发保存请求。

处理一个产品时立即合并当前已知目标，无需先完成全清单在线扫描。以后新发现的实际SKU仍可单独补处理，但必须重新取当前完整详情，不重放旧请求体。每个变种记录结果；`accepted_pending_readback` 只表示接口受理，`unknown_pending_readback` 需要先查当前状态。这两类都不能在后续SKU循环中直接再提交。`equal` 仅代表已检查。去重键包含批次、店铺、内部产品ID、内部变种ID，不能整SKU去重而漏掉其他店铺。

脚本不会自动回读或自动重试保存。整批完成后用新详情调用 `verify(detail, plan)`，验证同次合并的所有已改目标及保留字段；保留字段变化需要核查并记录，不能假定由本次操作造成或自动恢复。若同产品后来又合法修改过别的目标，回读应按有序提交记录归并成最终目标集合、使用最新提交前详情作为其他字段基准，避免把本批已授权的后续修改误判为异常。

2026-09-08离线回放覆盖真实产品两个目标合并、非目标库存与价格保持、无差异跳过、冲突目标拒绝、互斥及超时不重试。真实多目标请求仍待下次有实际差异的授权运行验证；届时合并仅沿用已验证单产品完整数组结构。接口拒绝或落地不完整时，读取后只处理仍有差异的目标，回退单目标或页面路径。绝不为测试制造差异。

## 5. 回读、续跑与页面回退

按用户指定顺序先提交整批修改，分别记录保存响应与待回读状态；全部提交完成后仅集中核对写入队列。相等且未提交的记录已完成检查，不必为它们追加回读请求；不要把这些记录计作写后验证。写入结果未知的记录必须入队，重试前先读取当前状态，此异常处理不受整批等待规则限制。

回读队列按内部产品ID分组，组内按内部变种ID与平台SKU ID保留目标和完整SKU。同一变种多次提交保留历史，以最后一次有序提交的目标核对；恢复执行时将未确认的提交重新入队。每个产品一次详情查询即可核对其全部待验证目标。使用第4项同产品合并，不扩大到多产品合并请求。

选择读取方式时，将同一实际SKU下的待验证产品数与当批在线查询已知的列表页数比较：产品详情请求更少或数量相同时，直接使用第3项详情接口；SKU列表页请求更少时，查询该实际SKU并只核对队列里的产品及变种。不同SKU共享产品时去重详情请求；页数未知时优先详情。列表记录缺失、只展示部分变种或结果不一致时补查完整详情，不能把目标未展开当作无数据。列表 `p.countVariationNum` 大于 `p.variations.length` 表示变种可能未完整返回。

回读必须在最后一次保存之后重新发起请求，保存前详情或写响应不能代替回读。核对当前产品、完整SKU、内部变种ID、平台SKU ID与目标库存；未匹配、读取失败或仍不一致保留待确认/异常状态。请求保留保存前其他变种库存与价格，异常时按内部变种ID核对详情。不能只凭 `code=0` 宣称回读通过。

整批结束仍按本批实际处理SKU集中刷新整仓可用，包括无需修改的在线SKU；不能因缩小在线回读队列而省略仓库变化检查。仓库变化后的补改同样只回读本轮实际提交记录。

按产品记录原库存、仓库可用值、提交结果及回读结果。遇到限流有限退避重试；写入结果未知时先回读。接口变更、未验证商品形态或不可用时，保留已完成记录并回退技能中的页面流程；不要重新提交已经回读成功的记录。

早期API同值验证使用一条产品将当时正确值99再次保存为99，接口成功后回读全部12家当前SKU库存均为99；其他变种为117、5，价格保持原值。该结果验证了接口受理、认证、请求形态和回读链路，没有对生产库存制造差异来验证变值。
