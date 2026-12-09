# 已验证页面操作

以下为页面操作参考；使用前检查当前页面，不复用历史会话标识或导出记录。

## 广告费

入口：`https://seller-th.tiktok.com/ads-creation/dashboard?origin=SC_ads_tab_button_PC&mpa=1&shop_region=TH`

- 页面可能自动追加 `type=product`。核对 Ads dashboard、广告账户和店铺身份。
- 顶部时区旁日期控件有 `input[placeholder="Start date"]` 与 `input[placeholder="End date"]`，读 value 核验完整年月日。
- 实测依次 fill 两个输入框再 Enter 未正确提交目标范围，不能以命令成功判定选好了。优先点击起始框，操作日历。
- 月面板 `.theme-arco-panel-date-inner` 包含月份标题如 `2026-11`。限定该月面板和 `.theme-arco-picker-cell-in-view`，再选 `.theme-arco-picker-date-value:text-is("23")` 等具体日；避免选到相邻月填充格。按实际月份导航，不写死点击次数。
- 实测选好起止日后日历自动关闭；回读两个 input.value，并确认概览刷新。
- 日期旁下载按钮实测 `button[data-testid="export-button-index-wN5QRr"]`，位于日期控件的共同父区域，图标为 download；当前属性或结构变化时重新 query/snapshot 定位。
- 本次导出名为 `Campaign overview data 20261123 - 20261129.xlsx`。下载前监听事件，核对文件日期后归档为 `广告费.xlsx`。

## 联盟营销

入口：`https://affiliate.tiktok.com/product/order?shop_region=TH`

- 使用新标签页，站点可追加 `shop_id`。标题 Affiliate Orders。
- Export orders 按钮可能含子元素，`button:text-is("Export orders")` 实测曾匹配零项；使用当前 snapshot 的 ref 或唯一 getByRole/button:has-text 定位，不能盲目重试。
- 导出窗口日期输入为 readonly，页面列表和导出窗口各有一对日期，必须限定导出表单。实测 `.core-form-item-control input[placeholder="Start date"]` 唯一定位导出起始框。
- 日历 `.core-panel-date-inner` 的月份格式为 `11/2026`。月份箭头位于 `.core-picker-header-icon`，单月前后箭头的 SVG 为 `.arco-icon-left` / `.arco-icon-right`；不要误选 double_left/double_right。
- 限定目标月与 `.core-picker-cell-in-view`，点击 `.core-picker-date-value` 的起始日和结束日，再点击 `button.core-picker-btn-confirm`（OK）。
- 回读导出表单：`11/23/2026 00:00:00` 和 `11/29/2026 23:59:59`。计数加载时可能短暂为 0，等刷新后判定；本次最终显示 754。
- Excel 对应 `label:has-text("Excel")`，点击后读其 radio.checked=true，同时 CSV=false。不要仅依据 checked HTML 属性判断实时状态。
- 点击导出窗口 Export 后自动打开 Exported 列表。记录此次新增的 `affiliate_orders_….xlsx`，等待由 Exporting 转为 Exported。
- 下载按钮限定到包含该文件名的 `tr`，例如 `locator('tr').filter({hasText: expectedName}).getByRole('button',{name:'Download',exact:true})`，先验证唯一性。

## 对账单

入口：`https://seller-th.tiktok.com/finance/withdraw-new?shop_region=TH`

- 使用新标签页。页面标题区域是 Withdrawals，导出入口在 History 下。保留 All 标签，除非用户要求别的类型。
- 页面有 Export 和 Export history，可先 query `button:has-text("Export")` 区分。初始导出入口可用 `button:has-text("Export"):not(:has-text("history"))`，必须在日期浮层尚未出现时验证唯一性。
- 点击后出现 `[role="tooltip"]`，文字 Select a date range to export。Start Time/End Time 是 div，不是 input；点击浮层内 `div:text-is("Start Time")` 打开日历。
- 月面板 `.p-panel-date-inner` 标题形如 `11/2026`。月份箭头 `.p-picker-header-icon:has(svg.arco-icon-left)` / right。限定目标月及 `.p-picker-cell-in-view`，选择 `.p-picker-date-value` 对应日期，之后点击日历 OK。
- 回读浮层显示 `23/11/2026 - 29/11/2026`。导出按钮限定为 `[role="tooltip"] button:has-text("Export")`，不与主页面 Export 混淆。
- 提交后 Exported reports 窗口显示新生成的 `income_…(UTC+7).xlsx`。该文件名时间是生成时间，不是数据日期；数据范围以提交前回读为证。
- 等待 Exported 后下载。若仅有一个 Download，先同时验证预期文件名可见和按钮唯一；多记录时定位该文件所在记录，不能任选第一项。
- 下载监听返回 suggestedFilename 应与此次记录一致。保存为 `对账单.xlsx`。页面提示文件可下载 24 小时，过期后才重新导出。


## 下载连接约束

每店共用一个 CDP 连接，各 page 独立监听下载；下载期间不要另建同店连接，避免下载目录冲突。
