"""Capture and verify an identity-bound set of workspace archives."""

from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from storage.workspace_lock import workspace_lifecycle, workspace_lock
from .account_retention import forget_identity, ledger_entries, ledger_guard
from .auth_store import AUTH_VERSION, AuthStore
from .backup import backup, restore
from .workspace_registry import WorkspaceRegistry


SET_MANIFEST = "backup-set.json"


def file_digest(path):
    with path.open("rb") as source:
        digest = sha256()
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
        return digest.hexdigest()


def verify_backup(path):
    check = AuthStore(Path(path).absolute())
    with check.connect(mode="ro") as db:
        if (db.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                or db.execute("PRAGMA foreign_key_check").fetchone()
                or db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] not in (1, 2, AUTH_VERSION)
                or db.execute("SELECT 1 FROM auth_sessions LIMIT 1").fetchone()
                or db.execute("SELECT 1 FROM auth_activation LIMIT 1").fetchone()):
            raise ValueError("Account backup validation failed")
    return {"integrity": "ok", "sessions": 0, "activation_codes": 0, "sha256": file_digest(check.path)}


def account_bindings(store):
    with store.connect(mode="ro") as db:
        if db.execute("SELECT 1 FROM users u LEFT JOIN workspace_bindings b ON b.user_id=u.id "
                      "WHERE b.user_id IS NULL LIMIT 1").fetchone():
            raise ValueError("An account is missing its workspace binding")
        rows = db.execute(
            "SELECT b.workspace_key,u.id,u.status,u.auth_version,u.updated_at,b.quota_policy "
            "FROM workspace_bindings b JOIN users u ON u.id=b.user_id ORDER BY b.workspace_key"
        ).fetchall()
    return [tuple(row) for row in rows]


def _pending_erasures(store):
    with store.connect() as db:
        return {row[0] for row in db.execute(
            "SELECT u.id FROM users u JOIN auth_settings p ON p.key='erasure_pending:'||u.id "
            "JOIN auth_settings h ON h.key='deletion_hold:'||u.id AND h.value=p.value WHERE u.status='disabled'")}


def backup_set(store, registry, destination, *, rehearse=False):
    """Capture the account database and all bound workspaces during a maintenance window."""
    destination = destination.absolute()
    if destination.resolve() != destination or destination.exists() or destination.is_relative_to(registry.root):
        raise ValueError("The backup set requires a new physical directory outside the workspace root")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / "set"
        staging.mkdir(mode=0o700)
        identity = staging / "accounts.db"
        bindings = account_bindings(store)
        erasing = _pending_erasures(store)
        workspaces = {}
        with ExitStack() as barrier:
            paths = {}
            for key, ident, status, *_ in bindings:
                if ident in erasing:
                    continue
                if status == "provisioning" or not registry.ready([key]):
                    raise ValueError("Repair incomplete workspaces before capturing the backup set")
                paths[key] = registry.path(key)
                model_lock = paths[key] / "data" / "web" / "model.lock"
                model_lock.parent.mkdir(mode=0o700, exist_ok=True)
                barrier.enter_context(workspace_lock(model_lock, timeout=10))
            for path in paths.values():
                barrier.enter_context(workspace_lifecycle(path))
                barrier.enter_context(workspace_lock(path / "data" / ".mcp.lock", timeout=10))
            barrier.enter_context(store.connect(write=True))
            if account_bindings(store) != bindings or _pending_erasures(store) != erasing:
                raise ValueError("Account bindings changed before the backup barrier. Retry the capture.")
            captured = datetime.now(timezone.utc).isoformat()
            store.backup(identity)
            if erasing:
                with AuthStore(identity).connect(write=True, maintenance=True) as copy:
                    copy.execute("PRAGMA secure_delete=ON")
                    for ident in erasing:
                        forget_identity(copy, ident)
            for key, path in paths.items():
                archive = backup(path, staging, locked=True)
                workspaces[key] = {"file": archive.name, "sha256": file_digest(archive)}
        manifest = staging / SET_MANIFEST
        with manifest.open("x", encoding="utf-8") as output:
            manifest.chmod(0o600)
            json.dump({"format": 1, "accounts_sha256": verify_backup(identity)["sha256"],
                       "captured_at": captured, "workspaces": workspaces}, output, sort_keys=True)
        digest = file_digest(manifest)
        if rehearse:
            verify_backup_set(staging, digest)
        staging.rename(destination)
    return {"workspaces": len(workspaces), "manifest_sha256": digest}


