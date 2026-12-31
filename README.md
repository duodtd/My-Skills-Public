# My Skills — Public Edition

这是个人自动化技能的脱敏公开版本，包含 38 个技能，使用独立提交历史。店铺登记、账号别名和 SKU 缓存为空；示例名称、编号与路径不代表真实业务数据。

本仓库不包含原私有仓库的历史、浏览器扩展、报表、热搜统计数据、登录会话或密钥。热搜词表仅提供空字段模板，需要时自行提供数据。第三方工具和模型的名称及来源说明保留，不为其重新声明许可。

使用前请阅读对应 SKILL.md，按自己的目录、店铺范围、平台与授权配置。Windows 路径是示例约定。需要 BrowserOS Neo、站斧 CLI、Playwright 或外部 API 的技能需另行安装、登录和配置；下载此仓库不会自动开通这些服务。

## 技能目录

### 盘货单与图片

| 技能 | 作用 | 常用说法 |
| --- | --- | --- |
| [`inventory-folder-creator`](./inventory-folder-creator/) | 从盘货单 XLSX 读取并去重产品编号，在文档目录下为每个编号创建产品子文件夹，适合新批次初始化。 | “创建产品文件夹”“初始化盘货单目录” |
| [`pahuodan-bianhao`](./pahuodan-bianhao/) | 读取盘货单 TH 表中的产品编号和中英文 SKU，把编号安全追加到对应产品文件夹名，并进行双向验证；不会创建文件夹或修改盘货单。 | “写编号”“补编号”“文件夹编号” |
| [`kdocs-panhuodan-sync`](./kdocs-panhuodan-sync/) | 只读检查金山盘货单目录，补齐缺失批次，生成含静态商品图片、无公式的 17 列本地盘货单。 | “补齐盘货单”“下载缺失批次” |
| [`kdocs-new-product-price`](./kdocs-new-product-price/) | 按 SKU 底色筛选新品，核查重复项和包装尺寸，确认后追加到金山在线价格表。 | “更新新品价格表”“检查新品包装信息” |
| [`cos-tupian-shangchuan`](./cos-tupian-shangchuan/) | 扫描盘货单产品文件夹，把根目录图片批量上传到腾讯云 COS，生成逐产品及合并的 XLSX 图片链接清单；已上传图片会核查并跳过。 | “上传图片到 COS”“生成图片链接”“盘货单图片上传” |

### 泰文内容与 Shopee 上架

| 技能 | 作用 | 常用说法 |
| --- | --- | --- |
| [`thai-shopee-content`](./thai-shopee-content/) | 为盘货单产品逐个生成和复核泰文 Shopee 上架素材，包括关键词、20 条 90–120 字符标题、买家详情和产品规格；排除不可售 SKU，并执行本地热搜与平台政策检查。“正常执行”最多处理 5 个待处理产品。 | “生成泰文素材”“正常执行”“全部跑完”“重新生成” |
| [`thai-content-qc`](./thai-content-qc/) | 旧版独立泰文素材质检与修复入口，检查中文混入、标题长度、禁用词、标题差异化、关键词、翻译同步和工作表结构；其标题下限仍为 100 字符，不应直接用于判定新版 90–120 字符素材。 | “质检”“QC”“检查泰文内容”“修复泰文素材” |
| [`thai-title-summary`](./thai-title-summary/) | 合并每个产品素材文件中的“泰文标题”页，生成批次和根目录总汇总；全部汇总完成后，依据根目录 `店铺表.xlsx` 的序号统一填写店铺列。 | “生成泰文标题汇总”“合并标题”“合并几个批次” |
| [`shopee-piliang-shangjia`](./shopee-piliang-shangjia/) | 从金山在线表格读取店铺、价格和类目，检查数据版本后生成泰国 Shopee 31 列 Import 批量导入表，L 列价格按促销价除以 0.5 后向上取整；支持局部修改分类、刷新 SKU 图片和填写 O 列变种图。 | “生成导入表”“批量上架表”“修改分类”“更新 SKU 图” |
| [`shopee-variant-image-fill`](./shopee-variant-image-fill/) | 旧版“填充变种图”兼容入口，会把请求转交给 `shopee-piliang-shangjia`；已交付批次补图时只刷新并更新指定产品，不重建整批。 | “识图填充 O 列”“SKU 图匹配”“更新产品图片” |

