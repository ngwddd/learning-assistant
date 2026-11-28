"""Snapshots and independent restoration of the two databases."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from tempfile import TemporaryDirectory
from storage.schema import MAIN_DDL, TPL_DDL, migrate_main, migrate_tpl
from pathlib import Path
import learning_clock


class BackupRecords:
    def snapshot(self, scope: str = "main") -> dict:
        if scope not in ("main", "tpl"):
            raise ValueError("scope 只能是 main 或 tpl")
        src = self.main if scope == "main" else self.tpl
        stamp = learning_clock.current().strftime("%Y%m%d-%H%M%S-%f")[:-3]
        name = "%s-%s-%s.db" % (scope, stamp, uuid.uuid4().hex[:8])
        path = self.backup_dir / name
        dst = sqlite3.connect(str(path))
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
        return {"snapshot": name, "path": str(path), "bytes": path.stat().st_size}

    def backups(self):
        rows = []
        for p in sorted(self.backup_dir.glob("*.db")):
            if p.name.startswith(("main-", "tpl-")):
                scope = p.name.split("-", 1)[0]
            else:
                scope = "legacy"
            rows.append({"snapshot": p.name, "scope": scope, "bytes": p.stat().st_size,
                         "restorable": scope != "legacy"})
        return {"backups": rows}

    def restore(self, snapshot: str) -> dict:
        name = Path(snapshot).name
        src = self.backup_dir / name
        if name != snapshot or src.suffix != ".db" or not name.startswith(("main-", "tpl-")):
            raise ValueError("请传 backup_io list 返回的快照名")
        if not src.is_file() or src.is_symlink() or src.resolve().parent != self.backup_dir.resolve():
            raise LookupError("快照不存在：%s" % name)
        scope = "main" if name.startswith("main-") else "tpl"
        required = (
            {"meta", "session", "goal", "term", "note", "node", "edge", "path",
             "gate", "task", "attempt", "review", "eval"}
            if scope == "main" else {"template", "tpl_review"}
        )
        target = self.main if scope == "main" else self.tpl
        ddl, migrate = (MAIN_DDL, migrate_main) if scope == "main" else (TPL_DDL, migrate_tpl)
        try:
            with TemporaryDirectory(prefix="restore-", dir=self.backup_dir) as stage:
                with closing(sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)) as source, \
                     closing(sqlite3.connect(str(Path(stage) / "candidate.sqlite"))) as candidate, \
                     closing(sqlite3.connect(":memory:")) as reference:
                    _check_database(source, required)
                    source.backup(candidate)
                    migrate(candidate)
                    reference.executescript(ddl)
                    migrate(reference)
                    _check_database(candidate, _tables(reference), reference)
                    recovery = self.snapshot(scope)["snapshot"]
                    # SQLite commits the destination only when the backup completes.
                    candidate.backup(target)
        except sqlite3.DatabaseError as exc:
            raise ValueError("无法读取、迁移或还原快照：%s" % name) from exc
        return {"restored": name, "scope": scope, "recovery_snapshot": recovery}

    def table_names(self, scope: str = "main"):
        conn = self.main if scope == "main" else self.tpl
        return sorted(r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall())


def _tables(conn):
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if not row[0].startswith("sqlite_")}


def _check_database(conn, required, reference=None):
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or not required <= _tables(conn):
        raise ValueError("快照损坏或与目标库类型不符")
    if reference is None:
        return
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("快照含无效的数据引用")
    for name in required:
        expected = {row[1]: (row[2], row[5]) for row in reference.execute("PRAGMA table_info(" + name + ")")}
        actual = {row[1]: (row[2], row[5]) for row in conn.execute("PRAGMA table_info(" + name + ")")}
        if any(actual.get(column) != definition for column, definition in expected.items()):
            raise ValueError("快照表结构不兼容：" + name)
        expected_refs = {tuple(row[2:8]) for row in reference.execute("PRAGMA foreign_key_list(" + name + ")")}
        actual_refs = {tuple(row[2:8]) for row in conn.execute("PRAGMA foreign_key_list(" + name + ")")}
        if not expected_refs <= actual_refs:
            raise ValueError("快照数据关系不兼容：" + name)
    queries = ("SELECT spec FROM path", "SELECT constraints FROM goal") if "path" in required else (
        "SELECT body FROM template",)
    for query in queries:
        for (value,) in conn.execute(query):
            try:
                if value is not None and not isinstance(json.loads(value), dict):
                    raise ValueError()
            except (ValueError, TypeError, RecursionError) as exc:
                raise ValueError("快照路径、目标或模板含不可读数据") from exc
