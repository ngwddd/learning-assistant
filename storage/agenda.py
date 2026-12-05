"""Persist date-scoped budget overrides and query recorded study time."""

from uuid import uuid4

from .common import _json, _load


def daily_minutes(db, observation_window, review_window):
    practice = db.execute(
        "SELECT COALESCE(SUM(json_extract(body,'$.actual_minutes')),0) FROM practice_observation "
        "WHERE occurred_at>=? AND occurred_at<?", observation_window).fetchone()[0]
    review = db.execute(
        "SELECT COALESCE(SUM(CASE WHEN a.elapsed_s>0 THEN (a.elapsed_s+59)/60 ELSE 5 END),0) "
        "FROM attempt a JOIN task t ON t.id=a.task_id WHERE t.kind='review' AND a.created_at>=? AND a.created_at<?",
        review_window).fetchone()[0]
    return practice, review


def save_daily_budget(db, begin, end, budget, local_day=None):
    db.execute("INSERT INTO meta VALUES ('agenda_daily_budget',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (_json({"begin": begin, "end": end, "budget": budget, "local_day": local_day}),))


def daily_budget(db, begin, end, local_day=None):
    row = db.execute("SELECT value FROM meta WHERE key='agenda_daily_budget'").fetchone()
    override = _load(row[0], {}) if row else {}
    if local_day and override.get("local_day") == local_day:
        return override.get("budget")
    return override.get("budget") if override.get("begin") == begin and override.get("end") == end else None


def cycle_slots(db, cycle_id):
    return db.execute("SELECT s.*,o.occurred_at,o.body AS observed FROM practice_slot s LEFT JOIN practice_observation o "
                      "ON o.slot_id=s.id WHERE s.cycle_id=? ORDER BY s.due_at,s.rowid", (cycle_id,))


def observation_time(db, ident):
    return db.execute("SELECT occurred_at FROM practice_observation WHERE slot_id=?", (ident,)).fetchone()


def changed_tasks(db, cycle_id):
    return db.execute("SELECT replaced,added FROM practice_cycle_change WHERE cycle_id=?", (cycle_id,))


def record_adjustment(db, cycle, at, goal, replaced, added):
    db.execute("INSERT INTO practice_cycle_change VALUES (?,?,?,?,?,?,?)",
               (uuid4().hex, cycle["id"], at, cycle["goal"], goal, _json(replaced), _json(added)))
