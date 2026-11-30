"""Deployment HTTP boundaries and backup round-trip."""

from contextlib import closing
from pathlib import Path
from io import BytesIO
import sqlite3
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase

from learning_web.backup import backup, restore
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
                store.template_io("save", key="map", body={"skill": "contours"})
            (workspace / "notes.txt").write_text("contour lines", encoding="utf8")
            archive = backup(workspace, root / "backups")
            with tarfile.open(archive) as saved:
                self.assertEqual(set(saved.getnames()), {"data/study.db", "data/templates.db", "notes.txt"})
                self.assertEqual(saved.extractfile("notes.txt").read(), b"contour lines")
            with closing(Store(restore(archive, root / "recovered"))) as store:
                self.assertEqual(store.get_session(goal)["id"], goal)
                self.assertEqual(store.template_io("load", key="map")["body"], {"skill": "contours"})
            self.assertEqual((root / "recovered" / "notes.txt").read_text(encoding="utf8"), "contour lines")
            with self.assertRaises(FileExistsError):
                restore(archive, root / "recovered")
            with self.assertRaises(ValueError):
                backup(workspace, workspace / "backups")

    def test_invalid_archive_does_not_publish_workspace(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "invalid.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                entry = tarfile.TarInfo("data/study.db")
                data = b"not a sqlite database"
                entry.size = len(data)
                tar.addfile(entry, BytesIO(data))
            with self.assertRaises(sqlite3.DatabaseError) as error:
                restore(archive, root / "recovered")
            self.assertIn("database", str(error.exception))
            self.assertFalse((root / "recovered").exists())

    def test_unauthenticated_requests_use_global_budget(self):
        with TemporaryDirectory() as folder, running(folder, None, preauth_per_minute=1) as call:
            args = {"raw_goal": "learn geography"}
            self.assertEqual(call("goals/open", args, token=None)[0], 401)
            self.assertEqual(call("goals/open", args, token="beta")[0], 429)
