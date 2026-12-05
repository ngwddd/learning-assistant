"""Account provisioning and one-time legacy migration."""

from getpass import getpass
import json
import os
from pathlib import Path
import re
import shutil
import sys
from time import time
from uuid import uuid4
from secrets import token_urlsafe

from storage.workspace_lock import workspace_lock
from .auth_service import PUBLIC_FIELDS, digest, legacy_hash, new_password, username_key
from .auth_store import AUTH_VERSION, USERS
from .account_backup import backup_set
from .account_retention import RETENTION_SECONDS


def legacy_config():
    return (json.loads(os.environ.get("STUDY_WEB_PASSWORDS", "{}")),
            json.loads(os.environ.get("STUDY_WEB_CLIENTS", "{}")),
            frozenset(os.environ.get("STUDY_WEB_UNLIMITED_WORKSPACES", "").split()))


def legacy_entries(registry, passwords, tokens, unlimited):
    if not isinstance(passwords, dict) or not isinstance(tokens, dict) or passwords.keys() & tokens.keys():
        raise ValueError("Conflicting legacy workspace configuration")
    names = passwords.keys() | tokens.keys()
    if unlimited - names or len({username_key(name) for name in names}) != len(names):
        raise ValueError("Legacy quota or username conflict requires a manual mapping")
    if names and (not registry.ready(names) or shutil.disk_usage(registry.root).free < 1024**2):
        raise ValueError("An existing workspace is missing, unsafe, or the volume is full")
    seen = set()
    result = []
    for name in sorted(names):
        quota = "unlimited" if name in unlimited else "default"
        if name in passwords:
            result.append((name, quota, "password", legacy_hash(passwords[name])))
        else:
            token = tokens[name]
            if not isinstance(token, str) or not re.fullmatch(r"[!-~]{32,256}", token) or token in seen:
                raise ValueError("Invalid or duplicate legacy activation credential")
            seen.add(token)
            result.append((name, quota, "token", digest(token)))
    return result


def migrate_legacy(store, registry, passwords, tokens, unlimited, *, apply=False):
    entries = legacy_entries(registry, passwords, tokens, unlimited)
    summary = {"password_accounts": len(passwords), "activation_accounts": len(tokens), "already_imported": 0}
    if not store.path.exists() and not apply:
        return summary
    if not store.ready():
        raise ValueError("Initialize the account database before migration")
    with store.connect(write=apply) as db:
        for name, quota, kind, credential in entries:
            key = username_key(name)
            previous = db.execute(
                "SELECT m.kind,u.username_key FROM legacy_imports m JOIN users u ON u.id=m.user_id WHERE m.workspace_key=?",
                (name,)).fetchone()
            if previous:
                if (previous["kind"], previous["username_key"]) != (kind, key):
                    raise ValueError("Legacy configuration conflicts with an earlier migration")
                summary["already_imported"] += 1
                continue
            if db.execute(USERS + " WHERE u.username_key=? OR b.workspace_key=?", (key, name)).fetchone():
                raise ValueError("Legacy user or workspace would overlap an existing account")
            if apply:
                now, ident = int(time()), uuid4().hex
                encoded = credential if kind == "password" else None
                status = "active" if encoded else "pending_activation"
                db.execute("INSERT INTO users(id,username,username_key,password_hash,status,created_at,updated_at) "
                           "VALUES (?,?,?,?,?,?,?)", (ident, name, key, encoded, status, now, now))
                db.execute("INSERT INTO workspace_bindings VALUES (?,?,?,?)", (ident, name, quota, now))
                db.execute("INSERT INTO legacy_imports VALUES (?,?,?,?)", (name, ident, kind, now))
                if not encoded:
                    db.execute("INSERT INTO auth_activation VALUES (?,?,?)", (ident, credential, now + 72 * 3600))
                store.record(db, ident, "legacy_import")
    return summary


def _verified_preflight(store, registry, prefix, *, required):
    directory = os.environ.get("STUDY_AUTH_UPGRADE_BACKUPS")
    if not directory:
        if required:
            raise ValueError("Configure a verified backup destination before account or workspace migration")
        return None
    target = Path(directory) / (prefix + uuid4().hex)
    return backup_set(store, registry, target, rehearse=True)["manifest_sha256"]


