---
name: zhanfu-page
description: "站斧店铺页面自动化，提供与ziniao-page对应的17类入口：标签页选择、导航、内容、查询提取、交互、快照截图、上传和等待等。AI优先组合标准动作，不足时通过Playwright补充。验证码入口仅识别已知挑战并转人工。开关店及配置继续使用zhanfu CLI。战斧同义站斧。"
---

# 站斧页面操作

本技能是 AI 与店铺页面之间的操作层。使用本技能的脚本执行页面动作；让 AI 根据返回的页面状态决定下一步，不要求 C# CLI 提供页面命令，也不启动 Bridge 或其他浏览器。

## 店铺与页面入口

1. 用户要求开店时执行 `zhanfu open --mall-name "店铺名"`，读取最后一行 `RESULT_JSON=`。仅在 `ok=true` 且返回有效 `WebDriverPort` 时继续。开关店始终使用 CLI；不调用旧 zhanfu-cdp/zhanfu-playwright 的开店脚本。本任务解析一次CLI入口后复用；PATH失效时，npm安装用真实全局前缀下的`zhanfu.cmd`，原生EXE安装才用其实际安装路径，详见下方CLI衔接文档。
2. 已确认本次运行的端口时复用，不为每步重复开店。端口失效时先报告并核实店铺状态；不要连接其他系统浏览器代替。不要因为页面操作失败就关闭或重开店铺。
3. 脚本命令均为 `node <本技能绝对路径>/scripts/page.mjs <动作> --port <WebDriverPort> ...`。首次页面操作先按下节检查依赖，缺少Playwright时由AI在技能目录安装依赖，不把可自动处理的依赖缺失直接当成任务失败。
4. 先 `list` 获得标签页的真实 `targetId`。多业务标签页时用 `select --target-id` 设置后续默认目标，或每次显式传 `--target-id`。需要新标签页时用 `visit --new-tab`，从结果获取新targetId。默认目标按本机端口和浏览器会话身份隔离保存；select不切到前台，显式指定target-id也会更新默认目标。目标关闭或浏览器重启后重新list选择，不猜测其他标签。

首次安装与CLI协作的具体结果字段见 [CLI衔接](references/cli-handoff.md)；只在需要从开店进入网页操作、解释连接信息或区分两种状态目录时读取。

## 依赖检测与安装

首次页面操作、依赖目录变化或遇到dependency_missing时，按以下流程处理。同一任务已有ready结果时复用，不为每一步重复安装。

用户的复合任务包含“开店并操作网页”时，可并行准备开店和本技能的依赖检查/安装；网页动作必须等到CLI成功返回真实端口且依赖ready后再执行。依赖检查不需要浏览器端口，不能为等端口而延迟已明确需要的依赖准备。用户只要求开关店时不安装页面依赖。

1. 检查Node.js和npm可用；本技能要求Node.js≥20。缺少运行时或版本不足时，先按实际操作系统安装可用的Node.js LTS及npm，并遵守宿主权限要求；不能安装时报告具体原因。
2. 执行 `node <技能目录>/scripts/check_deps.mjs`。此命令只加载依赖，不连接或操作浏览器。
3. `status=ready`：继续用户任务。
4. `status=dependency_missing`：向用户简短说明“缺少页面自动化依赖，我会安装后继续”，由AI在返回的install.cwd运行install.executable和install.args。当前命令为：

   ```powershell
   # 工作目录：本技能的scripts目录
   npm.cmd ci --ignore-scripts --no-audit --no-fund
   ```

   macOS/Linux使用npm；缺少锁文件的旧技能包使用npm install的同等参数。依赖安装在技能scripts/node_modules中，不用全局安装Playwright代替。只连接站斧已有浏览器，不运行playwright install下载另一套Chromium。
