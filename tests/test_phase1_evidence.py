"""Corrections and restore-reference regressions for Phase 1."""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from storage.common import _json
from store import Store
from tests.test_golden_baseline import client, populate


class PhaseOneEvidenceTest(unittest.TestCase):
    def test_assurance_change_requires_graduation_confirmation(self):
        with TemporaryDirectory() as root:
            _, _, sid, _, _ = populate(self, root)
            with closing(Store(root)) as store, store.operation():
                last = store.graduation_history(sid)[0]
                tid = store.attempts(sid)[-1]["task_id"]
                new_grade = store.judge_answer(tid, "ok", "人工逐项对照原记录核验准确且确实分了两行", human=True)
                self.assertEqual(new_grade["assurance"], "human_review")
            with client(root) as mcp:
                args = {"session_id": sid}
                state = mcp.ok("learning_state", args)
                self.assertEqual(state["graduation_validity"]["status"], "needs_confirmation")
                passed = mcp.ok("graduation", args)
                self.assertEqual(passed["graduation_validity"]["status"], "valid")
                self.assertEqual(passed["graduation_history"][0]["basis"]["latest_assurance_revision"],
                                 new_grade["revision_id"])
                self.assertEqual(passed["graduation_history"][1], last)

    def test_restore_checks_scan_owner_and_attachment_hash_without_reading_files(self):
        with TemporaryDirectory() as root, closing(Store(root)) as store:
            sid = store.session_open("合成课程", "核查引用")["session_id"]
            other = store.session_open("另一个测试课程", "核查归属")["session_id"]
            own_scan = store.dig_save(sid, root, "quote", 1, ["material.txt"])["dig_id"]
            other_scan = store.dig_save(other, root, "quote", 1, ["material.txt"])["dig_id"]
            store.research_add(sid, "历史资料", [], [])
            research = store.research_add(sid, "引用材料", [], [], dig_id=own_scan)["research_id"]
            artifact_path = Path(root, "material.txt")
            artifact_path.write_text("synthetic", encoding="utf-8")
            artifact = store.attach_artifact(sid, "测试附件", str(artifact_path))
            artifact_path.unlink()
            path = store.path_compile(sid, {"bands": [{"code": "B1"}]})["path_id"]
            checkpoint = store.checkpoint_save(sid, path, "B1", {"status": "pass", "results": {},
                "measurement": {"artifact_id": artifact["artifact_id"], "sha256": artifact["sha256"]}})["eval_id"]
            valid = store.snapshot()
            self.assertEqual(store.restore(valid["snapshot"])["scope"], "main")
            corrupt = [
                ("调研的扫描记录", "UPDATE research SET dig_id=? WHERE id=?", (other_scan, research)),
                ("调研的扫描记录", "UPDATE research SET dig_id=? WHERE id=?", ("missing", research)),
                ("阶段检查的附件", "UPDATE eval SET body=? WHERE id=?",
                 (_json({"path_id": path, "band_code": "B1", "submission_artifact_id": "missing"}), checkpoint)),
                ("哈希不一致", "UPDATE artifact SET sha256=? WHERE id=?", ("0"*64, artifact["artifact_id"])),
            ]
            for message, sql, params in corrupt:
                with self.subTest(message=message):
                    bad = store.snapshot()
                    with closing(sqlite3.connect(bad["path"])) as target, target:
                        target.execute(sql, params)
                    with self.assertRaisesRegex(ValueError, message):
                        store.restore(bad["snapshot"])
                    self.assertEqual(store.path_active(sid)["id"], path)
