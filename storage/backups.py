"""Snapshots and independent restoration of the two databases."""

from __future__ import annotations

import sqlite3
import uuid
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
        source = sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            healthy = source.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not healthy or not required <= tables:
                raise ValueError("快照损坏或与目标库类型不符：%s" % name)
            recovery = self.snapshot(scope)["snapshot"]
            source.backup(self.main if scope == "main" else self.tpl)
        except sqlite3.DatabaseError as exc:
            raise ValueError("无法读取或还原快照：%s" % name) from exc
        finally:
            source.close()
        if scope == "main":
            self._migrate_main()
        else:
            self._migrate_tpl()
        return {"restored": name, "scope": scope, "recovery_snapshot": recovery}

    def table_names(self, scope: str = "main"):
        conn = self.main if scope == "main" else self.tpl
        return sorted(r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall())