5. 安装成功后重新执行check_deps；只有ready后才继续原页面动作一次。若缺失是在page.mjs中报告的，它发生在浏览器连接前，原动作尚未执行，可以在修复后恢复。
6. 安装或复查仍失败时报告原始错误，不无限重装。若是网页动作已送达后的业务错误，先核实业务状态，不把重装依赖作为重复提交的理由。

## 最小闭环

```powershell
# 此处相对路径以本技能目录为工作目录；实际调用也可使用绝对路径。
node ./scripts/page.mjs list --port 12629
node ./scripts/page.mjs visit --port 12629 --new-tab --url "https://www.bilibili.com/"
node ./scripts/page.mjs content --port 12629 --target-id "<上步返回的targetId>"
```

每次命令只输出一条 `RESULT_JSON=`，失败退出码非0。读取 `ok/status/data`；失败中的 `actionMayHaveOccurred=true` 表示动作可能已发生，先检查页面结果，不重放提交动作。

## AI 编排规则

- 将任务拆为必要的导航、读取、操作和结果核验；根据页面反馈调整，而不是先硬编码整段业务脚本。
- 已有唯一稳定 selector 时直接使用。未知或不确定唯一性时先 `query`；点击和输入要求selector唯一。复杂控件仍无法定位时用snapshot的语义信息与ref。ref仅对原标签、原frame、当前DOM代际有效，最多保留两分钟；DOM变化、导航后重新snapshot，不重放旧ref。优先id、name、data-testid、ARIA或稳定父级。
- `content` 默认输出可读文本、链接和表单控件，结果有长度限制；文本被截断时可缩小到 `--selector` 指定区域或调整 `--max-chars`。需要字段提取或开放 Shadow DOM 分析时，用只读 `exec` 返回所需纯数据。
- 直接 `click/input` 使用 Playwright locator（CSS selector 支持其开放 Shadow DOM 查询能力）。不要把 ziniao 的 document.querySelector-only 规则直接套用到本技能。iframe 可通过 `--frame-url` 唯一指定；同 URL 多 frame 时先消歧。
- 导航、刷新或明显重渲染后重新核对状态，旧 selector 的匹配数量也可能变化。新弹出页面通过 `list` 获取实际 targetId，不假设当前页已切换。
- 输入提交二选一：`input --submit`，或输入后点击提交按钮。动作完成后检查 URL、正文或业务回执，命令成功不等于网站业务成功。
- 用户仅要求访问时，核对URL/title和HTTP状态即可。设备检测或登录阻塞按页面实际状态处理。验证码只在确实阻塞任务时调用captcha检查：needs_human时保留现场请用户处理；not_found不证明没有验证，不能报告solved。当前没有自动解题器，不用普通AI视觉或页面脚本猜答案提交。沿用用户已给出的业务授权，不额外创造确认环节。
- 支持能力及参数见 [页面命令](references/commands.md)。优先使用17类固定入口完成真实任务，无法表达时读取 [AI补充执行](references/fallback.md)，在同一端口和目标页上编写临时Playwright逻辑，例如快捷键、复杂拖拽和下载等待。不要因为缺少固定命令就断言无法操作。状态未知的写动作先只读核验；通用执行能力仍在本技能维护，不修改C# CLI添加自动化命令。
- 临时Playwright逻辑在Node.js中运行：可在本技能scripts目录通过 `node --input-type=module` 的标准输入执行，或用createRequire指向本技能scripts/package.json解析依赖。`page exec`在网页环境执行，不能调用Playwright或Node文件系统；上传、可信拖拽和下载等待应在Node侧使用Playwright。不要把任意工作目录中的模块解析失败误判为技能依赖缺失。

## 结果和连接收尾

脚本只连接 `127.0.0.1:<port>`，不启动浏览器。每次结束断开 Playwright 的连接，保留店铺和标签页；仅在用户要求时通过 CLI 关店。截图按用户路径保存；本聊天需交付的文件放在聊天指定 outputs 目录，并使用绝对路径引用。
