"""Owner-scoped profile, privacy and session operations."""

from hashlib import sha256
from contextlib import closing
import json
from secrets import compare_digest, token_hex
from unicodedata import category
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from storage.security_gateway import connect, query_deadline

from . import account_export
from .auth_service import AuthError, denied

DEFAULTS = {"display_name": "", "locale": "zh", "timezone": "UTC",
            "draft_policy": "off", "revision": 0}
WRITE_FIELDS = {
    "/v1/profile/update": {"display_name", "locale", "timezone", "draft_policy", "revision"},
    "/v1/auth/session/revoke": {"session_id", "current_password"},
    "/v1/privacy/export": {"current_password"},
    "/v1/privacy/export-full": {"current_password"},
    "/v1/privacy/delete-request": {"current_password", "confirmation"},
    "/v1/privacy/cancel-delete": {"current_password"},
}
READ_ROUTES = {"/v1/profile/me", "/v1/privacy/settings", "/v1/auth/sessions"}


def active_session(db, session, now):
    return db.execute(
        "SELECT 1 FROM auth_sessions s JOIN users u ON u.id=s.user_id "
        "JOIN workspace_bindings b ON b.user_id=u.id WHERE s.token_digest=? AND u.id=? "
        "AND s.auth_version=u.auth_version AND u.auth_version=? AND b.workspace_key=? "
        "AND b.quota_policy=? AND u.status='active' AND u.must_change_password=0 "
        "AND s.idle_expires_at>? AND s.absolute_expires_at>?",
        (session.token_digest, session.user["id"], session.version, session.user["workspace_key"],
         session.user["quota_policy"], now, now),
    ).fetchone() is not None


def require_active(db, session, clock):
    if not active_session(db, session, int(clock())):
        raise denied()


def profile(db, user_id):
    row = db.execute("SELECT display_name,locale,timezone,draft_policy,revision FROM user_profile WHERE user_id=?",
                     (user_id,)).fetchone()
    request = db.execute("SELECT request_id,requested_at FROM data_requests WHERE user_id=?", (user_id,)).fetchone()
    return {**(dict(row) if row else DEFAULTS), "policy_version": 1,
            "deletion_request": dict(request) if request else None}


def _session_id(digest):
    return sha256(("session-management:" + digest).encode("ascii")).hexdigest()


def _sessions(db, session, now):
    return db.execute(
        "SELECT token_digest,created_at,last_seen_at,absolute_expires_at,device FROM auth_sessions "
        "WHERE user_id=? AND auth_version=? AND idle_expires_at>? AND absolute_expires_at>? "
        "ORDER BY last_seen_at DESC,rowid DESC",
        (session.user["id"], session.version, now, now),
    ).fetchall()


def read(service, session, path):
    with service.store.connect() as db:
        require_active(db, session, service.clock)
        if path == "/v1/auth/sessions":
            return {"sessions": [{"id": _session_id(row["token_digest"]),
                                  "device": row["device"], "current": row["token_digest"] == session.token_digest,
                                  **{key: row[key] for key in ("created_at", "last_seen_at", "absolute_expires_at")}}
                                 for row in _sessions(db, session, int(service.clock()))]}
        return profile(db, session.user["id"])


def _validate_profile(args):
    if (type(args["revision"]) is not int or args["revision"] < 0 or
            not all(isinstance(value, str) for key, value in args.items() if key != "revision")):
        raise ValueError("Invalid profile values")
    name, timezone = args["display_name"], args["timezone"]
    if (len(name) > 64 or any(category(char).startswith("C") for char in name) or
            args["locale"] not in ("zh", "en") or args["draft_policy"] not in ("off", "same_tab_explicit") or
            not 1 <= len(timezone) <= 80):
        raise ValueError("Invalid profile values")
    try:
        ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError):
        if timezone != "UTC":
            raise AuthError(400, "E_TIMEZONE", "Unsupported time zone") from None