### BigSeller 与商品运营

| 技能 | 作用 | 常用说法 |
| --- | --- | --- |
| [`bigseller-shopee-batch`](./bigseller-shopee-batch/) | 逐店配置 BigSeller 泰国 Shopee 草稿的品牌和物流，检查分类、当前红星必填属性与促销价；支持“只配置”“配置并定时发布”“只定时发布”，发布前必须完成整批门槛检查。 | “Shopee 草稿箱配置”“配置并定时发布”“SP 草稿定时发布” |
| [`bigseller-sp-scheduled-publish`](./bigseller-sp-scheduled-publish/) | 旧版定时发布兼容入口，统一转交 `bigseller-shopee-batch` 的“只定时发布”模式；不会因为路由到主技能而重新配置品牌、物流或属性。 | “SP 草稿箱定时发布”“各店铺定时发布”“按示范安排剩余店铺” |
| [`bigseller-sp-title-update`](./bigseller-sp-title-update/) | 读取泰文标题表或结构化数据，以产品编号作为 SKU，按 SKU 和店铺精确匹配 BigSeller Shopee 在线产品并批量替换产品名称；不生成标题，也不修改其他字段。 | “按店铺更新泰文标题”“Shopee 在线产品标题更新”“循环更新 SP 标题” |
| [`bigseller-sp-price-update`](./bigseller-sp-price-update/) | 按调价表更新 BigSeller 泰国 Shopee 在售促销价，支持无促销价加入现有活动；按授权修复变种未加入活动、重查未知结果并更新错误报告，同商品合并 SKU 后集中核验。 | “在线商品调价”“促销价按表更新”“无促销价加入活动”“开启变种开关” |
| [`bigseller-sp-reprice`](./bigseller-sp-reprice/) | 按调价表同时修改 BigSeller 泰国 Shopee 在售商品的原价和促销价；先备份全部变种价格，分批移除活动、修改原价，再与促销价技能衔接尝试活动并集中核验，支持失败重试和断点续跑。 | “SP 原价和促销价一起调整”“按表移除活动再调价”“继续最终调价” |
| [`bigseller-lzd-reprice`](./bigseller-lzd-reprice/) | 按 SKU 调价表修改 BigSeller 泰国 Lazada 在售商品原价和促销价；携带完整变种并沿用列表库存值，先备份、限速更新，最后集中回读核验。 | “LZD 在线产品高于原价处理”“Lazada 原价促销价一起修改”“按最终调价表处理全部” |
| [`bigseller-lzd-sale-price-update`](./bigseller-lzd-sale-price-update/) | 按调价表仅修改 BigSeller 泰国 Lazada 在售促销价，保持原价；按店铺轮流处理并保存进度，支持指定商品回读、按授权重试限速项和集中核验，交付错误明细与 SKU 汇总两页报告。 | “LZD 自动调价只改促销价”“Lazada 按调价表改促销价” |
| [`bigseller-tk-price-update`](./bigseller-tk-price-update/) | 按调价表和店铺更新 BigSeller 泰国 TK/TikTok 在售商品价格；补查列表未展示的变种，低于 30 的目标跳过，保留库存及非目标价格，核验后默认仅汇报失败项。 | “TK 在线调价”“TikTok 在线价格更新” |
| [`bigseller-sp-taotai`](./bigseller-sp-taotai/) | 从淘汰表读取店铺和 SKU，在 BigSeller 的 Shopee 在线产品售完列表中精确匹配；只有获得明确授权后才会分批勾选并下架。 | “SP 商品淘汰”“Shopee 按 SKU 下架” |
| [`bigseller-lzd-taotai`](./bigseller-lzd-taotai/) | 从淘汰表读取店铺和 SKU，在 BigSeller 的 Lazada 在线产品售完列表中精确匹配；明确授权后才分批下架，遇到 E0901 限速会保留为待重试。 | “LZD 商品淘汰”“Lazada 按 SKU 下架” |
| [`sp-tiaojia`](./sp-tiaojia/) | 批量处理 `SP-*` 店铺调价表；可按 SKU 价格映射更新 XLSX，也可合并店铺报告并清理 J 列空白和 Sold Out 行。 | “SP 调价”“SP 店铺调价”“合并 SP 报告” |
| [`tk-tiaojia`](./tk-tiaojia/) | 合并 `TK-*`/TikTok 店铺导出表，按 SKU 写入新价格，删除未匹配或低于阈值的行，并进行备份与核验。 | “TK 调价”“TikTok 店铺调价” |
| [`zhanfu-store-registry`](./zhanfu-store-registry/) | 维护占斧浏览器店铺登记表，记录环境名、浏览器 ID、平台和备注，发现新店、统计数量并解析店铺分组；登记不等于授权打开店铺或执行经营操作。 | “记录新店铺”“查看环境 ID”“统计已登记店铺” |

