"""Private operator CLI for the independent login database."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys

from .auth_admin import AccountAdmin, legacy_config, legacy_entries, migrate_legacy, prompt_password
from .auth_store import AuthStore, auth_path
from .workspace_registry import WorkspaceRegistry


def verify_backup(path):
    check = AuthStore(Path(path).absolute())
    with check.connect(mode="ro") as db:
        if (db.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                or db.execute("PRAGMA foreign_key_check").fetchone()
                or db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] != 1
                or db.execute("SELECT 1 FROM auth_sessions LIMIT 1").fetchone()
                or db.execute("SELECT 1 FROM auth_activation LIMIT 1").fetchone()):
            raise ValueError("Account backup validation failed")
        return {"integrity": "ok", "sessions": 0, "activation_codes": 0,
                "sha256": sha256(check.path.read_bytes()).hexdigest()}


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
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(2, f"Account operation failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
