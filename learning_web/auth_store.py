"""Identity storage, deliberately separate from the learning workspace databases."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
from time import time


SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS users(
    id TEXT PRIMARY KEY, username TEXT NOT NULL, username_key TEXT UNIQUE NOT NULL,
    password_hash TEXT, status TEXT NOT NULL CHECK(status IN ('provisioning','active','disabled','pending_activation')),
    auth_version INTEGER NOT NULL DEFAULT 1, must_change_password INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, password_changed_at INTEGER, last_login_at INTEGER,
    CHECK(status!='active' OR password_hash IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS workspace_bindings(
    user_id TEXT PRIMARY KEY REFERENCES users(id), workspace_key TEXT UNIQUE NOT NULL,
    quota_policy TEXT NOT NULL CHECK(quota_policy IN ('default','unlimited')), created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions(
    token_digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), auth_version INTEGER NOT NULL,
    csrf_digest TEXT NOT NULL, created_at INTEGER NOT NULL, last_seen_at INTEGER NOT NULL,
    idle_expires_at INTEGER NOT NULL, absolute_expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_user_sessions ON auth_sessions(user_id);
CREATE INDEX IF NOT EXISTS auth_session_expiry ON auth_sessions(idle_expires_at);
CREATE TABLE IF NOT EXISTS auth_throttle(
    key TEXT PRIMARY KEY, count INTEGER NOT NULL, until INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_events(
    id INTEGER PRIMARY KEY, user_id TEXT REFERENCES users(id), event TEXT NOT NULL,
    success INTEGER NOT NULL, created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS legacy_imports(
    workspace_key TEXT PRIMARY KEY, user_id TEXT UNIQUE NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL CHECK(kind IN ('password','token')), imported_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_activation(
    user_id TEXT PRIMARY KEY REFERENCES users(id), digest TEXT NOT NULL, expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

USERS = "SELECT u.*, b.workspace_key, b.quota_policy FROM users u JOIN workspace_bindings b ON b.user_id=u.id"


def auth_path(root, configured=None):
    root = Path(root).absolute()
    path = Path(configured).absolute() if configured else root.parent / (root.name + "-auth") / "accounts.db"
    if path.resolve() != path or path.parent == root.parent or path.is_relative_to(root) or root.is_relative_to(path.parent):
        raise ValueError("Account DB requires its own directory outside the workspace root")
    return path


class AuthStore:
    def __init__(self, path):
        self.path = Path(path)
        sidecars = (self.path.with_name(self.path.name + extension) for extension in ("-wal", "-shm", "-journal"))
        if self.path.resolve() != self.path or any(file.is_symlink() for file in sidecars):
            raise ValueError("Account database must use its own physical path")

    @contextmanager
    def connect(self, *, mode="rw", write=False):
        db = sqlite3.connect(self.path.as_uri() + "?mode=" + mode, uri=True, timeout=2)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def initialize(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name != "nt":
            self.path.parent.chmod(0o700)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            if not self.ready():
                raise ValueError("Existing account DB is invalid or has an unsupported version") from None
            return
        os.close(fd)
        with self.connect() as db:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise ValueError("Account volume does not support SQLite WAL")
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
            db.execute("INSERT INTO schema_migrations VALUES (1,?)", (int(time()),))

    def ready(self):
        try:
            with self.connect() as db:
                return db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 1
        except (sqlite3.Error, OSError):
            return False

    def backup(self, destination):
        destination = Path(destination).absolute()
        if destination.resolve() != destination:
            raise ValueError("Backup destination must use a physical path")
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            target = AuthStore(destination)
            with self.connect(mode="ro") as db, target.connect() as copy:
                db.backup(copy)
                copy.execute("DELETE FROM auth_sessions")
                copy.execute("DELETE FROM auth_throttle")
                copy.execute("DELETE FROM auth_activation")
                copy.execute("DELETE FROM auth_settings WHERE key='csrf'")
                if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("Account backup integrity check failed")
        except BaseException:
            destination.unlink(missing_ok=True)
            raise

    @staticmethod
    def record(db, user_id, event, success=True):
        now = int(time())
        db.execute("INSERT INTO auth_events(user_id,event,success,created_at) VALUES (?,?,?,?)",
                   (user_id, event, int(success), now))
        db.execute("DELETE FROM auth_events WHERE created_at<?", (now - 30 * 86400,))
        db.execute("DELETE FROM auth_events WHERE id <= (SELECT max(id)-10000 FROM auth_events)")
