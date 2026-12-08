"""SQLite reads and mutations for versioned memory items and recall attempts."""

import json

from errors import ToolError
from storage.common import _json, _load, nid, now


def _read(db, ident):
    row = db.execute("SELECT i.*, c.front,c.back,c.kind,c.tag,c.hint FROM memory_item i "
                     "JOIN memory_content c ON c.item_id=i.id AND c.revision=i.revision WHERE i.id=?",
                     (str(ident),)).fetchone()
    if row is None:
        raise ToolError("E_NOTFOUND", "记忆项不存在")
    result = dict(row)
    result["source"] = json.loads(result["source"])
    return result

def complete_course_deck(db, path_id, code, lesson_digest, expected):
    """Reuse an unchanged lesson deck and keep earlier attempts attached to it."""
    rows = db.execute(
        "SELECT i.batch,c.front,c.back,c.kind FROM memory_item i JOIN memory_content c "
        "ON c.item_id=i.id AND c.revision=i.revision "
        "WHERE i.state IN ('active','quick','paused','archived') AND json_extract(i.source,'$.origin')='course_lesson' "
        "AND json_extract(i.source,'$.path_id')=? AND json_extract(i.source,'$.node_code')=? "
        "AND json_extract(i.source,'$.lesson_digest')=? ORDER BY i.rowid DESC", (path_id, code, lesson_digest))
    decks = {}
    for row in rows:
        decks.setdefault(row["batch"], set()).add((row["front"], row["back"], row["kind"]))
    return next((batch for batch, cards in decks.items() if cards == expected), None)


def supersede(db, item, *, include_pending=True):
    eligible = "(verdict='pending' OR status='open')" if include_pending else "status='open'"
    db.execute("UPDATE recall_event SET verdict='superseded',status='finished' WHERE item_id=? AND revision=? "
               f"AND {eligible}", (item["id"], item["revision"]))


def recently_exposed_cards(db, since, until):
    """Only feedback that returned an answer counts, not merely opening a prompt."""
    return db.execute(
        "SELECT DISTINCT c.front,c.back,c.kind FROM recall_event e JOIN memory_content c "
        "ON c.item_id=e.item_id AND c.revision=e.revision WHERE e.answer_shown_at BETWEEN ? AND ?",
        (since, until))


def mark_answer_shown(db, ident, at):
    db.execute("UPDATE recall_event SET answer_shown_at=? WHERE id=?", (at, ident))


def supersede_open_recall(db, ident):
    db.execute("UPDATE recall_event SET status='finished',verdict='superseded' WHERE id=? AND status='open'", (ident,))


def item_revisions(db, batch):
    if batch:
        return db.execute(
            "WITH RECURSIVE selected(id) AS (SELECT id FROM memory_item WHERE batch=? UNION "
            "SELECT i.id FROM memory_item i JOIN selected s ON i.merged_into=s.id) "
            "SELECT id,revision,state,merged_into FROM memory_item WHERE id IN (SELECT id FROM selected)", (batch,))
    return db.execute("SELECT id,revision,state,merged_into FROM memory_item")

def schedule(db, item, direction):
    return db.execute("SELECT * FROM memory_schedule WHERE item_id=? AND revision=? AND direction=?",
                      (item["id"], item["revision"], direction)).fetchone()

def pending_recall(db):
    return {(row[0], row[1], row[2]) for row in db.execute(
        "SELECT e.item_id,e.revision,e.direction FROM recall_event e "
        "JOIN memory_item i ON i.id=e.item_id AND i.revision=e.revision "
        "WHERE e.verdict='pending' AND i.state<>'archived'")}


def due_candidates(db, time, *, forecast=False):
    schedules = {(r["item_id"], r["revision"], r["direction"]): r for r in db.execute("SELECT * FROM memory_schedule")}
    started = {(r[0], r[1], r[2]) for r in db.execute(
        "SELECT item_id,revision,direction FROM recall_event WHERE status='open' AND mode='long'")}
    sql = ("SELECT i.id,i.batch,i.title,i.revision,i.hold_until,i.snooze_until,c.kind FROM memory_item i "
           "JOIN memory_content c ON c.item_id=i.id AND c.revision=i.revision "
           "WHERE i.state='active' AND (i.hold_until IS NULL OR i.hold_until>?)")
    if not forecast:
        sql += " AND (i.snooze_until IS NULL OR i.snooze_until<=?)"
    return schedules, started, db.execute(sql, (time,) if forecast else (time, time))


def pending_review(db, ident):
    event = db.execute("SELECT * FROM recall_event WHERE id=? AND verdict='pending'", (ident,)).fetchone()
    if event:
        item = _read(db, event["item_id"])
        if item["state"] != "archived" and item["revision"] == event["revision"]:
            return event, item
    raise ToolError("E_CONFLICT", "回忆已复核或记忆内容已更新")


