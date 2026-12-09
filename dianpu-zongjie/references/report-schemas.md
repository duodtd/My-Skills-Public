# 实测报表结构与读取注意事项

以下为通用报表结构参考；店铺数量、日期和字段以当前用户提供的文件为准。

以下字段来自样本，不能替代每店当前文件检查。行号为当前样本定位线索；不按固定列号或工作表序号取值。

## SP / Shopee

- `销售额.xlsx`：有 `Placed Order`、`Confirmed Order`、`Paid Order`，以及各自 Traffic Sources、Source Contribution、Product Contribution 等页。核心页第 1 行表头，第 2 行周期合计，第 4 行重复表头，后面每日数据。
- 主要字段：`Sales (THB)`、`Sales (Shopee Rebate applied)`、`Orders`、`Sales per Order`、`Product Clicks`、`Visitors`、`Cancelled Orders`、`Cancelled Sales`、`Returned/Refunded Orders`、`Returned/Refunded Sales`。保留三类订单口径，不能相加。
- `广告费.csv`：开头是报告名、Currency、Username、Period、Shop ID；样本第 7 行表头为 `Sequence, Date, Description, Amount, Remark`。同时出现负数 `Deduction for Product Ad (...)` 和正数 `Auto Top-Up (Escrow)`；只统计广告消耗及对应冲回，充值另列。
- `联盟营销.csv`：第 1 行表头，含 `Order id`、`Order Status`、`Verified Status`、`Order Time`、`Purchase Value(฿)`、`Refund Amount(฿)`、`Item Brand Commission(฿)`、`Order Brand Commission(฿)`、`Expense(฿)`、`Deduction Status`、`Deduction Time` 等。Pending 和 Pending Deduction 不等于已付佣金；`Expense` 含义未经确认不能当作佣金。样本同一订单可有不同 Promotion id 的多条记录，订单佣金可能只填一行或其余为零，应核验粒度。
- `对账单.xlsx`：`Transaction Report` 含账号和 From/To，样本第 11 行起 Summary，`Total Money In`、`Total Money Out` 等。继续读取下方交易表头，按交易种类区分订单收入、提款和广告转账；不把全部 Money In 直接称为销售额。

## LZD / Lazada

- 四类文件均为 xlsx。样本 Excel 的 dimension 被写成 `A1:A1`，但实际多行多列；使用 `reset_dimensions()` 或直接读取完整 OOXML。
- `销售额.xlsx` 的 `sheet1`：第 1 行含订单报告、时间、币种；第 2 行含 `日期`、`有效订单销售额`、`有效订单量`、`订单总量`、`包裹总量`、`毛营收`、`卖家补贴价`、`产品销售额`、`产品原价`、`销售额`、退款与取消指标、`平均订单金额`、`优惠券`。这些销售字段含义不同，输出保留字段名称。检查每日数据及是否有汇总行。
- `广告费.xlsx` 的 `Storewide Overview`：前置 Seller Id、Seller Name、Data Type、Timing，样本第 7 行是 `日期`、`花费`、`GMV`、`自然的`。`Timing` 是导出时间，实际统计日期在数据行中，不能据此把报告当作 9 月 15 日数据。该页为全店概览，不据文件名把 GMV 直接解释为广告归因收入；`自然的` 的业务含义不明确，不擅自当作订单数。
- `联盟营销.xlsx` 的 `Seller Insight`：字段 `Date`、`Spend`、`Total Promoted Revenue`、`ROI`、`Total Promoted Orders`、`Your Spend Driven Revenue`、`Your Spend Driven Orders` 等。总推广收入与自费驱动收入分开；不平均每日 ROI，也不假设它是净利润率。
- `对账单.xlsx` 的 `Balance Transactions`：含交易编号、日期、交易类型/描述、金额等。样本有 `Deposit / Settlement` 与 `Payment / Sponsored Solutions Top-up`，金额带 `+`、`-` 和千位分隔符。结算入账与广告充值分开，充值不能替代实际广告支出。

## TK / TikTok

- `销售额.csv`：订单 SKU 明细，含 `Order ID`、`Order Status`、`SKU ID`、`Seller SKU`、`Quantity`、`SKU Subtotal After Discount`、`Order Amount`、`Order Refund Amount`、`Created Time`、`Paid Time` 等。ID 和日期末尾可能有制表符，清除外围空白但保留 ID 为字符串。
- `Order Amount` 是订单级字段，计算前检查多 SKU 订单是否重复展示；SKU 小计可按商品行汇总，但要明确订单状态、取消和退款处理。部分货到付款订单无 Paid Time 但已经发货，不能因支付时间空白剔除。
- `广告费.xlsx` 的 `sheet0`：`日期`、`系列名称`、`推广系列ID`、`现金消耗`、`信用额度消耗`、`广告费用赠款消耗`、`金额`、`币种`、`类型`；样本消耗为负。检查底部总计，避免与日期明细重复计入。`TK-ExampleShop-示例负责人` 使用 `ExampleShop.xlsx`，应读取表头确认类别，不能仅凭缺少标准广告费文件名判定数据缺失。
- `联盟营销.xlsx` 的 `Sheet1`：`订单 ID`、`商品 ID`、`SKU ID`、`支付金额`、`订单状态`、`预估计佣金额`、`预计标准佣金付款`、`实际计佣金额`、`实际佣金`、`预计店铺广告佣金付款`、`实际店铺广告佣金付款`、创建/支付/送达/佣金结算时间等。计佣金额是佣金计算基数，不是佣金支出。未结算订单实际值可能为空。
- `对账单.xlsx` 有 `订单详情`、`报告`、`提现记录`、`费用说明`。订单详情及提现记录的 dimension 也可能小于实际范围。
- `报告` 页有时间范围、时区、货币、结算总金额、总收入、总费用等；样本时区 `UTC+7`、币种 THB。读取 `费用说明` 理解总额与各费用分项的包含关系。
- `订单详情` 同时有订单和 `TikTok 广告的 GMV 付款` 等调整交易。`提现记录` 有 `Earnings` 和 `GMV Pay Deduction`。结算、提现与广告实际消耗分开，不因同一扣款出现在多张表就重复扣减。

## 公共陷阱

- 不能用 xlsx 文件的 declared dimensions 判定空表，也不能将预览中缺列误报成源表缺列。
- CSV 表头之前可能存在不等宽说明行；无法嗅探分隔符时应核对实际表头。
- 整批只有一期时只能输出本期描述，无法据此得出增长或下降趋势。
- 这份结构参考不包含用户已确认的利润、绩效或跨平台统一销售口径；之后用户给定的规则优先。
