"""Capture and verify an identity-bound set of workspace archives."""

from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from storage.workspace_lock import workspace_lock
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
                or db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] not in (1, AUTH_VERSION)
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
        workspaces = {}
        with ExitStack() as barrier:
            paths = {}
            for key, _, status, *_ in bindings:
                if status == "provisioning" or not registry.ready([key]):
                    raise ValueError("Repair incomplete workspaces before capturing the backup set")
                paths[key] = registry.path(key)
                model_lock = paths[key] / "data" / "web" / "model.lock"
                model_lock.parent.mkdir(mode=0o700, exist_ok=True)
                barrier.enter_context(workspace_lock(model_lock, timeout=10))
            for path in paths.values():
                barrier.enter_context(workspace_lock(path / "data" / ".mcp.lock", timeout=10))
            barrier.enter_context(store.connect(write=True))
            if account_bindings(store) != bindings:
                raise ValueError("Account bindings changed before the backup barrier. Retry the capture.")
            captured = datetime.now(timezone.utc).isoformat()
            store.backup(identity)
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


def verify_backup_set(directory, expected_digest=None):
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
    with TemporaryDirectory() as temp:
        registry = WorkspaceRegistry(Path(temp).resolve(strict=True))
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
            restore(archive, registry.path(key), expected_sha256=checksum, require_manifest=True)
    return {"integrity": "ok", "workspaces": len(bindings), "manifest_sha256": digest,
            "manifest_verification": "external_digest" if expected_digest else "internal_only"}
