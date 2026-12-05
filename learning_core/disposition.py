"""Shared enforcement of pause and defer across study workbenches."""


def is_blocked(db, task, time, *, include_skip=True):
    return bool(db.execute(
        "SELECT 1 FROM study_agenda WHERE id=? AND disposition IN ('skip','defer','pause') "
        "AND (? OR disposition!='skip') AND (until IS NULL OR until>?)", (task, include_skip, time)).fetchone())
