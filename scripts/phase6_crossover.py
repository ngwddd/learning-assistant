"""Freeze and analyse a private, paired single-learner study. All times include an offset."""
import argparse
import random
import re
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

if __package__:
    from .phase6_study import digest, timestamp
    from .verify_phase6_protocol import WINDOWS
else:
    from phase6_study import digest, timestamp
    from verify_phase6_protocol import WINDOWS

ARMS = ("baseline", "adaptive")
ENDPOINTS = ("immediate", *WINDOWS)
SHA256 = re.compile(r"[0-9a-f]{64}")


def assignments(plan):
    """Balance first-arm order and randomize topic assignment from the published seed."""
    pairs = plan["pairs"]
    rng = random.Random(plan.get("seed", 0))
    first = list(ARMS) * (len(pairs)//2) + ([rng.choice(ARMS)] if len(pairs) % 2 else [])
    rng.shuffle(first)
    result = {}
    for index, (pair, arm) in enumerate(zip(pairs, first)):
        topics = list(pair["topics"])
        if "seed" in plan:
            rng.shuffle(topics)
        elif index % 2:
            topics.reverse()
        result[pair["id"]] = {"arms": dict(zip(ARMS, topics)), "first_arm": arm}
    return result


def freeze(plan):
    pairs = plan["pairs"]
    if plan["consent"] is not True or plan["data"] not in ("synthetic", "pilot_pseudonymous"):
        raise ValueError("Specify consent and data origin")
    if not pairs or len({p["id"] for p in pairs}) != len(pairs):
        raise ValueError("Use unique matched pairs")
    topics = [topic for pair in pairs for topic in pair["topics"]]
    if any(len(pair["topics"]) != 2 for pair in pairs) or len(set(topics)) != len(topics):
        raise ValueError("Assign two distinct topics to each pair without reusing topics")
    timestamp(plan["frozen_at"])
    if plan["data"] == "pilot_pseudonymous" or plan.get("protocol") == "paired-v2":
        if len(pairs) < 2 or not re.fullmatch(r"[0-9a-f]{32}", plan.get("seed", "")):
            raise ValueError("Freeze a random seed and at least two pairs before collecting pilot data")
        for key in ("baseline_version", "adaptive_version", "model", "policy"):
            if not isinstance(plan.get(key), str) or not plan[key].strip():
                raise ValueError("Freeze the versions, model and teaching policy")
        for key in ("materials_digest", "rubric_digest"):
            if not SHA256.fullmatch(plan.get(key, "")):
                raise ValueError("Freeze material and scoring-rubric digests")
        forms = []
        for pair in pairs:
            if set(pair.get("forms", {})) != set(pair["topics"]):
                raise ValueError("Freeze test forms by topic")
            diagnostic = pair.get("diagnostic", {})
            if (not pair.get("matching_basis") or set(diagnostic) != set(pair["topics"]) or
                    not all(type(score) in (int, float) and 0 <= score <= 100 for score in diagnostic.values())):
                raise ValueError("Document prior knowledge and why the topics are comparable")
            for topic in pair["topics"]:
                tests = pair["forms"][topic]
                if set(tests) != set(ENDPOINTS) or not all(SHA256.fullmatch(form) for form in tests.values()):
                    raise ValueError("Pre-register distinct immediate, 24-hour and 7-day test forms")
                forms.extend(tests.values())
        if len(forms) != len(set(forms)):
            raise ValueError("Test forms must be distinct across pairs")
        for key in ("study_minutes", "time_tolerance_minutes", "mastery_min_pct"):
            if type(plan.get(key)) is not int or plan[key] <= 0:
                raise ValueError("Freeze study duration, tolerance and mastery threshold")
        if plan["mastery_min_pct"] > 100 or plan["time_tolerance_minutes"] >= plan["study_minutes"]:
            raise ValueError("Invalid mastery threshold or duration tolerance")
    return digest(plan)


def score_digest(row):
    # The blinded packet omits the course, study arm, timing and participant.
    fields = ("observation_id", "response_digest", "test_form", "retention", "transfer")
    return digest({key: row.get(key) for key in fields})


def seal_observations(plan, records, expected):
    if freeze(plan) != expected:
        raise ValueError("Plan differs from the pre-study digest")
    return digest({"plan_digest": expected,
                   "observations": [{k: v for k, v in row.items() if k != "reviews"} for row in records]})


def report(plan, records, expected, as_of, *, sealed=None):
    if freeze(plan) != expected:
        raise ValueError("Plan differs from the pre-study digest")
    if (plan["data"] == "pilot_pseudonymous" or sealed) and seal_observations(plan, records, expected) != sealed:
        raise ValueError("The pre-review observation digest is missing or does not match")
    pairs = {p["id"]: p for p in plan["pairs"]}
    pilot = plan["data"] == "pilot_pseudonymous" or plan.get("protocol") == "paired-v2"
    design = assignments(plan)
    cells, status, start_times, observations = {}, {}, {}, {}
    review_ids = set()
    for row in records:
        arm = row["arm"]
        pair = pairs[row["pair"]]
        endpoint = row.get("window", "7d")
        cell = (pair["id"], arm, endpoint)
        if arm not in ARMS or endpoint not in ENDPOINTS or cell in status:
            raise ValueError("Duplicate or unknown assignment")
        if row["topic"] != design[pair["id"]]["arms"][arm]:
            raise ValueError("Topic differs from frozen assignment")
        finished, tested = timestamp(row["learned_at"]), timestamp(row["tested_at"])
        if not timestamp(plan["frozen_at"]) <= finished < tested <= as_of:
            raise ValueError("Invalid observation chronology")
        if any(type(row[k]) not in (int, float) or not math.isfinite(row[k]) or row[k] < 0
               for k in ("minutes", "cost_usd")):
            raise ValueError("Invalid time or cost")
        if pilot:
            started = timestamp(row["started_at"])
            prior_start = start_times.setdefault(cell[:2], started)
            if prior_start != started or not timestamp(plan["frozen_at"]) <= started < finished:
                raise ValueError("Observation has inconsistent learning-session times")
            observed = observations.setdefault(cell[:2], (finished, row["minutes"], row["cost_usd"]))
            if observed != (finished, row["minutes"], row["cost_usd"]):
                raise ValueError("Repeat endpoints must reference one recorded learning session")
            if any(abs((finished-started).total_seconds()/60 - number) > plan["time_tolerance_minutes"]
                   for number in (plan["study_minutes"], row["minutes"])):
                status[cell] = "unequal_time"
                continue
            form = pair["forms"][row["topic"]][endpoint]
            reviews = row.get("reviews", [])
            review_id = row.get("observation_id", "")
            response = row.get("response_digest", "")
            basis = score_digest(row)
            if (row.get("test_form") != form or not re.fullmatch(r"[0-9a-f]{32}", review_id) or
                    review_id in review_ids or not SHA256.fullmatch(response) or len(reviews) != 2 or
                    len({r.get("reviewer") for r in reviews if re.fullmatch(r"[0-9a-f]{32}", r.get("reviewer", ""))}) != 2 or
                    not all(r.get("blinded") is True and r.get("score_digest") == basis for r in reviews)):
                status[cell] = "unreviewed"
                continue
            review_ids.add(review_id)
            if row.get("independence_basis") not in ("learner_attestation", "observer_attestation"):
                status[cell] = "independence_unverified"
                continue
            if row.get("external_study") != "none_reported":
                status[cell] = "additional_contact"
                continue
        low, high = WINDOWS.get(endpoint, (timedelta(0), timedelta(minutes=60)))
        if not low <= tested-finished < high or row["independent"] is not True:
            status[cell] = "assisted" if row["independent"] is not True else "out_of_window"
            continue
        for metric in ("retention", "transfer"):
            earned, maximum = row[metric]
            if not all(type(n) is int for n in (earned, maximum)) or not 0 <= earned <= maximum or maximum <= 0:
                raise ValueError("Invalid scored measurement")
        cells[cell] = {k: 100 * row[k][0] / row[k][1] for k in ("retention", "transfer")}
        mastery_seconds = None
        if pilot and row.get("mastered_at") is not None:
            mastered_at = timestamp(row["mastered_at"])
            if not started <= mastered_at <= finished or not SHA256.fullmatch(row.get("mastery_event_digest", "")):
                raise ValueError("Mastery time must reference an observed in-session event")
            mastery_seconds = (mastered_at - started).total_seconds()
        cells[cell].update(minutes=row["minutes"], cost_usd=row["cost_usd"],
                           time_to_mastery_seconds=mastery_seconds)
        status[cell] = "measured"
    for pair, design_row in design.items():
        if (pair, "baseline") in start_times and (pair, "adaptive") in start_times:
            first = design_row["first_arm"]
            second = ARMS[1 - ARMS.index(first)]
            if observations[pair, first][0] > start_times[pair, second]:
                raise ValueError("Observed order differs from frozen study order")
    endpoints = {}
    for window in ENDPOINTS:
        comparisons = []
        for pair in pairs:
            baseline, adaptive = (cells.get((pair, arm, window)) for arm in ARMS)
            if baseline is None or adaptive is None:
                continue
            delta = {key: adaptive[key]-baseline[key] if None not in (adaptive[key], baseline[key]) else None
                     for key in baseline}
            if pilot and not all(row["retention"] >= plan["mastery_min_pct"] for row in (baseline, adaptive)):
                delta["minutes"] = None
                delta["time_to_mastery_seconds"] = None
            diagnostic = pairs[pair].get("diagnostic", {})
            mapping = design[pair]["arms"]
            baseline_gap = (diagnostic[mapping["adaptive"]] - diagnostic[mapping["baseline"]]
                            if all(topic in diagnostic for topic in mapping.values()) else None)
            retention_gain = delta["retention"] - baseline_gap if baseline_gap is not None else None
            comparisons.append({"pair": pair, **delta, "baseline_retention_gap_pp": baseline_gap,
                                "adjusted_retention_gain_pp": retention_gain})
        means, ranges = {}, {}
        for metric in ("retention", "transfer", "minutes", "cost_usd",
                       "baseline_retention_gap_pp", "adjusted_retention_gain_pp", "time_to_mastery_seconds"):
            values = [r[metric] for r in comparisons if r[metric] is not None]
            means[metric] = sum(values)/len(values) if values else None
            ranges[metric] = [min(values), max(values)] if values else None
        endpoints[window] = {"complete_pairs": len(comparisons), "adaptive_minus_baseline": means,
                             "observed_pair_ranges": ranges, "pairs": comparisons}
    return {"data": plan["data"], "planned_pairs": len(pairs), "observed_arms": len({k[:2] for k in status}),
            "primary": "7d", "observed_pilot_cost_usd": sum(row[2] for row in observations.values()) if pilot else None,
            "complete_pairs": endpoints["7d"]["complete_pairs"],
            "adaptive_minus_baseline": endpoints["7d"]["adaptive_minus_baseline"], "endpoints": endpoints,
            "observations": [{"pair": pair, "arm": arm, "window": window,
                              "status": status.get((pair, arm, window), "missing")}
                             for pair in pairs for arm in ARMS for window in ENDPOINTS]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--records", type=Path)
    parser.add_argument("--frozen-digest")
    parser.add_argument("--seal", action="store_true", help="Seal unreviewed observations")
    parser.add_argument("--records-digest")
    args = parser.parse_args()
    load = lambda p: json.loads(p.read_text(encoding="utf8"))
    plan = load(args.plan)
    if args.records:
        rows = load(args.records)
        if args.seal:
            if any(row.get("reviews") for row in rows):
                parser.error("Seal observations before adding blind reviews")
            result = {"records_digest": seal_observations(plan, rows, args.frozen_digest)}
        else:
            result = report(plan, rows, args.frozen_digest, datetime.now(timezone.utc), sealed=args.records_digest)
    else:
        result = {"digest": freeze(plan), "assignments": assignments(plan)}
    print(json.dumps(result, indent=2))
