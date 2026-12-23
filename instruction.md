# 任务：广告投放回传故障诊断与恢复：归因诊断树、补偿重放与预算刹车

## 背景
广告投放的回传链路经常静默丢转化：点击有记录、转化没回来、回传失败了还在无限重试，预算超支也没有刹车。运营只能靠人肉对表。团队要一套可复现的 Harbor 工程环境，考核工程师把诊断、补偿、止损三件事做成可验证的代码。

## 目标（交付的参考解须全部满足）
1. 实现 diagnose(records, now)：对每条点击识别 MISSING_CONVERSION、UNATTRIBUTED、ATTRIBUTION_EXPIRED、CLOCK_SKEW、POSTBACK_RETRYABLE、POSTBACK_EXHAUSTED、DUPLICATE_POSTBACK 七类诊断。
2. 归因窗口默认 7 天（ATTRIBUTION_WINDOW_SEC=604800），转化与点击时间差超过窗口判 ATTRIBUTION_EXPIRED，转化早于点击判 CLOCK_SKEW。
3. 实现 plan_replay(records)：只补偿 POSTBACK_RETRYABLE 且 attempts<3 的回传，按 event_id 排序去重，结果幂等。
4. 实现 apply_replay(records, now)：重放后 attempts+1 并写入 next_attempt_at；exhausted 不再进入重放计划。
5. 实现预算刹车 BudgetGuard：按日预算与已花费判断是否放量，超支比例超过 1.0 一律拒绝，边界恰好等于预算允许。

## 环境约定
- Python 3.12，仅标准库 + sqlite3（纯内存数据结构，无数据库），无网络访问，无第三方 SDK。
- 交付目录 `app/`（包内模块 `ad_diagnostics.py`），`HARBOR_WORKDIR` 指向提交根目录；`starter/` 里是未实现的空桩。
- 金额统一用整数分（cents）；时间戳用 Unix 秒（float）；时区无关。
- 运行期配置只读环境变量，代码内不得出现任何真实凭证、真实个人数据或生产数据。

## 接口契约（判分测试按此调用；名称、签名与返回形状必须一致）

### 常量与异常
- `ATTRIBUTION_WINDOW_SEC = 604800.0`（7 天），`CONVERSION_GRACE_SEC = 3600.0`，`MAX_POSTBACK_ATTEMPTS = 3`
- `class BudgetExceeded(ValueError)`：record_spend 会超预算时抛出。

### 记录（dict）形状
- click：`{"event_id", "type": "click", "campaign_id", "click_id", "ts", "value_cents"}`
- conversion：`{"event_id", "type": "conversion", "campaign_id", "click_id", "ts", "value_cents"}`
- postback：`{"event_id", "type": "postback", "campaign_id", "click_id", "ts", "status": "ok"|"failed", "attempts": int}`
- 其它 `type` 的记录一律忽略。

### 函数与类
- `diagnose(records, now: float) -> list[dict]`：不修改入参；返回 findings，按 `(event_id, code)` 升序排序；每个 finding 至少含 `{"code", "event_id", "click_id"}`。规则：
  - conversion 的 `click_id` 找不到对应 click → `UNATTRIBUTED`。
  - 找到 click：`delta = conv.ts - click.ts`；`delta < 0` → `CLOCK_SKEW`；`delta > ATTRIBUTION_WINDOW_SEC` → `ATTRIBUTION_EXPIRED`；`delta == 0` 或窗口内健康。
  - click 没有任何 conversion 且 `now - click.ts > CONVERSION_GRACE_SEC` → `MISSING_CONVERSION`（`now - click.ts == CONVERSION_GRACE_SEC` 时尚未超时，不报）。
  - postback：`status == "ok"` 时，同一 `click_id` 第 2 次及以后的 ok 回传 → `DUPLICATE_POSTBACK`；非 ok 时 `attempts < MAX_POSTBACK_ATTEMPTS` → `POSTBACK_RETRYABLE`，`attempts >= MAX_POSTBACK_ATTEMPTS` → `POSTBACK_EXHAUSTED`。
- `plan_replay(records) -> list[str]`：返回可重放（非 ok 且 `attempts < 3`）的 postback `event_id`，升序去重；幂等（同一入参多次调用结果相同）。
- `apply_replay(records, now: float) -> list[dict]`：返回新列表（不修改入参、不修改原 dict）；对 `plan_replay` 命中 event_id 的 postback：`attempts += 1`、`next_attempt_at = now`、`replayed = True`；其余记录原样复制。
- `class BudgetGuard(daily_budget_cents: int, spent_cents: int = 0)`：
  - 构造：`daily_budget_cents`、`spent_cents` 必须是非负 int（拒绝 `bool`）否则 `ValueError`；允许 `spent_cents > daily_budget_cents`（剩余记为 0）。
  - `remaining_cents() -> int`：`max(0, daily_budget_cents - spent_cents)`。
  - `can_spend(amount_cents: int) -> bool`：`amount_cents` 必须为正 int（拒绝 `bool`）否则 `ValueError`；返回 `spent_cents + amount_cents <= daily_budget_cents`（边界取等允许）。
  - `record_spend(amount_cents: int) -> int`：不满足 `can_spend` 抛 `BudgetExceeded`（且不改 `spent_cents`）；成功则累加并返回新的 `spent_cents`。

## 判分
```sh
HARBOR_WORKDIR=<submission> python3 -m pytest tests/test_outputs.py -v
```
判分包含：结构检查（task.yaml / 里程碑 DAG / 审计记录 / 来源授权 / 环境声明 / 遥测字段）、参考解全量通过、空提交必须失败、变异测试全部被杀、ruff 与 mypy 0。

## 交付物
- `app/ad_diagnostics.py` 实现全部接口
- `tests/test_outputs.py` 判分测试全部通过
- `scripts/run.sh` 一键复现 gates（结构 → 空提交必败 → 参考解 → 变异 → 遥测 → pytest → ruff → mypy → 反作弊审计）
- `docs/`：reproduce.md、design.md、milestones.md、SOURCES.md、audit_record.json、mutation_report.json、run-telemetry.jsonl、test-results.txt
