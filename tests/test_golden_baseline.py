"""Create synthetic Alpha data, restore both snapshots elsewhere, and resume over MCP."""

from contextlib import closing, contextmanager
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest

from e2e_mcp import Client
from store import Store
from test_mvp import spreadsheet_plan


@contextmanager
def client(root):
    connection = Client(root)
    try:
        yield connection
    finally:
        connection.close()
        connection.proc.stdout.close()
        connection.proc.stderr.close()


def launch(connection, title, *, single_node=False):
    sid = connection.ok("session_open", {"title": title, "raw_goal": "用虚构数据练习支出登记"})["session_id"]
    connection.ok("goal_confirm", {"session_id": sid, "terminal": "做出可核对的支出汇总", "hours_week": 2})
    draft = spreadsheet_plan(sid)
    if single_node:
        draft["bands"] = draft["bands"][:1]
        band = draft["bands"][0]
        band["skills"] = band["skills"][:1]
        band["checkpoint"]["criteria"] = ["逐项核对费用金额"]
    return sid, draft, connection.ok("plan_launch", draft)


def table_rows(connection, tables):
    return {table: sorted((tuple(row) for row in connection.execute(
        'SELECT * FROM "%s"' % table)), key=repr) for table in tables}


def populate(checks, origin):
    with client(origin) as mcp:
        active, draft, version_one = launch(mcp, "黄金样例一 · 学习中")
        draft["base_version"] = version_one["version"]
        draft["out_of_scope"].append("多币种换算")
        version_two = mcp.ok("plan_launch", draft)
        checks.assertEqual((version_one["version"], version_two["version"]), (1, 2))

        completed, _, plan = launch(mcp, "黄金样例二 · 已结课", single_node=True)
        args = {"session_id": completed}
        first = plan["first_session"]["tasks"][0]["id"]
        answer = mcp.ok("finish", {"task_id": first, "answer": "咖啡与地铁分别登记", "result": "ok",
                                   "judge_reason": "对照示例核对了费用名称及对应的登记行"})
        checks.assertEqual(answer["result"], "ok")
        with closing(Store(origin)) as store, store.operation():
            revision = store.judge_answer(first, "ok", "人工复查确认两笔支出已经逐项分行", human=True)
        checks.assertEqual(revision["assurance"], "human_review")
        second = mcp.ok("task_add", {**args, "node_code": "n01", "prompt": "整理公共汽车和午餐的两笔费用"})["task_id"]
        mcp.ok("finish", {"task_id": second, "answer": "公交四元和午餐二十五元分开登记", "result": "ok",
                          "judge_reason": "两笔示例费用已经逐项核对且各占一行"})
        checkpoint = mcp.ok("checkpoint_record", {**args, "band_code": "B1", "submission": "两笔虚构账单",
            "results": [{"id": "c1", "status": "pass", "evidence": "两行支出名称和金额已逐项核对"}]})
        checks.assertIn(answer["attempt_id"], checkpoint["practice_evidence"]["n01"])
        mcp.ok("week_report", args)
        mcp.ok("band_gate", args)
        final = mcp.ok("graduation", args)
        checks.assertEqual((final["stage"], final["graduation_validity"]["status"]), ("G", "valid"))


    with closing(Store(origin)) as store:
        store.template_io("save", key="golden-spreadsheet", body={"fixture": "synthetic"})
        store.template_io("review", key="golden-spreadsheet", verdict="approved", reason="测试专用模板")
    return active, version_two["path_id"], completed, answer["attempt_id"], checkpoint["eval_id"]


class GoldenBaselineTest(unittest.TestCase):
    def test_synthetic_courses_survive_independent_dual_database_restore(self):
        from store import RUNTIME_SCHEMA

        def assert_runtime_stamp(store):
            stamp = store.main.execute("SELECT value FROM meta WHERE key=?", (RUNTIME_SCHEMA,)).fetchone()
            self.assertIsNotNone(stamp)
            cookies = [db.execute("PRAGMA schema_version").fetchone()[0] for db in (store.main, store.tpl)]
            self.assertEqual(stamp[0], f"{cookies[0]}:{cookies[1]}")

        with TemporaryDirectory(prefix="study-golden-source-") as origin, \
             TemporaryDirectory(prefix="study-golden-restore-") as destination:
            active, path_id, completed, attempt_id, checkpoint_id = populate(self, origin)

            with closing(Store(origin)) as source, closing(Store(destination)) as target:
                self.assertEqual(len(source.reviews(completed)), 1)
                self.assertEqual(source.judgment_history(completed)[0]["attempt_id"], attempt_id)
                self.assertEqual(source.graduation_history(completed)[0]["basis"]["checkpoints"]["B1"], checkpoint_id)
                for scope, before, after in (("main", source.main, target.main), ("tpl", source.tpl, target.tpl)):
                    tables = source.table_names(scope)
                    self.assertEqual(target.table_names(scope), tables)
                    snapshot = source.snapshot(scope)
                    copyfile(snapshot["path"], target.backup_dir / snapshot["snapshot"])
                    result = target.restore(snapshot["snapshot"])
                    self.assertEqual(result["scope"], scope)
                    self.assertTrue((target.backup_dir / result["recovery_snapshot"]).is_file())
                    assert_runtime_stamp(source)
                    assert_runtime_stamp(target)
                    source_rows, target_rows = table_rows(before, tables), table_rows(after, tables)
                    if scope == "main":
                        # The runtime stamp belongs to its own SQLite pair, not to the copied data.
                        for rows in (source_rows, target_rows):
                            rows["meta"] = [row for row in rows["meta"] if row[0] != RUNTIME_SCHEMA]
                    self.assertEqual(source_rows, target_rows)

            with client(destination) as mcp:
                resumed = mcp.ok("learning_state", {"session_id": active})
                self.assertEqual((resumed["session"]["stage"], resumed["path"]["path_id"]), ("D", path_id))
                restored = mcp.ok("learning_state", {"session_id": completed})
                self.assertEqual((restored["session"]["stage"], restored["graduation_validity"]["status"]), ("G", "valid"))
