"""Create a single workspace archive with consistent SQLite snapshots."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import ntpath
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import sqlite3
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4

from storage.workspace_lock import workspace_lock


DATABASES = ("study.db", "templates.db")


def _reserved_windows_name(part):
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def backup(workspace, destination):
    workspace = Path(workspace).resolve(strict=True)
    destination = Path(destination).resolve()
    if destination.is_relative_to(workspace):
        raise ValueError("Backup destination must be outside the source workspace")
    destination.mkdir(parents=True, exist_ok=True)
    date = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive_name = f"{workspace.name}-{date}-{uuid4().hex}.tar.gz"
    with TemporaryDirectory(dir=destination) as temp:
        temp = Path(temp)
        with workspace_lock(workspace / "data" / ".mcp.lock"):
            for name in DATABASES:
                source = workspace / "data" / name
                with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
                    with closing(sqlite3.connect(temp / name)) as snapshot:
                        db.backup(snapshot)
            with tarfile.open(temp / archive_name, "w:gz") as archive:
                for name in DATABASES:
                    archive.add(temp / name, arcname=f"data/{name}")
                for directory, dirs, files in os.walk(workspace):
                    parent = Path(directory)
                    dirs[:] = [name for name in dirs if not (parent / name).is_symlink()
                               and not name.startswith(".") and parent / name != workspace / "data" / "backups"]
                    if parent == workspace / "data" / "web":
                        # A detached legacy ledger and runtime model locks are not restore inputs.
                        continue
                    for name in files:
                        path = parent / name
                        if name.startswith(".") or path.is_symlink() or not path.is_file():
                            continue
                        if parent == workspace / "data" and any(
                                name == db or name.startswith(db + "-") for db in DATABASES):
                            continue
                        archive.add(path, arcname=path.relative_to(workspace).as_posix(), recursive=False)
        result = destination / archive_name
        (temp / archive_name).chmod(0o600)
        (temp / archive_name).replace(result)
    return result


def restore(archive_path, destination):
    """Restore to a new workspace, leaving existing workspaces untouched."""
    destination = Path(destination).absolute()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / "workspace"
        staging.mkdir(mode=0o700)
        with tarfile.open(archive_path, "r:gz") as archive:
            for member in archive:
                parts = PurePosixPath(member.name).parts
                if not member.isfile() or not parts or any(
                        part in ("..", "/") or any(char in part for char in "\\:") or
                        part.endswith((" ", ".")) or _reserved_windows_name(part)
                        for part in parts):
                    raise ValueError("Invalid workspace archive entry")
                target = staging.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, target.open("xb") as output:
                    target.chmod(0o600)
                    shutil.copyfileobj(source, output)
        for name, tables in zip(DATABASES, ({"session", "web_receipt", "memory_item"}, {"template"})):
            path = staging / "data" / name
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not tables <= names or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError(f"Invalid {name} snapshot")
        with workspace_lock(destination.parent / ".restore.lock"):
            if destination.exists() or destination.is_symlink():
                raise FileExistsError("Restore destination already exists")
            staging.rename(destination)
    return destination


def restore_main(argv=None):
    parser = argparse.ArgumentParser(description=restore.__doc__)
    parser.add_argument("archive")
    parser.add_argument("destination")
    args = parser.parse_args(argv)
    print(restore(args.archive, args.destination))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", help="One workspace directory under STUDY_WEB_ROOT")
    parser.add_argument("destination", help="Directory for completed backup archives")
    args = parser.parse_args(argv)
    print(backup(args.workspace, args.destination))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
