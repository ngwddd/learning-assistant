"""Constrained connections for runtime data and explicitly privileged maintenance."""

from pathlib import Path
import sqlite3 as sql
from time import monotonic
from unicodedata import normalize
from answer_verification import width_fold


def connect(path, *, mode="rw", timeout=5):
    path = Path(path).absolute()
    sidecars = (path.with_name(path.name + suffix) for suffix in ("-wal", "-shm", "-journal"))
    if mode not in ("ro", "rw", "rwc") or path.resolve() != path or any(p.is_symlink() for p in sidecars):
        raise ValueError("SQLite requires a physical database path")
    db = sql.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=timeout)
    try:
        db.row_factory = sql.Row
        db.create_function("study_casefold", 1,
                           lambda value: normalize("NFC", width_fold(value).casefold()) if isinstance(value, str) else None,
                           deterministic=True)
        db.create_function("study_compact", 1, lambda text: "".join(width_fold(text).casefold().split())
                           if isinstance(text, str) else None, deterministic=True)
        db.execute("PRAGMA foreign_keys=ON")
        # JSON expression indexes require SQLite 3.45+ to run with trusted_schema disabled.
        if sql.sqlite_version_info >= (3, 45):
            db.execute("PRAGMA trusted_schema=OFF")
        if hasattr(db, "setconfig") and hasattr(sql, "SQLITE_DBCONFIG_DEFENSIVE"):
            db.setconfig(sql.SQLITE_DBCONFIG_DEFENSIVE, True)
        if mode == "ro":
            db.execute("PRAGMA query_only=ON")
        return db
    except BaseException:
        db.close()
        raise


def restrict(db, tables):
    """Limit runtime SQL to its data domain. Ownership is enforced by services."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') LIMIT 1").fetchone():
        raise sql.DatabaseError("Runtime database contains unexpected executable schema objects")
    operations = {sql.SQLITE_READ, sql.SQLITE_INSERT, sql.SQLITE_UPDATE, sql.SQLITE_DELETE}
    control = {sql.SQLITE_SELECT, sql.SQLITE_TRANSACTION, sql.SQLITE_SAVEPOINT, sql.SQLITE_RECURSIVE}
    readable_pragmas = {"schema_version", "quick_check", "integrity_check", "foreign_key_check"}
    prohibited = {"load_extension", "readfile", "writefile", "eval", "fts3_tokenizer"}

    def authorize(action, first, second, domain, source):
        allowed = (
            (
                action in operations and (domain == "main" or action == sql.SQLITE_READ and domain is None)
                and (first in tables or action == sql.SQLITE_READ and first == "sqlite_master")
                or action in control
                or action == sql.SQLITE_FUNCTION and second not in prohibited
                or action == sql.SQLITE_PRAGMA and (
                    first in readable_pragmas and second is None
                    or first in ("table_info", "foreign_key_list") and second in tables
                )
            )
        )
        return sql.SQLITE_OK if allowed else sql.SQLITE_DENY

    db.set_authorizer(authorize)
    if hasattr(db, "setlimit"):
        db.setlimit(sql.SQLITE_LIMIT_ATTACHED, 0)
        db.setlimit(sql.SQLITE_LIMIT_SQL_LENGTH, 128 * 1024)


def query_deadline(db, seconds):
    until = monotonic() + seconds
    db.set_progress_handler(lambda: int(monotonic() >= until), 10_000)