def open_deployed_auth(store, registry, *, migrate, require_backup=False, create_empty=False):
    """Bootstrap once into a verified persistent layout, never recreate a lost identity DB."""
    store.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with workspace_lock(store.path.parent / ".auth-init.lock", timeout=10):
        def upgrade():
            if store.version() < AUTH_VERSION:
                digest = _verified_preflight(store, registry, "identity-v2-preflight-", required=require_backup)
                if digest:
                    print("Account migration backup verified:", digest, flush=True)
            store.upgrade()

        marker = store.path.parent / ".initialized"
        if marker.is_symlink():
            raise ValueError("Account initialization marker must be a regular file")
        if marker.exists():
            if not store.ready():
                raise ValueError("Account database missing or invalid after initialization")
            upgrade()
            return
        if not store.path.exists():
            if not migrate and not create_empty:
                raise ValueError("Account database not initialized. Run study-path-auth init or a verified legacy migration.")
            if migrate and not legacy_entries(registry, *legacy_config()):
                raise ValueError("No verified legacy accounts available to migrate")
            store.initialize()
        upgrade()
        if migrate:
            migrate_legacy(store, registry, *legacy_config(), apply=True)
        if not store.ready():
            raise ValueError("Account database initialization incomplete")
        marker.touch(mode=0o600, exist_ok=False)


def prepare_runtime_workspaces(store, registry, keys, *, require_backup=False):
    with workspace_lock(store.path.parent / ".auth-init.lock", timeout=10):
        pending = registry.unprepared(keys)
        if pending:
            digest = _verified_preflight(store, registry, "runtime-preflight-", required=require_backup)
            if digest:
                print("Workspace migration backup verified:", digest, flush=True)
            registry.prepare_existing(pending)


def _reject_deletion_hold(db, ident):
    if db.execute("SELECT 1 FROM auth_settings WHERE key=?", ("deletion_hold:" + ident,)).fetchone():
        raise ValueError("Account is frozen pending privacy retention review")


