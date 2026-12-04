"""Private operator CLI for the independent login database."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from .auth_admin import AccountAdmin, legacy_config, legacy_entries, migrate_legacy, prompt_password
from .auth_store import AuthStore, auth_path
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
                or db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] != 1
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


def backup_set(store, registry, destination):
    """Capture the account database and all bound workspaces during a maintenance window."""
    destination = destination.absolute()
    if destination.resolve() != destination or destination.exists() or destination.is_relative_to(registry.root):
        raise ValueError("The backup set requires a new physical directory outside the workspace root")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / "set"
        staging.mkdir(mode=0o700)
        identity = staging / "accounts.db"
        store.backup(identity)
        bindings = account_bindings(AuthStore(identity))
        workspaces = {}
        for key, _, status, *_ in bindings:
            if status == "provisioning" or not registry.ready([key]):
                raise ValueError("Repair incomplete workspaces before capturing the backup set")
            archive = backup(registry.path(key), staging)
            workspaces[key] = {"file": archive.name, "sha256": file_digest(archive)}
        if account_bindings(store) != bindings:
            raise ValueError("Account bindings changed during backup. Retry in a maintenance window.")
        manifest = staging / SET_MANIFEST
        with manifest.open("x", encoding="utf-8") as output:
            manifest.chmod(0o600)
            json.dump({"format": 1, "accounts_sha256": verify_backup(identity)["sha256"],
                       "workspaces": workspaces}, output, sort_keys=True)
        staging.rename(destination)
    return {"workspaces": len(workspaces), "manifest_sha256": file_digest(destination / SET_MANIFEST)}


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.getenv("STUDY_WEB_ROOT"))
    parser.add_argument("--db", default=os.getenv("STUDY_AUTH_DB"))
    command = parser.add_subparsers(dest="command", required=True)
    command.add_parser("init")
    migration = command.add_parser("migrate-legacy").add_mutually_exclusive_group(required=True)
    migration.add_argument("--dry-run", action="store_true")
    migration.add_argument("--apply", action="store_true")
    command.add_parser("backup").add_argument("destination", type=Path)
    command.add_parser("restore-check").add_argument("archive", type=Path)
    command.add_parser("backup-set").add_argument("destination", type=Path)
    check_set = command.add_parser("restore-check-set")
    check_set.add_argument("directory", type=Path)
    check_set.add_argument("--expected-sha256")
    users = command.add_parser("user").add_subparsers(dest="operation", required=True)
    users.add_parser("list")
    for operation in ("add", "reset-password", "disable", "enable", "revoke-sessions",
                      "set-quota", "repair", "issue-activation"):
        item = users.add_parser(operation)
        item.add_argument("username")
        if operation == "set-quota":
            item.add_argument("quota", choices=("default", "unlimited"))
    args = parser.parse_args(argv)
    try:
        if args.command == "restore-check":
            print(json.dumps(verify_backup(args.archive)))
            return 0
        if args.command == "restore-check-set":
            print(json.dumps(verify_backup_set(args.directory, args.expected_sha256)))
            return 0
        if not args.root:
            raise ValueError("Set STUDY_WEB_ROOT or pass --root")
        store = AuthStore(auth_path(args.root, args.db))
        registry = WorkspaceRegistry(args.root)
        admin = AccountAdmin(store, registry)
        if args.command == "init":
            if (store.path.parent / ".initialized").exists() and not store.ready():
                raise ValueError("Restore the previously initialized account DB instead of creating a replacement")
            store.initialize()
        elif args.command == "migrate-legacy":
            config = legacy_config()
            if args.apply:
                legacy_entries(registry, *config)
                if (store.path.parent / ".initialized").exists() and not store.ready():
                    raise ValueError("Previously initialized account DB needs recovery")
                store.initialize()
            print(json.dumps(migrate_legacy(store, registry, *config, apply=args.apply)))
        elif args.command == "backup":
            if args.destination.absolute().is_relative_to(registry.root):
                raise ValueError("Back up identities separately from learning workspaces")
            store.backup(args.destination)
            print(json.dumps(verify_backup(args.destination)))
        elif args.command == "backup-set":
            print(json.dumps(backup_set(store, registry, args.destination)))
        elif args.operation == "list":
            print(json.dumps(admin.list(), ensure_ascii=False))
        elif args.operation == "add":
            admin.add(args.username, prompt_password())
        else:
            if args.operation == "issue-activation" and not sys.stdout.isatty():
                raise ValueError("Activation credentials require a private interactive terminal")
            value = (prompt_password() if args.operation == "reset-password" else getattr(args, "quota", None))
            if code := admin.manage(args.username, args.operation, value):
                print(code)
    except (ValueError, OSError, sqlite3.Error, RecursionError) as error:
        parser.exit(2, f"Account operation failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
