"""Build an owner-scoped, bounded snapshot of structured learning records."""

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from threading import BoundedSemaphore
from time import monotonic

from learning_contracts.review_quiz import item_key
from learning_services.quiz_corrections import corrections
from storage.security_gateway import connect, query_deadline, restrict
from storage.workspace_lock import workspace_lock
from store import STUDY_TABLES
from .auth_service import AuthError
from .workspace_layout import databases


_INTERNAL = {"meta", "web_receipt", "web_model_run", "quiz_prompt_fingerprint",
             "quiz_erratum", "quiz_erratum_history"}
_STUDY = STUDY_TABLES - _INTERNAL
_TEMPLATES = frozenset({"template", "tpl_review"})
_LIMIT_BYTES = 8 * 1024**2
_LIMIT_ROWS = 50_000
_EXPORTS = BoundedSemaphore(2)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _tables(db, allowed, charge):
    restrict(db, allowed)
    registered = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    result = {}
    for name in sorted(allowed & registered):
        rows = []
        # Names come from the application-owned allowlist, never from the request or the database.
        for row in db.execute(f'SELECT * FROM "{name}" ORDER BY rowid'):
            record = dict(row)
            charge(len(_canonical(record)) + 1, 1)
            rows.append(record)
        result[name] = rows
    return result


def _export_quiz_corrections(db, study, charge):
    # Keep internal registries out of the archive. Attach only the corrections a
    # learner would see for the frozen items included in this same snapshot.
    restrict(db, _STUDY | {"quiz_erratum", "quiz_erratum_history"})
    for table in ("web_quiz", "web_quiz_retest"):
        rows = study.get(table, ())
        for start in range(0, len(rows), 32):
            batch = [(row, json.loads(row["items"])) for row in rows[start:start + 32]]
            known = corrections(db, [item for _, items in batch for item in items])
            charge(0)
            for record, items in batch:
                retired = []
                for index, item in enumerate(items):
                    if match := known.get(item_key(item)):
                        reason, replacement = match
                        retired.append({"index": index, "retired": True, "reason": reason, "replacement": replacement})
                if retired:
                    charge(len(_canonical(retired)), len(retired))
                    record["corrections"] = retired


def collect(workspace, read_identity, assert_active):
    if not _EXPORTS.acquire(blocking=False):
        raise AuthError(429, "E_RATE_LIMIT", "Another export is in progress", retry=5)
    try:
        deadline = monotonic() + 8
        remaining_bytes, remaining_rows = _LIMIT_BYTES, _LIMIT_ROWS

        def charge(size, rows=0):
            nonlocal remaining_bytes, remaining_rows
            remaining_bytes -= size
            remaining_rows -= rows
            if remaining_bytes < 0 or remaining_rows < 0:
                raise AuthError(413, "E_EXPORT_LIMIT", "Structured export exceeds the download limit")
            if monotonic() >= deadline:
                raise AuthError(503, "E_BUSY", "Export did not finish in time", retry=5)

        study, templates = databases(workspace)
        with workspace_lock(study.parent / ".mcp.lock", timeout=2):
            account = read_identity()
            charge(len(_canonical(account)))
            captured = datetime.now(timezone.utc).isoformat()
            with closing(connect(study, mode="ro", timeout=1)) as main, \
                    closing(connect(templates, mode="ro", timeout=1)) as tpl:
                query_deadline(main, 6)
                query_deadline(tpl, 6)
                main.execute("BEGIN")
                tpl.execute("BEGIN")
                if main.execute("SELECT 1 FROM exam_paper WHERE status='active' LIMIT 1").fetchone():
                    raise AuthError(409, "E_EXPORT_ACTIVE_EXAM", "Finish the active exam to export learning data")
                study_records = _tables(main, _STUDY, charge)
                _export_quiz_corrections(main, study_records, charge)
                records = {"identity": account, "study": study_records, "templates": _tables(tpl, _TEMPLATES, charge)}
        manifest = {section: sha256(_canonical(value)).hexdigest() for section, value in records.items()}
        charge(0)
        assert_active()
        return {"format": "learning-assistant-owner-v1", "captured_at": captured,
                "section_sha256": manifest, "records": records,
                "scope": "structured owner records; excludes authentication, operational state and original files"}
    finally:
        _EXPORTS.release()