### 折扣组、库存与商品汇总

| 技能 | 作用 | 常用说法 |
| --- | --- | --- |
| [`jiancha-zaixian-kucun`](./jiancha-zaixian-kucun/) | 读取上库存表的唯一 SKU，通过 BigSeller 查询 Shopee 在线产品，对照指定仓库的“整仓可用”检查库存；得到明确授权后可合并修正同一产品的目标变种，并在整批完成后集中回读。 | “检查在线产品库存”“在线库存对照整仓可用”“按仓库可用库存修正 Shopee 库存” |
| [`neo-bigseller-kou-kucun`](./neo-bigseller-kou-kucun/) | 从截图或清单整理 SKU，备份仓库可用库存，按授权扣减并复查，再补录供应商盘货单并生成记录。 | “扣库存”“补盘货单并汇总” |
| [`jiancha-zhekouzu`](./jiancha-zhekouzu/) | 为检查折扣组准备 SP 库存和商品数据：合并库存清单、生成上库存匹配表、合并商品信息、按唯一 SKU 筛选商品汇总并回填库存；不处理折扣组总表、调价、发布或下架。 | “合并库存清单”“生成商品汇总”“库存商品汇总全流程” |
| [`zhekouzu-jiancha`](./zhekouzu-jiancha/) | 分步处理 Shopee `SP-*`/`TK-*` 的折扣组表、上库存差额和折扣检查；每次只执行用户点名的一步，不会自动串联后续步骤。 | “折扣组检查”“合并折扣组总表”“上库存”“删除 0 库存行” |
| [`sp-huodong-baoming`](./sp-huodong-baoming/) | 分步处理本地 Shopee 活动报名表：拼接编号折扣表，按 Variation ID 回填 Campaign Price，删除未匹配行，再按每份含三行表头最多 5000 行拆分；不提交平台报名。 | “活动报名表处理”“折扣价填活动价”“活动表拆分” |

其中，`jiancha-zhekouzu` 负责准备本地库存与商品汇总数据，`jiancha-zaixian-kucun` 负责核对或按授权修正 BigSeller 在线库存，`zhekouzu-jiancha` 负责折扣组表和库存差额的具体分步处理。

### 店铺报告与广告数据

| 技能 | 作用 | 常用说法 |
| --- | --- | --- |
| [`dianpu-zongjie`](./dianpu-zongjie/) | 读取 SP、LZD、TK 店铺销售额、广告费、联盟营销和对账单，按周期、平台、店铺和负责人总结经营数字，并说明币种、口径及异常；仅要求查看目录时只扫描。 | “店铺总结”“生成店铺周报”“按负责人总结店铺” |
| [`tk-guanggao-shuju-chuli`](./tk-guanggao-shuju-chuli/) | 精简 TK 店铺周/月广告数据源，只保留产品 ID、成本、SKU 订单数、总收入和点击数五列，保持产品 ID 为文本并将指标转换为数值；不涉及投放或商品调价。 | “TK 广告数据处理”“精简 TK 广告数据源” |

### 通用表格工具

| 技能 | 作用 | 常用说法 |
| --- | --- | --- |
| [`wps-xlsx-meihua`](./wps-xlsx-meihua/) | 美化独立 XLSX 工作簿，统一字体、表头、配色、边框、列宽、行高、冻结窗格和筛选，并保持 WPS/Office 兼容。 | “表格美化”“排版优化”“统一格式” |

