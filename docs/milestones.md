# 里程碑拆解、依赖图与检查点 · #16973 广告投放回传故障诊断与恢复：归因诊断树、补偿重放与预算刹车

## 子任务依赖图（Mermaid）
```mermaid
graph TD
    M1["M1 · 环境与规格骨架"]
    M2["M2 · 点击-转化归因诊断"]
    M3["M3 · 归因窗口与回传分类"]
    M4["M4 · 补偿重放与幂等"]
    M5["M5 · 预算刹车"]
    M6["M6 · 判分测试、变异、审计与文档"]
    M1 --> M2
    M2 --> M3
    M3 --> M4
    M2 --> M5
    M4 --> M6
    M5 --> M6
```

## 里程碑检查点
| ID | 里程碑 | 依赖 | 预计(分) | 检查点 | 检查命令 |
| --- | --- | --- | ---: | --- | --- |
| M1 | 环境与规格骨架 | — | 90 | task.yaml / instruction.md / validate_structure.py 通过 | `python3 scripts/validate_structure.py` |
| M2 | 点击-转化归因诊断 | M1 | 90 | MISSING_CONVERSION / UNATTRIBUTED / CLOCK_SKEW 三类判断精确 | `pytest tests/test_outputs.py -k 'attribution or skew' -q` |
| M3 | 归因窗口与回传分类 | M2 | 90 | 7 天窗口边界通过/超窗拒绝、重复回传与耗尽分类正确 | `pytest tests/test_outputs.py -k 'window or postback' -q` |
| M4 | 补偿重放与幂等 | M3 | 90 | plan_replay 幂等且只含可重试项、apply_replay 累加 attempts | `pytest tests/test_outputs.py -k 'replay' -q` |
| M5 | 预算刹车 | M2 | 90 | 预算边界 == 允许、超支拒绝、非法预算抛错 | `pytest tests/test_outputs.py -k 'budget' -q` |
| M6 | 判分测试、变异、审计与文档 | M4, M5 | 150 | 空提交失败、参考解通过、6/6 变异被杀、遥测字段齐全、反作弊审计 7/7、ruff/mypy 0 | `sh scripts/run.sh` |

## 遥测记录
- 字段：milestone_id, timestamp, started_at, finished_at, wait_ms, tokens_in, tokens_out, agent_turns
- 日志：`docs/run-telemetry.jsonl`（每次 `scripts/run.sh` 第 5 步由 `scripts/run_telemetry.py` 逐里程碑实测写入，缺失任一字段即校验失败）
- 说明：每个里程碑记录开始/结束时间戳、等待时长(wait_ms)与 token 用量；缺失任一字段检查点判失败。
- `wait_ms` = 该里程碑检查点命令的实测耗时（毫秒）；`tokens_in/tokens_out` 为确定性门禁运行时的模型调用 token（此门禁不调用模型，记 0；模型试做的 token 另记于 `docs/audit_record.json`）。
