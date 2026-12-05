# -*- coding: utf-8 -*-
"""存储层测试：会话推进、导图校验、闸门、路径版本、备份回滚、模板隔离。"""

import shutil
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from store import Store  # noqa: E402

NODES = [
    {"code": "n01", "name": "认清题型", "desc": "把题干翻译成知识点", "weight": 0.3,
     "hours": 3, "requires": [], "evidence_type": "recall", "band": "B1"},
    {"code": "n02", "name": "基础公式", "desc": "能默写并解释符号", "weight": 0.3,
     "hours": 4, "requires": [], "evidence_type": "score", "band": "B1"},
    {"code": "n03", "name": "整卷限时", "desc": "80 分钟达目标分", "weight": 0.4,
     "hours": 4, "requires": ["n02"], "evidence_type": "time", "band": "B2"},
]
EDGES = [["n02", "n03"]]


def make_spec(sid):
    return {
        "version": "1.0", "session_id": sid,
        "goal": {"terminal": "85%", "deadline": "2027-01-20", "hours_week": 6},
        "nodes": NODES, "edges": EDGES,
        "bands": [
            {"code": "B1", "name": "地基", "nodes": ["n01", "n02"], "hours": 7,
             "gate": {"type": "score", "threshold": None}},
            {"code": "B2", "name": "冲刺", "nodes": ["n03"], "hours": 4,
             "gate": {"type": "time", "threshold": None}},
            {"code": "B3", "name": "收口", "nodes": ["n03"], "hours": 1,
             "gate": {"type": "score", "threshold": None}},
        ],
        "resources": [],
        "schedule": {"weeks": 8, "hours_week": 6},
    }


class TaskDropTest(unittest.TestCase):
    """删题：没作答的能删，作答过的不许删。"""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.st = Store(self.tmp)
        self.sid = self.st.session_open("t", "g")["session_id"]
        self.st.set_stage(self.sid, "D")

    def tearDown(self):
        self.st.close()

    def test_drop_pending_task(self):
        tid = self.st.task_add(self.sid, "n01", "占位题", "new", "答案")["task_id"]
        res = self.st.task_drop(tid)
        self.assertTrue(res["dropped"])
        left = self.st.main.execute("SELECT COUNT(*) FROM task WHERE id=?", (tid,)).fetchone()[0]
        self.assertEqual(left, 0)

    def test_cannot_drop_answered_task(self):
        tid = self.st.task_add(self.sid, "n01", "做过的题", "new", "答案")["task_id"]
        from coach import Coach
        Coach(self.st).finish(tid, "ok", 10)
        with self.assertRaises(ValueError):
            self.st.task_drop(tid)


class TaskGuardTest(unittest.TestCase):
    """出题守卫：不许重复出同一道，同一考点不许堆。"""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.st = Store(self.tmp)
        self.sid = self.st.session_open("g", "g")["session_id"]
        self.st.set_stage(self.sid, "D")

    def tearDown(self):
        self.st.close()

    def test_reject_duplicate_prompt(self):
        self.st.task_add(self.sid, "n01", "同一道题", "new", "a")
        with self.assertRaises(ValueError):
            self.st.task_add(self.sid, "n01", "同一道题", "new", "a")

    def test_cap_three_pending_per_node(self):
        for i in range(3):
            self.st.task_add(self.sid, "n01", "变式题 %d" % i, "new", "a")
        with self.assertRaises(ValueError):
            self.st.task_add(self.sid, "n01", "变式题 3", "new", "a")


