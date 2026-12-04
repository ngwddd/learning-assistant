"""Password authentication and revocable, workspace-bound browser sessions."""

from dataclasses import dataclass
from functools import lru_cache
from hashlib import pbkdf2_hmac, sha256
from hmac import compare_digest, digest as hmac_digest
import os
from pathlib import Path
import re
from secrets import token_hex, token_urlsafe
from threading import BoundedSemaphore
from time import time
from unicodedata import normalize

from errors import ToolError
from .auth_store import USERS


ROUNDS = 600_000
USER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_.-]{1,30})[A-Za-z0-9]\Z")
WORKSPACE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,62})\Z")
SECRET = re.compile(r"[A-Za-z0-9_-]{43}\Z")
MIN_PASSWORD_LENGTH = 15


def password_minimum():
    try:
        minimum = int(os.getenv("STUDY_AUTH_MIN_PASSWORD_LENGTH", str(MIN_PASSWORD_LENGTH)))
    except ValueError:
        minimum = 0
    if not 8 <= minimum <= 128:
        raise ValueError("STUDY_AUTH_MIN_PASSWORD_LENGTH must be between 8 and 128")
    return max(MIN_PASSWORD_LENGTH, minimum)


WEAK = frozenset("""
    12345678 123456789 1234567890 123456789012345 0123456789 87654321 987654321
    password password1 password123 password12345678 passwordpassword passw0rd p@ssword
    qwerty123 qwerty1234 qwertyui qwertyuiop qwertyuiopasdfgh qwer1234 qwerty12
    abc12345 abcd1234 1234abcd 1q2w3e4r 1qaz2wsx asdf1234 zxcvbnm1 11223344
    letmein1 letmein123 letmeinletmeinletmein iloveyou iloveyou1 iloveyouiloveyou
    administrator123 admin123 admin1234 adminadmin changeme changeme123
    welcome1 welcome123 sunshine football baseball princess trustno1
    dragon123 monkey123 computer computer1 internet 15935728 147258369 12344321
""".split())
PUBLIC_FIELDS = "id username status must_change_password created_at last_login_at workspace_key quota_policy"


class AuthError(ToolError):
    def __init__(self, status, code, message, retry=0):
        super().__init__(code, message)
        self.status = status
        self.retry = retry


def denied():
    return AuthError(401, "E_AUTH", "用户名或凭据不正确，或账号暂不可用。")


def username_key(username):
    if not isinstance(username, str) or not USER.fullmatch(username):
        raise ValueError("用户名须为 3–32 位 ASCII 字母、数字、点、下划线或连字符，首尾使用字母或数字")
    return username.lower()


def _password_bytes(password):
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        raise ValueError("密码长度无效")
    raw = password.encode("utf-8")
    if len(raw) > 512:
        raise ValueError("密码长度无效")
    return raw


@lru_cache(maxsize=2)
def _load_blocklist(location, expected):
    path = Path(location).absolute()
    if (not re.fullmatch(r"[0-9a-f]{64}", expected) or path.resolve() != path or not path.is_file()):
        raise ValueError("Invalid offline password blocklist configuration")
    with path.open("rb") as source:
        raw = source.read(16 * 1024**2 + 1)
    if len(raw) > 16 * 1024**2 or not compare_digest(sha256(raw).hexdigest(), expected):
        raise ValueError("Offline password blocklist digest does not match")
    entries = frozenset(raw.splitlines())
    if not entries or any(not re.fullmatch(rb"[0-9a-f]{64}", row) for row in entries):
        raise ValueError("Offline password blocklist requires lowercase SHA-256 entries")
    return entries


def configured_blocklist():
    blocklist = os.getenv("STUDY_AUTH_PASSWORD_BLOCKLIST", "")
    blocklist_digest = os.getenv("STUDY_AUTH_PASSWORD_BLOCKLIST_SHA256", "")
    return _load_blocklist(blocklist, blocklist_digest) if blocklist or blocklist_digest else frozenset()


