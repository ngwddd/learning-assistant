"""Create a single workspace archive with consistent SQLite snapshots."""

import argparse
from contextlib import closing, ExitStack
from datetime import datetime, timezone
import gzip
from hashlib import sha256
from io import BytesIO
import json
import ntpath
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import sqlite3
import tarfile
from tempfile import TemporaryDirectory
from unicodedata import normalize
from uuid import uuid4

from project_version import SERVER_VERSION
from storage.backups import validate_workspace_snapshot
from storage.workspace_lock import workspace_lifecycle, workspace_lock


DATABASES = ("study.db", "templates.db")
ISOLATED_MARKER = ".model-disabled-restore"
MANIFEST = ".workspace-manifest.json"
MANIFEST_VERSION = 1
MAX_MANIFEST_BYTES = 8 * 1024**2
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
    portable_name = normalize("NFC", name).casefold()
    if (portable_name in {"data/web", "data/backups"}
            or portable_name.startswith(("data/study.db-", "data/templates.db-", "data/web/", "data/backups/"))):
        raise ValueError("Workspace archive contains runtime database files")
    for length in range(1, len(parts) + 1):
        prefix = "/".join(parts[:length])
        key = normalize("NFC", prefix).casefold()
        file = length == len(parts)
        previous = seen.get(key)
        if previous is not None and (file or previous != (prefix, False)):
            raise ValueError("Conflicting workspace archive paths")
        seen[key] = (prefix, file)
    return parts


class DigestReader:
    """Hash exactly the bytes written to or restored from the archive."""

    def __init__(self, source):
        self.source = source
        self.digest = sha256()
        self.size = 0

    def read(self, size):
        chunk = self.source.read(size)
        self.digest.update(chunk)
        self.size += len(chunk)
        return chunk

    def metadata(self):
        return {"size": self.size, "sha256": self.digest.hexdigest()}


def _check_manifest(raw, inventory):
    try:
        manifest = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid workspace manifest") from exc
    if (not isinstance(manifest, dict) or type(manifest.get("format")) is not int
            or manifest["format"] != MANIFEST_VERSION or not isinstance(manifest.get("producer"), str)
            or not manifest["producer"] or manifest.get("files") != inventory):
        raise ValueError("Workspace manifest does not match format or file digests")


def backup(workspace, destination, *, locked=False):
    workspace = Path(workspace).resolve(strict=True)
    destination = Path(destination).resolve()
    if destination.is_relative_to(workspace):
        raise ValueError("Backup destination must be outside the source workspace")
    destination.mkdir(parents=True, exist_ok=True)
    date = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive_name = f"{workspace.name}-{date}-{uuid4().hex}.tar.gz"
    with TemporaryDirectory(dir=destination) as temp:
        temp = Path(temp)
        with ExitStack() as locks:
            if not locked:
                locks.enter_context(workspace_lifecycle(workspace))
                locks.enter_context(workspace_lock(workspace / "data" / ".mcp.lock"))
            for name in DATABASES:
                source = workspace / "data" / name
                with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
                    with closing(sqlite3.connect(temp / name)) as snapshot:
                        db.backup(snapshot)
            with tarfile.open(temp / archive_name, "w:gz") as archive:
                total = count = 0
                seen = {}
                inventory = {}

                def write_member(name, size, source):
                    nonlocal total, count
                    total += size
                    count += 1
                    if total > MAX_ARCHIVE_BYTES or count > MAX_ARCHIVE_FILES:
                        raise ValueError("Workspace exceeds the portable restore limits")
                    member = tarfile.TarInfo(name)
                    member.size = size
                    member.mode = 0o600
                    archive.addfile(member, source)
                    if archive.offset - total > MAX_TAR_METADATA_BYTES - tarfile.RECORDSIZE:
                        raise ValueError("Workspace tar metadata exceeds the portable restore limit")

                def add_file(path, name):
                    portable_parts(name, seen)
                    # A regular hardlinked file is copied by value. The archive never carries link records.
                    with path.open("rb") as source:
                        reader = DigestReader(source)
                        write_member(name, os.fstat(source.fileno()).st_size, reader)
                        inventory[name] = reader.metadata()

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
                manifest = json.dumps({"format": MANIFEST_VERSION, "producer": SERVER_VERSION, "files": inventory},
                                      ensure_ascii=False, sort_keys=True).encode("utf-8")
                if len(manifest) > MAX_MANIFEST_BYTES:
                    raise ValueError("Workspace manifest exceeds the size limit")
                write_member(MANIFEST, len(manifest), BytesIO(manifest))
        if (temp / archive_name).stat().st_size > MAX_ARCHIVE_BYTES:
            raise ValueError("Compressed workspace archive exceeds the size limit")
        result = destination / archive_name
        (temp / archive_name).chmod(0o600)
        (temp / archive_name).replace(result)
    return result