class TaskKindTest(unittest.TestCase):
    """题型：和 kind（new/review）分开存，未知题型直接拒。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sp-kind-")
        self.st = Store(self.tmp)
        self.sid = self.st.session_open("题型", "搞清怎么判")["session_id"]
        self.st.set_stage(self.sid, "D")

    def tearDown(self):
        self.st.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_task_kind_defaults_to_solve(self):
        tid = self.st.task_add(self.sid, "n01", "默认题", "new", "a")["task_id"]
        self.assertEqual(self.st.get_task(tid)["task_kind"], "solve")

    def test_task_kind_is_persisted(self):
        tid = self.st.task_add(self.sid, "n01", "坏模型诊断题", "new", "a",
                               task_kind="debug")["task_id"]
        self.assertEqual(self.st.get_task(tid)["task_kind"], "debug")

    def test_unknown_task_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            self.st.task_add(self.sid, "n01", "奇怪的题", "new", "a", task_kind="draw")

    def test_public_task_keeps_task_kind(self):
        from server import _public_task
        tid = self.st.task_add(self.sid, "n01", "盲测判定题", "new", "a",
                               task_kind="judge")["task_id"]
        pub = _public_task(self.st.get_task(tid))
        self.assertEqual(pub["task_kind"], "judge")
        self.assertNotIn("ref_answer", pub)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sp-test-"))
        self.st = Store(self.tmp)
        self.sid = self.st.session_open("测试", "把基础题做到 85%")["session_id"]

    def tearDown(self):
        self.st.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_stage_moves_by_tool_not_by_hand(self):
        self.assertEqual(self.st.get_session(self.sid)["stage"], "A")
        self.st.goal_confirm(self.sid, "85%", "2027-01-20", 6)
        self.assertEqual(self.st.get_session(self.sid)["stage"], "B")
        self.st.note_upsert(self.sid, "brief", "## 简报\n限时也对。", [])
        self.assertEqual(self.st.get_session(self.sid)["stage"], "C")

    def test_bad_edge_is_rejected(self):
        bad = [dict(n) for n in NODES]
        bad[0] = dict(bad[0], requires=["n99"])
        with self.assertRaises(LookupError):
            self.st.map_upsert(self.sid, bad, EDGES)

    def test_gate_requires_reason_for_low_dim(self):
        with self.assertRaises(ValueError):
            self.st.gate_record(self.sid, "C",
                                {"measurable": 2, "feasible": 3, "evidence": 3,
                                 "prereq": 3, "risk": 3}, {}, [])
        res = self.st.gate_record(self.sid, "C",
                                  {"measurable": 2, "feasible": 3, "evidence": 3,
                                   "prereq": 3, "risk": 3},
                                  {"measurable": "终点只能靠感觉"}, [])
        self.assertEqual(res["verdict"], "NOT_JUDGED")
        self.assertIn("measurable", res["low_dims"])

    def test_path_versions(self):
        spec = make_spec(self.sid)
        self.assertEqual(self.st.path_compile(self.sid, spec)["version"], 1)
        self.assertEqual(self.st.path_compile(self.sid, spec)["version"], 2)
        self.assertEqual(self.st.path_active(self.sid)["version"], 2)

    def test_manual_pass_migration_preserves_records_and_versions(self):
        first = self.st.path_compile(self.sid, make_spec(self.sid))["path_id"]
        for has_path_id in (False, True):
            with self.subTest(has_path_id=has_path_id):
                with self.st.main as db:
                    db.execute("DROP TABLE manual_pass")
                    extra = "path_id TEXT, " if has_path_id else ""
                    db.execute("CREATE TABLE manual_pass (session_id TEXT, band_code TEXT,"
                               " note TEXT, created_at TEXT, " + extra
                               + "PRIMARY KEY(session_id, band_code))")
                    values = (self.sid, "B1", "核对线下练习的书面步骤", "9999-01-01")
                    if has_path_id:
                        db.execute("INSERT INTO manual_pass VALUES (?,?,?,?,?)", (*values, first))
                    else:
                        db.execute("INSERT INTO manual_pass VALUES (?,?,?,?)", values)
                self.st._migrate_main()
                self.st._migrate_main()
                rows = self.st.manual_passes(self.sid)
                self.assertEqual([(row["path_id"], row["note"]) for row in rows], [(first, values[2])])
        second = self.st.path_compile(self.sid, make_spec(self.sid))["path_id"]
        self.assertEqual(self.st.manual_passes(self.sid), [])
        self.st.manual_pass(self.sid, "B1", "在新版独立完成了复测")
        rows = self.st.main.execute("SELECT path_id FROM manual_pass WHERE session_id=?", (self.sid,))
        self.assertEqual({row[0] for row in rows}, {first, second})

    def test_backup_and_restore(self):
        snap = self.st.snapshot("main")["snapshot"]
        self.st.session_open("快照之后", "应被回滚")
        self.assertEqual(len(self.st.main.execute("SELECT id FROM session").fetchall()), 2)
        self.st.restore(snap)
        sessions = self.st.main.execute("SELECT id FROM session").fetchall()
        self.assertEqual(len(sessions), 1)
        self.assertIsNotNone(self.st.get_session(self.sid))

    def test_template_lives_outside_main_db(self):
        self.st.template_io("save", key="t/1", body={"bands": 3}, notes="")
        snap = self.st.snapshot("main")["snapshot"]
        self.st.template_io("save", key="t/1", body={"bands": 4}, notes="第二版")
        self.st.restore(snap)
        # 主库回滚不影响模板区：模板还是最新的 v2
        self.assertEqual(self.st.template_io("load", key="t/1")["body"]["bands"], 4)

    def test_template_list_reads_status_of_latest_version(self):
        self.st.template_io("save", key="training", body={"version": 1})
        self.st.template_io("review", key="training", verdict="rejected")
        self.st.template_io("save", key="training", body={"version": 2})
        self.st.template_io("review", key="training", version=2, verdict="approved")
        self.assertEqual(self.st.template_io("list")["templates"], [
            {"key": "training", "version": 2, "versions": 2, "status": "approved"},
        ])

    def test_template_versions_remain_unique_under_concurrent_writers(self):
        start = Barrier(3)

        def write_templates():
            with closing(Store(self.tmp)) as store:
                start.wait(timeout=10)
                return [store.template_io("save", key="shared", body={})["version"]
                        for _ in range(5)]

        with ThreadPoolExecutor(max_workers=3) as pool:
            workers = [pool.submit(write_templates) for _ in range(3)]
            versions = [version for worker in workers for version in worker.result()]
        self.assertEqual(sorted(versions), list(range(1, 16)))

    def test_legacy_template_database_migrates_on_open_and_restore(self):
        root = self.tmp / "old-project"
        source = root / "data" / "templates.db"
        source.parent.mkdir(parents=True)
        with closing(sqlite3.connect(source)) as conn, conn:
            conn.executescript(
                "CREATE TABLE template(id TEXT PRIMARY KEY, key TEXT NOT NULL, version INTEGER NOT NULL,"
                " body TEXT NOT NULL, notes TEXT, created_at TEXT NOT NULL);"
                "CREATE TABLE tpl_review(id TEXT PRIMARY KEY, key TEXT NOT NULL, verdict TEXT,"
                " reason TEXT, created_at TEXT NOT NULL);"
                "CREATE UNIQUE INDEX idx_tpl_key_ver ON template(key, version);"
            )
            conn.execute("INSERT INTO template VALUES(?,?,?,?,?,?)",
                         ("tp_old", "training", 1, '{"bands": 2}', "早期模板", "2025-01-01"))
        snapshot = self.st.backup_dir / "tpl-legacy.db"
        shutil.copyfile(source, snapshot)
        with closing(Store(root)) as restored:
            self.assertEqual(restored.template_io("load", key="training")["status"], "pending")
        self.st.restore(snapshot.name)
        self.assertEqual(self.st.template_io("list")["templates"], [
            {"key": "training", "version": 1, "versions": 1, "status": "pending"},
        ])
        self.assertEqual(self.st.template_io("load", key="training")["body"], {"bands": 2})
        self.assertEqual(self.st.template_io("save", key="training", body={})["version"], 2)
        self.assertIsNotNone(self.st.get_session(self.sid))

    def test_original_brief_survives_failed_replacement(self):
        original = self.st.note_upsert(self.sid, "brief", "原简报")
        with self.st.main:
            self.st.main.execute(
                "CREATE TRIGGER reject_new_brief BEFORE INSERT ON note"
                " WHEN NEW.body_md = '替换简报' BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.st.note_upsert(self.sid, "brief", "替换简报")
        self.assertEqual(self.st.note_get(self.sid, "brief")["id"], original["note_id"])

    def test_note_get_prefers_latest_row_with_same_timestamp(self):
        with patch("storage.sessions.now", return_value="2025-06-01T10:11:12"):
            self.st.note_upsert(self.sid, "brief", "早期版本", audience="入门")
            latest = self.st.note_upsert(self.sid, "brief", "后续版本", replace=False, audience="入门")
        self.assertEqual(self.st.note_get(self.sid, "brief")["id"], latest["note_id"])
        self.assertEqual(self.st.note_get(self.sid, "brief", "入门")["id"], latest["note_id"])

    def test_task_hint_level_persists(self):
        t = self.st.task_add(self.sid, "n02", "默写公式", "new", "答案", hints=["a", "b", "c"])
        self.st.set_hint_used(t["task_id"], 2)
        self.assertEqual(self.st.get_task(t["task_id"])["hint_used"], 2)


if __name__ == "__main__":
    unittest.main()


class RestoreValidationTest(unittest.TestCase):
    def test_incompatible_snapshot_preserves_active_database(self):
        with tempfile.TemporaryDirectory() as root, closing(Store(root)) as store:
            store.template_io("save", key="keep", body={"retained": True})
            snapshot = store.snapshot("tpl")
            with closing(sqlite3.connect(snapshot["path"])) as bad, bad:
                bad.execute("ALTER TABLE template RENAME COLUMN created_at TO old_created_at")
            with self.assertRaisesRegex(ValueError, "表结构"):
                store.restore(snapshot["snapshot"])
            self.assertEqual(store.template_io("load", key="keep")["body"], {"retained": True})


    def test_local_confirmation_cancels_when_terminal_closes(self):
        import server
        with patch.object(server.sys.stdin, "isatty", return_value=True), patch("builtins.input", side_effect=EOFError):
            self.assertFalse(server._operator_confirmed())


    def test_configured_root_alias_maps_to_canonical_directory(self):
        from local_inputs import input_path
        from errors import ToolError
        with tempfile.TemporaryDirectory() as root:
            canonical = Path(root).resolve()
            alias = canonical.with_name(canonical.name + "-configured-alias")
            data = canonical / "practice.txt"
            data.write_text("exercise", encoding="utf-8")
            self.assertEqual(input_path(alias / data.name, {alias: canonical}), data)
            with self.assertRaises(ToolError):
                input_path(alias / ".." / data.name, {alias: canonical})


    def test_backup_restore_rejects_business_references_without_foreign_keys(self):
        with tempfile.TemporaryDirectory() as root, closing(Store(root)) as store:
            sid = store.session_open("在用会话", "备份复核")["session_id"]
            task = store.task_add(sid, "x", "核对练习记录")["task_id"]
            store.attempt_log(task, None, 5, "ok")
            backup = store.snapshot()
            with closing(sqlite3.connect(backup["path"])) as db, db:
                db.execute("UPDATE attempt SET task_id='missing'")
            with self.assertRaisesRegex(ValueError, "题目引用"):
                store.restore(backup["snapshot"])
            self.assertEqual(store.attempts(sid)[0]["task_id"], task)


    def test_restore_can_explicitly_repair_unreachable_legacy_map_metadata(self):
        with tempfile.TemporaryDirectory() as root, closing(Store(root)) as store:
            sid = store.session_open("正常会话", "读取历史路径")["session_id"]
            store.goal_confirm(sid, "复习原来的路线")
            backup = store.snapshot()
            with closing(sqlite3.connect(backup["path"])) as db, db:
                db.execute("INSERT INTO goal(session_id, terminal) VALUES(?,?)", ("obsolete", "旧草稿"))
            with self.assertRaisesRegex(ValueError, "会话引用"):
                store.restore(backup["snapshot"])
            restored = store.restore(backup["snapshot"], repair_legacy_maps=True)
            self.assertEqual(restored["legacy_orphans_removed"], {"goal": 1})
            self.assertEqual(store.goal_get(sid)["terminal"], "复习原来的路线")
            with closing(sqlite3.connect(backup["path"])) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM goal WHERE session_id='obsolete'").fetchone()[0], 1)


    def test_restore_rejects_broken_map_and_nested_evidence_links(self):
        from test_mvp import spreadsheet_plan
        from planner import build_plan
        from storage.common import _json
        with tempfile.TemporaryDirectory() as root, closing(Store(root)) as store:
            sid = store.session_open("正常课程", "验证各类业务引用")["session_id"]
            store.goal_confirm(sid, "复核账单")
            goal = store.goal_get(sid)
            spec, starters = build_plan(sid, goal, spreadsheet_plan(sid), [])
            path_id = store.path_compile(sid, spec, starters=starters, expected_goal=goal)["path_id"]
            task = store.tasks_for_node(sid, "n01")[0]["id"]
            attempt = store.attempt_log(task, None, 5, "ok", answer="登记两笔支出")["attempt_id"]
            revision = store.judge_answer(task, "ok", "检查已登记的明细和参考要求一致")["revision_id"]
            checkpoint = store.checkpoint_save(sid, path_id, "B1",
                                                {"status": "pass", "practice_evidence": {"n01": [attempt]}})["eval_id"]
            graduation = store.eval_save(sid, "graduation",
                                         {"basis": {"path_id": path_id, "checkpoints": {"B1": checkpoint}}})["eval_id"]
            review = store.eval_save(sid, "checkpoint_review",
                    {"path_id": path_id, "band_code": "B1", "checkpoint_id": checkpoint,
                     "attempt_id": attempt, "node_code": "n01", "judgment_revision_id": revision})["eval_id"]
            corruptions = [
                ("导图边", "UPDATE edge SET dst='missing' WHERE session_id=?", (sid,)),
                ("改判历史的作答", "UPDATE eval SET body=? WHERE id=?",
                 (_json({"attempt_id": "missing", "task_id": task, "node_code": "n01"}), revision)),
                ("阶段证据的作答", "UPDATE eval SET body=? WHERE id=?",
                 (_json({"path_id": path_id, "band_code": "B1", "status": "pass",
                         "practice_evidence": {"n01": ["missing"]}}), checkpoint)),
                ("阶段检查", "UPDATE eval SET body=? WHERE id=?",
                 (_json({"basis": {"path_id": path_id, "checkpoints": {"B1": "missing"}}}), graduation)),
                ("阶段复核的改判记录", "UPDATE eval SET body=? WHERE id=?",
                 (_json({"path_id": path_id, "band_code": "B1", "checkpoint_id": checkpoint,
                         "attempt_id": attempt, "node_code": "n01", "judgment_revision_id": "missing"}), review)),
            ]
            self.assertEqual(store.restore(store.snapshot()["snapshot"])["scope"], "main")
            for error, statement, params in corruptions:
                with self.subTest(error=error):
                    backup = store.snapshot()
                    with closing(sqlite3.connect(backup["path"])) as damaged, damaged:
                        damaged.execute(statement, params)
                    with self.assertRaisesRegex(ValueError, error):
                        store.restore(backup["snapshot"])
                    self.assertEqual(store.path_active(sid)["id"], path_id)