class AccountAdmin:
    def __init__(self, store, registry):
        self.store, self.registry = store, registry

    def add(self, username, password, quota="default"):
        key, ident, now = username_key(username), uuid4().hex, int(time())
        encoded = new_password(password, key)
        workspace = "ws-" + uuid4().hex
        if self.registry.path(workspace).exists():
            raise ValueError("Workspace allocation collided with an existing directory")
        with self.store.connect(write=True) as db:
            db.execute("INSERT INTO users(id,username,username_key,password_hash,status,created_at,updated_at,must_change_password) "
                       "VALUES (?,?,?,?,'provisioning',?,?,1)", (ident, username, key, encoded, now, now))
            db.execute("INSERT INTO workspace_bindings VALUES (?,?,?,?)", (ident, workspace, quota, now))
            self.store.record(db, ident, "provision")
        self.registry.provision(workspace)
        self.manage(username, "repair")
        return ident

    def list(self):
        with self.store.connect() as db:
            return [{key: row[key] for key in PUBLIC_FIELDS.split()} for row in db.execute(USERS + " ORDER BY username_key")]

    def deletion_requests(self):
        with self.store.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT u.username,d.request_id,d.requested_at,(s.key IS NOT NULL) AS approved,"
                "CASE WHEN s.key IS NOT NULL THEN u.updated_at END AS approved_at,"
                "CASE WHEN s.key IS NOT NULL THEN u.updated_at+? END AS eligible_at "
                "FROM data_requests d JOIN users u ON u.id=d.user_id "
                "LEFT JOIN auth_settings s ON s.key='deletion_hold:'||u.id "
                "ORDER BY d.requested_at,d.request_id", (RETENTION_SECONDS,))]

    def approve_deletion(self, username, request_id):
        """Freeze an account after a matching owner request, pending retention review."""
        key = username_key(username)
        with self.store.connect(write=True) as db:
            record = db.execute(
                "SELECT u.id,d.request_id FROM users u JOIN data_requests d ON d.user_id=u.id WHERE u.username_key=?",
                (key,)).fetchone()
            if not record or record["request_id"] != request_id:
                raise ValueError("Deletion request changed or does not exist")
            ident = record["id"]
            held = db.execute("INSERT OR IGNORE INTO auth_settings VALUES (?,?)",
                              ("deletion_hold:" + ident, request_id)).rowcount
            if held:
                db.execute("UPDATE users SET status='disabled',auth_version=auth_version+1,updated_at=? WHERE id=?",
                           (int(time()), ident))
                db.execute("DELETE FROM auth_sessions WHERE user_id=?", (ident,))
                db.execute("DELETE FROM auth_activation WHERE user_id=?", (ident,))
                self.store.record(db, ident, "delete_approved")

    def manage(self, username, action, value=None):
        key = username_key(username)
        encoded = new_password(value, key) if action == "reset-password" else None
        code = token_urlsafe(32) if action == "issue-activation" else None
        now = int(time())
        with self.store.connect() as db:
            user = db.execute(USERS + " WHERE username_key=?", (key,)).fetchone()
            if user:
                _reject_deletion_hold(db, user["id"])
            if action in ("enable", "issue-activation") and db.execute(
                    "SELECT 1 FROM auth_settings WHERE key='recovery_hold'").fetchone():
                raise ValueError("Recovered accounts require identity and usage reconciliation before activation")
        if not user:
            raise ValueError("Account does not exist")
        ident = user["id"]
        if action == "repair":
            if user["status"] != "provisioning":
                raise ValueError("Only interrupted provisioning can be repaired")
            self.registry.repair(user["workspace_key"])
        if action == "enable":
            if user["status"] != "disabled":
                raise ValueError("Only disabled accounts can be enabled")
            prepare_runtime_workspaces(self.store, self.registry, [user["workspace_key"]], require_backup=True)
        with self.store.connect(write=True) as db:
            current = db.execute("SELECT * FROM users WHERE id=?", (ident,)).fetchone()
            if current["auth_version"] != user["auth_version"] or current["status"] != user["status"]:
                raise ValueError("Account changed during the operation")
            _reject_deletion_hold(db, ident)
            status = current["status"]
            if action == "issue-activation":
                if status != "pending_activation":
                    raise ValueError("Only pending accounts can receive an activation code")
                db.execute("INSERT OR REPLACE INTO auth_activation VALUES (?,?,?)", (ident, digest(code), now + 72 * 3600))
            elif action == "set-quota":
                db.execute("UPDATE workspace_bindings SET quota_policy=? WHERE user_id=?", (value, ident))
            else:
                if action == "disable":
                    status = "disabled"
                    db.execute("DELETE FROM auth_activation WHERE user_id=?", (ident,))
                elif action in ("enable", "repair"):
                    if action == "enable" and status != "disabled":
                        raise ValueError("Only disabled accounts can be enabled")
                    status = "active" if current["password_hash"] else "pending_activation"
                elif action == "reset-password":
                    if status == "provisioning":
                        raise ValueError("Repair the workspace before setting its password")
                    status = "active" if status == "pending_activation" else status
                    db.execute("UPDATE users SET password_hash=?,password_changed_at=?,must_change_password=1 WHERE id=?",
                               (encoded, now, ident))
                    db.execute("DELETE FROM auth_activation WHERE user_id=?", (ident,))
                elif action != "revoke-sessions":
                    raise ValueError("Unknown account operation")
                db.execute("UPDATE users SET status=?,auth_version=auth_version+1,updated_at=? WHERE id=?",
                           (status, now, ident))
                db.execute("DELETE FROM auth_sessions WHERE user_id=?", (ident,))
            self.store.record(db, ident, action)
        return code


def prompt_password():
    if not sys.stdin.isatty():
        raise ValueError("A private interactive terminal is required for password entry")
    entered = getpass("New password: ")
    if entered != getpass("Confirm new password: "):
        raise ValueError("Passwords do not match")
    return entered
