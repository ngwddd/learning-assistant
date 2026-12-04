"""Portable workspace backup integrity and restored learning-state checks."""
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from learning_services.application import Application
from learning_services.exam_bank import freeze

from learning_web.backup import ISOLATED_MARKER, MANIFEST, backup, portable_parts, restore
from storage import exam_records
from storage.archive_validation import _check_exam_items
from storage.backups import validate_workspace_snapshot
from store import Store
from tests.test_phase2 import create, expect, WebModel


class ArchiveSemanticsTests(TestCase):
    def test_portable_path_tree(self):
        seen = {}
        self.assertEqual(portable_parts("Notes/week1.txt", seen), ("Notes", "week1.txt"))
        self.assertEqual(portable_parts("Notes/week2.txt", seen), ("Notes", "week2.txt"))
        for name in ("notes/week3.txt", "Notes", "Notes/week2.txt/summary.txt"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Conflicting"):
                portable_parts(name, seen)

    def test_manifest_hashes_and_workspace_isolation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with closing(Store(root / "workspace")) as source:
                source.session_open("test", "practice")
                notes = source.root / "notes.txt"
                notes.write_text("Original notes", encoding="utf8")
            archive = backup(root / "workspace", root / "backups")
            with tarfile.open(archive) as tar:
                manifest = json.load(tar.extractfile(MANIFEST))
                self.assertEqual(manifest["format"], 1)
                self.assertTrue(manifest["producer"])
                for name in ("data/study.db", "data/templates.db", "notes.txt"):
                    contents = tar.extractfile(name).read()
                    self.assertEqual(manifest["files"][name],
                                     {"size": len(contents), "sha256": sha256(contents).hexdigest()})
            changed = root / "changed.tar.gz"
            with tarfile.open(archive) as saved, tarfile.open(changed, "w:gz") as modified:
                for member in saved:
                    if member.name == "notes.txt":
                        contents = b"Edited notes"
                        member.size = len(contents)
                        modified.addfile(member, BytesIO(contents))
                    else:
                        modified.addfile(member, saved.extractfile(member))
            with self.assertRaisesRegex(ValueError, "file digests"):
                restore(changed, root / "failed")
            self.assertFalse((root / "failed").exists())
            recovered = restore(archive, root / "recovered")
            self.assertEqual((recovered / "notes.txt").read_text(encoding="utf8"), "Original notes")
            self.assertTrue((recovered / ISOLATED_MARKER).exists())
            self.assertFalse((recovered / MANIFEST).exists())

    def test_hardlinked_attachment_is_saved_by_value(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with closing(Store(root / "workspace")):
                source = root / "workspace" / "original.txt"
                source.write_bytes(b"attachment")
                linked = source.with_name("copy.txt")
                try:
                    os.link(source, linked)
                except OSError as exc:
                    self.skipTest(f"Filesystem cannot create test hardlinks: {exc}")
                archive = backup(source.parent, root / "backups")
            with tarfile.open(archive) as tar:
                for name in ("original.txt", "copy.txt"):
                    self.assertTrue(tar.getmember(name).isfile())
                    self.assertEqual(tar.extractfile(name).read(), b"attachment")
            recovered = restore(archive, root / "restored")
            self.assertFalse(os.path.samefile(recovered / "original.txt", recovered / "copy.txt"))

    def test_ledger_round_trip_and_invalid_accounting(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with closing(Store(root / "source")) as source:
                values = ("run", "goal", "flash", "model", "1", "1", "ok", 24, 2, '{"policy_version":"1"}', "0.1")
                sql = ("INSERT INTO web_model_run(id,task,provider,model,prompt_version,schema_version,status,"
                       "reserved_tokens,requests,policy_meta,cost_usd_estimate) VALUES(?,?,?,?,?,?,?,?,?,?,?)")
                before_charge = source.snapshot()["snapshot"]
                with source.main:
                    source.main.execute(sql, values)
                source.restore(before_charge)
                archive = backup(source.root, root / "backups")
                with closing(Store(restore(archive, root / "recovered"))) as recovered:
                    self.assertEqual(tuple(recovered.main.execute(
                        "SELECT requests,cost_usd_estimate FROM web_model_run").fetchone()), (2, "0.1"))
                fields = (("requests", -1), ("policy_meta", "[]"), ("cost_usd_estimate", "NaN"))
                for field, value in fields:
                    with self.subTest(field=field), self.assertRaisesRegex(ValueError, "模型"):
                        source.main.execute(f"UPDATE web_model_run SET {field}=?", (value,))
                        try:
                            validate_workspace_snapshot(source.main, "main")
                        finally:
                            source.main.rollback()

    def test_frozen_item_validation(self):
        items = freeze("math", [], [])
        self.assertEqual(_check_exam_items(items), {i["id"] for i in items})
        changes = ({"bank_id": None}, {"revision": 0}, {"fingerprint": "unknown"}, {"duration_minutes": -1},
                   {"duration_minutes": 10}, {"key": None},
                   {"key": {"type": "numeric", "expected": "unknown"}},
                   {"key": {"type": "numeric", "expected": "1", "tolerance": "-1"}},
                   {"key": {"type": "exact", "expected": "y", "case_sensitive": "yes"}})
        for change in changes:
            with self.subTest(fields=change), self.assertRaisesRegex(ValueError, "快照试"):
                variant = deepcopy(items)
                variant[0].update(change)
                _check_exam_items(variant)

    def test_exam_and_activity_round_trip_and_semantics(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            application = Application(root / "alpha", WebModel())

            def call(route, args):
                return application.execute(route, args, uuid4().hex)

            scope, _ = create(call)
            target = {**scope, "node_code": "n01"}
            with application.store() as store:
                path = store.path_active(scope["session_id"])
                original = path["spec"]["lessons"]["n01"]
                store.lesson_save(scope["session_id"], path["id"], "n01",
                                  {**original, "terms": ["分类号"], "new_terms": ["分类号"],
                                   "cards": [{"term": "分类号", "oneline": "整理同类账项时使用的标识"}]})
            expect(call, "memory/from_lesson", target)
            with application.store() as store:
                store.eval_save(scope["session_id"], "video_check", {
                    "resource_id": "math-1", "check": {"verified_at": "2026-12-01T01:00:00Z", "level": "unavailable"}})
            expect(call, "media/record", {**target, "path_id": path["id"], "resource_id": "math-1",
                                          "action": "recall", "answer": "A synthetic answer"})
            view = expect(call, "learning/lesson", {**target, "activity": {"action": "view"}})["activity"]
            expect(call, "learning/lesson", {**target, "activity": {"action": "teach", "revision": view["revision"]}})
            paper = expect(call, "exam/prepare", {**target, "track": "math"})["paper"]
            paper = expect(call, "exam/start", {"paper_id": paper["id"]})["paper"]
            scored = expect(call, "exam/submit", {"paper_id": paper["id"], "revision": paper["revision"],
                                          "answers": [], "confirm_blank": True})["paper"]
            reviewed_item = scored["score"]["items"][0]
            expect(call, "exam/appeal", {"paper_id": paper["id"], "item_id": reviewed_item["id"], "reason": "核对答案"})
            archive = backup(root / "alpha", root / "backups")
            with closing(Store(restore(archive, root / "recovered"))) as recovered:
                restored = exam_records.paper(recovered.main, paper["id"])
                self.assertEqual(restored["status"], "scored")
                self.assertIsNone(restored["independent"])
                self.assertEqual(len(restored["items"]), 3)
                self.assertEqual(recovered.main.execute(
                    "SELECT count(*) FROM eval WHERE kind='course_recall_alignment'").fetchone()[0], 1)
                with self.assertRaisesRegex(ValueError, "回忆证据"):
                    recovered.main.execute(
                        "UPDATE eval SET body=json_set(body,'$.revision',100) WHERE kind='course_recall_alignment'")
                    try:
                        validate_workspace_snapshot(recovered.main, "main")
                    finally:
                        recovered.main.rollback()
                fields = (("reviews", "[{}]"), ("answers", "[]"), ("items", "[]"), ("items", "{"),
                          ("independent", 2), ("ended_at", "n/a"), ("node_code", "absent"))
                for field, value in fields:
                    with self.subTest(field=field), self.assertRaisesRegex(ValueError, "试|考|时间|记录"):
                        recovered.main.execute(f"UPDATE exam_paper SET {field}=?", (value,))
                        try:
                            validate_workspace_snapshot(recovered.main, "main")
                        finally:
                            recovered.main.rollback()
                with recovered.main:
                    recovered.main.execute("UPDATE eval SET body=json_set(body,'$.assistance',5) WHERE kind='node_activity'")
                broken = backup(recovered.root, root / "backups")
                with self.assertRaisesRegex(ValueError, "活动"):
                    restore(broken, root / "rejected")
                self.assertFalse((root / "rejected").exists())
