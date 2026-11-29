"""Shared enforcement of pause and defer across study workbenches."""


def is_blocked(db, task, time):
    return bool(db.execute(
        "SELECT 1 FROM study_agenda WHERE id=? AND disposition IN ('skip','defer','pause') "
        "AND (until IS NULL OR until>?)", (task, time)).fetchone())
