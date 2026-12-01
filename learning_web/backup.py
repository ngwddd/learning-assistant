"""Create a single workspace archive with consistent SQLite snapshots."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import gzip
import ntpath
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import sqlite3
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4

from storage.backups import validate_workspace_snapshot
from storage.workspace_lock import workspace_lock


DATABASES = ("study.db", "templates.db")
ISOLATED_MARKER = ".model-disabled-restore"
MAX_ARCHIVE_BYTES = 4 * 1024**3
MAX_ARCHIVE_FILES = 20_000
MAX_TAR_METADATA_BYTES = 64 * 1024**2


class BoundedTarStream:
    def __init__(self, stream):
        self.stream = stream
        self.remaining = MAX_ARCHIVE_BYTES + MAX_TAR_METADATA_BYTES

    def read(self, size):
        if size < 0 or size > self.remaining:
            raise ValueError("Workspace archive exceeds the decompression limit")
        chunk = self.stream.read(size)
        self.remaining -= len(chunk)
        return chunk


def _reserved_windows_name(part):
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def portable_parts(name, seen):
    parts = PurePosixPath(name).parts
    if name != "/".join(parts) or not parts or any(
            part.startswith(".") or part == "/" or any(
                ord(char) < 32 or char in '\\:<>|?*"' for char in part) or
            part.endswith((" ", ".")) or _reserved_windows_name(part)
            for part in parts):
        raise ValueError("Invalid workspace archive entry")
    portable_name = name.casefold()
    if portable_name.startswith(("data/study.db-", "data/templates.db-", "data/web/")):
        raise ValueError("Workspace archive contains runtime database files")
    if portable_name in seen:
        raise ValueError("Duplicate workspace archive entry")
    seen.add(portable_name)
    return parts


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
                total = count = 0
                seen = set()

                def add_file(path, name):
                    nonlocal total, count
                    member = archive.gettarinfo(path, arcname=name)
                    portable_parts(name, seen)
                    total += member.size
                    count += 1
                    if total > MAX_ARCHIVE_BYTES or count > MAX_ARCHIVE_FILES:
                        raise ValueError("Workspace exceeds the portable restore limits")
                    with path.open("rb") as source:
                        archive.addfile(member, source)
                    if archive.offset - total > MAX_TAR_METADATA_BYTES - tarfile.RECORDSIZE:
                        raise ValueError("Workspace tar metadata exceeds the portable restore limit")

                for name in DATABASES:
                    add_file(temp / name, f"data/{name}")
                for directory, dirs, files in os.walk(workspace):
                    parent = Path(directory)
                    dirs[:] = [name for name in dirs if not (parent / name).is_symlink()
                               and not name.startswith(".") and parent / name != workspace / "data" / "backups"]
                    if parent == workspace / "data" / "web":
                        # A detached legacy ledger and runtime model locks are not restore inputs.
                        dirs.clear()
                        continue
                    for name in files:
                        path = parent / name
                        if name.startswith(".") or path.is_symlink() or not path.is_file():
                            continue
                        if parent == workspace / "data" and any(
                                name == db or name.startswith(db + "-") for db in DATABASES):
                            continue
                        add_file(path, path.relative_to(workspace).as_posix())
        if (temp / archive_name).stat().st_size > MAX_ARCHIVE_BYTES:
            raise ValueError("Compressed workspace archive exceeds the size limit")
        result = destination / archive_name
        (temp / archive_name).chmod(0o600)
        (temp / archive_name).replace(result)
    return result


def restore(archive_path, destination):
    """Restore to a new model-disabled workspace, leaving existing workspaces untouched."""
    destination = Path(destination).absolute()
    archive_path = Path(archive_path)
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Compressed workspace archive exceeds the size limit")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / "workspace"
        staging.mkdir(mode=0o700)
        total_bytes = 0
        seen = set()
        with gzip.open(archive_path, "rb") as compressed, tarfile.open(
                fileobj=BoundedTarStream(compressed), mode="r|") as archive:
            for index, member in enumerate(archive, 1):
                total_bytes += member.size
                if index > MAX_ARCHIVE_FILES or member.size < 0 or total_bytes > MAX_ARCHIVE_BYTES:
                    raise ValueError("Workspace archive exceeds the extraction limits")
                if not member.isfile():
                    raise ValueError("Invalid workspace archive entry")
                parts = portable_parts(member.name, seen)
                target = staging.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, target.open("xb") as output:
                    target.chmod(0o600)
                    shutil.copyfileobj(source, output)
        for name, scope in zip(DATABASES, ("main", "tpl")):
            path = staging / "data" / name
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
                if scope == "main":
                    columns = {r[1] for r in db.execute("PRAGMA table_info(web_model_run)")}
                    if columns:
                        for column in ("policy_meta", "model_reported"):
                            if column not in columns:
                                db.execute(f"ALTER TABLE web_model_run ADD COLUMN {column} TEXT")
                        db.commit()
                validate_workspace_snapshot(db, scope)
        (staging / ISOLATED_MARKER).touch(mode=0o600)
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