### 图片、视频脚本与模型接入

| 技能 | 作用 | 常用说法 |
| --- | --- | --- |
| [`agnes-ai-models`](./agnes-ai-models/) | 配置 Agnes AI 的 OpenAI 兼容接口、选择文本/图片/视频模型、处理视频轮询与常见接入问题；密钥通过环境变量提供。 | “接入 Agnes AI”“配置 Agnes 模型” |
| [`product-marketing-script-36s`](./product-marketing-script-36s/) | 分析产品与受众，编写三段各 12 秒的泰语营销脚本，含口播、字幕、中文分镜和声音说明。 | “36 秒泰语带货脚本”“分析产品写营销脚本” |
| [`thai-product-image-set`](./thai-product-image-set/) | 根据实物素材生成泰文商品图，默认 3 张主图、5 张详情图和 1 张参数图；支持单张修改与指定格式。 | “做一套商品图”“生成泰文主图” |

### 站斧工具与报表下载

| 技能 | 作用 | 常用说法 |
| --- | --- | --- |
| [`zhanfu-cli-onboarding`](./zhanfu-cli-onboarding/) | 安装及首次配置站斧 CLI，检查客户端版本、登录和连接，介绍按店铺名称开关店及网页操作。 | “安装站斧 CLI”“站斧首次设置” |
| [`zhanfu-page`](./zhanfu-page/) | 在站斧已打开的店铺中选择标签页、导航、查询、交互、截图、上传与等待；标准动作不足时可使用 Playwright。 | “操作站斧店铺页面” |
| [`zhanfu-sp-report-download`](./zhanfu-sp-report-download/) | 按店铺与日期下载泰国 Shopee 广告费、联盟营销和对账单，核验后归档到 E 盘店铺数据目录；支持单步恢复。 | “下载 SP 店铺数据”“站斧 SP 报表下载” |
| [`zhanfu-tk-report-download`](./zhanfu-tk-report-download/) | 按店铺与日期下载泰国 TikTok Shop 三类报表，最多同时处理两家店，逐店归档和核验。 | “站斧 TK 报表下载” |

站斧页面技能的 Node 依赖不随仓库备份；在新电脑上按技能说明安装。报表下载技能依赖站斧 CLI、已登录客户端和 `zhanfu-page`。

### 当前数据处理规则

- `pahuodan-bianhao` 按表头名称定位产品编号、SKU 和中英 SKU，兼容左侧新增辅助列。
- `shopee-piliang-shangjia` 的 N 列促销价取价格表“定价”字段；L 列为 `ceil(N / 0.5)`；长宽高各自向上取整，重量保留原值。
- `bigseller-tk-price-update` 支持未匹配 SKU 的售完列表只读补查；该补查本身不修改售完商品价格。


## 金山文档配置

使用金山文档相关功能前，请从金山官方渠道安装 `kdocs-cli` 并登录有权访问目标文档的账号。公开版不含官方工具包。只在本机设置对应的环境变量，勿提交个人配置。

- 盘货单同步需要 `KDOCS_INVENTORY_PATH`（完整云端目录路径）。文件名带固定前缀时，设置 `KDOCS_INVENTORY_PREFIX`。
- 新品价格表更新通过 `KDOCS_INVENTORY_FOLDER_ID` 读取盘货单目录。
- 新品价格表更新和 Shopee 导入共用 `KDOCS_PRODUCT_FILE_ID`（新品导入信息表文件 ID）。`KDOCS_PRODUCT_URL` 是可选的展示链接。

## 获取与安装

```powershell
gh repo clone duodtd/My-Skills-Public
```

阅读并选择所需技能后，将对应技能目录复制到个人 `.codex/skills` 目录。不要覆盖自己已配置的店铺登记或业务数据。

## 公开版维护

公开版和私有备份独立维护。后续更新必须重新脱敏和检查，不能直接把私人技能目录整体推送到这里。不要提交真实店铺登记、别名、SKU 缓存、运行日志、业务报表、账号凭据或密钥。运行时填入的本地数据不应再次公开。

本次发布进行了结构、语法、离线回归和敏感信息模式检查；不代表已在使用者的账号、浏览器或平台环境中验证。
