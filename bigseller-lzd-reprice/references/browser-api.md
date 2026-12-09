# 已验证接口与字段

2026-09-22 在 BigSeller 泰国 Lazada 在线产品页面验证。每次运行仍须核对当前页面与响应。示例 ID 不可复用为运行目标。

## 搜索在售商品

`GET /api/v1/product/listing/lazada/active.json`

参数来自页面 `LazadaRightMain.queryParams`，批量搜索 `inquireType=2`，`searchType=sku`，`searchContent` 为逗号分隔 SKU（最多 100），`pageSize=300`，从 `pageNo=1` 读取到 `data.page.totalPage`。在售筛选为 `bsStatus=4`、`platformStatus=active`、`lazadaStatus=active`，`isTrim=false`。默认排序 `orderBy=create_time`、`desc=true`。

响应 `code=0` 后取 `data.page.rows`；分页字段 `pageNo`、`pageSize`、`totalSize`、`totalPage`。查询多批可能重复返回同一产品，应按 `id` 合并。商品字段：`id`（内部 ID）、`itemId`（平台 Product ID）、`shopId`、`shopName`、`currency`、`site`、`bsStatus`、`countVariationNum`、`variations`。列表变种 SKU 为 `sellerSku`，并有 `vid`/`id`、`skuId`、`price`、`salePrice`、`quantity`。列表视图可能截断为前 5 个变种。

## 补齐列表变种（默认流程）

`GET /api/v1/product/listing/lazada/moreVariations.json?productId=<内部产品ID>&shopId=<店铺ID>`

响应 `code=0`，`data` 是前 5 个以外的变种数组，与 `variations` 按 `id` 去重合并后检查数量等于 `countVariationNum`。这是展开列表变种的接口，不单独查询仓库或库存。

保存结构：`{id,skus:[{vId,price,salePrice,stock:quantity}]}`，**skus 必须包含商品全部变种**。仅修改目标价格，其他变种双价格与各变种 quantity 均沿用列表已有值；不发送促销日期字段，不另查库存。不能省略 stock，否则返回 `price or stock empty;`。

2026-09-22 实测发现：只发目标变种也会成功且非目标价格不变，但商品汇总数量被重算为提交子集之和。例如 Black 列表56、Grey列表0，只提交Grey后产品误入售完；携带两个变种的现有值后恢复在售。因此部分变种请求不能作为正常流程。已有副作用时基于已返回的完整列表值修复，不能擅自猜库存或扩大目标价格范围。

另有平台资质/分类拒绝的 POST，列表缓存价格仍会显示目标值。应同时要求提交回执成功和列表价格一致；业务拒绝不能被列表一致覆盖。

## 完整价格和库存读取（早期弹窗流程，默认不再调用）

`GET /api/v1/product/listing/lazada/updateStockAndPrice.json?id=<内部产品ID>`

正常响应外层 `code=0`，内层 `data.code=0`，商品对象为 `data.data`：

- `id`、`shopId`、`shopName`、`multiLocation`、`optionName`、`skus`。
- `skus[]`：`vId`（内部变种 ID）、`sku`、`skuId`（平台 SKU ID）、`price`、`salePrice`、`stock`、`saleStartTime`、`saleEndTime`、`stockInfoVos`。
- `stockInfoVos[].sellableQuantity` 不一定等于 `stock`；不要自行相互替换。

## 保存双价格

`POST /api/v1/product/listing/lazada/updateStockAndPrice.json`

`Content-Type: application/json`，在已登录页面中 `fetch` 发送同源请求。

```json
{
  "id": 1000000002,
  "skus": [{
    "vId": 1000000003,
    "price": 107,
    "salePrice": 75,
    "stock": 4080,
    "saleStartTime": null,
    "saleEndTime": null
  }]
}
```

真实成功样例：`{"code":0,"errorType":0,"msg":"Successfully","msgObjStr":"","data":true}`，HTTP 200。随后 GET 和页面均回读价格成功。

弹窗请求携带该产品全部变种。默认由完整列表变种构造全部变种请求，不额外读取库存。若执行完整弹窗流程，日期非空时页面格式化为 `YYYY-MM-DD HH:mm:ss`；零库存必须保留为 0。当 `multiLocation=true` 时页面可能要求 `stockInfoVos`，不能由单仓例子推断多仓行为。

## 整商品纯价格接口

`POST /api/v1/product/listing/lazada/batchEditPrice.json` 修改原价；`POST /api/v1/product/listing/lazada/batchEditSpecialPrice.json` 修改促销价。表单 Content-Type 为 `application/x-www-form-urlencoded;charset=UTF-8`，字段 `editVos` 的值是 JSON 字符串 `{id,modifyType:"change",valueType:null,value:金额}`；促销价另含 `basicType:null`。两者不携带库存，但作用于整商品，只有全部变种都授权且目标价格一致时可用。不能为了避开库存字段而覆盖非目标变种。

纯价格接口必须同时检查外层 `code` 和内层 `data.code`；实际业务拒绝可能为外层 `code=0,msg=Successfully`，内层 `data.code=-1`，原因在 `data.data.msg`。不能只凭外层成功判定已修改。TISI 资质校验在纯价格接口仍会拒绝，不要反复换接口重试或擅自补资质。

页面代码定位：API 模块 `977035`，读取导出 `EY`、保存导出 `eh`；组件 `EditPriceStock` 的 `skuModalEditOk` 构造请求、调用保存，`getVarStockPriceData` 读取详情。这些打包模块编号会变化，优先以当前页面行为和请求核验。

## BrowserOS Neo 运行

遵循 browseros-neo 技能与当前 MCP 文档。通过 `browser.pages.list()` 重新定位任务页，`browser.evaluate(pageId,{func: "async () => {...}"})` 在页面中调用 API。SDK 沙箱没有 `fetch`，不能在 evaluate 外直接请求。

后台队列须保留 phase、停止开关、待处理 ID、成功项、待重试项和核验结果。先查看已有状态再恢复。保存页面中备份到本地后才启动修改；刷新页面会清空仅存于 window 的任务状态，因此保存检查点前勿刷新。

调价比对使用有限精度金额数值，标识使用完整字符串。核验目标及非目标变种的价格，不额外核验库存。不通过修改库存、删除促销日期、清空非目标价格来规避验证错误。
