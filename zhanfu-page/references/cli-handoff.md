# CLI与页面技能衔接

项目源码按同级目录组织：

```text
zhanfuskill/
├── cli/                       C#命令行源码和AGENT_SETUP.md
├── zhanfu-cli-onboarding/      首次安装条件确认与连接引导
└── zhanfu-page/                页面说明、脚本和依赖声明
```

安装到Agent后，两份技能同样是用户skills目录下的同级目录；zhanfu命令在PATH中独立存在。页面脚本的位置不等于CLI安装位置，不拼接目录猜测可执行文件。

## 解析一次命令入口

本任务先复用已经验证的CLI入口。PowerShell找不到命令时，执行一次`npm.cmd prefix -g`，检查真实返回目录下的`zhanfu.cmd`，用`& "<实际前缀>\zhanfu.cmd" --version`核验；后续业务命令复用该绝对路径，不为每个动作重新探测PATH。原生EXE安装则使用其真实安装路径。新会话或原路径失效时重新解析，不永久硬编码别人的npm前缀。

## 获取真实端口

用户要求打开指定店铺时，通过CLI执行：

```powershell
zhanfu open --mall-name "用户指定的店铺名"
```

提取最后一行RESULT_JSON，检查退出码、ok和WebDriverPort；成功状态为opened或already_open。mall_name/mall_id用于目标关联，WebDriverPort用于页面连接。失败时说明原因，不把例子中的端口用于实际操作。

CLI成功后，按当前技能的依赖规则运行check_deps。ready后用返回端口调用：

```text
node <页面技能目录>/scripts/page.mjs list --port <真实端口>
node <页面技能目录>/scripts/page.mjs select --port <真实端口> --target-id <实际页面ID>
node <页面技能目录>/scripts/page.mjs content --port <真实端口> --target-id <实际页面ID>
```

AI根据页面返回决定后续动作。标准17类入口优先，无法表达的普通动作按fallback.md补充。CLI本身不需要增加page子命令，也不需要常驻Bridge。

## 命令完成与输出异常

正常的open会输出本次RESULT_JSON并退出；后台watch独立保留端口监听，不应使调用工具持续running。结合本次退出码与结果判断，不能用固定历史日志最后一行或“超过15秒”直接判定成功或失败，正常开店重试本身可能超过15秒。

若宿主显示成功退出却没捕获到输出，下一次必要调用可使用本任务独有、调用前新建的日志捕获stdout/stderr，并在同一次工具调用中读取日志及退出码。可重试只读检查；已经发出的开店、点击或提交先核实状态，不因输出为空重放。旧版open已输出结果却工具长期running时，报告可能的watch句柄继承问题，检查当前任务的结果和进程状态；不要反复长时间等待或重新开店。

## 关闭与状态目录

用户要求关店时执行 `zhanfu close --mall-name "用户指定的店铺名"`。页面技能不自行发CloseBrowser或终止店铺进程。关店后不要继续操作旧端口；下次打开重新读取结果。

- CLI的--state-dir与ZHANFU_STATE_DIR控制名称缓存、开店任务和已开记录。
- 页面脚本的--state-dir与ZHANFU_PAGE_STATE_DIR只控制默认标签页选择，按端口和浏览器会话隔离。
- 两个参数属于不同程序，不能把一个程序的state-dir自动当成另一个的配置。

## 示例与实际执行

“打开ztest137并访问B站”是首次引导示例；只有客户实际提出相应任务时才执行。最终交付应说明实际到达的网址、提取结果或失败原因。动作已送达但结果未知时先只读核验，不重放提交。

## 全局无头开店模式

用户要求无头开店时，先通过 CLI 执行 `zhanfu set-headless --enabled true`，检查退出码及 `ok=true`、`status=headless_set` 后再打开指定店铺。用户要求恢复有窗口开店时使用 `zhanfu set-headless --enabled false`。该设置通过 WebDriverModule.SetHeadless 作用于客户端后续新打开的全部店铺，无需 mall-name，不属于页面的17类动作。

两种设置的请求均使用 action=SetHeadless，args 是包含布尔 headless 的 JSON 字符串；browserId 为空字符串。设置失败时报告实际错误，不推定模式已经生效，也不立即重复发送。复用已开店铺不会切换其启动模式，需要重开时先按用户任务安排关闭再打开。

普通页面任务不自动开启无头。无头页面需要人工验证时，应说明恢复有窗口并重开对应店铺的处理方式，再按用户意图执行，不把人工接管描述成已自动完成。
