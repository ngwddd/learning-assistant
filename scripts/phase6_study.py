"""Prepare blinded review packets and aggregate evidence for the opt-in local pilot."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re

if __package__:
    from .verify_phase6_protocol import PROTOCOL, WINDOWS, classify, exclusion_flags
else:
    from verify_phase6_protocol import PROTOCOL, WINDOWS, classify, exclusion_flags

RUBRICS = Path(__file__).resolve().parents[1] / "docs" / "phase6-pilot-rubrics-v1.json"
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


def prepare(data, rubrics):
    if data["protocol"] != PROTOCOL or data["data"] not in DATA_TYPES:
        raise ValueError("Unsupported study protocol or dataset")
    participants = unique(data["participants"], "participants")
    reviewers = unique(data["reviewers"], "reviewers")
    if participants.keys() & reviewers.keys():
        raise ValueError("Separate learner and reviewer rosters are required")
    teachers = set(data["teaching_staff"])
    cases = {}
    scheduled = set()
    for entry in unique(data["observations"], "observations").values():
        item = rubrics["items"][entry["item"]]
        participant = participants[entry["participant"]]
        if participant["arm"] not in ARMS:
            raise ValueError("Unknown study arm")
        if type(participant["consented"]) is not bool or type(participant["withdrawn"]) is not bool:
            raise ValueError("Consent and withdrawal must be explicit booleans")
        if not participant["consented"] or participant["withdrawn"]:
            continue
        slot = (entry["participant"], entry["item"], entry["window"])
        if entry["window"] not in WINDOWS or slot in scheduled:
            raise ValueError("Unknown window or duplicate learner/item/window")
        scheduled.add(slot)
        baseline = timestamp(entry["baseline_at"])
        if timestamp(participant["consented_at"]) > baseline:
            raise ValueError("Study baseline precedes consent")
        tested = timestamp(entry["tested_at"]) if entry["tested_at"] else None
        if tested is None and not entry.get("missing_reason"):
            raise ValueError("Missing observation requires a reason")
        if type(entry["assisted"]) is not bool or entry["exposure"] not in {"none_reported", "unknown", "additional"}:
            raise ValueError("Invalid study exposure or assistance")
        if tested is not None and (not entry["answer"].strip() or tested < baseline):
            raise ValueError("Observed attempt requires an answer and timestamp at or after baseline")
        packet = {"id": entry["id"], "item": entry["item"], "rubric_version": rubrics["version"],
                  "prompt": item["prompt"], "criteria": item["criteria"], "answer": entry.get("answer", "")}
        packet["evidence_digest"] = digest(packet)
        cases[entry["id"]] = {"packet": packet, "arm": participant["arm"], "window": entry["window"],
                              "baseline_at": baseline, "tested_at": tested,
                              "assisted": entry["assisted"], "exposure": entry["exposure"]}
    return cases, set(reviewers) - teachers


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
        if case is None:
            continue
        packet = case["packet"]
        reviewer = review["reviewer"]
        if (case["tested_at"] is None or timestamp(review["reviewed_at"]) < case["tested_at"]
                or reviewer not in reviewers or review.get("blinded") is not True
                or review["rubric_version"] != packet["rubric_version"]
                or review["evidence_digest"] != packet["evidence_digest"]):
            raise ValueError("Review is not bound to the completed blinded observation")
        votes = assessed[packet["id"]]
        if reviewer in votes:
            raise ValueError("Only one review per reviewer and observation")
        votes[reviewer] = review_outcome(review, packet["criteria"])
    groups = {arm: {window: {"scheduled": 0, "measured": 0, "outcomes": Counter(), "flags": Counter()}
                    for window in WINDOWS} for arm in sorted(ARMS)}
    for ident, case in cases.items():
        votes = set(assessed[ident].values())
        eligible = len(assessed[ident]) >= 2 and len(votes) == 1
        record = {**case, "independent_review": eligible, "outcome": next(iter(votes)) if eligible else "missing"}
        flags = exclusion_flags(record)
        if len(votes) > 1:
            flags.append("review_disagreement")
        summary = groups[case["arm"]][case["window"]]
        summary["scheduled"] += 1
        summary["measured"] += int(not flags)
        summary["outcomes"][classify(record)] += 1
        summary["flags"].update(flags)
    return groups


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["blind", "report"])
    parser.add_argument("input", type=Path, help="Pseudonymous JSON held outside the repository")
    args = parser.parse_args()
    dataset = json.loads(args.input.read_text(encoding="utf-8"))
    rubrics = json.loads(RUBRICS.read_text(encoding="utf-8"))
    cases, reviewers = prepare(dataset, rubrics)
    if args.mode == "blind":
        output = sorted((case["packet"] for case in cases.values() if case["tested_at"]), key=lambda row: row["id"])
    else:
        output = {"protocol": PROTOCOL, "data": dataset["data"], "rubric_version": rubrics["version"],
                  "rubric_digest": digest(rubrics), "arms": summarize(cases, reviewers, dataset.get("reviews", []))}
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
