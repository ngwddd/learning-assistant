"""Regress actual process interruption, migrated receipts and HTTPS review state."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from errors import ToolError
from learning_web.application import Application
from learning_web.records import request_digest
from learning_web.views import public_result
from store import Store
from tests.test_phase1_http import FixtureModel, running


class RC2RecoveryTest(unittest.TestCase):
    def test_crash_before_and_after_atomic_receipt(self):
        request = {"raw_goal": "recover once"}
        runner = """
import os, sys
from learning_web.application import Application
from learning_web import records

app = Application(sys.argv[1])
if sys.argv[2] == "before":
    records.save_receipt = lambda *args: os._exit(27)
app.execute("goals/open", {"raw_goal": "recover once"}, "same-key")
os._exit(27)
"""
        for direction, prior in (("before", 0), ("after", 1)):
            with self.subTest(direction=direction), TemporaryDirectory() as root:
                process = subprocess.run([sys.executable, "-X", "utf8", "-c", runner, root, direction],
                                         check=False, timeout=15)
                self.assertEqual(process.returncode, 27)
                app = Application(root)
                self.assertEqual(len(app.execute("learning/state", {}, None)[1]["sessions"]), prior)
                status, record = app.execute("goals/open", request, "same-key")
                self.assertEqual(status, 200)
                self.assertEqual(len(app.execute("learning/state", {}, None)[1]["sessions"]), 1)
                self.assertEqual(app.execute("goals/open", request, "same-key"), (200, record))
                with self.assertRaises(ToolError) as mismatch:
                    app.execute("goals/open", {"raw_goal": "different"}, "same-key")
                self.assertEqual(mismatch.exception.code, "E_CONFLICT")

    def test_imports_legacy_receipt_and_restores_new_ledger_with_course(self):
        with TemporaryDirectory() as root, TemporaryDirectory() as destination:
            app = Application(root)
            args = {"raw_goal": "sample"}
            with closing(Store(root)) as store:
                item = store.session_open("sample", "sample")
                sid = item["session_id"]
            legacy = Path(root, "data", "web", "ledger.db")
            digest = request_digest("goals/open", args)
            with closing(sqlite3.connect(legacy)) as old, old:
                old.executescript("""
                    CREATE TABLE receipts (id TEXT PRIMARY KEY,digest TEXT,response TEXT);
                    CREATE TABLE drafts (id TEXT PRIMARY KEY,plan TEXT,goal TEXT);
                    CREATE TABLE model_runs (id TEXT,task TEXT,provider TEXT,model TEXT,prompt_version TEXT,
                        schema_version TEXT,status TEXT,reserved_tokens INTEGER,request_id TEXT,elapsed_ms INTEGER,
                        input_tokens INTEGER,output_tokens INTEGER);
                    """)
                old.executemany("INSERT INTO receipts VALUES (?,?,?)",
                                [("old", digest, json.dumps([200, item])), ("uncertain", digest, None)])
            self.assertEqual(app.execute("goals/open", args, "old")[1]["session_id"], sid)
            with self.assertRaises(ToolError) as error:
                app.execute("goals/open", args, "uncertain")
            self.assertEqual(error.exception.code, "E_LEGACY_RECEIPT")
            status, created = app.execute("goals/open", {"raw_goal": "new"}, "after-migration")
            self.assertEqual(status, 200)
            with closing(Store(root)) as source, closing(Store(destination)) as target:
                snap = source.snapshot()
                (target.backup_dir / snap["snapshot"]).write_bytes(Path(snap["path"]).read_bytes())
                target.restore(snap["snapshot"])
            restored = Application(destination)
            self.assertEqual(restored.execute("goals/open", {"raw_goal": "new"}, "after-migration"), (200, created))
            self.assertEqual(len(restored.execute("learning/state", {}, None)[1]["sessions"]), 2)
            self.assertTrue(legacy.is_file())

    def test_state_projection_drops_unknown_answer_fields(self):
        value = {"session_id": "s", "fake_new_private_field": "answer-at-root",
                 "path": {"path_id": "p", "future_answer_key": "answer-at-path", "spec": {
                     "goal": {"terminal": "x"}, "edges": [],
                     "nodes": [{"code": "n01", "name": "节点", "future_answer": 777}],
                     "bands": [], "internal_payload": "answer-at-spec"}},
                 "pending_judgments": [{"attempt_id": "a", "task_id": "t", "unknown": "private"}]}
        exposed = public_result("learning/state", value)
        self.assertNotIn("answer-at", str(exposed))
        self.assertNotIn("777", str(exposed))
        self.assertEqual(exposed["pending_judgments"][0]["next"]["arguments"]["attempt_id"], "a")

    def test_undecidable_reappears_after_restart_and_accepts_supplement(self):
        model = FixtureModel()
        model.open_answer = True
        model.verdict = "undecidable"
        with TemporaryDirectory() as root:
            with running(root, model) as call:
                _, item = call("goals/open", {"raw_goal": "学习记账"})
                scope = {"session_id": item["session_id"]}
                call("goals/confirm", {**scope, "terminal": "核对两笔费用"})
                _, draft = call("plans/generate", scope)
                _, plan = call("plans/publish", {"draft_id": draft["draft_id"]})
                task = plan["first_session"]["tasks"][0]["id"]
                call("learning/lesson", {**scope, "node_code": "n01", "completed": True})
                _, started = call("learning/submit", {**scope, "task_id": task, "answer": "记录了两笔"})
                _, status = call("learning/state", scope)
                action = status["pending_judgments"][0]["next"]
                self.assertEqual(action["arguments"]["attempt_id"], started["attempt_id"])
                _, first = call(action["path"], action["arguments"])
                self.assertEqual(first["review_status"], "needs_evidence")
            model.verdict = "ok"
            with running(root, model) as call:
                _, state = call("learning/state", scope)
                pending = state["pending_judgments"][0]
                self.assertEqual(pending["review_status"], "needs_evidence")
                second = call(pending["next"]["path"], {**pending["next"]["arguments"],
                              "supporting_evidence": "第一行公交四元，第二行午餐十一元。"})
                self.assertEqual((second[0], second[1]["review_status"]), (200, "completed"))
                self.assertEqual(call("learning/state", scope)[1]["pending_judgments"], [])
            with closing(Store(Path(root) / "alpha")) as store:
                history = store.judgment_history(scope["session_id"])
                self.assertEqual([item["current"]["result"] for item in history], ["ok", "undecidable"])
                self.assertIn("公交四元", history[0]["supporting_evidence"])
                self.assertEqual(len(store.attempts(scope["session_id"])), 1)
