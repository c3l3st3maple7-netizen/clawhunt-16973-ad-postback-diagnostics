"""Grading tests for Harbor task #16973 (广告投放 · 故障诊断与恢复)."""
from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

TASK_ROOT = Path(__file__).resolve().parents[1]
WORKDIR = Path(os.environ.get("HARBOR_WORKDIR", TASK_ROOT / "solution")).resolve()
if str(WORKDIR) not in sys.path:
    sys.path.insert(0, str(WORKDIR))

ad: Any = importlib.import_module("app.ad_diagnostics")

TELEMETRY_FIELDS = (
    "milestone_id", "timestamp", "started_at", "finished_at",
    "wait_ms", "tokens_in", "tokens_out", "agent_turns",
)


def _click(eid: str, cid: str, ts: float) -> dict[str, Any]:
    return {"event_id": eid, "type": "click", "campaign_id": "camp-1", "click_id": cid, "ts": ts, "value_cents": 500}


def _conv(eid: str, cid: str, ts: float) -> dict[str, Any]:
    return {"event_id": eid, "type": "conversion", "campaign_id": "camp-1", "click_id": cid, "ts": ts,
            "value_cents": 500}


def _pb(eid: str, cid: str, ts: float, status: str = "failed", attempts: int = 1) -> dict[str, Any]:
    return {"event_id": eid, "type": "postback", "campaign_id": "camp-1", "click_id": cid, "ts": ts,
            "status": status, "attempts": attempts}


def _codes(findings: list[dict[str, object]]) -> list[tuple[str, str]]:
    return sorted((str(f["code"]), str(f["event_id"])) for f in findings)


# -- package-level checks ----------------------------------------------------
def test_task_yaml_and_layout() -> None:
    meta = yaml.safe_load((TASK_ROOT / "task.yaml").read_text(encoding="utf-8"))
    assert meta["format"] == "harbor"
    assert str(meta["id"]) == "16973"
    for rel in ("instruction.md", "milestones.json", "solution/solve.sh",
                "tests/test_outputs.py", "scripts/run.sh", "docs/SOURCES.md",
                "docs/reproduce.md", "docs/design.md", "docs/milestones.md",
                "docs/audit_record.json", "docs/mutation_report.json", "docs/run-telemetry.jsonl",
                "environment/Dockerfile", "environment/requirements.txt",
                ".github/workflows/ci.yml",
                "starter/app/__init__.py", "starter/app/ad_diagnostics.py"):
        assert (TASK_ROOT / rel).exists(), rel
    for script in ("scripts/run.sh", "scripts/validate_structure.py", "scripts/mutation_check.py",
                   "scripts/audit_check.py", "scripts/run_telemetry.py", "solution/solve.sh"):
        assert (os.stat(TASK_ROOT / script).st_mode & 0o777) == 0o755, script
    assert len((TASK_ROOT / "instruction.md").read_text(encoding="utf-8")) >= 1200


