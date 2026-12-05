"""Operator-reviewed corrections pinned to a question's frozen bilingual content."""

import argparse
from contextlib import closing
import json
from pathlib import Path

from learning_contracts.review_quiz import ITEM, item_key, validate_quiz
from storage.common import now
from store import Store
from validate import validate


def _choice(key, zh, en):
    return {"id": key, "zh": zh, "en": en}


_FLAT_TURN = {
    "zh": "自行车在水平路面做稳态转弯且不打滑时，哪一种真实力提供水平向心力？",
    "en": "A bicycle makes a steady turn on level ground without slipping. What real force provides its horizontal centripetal force?",
    "options": [_choice("a", "静摩擦力", "Static friction"), _choice("b", "支持力", "Normal force"),
                _choice("c", "重力", "Weight"), _choice("d", "离心力", "Centrifugal force")],
    "correct_id": "a",
    "explanation_zh": "水平路面的支持力竖直向上，重力竖直向下。向内的水平作用力来自轮胎与路面的静摩擦。",
    "explanation_en": "On level ground the normal force is vertical, as is gravity. The inward horizontal force is static friction at the tires.",
}
_KNOWN_ERRATUM = {
    "zh": "自行车在平路转弯时，什么提供向心力？", "en": "What provides centripetal force for a turning bicycle?",
    "options": [_choice("a", "支持力与重力的合力", "Normal force plus weight")], "correct_id": "a",
    "explanation_zh": "支持力有水平分量。", "explanation_en": "The normal force has a horizontal component.",
}
# The second fingerprint was verified against the frozen quiz from the production audit.
BUILT_INS = {key: ("flat-road-friction-v1", _FLAT_TURN) for key in (
    item_key(_KNOWN_ERRATUM), "3cd9333677cb79432284192c8eaee8869b8c83b65ed2955e48a9047ba6da7d26",
)}


def corrections(db, items):
    keys = {key for item in items for key in (item_key(item), item_key(item, legacy=True))}
    found = {}
    for item in items:
        current, old = item_key(item), item_key(item, legacy=True)
        if current in BUILT_INS or old in BUILT_INS:
            found[current] = BUILT_INS.get(current) or BUILT_INS[old]
    if keys:
        rows = db.execute(
            "SELECT e.reason,e.replacement,e.item_index,q.items FROM quiz_erratum e "
            "JOIN web_quiz q ON q.note_id=e.note_id WHERE e.fingerprint IN (" + ",".join("?" for _ in keys) + ")",
            tuple(keys))
        for reason, replacement, index, original in rows:
            current = item_key(json.loads(original)[index])
            if current in keys:
                found[current] = (reason, json.loads(replacement))
    if items:
        # An already opened repeat may hold a previous replacement, not the original.
        # Match frozen content (not translated titles alone) before applying a newer correction.
        candidates = {item_key(item) for item in items}
        for former, reason, latest in db.execute(
                "SELECT h.replacement,e.reason,e.replacement FROM quiz_erratum_history h "
                "JOIN quiz_erratum e ON e.fingerprint=h.fingerprint"):
            key = item_key(json.loads(former))
            if key in candidates:
                found.setdefault(key, (reason, json.loads(latest)))
    return found


def register(db, note_id, index, reason, replacement):
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 400 or validate(replacement, ITEM):
        raise ValueError("A valid bilingual replacement and specific correction reason are required")
    validate_quiz([replacement], {}, legacy=False)
    row = db.execute("SELECT items FROM web_quiz WHERE note_id=?", (note_id,)).fetchone()
    items = json.loads(row[0]) if row else []
    if not 0 <= index < len(items):
        raise ValueError("The frozen quiz item does not exist")
    original, revised = item_key(items[index]), item_key(replacement)
    old = item_key(items[index], legacy=True)
    row = db.execute("SELECT q.items,e.item_index FROM quiz_erratum e JOIN web_quiz q ON q.note_id=e.note_id "
                     "WHERE e.fingerprint=?", (old,)).fetchone()
    storage_key = old if row and item_key(json.loads(row[0])[row[1]]) == original else original
    previous = db.execute("SELECT reason,replacement,created_at FROM quiz_erratum WHERE fingerprint=?",
                          (storage_key,)).fetchone()
    if original == revised or corrections(db, [replacement]):
        raise ValueError("The replacement is identical or already withdrawn")
    encoded = json.dumps(replacement, ensure_ascii=False)
    if previous is None:
        db.execute("INSERT INTO quiz_erratum VALUES (?,?,?,?,?,?)",
                   (original, note_id, index, reason.strip(), encoded, now()))
    else:
        if item_key(json.loads(previous[1])) == revised:
            raise ValueError("The replacement is unchanged")
        db.execute("INSERT INTO quiz_erratum_history SELECT ?,COALESCE(MAX(version),0)+1,?,?,? "
                   "FROM quiz_erratum_history WHERE fingerprint=?", (storage_key, *previous, storage_key))
        db.execute("UPDATE quiz_erratum SET reason=?,replacement=?,created_at=? WHERE fingerprint=?",
                   (reason.strip(), encoded, now(), storage_key))
    return original


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--note", required=True)
    parser.add_argument("--question", type=int, required=True, help="1-based question number")
    parser.add_argument("--correction", type=Path, required=True, help="Private JSON with reason and replacement")
    args = parser.parse_args(argv)
    correction = json.loads(args.correction.read_text(encoding="utf8"))
    with closing(Store(args.workspace)) as store, store.operation(), store.main:
        print(register(store.main, args.note, args.question - 1, correction["reason"], correction["replacement"]))


if __name__ == "__main__":
    main()
