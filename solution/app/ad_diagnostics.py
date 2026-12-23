"""Ad conversion postback diagnostics, replay compensation and budget guard (Harbor task #16973).

Public API
----------
ATTRIBUTION_WINDOW_SEC, CONVERSION_GRACE_SEC, MAX_POSTBACK_ATTEMPTS
diagnose(records, now) -> list[dict[str, object]]
plan_replay(records) -> list[str]
apply_replay(records, now) -> list[dict[str, object]]
BudgetGuard, BudgetExceeded
"""
from __future__ import annotations

from typing import Any

ATTRIBUTION_WINDOW_SEC = 604800.0
CONVERSION_GRACE_SEC = 3600.0
MAX_POSTBACK_ATTEMPTS = 3


class BudgetExceeded(ValueError):
    """Raised when a spend would take the campaign over its daily budget."""


def _by_type(records: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [r for r in records if r.get("type") == kind]


def diagnose(records: list[dict[str, Any]], now: float) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    clicks = _by_type(records, "click")
    conversions = _by_type(records, "conversion")
    postbacks = _by_type(records, "postback")
    clicks_by_id = {str(c["click_id"]): c for c in clicks}
    conv_by_click: dict[str, list[dict[str, Any]]] = {}

    for conv in conversions:
        cid = str(conv["click_id"])
        conv_by_click.setdefault(cid, []).append(conv)
        click = clicks_by_id.get(cid)
        if click is None:
            findings.append({"code": "UNATTRIBUTED", "event_id": str(conv["event_id"]), "click_id": cid})
            continue
        delta = float(conv["ts"]) - float(click["ts"])
        if delta < 0:
            findings.append({"code": "CLOCK_SKEW", "event_id": str(conv["event_id"]), "click_id": cid})
        elif delta > ATTRIBUTION_WINDOW_SEC:
            findings.append({"code": "ATTRIBUTION_EXPIRED", "event_id": str(conv["event_id"]), "click_id": cid})

    for click in clicks:
        cid = str(click["click_id"])
        convs = conv_by_click.get(cid, [])
        if not convs and now - float(click["ts"]) > CONVERSION_GRACE_SEC:
            findings.append({"code": "MISSING_CONVERSION", "event_id": str(click["event_id"]), "click_id": cid})

    ok_seen: dict[str, int] = {}
    for pb in postbacks:
        cid = str(pb["click_id"])
        status = str(pb.get("status", "failed"))
        attempts = int(pb.get("attempts", 0))
        if status == "ok":
            ok_seen[cid] = ok_seen.get(cid, 0) + 1
            if ok_seen[cid] > 1:
                findings.append({"code": "DUPLICATE_POSTBACK", "event_id": str(pb["event_id"]), "click_id": cid})
        else:
            code = "POSTBACK_RETRYABLE" if attempts < MAX_POSTBACK_ATTEMPTS else "POSTBACK_EXHAUSTED"
            findings.append({"code": code, "event_id": str(pb["event_id"]), "click_id": cid})

    findings.sort(key=lambda f: (str(f["event_id"]), str(f["code"])))
    return findings


def plan_replay(records: list[dict[str, Any]]) -> list[str]:
    """Return failed postback event_ids that are still retryable, sorted and de-duplicated."""
    ids: set[str] = set()
    for pb in _by_type(records, "postback"):
        if str(pb.get("status", "failed")) != "ok" and int(pb.get("attempts", 0)) < MAX_POSTBACK_ATTEMPTS:
            ids.add(str(pb["event_id"]))
    return sorted(ids)


def apply_replay(records: list[dict[str, Any]], now: float) -> list[dict[str, object]]:
    """Return a copy of records where each retryable failed postback is re-attempted once."""
    pending = set(plan_replay(records))
    out: list[dict[str, object]] = []
    for rec in records:
        copy: dict[str, object] = dict(rec)
        if rec.get("type") == "postback" and str(rec["event_id"]) in pending:
            copy["attempts"] = int(rec.get("attempts", 0)) + 1
            copy["next_attempt_at"] = float(now)
            copy["replayed"] = True
        out.append(copy)
    return out


class BudgetGuard:
    def __init__(self, daily_budget_cents: int, spent_cents: int = 0) -> None:
        if not isinstance(daily_budget_cents, int) or isinstance(daily_budget_cents, bool) or daily_budget_cents < 0:
            raise ValueError("daily_budget_cents must be a non-negative int")
        if not isinstance(spent_cents, int) or isinstance(spent_cents, bool) or spent_cents < 0:
            raise ValueError("spent_cents must be a non-negative int")
        self.daily_budget_cents = daily_budget_cents
        self.spent_cents = spent_cents

    def remaining_cents(self) -> int:
        return max(0, self.daily_budget_cents - self.spent_cents)

    def can_spend(self, amount_cents: int) -> bool:
        if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
            raise ValueError("amount_cents must be a positive int")
        return self.spent_cents + amount_cents <= self.daily_budget_cents

    def record_spend(self, amount_cents: int) -> int:
        if not self.can_spend(amount_cents):
            raise BudgetExceeded(f"spend {amount_cents} would exceed budget {self.daily_budget_cents}")
        self.spent_cents += amount_cents
        return self.spent_cents
