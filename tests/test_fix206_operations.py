"""Regression checks for normal local storage, identity and release operations."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from learning_services.quiz_corrections import BUILT_INS, register
from learning_web.account_export import collect, _canonical
from learning_web.account_retention import RETENTION_SECONDS, initialize_ledger, purge_approved
from learning_web.backup import backup, restore
from learning_web.workspace_registry import WorkspaceReadiness, WorkspaceRegistry
from scripts.verify_wheel import isolated_environment
from server import call_tool
from storage.schema import apply_schema, TPL_DDL
from store import Store
from tests.test_review_ui import QuizModel


class OperationRegressionTests(TestCase):
    def test_abandoned_readiness_sweep_drops_only_the_discarded_batch_failure(self):
        for failure in ("identity", "storage"):
            with self.subTest(failure=failure):
                now = 0

                def next_batch(after, size):
                    if now == 10 and failure == "storage":
                        raise sqlite3.OperationalError("temporary database outage")
                    return [key for key in ("a", "b", "c") if key > after][:size]

                readiness = WorkspaceReadiness(lambda: now != 10 or failure != "identity", next_batch,
                                               lambda keys: now > 0, clock=lambda: now, batch_size=2)
                self.assertFalse(readiness.check())  # a/b failed in the abandoned sweep
                now = 10
                self.assertFalse(readiness.check())
                now = 11
                self.assertFalse(readiness.check())  # a/b healthy; still incomplete
                now = 12
                self.assertTrue(readiness.check())  # c is healthy and this sweep is complete

    def test_template_only_restore_keeps_study_reads_and_readiness_available(self):
        with TemporaryDirectory() as directory:
            registry = WorkspaceRegistry(Path(directory).resolve())
            registry.provision("Student")
            path = registry.path("Student")
            app = registry.application("Student", "default")
            status, opened = app.execute("goals/open", {"raw_goal": "Practice a concept"}, "open")
            self.assertEqual(status, 200)
            with closing(Store(path)) as store, store.operation():
                store.template_io("save", key="study", body={"title": "Before"})
                snap = store.snapshot("tpl")["snapshot"]
                store.template_io("save", key="study", body={"title": "After"})
                store.restore(snap)
                self.assertEqual(store.template_io("load", key="study")["body"]["title"], "Before")
                self.assertTrue(store.prepared())
            self.assertTrue(registry.ready(["Student"], prepared_only=True))
            self.assertEqual(registry.unprepared(["Student"]), [])
            status, recent = app.execute("workspace/recent", {}, None)
            self.assertEqual(status, 200)
            self.assertEqual(recent["history"][0]["id"], opened["session_id"])

    def test_backup_remains_restorable_after_refused_evidence_deletion(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            workspace = root / "source"
            with closing(Store(workspace)) as store:
                sid = store.session_open("Arithmetic", "Practice sums")["session_id"]

                def create_task(prompt):
                    failed, result = call_tool(store, "task_add", {"session_id": sid, "node_code": "n01", "prompt": prompt})
                    self.assertFalse(failed, result)
                    return result["task_id"]

                linked, plain = create_task("2+3"), create_task("5+7")
                evidence = workspace / "notes.txt"
                evidence.write_text("The answer is five.", encoding="utf-8")
                failed, result = call_tool(store, "attach_artifact", {"session_id": sid, "task_id": linked,
                                          "name": evidence.name, "path": str(evidence)})
                self.assertFalse(failed, result)
                failed, reply = call_tool(store, "task_drop", {"session_id": sid, "task_id": linked})
                self.assertTrue(failed, reply)
                self.assertEqual(reply["code"], "E_CONFLICT")
                failed, reply = call_tool(store, "task_drop", {"session_id": sid, "task_id": plain})
                self.assertFalse(failed, reply)
                self.assertTrue(reply["dropped"])
            recovered = restore(backup(workspace, root / "archives"), root / "restored", require_manifest=True)
            with closing(Store(recovered)) as store, store.operation():
                self.assertIsNotNone(store.main.execute("SELECT 1 FROM task WHERE id=?", (linked,)).fetchone())
                self.assertIsNone(store.main.execute("SELECT 1 FROM task WHERE id=?", (plain,)).fetchone())
                self.assertIsNotNone(store.main.execute("SELECT 1 FROM artifact WHERE task_id=?", (linked,)).fetchone())

    def test_template_review_binds_to_read_version_with_legacy_migration_and_restore(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            workspace = root / "source"
            with closing(Store(workspace)):
                pass
            with closing(sqlite3.connect(workspace / "data" / "templates.db")) as db:
                db.execute("DROP TABLE tpl_review")
                apply_schema(db, TPL_DDL.replace(",\n  template_version INTEGER CHECK(template_version > 0)", ""))
                with db:
                    db.execute("INSERT INTO template VALUES ('old','training',1,'{}',NULL,'pending','2026-01-01')")
                    db.execute("INSERT INTO tpl_review VALUES ('earlier','training','rejected','legacy','2026-01-01')")
            with closing(Store(workspace)) as store:
                first = store.template_io("load", key="training")
                failed, result = call_tool(store, "template_review", {"key": "training", "verdict": "rejected"})
                self.assertFalse(failed, result)  # a lone version remains compatible
                store.template_io("save", key="training", body={"duration": 45})
                failed, result = call_tool(store, "template_review", {"key": "training", "verdict": "approved"})
                self.assertTrue(failed, result)  # no guessing across multiple versions
                self.assertEqual(store.template_io("load", key="training")["status"], "pending")
                failed, result = call_tool(store, "template_review", {"key": "training", "verdict": "approved",
                                           "version": first["version"], "reason": "reviewed first version"})
                self.assertFalse(failed, result)
                self.assertEqual(result["version"], 1)
            target = restore(backup(workspace, root / "archives"), root / "restored", require_manifest=True)
            with closing(Store(target)) as store, store.operation():
                self.assertEqual(store.template_io("load", key="training", version=1)["status"], "approved")
                self.assertEqual(store.template_io("load", key="training", version=2)["status"], "pending")
                self.assertEqual([row[0] for row in store.tpl.execute("SELECT template_version FROM tpl_review ORDER BY rowid")],
                                 [None, 1, 1])

    def test_deletion_queue_reports_wait_from_approval_and_preserves_workspace(self):
        from tests.test_accounts import AccountTests as AccountFixture

        fixture = AccountFixture()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        approved_at = 2_000_000_000
        with fixture.db.connect(write=True) as db:
            user = db.execute("SELECT id FROM users WHERE username='Original'").fetchone()[0]
            db.execute("INSERT INTO data_requests VALUES (?,?,?)", (user, "c" * 32, approved_at - 14 * 86400))
        pending = fixture.admin.deletion_requests()[0]
        self.assertIsNone(pending["approved_at"])
        self.assertIsNone(pending["eligible_at"])
        with patch("learning_web.auth_admin.time", return_value=approved_at):
            fixture.admin.approve_deletion("Original", pending["request_id"])
        hold = fixture.admin.deletion_requests()[0]
        self.assertEqual(hold["requested_at"], pending["requested_at"])
        self.assertEqual(hold["approved_at"], approved_at)
        self.assertEqual(hold["eligible_at"], approved_at + RETENTION_SECONDS)
        ledger, checkpoint = fixture.root / "ledger", fixture.root / "checkpoint"
        ledger.mkdir()
        checkpoint.mkdir()
        marker = initialize_ledger(ledger, fixture.registry.root, fixture.db.path.parent, checkpoint=checkpoint)
        iso = datetime.fromtimestamp(hold["eligible_at"], timezone.utc).isoformat()
        with patch("learning_web.account_retention.time", return_value=approved_at):
            with self.assertRaises(ValueError) as early:
                purge_approved(fixture.db, fixture.registry, "Original", pending["request_id"], ledger, marker,
                               checkpoint=checkpoint)
        self.assertIn(iso, str(early.exception))
        self.assertTrue((fixture.registry.path("Original") / "data" / "study.db").is_file())

    def test_owner_export_preserves_learner_visible_quiz_correction_and_digest(self):
        from hashlib import sha256

        with TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            items = QuizModel().generate("review_quiz", "", {}, {}).value["items"]
            replacement = next(iter(BUILT_INS.values()))[1]
            with closing(Store(workspace)) as store, store.operation():
                with store.main:
                    store.main.execute("INSERT INTO knowledge_note(id,question,answer,created_at) VALUES (?,?,?,?)",
                                       ("quiz", "Synthetic question", "Discussion", "2026-01-01"))
                    store.main.execute("INSERT INTO web_quiz(note_id,items,answers) VALUES (?,?,?)",
                                       ("quiz", json.dumps(items), '{"0":1}'))
                    register(store.main, "quiz", 0, "Correct the retired answer", replacement)
            result = collect(workspace, lambda: {"username": "Synthetic"}, lambda: None)
            study = result["records"]["study"]
            self.assertNotIn("quiz_erratum", study)
            self.assertEqual(study["web_quiz"][0]["corrections"], [{"index": 0, "retired": True,
                             "reason": "Correct the retired answer", "replacement": replacement}])
            self.assertEqual(result["section_sha256"]["study"], sha256(_canonical(study)).hexdigest())

    def test_isolated_wheel_environment_never_inherits_deployment_overrides(self):
        env = isolated_environment({"Path": "safe-platform-path", "SystemRoot": "safe-system-root",
                                    "HOST": "0.0.0.0", "PYTHONPATH": "project", "STUDY_AUTH_MODE": "accounts",
                                    "STUDY_AUTH_DB": "other-db", "HTTPS_PROXY": "https://proxy.invalid",
                                    "PIP_INDEX_URL": "https://index.invalid"})
        self.assertEqual(env["Path"], "safe-platform-path")
        self.assertEqual(env["SystemRoot"], "safe-system-root")
        self.assertEqual(env["PIP_NO_INDEX"], "1")
        self.assertEqual(set(env), {"Path", "SystemRoot", "PYTHONUTF8", "PIP_NO_INDEX", "PIP_CONFIG_FILE"})

    @skipUnless(shutil.which("node"), "Node.js is needed for the local account UI fixture")
    def test_account_ui_recovers_ordinary_privacy_failures_and_keeps_complete_downloads(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(["node", "tests/fixtures/fix206_account_ui.cjs"], cwd=root,
                                timeout=15, encoding="utf-8", capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("account UI regression checks passed", result.stdout)