def _strong(password, key, blocked=None):
    _password_bytes(password)
    value = normalize("NFKC", password).strip().casefold()
    if blocked is None:
        blocked = configured_blocklist()
    if blocked and sha256(value.encode("utf-8")).hexdigest().encode("ascii") in blocked:
        return False
    word = re.sub(r"[\W_\d]+", "", value)
    account = re.sub(r"[\W_]+", "", key)
    if not value or value in WEAK or word and word in WEAK:
        return False
    if len(set(value)) <= 2 or re.fullmatch(r"([^\n]{1,8})\1{2,}", value):
        return False
    if value.isdecimal() and any(value in (series * 14) for series in ("0123456789", "9876543210")):
        return False
    return (len(password) >= password_minimum() and value != key and not (key * 43).startswith(value)
            and not (account and word == account))


def new_password(password, key, blocked=None):
    if not _strong(password, key, blocked):
        raise ValueError(f"请使用至少 {password_minimum()} 个字符且不易猜测的新密码")
    salt = bytes.fromhex(token_hex(16))
    raw = _password_bytes(password)
    return f"pbkdf2_sha256${ROUNDS}${salt.hex()}${pbkdf2_hmac('sha256', raw, salt, ROUNDS).hex()}"


def legacy_hash(encoded):
    salt, digest = encoded.split("$")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", salt) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise ValueError("Invalid legacy password hash")
    return f"pbkdf2_sha256${ROUNDS}${salt.lower()}${digest.lower()}"


def _matches(password, encoded):
    scheme, rounds, salt, expected = encoded.split("$")
    if scheme != "pbkdf2_sha256" or rounds != str(ROUNDS):
        raise ValueError("Unsupported password format")
    return compare_digest(pbkdf2_hmac("sha256", password, bytes.fromhex(salt), ROUNDS), bytes.fromhex(expected))


