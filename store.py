"""SQLite connection lifecycle and stable Store facade."""

import os
import sqlite3
from pathlib import Path

from local_inputs import _local_path, input_path
from storage.schema import MAIN_DDL, TPL_DDL, apply_schema, import_legacy_cards, migrate_main, migrate_tpl, migrate_web_ledger
from storage.sessions import SessionRecords
from storage.plans import PlanRecords
from storage.practice import PracticeRecords
from storage.assessments import AssessmentRecords
from storage.evidence import EvidenceRecords
from storage.templates import TemplateRecords
from storage.backups import BackupRecords
from storage.lessons import LessonRecords
from storage.workspace_lock import workspace_lock


class Store(SessionRecords, PlanRecords, PracticeRecords, AssessmentRecords, EvidenceRecords, TemplateRecords,
            BackupRecords, LessonRecords):
    def __init__(self, root, *, input_roots=(), schema_cache=None):
        self._schema_cache = schema_cache
        self.root = Path(root).resolve()
        configured = [part for part in os.environ.get("STUDY_PATH_INPUT_ROOTS", "").split(os.pathsep) if part]
        self.input_roots = {self.root: self.root, Path(root).absolute(): self.root}
        for entry in (*input_roots, *configured):
            requested = _local_path(entry).absolute()
            canonical = requested.resolve()
            self.input_roots.update({requested: canonical, canonical: canonical})
        self.data_dir = self.root / "data"
        self.backup_dir = self.data_dir / "backups"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.main_path = self.data_dir / "study.db"
        self.tpl_path = self.data_dir / "templates.db"
        self.input_exclusions = (self.backup_dir, self.main_path, self.tpl_path, self.data_dir / "web",
                                 *(self.data_dir / (name + suffix)
                                   for name in ("study.db", "templates.db")
                                   for suffix in ("-wal", "-shm", "-journal")))
        with self.operation():
            try:
                self.open()
            except BaseException:
                self.close()
                raise

    def operation(self):
        return workspace_lock(self.data_dir / ".mcp.lock")

    def local_input(self, value):
        return input_path(value, self.input_roots, self.input_exclusions)

    def open(self):
        self.main = sqlite3.connect(str(self.main_path))
        self.main.row_factory = sqlite3.Row
        self.main.execute("PRAGMA foreign_keys=ON")
        if self._known_schema(self.main_path, self.main):
            import_legacy_cards(self.main)
        else:
            apply_schema(self.main, MAIN_DDL)
            self.main.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', '1.0')"
            )
            self.main.commit()
            self._migrate_main()
            self._remember_schema(self.main_path, self.main)
        migrate_web_ledger(self.main, self.data_dir / 'web' / 'ledger.db')

        self.tpl = sqlite3.connect(str(self.tpl_path))
        self.tpl.row_factory = sqlite3.Row
        if not self._known_schema(self.tpl_path, self.tpl):
            apply_schema(self.tpl, TPL_DDL)
            self._migrate_tpl()
            self._remember_schema(self.tpl_path, self.tpl)
        return self

    @staticmethod
    def _schema_identity(path, connection):
        stat = path.stat()
        return stat.st_dev, stat.st_ino, connection.execute("PRAGMA schema_version").fetchone()[0]

    def _known_schema(self, path, connection):
        return self._schema_cache is not None and self._schema_cache.get(path) == self._schema_identity(path, connection)

    def _remember_schema(self, path, connection):
        if self._schema_cache is not None:
            self._schema_cache[path] = self._schema_identity(path, connection)

    def close(self):
        for conn in (getattr(self, "main", None), getattr(self, "tpl", None)):
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass

    def _migrate_main(self):
        migrate_main(self.main)

    def _migrate_tpl(self):
        migrate_tpl(self.tpl)
