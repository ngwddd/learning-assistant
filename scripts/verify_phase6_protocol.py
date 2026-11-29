"""Check the frozen Phase 6 recall protocol using synthetic cases only."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

PROTOCOL = "phase6-recall-v1"
WINDOWS = {"24h": (timedelta(hours=24), timedelta(hours=30)),
           "7d": (timedelta(days=7), timedelta(days=8))}
OUTCOMES = {"correct", "incorrect", "partial", "insufficient"}


def exclusion_flags(record):
    reasons = []
    if record["tested_at"] is None:
        reasons.append("missing")
    else:
        low, high = WINDOWS[record["window"]]
        if not low <= record["tested_at"] - record["baseline_at"] <= high:
            reasons.append("out_of_window")
    if record["exposure"] != "none_reported":
        reasons.append({"additional": "additional_contact", "unknown": "unknown_contact"}[record["exposure"]])
    if record["assisted"]:
        reasons.append("assisted")
    if not record["independent_review"]:
        reasons.append("unreviewed")
    return reasons


def classify(record):
    reasons = exclusion_flags(record)
    if reasons:
        return reasons[0]
    if record["outcome"] in OUTCOMES:
        return record["outcome"]
    raise ValueError("Unknown outcome")


def main():
    fixture = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "phase6_recall_v1.json"
    cases = json.loads(fixture.read_text(encoding="utf-8"))
    baseline = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = {window: Counter() for window in WINDOWS}
    for case in cases:
        record = {**case, "baseline_at": baseline,
                  "tested_at": baseline + timedelta(minutes=case["minutes"]) if case["minutes"] is not None else None}
        actual = classify(record)
        if actual != case["expected"]:
            raise AssertionError((case["id"], case["expected"], actual))
        if "flags" in case and exclusion_flags(record) != case["flags"]:
            raise AssertionError((case["id"], case["flags"], exclusion_flags(record)))
        rows[record["window"]][actual] += 1
    print(json.dumps({"protocol": PROTOCOL, "data": "synthetic", "cases": len(cases),
                      "windows": rows}, indent=2))


if __name__ == "__main__":
    main()
