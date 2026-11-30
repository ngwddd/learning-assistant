"""Deployment HTTP boundaries and backup round-trip."""

from contextlib import closing
from pathlib import Path
import sqlite3
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase

from learning_web.backup import backup
from store import Store
from tests.test_phase1_http import running


class DeploymentTest(TestCase):
    def test_authenticated_rate_limit_is_per_workspace_and_origin_checked_first(self):
        with TemporaryDirectory() as folder, running(folder, None, requests_per_minute=1) as call:
            args = {"raw_goal": "learn geography"}
            self.assertEqual(call("goals/open", args, origin="https://wrong.example")[0], 403)
            self.assertEqual(call("goals/open", args, origin="https://allowed.example")[0], 200)
            status, body = call("goals/open", args)
            self.assertEqual((status, body["code"], body["retry_after_s"]), (429, "E_RATE_LIMIT", 60))
            self.assertEqual(call("goals/open", args, token="beta")[0], 200)

    def test_archive_preserves_databases_and_material(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            workspace = root / "student"
            with closing(Store(workspace)) as store:
                goal = store.session_open("learn geography", "geography")["session_id"]
            (workspace / "notes.txt").write_text("contour lines", encoding="utf8")
            archive = backup(workspace, root / "backups")
            with tarfile.open(archive) as saved:
                self.assertEqual(set(saved.getnames()), {"data/study.db", "data/templates.db", "notes.txt"})
                self.assertEqual(saved.extractfile("notes.txt").read(), b"contour lines")
                candidate = root / "recovered.db"
                candidate.write_bytes(saved.extractfile("data/study.db").read())
            with closing(sqlite3.connect(candidate)) as db:
                self.assertEqual(db.execute("SELECT id FROM session").fetchone()[0], goal)
