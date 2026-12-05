"""Resolve an appealed frozen item from the local workspace operator console."""
import argparse
from contextlib import closing
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage.common import now, transaction
from learning_services.exam_bank import retirement, retirement_log
from storage import exam_records
from store import Store


def resolve(store, paper_id, item_id, decision, reason):
    p = exam_records.paper(store.main, paper_id)
    if p["status"] != "scored" or not any(r["item_id"] == item_id and r["action"] == "appeal" for r in p["reviews"]):
        raise ValueError("Select an appealed item on a submitted paper")
    target = next(i for i in p["items"] if i["id"] == item_id)
    for row in store.main.execute("SELECT id FROM exam_paper WHERE track=?", (p["track"],)).fetchall():
        candidate = exam_records.paper(store.main, row[0])
        for i in candidate["items"]:
            if (i["fingerprint"], i["revision"]) != (target["fingerprint"], target["revision"]):
                continue
            if decision == "uphold" and candidate["id"] != paper_id:
                continue
            prior = next((entry for entry in reversed(candidate["reviews"]) if entry["item_id"] == i["id"]
                          and entry.get("source") == "local_operator"), {})
            if (prior.get("action"), prior.get("reason")) == (decision, reason):
                continue
            candidate["reviews"].append({"item_id": i["id"], "action": decision, "reason": reason,
                                          "at": now(), "source": "local_operator"})
            exam_records.update(store.main, candidate)


def reconcile_release(store):
    if not retirement_log():
        return 0
    ids = store.main.execute("SELECT id FROM exam_paper").fetchall()
    return sum(exam_records.apply_retirements(store.main, exam_records.paper(store.main, row[0]), retirement)
               for row in ids)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace")
    parser.add_argument("paper_id", nargs="?")
    parser.add_argument("item_id", nargs="?")
    parser.add_argument("decision", nargs="?", choices=("void", "uphold"))
    parser.add_argument("reason", nargs="?")
    parser.add_argument("--sync-release", action="store_true",
                        help="Persist all effective shipped decisions before rolling this workspace back.")
    args = parser.parse_args()
    fields = (args.paper_id, args.item_id, args.decision, args.reason)
    if args.sync_release:
        if any(fields):
            parser.error("--sync-release cannot be combined with an appeal decision")
    elif not all(fields) or not args.reason.strip():
        parser.error("paper_id, item_id, decision and a review reason are required")
    with closing(Store(args.workspace)) as store, store.operation(), transaction(store.main, immediate=True):
        if args.sync_release:
            print(f"Persisted release decisions: {reconcile_release(store)}")
        else:
            resolve(store, args.paper_id, args.item_id, args.decision, args.reason)
