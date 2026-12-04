"""Private operator CLI for the independent login database."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from errors import ToolError
from .account_backup import backup_set, recover_backup_set, verify_backup, verify_backup_set
from .account_retention import initialize_ledger, purge_approved
from .auth_admin import AccountAdmin, legacy_config, legacy_entries, migrate_legacy, open_deployed_auth, prompt_password
from .auth_store import AuthStore, auth_path
from .workspace_registry import WorkspaceRegistry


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
    recover = command.add_parser("recover-set")
    recover.add_argument("directory", type=Path)
    recover.add_argument("destination", type=Path)
    recover.add_argument("--expected-sha256", required=True)
    recover.add_argument("--ledger", type=Path, required=True)
    recover.add_argument("--ledger-id", required=True)
    recover.add_argument("--checkpoint", type=Path, required=True)
    ledger = command.add_parser("init-deletion-ledger")
    ledger.add_argument("ledger", type=Path)
    ledger.add_argument("--checkpoint", type=Path, required=True)
    users = command.add_parser("user").add_subparsers(dest="operation", required=True)
    users.add_parser("list")
    users.add_parser("deletion-requests")
    approval = users.add_parser("approve-deletion")
    approval.add_argument("username")
    approval.add_argument("request_id")
    purge = users.add_parser("purge-approved")
    purge.add_argument("username")
    purge.add_argument("request_id")
    purge.add_argument("--ledger", type=Path, required=True)
    purge.add_argument("--ledger-id", required=True)
    purge.add_argument("--checkpoint", type=Path, required=True)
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
        if args.command == "recover-set":
            print(json.dumps(recover_backup_set(args.directory, args.destination, expected_digest=args.expected_sha256,
                                                ledger=args.ledger, ledger_id=args.ledger_id, checkpoint=args.checkpoint)))
            return 0
        if not args.root:
            raise ValueError("Set STUDY_WEB_ROOT or pass --root")
        store = AuthStore(auth_path(args.root, args.db))
        registry = WorkspaceRegistry(args.root)
        admin = AccountAdmin(store, registry)
        if args.command == "init":
            open_deployed_auth(store, registry, migrate=False, require_backup=True, create_empty=True)
        elif args.command == "migrate-legacy":
            config = legacy_config()
            if args.apply:
                legacy_entries(registry, *config)
                open_deployed_auth(store, registry, migrate=False, require_backup=True, create_empty=True)
            print(json.dumps(migrate_legacy(store, registry, *config, apply=args.apply)))
        elif args.command == "backup":
            if args.destination.absolute().is_relative_to(registry.root):
                raise ValueError("Back up identities separately from learning workspaces")
            store.backup(args.destination)
            print(json.dumps(verify_backup(args.destination)))
        elif args.command == "backup-set":
            print(json.dumps(backup_set(store, registry, args.destination)))
        elif args.command == "init-deletion-ledger":
            print(json.dumps({"ledger_id": initialize_ledger(args.ledger, registry.root, store.path.parent,
                                                            checkpoint=args.checkpoint)}))
        elif args.operation == "list":
            print(json.dumps(admin.list(), ensure_ascii=False))
        elif args.operation == "deletion-requests":
            print(json.dumps(admin.deletion_requests(), ensure_ascii=False))
        elif args.operation == "approve-deletion":
            admin.approve_deletion(args.username, args.request_id)
        elif args.operation == "purge-approved":
            print(json.dumps(purge_approved(store, registry, args.username, args.request_id, args.ledger, args.ledger_id,
                                            checkpoint=args.checkpoint)))
        elif args.operation == "add":
            admin.add(args.username, prompt_password())
        else:
            if args.operation == "issue-activation" and not sys.stdout.isatty():
                raise ValueError("Activation credentials require a private interactive terminal")
            value = (prompt_password() if args.operation == "reset-password" else getattr(args, "quota", None))
            if code := admin.manage(args.username, args.operation, value):
                print(code)
    except (ValueError, OSError, sqlite3.Error, RecursionError, ToolError) as error:
        parser.exit(2, f"Account operation failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
