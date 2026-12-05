from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from e2e_mcp import Client
from test_mvp import spreadsheet_plan


class PlanningAuditTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.client = Client(Path(scratch.name))
        self.addCleanup(self._close_client)
        self.sid = self.client.ok("session_open", {"raw_goal": "用电子表格整理月度支出"})["session_id"]
        self.client.ok("goal_confirm", {"session_id": self.sid, "terminal": "能独立整理月度支出"})
        self.client.ok("research_log", {"session_id": self.sid, "question": "如何整理原始支出",
                                       "findings": ["每笔交易占一行，再核对分类总额"]})
        self.client.ok("note_upsert", {"session_id": self.sid, "kind": "brief",
                                      "body_md": "用自带账单，先逐笔录入、再按类别核对。"})
        self._record_gate(4)

    def _close_client(self):
        self.client.close()
        self.client.proc.stdout.close()
        self.client.proc.stderr.close()

    def _record_gate(self, value, risks=None):
        return self.client.ok("gate_record", {
            "session_id": self.sid, "stage": "C", "risks": risks or [],
            "dims": dict(measurable=value, feasible=value, evidence=value, prereq=value, risk=value),
        })

    def test_pending_only_week_reports_insufficient_evidence(self):
        plan = self.client.ok("plan_launch", spreadsheet_plan(self.sid))
        first = plan["first_session"]["tasks"][0]["id"]
        self.client.ok("finish", {"task_id": first, "answer": "先核对每笔记录，再按月份分类。"})
        report = self.client.ok("week_report", {"session_id": self.sid})
        self.assertEqual(report["stats"]["verified"], 0)
        self.assertEqual(report["stats"]["pending_judge"], 1)
        self.assertIn("证据不足", str(report["card"]["fields"]))
        self.assertNotIn("没有明显短板", str(report["card"]["fields"]))

    def test_updated_goal_requests_a_new_path_but_time_updates_do_not(self):
        launched = self.client.ok("plan_launch", spreadsheet_plan(self.sid))
        self.client.ok("goal_confirm", {"session_id": self.sid,
                                        "terminal": "能独立整理月度支出", "hours_week": 3})
        state = self.client.ok("learning_state", {"session_id": self.sid})
        self.assertFalse(state["goal_changed"])
        self.assertEqual(state["next_action"], "day_start")
        self.client.ok("goal_confirm", {"session_id": self.sid, "terminal": "能独立核对报销单"})
        state = self.client.ok("learning_state", {"session_id": self.sid})
        self.assertTrue(state["goal_changed"])
        self.assertEqual(state["next_action"], "plan_launch")
        self.assertEqual(state["path"]["path_id"], launched["path_id"])

    def test_republishing_the_same_course_updates_review_without_losing_tasks(self):
        draft = spreadsheet_plan(self.sid)
        first = self.client.ok("plan_launch", draft)
        first_task = first["first_session"]["tasks"][0]["id"]
        answer = "把两笔支出分别录入金额列"
        self.client.ok("finish", {"task_id": first_task, "result": "ok", "answer": answer})
        other = self.client.ok("task_add", {"session_id": self.sid, "node_code": "n01",
                                           "prompt": "录入周末的两笔家庭采购", "est_minutes": 6})["task_id"]
        self._record_gate(5, ["可对照样表核验"])
        again = self.client.ok("plan_launch", {**draft, "base_version": first["version"]})
        self.assertTrue(again["reused"])
        self.assertEqual(again["path_id"], first["path_id"])
        self.assertEqual(again["version"], first["version"])
        self.assertEqual(again["path"]["spec"]["launch"]["audit"]["avg"], 5)
        self.assertIn("可对照样表核验", again["path"]["spec"]["launch"]["audit"]["risks"])
        self.assertEqual(again["first_session"]["tasks"][0]["id"], other)
        state = self.client.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["pending_judgments"], [{"task_id": first_task, "answer": answer}])

    def test_exam_scope_can_be_confirmed_by_multiple_sources(self):
        profile = {"units": ["unit-2", "unit-3"], "language": "en", "format": "short-answer",
                   "require_local_scan": False}
        self.client.ok("goal_confirm", {"session_id": self.sid, "terminal": "完成两单元测验",
                                        "constraints": {"assessment_profile": profile}})
        scopes = [{"kind": "scope", "locator": "https://course.example/" + unit,
                   "observed": "该教学大纲确认单元范围", "units": [unit]} for unit in profile["units"]]
        style = {"kind": "question_style", "locator": "https://course.example/sample",
                 "observed": "英文简答样题", "language": "en", "format": "short-answer"}
        self.client.ok("research_log", {"session_id": self.sid, "question": "初步核对测验",
                                        "findings": ["已经查阅首份大纲和样题"], "sources": [scopes[0], style]})
        draft = spreadsheet_plan(self.sid)
        draft["first_exercises"][0].update(
            prompt="Explain how to enter both travel expenses.",
            assessment={"unit": "unit-2", "language": "en", "format": "short-answer"},
        )
        failed, details = self.client.call("plan_launch", draft)
        self.assertTrue(failed)
        self.assertEqual(details["code"], "E_NORESEARCH")
        self.client.ok("research_log", {"session_id": self.sid, "question": "补第二份大纲",
                                        "findings": ["第二份大纲确认了余下单元"], "sources": [scopes[1]]})
        plan = self.client.ok("plan_launch", draft)
        refs = plan["path"]["spec"]["launch"]["assessment_sources"]
        self.assertEqual(refs["scope_sources"], scopes)
        self.assertEqual(refs["question_style"], style)
