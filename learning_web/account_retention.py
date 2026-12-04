"""Operator-controlled erasure and replay from an external deletion ledger."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from time import time
from uuid import uuid4

from storage.workspace_lock import workspace_lock
from .auth_service import username_key


RETENTION_SECONDS = 7 * 86400
_ID = re.compile(r"[0-9a-f]{32}\Z")
_MARKER = ".learning-assistant-deletion-ledger"
_DEPENDENTS = ("auth_sessions", "auth_activation", "user_profile", "data_requests",
               "legacy_imports", "workspace_bindings", "auth_events")


def _ledger_directory(location, *protected_roots):
    directory = Path(location).absolute()
    if (directory.resolve() != directory or not directory.is_dir() or any(
            directory.is_relative_to(root) or root.is_relative_to(directory) for root in protected_roots)):
        raise ValueError("Deletion ledger requires a physical external directory outside protected roots")
    return directory


def initialize_ledger(location, *protected_roots):
    directory = _ledger_directory(location, *protected_roots)
    if any(directory.iterdir()):
        raise ValueError("Initialize the deletion ledger in an empty directory")
    return _publish(directory, _MARKER, uuid4().hex)


def _publish(directory, name, value):
    with TemporaryDirectory(dir=directory) as staged:
        source = Path(staged) / "record"
        with source.open("x", encoding="ascii") as stream:
            if os.name != "nt":
                source.chmod(0o600)
            stream.write(value + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        source.replace(directory / name)
    if os.name != "nt":
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    return value


def _record(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
        raise ValueError("Invalid deletion ledger record")
    return path.read_text(encoding="ascii").strip()


def ledger_entries(location, ledger_id, *protected_roots):
    directory = _ledger_directory(location, *protected_roots)
    if not _ID.fullmatch(ledger_id) or _record(directory / _MARKER) != ledger_id:
        raise ValueError("The supplied deletion ledger ID does not match")
    entries = {}
    for path in directory.glob("*.json"):
        if len(entries) >= 100_000 or not _ID.fullmatch(path.stem):
            raise ValueError("Invalid or oversized deletion ledger")
        data = json.loads(_record(path))
        if (not isinstance(data, dict) or data.keys() != {"request_id", "erased_at"} or
                not isinstance(data["request_id"], str) or not _ID.fullmatch(data["request_id"]) or
                type(data["erased_at"]) is not int or data["erased_at"] <= 0):
            raise ValueError("Invalid deletion ledger entry")
        entries[path.stem] = data
    return directory, entries


def ledger_guard(directory):
    path = directory / ".recovery.lock"
    if path.resolve() != path:
        raise ValueError("Deletion ledger lock must be a physical file")
    return workspace_lock(path, timeout=10)


def forget_identity(db, ident):
    user = db.execute("SELECT username_key FROM users WHERE id=?", (ident,)).fetchone()
    if not user:
        return
    for table in _DEPENDENTS:
        db.execute(f'DELETE FROM "{table}" WHERE user_id=?', (ident,))
    key = user["username_key"]
    candidates = (key, "!change:" + key, "!activate:" + key, "!privacy:" + key)
    db.execute("DELETE FROM auth_throttle WHERE key IN (?,?,?,?)", candidates)
    db.execute("DELETE FROM auth_settings WHERE key=?", ("deletion_hold:" + ident,))
    db.execute("DELETE FROM users WHERE id=?", (ident,))


def purge_approved(store, registry, username, request_id, location, ledger_id):
    """Purge only a frozen request past its retention window, and allow interruption recovery."""
    if not _ID.fullmatch(request_id):
        raise ValueError("Invalid deletion request ID")
    root = _ledger_directory(location, registry.root, store.path.parent)
    with ledger_guard(root), \
            workspace_lock(store.path.parent / ".auth-init.lock", timeout=10):
        directory, entries = ledger_entries(location, ledger_id, registry.root, store.path.parent)
        with store.connect() as db:
            account = db.execute(
                "SELECT u.id,u.status,u.updated_at,b.workspace_key,d.request_id,h.value AS hold "
                "FROM users u JOIN workspace_bindings b ON b.user_id=u.id "
                "JOIN data_requests d ON d.user_id=u.id "
                "LEFT JOIN auth_settings h ON h.key='deletion_hold:'||u.id WHERE u.username_key=?",
                (username_key(username),)).fetchone()
        if not account:
            if any(row["request_id"] == request_id for row in entries.values()):
                return {"state": "already_erased"}
            raise ValueError("Approved deletion request does not exist")
        if (account["status"] != "disabled" or account["hold"] != request_id or account["request_id"] != request_id):
            raise ValueError("Account is not frozen for the supplied deletion request")
        ident, now = account["id"], int(time())
        if not _ID.fullmatch(ident) or now < account["updated_at"] + RETENTION_SECONDS:
            raise ValueError("Deletion retention window has not elapsed")
        marker = entries.get(ident)
        if marker and marker["request_id"] != request_id:
            raise ValueError("Deletion ledger conflicts with the approved request")
        source = registry.path(account["workspace_key"])
        isolated = registry.root / (".erasing-" + ident)
        if isolated.resolve() != isolated or source.exists() and isolated.exists():
            raise ValueError("Deletion isolation directory is invalid")
        if source.exists():
            if not source.is_dir() or not source.is_relative_to(registry.root):
                raise ValueError("Deletion requires a physical workspace directory")
            with ExitStack() as locks:
                data = source / "data"
                model_lock = data / "web" / "model.lock"
                storage_lock = data / ".mcp.lock"
                if any(path.resolve() != path for path in (model_lock, storage_lock)):
                    raise ValueError("Deletion cannot use linked workspace locks")
                model_lock.parent.mkdir(mode=0o700, exist_ok=True)
                locks.enter_context(workspace_lock(model_lock, timeout=10))
                locks.enter_context(workspace_lock(storage_lock, timeout=10))
                if not marker:
                    _publish(directory, ident + ".json",
                             json.dumps({"request_id": request_id, "erased_at": now}, sort_keys=True))
            source.rename(isolated)
        elif not marker:
            raise ValueError("Workspace missing before deletion was recorded")
        if isolated.exists():
            if (not isolated.is_dir() or isolated.resolve(strict=True) != isolated or
                    not isolated.is_relative_to(registry.root)):
                raise ValueError("Deletion staging path must resolve inside the workspace root")
            shutil.rmtree(isolated)
        with store.connect(write=True, maintenance=True) as db:
            db.execute("PRAGMA secure_delete=ON")
            forget_identity(db, ident)
        return {"state": "erased"}
