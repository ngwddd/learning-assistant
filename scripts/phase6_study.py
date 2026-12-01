"""Prepare blinded review packets and aggregate evidence for the opt-in local pilot."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re

if __package__:
    from .verify_phase6_protocol import PROTOCOL, WINDOWS, classify, exclusion_flags
else:
    from verify_phase6_protocol import PROTOCOL, WINDOWS, classify, exclusion_flags

RUBRICS = Path(__file__).resolve().parents[1] / "docs" / "phase6-pilot-rubrics-v2.json"
LONGITUDINAL = "phase6-longitudinal-v2"
STAGES = ("baseline", "immediate")
DATA_TYPES = {"synthetic", "pilot_pseudonymous"}
ARMS = {"control", "intervention"}


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("A timezone is required for every timestamp")
    return parsed


def unique(rows, label):
    records = {}
    for row in rows:
        ident = row["id"]
        if not isinstance(ident, str) or not re.fullmatch(r"[a-f0-9]{32}", ident) or ident in records:
            raise ValueError(f"{label} requires distinct opaque 32-character IDs")
        records[ident] = row
    return records


def allocation(roster, seed):
    """Replay a stratified allocation from a precommitted seed and roster."""
    strata = defaultdict(list)
    for row in roster:
        if not isinstance(row.get("stratum"), str) or not row["stratum"].strip():
            raise ValueError("Every participant requires a declared stratum")
        strata[row["stratum"]].append(row["id"])
    arms = {}
    for stratum, members in strata.items():
        order = sorted(members, key=lambda ident: digest([seed, stratum, ident]))
        offset = int(digest([seed, stratum]), 16) % 2
        for index, ident in enumerate(order):
            arms[ident] = ("control", "intervention")[(index + offset) % 2]
    return arms


def validate_longitudinal(plan, rubrics, participants, slots):
    design = plan["allocation"]
    if (design["method"] != "stratified-hash-v1" or not design["stratification_basis"].strip()
            or not re.fullmatch(r"[a-f0-9]{32}", design["seed"])):
        raise ValueError("Record the allocation method, seed and stratification basis")
    assigned = allocation(participants.values(), design["seed"])
    if any(row["arm"] != assigned[ident] for ident, row in participants.items()):
        raise ValueError("Group assignment differs from reproducible allocation")
    minutes = plan["immediate_window_minutes"]
    if type(minutes) is not int or not 0 < minutes < 1440:
        raise ValueError("Freeze a positive immediate test window shorter than one day")
    ids = [{"id": ident} for ident in slots]
    for slot in slots.values():
        forms = [rubrics["items"][slot[key]]["family"] for key in ("baseline_item", "immediate_item", "item")]
        if len(set(forms)) != 1 or len({slot[k] for k in ("baseline_item", "immediate_item", "item")}) != 3:
            raise ValueError("Use three distinct forms of the same skill family")
        ids.extend({"id": slot[stage + "_id"]} for stage in STAGES)
    if unique(ids, "blinded measurement").keys() & participants.keys():
        raise ValueError("Measurement identifiers must be independent of learner identifiers")


def freeze_plan(plan, rubrics):
    if plan["protocol"] not in {PROTOCOL, LONGITUDINAL} or plan["data"] not in DATA_TYPES:
        raise ValueError("Unsupported study protocol or dataset")
    frozen = timestamp(plan["frozen_at"])
    participants = unique(plan["participants"], "planned participants")
    if not participants or any(row["arm"] not in ARMS for row in participants.values()):
        raise ValueError("The plan requires participants with valid arms")
    slots = unique(plan["slots"], "scheduled observations")
    if plan["protocol"] == LONGITUDINAL:
        validate_longitudinal(plan, rubrics, participants, slots)
    families = set()
    for slot in slots.values():
        item, baseline = (rubrics["items"][slot[key]] for key in ("item", "baseline_item"))
        pair = (slot["participant"], item["family"])
        if (slot["participant"] not in participants or slot["window"] not in WINDOWS or pair in families
                or item["family"] != baseline["family"] or slot["item"] == slot["baseline_item"]):
            raise ValueError("Schedule one distinct pair of baseline and recall forms per learner and skill family")
        if timestamp(slot["window_closes_at"]) < frozen + WINDOWS[slot["window"]][1]:
            raise ValueError("Scheduled recall window cannot close before the protocol allows")
        families.add(pair)
    if {slot["participant"] for slot in slots.values()} != participants.keys():
        raise ValueError("Each planned participant needs a scheduled observation")
    return digest({"plan": plan, "rubrics": rubrics})


def seal_records(data, plan, rubrics, plan_digest):
    actual = freeze_plan(plan, rubrics)
    if actual != plan_digest:
        raise ValueError("The study plan or rubric changed after freezing")
    if data["data"] != plan["data"] or data["protocol"] != plan["protocol"]:
        raise ValueError("The record and study plan describe different datasets")
    cases, reviewers = prepare(data, rubrics, plan)
    seal = digest({"plan_digest": plan_digest, "records": {key: value for key, value in data.items() if key != "reviews"}})
    return seal, cases, reviewers


def prepare(data, rubrics, plan):
    if data["protocol"] not in {PROTOCOL, LONGITUDINAL} or data["data"] not in DATA_TYPES:
        raise ValueError("Unsupported study protocol or dataset")
    participants = unique(data["participants"], "participants")
    reviewers = unique(data["reviewers"], "reviewers")
    if participants.keys() & reviewers.keys():
        raise ValueError("Separate learner and reviewer rosters are required")
    teachers = set(data["teaching_staff"])
    planned = unique(plan["participants"], "planned participants")
    slots = unique(plan["slots"], "scheduled observations")
    observations = unique(data["observations"], "observations")
    if slots.keys() & (participants.keys() | reviewers.keys() | teachers):
        raise ValueError("Observation IDs must not identify a participant, reviewer or teacher")
    if not observations.keys() <= slots.keys() or participants.keys() != planned.keys():
        raise ValueError("Observation or learner is outside the frozen schedule")
    for ident, participant in participants.items():
        if participant["arm"] != planned[ident]["arm"]:
            raise ValueError("Participant group differs from the frozen allocation")
        if type(participant["consented"]) is not bool or type(participant["withdrawn"]) is not bool:
            raise ValueError("Consent and withdrawal must be explicit booleans")
    frozen = timestamp(plan["frozen_at"])
    sealed = timestamp(data["sealed_at"])
    if sealed < frozen:
        raise ValueError("Records cannot be sealed before plan freeze")
    cases = {}
    for ident, slot in slots.items():
        participant = participants[slot["participant"]]
        item = rubrics["items"][slot["item"]]
        entry = observations.get(ident)
        case = {"arm": participant["arm"], "window": slot["window"], "sealed_at": sealed}
        if not participant["consented"] or participant["withdrawn"]:
            if entry:
                raise ValueError("Remove observations for participants who withdrew or did not consent")
            cases[ident] = {**case, "status": "withdrawn" if participant["withdrawn"] else "no_consent"}
            continue
        if sealed < timestamp(slot["window_closes_at"]):
            raise ValueError("Seal the records after scheduled recall windows close")
        if not entry:
            cases[ident] = {**case, "status": "missing_record"}
            continue
        if any(entry[key] != slot[key] for key in ("participant", "item", "window")):
            raise ValueError("Observation does not match the frozen schedule")
        baseline = timestamp(entry["baseline_at"])
        if not max(frozen, timestamp(participant["consented_at"])) <= baseline <= sealed:
            raise ValueError("Baseline must follow plan freeze and consent and precede sealing")
        if sealed < baseline + WINDOWS[slot["window"]][1]:
            raise ValueError("Observed baseline puts the recall window beyond the seal time")
        tested = timestamp(entry["tested_at"]) if entry["tested_at"] else None
        if tested is None and not entry.get("missing_reason"):
            raise ValueError("Missing observation requires a reason")
        if type(entry["assisted"]) is not bool or entry["exposure"] not in {"none_reported", "unknown", "additional"}:
            raise ValueError("Invalid study exposure or assistance")
        if tested is not None and (not entry["answer"].strip() or not baseline <= tested <= sealed):
            raise ValueError("Observed attempt requires an answer and timestamp at or after baseline")
        packet = {"id": entry["id"], "item": entry["item"], "rubric_version": rubrics["version"],
                  "prompt": item["prompt"], "criteria": item["criteria"], "answer": entry.get("answer", "")}
        packet["evidence_digest"] = digest(packet)
        cases[entry["id"]] = {**case, "packet": packet,
                              "baseline_at": baseline, "tested_at": tested,
                              "assisted": entry["assisted"], "exposure": entry["exposure"]}
    if plan["protocol"] == LONGITUDINAL:
        add_measurements(plan, rubrics, slots, observations, cases, reviewers.keys() | teachers)
    return cases, set(reviewers) - teachers


def add_measurements(plan, rubrics, slots, observations, cases, staff):
    for ident, slot in slots.items():
        delayed = cases[ident]
        sealed = delayed["sealed_at"]
        entry = observations.get(ident, {})
        prior = delayed.get("baseline_at")
        if prior and prior + WINDOWS[slot["window"]][1] > timestamp(slot["window_closes_at"]):
            raise ValueError("Frozen closing time must cover the full actual baseline window")
        if delayed.get("tested_at") and delayed["tested_at"] > timestamp(slot["window_closes_at"]):
            raise ValueError("Actual delayed observation exceeds the frozen deadline")
        for stage in STAGES:
            measurement = slot[stage + "_id"]
            if measurement in staff:
                raise ValueError("Blind measurement IDs cannot identify staff")
            case = {"arm": delayed["arm"], "window": stage, "sealed_at": sealed, "pair": ident}
            record = entry.get(stage)
            if not record:
                cases[measurement] = {**case, "status": delayed.get("status", "missing_record")}
                continue
            observed = timestamp(record["tested_at"])
            if stage == "immediate":
                ended = timestamp(entry["learning_ended_at"])
                allowed = timedelta(minutes=plan["immediate_window_minutes"])
                if not prior < ended <= observed <= ended + allowed:
                    raise ValueError("Immediate test must follow study within the frozen interval")
            if (stage == "baseline" and observed != prior
                    or observed > sealed or stage == "immediate" and observed >= prior + WINDOWS[slot["window"]][0]
                    or delayed.get("tested_at") and observed > delayed["tested_at"]):
                raise ValueError("Baseline, immediate and delayed observations must follow their scheduled order")
            if not record["answer"].strip() or type(record["assisted"]) is not bool:
                raise ValueError("A stage requires an actual answer and an explicit assistance record")
            item_id = slot[stage + "_item"]
            item = rubrics["items"][item_id]
            packet = {"id": measurement, "item": item_id, "rubric_version": rubrics["version"],
                      "prompt": item["prompt"], "criteria": item["criteria"], "answer": record["answer"]}
            packet["evidence_digest"] = digest(packet)
            cases[measurement] = {**case, "tested_at": observed, "packet": packet, "assisted": record["assisted"]}
        delayed["pair"] = ident


def review_outcome(entry, rubric):
    criteria = entry["checks"]
    if criteria.keys() != rubric.keys() or any(value not in {"pass", "fail", "insufficient"} for value in criteria.values()):
        raise ValueError("Review checks must match the frozen criterion IDs")
    if not entry["reason"].strip():
        raise ValueError("Review requires an evidence note")
    grades = set(criteria.values())
    if "insufficient" in grades:
        return "insufficient"
    if grades == {"pass"}:
        return "correct"
    return "partial" if "pass" in grades else "incorrect"


def summarize(cases, reviewers, reviews):
    assessed = defaultdict(dict)
    for review in reviews:
        case = cases.get(review["observation"])
        if case is None or "packet" not in case:
            raise ValueError("Review does not refer to an active planned observation")
        packet = case["packet"]
        reviewer = review["reviewer"]
        if (case["tested_at"] is None or timestamp(review["reviewed_at"]) < case["sealed_at"]
                or reviewer not in reviewers or review.get("blinded") is not True
                or review["rubric_version"] != packet["rubric_version"]
                or review["evidence_digest"] != packet["evidence_digest"]):
            raise ValueError("Review is not bound to the completed blinded observation")
        votes = assessed[packet["id"]]
        if reviewer in votes:
            raise ValueError("Only one review per reviewer and observation")
        votes[reviewer] = (review_outcome(review, packet["criteria"]), tuple(sorted(review["checks"].items())))
    paired = defaultdict(dict)
    longitudinal = any("pair" in case for case in cases.values())
    windows = (*STAGES, *WINDOWS) if longitudinal else WINDOWS
    groups = {arm: {window: {"scheduled": 0, "measured": 0, "outcomes": Counter(), "flags": Counter()}
                    for window in windows} for arm in sorted(ARMS)}
    for ident, case in cases.items():
        summary = groups[case["arm"]][case["window"]]
        summary["scheduled"] += 1
        if "status" in case:
            status = case["status"]
            summary["outcomes"][status] += 1
            summary["flags"][status] += 1
            continue
        votes = set(assessed[ident].values())
        eligible = len(assessed[ident]) >= 2 and len(votes) == 1
        record = {**case, "independent_review": eligible, "outcome": next(iter(votes))[0] if eligible else "missing"}
        if case["window"] in STAGES:
            flags = []
            if case["assisted"]:
                flags.append("assisted")
            if not eligible:
                flags.append("unreviewed")
        else:
            flags = exclusion_flags(record)
        if len(votes) > 1:
            flags.append("review_disagreement")
        summary["measured"] += int(not flags)
        summary["outcomes"][flags[0] if flags else record["outcome"]] += 1
        summary["flags"].update(flags)
        if longitudinal and not flags:
            paired[case["pair"]][case["window"]] = record["outcome"]
    if longitudinal:
        for arm in groups.values():
            for window in ("immediate", *WINDOWS):
                arm[window]["paired_with_baseline"] = Counter()
        for ident, grades in paired.items():
            if "baseline" in grades:
                for window in ("immediate", *WINDOWS):
                    if window in grades:
                        transitions = groups[cases[ident]["arm"]][window]["paired_with_baseline"]
                        transitions[f"{grades['baseline']}->{grades[window]}"] += 1
    return groups


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["allocate", "freeze", "seal", "blind", "report"])
    parser.add_argument("plan", type=Path, help="Private schedule fixed before the baseline")
    parser.add_argument("--records", type=Path, help="Private pseudonymous observations")
    parser.add_argument("--plan-digest", help="Digest copied from the pre-baseline freeze record")
    parser.add_argument("--records-digest", help="Digest copied from the pre-review seal record")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    rubric_file = RUBRICS.with_name("phase6-pilot-rubrics-v3.json") if plan["protocol"] == LONGITUDINAL else RUBRICS
    rubrics = json.loads(rubric_file.read_text(encoding="utf-8"))
    if args.mode == "allocate":
        if plan["protocol"] != LONGITUDINAL:
            parser.error("Allocation requires phase6-longitudinal-v2")
        members = unique(plan["participants"], "participants")
        for ident, arm in allocation(members.values(), plan["allocation"]["seed"]).items():
            members[ident]["arm"] = arm
        freeze_plan(plan, rubrics)
        output = plan
    elif args.mode == "freeze":
        output = {"plan_digest": freeze_plan(plan, rubrics)}
    else:
        if not args.records or not args.plan_digest:
            parser.error("--records and --plan-digest are required")
        dataset = json.loads(args.records.read_text(encoding="utf-8"))
        seal, cases, reviewers = seal_records(dataset, plan, rubrics, args.plan_digest)
        if args.mode == "seal":
            if dataset.get("reviews"):
                parser.error("Seal observations before adding reviews")
            output = {"plan_digest": args.plan_digest, "records_digest": seal}
        else:
            if seal != args.records_digest:
                parser.error("The pre-review record digest is missing or does not match")
            if args.mode == "blind":
                output = sorted((case["packet"] for case in cases.values() if case.get("tested_at")),
                                key=lambda row: row["id"])
            else:
                output = {"protocol": plan["protocol"], "data": dataset["data"], "rubric_version": rubrics["version"],
                          "rubric_digest": digest(rubrics), "plan_digest": args.plan_digest, "records_digest": seal,
                          "arms": summarize(cases, reviewers, dataset.get("reviews", []))}
    if args.mode == "report":
        # Count only paired baseline / day-seven observations accepted by blinded reviewers.
        gains = {}
        for arm, windows in output["arms"].items():
            transitions = windows["7d"].get("paired_with_baseline", {})
            n = sum(transitions.values())
            delta = 0
            for transition, count in transitions.items():
                before, after = transition.split("->")
                delta += count * (int(after == "correct") - int(before == "correct"))
            gains[arm] = {"paired": n, "gain_pp": round(100 * delta / n, 2) if n else None}
        valid = all(row["paired"] for row in gains.values())
        output["day_seven"] = {"groups": gains, "difference_in_gain_pp": round(
            gains["intervention"]["gain_pp"] - gains["control"]["gain_pp"], 2) if valid else None,
            "evidence": "synthetic" if dataset["data"] == "synthetic" else "paired_pilot" if valid else "pending"}
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
