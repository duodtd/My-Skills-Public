# AI补充执行

当17类标准动作无法表达任务，或稳定定位在重新观察后仍不适用时，AI可以在用户授权范围内组合Playwright原生API。先读取真实页面状态，确定缺少的是动作能力、定位方式，还是页面/登录尚未就绪；不要把一次selector失败直接当成底层能力不足。

## 执行方式

- 使用同一CLI返回的本机WebDriverPort与真实targetId，只连接当前店铺浏览器。
- 通过本技能scripts目录的Node标准输入执行临时逻辑，或用createRequire指向本技能scripts/package.json加载Playwright。不要启动另一浏览器代替店铺。
- 先枚举标签页并通过CDP Target.getTargetInfo确认targetId；多页时不默认pages()[0]。
- 使用locator.hover、press、dragTo、setInputFiles，或waitForEvent('download'/'filechooser')等API补充。文件上传仍限用户指定或任务生成的本地文件。
- 下载等待、弹窗等待应在触发动作前建立监听。表单提交一次，返回结果后核实页面实际业务状态。
- 结束时断开CDP连接，保留店铺和标签页；生成文件使用本任务允许的输出目录。

## 可以补充的例子

| 场景 | 方法 |
|---|---|
| 快捷键、富文本编辑 | locator.press、page.keyboard |
| 排序、拖放 | locator.dragTo、mouse按下/移动/松开 |
| 自定义上传按钮 | filechooser事件与setFiles |
| 报表下载 | download事件、检查下载完成、saveAs |
| 跨frame或多页面流程 | 重新解析frame/target，组合动作并逐步核实 |
| SPA业务条件 | locator断言或waitForFunction观察实际字段 |

## 失败与边界

AI补充是当前智能体读页面并编写执行逻辑，不是脚本内置模型服务，也不承诺任意网站都能自动完成。固定动作返回未知提交结果时先做只读复查，不重放业务写入。身份或目标不明时先消歧。

验证码入口未配置解题器时转人工，不把普通截图坐标或exec当作解题兜底。系统验证、缺少权限或需要用户选择的身份步骤保留现场。用户完成后从当前页面继续。
