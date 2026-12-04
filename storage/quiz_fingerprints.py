"""Per-inquiry exact quiz prompt fingerprints for indexed history checks."""

import json

from problem_identity import fingerprint, quiz_fingerprint


def fingerprints(items, *, include_legacy=False):
    prompts = {item[lang] for item in items for lang in ("zh", "en")}
    current = {quiz_fingerprint(prompt) for prompt in prompts}
    if include_legacy:
        current.update(fingerprint(prompt) for prompt in prompts)
    return current


def remember(db, note_id, items):
    db.executemany("INSERT OR IGNORE INTO quiz_prompt_fingerprint VALUES (?,?)",
                   ((note_id, digest) for digest in fingerprints(items, include_legacy=True)))


def has_previous(db, note_id, items):
    return any(db.execute("SELECT 1 FROM quiz_prompt_fingerprint WHERE note_id=? AND digest=?",
                          (note_id, digest)).fetchone() for digest in fingerprints(items))


def backfill(db):
    if db.execute("SELECT 1 FROM meta WHERE key='quiz_prompt_fingerprint_v2'").fetchone():
        return
    for table in ("web_quiz", "web_quiz_retest"):
        for note_id, items in db.execute("SELECT note_id,items FROM " + table):
            remember(db, note_id, json.loads(items))
    db.execute("INSERT OR IGNORE INTO meta VALUES ('quiz_prompt_fingerprint_v1','1'),('quiz_prompt_fingerprint_v2','1')")