def restore(archive_path, destination, *, expected_sha256=None, require_manifest=False, verification=None):
    """Restore to a new model-disabled workspace, leaving existing workspaces untouched."""
    destination = Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Restore destination already exists")
    archive_path = Path(archive_path)
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Compressed workspace archive exceeds the size limit")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / "workspace"
        staging.mkdir(mode=0o700)
        total_bytes = 0
        seen = {}
        manifest = None
        inventory = {}
        with archive_path.open("rb") as raw:
            digest = sha256()
            for chunk in iter(lambda: raw.read(1024 * 1024), b""):
                digest.update(chunk)
            archive_sha256 = digest.hexdigest()
            if expected_sha256 is not None and archive_sha256 != expected_sha256.lower():
                raise ValueError("Archive does not match the external SHA-256")
            raw.seek(0)
            with gzip.GzipFile(fileobj=raw, mode="rb") as compressed, tarfile.open(
                    fileobj=BoundedTarStream(compressed), mode="r|") as archive:
                for index, member in enumerate(archive, 1):
                    total_bytes += member.size
                    if index > MAX_ARCHIVE_FILES or member.size < 0 or total_bytes > MAX_ARCHIVE_BYTES:
                        raise ValueError("Workspace archive exceeds the extraction limits")
                    if not member.isfile():
                        raise ValueError("Invalid workspace archive entry")
                    if member.name == MANIFEST:
                        if manifest is not None or member.size > MAX_MANIFEST_BYTES:
                            raise ValueError("Duplicate or oversized workspace manifest")
                        with archive.extractfile(member) as source:
                            manifest = source.read()
                        continue
                    parts = portable_parts(member.name, seen)
                    target = staging.joinpath(*parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as source, target.open("xb") as output:
                        target.chmod(0o600)
                        reader = DigestReader(source)
                        shutil.copyfileobj(reader, output)
                        inventory[member.name] = reader.metadata()
        if manifest is not None:
            _check_manifest(manifest, inventory)
        elif require_manifest:
            raise ValueError("Manifest required by the selected restore mode")
        for name, scope in zip(DATABASES, ("main", "tpl")):
            path = staging / "data" / name
            if f"data/{name}" not in inventory:
                raise ValueError("Workspace archive is missing " + name)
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
    if verification is not None:
        verification.update(integrity="manifest_verified" if manifest is not None else "legacy_structure_verified",
                            source="external_digest_matched" if expected_sha256 is not None else "unverified",
                            sha256=archive_sha256)
    return destination


def restore_main(argv=None):
    parser = argparse.ArgumentParser(description=restore.__doc__)
    parser.add_argument("archive")
    parser.add_argument("destination")
    parser.add_argument("--sha256", help="Expected archive digest from an independent trusted record")
    parser.add_argument("--require-manifest", action="store_true", help="Require the current manifest format")
    args = parser.parse_args(argv)
    verification = {}
    target = restore(args.archive, args.destination, expected_sha256=args.sha256,
                     require_manifest=args.require_manifest, verification=verification)
    print(json.dumps({"destination": str(target), **verification}, ensure_ascii=True))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", help="One workspace directory under STUDY_WEB_ROOT")
    parser.add_argument("destination", help="Directory for completed backup archives")
    args = parser.parse_args(argv)
    completed = str(backup(args.workspace, args.destination))
    try:
        print(completed)
    except UnicodeEncodeError:
        print(json.dumps(completed, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
