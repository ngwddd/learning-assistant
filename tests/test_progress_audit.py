"""Regression coverage of stage checks and assessment revisions over MCP."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from e2e_mcp import Client
from test_mvp import spreadsheet_plan


class ProgressAuditTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.client = Client(Path(directory.name))
        self.addCleanup(self.close_client)
        sid = self.client.ok("session_open", {"raw_goal": "我想学会用表格整理收支"})["session_id"]
        self.session = session = {"session_id": sid}
        self.client.ok("goal_confirm", {**session, "terminal": "独立编制并核对支出表"})
        self.client.ok("research_log", {**session, "question": "怎样让支出可复核",
                                        "findings": ["用一行记录一笔支出，金额单列"]})
        self.client.ok("note_upsert", {**session, "kind": "brief",
                                       "body_md": "先练逐笔录入和清理，再汇总分类金额"})
        self.client.ok("gate_record", {**session, "stage": "C",
                                        "dims": dict(measurable=4, feasible=4, evidence=4, prereq=4, risk=4)})
        self.draft = spreadsheet_plan(sid)
        plan = self.client.ok("plan_launch", self.draft)
        self.finish(plan["first_session"]["tasks"][0]["id"])

    def close_client(self):
        self.client.close()
        self.client.proc.stdout.close()
        self.client.proc.stderr.close()

    def finish(self, task_id):
        self.client.ok("finish", {"task_id": task_id, "result": "ok", "judged_by": "coach",
                                  "judge_reason": "实际逐行核对了金额、分类和交易记录"})

    def test_failed_checkpoint_can_schedule_practice_before_retest(self):
        client, session = self.client, self.session
        for node, prompt in (("n01", "录入另一笔支出"), ("n02", "修正重复记录"),
                             ("n02", "再清理一张含空类别的支出表")):
            task = client.ok("task_add", {**session, "node_code": node, "prompt": prompt})
            self.finish(task["task_id"])
        original = client.ok("learning_state", session)["practice"]
        self.assertEqual(original["ready_nodes"], [])
        self.assertTrue(original["checkpoint_ready"])

        checkpoint = {**session, "band_code": "B1", "submission": "提交六条支出记录的演示表",
                      "results": [{"id": "c1", "status": "pass", "evidence": "核对六笔支出分别用六行记录"},
                                  {"id": "c2", "status": "fail", "evidence": "第二条金额保存成了文本格式"},
                                  {"id": "c3", "status": "pass", "evidence": "逐条核对所有分类均已填写"}]}
        self.assertEqual(client.ok("checkpoint_record", checkpoint)["status"], "fail")

        state = client.ok("learning_state", session)
        self.assertEqual(state["practice"]["ready_nodes"], ["n01", "n02"])
        self.assertTrue(state["practice"]["checkpoint_ready"])
        self.assertEqual(state["passed_nodes"], ["n01", "n02"])
        card = client.ok("band_gate", session)["card"]
        self.assertIn("先补练，再复测", card["actions"])
        self.assertIn({"label": "需要补练的判据", "value": ["金额是数字"], "kind": "list"}, card["fields"])

        error, result = client.call("task_add", {**session, "node_code": "n03", "prompt": "进入下一带汇总"})
        self.assertTrue(error)
        self.assertEqual(result["code"], "E_CONFLICT")
        added = client.ok("task_add", {**session, "node_code": "n02",
                                       "prompt": "把文本保存的两笔金额改成数值", "est_minutes": 5})
        self.assertIn(added["task_id"], [task["id"] for task in client.ok("day_start", session)["tasks"]])
        self.finish(added["task_id"])

        checkpoint["results"][1] = {"id": "c2", "status": "pass",
                                    "evidence": "重测六条金额均能按数值求和"}
        self.assertEqual(client.ok("checkpoint_record", checkpoint)["status"], "pass")
        scope = client.ok("learning_state", session)["practice"]
        self.assertEqual((scope["band_code"], scope["ready_nodes"]), ("B2", ["n03"]))

    def test_revised_exam_only_credits_matching_attempts(self):
        client, session = self.client, self.session
        task = client.ok("task_add", {**session, "node_code": "n01", "prompt": "录入另一笔支出"})
        self.finish(task["task_id"])
        self.assertEqual(client.ok("learning_state", session)["passed_nodes"], ["n01"])

        profile = {"units": ["unit-2"], "language": "en", "format": "scenario-short-answer",
                   "require_local_scan": False}
        client.ok("goal_confirm", {**session, "terminal": "用英语样题演示如何整理支出",
                                    "constraints": {"assessment_profile": profile}})
        client.ok("research_log", {**session, "question": "核对模拟考试资料",
                                    "findings": ["第二单元采用英语情境短答"],
                                    "sources": [
            {"kind": "scope", "locator": "https://example.test/scope",
             "observed": "Only unit 2", "units": ["unit-2"]},
            {"kind": "question_style", "locator": "https://example.test/sample",
             "observed": "English scenario short answer", "language": "en", "format": "scenario-short-answer"},
        ]})
        tags = {"unit": "unit-2", "language": "en", "format": "scenario-short-answer"}
        self.draft["base_version"] = 1
        self.draft["first_exercises"][0].update(prompt="Record two expenses on separate lines.", assessment=tags)
        course = client.ok("plan_launch", self.draft)
        self.assertEqual(course["practice"]["ready_nodes"], ["n01"])
        self.assertEqual(course["practice"]["locked_nodes"], {"n02": ["n01"]})
        self.assertEqual(client.ok("learning_state", session)["passed_nodes"], [])
        first = course["first_session"]["tasks"][0]
        self.assertEqual(first["assessment"], tags)
        self.finish(first["id"])
        self.assertEqual(client.ok("learning_state", session)["passed_nodes"], [])
        second = client.ok("task_add", {**session, "node_code": "n01",
                                         "prompt": "Record a cash expense and a card expense.", "assessment": tags})
        self.finish(second["task_id"])
        self.assertEqual(client.ok("learning_state", session)["passed_nodes"], ["n01"])

        self.draft["base_version"] = 2
        self.draft["bands"][0]["name"] = "在指定考试范围内核对支出"
        self.assertEqual(client.ok("plan_launch", self.draft)["practice"]["ready_nodes"], ["n02"])
        self.assertEqual(client.ok("learning_state", session)["passed_nodes"], ["n01"])
