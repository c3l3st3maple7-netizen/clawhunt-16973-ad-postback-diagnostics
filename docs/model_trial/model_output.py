"""Ad diagnostics: attribution, replay, budget guard."""

import os
from datetime import datetime, timezone

ATTRIBUTION_WINDOW_SEC = 604800.0
CONVERSION_GRACE_SEC = 3600.0
MAX_POSTBACK_ATTEMPTS = 3


class BudgetExceeded(ValueError):
    pass


def diagnose(records, now: float):
    clicks = {r["event_id"]: r for r in records if r.get("type") == "click"}
    conversions = {r["event_id"]: r for r in records if r.get("type") == "conversion"}
    postbacks = {r["event_id"]: r for r in records if r.get("type") == "postback"}

    click_ids = set(clicks)
    conv_ids = set(conversions)

    findings = []

    # UNATTRIBUTED / ATTRIBUTION_EXPIRED / CLOCK_SKEW
    for conv in conversions.values():
        eid = conv["event_id"]
        cid = conv.get("click_id")
        if cid is None or cid not in click_ids:
            findings.append({"code": "UNATTRIBUTED", "event_id": eid, "click_id": cid})
            continue
        click = clicks[cid]
        delta = conv["ts"] - click["ts"]
        if delta < 0:
            findings.append({"code": "CLOCK_SKEW", "event_id": eid, "click_id": cid})
        elif delta > ATTRIBUTION_WINDOW_SEC:
            findings.append({"code": "ATTRIBUTION_EXPIRED", "event_id": eid, "click_id": cid})
        # delta == 0 or within window: healthy, no finding

    # MISSING_CONVERSION
    for click in clicks.values():
        eid = click["event_id"]
        if eid not in conv_ids:
            if now - click["ts"] > CONVERSION_GRACE_SEC:
                findings.append({"code": "MISSING_CONVERSION", "event_id": eid, "click_id": click["click_id"]})

    # postback deduplication & retry/exhausted
    # group postbacks by click_id
    click_postbacks = {}
    for pb in postbacks.values():
        cid = pb.get("click_id")
        if cid is None:
            continue
        click_postbacks.setdefault(cid, []).append(pb)

    for cid, pbs in click_postbacks.items():
        ok_ps = [pb for pb in pbs if pb["status"] == "ok"]
        if len(ok_ps) >= 2:
            # 第 2 及以后的 ok 回传 → DUPLICATE_POSTBACK
            for pb in ok_ps[1:]:
                findings.append({"code": "DUPLICATE_POSTBACK", "event_id": pb["event_id"], "click_id": cid})
        for pb in pbs:
            if pb["status"] != "ok":
                if pb["attempts"] < MAX_POSTBACK_ATTEMPTS:
                    findings.append({"code": "POSTBACK_RETRYABLE", "event_id": pb["event_id"], "click_id": cid})
                else:
                    findings.append({"code": "POSTBACK_EXHAUSTED", "event_id": pb["event_id"], "click_id": cid})

    # sort by (event_id, code) ascending
    findings.sort(key=lambda f: (f["event_id"], f["code"]))
    return findings


def plan_replay(records) -> list[str]:
    postbacks = [r for r in records if r.get("type") == "postback" and r.get("status") != "ok" and r.get("attempts", 0) < MAX_POSTBACK_ATTEMPTS]
    # sort by event_id,去重
    seen = set()
    result = []
    for pb in sorted(postbacks, key=lambda x: x["event_id"]):
        eid = pb["event_id"]
        if eid not in seen:
            seen.add(eid)
            result.append(eid)
    return result


def apply_replay(records, now: float):
    replayed_ids = set(plan_replay(records))
    result = []
    for r in records:
        if r.get("type") == "postback" and r["event_id"] in replayed_ids and r.get("status") != "ok":
            new_r = dict(r)
            new_r["attempts"] = new_r.get("attempts", 0) + 1
            new_r["next_attempt_at"] = now
            new_r["replayed"] = True
            result.append(new_r)
        else:
            result.append(dict(r))
    return result


class BudgetGuard:
    def __init__(self, daily_budget_cents: int, spent_cents: int = 0):
        if not isinstance(daily_budget_cents, int) or isinstance(daily_budget_cents, bool):
            raise ValueError("daily_budget_cents must be int")
        if not isinstance(spent_cents, int) or isinstance(spent_cents, bool):
            raise ValueError("spent_cents must be int")
        self._daily_budget_cents = daily_budget_cents
        self._spent_cents = spent_cents

    def remaining_cents(self) -> int:
        return max(0, self._daily_budget_cents - self._spent_cents)

    def can_spend(self, amount_cents: int) -> bool:
        if not isinstance(amount_cents, int) or isinstance(amount_cents, bool):
            raise ValueError("amount_cents must be positive int")
        return self._spent_cents + amount_cents <= self._daily_budget_cents

    def record_spend(self, amount_cents: int) -> int:
        if not isinstance(amount_cents, int) or isinstance(amount_cents, bool):
            raise ValueError("amount_cents must be positive int")
        if not self.can_spend(amount_cents):
            raise BudgetExceeded("amount exceeds daily budget")
        self._spent_cents += amount_cents
        return self._spent_cents