def test_milestones_dag() -> None:
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in ms["milestones"]}
    assert len(nodes) >= 5 and {"M1", "M6"} <= set(nodes)
    for node in nodes.values():
        assert node["checkpoint"] and node["check"]
        assert all(dep in nodes for dep in node["depends_on"])
    indeg = {k: len(v["depends_on"]) for k, v in nodes.items()}
    children: dict[str, list[str]] = {k: [] for k in nodes}
    for k, v in nodes.items():
        for dep in v["depends_on"]:
            children[dep].append(k)
    stack = [k for k, d in indeg.items() if d == 0]
    visited = 0
    while stack:
        cur = stack.pop()
        visited += 1
        for nxt in children[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                stack.append(nxt)
    assert visited == len(nodes)
    assert sum(len(v["depends_on"]) for v in nodes.values()) >= 5
    assert "mermaid" in (TASK_ROOT / "docs" / "milestones.md").read_text(encoding="utf-8").lower()
    assert set(TELEMETRY_FIELDS) <= set(ms["telemetry"]["fields"])


def test_run_telemetry() -> None:
    lines = (TASK_ROOT / "docs" / "run-telemetry.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    expected = {n["id"] for n in ms["milestones"]}
    assert {str(r["milestone_id"]) for r in rows} == expected
    for row in rows:
        for field in TELEMETRY_FIELDS:
            assert field in row, field
        assert isinstance(row["wait_ms"], (int, float)) and row["wait_ms"] >= 0
        assert isinstance(row["tokens_in"], int) and isinstance(row["tokens_out"], int)
        assert isinstance(row["agent_turns"], int)
        assert row["timestamp"] and row["started_at"] and row["finished_at"]


def test_mutation_report() -> None:
    report = json.loads((TASK_ROOT / "docs" / "mutation_report.json").read_text(encoding="utf-8"))
    assert report["mutants"] >= 5 and report["killed"] == report["mutants"] and report["kill_rate"] == 1.0
    assert all(r["status"] == "killed" for r in report["results"])
    assert len(report["results"]) == report["mutants"]


def test_audit_record() -> None:
    audit = json.loads((TASK_ROOT / "docs" / "audit_record.json").read_text(encoding="utf-8"))
    assert audit["task_id"] == "16973"
    trial = audit["model_trial"]
    assert trial["status"] == "completed"
    assert trial["model"] and trial["model"] != "to-be-recorded-before-delivery"
    assert isinstance(trial["tokens_in"], int) and trial["tokens_in"] > 0
    assert isinstance(trial["tokens_out"], int) and trial["tokens_out"] > 0
    assert trial["run_at"] and trial["result"] in {"passed", "failed", "partial"}
    checks = audit["anti_cheat"]["checks"]
    assert len(checks) >= 4
    assert audit["anti_cheat"]["status"] == "passed"
    assert all(c["passed"] is True for c in checks)
    assert audit["anti_cheat"]["audited_at"]


def test_sources_license() -> None:
    text = (TASK_ROOT / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    for kw in ("原创", "AI 训练", "授权", "许可", "不含任何真实生产数据"):
        assert kw in text, kw


def test_environment_reproducible() -> None:
    reqs = (TASK_ROOT / "environment" / "requirements.txt").read_text(encoding="utf-8")
    for pkg in ("pytest==", "PyYAML==", "ruff==", "mypy=="):
        assert pkg in reqs, pkg
    dockerfile = (TASK_ROOT / "environment" / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.12" in dockerfile
    ci = (TASK_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/run.sh" in ci and "scripts/audit_check.py" in ci


def test_docs_have_no_absolute_paths() -> None:
    for rel in ("docs/test-results.txt", "docs/reproduce.md", "README.md"):
        text = (TASK_ROOT / rel).read_text(encoding="utf-8")
        for prefix in ("workspace", "home", "Users"):
            assert ("/" + prefix + "/") not in text, rel


# -- solution behaviour ------------------------------------------------------
def test_attribution_healthy_path() -> None:
    records = [_click("e1", "k1", 1000.0), _conv("e2", "k1", 1100.0), _pb("e3", "k1", 1200.0, "ok", 0)]
    assert ad.diagnose(records, now=1200.0) == []


def test_same_timestamp_conversion_is_healthy() -> None:
    records = [_click("e1", "k1", 1000.0), _conv("e2", "k1", 1000.0)]
    assert ad.diagnose(records, now=1100.0) == []


def test_missing_conversion_and_grace_boundary() -> None:
    records = [_click("e1", "k1", 1000.0), _click("e2", "k2", 1000.0)]
    assert ad.diagnose(records, now=1000.0 + ad.CONVERSION_GRACE_SEC) == []
    findings = ad.diagnose(records, now=1000.0 + ad.CONVERSION_GRACE_SEC + 1)
    assert _codes(findings) == [("MISSING_CONVERSION", "e1"), ("MISSING_CONVERSION", "e2")]


def test_unattributed_and_clock_skew() -> None:
    records = [
        _click("e1", "k1", 1000.0),
        _conv("e2", "k1", 900.0),
        _conv("e3", "k9", 1100.0),
    ]
    findings = ad.diagnose(records, now=1200.0)
    assert _codes(findings) == [("CLOCK_SKEW", "e2"), ("UNATTRIBUTED", "e3")]


def test_attribution_window_boundary() -> None:
    assert ad.ATTRIBUTION_WINDOW_SEC == 604800.0  # 7 days, pinned by the task spec
    records = [
        _click("e1", "k1", 1000.0),
        _conv("e2", "k1", 1000.0 + 604800.0),
        _click("e3", "k2", 1000.0),
        _conv("e4", "k2", 1000.0 + 604800.0 + 1),
    ]
    findings = ad.diagnose(records, now=1000.0 + 604800.0 + 10)
    assert _codes(findings) == [("ATTRIBUTION_EXPIRED", "e4")]


def test_click_with_expired_conversion_is_not_missing() -> None:
    records = [_click("e1", "k1", 1000.0), _conv("e2", "k1", 1000.0 + ad.ATTRIBUTION_WINDOW_SEC + 5)]
    findings = ad.diagnose(records, now=1000.0 + ad.ATTRIBUTION_WINDOW_SEC + 100)
    assert _codes(findings) == [("ATTRIBUTION_EXPIRED", "e2")]


def test_postback_classification_and_duplicates() -> None:
    records = [
        _pb("p1", "k1", 100.0, "ok", 0),
        _pb("p2", "k1", 110.0, "ok", 0),
        _pb("p3", "k2", 120.0, "failed", 0),
        _pb("p4", "k3", 130.0, "failed", 2),
        _pb("p5", "k4", 140.0, "failed", 3),
    ]
    findings = ad.diagnose(records, now=500.0)
    assert _codes(findings) == [
        ("DUPLICATE_POSTBACK", "p2"),
        ("POSTBACK_EXHAUSTED", "p5"),
        ("POSTBACK_RETRYABLE", "p3"),
        ("POSTBACK_RETRYABLE", "p4"),
    ]


def test_three_ok_postbacks_yield_two_duplicates() -> None:
    records = [_pb("p1", "k1", 100.0, "ok", 0), _pb("p2", "k1", 110.0, "ok", 0), _pb("p3", "k1", 120.0, "ok", 0)]
    assert _codes(ad.diagnose(records, now=500.0)) == [("DUPLICATE_POSTBACK", "p2"), ("DUPLICATE_POSTBACK", "p3")]


def test_failed_postback_attempts_boundary() -> None:
    records = [_pb("p1", "k1", 10.0, "failed", 2), _pb("p2", "k2", 10.0, "failed", 3), _pb("p3", "k3", 10.0, "failed", 4)]
    assert _codes(ad.diagnose(records, now=100.0)) == [("POSTBACK_EXHAUSTED", "p2"), ("POSTBACK_EXHAUSTED", "p3"),
                                                        ("POSTBACK_RETRYABLE", "p1")]


def test_diagnose_is_pure_and_sorted() -> None:
    records = [_pb("p2", "k2", 10.0, "failed", 3), _conv("e5", "k9", 10.0), _click("e1", "k1", 1000.0),
               _click("e3", "k3", 1000.0), _conv("e2", "k1", 900.0), _pb("p1", "k1", 10.0, "failed", 1)]
    snapshot = json.dumps(records, sort_keys=True, ensure_ascii=False)
    first = ad.diagnose(records, now=5000.0)
    second = ad.diagnose(records, now=5000.0)
    assert json.dumps(records, sort_keys=True, ensure_ascii=False) == snapshot
    assert first == second
    assert [(f["event_id"], f["code"]) for f in first] == sorted((f["event_id"], f["code"]) for f in first)
    assert [f["code"] for f in first] == ["CLOCK_SKEW", "MISSING_CONVERSION", "UNATTRIBUTED",
                                           "POSTBACK_RETRYABLE", "POSTBACK_EXHAUSTED"]


def test_unknown_record_type_is_ignored() -> None:
    records = [{"event_id": "x1", "type": "impression", "click_id": "k1", "ts": 1.0}]
    assert ad.diagnose(records, now=10_000_000.0) == []


def test_plan_replay_idempotent_and_sorted() -> None:
    records = [
        _pb("p5", "k4", 140.0, "failed", 3),
        _pb("p3", "k2", 120.0, "failed", 2),
        _pb("p1", "k1", 100.0, "failed", 0),
        _pb("p2", "k1", 110.0, "ok", 0),
        _pb("p3", "k2", 120.0, "failed", 2),
    ]
    assert ad.plan_replay(records) == ["p1", "p3"]
    assert ad.plan_replay(records) == ad.plan_replay(list(records))
    assert ad.plan_replay([]) == []


def test_apply_replay_advances_attempts_without_mutating_input() -> None:
    records = [_pb("p1", "k1", 100.0, "failed", 1)]
    once = ad.apply_replay(records, now=500.0)
    assert records[0]["attempts"] == 1
    assert once[0]["attempts"] == 2 and once[0]["next_attempt_at"] == 500.0 and once[0]["replayed"] is True
    assert ad.diagnose(once, now=501.0)[0]["code"] == "POSTBACK_RETRYABLE"
    twice = ad.apply_replay(once, now=600.0)
    assert twice[0]["attempts"] == 3
    assert ad.diagnose(twice, now=601.0)[0]["code"] == "POSTBACK_EXHAUSTED"
    assert ad.plan_replay(twice) == []


def test_apply_replay_noop_returns_copies() -> None:
    records = [_click("e1", "k1", 1000.0), _pb("p1", "k1", 1100.0, "ok", 0), _pb("p2", "k1", 1200.0, "failed", 3)]
    out = ad.apply_replay(records, now=2000.0)
    assert out == records
    assert out is not records
    assert out[0] is not records[0]
    assert "replayed" not in out[1]


def test_budget_guard_boundaries() -> None:
    guard = ad.BudgetGuard(daily_budget_cents=10000, spent_cents=4000)
    assert guard.remaining_cents() == 6000
    assert guard.can_spend(6000) is True
    assert guard.can_spend(6001) is False
    assert guard.record_spend(6000) == 10000
    assert guard.remaining_cents() == 0
    with pytest.raises(ad.BudgetExceeded):
        guard.record_spend(1)
    assert guard.spent_cents == 10000
    with pytest.raises(ValueError):
        guard.can_spend(0)
    with pytest.raises(ValueError):
        ad.BudgetGuard(daily_budget_cents=-1)
    with pytest.raises(ValueError):
        ad.BudgetGuard(daily_budget_cents=100, spent_cents=-1)


def test_budget_guard_zero_and_bool_validation() -> None:
    zero = ad.BudgetGuard(daily_budget_cents=0)
    assert zero.remaining_cents() == 0
    assert zero.can_spend(1) is False
    with pytest.raises(ad.BudgetExceeded):
        zero.record_spend(1)
    with pytest.raises(ValueError):
        ad.BudgetGuard(daily_budget_cents=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ad.BudgetGuard(daily_budget_cents=100, spent_cents=True)  # type: ignore[arg-type]
    guard = ad.BudgetGuard(daily_budget_cents=100)
    with pytest.raises(ValueError):
        guard.can_spend(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        guard.record_spend(-5)


def test_budget_guard_spent_above_budget() -> None:
    guard = ad.BudgetGuard(daily_budget_cents=100, spent_cents=150)
    assert guard.remaining_cents() == 0
    assert guard.can_spend(1) is False
    with pytest.raises(ad.BudgetExceeded):
        guard.record_spend(1)
    assert guard.spent_cents == 150
