"""Resolve an appealed frozen item from the local workspace operator console."""
import argparse
from contextlib import closing
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage.common import now, transaction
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
            candidate["reviews"].append({"item_id": i["id"], "action": decision, "reason": reason,
                                          "at": now(), "source": "local_operator"})
            exam_records.update(store.main, candidate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("workspace", "paper_id", "item_id"):
        parser.add_argument(field)
    parser.add_argument("decision", choices=("void", "uphold"))
    parser.add_argument("reason")
    args = parser.parse_args()
    if not args.reason.strip():
        parser.error("A review reason is required")
    with closing(Store(args.workspace)) as store, store.operation(), transaction(store.main, immediate=True):
        resolve(store, args.paper_id, args.item_id, args.decision, args.reason)
