"""SQLite connection lifecycle and stable Store facade."""

from contextlib import contextmanager
import os
from pathlib import Path

from errors import ToolError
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
from storage.workspace_lock import workspace_lifecycle, workspace_lock
from storage.security_gateway import connect, query_deadline, restrict


STUDY_TABLES = frozenset("""
meta session goal term note node edge path gate task attempt review eval
dig artifact research manual_pass manual_pass_by_path knowledge_note memory_contact knowledge_course
learner_preference learner_material learner_material_content learner_material_scope learner_material_warning course_diagnostic
web_receipt web_draft web_memory web_inquiry_languages web_hidden_course
web_quiz web_quiz_retest quiz_prompt_fingerprint quiz_erratum quiz_erratum_history web_model_run
memory_item memory_content recall_event memory_schedule practice_plan practice_cycle
practice_slot practice_observation practice_cycle_change study_agenda study_preferences exam_paper
""".split())
RUNTIME_SCHEMA = "runtime_schema_3"


def _runtime_signatures(main, templates):
    return ":".join(str(db.execute("PRAGMA schema_version").fetchone()[0]) for db in (main, templates))


def runtime_prepared(main, templates):
    marker = main.execute("SELECT value FROM meta WHERE key=?", (RUNTIME_SCHEMA,)).fetchone()
    return bool(marker and marker[0] == _runtime_signatures(main, templates))


class Store(SessionRecords, PlanRecords, PracticeRecords, AssessmentRecords, EvidenceRecords, TemplateRecords,
            BackupRecords, LessonRecords):
    def __init__(self, root, *, input_roots=(), schema_cache=None, runtime=False, create=True, prepared_only=False):
        self._schema_cache = schema_cache
        self._runtime = runtime
        self._prepared_only = prepared_only
        self._mode = "rwc" if create else "rw"
        self.root = Path(root).resolve()
        configured = [part for part in os.environ.get("STUDY_PATH_INPUT_ROOTS", "").split(os.pathsep) if part]
        self.input_roots = {self.root: self.root, Path(root).absolute(): self.root}
        for entry in (*input_roots, *configured):
            requested = _local_path(entry).absolute()
            canonical = requested.resolve()
            self.input_roots.update({requested: canonical, canonical: canonical})
        self.data_dir = self.root / "data"
        self.backup_dir = self.data_dir / "backups"
        self.main_path = self.data_dir / "study.db"
        self.tpl_path = self.data_dir / "templates.db"
        self.input_exclusions = (self.backup_dir, self.main_path, self.tpl_path, self.data_dir / "web",
                                 *(self.data_dir / (name + suffix)
                                   for name in ("study.db", "templates.db")
                                   for suffix in ("-wal", "-shm", "-journal")))
        self.root.parent.mkdir(parents=True, exist_ok=True)
        with workspace_lifecycle(self.root):
            if not prepared_only:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                self.backup_dir.mkdir(parents=True, exist_ok=True)
            with workspace_lock(self.data_dir / ".mcp.lock"):
                try:
                    self.open()
                except BaseException:
                    self.close()
                    raise

    @contextmanager
    def operation(self):
        with workspace_lifecycle(self.root), workspace_lock(self.data_dir / ".mcp.lock"):
            yield

    def local_input(self, value):
        return input_path(value, self.input_roots, self.input_exclusions)

    def open(self):
        if self._prepared_only:
            self.main = connect(self.main_path, mode="rw")
            self.tpl = connect(self.tpl_path, mode="rw")
            self._restrict_runtime()
            if not self.prepared():
                raise ToolError("E_STORAGE", "工作区需要维护检查才能继续")
            return self
        self._maintain_schema()
        if self._runtime:
            self._restrict_runtime()
        return self

    def _maintain_schema(self):
        self.main = connect(self.main_path, mode=self._mode)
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

        self.tpl = connect(self.tpl_path, mode=self._mode)
        if not self._known_schema(self.tpl_path, self.tpl):
            apply_schema(self.tpl, TPL_DDL)
            self._migrate_tpl()
            self._remember_schema(self.tpl_path, self.tpl)
        self._stamp_runtime_schema()

    def _stamp_runtime_schema(self):
        signatures = _runtime_signatures(self.main, self.tpl)
        with self.main:
            self.main.execute("INSERT INTO meta VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value "
                              "WHERE meta.value<>excluded.value", (RUNTIME_SCHEMA, signatures))

    def prepared(self):
        return runtime_prepared(self.main, self.tpl)

    def _restrict_runtime(self):
        restrict(self.main, STUDY_TABLES)
        restrict(self.tpl, frozenset({"template", "tpl_review"}))
        for db in (self.main, self.tpl):
            query_deadline(db, 15)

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
