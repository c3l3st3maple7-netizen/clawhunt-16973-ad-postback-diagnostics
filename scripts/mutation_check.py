#!/usr/bin/env python3
"""Mutation testing: apply 6 semantic mutants to the reference module and require every one to be killed."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE = "app/ad_diagnostics.py"
MUTANTS = [
    [
        "window_widened",
        "ATTRIBUTION_WINDOW_SEC = 604800.0",
        "ATTRIBUTION_WINDOW_SEC = 6048000.0"
    ],
    [
        "retry_inclusive",
        "code = \"POSTBACK_RETRYABLE\" if attempts < MAX_POSTBACK_ATTEMPTS else \"POSTBACK_EXHAUSTED\"",
        "code = \"POSTBACK_RETRYABLE\" if attempts <= MAX_POSTBACK_ATTEMPTS else \"POSTBACK_EXHAUSTED\""
    ],
    [
        "budget_off_by_one",
        "        return self.spent_cents + amount_cents <= self.daily_budget_cents",
        "        return self.spent_cents + amount_cents < self.daily_budget_cents"
    ],
    [
        "grace_boundary_inclusive",
        "        if not convs and now - float(click[\"ts\"]) > CONVERSION_GRACE_SEC:",
        "        if not convs and now - float(click[\"ts\"]) >= CONVERSION_GRACE_SEC:"
    ],
    [
        "duplicate_detection_off",
        "            if ok_seen[cid] > 1:",
        "            if ok_seen[cid] > 2:"
    ],
    [
        "clock_skew_boundary",
        "        if delta < 0:",
        "        if delta <= 0:"
    ]
]


def main() -> int:
    workdir = Path(sys.argv[1]).resolve()
    source = (workdir / MODULE).read_text(encoding="utf-8")
    killed = 0
    results = []
    for label, old, new in MUTANTS:
        if old not in source:
            results.append({"label": label, "status": "invalid", "reason": "pattern not found"})
            continue
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "work"
            shutil.copytree(workdir, copy)
            (copy / MODULE).write_text(source.replace(old, new, 1), encoding="utf-8")
            env = dict(os.environ)
            env["HARBOR_WORKDIR"] = str(copy)
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "tests/test_outputs.py", "-q", "-p", "no:cacheprovider",
                 "-k", "not telemetry and not audit and not mutation and not docs_have_no_absolute"],
                cwd=TASK_ROOT, env=env, capture_output=True, text=True,
            )
            is_killed = proc.returncode != 0
            killed += int(is_killed)
            results.append({"label": label, "status": "killed" if is_killed else "survived",
                            "returncode": proc.returncode})
    total = len(MUTANTS)
    report = {"mutants": total, "killed": killed, "kill_rate": round(killed / total, 3), "results": results}
    out = TASK_ROOT / "docs" / "mutation_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if killed == total else 1


if __name__ == "__main__":
    sys.exit(main())
