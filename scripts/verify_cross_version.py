"""Generate frozen-version snapshots and restore them with the current engine."""

from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
from hashlib import sha256
from time import perf_counter
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from learning_web.backup import ISOLATED_MARKER, restore
from store import Store
from tests.test_golden_baseline import client, table_rows


OLD_TREE = "4ed2f671211c619a36075ef45cbbfca2af324299"
BUILD_FIXTURE = """
import json, sys, unittest
from contextlib import closing
from store import Store
from tests.test_golden_baseline import populate

data = populate(unittest.TestCase(), sys.argv[1])
with closing(Store(sys.argv[1])) as store:
    snapshots = [store.snapshot(scope) for scope in ("main", "tpl")]
print(json.dumps([data, snapshots], ensure_ascii=False))
"""

BUILD_PORTABLE = """
import sys
from pathlib import Path
from learning_web.backup import backup

workspace, archives = map(Path, sys.argv[1:])
(workspace / "notes.txt").write_text("Synthetic workspace material", encoding="utf8")
print(backup(workspace, archives))
"""


def verify(tree_ref, version, *, same_schema, portable=False):
    tree = subprocess.check_output(["git", "archive", "--format=zip", tree_ref], cwd=ROOT)
    with TemporaryDirectory(prefix="study-cross-version-") as temp:
        root = Path(temp)
        source = root / "frozen-source"
        with ZipFile(BytesIO(tree)) as archive:
            archive.extractall(source)
        fixture = "tests/test_golden_baseline.py"
        shutil.copyfile(ROOT / fixture, source / fixture)
        log = subprocess.check_output([sys.executable, "-X", "utf8", "-c", BUILD_FIXTURE, str(root / "old-data")],
                                      cwd=source, encoding="utf-8")
        (active, path_id, completed, attempt_id, checkpoint_id), snapshots = json.loads(log)
        destination = root / "restored"
        with closing(Store(destination)) as store, store.operation():
            for scope, snapshot in zip(("main", "tpl"), snapshots):
                original = Path(snapshot["path"])
                shutil.copyfile(original, store.backup_dir / snapshot["snapshot"])
                assert store.restore(snapshot["snapshot"])["scope"] == scope
                after = store.main if scope == "main" else store.tpl
                with closing(sqlite3.connect(original.as_uri() + "?mode=ro", uri=True)) as before:
                    tables = [row[0] for row in before.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                    before_rows, after_rows = table_rows(before, tables), table_rows(after, tables)
                    if scope == "tpl" and all(row[1] != "template_version" for row in before.execute("PRAGMA table_info(tpl_review)")):
                        # A migration cannot infer which revision a legacy verdict reviewed.
                        assert all(row[-1] is None for row in after_rows["tpl_review"])
                        after_rows["tpl_review"] = [row[:-1] for row in after_rows["tpl_review"]]
                    if scope == "main":
                        for name in ("quiz_prompt_fingerprint_v1", "quiz_prompt_fingerprint_v2"):
                            marker = (name, "1")
                            assert marker in after_rows["meta"]
                            if marker not in before_rows["meta"]:
                                after_rows["meta"].remove(marker)
                        # SQLite schema cookies belong to this restored pair, not to the old snapshot.
                        assert store.prepared()
                        for rows in (before_rows, after_rows):
                            rows["meta"] = [marker for marker in rows["meta"]
                                            if marker[0] not in {"runtime_schema_3", "runtime_schema_4"}]
                    assert before_rows == after_rows
                    added = set(store.table_names(scope)) - set(tables)
                    expected = ({"web_receipt", "web_draft", "web_model_run", "web_memory", "memory_item", "memory_content", "recall_event",
                                      "memory_schedule", "practice_plan", "practice_cycle", "practice_slot",
                                      "practice_observation", "practice_cycle_change", "study_agenda", "study_preferences",
                                      "knowledge_note", "knowledge_course", "memory_contact",
                                      "learner_preference", "learner_material", "learner_material_content", "course_diagnostic"} if scope == "main" else set())
                    if scope == "main":
                        expected_ui = {"web_hidden_course", "web_quiz", "web_quiz_retest", "quiz_erratum",
                                       "quiz_erratum_history", "web_inquiry_languages"}
                        assert expected_ui <= set(store.table_names(scope))
                        added -= expected_ui
                    exam_versions = ('0.2.7', '0.2.9', '0.3.0', '0.3.2', '0.3.3', '0.3.8', '0.3.9',
                                     '0.4.0', '0.4.1', '0.4.2', '0.4.3', '0.4.4-rc1.post1', '0.4.4-rc2',
                                     '0.4.4', '0.4.5-rc2', '0.4.5', '0.4.5.post2', '0.4.6-rc1')
                    expected_exam = {'exam_paper'} if scope == 'main' and version not in exam_versions else set()
                    added_v43 = {"learner_material_scope", "quiz_prompt_fingerprint", "learner_material_warning"} - set(tables) if scope == "main" else set()
                    assert added == (set() if same_schema else expected) | expected_exam | added_v43
                    assert all(not rows for rows in table_rows(after, added).values())
            assert store.judgment_history(completed)[0]["attempt_id"] == attempt_id
            assert store.graduation_history(completed)[0]["basis"]["checkpoints"]["B1"] == checkpoint_id
        with client(destination) as mcp:
            assert mcp.ok("learning_state", {"session_id": active})["path"]["path_id"] == path_id
            assert mcp.ok("learning_state", {"session_id": completed})["graduation_validity"]["status"] == "valid"
        if portable:
            origin = root / "old-data"
            archive = Path(subprocess.check_output(
                [sys.executable, "-X", "utf8", "-c", BUILD_PORTABLE, str(origin), str(root / "archives")],
                cwd=source, encoding="utf-8").strip())
            digest = sha256(archive.read_bytes()).hexdigest()
            start = perf_counter()
            recovered = restore(archive, root / "recovered")
            assert (recovered / ISOLATED_MARKER).is_file()
            assert (recovered / "notes.txt").read_bytes() == (origin / "notes.txt").read_bytes()
            with closing(Store(recovered)) as store:
                assert store.path_active(active)["id"] == path_id
                assert store.judgment_history(completed)[0]["attempt_id"] == attempt_id
            print(f"{version} portable workspace: sha256={digest} restored in {perf_counter()-start:.2f}s")
        if version == "0.1.9":
            # Produce fresh snapshots with this checkout, then run the old interpreter entry points.
            payload = subprocess.check_output([sys.executable, "-X", "utf8", "-c", BUILD_FIXTURE, str(root / "new-data")],
                                              cwd=ROOT, encoding="utf8")
            rollback = """
import json, sys, shutil, sqlite3
from contextlib import closing
from pathlib import Path
from store import Store
from tests.test_golden_baseline import client, table_rows
(active, path_id, completed, attempt_id, checkpoint_id), snapshots = json.load(sys.stdin)
dest = Path(sys.argv[1])
with closing(Store(dest)) as store, store.operation():
    for scope, snapshot in zip(("main", "tpl"), snapshots):
        src = Path(snapshot["path"])
        shutil.copyfile(src, store.backup_dir / snapshot["snapshot"])
        assert store.restore(snapshot["snapshot"])["scope"] == scope
        with closing(sqlite3.connect(src)) as previous:
            tables = store.table_names(scope)
            assert table_rows(previous, tables) == table_rows(store.main if scope == "main" else store.tpl, tables)
with client(dest) as mcp:
    assert mcp.ok("learning_state", {"session_id": active})["path"]["path_id"] == path_id
    assert mcp.ok("learning_state", {"session_id": completed})["graduation_validity"]["status"] == "valid"
"""
            subprocess.run([sys.executable, "-X", "utf8", "-c", rollback, str(root / "downgraded")],
                           input=payload, cwd=source, encoding="utf8", check=True)
            print("Current snapshots -> frozen 0.1.9: both databases and resumed courses verified")
        print(f"{version} frozen snapshots -> current engine: both databases and MCP state verified")


if __name__ == "__main__":
    verify("v0.4.6-rc1", "0.4.6-rc1", same_schema=True, portable=True)
    verify("v0.4.5.post2", "0.4.5.post2", same_schema=True, portable=True)
    verify("v0.4.5", "0.4.5", same_schema=True, portable=True)
    verify("a22fc1a012bacfa46e954180e745edbf290a170d", "0.4.5-rc2", same_schema=True, portable=True)
    verify("8f48c6725c6bf9908a32767e7741a1bbe31ff867", "0.4.4", same_schema=True, portable=True)
    verify("3d1b3fb49f73b40915e7e8ea50d7181f7faddebf", "0.4.4-rc2", same_schema=True, portable=True)
    verify("v0.4.4-rc1.post1", "0.4.4-rc1.post1", same_schema=True, portable=True)
    verify("v0.4.3", "0.4.3", same_schema=True, portable=True)
    verify("v0.4.2", "0.4.2", same_schema=True, portable=True)
    verify("v0.4.1", "0.4.1", same_schema=True, portable=True)
    verify("v0.4.0", "0.4.0", same_schema=True, portable=True)
    verify("v0.3.9", "0.3.9", same_schema=True, portable=True)
    verify("v0.3.8", "0.3.8", same_schema=True, portable=True)
    verify("v0.3.3", "0.3.3", same_schema=True, portable=True)
    verify("v0.3.2", "0.3.2", same_schema=True, portable=True)
    verify("v0.3.0", "0.3.0", same_schema=True, portable=True)
    verify("v0.2.9", "0.2.9", same_schema=True, portable=True)
    verify("v0.2.7", "0.2.7", same_schema=True, portable=True)
    verify("v0.2.6", "0.2.6", same_schema=True)
    verify("v0.2.5", "0.2.5", same_schema=True, portable=True)
    verify("v0.1.9", "0.1.9", same_schema=True)
    verify("v0.1.8", "0.1.8", same_schema=True)
    verify(OLD_TREE, "0.0.5", same_schema=False)
    verify("dac8f193038d2febaa99b4095938b4cba2985bd7", "0.1.7", same_schema=True)
