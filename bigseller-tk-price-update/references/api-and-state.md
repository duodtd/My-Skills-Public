# TK 商品价格接口

以下结构来自 TK 在售页面的单商品操作，均通过 BrowserOS Neo 的同源页面上下文访问。不要硬编码历史店铺、商品、变种或页面编号。

## 搜索

`POST /api/v1/product/listing/tiktok/pageList.json`，JSON 请求体。页面实测字段：

```json
{
  "bsStatusName": "active",
  "orderBy": "create_time",
  "desc": true,
  "timeType": "create_time",
  "startDateStr": "",
  "endDateStr": "",
  "searchType": "sku",
  "inquireType": 0,
  "tiktokStatus": 4,
  "bsStatus": 4,
  "pageNo": 1,
  "pageSize": 50,
  "searchContent": "<完整SKU>",
  "isOnSearch": true
}
```

限定店铺时增加动态取得的 `shopId`。成功响应 `code === 0`，结果为 `data.page`，含 `rows`、`totalSize`、`totalPage`。有多页时须完成分页。仅查询成功且范围内结果为零可记无在售。

商品 `id` 是 BigSeller 内部商品编号；`itemId` 是平台 Product ID 字符串。变种列表为 `variations`，按 `sellerSku` 完整相等匹配。商品以 `(shopId, id)` 去重。

### 售完列表查询

2026-10-26 点击 TK「售完」标签时捕获的页面请求仍为上述 `pageList.json`，增加 `"soldOut":1`，同时保留 `"bsStatusName":"active"`、`"tiktokStatus":4` 和 `"bsStatus":4`。页面 URL 也可能仍带 `bsStatus=4`，不能仅凭 URL 或这些状态字段区分在售与售完。

查询完整 SKU 时使用 `searchType:"sku"`、`inquireType:0`、`searchContent:<完整SKU>`、`isOnSearch:true`，并在每一页都带 `soldOut:1`。店铺限制与本批授权范围一致。成功、分页完整性、完整 SKU 匹配及隐藏变种补查要求同上；没有完成候选详情检查，不能判“售完也未匹配”。


## 编辑详情和回读

`GET /api/v1/product/listing/tiktok/getVarStockPrice/{内部商品id}.json`

成功时 `code === 0`，`data` 含商品身份、`currency` 和 `variationEditVos`。关键变种字段：

| 字段 | 含义 |
| --- | --- |
| `id` | BigSeller 内部变种编号，用于提交 |
| `sellerSku` | 完整 SKU |
| `skuId` | 平台 SKU ID，保持字符串 |
| `originalPrice` | 页面「价格」的当前数值，也是调价回读字段 |
| `originalPriceStr` | 价格格式化文本 |
| `stock` | 当前库存 |
| `promotionPrice` | 促销价，不是本技能目标 |

详情中的 `price` 在实测商品里为 null，不能拿它作为商品价格回读字段。

## 提交

页面「编辑库存和价格」弹窗点击确定发出：

`POST /api/v1/product/listing/tiktok/updateStockAndPrice.json`

请求体为表单 URL 编码：

- `productId`：内部商品 `id`。
- `editVo`：JSON 字符串数组，元素为 `{ "id": 内部变种id, "price": 商品目标价格, "stock": 最新详情库存 }`。

**字段差异：详情读 `originalPrice`，提交写 `price`。** 已验证的页面提交包含商品全部变种，每个变种都带价格和库存。只有目标变种价格改变，其他值使用刚读取的详情值。不要发送长时间缓存的库存；多仓结构未验证时不要套用单仓结构。

生成提交数组前再次过滤目标价：低于30的目标不修改并告知用户，等于30允许。数组如果必须保留这些变种，发送其当前 `originalPrice` 和最新库存，不发送被排除的表格目标价。

实测明确成功响应为 HTTP 200 且 `{"code":0,"errorType":0,"msg":"Successfully","data":true}`（另有空 `msgObjStr`）。随后重新 GET 详情，按变种内部编号和完整 SKU 对照 `originalPrice`。其他变种价格和库存也应保持原值。

失败响应不能因本地价格已变化而判成功。超时或通信中断后先读日志和详情，不盲目重复提交。

## 验证覆盖

### 单商品同步与限流提示

在商品行右侧选择标题为「同步」的操作（`a[title="同步"]`，图标 `bsicon_refresh`），不要点顶部的批量同步或批量编辑。

2026-09-22 实测该按钮发出 `GET /api/v1/product/listing/tiktok/syncProductById.json?id=<BigSeller内部商品id>`，HTTP 200、`code:0,data:true,msg:"操作成功"` 表示本次同步操作明确成功。随后页面重新查询 `pageList.json`；核查同店铺、同内部商品ID与平台itemId，保存完整目标变种价格及 `errMsg`。

按平台 Product ID 精确查询的实测参数为 `searchType:"itemId",inquireType:2,searchContent:"<平台itemId>"`，其他在售及分页字段同上。查询结果必须核对内部商品和店铺身份；产品编号始终保留字符串。

限流时可能出现 BigSeller 本地价格已达目标，但商品行仍显示 TikTok 限流原因。例如同步后目标价保持不变、`errMsg` 变为 null，页面失败提示消失。处理结果应记为「同步成功、当前价格一致」，保留原始限流响应，不反改成原提交成功。同步失败、结果未知、商品不在售、价格不同或提示残留分别报告；不因同步接口名推断未经核查的结果。


未验证：多仓库存提交结构、平台价格边界、省略库存字段提交、促销活动对商品价格修改的所有限制。遇到这些情况以当次用户说明和页面实际响应为依据。回读中可能发现库存与展示促销价变化，应记录观察值；不能将这些变化直接归因为本次请求，本次提交不含促销价字段。
