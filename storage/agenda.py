"""Persist date-scoped budget overrides and query recorded study time."""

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


def save_daily_budget(db, begin, end, budget):
    db.execute("INSERT INTO meta VALUES ('agenda_daily_budget',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (_json({"begin": begin, "end": end, "budget": budget}),))


def daily_budget(db, begin, end):
    row = db.execute("SELECT value FROM meta WHERE key='agenda_daily_budget'").fetchone()
    override = _load(row[0], {}) if row else {}
    return override.get("budget") if override.get("begin") == begin and override.get("end") == end else None