def recent_recall_seconds(db):
    return db.execute("SELECT AVG((strftime('%s',submitted_at)-strftime('%s',started_at))) FROM "
                          "(SELECT started_at,submitted_at FROM recall_event WHERE submitted_at IS NOT NULL "
                          "AND verdict NOT IN ('skipped','superseded') ORDER BY rowid DESC LIMIT 50) "
                          "WHERE (strftime('%s',submitted_at)-strftime('%s',started_at)) BETWEEN 1 AND 600").fetchone()[0]


def recorded_recall(db, begin, end):
    return db.execute("SELECT COALESCE(SUM(CASE WHEN elapsed BETWEEN 1 AND 600 THEN elapsed ELSE 0 END),0), "
                                 "SUM(CASE WHEN elapsed NOT BETWEEN 1 AND 600 THEN 1 ELSE 0 END) FROM "
                                 "(SELECT strftime('%s',submitted_at)-strftime('%s',started_at) elapsed FROM recall_event "
                                 "WHERE mode='long' AND verdict NOT IN ('skipped','superseded') AND submitted_at>=? AND submitted_at<?)",
                                 (begin, end)).fetchone()


def aligned_recall_rows(db, sid, path_id):
    """Read the latest exact event per current card revision and direction."""
    bindings = db.execute(
        "SELECT body FROM eval WHERE session_id=? AND kind='course_recall_alignment' "
        "AND json_extract(body,'$.path_id')=? ORDER BY rowid DESC", (sid, path_id))
    by_revision = {}
    for row in bindings:
        source = _load(row[0], {})
        by_revision.setdefault((source["item_id"], source["revision"]), source)
    if not by_revision:
        return
    rows = db.execute(
        "SELECT i.id AS item_id,i.revision,i.state,c.front,c.back,c.kind,"
        "e.id AS event_id,e.direction,e.verdict,e.submitted_at,e.assurance "
        "FROM memory_item i JOIN memory_content c ON c.item_id=i.id AND c.revision=i.revision "
        "JOIN recall_event e ON e.item_id=i.id AND e.revision=i.revision AND e.status='finished' "
        "AND e.assistance='none' AND e.assurance='exact' AND e.verdict IN ('correct','miss') "
        "WHERE json_extract(i.source,'$.path_id')=? AND i.state IN ('quick','active','paused') "
        "ORDER BY julianday(e.submitted_at) DESC,e.rowid DESC", (path_id,))
    seen = set()
    for row in rows:
        key = (row["item_id"], row["revision"], row["direction"])
        binding = by_revision.get(key[:2])
        if binding and key not in seen:
            seen.add(key)
            yield dict(row), binding

def record_course_contact(db, ident, revision, channel):
    row = db.execute("SELECT source FROM memory_item WHERE id=?", (ident,)).fetchone()
    source = _load(row[0], {}) if row else {}
    if not all(source.get(field) for field in ("session_id", "path_id", "node_code")):
        return
    body = {"path_id": source["path_id"], "node_code": source["node_code"],
            "card_id": ident, "card_revision": revision, "channel": channel}
    db.execute("INSERT INTO eval(id,session_id,kind,body,created_at) VALUES(?,?,'knowledge_contact',?,?)",
               (nid("e"), source["session_id"], _json(body), now()))


def update_card_tag(db, ident, revision, tag):
    db.execute("UPDATE memory_content SET tag=? WHERE item_id=? AND revision=?", (tag, ident, revision))


def active_memory_peers(db, ident, kind):
    return db.execute("SELECT i.id,i.title,i.revision,c.front,c.back FROM memory_item i "
                      "JOIN memory_content c ON c.item_id=i.id AND c.revision=i.revision "
                      "WHERE i.id<>? AND i.state<>'archived' AND c.kind=? ORDER BY i.rowid DESC", (ident, kind))


def memory_hold_deadlines(db, time):
    return dict(db.execute("SELECT id,until FROM study_agenda WHERE id LIKE 'memory:%' "
                           "AND disposition IN ('skip','defer','pause') AND until>?", (time,)))


def recent_bidirectional_prompts(db, since, until, exclude_event):
    return db.execute(
        "SELECT DISTINCT e.direction,c.front,c.back FROM recall_event e JOIN memory_content c "
        "ON c.item_id=e.item_id AND c.revision=e.revision "
        "WHERE e.started_at BETWEEN ? AND ? AND e.id<>? AND c.kind='bidirectional'",
        (since, until, exclude_event))


def recall_record(db, ident):
    return db.execute("SELECT * FROM recall_event WHERE id=?", (ident,)).fetchone()
