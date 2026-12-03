"""Operator-reviewed corrections pinned to a question's frozen bilingual content."""

import argparse
from contextlib import closing
import json
from pathlib import Path

from learning_contracts.review_quiz import ITEM, item_key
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
BUILT_INS = {item_key(_KNOWN_ERRATUM): ("flat-road-friction-v1", _FLAT_TURN)}


def corrections(db, items):
    keys = list(dict.fromkeys(map(item_key, items)))
    found = {key: BUILT_INS[key] for key in keys if key in BUILT_INS}
    if keys:
        for key, reason, replacement in db.execute(
                "SELECT fingerprint,reason,replacement FROM quiz_erratum WHERE fingerprint IN ("
                + ",".join("?" for _ in keys) + ")", keys):
            found[key] = (reason, json.loads(replacement))
    return found


def register(db, note_id, index, reason, replacement):
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 400 or validate(replacement, ITEM):
        raise ValueError("A valid bilingual replacement and specific correction reason are required")
    row = db.execute("SELECT items FROM web_quiz WHERE note_id=?", (note_id,)).fetchone()
    items = json.loads(row[0]) if row else []
    if not 0 <= index < len(items):
        raise ValueError("The frozen quiz item does not exist")
    original, revised = item_key(items[index]), item_key(replacement)
    if original == revised or corrections(db, [replacement]):
        raise ValueError("The replacement is identical or already withdrawn")
    db.execute("INSERT INTO quiz_erratum VALUES (?,?,?,?,?,?)",
               (original, note_id, index, reason.strip(), json.dumps(replacement, ensure_ascii=False), now()))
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