def digest(value):
    return sha256(value.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Session:
    user: dict
    token_digest: str
    csrf: str
    version: int

    def public(self):
        return {"user": {"username": self.user["username"], "id": self.user["id"]},
                "workspace_namespace": self.user["id"], "csrf_token": self.csrf,
                "must_change_password": bool(self.user["must_change_password"])}


class AuthService:
    def __init__(self, store, *, idle=7200, lifetime=43200, clock=time):
        if not 60 <= idle <= lifetime <= 86400:
            raise ValueError("Invalid authentication session expiration")
        self.store, self.idle, self.lifetime, self.clock = store, idle, lifetime, clock
        password_minimum()
        self.blocked = configured_blocklist()
        self.public_slots = BoundedSemaphore(2)
        self.activation_slot = BoundedSemaphore(1)
        self.account_slot = BoundedSemaphore(1)
        self.dummy = "pbkdf2_sha256$600000$" + token_hex(16) + "$" + token_hex(32)
        with store.connect(write=True) as db:
            db.execute("INSERT OR IGNORE INTO auth_settings VALUES ('csrf',?)", (token_hex(32),))
            self.secret = bytes.fromhex(db.execute("SELECT value FROM auth_settings WHERE key='csrf'").fetchone()[0])

    def _csrf(self, token):
        return hmac_digest(self.secret, token.encode("ascii"), "sha256").hex()

    def _throttle(self, key, *, partition):
        now = int(self.clock())
        with self.store.connect(write=True) as db:
            db.execute("DELETE FROM auth_throttle WHERE until<=?", (now,))
            global_key, limit = {"login": ("!global", 90), "activate": ("!activation", 30),
                                 "account": ("!account-action", 60)}[partition]
            counts = {row["key"]: row for row in db.execute("SELECT * FROM auth_throttle WHERE key IN (?,?)", (key, global_key))}
            for ident, ceiling in ((global_key, limit), (key, 5)):
                if ident in counts and counts[ident]["count"] >= ceiling:
                    raise AuthError(429, "E_RATE_LIMIT", "尝试过于频繁，请稍后再试。", counts[ident]["until"] - now)
            for ident, window in ((global_key, 60), (key, 300)):
                db.execute("INSERT INTO auth_throttle VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1",
                           (ident, now + window))

    def _run_kdf(self, key, action, *, partition="login", clear_on_success=False):
        slots = {"login": self.public_slots, "activate": self.activation_slot, "account": self.account_slot}[partition]
        if not slots.acquire(blocking=False):
            raise AuthError(503, "E_BUSY", "登录服务繁忙，请稍后再试。", 2)
        try:
            self._throttle(key, partition=partition)
            result = action()
            if clear_on_success and result:
                with self.store.connect(write=True) as db:
                    db.execute("DELETE FROM auth_throttle WHERE key=?", (key,))
            return result
        finally:
            slots.release()

    def _user(self, db, key):
        row = db.execute(USERS + " WHERE u.username_key=?", (key,)).fetchone()
        return dict(row) if row else None

    def _issue(self, db, user, device):
        now = int(self.clock())
        token = token_urlsafe(32)
        hashed, csrf = digest(token), self._csrf(token)
        db.execute("DELETE FROM auth_sessions WHERE idle_expires_at<=? OR absolute_expires_at<=?", (now, now))
        db.execute("DELETE FROM auth_sessions WHERE user_id=? AND token_digest IN ("
                   "SELECT token_digest FROM auth_sessions WHERE user_id=? ORDER BY created_at DESC,rowid DESC LIMIT -1 OFFSET 15)",
                   (user["id"], user["id"]))
        db.execute("INSERT INTO auth_sessions (token_digest,user_id,auth_version,csrf_digest,created_at,last_seen_at,"
                   "idle_expires_at,absolute_expires_at,device) VALUES (?,?,?,?,?,?,?,?,?)",
                   (hashed, user["id"], user["auth_version"], digest(csrf), now, now, now + self.idle, now + self.lifetime, device))
        return token, Session(user, hashed, csrf, user["auth_version"])

    def login(self, username, password, *, device=None):
        try:
            key, raw = username_key(username), _password_bytes(password)
        except (TypeError, ValueError):
            raise denied() from None
        with self.store.connect() as db:
            user = self._user(db, key)
        encoded = user["password_hash"] if user and user["status"] == "active" else self.dummy
        matches = self._run_kdf(key, lambda: _matches(raw, encoded))
        with self.store.connect(write=True) as db:
            current = self._user(db, key)
            if matches and current and current["status"] == "active" and current["password_hash"] == encoded:
                db.execute("DELETE FROM auth_throttle WHERE key=?", (key,))
                require_change = current["must_change_password"] or not _strong(password, key, self.blocked)
                db.execute("UPDATE users SET last_login_at=?,must_change_password=? WHERE id=?",
                           (int(self.clock()), int(require_change), current["id"]))
                current["must_change_password"] = require_change
                self.store.record(db, current["id"], "login")
                return self._issue(db, current, device)
            self.store.record(db, current["id"] if current else None, "login", False)
        raise denied()

    def load(self, token, *, touch=True):
        if not token or not SECRET.fullmatch(token):
            return None
        hashed, now = digest(token), int(self.clock())
        with self.store.connect() as db:
            row = db.execute(USERS.replace("SELECT u.*", "SELECT s.last_seen_at, u.*") + " JOIN auth_sessions s ON s.user_id=u.id "
                             "WHERE token_digest=? AND u.status='active' AND s.auth_version=u.auth_version "
                             "AND s.idle_expires_at>? AND s.absolute_expires_at>? "
                             "AND csrf_digest=?", (hashed, now, now, digest(self._csrf(token)))).fetchone()
            if not row:
                return None
            user = dict(row)
        if touch and now - user["last_seen_at"] >= min(60, self.idle // 2):
            with self.store.connect(write=True) as db:
                db.execute("UPDATE auth_sessions SET last_seen_at=?,idle_expires_at=min(absolute_expires_at,?) "
                           "WHERE token_digest=? AND idle_expires_at>? AND absolute_expires_at>?",
                           (now, now + self.idle, hashed, now, now))
        return Session(user, hashed, self._csrf(token), user["auth_version"])

    def logout(self, session):
        with self.store.connect(write=True) as db:
            db.execute("DELETE FROM auth_sessions WHERE token_digest=?", (session.token_digest,))
            self.store.record(db, session.user["id"], "logout")

    def reauthenticate(self, session, password):
        try:
            raw = _password_bytes(password)
        except (ValueError, UnicodeError, TypeError):
            raise denied() from None
        user = session.user
        if not self._run_kdf("!privacy:" + user["username_key"],
                             lambda: _matches(raw, user["password_hash"]), partition="account", clear_on_success=True):
            raise denied()

    def change(self, session, password, replacement=None, *, device=None):
        try:
            raw = _password_bytes(password)
        except ValueError:
            raise denied() from None
        user = session.user
        key, encoded = user["username_key"], user["password_hash"]

        def verify_and_hash():
            if not _matches(raw, encoded):
                raise denied()
            if replacement is not None:
                if replacement == password:
                    raise ValueError("新密码应与当前密码不同")
                return new_password(replacement, key, self.blocked)
            return None

        change_key = "!change:" + key
        changed = self._run_kdf(change_key, verify_and_hash, partition="account")
        with self.store.connect(write=True) as db:
            current = self._user(db, key)
            if (not current or current["status"] != "active" or current["auth_version"] != session.version
                    or not db.execute("SELECT 1 FROM auth_sessions WHERE token_digest=? AND idle_expires_at>? "
                                      "AND absolute_expires_at>?", (session.token_digest, int(self.clock()),
                                                                    int(self.clock()))).fetchone()):
                raise denied()
            db.execute("DELETE FROM auth_sessions WHERE user_id=?", (user["id"],))
            db.execute("DELETE FROM auth_throttle WHERE key IN (?,?)", (key, change_key))
            now = int(self.clock())
            if changed is None:
                db.execute("UPDATE users SET auth_version=auth_version+1,updated_at=? WHERE id=?", (now, user["id"]))
                self.store.record(db, user["id"], "logout_all")
                return None
            db.execute("UPDATE users SET password_hash=?,auth_version=auth_version+1,must_change_password=0,"
                       "updated_at=?,password_changed_at=? WHERE id=?", (changed, now, now, user["id"]))
            self.store.record(db, user["id"], "password_change")
            return self._issue(db, self._user(db, key), device)

    def activate(self, username, code, password, *, device=None):
        try:
            key = username_key(username)
            if not isinstance(code, str) or not 32 <= len(code) <= 256 or not code.isascii() or any(c.isspace() for c in code):
                raise ValueError
        except ValueError:
            raise denied() from None
        with self.store.connect() as db:
            row = db.execute(USERS.replace("SELECT u.*", "SELECT a.digest,u.*") +
                             " JOIN auth_activation a ON a.user_id=u.id WHERE u.username_key=? "
                             "AND u.status='pending_activation' AND a.expires_at>?", (key, int(self.clock()))).fetchone()
        hashed = digest(code)

        def verify_and_hash():
            if not compare_digest(hashed, row["digest"] if row else "0" * 64) or row is None:
                _matches(b"activation", self.dummy)
                raise denied()
            if password == code:
                raise ValueError("激活凭据不能作为新密码")
            return new_password(password, key, self.blocked)

        activation_key = "!activate:" + key
        encoded = self._run_kdf(activation_key, verify_and_hash, partition="activate")
        with self.store.connect(write=True) as db:
            now = int(self.clock())
            claimed = db.execute("DELETE FROM auth_activation WHERE user_id=? AND digest=? AND expires_at>? "
                                 "AND user_id IN (SELECT id FROM users WHERE status='pending_activation')",
                                 (row["id"], hashed, now)).rowcount
            if not claimed:
                raise denied()
            db.execute("UPDATE users SET status='active',password_hash=?,password_changed_at=?,updated_at=? WHERE id=?",
                       (encoded, now, now, row["id"]))
            db.execute("DELETE FROM auth_throttle WHERE key IN (?,?)", (key, activation_key))
            self.store.record(db, row["id"], "activate")
            return self._issue(db, self._user(db, key), device)

    def workspaces(self):
        with self.store.connect() as db:
            return [row[0] for row in db.execute(USERS.replace("u.*, b.workspace_key, b.quota_policy", "b.workspace_key")
                                                + " WHERE u.status IN ('active','pending_activation')")]

    def readiness_batch(self, after, limit=16):
        with self.store.connect() as db:
            return [row[0] for row in db.execute(
                "SELECT b.workspace_key FROM workspace_bindings b JOIN users u ON u.id=b.user_id "
                "WHERE b.workspace_key>? AND u.status IN ('active','pending_activation') "
                "ORDER BY b.workspace_key LIMIT ?", (after, limit),
            )]
