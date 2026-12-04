"""Filesystem layout for deployed user workspaces."""

from contextlib import closing
from pathlib import Path
import sqlite3
from storage.security_gateway import connect


def workspace_paths(root, names):
    root = Path(root).resolve()
    paths = {name: root / name for name in names}
    if len(set(paths.values())) != len(paths):
        raise ValueError("工作区必须有不同的目录")
    for path in paths.values():
        databases(path)
    return paths


def databases(workspace):
    data = workspace / "data"
    files = (data / "study.db", data / "templates.db")
    if any(path.resolve() != path for path in (workspace, data, *files)):
        raise ValueError("工作区目录和数据库必须使用自己的实际路径")
    return files


def ready(workspaces):
    try:
        for workspace in workspaces:
            for path in databases(workspace):
                with closing(connect(path, mode="ro", timeout=1)) as db:
                    db.execute("PRAGMA schema_version").fetchone()
    except (sqlite3.Error, OSError, ValueError):
        return False
    return True