def export_study(registry, session):
    workspace = registry.path(session.user["workspace_key"])
    queries = {
        "courses": "SELECT id,title,raw_goal,stage,created_at FROM session ORDER BY rowid DESC LIMIT 101",
        "attempts": "SELECT id,task_id,answer,created_at FROM attempt ORDER BY rowid DESC LIMIT 101",
        "notes": "SELECT id,question,answer,created_at FROM knowledge_note ORDER BY rowid DESC LIMIT 101",
        "materials": "SELECT material_id AS id,revision,title,content FROM learner_material_content ORDER BY rowid DESC LIMIT 101",
        "recall": "SELECT id,item_id,revision,answer,verdict,submitted_at FROM recall_event ORDER BY rowid DESC LIMIT 101",
        "practice": "SELECT * FROM practice_observation ORDER BY rowid DESC LIMIT 101",
        "assessments": "SELECT id,session_id,track,ended_at,answers,independent FROM exam_paper "
                       "WHERE status='scored' ORDER BY rowid DESC LIMIT 101",
    }
    exported, remaining = {}, 768_000
    with closing(connect(workspace / "data" / "study.db", mode="ro")) as db:
        query_deadline(db, 5)
        db.execute("BEGIN")
        if db.execute("SELECT 1 FROM exam_paper WHERE status='active' LIMIT 1").fetchone():
            raise AuthError(409, "E_EXPORT_ACTIVE_EXAM", "Finish the active exam to export learning data")
        for name, query in queries.items():
            records, truncated = [], False
            for row in db.execute(query):
                record = dict(row)
                length = len(json.dumps(record, ensure_ascii=False).encode())
                if len(records) == 100 or length > remaining:
                    truncated = True
                    break
                remaining -= length
                records.append(record)
            exported[name] = {"records": records, "truncated": truncated}
    return exported


def write(service, session, path, args, *, registry=None):
    uid = session.user["id"]
    now = int(service.clock())
    if path == "/v1/profile/update":
        _validate_profile(args)
        with service.store.connect(write=True) as db:
            require_active(db, session, service.clock)
            if profile(db, uid)["revision"] != args["revision"]:
                raise AuthError(409, "E_CONFLICT", "Profile revision changed")
            db.execute(
                "INSERT INTO user_profile VALUES (?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET "
                "display_name=excluded.display_name,locale=excluded.locale,timezone=excluded.timezone,"
                "draft_policy=excluded.draft_policy,revision=excluded.revision,updated_at=excluded.updated_at",
                (uid, args["display_name"].strip(), args["locale"], args["timezone"],
                 args["draft_policy"], args["revision"] + 1, now),
            )
            service.store.record(db, uid, "profile_update")
            return profile(db, uid)
    service.reauthenticate(session, args.get("current_password", ""))
    if path == "/v1/privacy/export-full":
        def identity():
            with service.store.connect() as db:
                db.execute("BEGIN")
                require_active(db, session, service.clock)
                return {"profile": profile(db, uid), "username": session.user["username"]}

        return account_export.collect(registry.path(session.user["workspace_key"]), identity, identity)
    study = export_study(registry, session) if path == "/v1/privacy/export" else None
    with service.store.connect(write=path != "/v1/privacy/export") as db:
        require_active(db, session, service.clock)
        if path == "/v1/privacy/export":
            return {"profile": profile(db, uid), "account": {"username": session.user["username"]}, "study": study}
        if path == "/v1/auth/session/revoke":
            for row in _sessions(db, session, now):
                if compare_digest(_session_id(row["token_digest"]), args["session_id"]):
                    db.execute("DELETE FROM auth_sessions WHERE token_digest=?", (row["token_digest"],))
                    service.store.record(db, uid, "session_revoke")
                    return {"revoked_current": row["token_digest"] == session.token_digest}
            raise AuthError(404, "E_NOTFOUND", "Session not found")
        if path == "/v1/privacy/delete-request":
            if args["confirmation"] != "DELETE":
                raise ValueError("Explicit deletion confirmation required")
            db.execute("INSERT OR IGNORE INTO data_requests VALUES (?,?,?)", (uid, token_hex(16), now))
            service.store.record(db, uid, "delete_request")
        else:
            db.execute("DELETE FROM data_requests WHERE user_id=?", (uid,))
            service.store.record(db, uid, "delete_cancel")
        return profile(db, uid)