def _validated_set(directory, expected_digest):
    directory = directory.resolve(strict=True)
    manifest = directory / SET_MANIFEST
    if manifest.is_symlink() or manifest.stat().st_size > 8 * 1024**2:
        raise ValueError("Invalid backup-set manifest")
    raw = manifest.read_bytes()
    digest = sha256(raw).hexdigest()
    if expected_digest and expected_digest.lower() != digest:
        raise ValueError("Backup-set manifest does not match the external SHA-256")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("workspaces"), dict):
        raise ValueError("Invalid backup-set manifest")
    identity = directory / "accounts.db"
    if identity.is_symlink() or verify_backup(identity)["sha256"] != data.get("accounts_sha256"):
        raise ValueError("Account backup digest mismatch")
    bindings = account_bindings(AuthStore(identity))
    if {record[0] for record in bindings} != set(data["workspaces"]):
        raise ValueError("Account bindings do not match the workspace archives")
    archives = {}
    used = set()
    for key, entry in data["workspaces"].items():
        if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            raise ValueError("Invalid workspace entry")
        name = entry["file"]
        archive = directory / name
        checksum = entry.get("sha256")
        if (not name.endswith(".tar.gz") or name != archive.name or archive.parent != directory
                or archive.is_symlink() or name in used or not isinstance(checksum, str) or len(checksum) != 64):
            raise ValueError("Invalid workspace archive path or digest")
        used.add(name)
        archives[key] = (archive, checksum)
    return identity, data["accounts_sha256"], bindings, archives, digest


def verify_backup_set(directory, expected_digest=None):
    _, _, bindings, archives, digest = _validated_set(directory, expected_digest)
    with TemporaryDirectory() as temp:
        registry = WorkspaceRegistry(Path(temp).resolve(strict=True))
        for key, (archive, checksum) in archives.items():
            restore(archive, registry.path(key), expected_sha256=checksum, require_manifest=True)
    return {"integrity": "ok", "workspaces": len(bindings), "manifest_sha256": digest,
            "manifest_verification": "external_digest" if expected_digest else "internal_only"}


def recover_backup_set(directory, destination, *, expected_digest, ledger, ledger_id, checkpoint):
    """Recover to a new isolated directory, applying current deletions before publishing it."""
    destination = Path(destination).absolute()
    if (not expected_digest or destination.resolve() != destination or destination.exists() or
            destination.is_relative_to(Path(directory).resolve())):
        raise ValueError("Recovery requires a new physical target and an external backup digest")
    root = Path(ledger).absolute()
    trust = Path(checkpoint).absolute()
    protected = (destination, Path(directory).resolve())
    ledger_entries(root, ledger_id, *protected, checkpoint=trust)
    identity, identity_digest, bindings, archives, digest = _validated_set(Path(directory), expected_digest)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with ledger_guard(root), ledger_guard(trust), TemporaryDirectory(dir=destination.parent) as temp:
        # Lock the ledger during the final replay so new purges cannot race the recovered identity.
        _, erased = ledger_entries(root, ledger_id, *protected, checkpoint=trust)
        staging = Path(temp) / "recovered"
        identity_dir = staging / "workspaces-auth"
        identity_dir.mkdir(mode=0o700, parents=True)
        restored = AuthStore(identity_dir / "accounts.db")
        with restored.path.open("xb") as target, identity.open("rb") as source:
            if restored.path.resolve() != restored.path:
                raise ValueError("Invalid account recovery path")
            restored.path.chmod(0o600)
            shutil.copyfileobj(source, target)
        if verify_backup(restored.path)["sha256"] != identity_digest:
            raise ValueError("Copied identity database does not match the archive")
        restored.upgrade()
        registry = WorkspaceRegistry(staging / "workspaces")
        registry.root.mkdir(mode=0o700)
        with restored.connect(write=True, maintenance=True) as db:
            db.execute("PRAGMA secure_delete=ON")
            for key, ident, *_ in bindings:
                archive, checksum = archives[key]
                if ident in erased:
                    if file_digest(archive) != checksum:
                        raise ValueError("Deleted workspace archive does not match the manifest")
                    forget_identity(db, ident)
                else:
                    restore(archive, registry.path(key), expected_sha256=checksum, require_manifest=True)
            db.execute("DELETE FROM auth_sessions")
            db.execute("DELETE FROM auth_activation")
            db.execute("UPDATE users SET status='disabled',password_hash=NULL,must_change_password=1,"
                       "auth_version=auth_version+1")
            db.execute("INSERT OR REPLACE INTO auth_settings VALUES ('recovery_hold',?)", (digest,))
        verify_backup(restored.path)
        (identity_dir / ".initialized").touch(mode=0o600, exist_ok=False)
        if destination.exists():
            raise ValueError("Recovery destination appeared during validation")
        staging.rename(destination)
    return {"integrity": "ok", "manifest_sha256": digest, "workspaces": len(bindings) -
            sum(ident in erased for _, ident, *_ in bindings), "credentials_reset_required": True,
            "production_reconciliation_required": True}
