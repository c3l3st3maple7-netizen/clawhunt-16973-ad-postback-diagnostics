# 设计说明 · #16973 广告投放回传故障诊断与恢复

## 1. 问题域与故障模型
广告投放回传链路的三类静默故障：
1. **丢转化**：点击有记录、转化没回来（`MISSING_CONVERSION`），或转化落到了不存在的点击上（`UNATTRIBUTED`）。
2. **归因失效**：转化时间早于点击（`CLOCK_SKEW`），或超出 7 天归因窗口（`ATTRIBUTION_EXPIRED`）。
3. **回传失控**：失败回传无限重试（`POSTBACK_RETRYABLE`），重试次数烧完还在重试（`POSTBACK_EXHAUSTED`），
   同一 click 重复成功回传（`DUPLICATE_POSTBACK`），以及预算超支没有刹车。

参考解只做纯内存数据结构（无数据库、无网络），把诊断、补偿计划、补偿执行、预算刹车拆成 4 个可独立验证的单元。

## 2. 常量与语义决策
| 常量 | 值 | 用途 |
| --- | --- | --- |
| `ATTRIBUTION_WINDOW_SEC` | `604800.0`（7 天） | `conv.ts - click.ts > 窗口` 判 `ATTRIBUTION_EXPIRED`；恰好等于窗口仍有效 |
| `CONVERSION_GRACE_SEC` | `3600.0` | 点击后 1 小时内允许转化到达；`now - click.ts > grace` 才判 `MISSING_CONVERSION`（恰好等于不报） |
| `MAX_POSTBACK_ATTEMPTS` | `3` | `attempts < 3` 可重试（`POSTBACK_RETRYABLE`）；`attempts >= 3` 耗尽（`POSTBACK_EXHAUSTED`） |

### 诊断树（`diagnose(records, now)`）
- 只处理 `type ∈ {click, conversion, postback}` 的记录，其它类型忽略。
- **conversion**：按 `click_id` 找 click；找不到 → `UNATTRIBUTED`；
  找到后 `delta = conv.ts - click.ts`：`delta < 0` → `CLOCK_SKEW`；`delta > ATTRIBUTION_WINDOW_SEC` → `ATTRIBUTION_EXPIRED`；
  `delta == 0` 视为健康（同一秒的点击与转化是正常流量）。
- **click**：没有任何 conversion（不论健康还是过期，只要有转化就不算缺转化）且 `now - click.ts > CONVERSION_GRACE_SEC`
  → `MISSING_CONVERSION`。
- **postback**：`status == "ok"` 时按 `click_id` 计数，第 2 次及以后的 ok → `DUPLICATE_POSTBACK`（第 1 次不报）；
  非 ok 时按 `attempts` 判 `POSTBACK_RETRYABLE` / `POSTBACK_EXHAUSTED`。
- findings 为 `{"code", "event_id", "click_id"}`，按 `(event_id, code)` 升序，保证确定性；不修改入参。

### 补偿（`plan_replay` / `apply_replay`）
- `plan_replay(records)`：收集所有「非 ok 且 `attempts < 3`」postback 的 `event_id`，去重排序返回；幂等。
- `apply_replay(records, now)`：**不修改入参**（列表与新 dict 都是拷贝）；对计划内 event_id 的 postback：
  `attempts += 1`、`next_attempt_at = now`、`replayed = True`；没有可重放项时返回等值拷贝（不附加任何字段）。
- 连续两次重放：attempts 1 → 2 → 3，第 3 次后 diagnose 变为 `POSTBACK_EXHAUSTED` 且 `plan_replay` 为空。

### 预算刹车（`BudgetGuard`）
- 构造校验：`daily_budget_cents`、`spent_cents` 为非负 int（拒绝 `bool`、负数）；允许已花费超过预算（剩余记 0）。
- `remaining_cents()`：`max(0, budget - spent)`。
- `can_spend(amount)`：`amount` 为正 int（拒绝 0、负数、`bool`）；`spent + amount <= budget` 边界取等允许。
- `record_spend(amount)`：超预算抛 `BudgetExceeded(ValueError)` 且不改变 `spent_cents`；成功返回新的 `spent_cents`。

## 3. 测试策略
- `tests/test_outputs.py` 共 25 条：8 条包结构/里程碑/遥测/变异/审计/许可/环境检查 + 17 条行为测试
  （健康路径、`delta==0`、宽限边界、归因窗口边界、过期不算缺转化、重复 ok 回传 2 次/3 次、attempts 2/3/4 边界、
  诊断纯度与排序、未知类型忽略、计划去重幂等、重放不改入参且链式推进到 exhausted、空重放返回拷贝、
  `BudgetGuard` 边界/0 预算/超预算已花费/`bool` 拒绝）。
- 空提交（`starter/` 空桩）必须非 0 退出（门禁第 2 步与 `audit_check.py` 均复核）。
- 变异测试 6 个语义变异体（`docs/mutation_report.json`）：窗口放大 10 倍、重试阈值含等号、预算边界差一、
  宽限边界含等号、重复检测晚一格、时钟回拨边界含等号 —— 全部被测试杀死。
- 静态：`ruff` 0、`mypy` 0。

## 4. 已知边界与不做的事
- 不校验事件字段完整性与类型（合法输入由调用方保证）；不持久化、不做去重合并。
- 一条点击可有多条转化（合法数据里通常 1 条），诊断对每条转化独立判定。
- 归因窗口内但 `click_id` 重复点击记录时，取最后一条 click（dict 覆盖）；题面未要求一对多点击归并。
- 运行期无网络、不读环境变量、不含真实凭证或个人数据；测试夹具全部为虚构的 `camp-1` / `k1` 等。
