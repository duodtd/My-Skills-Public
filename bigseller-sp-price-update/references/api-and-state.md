# 页面接口与状态

业务请求仅从 Neo 已登录的 `bigseller.pro` 页面内执行 `fetch`，`credentials:'same-origin'`，不导出 cookie。先使用当前 Neo 工具元数据确认 `run` / `browser.evaluate` 可用。

## 搜索

POST `/api/v1/product/listing/shopee/pageList.json`，JSON：

```js
{bsStatusName:'active',orderBy:'create_time',desc:true,
 timeType:'create_time',startDateStr:'',endDateStr:'',
 searchType:'sku',inquireType:0,shopeeStatus:'live',status:'active',
 pageNo:1,pageSize:300,searchContent:sku,isOnSearch:true}
```

HTTP 200 + root `code===0`，`data.page.rows/totalPage/totalSize`。完整分页成功且返回数量一致后，再按授权 shopId 筛选；同产品去重。搜索可能返回相似 SKU，最终必须在详情中精确匹配。保存店铺名、shopId、内部商品 id、itemId 和 search_skus。

## 折扣详情

GET `/api/v1/product/listing/shopee/getDiscountPriceInfoById.json?id=<内部商品id>&shopId=<店铺id>`。

要求 root code 0、`data.code===0`；详情在 `data.data`。核对 id、shopId、currency、hasVariation、discountId。普通调价要求 `activityEditVoList` 存在同 discountId 的 `activityStatus==='ongoing'`；[无促销价模式](no-promotion.md) 可以从当前可用进行中活动中选择已有活动。

`variationDiscountVoList` 中：id 是折扣详情变种内部 id，variationSku 是 SKU，price 是原价，salePrice 是促销价。不要使用搜索列表的变种 id 替代。

列表变种可能只保留前 5 个；以完整详情作为变种全集。skuId 是平台侧标识，不可替代本接口内部变种 id。

## 保存

POST `/api/v1/product/listing/shopee/saveDiscountPriceInfo.json`，表单编码：

```js
new URLSearchParams({editVos:JSON.stringify({
 id,shopId,hasVariation:1,discountId,purchaseLimit,
 salePrice:null,operate:'edit',
 variationDiscountVoList:[{id:detailVariantId,salePrice:targetOrPreserved}, ...]
})}).toString()
```

保留完整变种列表、购买限制、原价和既有活动。非目标或被跳过变种保留原促销价；原先未参与促销的变种按页面协议编码为空字符串。表内目标变种原促销价为空时，整表调价授权允许在既有活动中设为目标价，不新建活动。

上述示例是已有活动的 `operate:'edit'`。无活动关联且已授权选择现有活动时用 `operate:'add'`；当前页面弹窗协议优先。无变种商品以真实 SKU 匹配，顶层传目标 `salePrice`、`hasVariation:0`、`variationDiscountVoList:null`。不要将普通脚本的 edit 固定值用于所有商品。

优先使用此在线产品促销价弹窗接口，同时开启有效目标变种并填价。页面开关关闭时发送空字符串；非目标原先关闭的变种仍关闭，不能将展示的原价作为促销价提交。需要改原价或重调原价冲突记录时，先按 [联合调价流程](combined-reprice.md) 分流与同步，不让促销价脚本自行提高原价。

成功要求 HTTP 成功、root code 0 且 data 为布尔 true。明确业务拒绝记 platform_rejected；网络失败、响应不明记 unknown_pending_readback。HTTP 200 本身不代表成功。

## 商品行同步

GET `/api/v1/product/listing/shopee/syncProductById.json?id=<内部商品id>`，要求 HTTP 成功、根 code 0、data 为布尔 true。此接口对应商品列表行“同步”，不是促销价弹窗活动刷新或全店同步。

平台拒绝后，本地详情可能残留目标价、开启开关和失败活动关联。用户指定活动成员异常修复时，按 [异常后续流程](error-followup.md) 同步、重读并在当前合法活动中重提一次；另获换活动授权时才按 [无促销价模式](no-promotion.md) 选择未尝试活动。用户只要求重新查询未知记录时，也先同步后读取，但不提交价格。同步成功本身不代表价格更新成功，未知提交不得以同步为由自动重发。

## 状态

`pending → prepared → submit_in_progress → accepted_pending_readback → verified`。

- equal：目标原已一致，跳过提交。
- needs_review、prepare_failed、platform_rejected、verify_failed、verification_mismatch：保留技术状态，附 `disposition:'skipped_error'` 与 skipReason。
- unknown_pending_readback / platform_result_unknown：同样跳过，并附 outcomeUnknown=true；不可计成功或自动重试。
- unknownRecheck：用户要求重新查询后的独立证据，保存同步响应、查询时间、逐 SKU 当前价与目标价。当前一致可报告“价格已一致”，但不改写历史未知为成功提交。当前不一致或查询失败写具体原因；完整规则见 [未知结果重查](error-followup.md)。
- deferredTargets：同商品中被跳过的 SKU 目标值，报告单独列出，不能被商品 verified/equal 状态遮盖。
- 最终核验仅选 accepted_pending_readback 且提交证据明确成功；核对变种 id 与数量、价格、原价、非目标促销价与开关、购买限制及预期 discountId。核验出错标“已提交，核验未确认”，不计已核验。
- 获授权的活动类拒绝可走 `platform_rejected → sync → fresh_detail → prepared`，有界尝试未用活动；unknown 状态禁止自动进入重提路径。恢复成功时清除当前失败原因，历史尝试继续保留。

不要复用某一批的店铺数、SKU 数、page ID、MCP 会话或已完成状态。使用当前输入与当前页面。
