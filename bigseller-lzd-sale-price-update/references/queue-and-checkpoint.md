# 队列与断点

## 调度

`start_updates.js` 将待处理商品分到各店队列，以轮换顺序选择已结束冷却的店铺。保持单个在途请求、全局至少1500毫秒、同店至少10秒、响应后至少500毫秒。参数是客户端控制值，不是平台公布的固定限额；不保证每批都更快。

带 requestID 的单店限速只延长该店等待，其他店继续。无 requestID 的限速同时触发全局等待；HTTP 429 即使响应不是JSON也作为限速处理，遵守 Retry-After。不会缩短已设置的更慢间隔。业务拒绝不重试，401/403停止队列，超时/非限速无法解析记 uncertain，核验前不能重发。

废弃 skipLimited=false 的旧四次自动重发路径。首轮和每轮重试均只尝试每个入队商品一次；持续授权由外层重复执行“定向读取—准备—备份—提交—核验”，直到限速集合为空。用户只授权一遍时执行一轮即止。

## 定向读取和核验

设置 `b.readIds` 为本阶段涉及的原商品ID，执行 `read_selected.js`。脚本按这些商品的SKU分页搜索，只保留指定ID；在售缺失时依次只读售完等列表，完整变种不足才补查。必须等 selected-read-complete，且 errors/missing 为空，才能准备提交。补查读取范围不等于写入授权。

首轮结束保留一次全量核验。此后每轮只回读该轮商品，合并到 verifyProducts，再重新比较目标促销价、全部原价和非目标促销价。不能用局部读取替代首次全量核验，不能跳过分页或变种完整性检查。

限速准备：selectedRead.ids 只含仍 rate-limited-skipped 的ID，执行 prepare_retry.js。处理 blocked 原因，不能把它们盲目加入循环。将 retryPrepared 的 products、plans、previousResults 和来源哈希保存到本地并独立校验；成功后替换对应 b.plan，设置 retryOnceIds、retryOnceAuthorized=true、phase=update-paused，执行 start_updates.js。归档每轮 before/after、读取时间和核验时间，使用深拷贝，最后一轮也归档。

## 持久回执与恢复

脚本用 `codex:lzdSale:<source sha256>:<jobId>` 保存到当前页面 localStorage，返回 checkpointKey。记录发送前 inflight、每次回执、队列、店铺冷却和轮次历史。导出本地JSON仍然必要：localStorage不能代替完整的价格备份。页面存储失败会停止后续提交，检查 persistenceError。

重连时先查原页面任务是否仍在运行，不能重复启动。页面状态丢失时，从该批本地完整备份恢复计划；校验输入哈希、任务ID、店铺范围、计划ID和请求字段，再合并对应持久回执。不得跨批次合并或使用通用固定键。保存的 inflight 一律先归为 uncertain，不能假设未提交。已明确成功、业务拒绝和 uncertain 均不进入普通续跑队列；成功但未核验的商品先回读，仍限速项按当前授权走新一轮备份。只把确定尚未发送的商品作为普通待处理项。

报告沿用两页格式：首轮和重试中的成功历史放JSON，最终只生成或更新同一份xlsx。检查点和后台状态不等于完成，必须跟进到授权范围的执行与核验结束，或明确报告登录、权限等阻碍。
