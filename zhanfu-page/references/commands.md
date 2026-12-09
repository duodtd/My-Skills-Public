# 页面命令

入口为 `node <技能目录>/scripts/page.mjs <action> --port <WebDriverPort> ...`。17类标准入口与紫鸟页面命令分类对应，但参数和底层实现以本技能为准。验证码目前仅识别转人工，不具备紫鸟专用解题器。

所有页面命令支持 `--target-id`、`--timeout`（默认30000毫秒）。连接阶段最多15000毫秒。`--frame-url`按完整URL匹配唯一frame。默认目标在 `%APPDATA%\ZhanFu\page`（Windows）或用户状态目录中按浏览器会话保存，可用 `--state-dir` / `ZHANFU_PAGE_STATE_DIR` 指定隔离目录。

值参数也支持`--参数=值`，例如`--text=--help`可输入以双横线开头的原文，`--text=`可清空输入。布尔开关仍直接写`--submit`等，不接值。

| action | 参数 | 行为 |
|---|---|---|
| list | --port | 返回targetId、URL、title、operable、selected |
| select | --target-id | 设置本浏览器会话的默认业务页，不导航、不切前台 |
| visit | --url；可选--new-tab、--wait-until、--frame-url | 默认在所选页面导航；指定frame-url则仅导航唯一匹配的iframe，保留外层页面；new-tab显式新建页，与target-id/frame-url互斥；默认domcontentloaded，另支持load/networkidle/commit；完成后切前台，data.frameUrl返回实际导航frame的URL |
| content | 可选--selector、--max-chars、--format text/html/structured | 文本或HTML，文本/structured附带链接和控件摘要；默认最多12000字符，返回截断信息 |
| query | --selector；可选--limit（默认100） | 返回总匹配数、有限候选、文本和可见性 |
| extract | --selectors 或 --selectors-file 二选一；可选--limit | 按字段提取文本、HTML或属性，支持多项 |
| click | --selector 或 --ref；可选--wait-nav | 唯一目标可信点击，必要时在同次操作等待导航 |
| input | --selector 或 --ref，--text；可选--submit | fill替换内容，submit按Enter；不得再重复点击提交 |
| move | --selector/--ref，或--x/--y | 悬停目标，或移动到视口CSS像素坐标 |
| scroll | --x/--y增量；可选--selector/--ref | 在目标或视口中心派发真实滚轮事件，滚动结果另行核实 |
| exec | --script / --stdin / --base64 三选一 | 页面JavaScript表达式；函数需自行调用；Promise等待；默认返回纯数据 |
| snapshot | 可选--max-items（默认200，最多2000） | 基于可见DOM控件、标题、role和label生成语义条目及临时ref，包含开放Shadow DOM；不是完整浏览器无障碍树 |
| screenshot | --path；可选--full-page、--selector/--ref | 激活所选标签页后生成页面或唯一元素的PNG截图，兼容后台标签无法渲染截图的店铺内核 |
| upload | --selector 或 --ref；重复--file | 设置file input的文件；返回attached，不会自动点击网站上传/发布按钮 |
| captcha | --target-id建议显式提供 | 检查一组已知的可见验证码特征；命中返回needs_human，未命中返回not_found，不提交答案 |
| wait-element | --selector；可选--state | 等待visible（默认）/attached/hidden/detached |
| wait-nav | 可选--url、--wait-until | 等待当前frame的加载状态或指定URL（支持Playwright URL模式）；不代表SPA业务数据已经更新 |

保留旧版 `wait --selector ...` / `wait --ms ...` 作为兼容入口，不额外计入17类标准命令。

## 目标与快照

显式target-id会更新后续默认目标。没有有效默认目标且存在多个业务页时返回ambiguous_page，先list/select。默认选择使用完整浏览器会话身份，端口被新浏览器复用时不会复用旧选择。同一浏览器并发任务应每次显式指定target-id；默认选择采用最后一次写入。

snapshot返回snapshotId和items，每个条目有ref/tag/role/name/type/disabled/href。ref存于原页面的JS上下文，保留最近5份快照，最多两分钟。DOM结构、属性、文本变化会使旧代际ref失效；导航、frame切换、目标关闭也不能复用。stale_ref后重新观察，不改用旧位置盲点。

## 数据提取格式

建议通过UTF-8 JSON文件传入，避免Shell引号问题：

```json
{
  "heading": "h1",
  "items": { "selector": ".product-title", "all": true },
  "firstUrl": { "selector": "a.product", "attribute": "href" },
  "requiredStatus": { "selector": "#status", "required": true }
}
```

`all=true`返回数组，默认最多100项；否则返回首个值或null。`html=true`取innerHTML；默认取可读文本。all/html/required必须是JSON布尔值，attribute必须是非空字符串，不能用`"false"`代替`false`。支持Windows常见的带BOM UTF-8配置文件。required缺失时返回extraction_missing。大列表返回受limit限制，不能据此断言已提取网站全部数据。

## 上传

只上传用户提供或本次任务明确生成的文件。file参数接受本机路径，支持重复传入；控件必须为可设置文件的input，其他自定义上传流程可由AI使用filechooser等Playwright能力补充。attached=true仅表示文件已设置，继续检查页面文件名、进度和实际成功状态。多文件要求网页input支持multiple。

## 脚本输入与AI补充

复杂脚本在PowerShell中用UTF-8 Base64或stdin，避免多层转义。Base64参数校验标准字符、填充与UTF-8编码；无效内容返回invalid_args，不会丢弃非法字符后继续执行。exec在网页中执行，不具有Node文件系统和Playwright API。Node侧复杂操作按 [AI补充执行](fallback.md) 处理。

## 状态

- invalid_args：参数、URL、提取配置或本机上传文件无效；校验在浏览器业务动作前完成。修正输入后再调用，不把输入错误当成网页失败重试。
- dependency_missing：按install.executable/args/cwd由AI安装依赖，运行check_deps确认ready，再执行原动作一次。
- runtime_unsupported：先补齐Node.js≥20。
- ambiguous_page/target_not_found：重新list并选择真实目标。
- selector_not_unique：query候选后细化；匹配零个时可先wait-element再查。
- stale_ref：页面或快照失效，重新snapshot。
- unsupported_action：普通动作超出固定入口时，AI使用任务专用Playwright逻辑。
- operation_failed：检查原始错误和actionMayHaveOccurred；可能已派发的写动作先核实结果。
- needs_human（退出码2）：验证码检测命中，没有配置自动解题器，保留页面请用户处理。
- not_found（captcha返回）：只表示已知特征未命中，不是验证通过。
