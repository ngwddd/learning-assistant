"""Freeze and analyse a private, paired single-learner study. All times include an offset."""
import argparse
import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path


def instant(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Include the UTC offset")
    return parsed.astimezone(timezone.utc)


def freeze(plan):
    pairs = plan["pairs"]
    if plan["consent"] is not True or plan["data"] not in ("synthetic", "pilot_pseudonymous"):
        raise ValueError("Specify consent and data origin")
    if not pairs or len({p["id"] for p in pairs}) != len(pairs):
        raise ValueError("Use unique matched pairs")
    for pair in pairs:
        if len(pair["topics"]) != 2 or len(set(pair["topics"])) != 2:
            raise ValueError("Assign two distinct matched topics")
    instant(plan["frozen_at"])
    return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def report(plan, records, expected, as_of):
    if freeze(plan) != expected:
        raise ValueError("Plan differs from the pre-study digest")
    pairs = {p["id"]: p for p in plan["pairs"]}
    cells = {}
    for row in records:
        arm = row["arm"]
        pair = pairs[row["pair"]]
        cell = (pair["id"], arm)
        if arm not in ("baseline", "adaptive") or cell in cells:
            raise ValueError("Duplicate or unknown assignment")
        # Alternate topic assignment across matched pairs in frozen order.
        index = plan["pairs"].index(pair)
        if row["topic"] != pair["topics"][(index + int(arm == "adaptive")) % 2]:
            raise ValueError("Topic differs from frozen assignment")
        finished, tested = instant(row["learned_at"]), instant(row["tested_at"])
        if not instant(plan["frozen_at"]) <= finished < tested <= as_of:
            raise ValueError("Invalid observation chronology")
        cells[cell] = None
        if not timedelta(days=7) <= tested-finished < timedelta(days=8) or row["independent"] is not True:
            continue
        for metric in ("retention", "transfer"):
            earned, maximum = row[metric]
            if not all(type(n) is int for n in (earned, maximum)) or not 0 <= earned <= maximum or maximum <= 0:
                raise ValueError("Invalid scored measurement")
        if any(type(row[k]) not in (int, float) or not math.isfinite(row[k]) or row[k] < 0
               for k in ("minutes", "cost_usd")):
            raise ValueError("Invalid time or cost")
        cells[cell] = {k: 100 * row[k][0] / row[k][1] for k in ("retention", "transfer")}
        cells[cell].update(minutes=row["minutes"], cost_usd=row["cost_usd"])
    complete = [(cells[(p,"baseline")], cells[(p,"adaptive")]) for p in pairs
                if cells.get((p,"baseline")) and cells.get((p,"adaptive"))]
    return {"data": plan["data"], "planned_pairs": len(pairs), "complete_pairs": len(complete),
            "observed_arms": len(cells), "adaptive_minus_baseline": {
                k: sum(b[k]-a[k] for a,b in complete)/len(complete) if complete else None
                for k in ("retention","transfer","minutes","cost_usd")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--records", type=Path)
    parser.add_argument("--frozen-digest")
    args = parser.parse_args()
    load = lambda p: json.loads(p.read_text(encoding="utf8"))
    plan = load(args.plan)
    print(json.dumps(report(plan, load(args.records), args.frozen_digest, datetime.now(timezone.utc))
                     if args.records else {"digest": freeze(plan)}, indent=2))
