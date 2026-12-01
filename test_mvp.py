# -*- coding: utf-8 -*-
"""从学习目标到第一练和恢复，全部通过真实 MCP stdio 服务。"""

from contextlib import closing
from copy import deepcopy
from pathlib import Path
from datetime import date, timedelta
import json
import sqlite3
import tempfile
import unittest
import wave

from e2e_mcp import Client, restore_locally
from project_version import SERVER_VERSION
from test_tools import build_spec


def spreadsheet_plan(sid):
    return {
        "session_id": sid,
        "teaching_mode": "practice_only",
        "bands": [
            {
                "name": "把一笔支出记清楚",
                "skills": [
                    {"code": "n01", "name": "记一笔支出", "minutes": 24,
                     "practice": "每一行只记一笔，填日期、类别、金额、备注"},
                    {"code": "n02", "name": "清理支出表", "minutes": 24, "requires": ["n01"],
                     "practice": "找出格式、重复项和缺失类别"},
                ],
                "checkpoint": {"task": "交一张有六条可核对记录的支出表",
                               "criteria": ["一行一笔", "金额是数字", "类别无空项"]},
            },
            {
                "name": "看清钱花在哪里",
                "skills": [{"code": "n03", "name": "按类别汇总", "minutes": 36, "requires": ["n02"],
                            "practice": "比较分类金额，并用独立合计核对"}],
                "checkpoint": {"task": "输出三类支出和总额",
                               "criteria": ["三类齐全", "分类金额可追溯", "分类和等于总额"]},
            },
        ],
        "first_session_minutes": 15,
        "first_exercises": [{"node_code": "n01", "prompt": "把咖啡 18 元和地铁 4 元写成两行支出。",
                             "reference": "参考标准行：咖啡18和地铁4分别占一行",
                             "hints": ["先数发生了几笔交易", "为每笔交易单独留一行", "金额列只填数值"],
                             "minutes": 10}],
        "out_of_scope": ["信用卡对账", "自动抓取交易"],
    }


def learning_lesson(name):
    return {
        "explanation": "学习%s时，先写清每列的用途，再用单独记录核对结果。" % name,
        "example": {"prompt": "小书店演示：如何把一本笔记本记入表中？",
                    "walkthrough": "示例只有一笔，选一行并用金额列记 8，备注写笔记本。"},
        "minutes": 3,
    }


class LearningMVPTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.cli = Client(self.root)
        self.addCleanup(self.close_client)
        self.sid = self.cli.ok("session_open", {"title": "电子表格记账",
                                                "raw_goal": "我想用电子表格做自己的月度账单"})["session_id"]
        self.initial = self.cli.ok("learning_state", {"session_id": self.sid})

    def close_client(self):
        self.cli.close()
        self.cli.proc.stdout.close()
        self.cli.proc.stderr.close()

    def prepare(self, source_backed=False, daily_cap=True):
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "做出可核对的月度支出汇总",
                                     "baseline": "会输入单元格，没做过分类", "hours_week": 2,
                                     "constraints": {"daily_minutes": 120} if daily_cap else {}})
        self.cli.ok("research_log", {"session_id": self.sid, "question": "怎么让初学者核对支出合计",
                                     "findings": ["采用一行一笔与独立总计核对"],
                                     "sources": ["用户随练习提供的样表"] if source_backed else [],
                                     "decision": "只用演示数据练结构"})
        self.cli.ok("note_upsert", {"session_id": self.sid, "kind": "brief",
                                   "body_md": "受众：表格初学者\n术语：一行一笔\n判据：账可核对\n"
                                              "周期：先记再汇总\n投入：每周 2 小时\n冲突：暂不处理导入"})
        self.cli.ok("gate_record", {"session_id": self.sid, "stage": "C",
                                   "dims": dict(measurable=4, feasible=4, evidence=3, prereq=4, risk=4)})

    def test_launch_and_resume_after_restart(self):
        self.assertEqual(self.initial["next_action"], "goal_confirm")
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        launched = self.cli.ok("plan_launch", draft)
        self.assertEqual(launched["stage"], "D")
        self.assertEqual(launched["version"], 1)
        spec = launched["path"]["spec"]
        self.assertEqual(spec["goal"]["hours_week"], 2)
        self.assertTrue(spec["launch"]["thin_evidence"])
        self.assertEqual(spec["edges"], [["n01", "n02"], ["n02", "n03"]])
        self.assertNotIn("参考标准行", str(launched))
        self.assertNotIn("先数发生了几笔交易", str(launched))
        self.assertEqual(launched["first_session"]["estimated_minutes"], 10)
        first_id = launched["first_session"]["tasks"][0]["id"]
        self.assertEqual(self.cli.ok("hint_next", {"task_id": first_id})["level"], 1)
        self.close_client()
        self.cli = Client(self.root)
        matches = self.cli.ok("learning_state", {"query": "表格"})["sessions"]
        self.assertEqual(matches[0]["session_id"], self.sid)
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["path"]["path_id"], launched["path"]["path_id"])
        self.assertEqual(self.cli.ok("hint_next", {"task_id": first_id})["level"], 2)
        repeated = self.cli.ok("plan_launch", draft)
        self.assertTrue(repeated["reused"])
        self.assertEqual(repeated["first_session"]["tasks"][0]["id"], first_id)
        self.assertEqual(self.cli.ok("map_get", {"session_id": self.sid})["edges"], spec["edges"])

    def test_compact_resume_prioritizes_actionable_work_after_restart(self):
        args = {"session_id": self.sid, "summary_only": True}
        unopened = self.cli.ok("learning_state", args)
        self.assertEqual(unopened["next_step"]["tool"], "goal_confirm")
        self.assertIsNone(unopened["path_version"])
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        launched = self.cli.ok("plan_launch", draft)
        first = launched["first_session"]["tasks"][0]
        self.cli.ok("finish", {"task_id": first["id"], "result": "ok", "answer": "各记一行"})
        self.close_client()
        self.cli = Client(self.root)
        state = self.cli.ok("learning_state", args)
        self.assertEqual(state["current_stage"]["code"], "B1")
        self.assertEqual(state["ready_nodes"][0]["code"], "n01")
        self.assertEqual((state["verified_nodes"], state["total_nodes"]), (0, 3))
        self.assertEqual(state["next_step"], {"tool": "judge_answer", "arguments": {"session_id": self.sid, "task_id": first["id"]}})
        self.assertEqual(state["pending_answer"]["prompt"], first["prompt"])
        self.assertEqual(state["pending_answer"]["answer"], "各记一行")
        self.assertNotIn("path", state)
        self.assertNotIn("参考标准行", str(state))
        full = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(full["path"]["path_id"], launched["path"]["path_id"])
        until = (date.today() + timedelta(days=1)).isoformat()
        self.cli.ok("pause_session", {"session_id": self.sid, "until": until})
        paused = self.cli.ok("learning_state", args)
        self.assertEqual(paused["paused_until"], until)
        self.assertNotIn("pending_answer", paused)
        self.cli.ok("resume_session", {"session_id": self.sid})
        self.cli.ok("judge_answer", {"session_id": self.sid, "task_id": first["id"], "verdict": "ok",
                                     "reason": "正确区分两笔支出，各自占一行"})
        self.assertEqual(self.cli.ok("learning_state", args)["next_step"]["tool"], "day_start")
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "画出每月现金流折线图"})
        self.assertEqual(self.cli.ok("learning_state", args)["next_step"],
                         {"tool": "plan_launch", "arguments": {"session_id": self.sid, "base_version": 1}})

    def test_next_ability_and_checkpoint(self):
        self.prepare(source_backed=True)
        draft = spreadsheet_plan(self.sid)
        draft["resources"] = [{"id": "r1", "title": "用户样表", "kind": "other", "tier": "primary",
                               "nodes": ["n01"], "confidence": 1}]
        launched = self.cli.ok("plan_launch", draft)
        self.assertFalse(launched["path"]["spec"]["launch"]["thin_evidence"])
        rejected, data = self.cli.call("task_add", {"session_id": self.sid, "node_code": "n02",
                                                    "prompt": "尝试提前派题"})
        self.assertTrue(rejected)
        self.assertEqual(data["code"], "E_CONFLICT")
        self.assertEqual(launched["practice"]["locked_nodes"], {"n02": ["n01"]})
        first = launched["first_session"]["tasks"][0]["id"]
        self.cli.ok("finish", {"task_id": first, "result": "ok", "judged_by": "coach", "judge_reason": "观察到用正确字段分行并核对记录"})
        retest = self.cli.ok("task_add", {"session_id": self.sid, "node_code": "n01",
                                          "prompt": "分别录入公交和便利店两笔支出", "est_minutes": 6})
        self.cli.ok("finish", {"task_id": retest["task_id"], "result": "ok", "judged_by": "coach", "judge_reason": "观察到用正确字段分行并核对记录"})
        day = self.cli.ok("task_next", {"session_id": self.sid})
        self.assertEqual(day["practice"]["ready_nodes"], ["n02"])
        self.assertEqual(day["tasks"], [])
        gate = self.cli.ok("band_gate", {"session_id": self.sid})
        self.assertIn("交一张有六条可核对记录的支出表", str(gate["card"]))
        self.cli.ok("pass_band_manual", {"session_id": self.sid, "band_code": "B1",
                                         "confirm_external": True, "note": "验收夹具模拟用户确认提交的支出表"})
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["practice"]["band_code"], "B2")
        self.assertEqual(state["practice"]["ready_nodes"], ["n03"])

    def test_invalid_plan_and_recompile_are_atomic(self):
        draft = spreadsheet_plan(self.sid)
        rejected, data = self.cli.call("plan_launch", draft)
        self.assertTrue(rejected)
        self.assertEqual(data["code"], "E_CONFLICT")
        self.prepare()
        wrong_order = deepcopy(draft)
        wrong_order["bands"][0]["skills"][0]["requires"] = ["n03"]
        rejected, data = self.cli.call("plan_launch", wrong_order)
        self.assertTrue(rejected)
        self.assertEqual(data["code"], "E_EDGE")
        self.assertIsNone(self.cli.ok("learning_state", {"session_id": self.sid})["path"])
        too_long = {**draft, "weeks": 0.5}
        launched = self.cli.ok("plan_launch", too_long)
        self.assertEqual(launched["path"]["spec"]["schedule"]["weeks"], 1)
        first = launched["first_session"]["tasks"][0]["id"]
        broken = deepcopy(draft)
        broken["base_version"] = 1
        broken["bands"][0]["name"] = "改过的阶段名"
        exercise = {**broken["first_exercises"][0], "minutes": 6}
        broken["first_exercises"] = [exercise, exercise]
        rejected, data = self.cli.call("plan_launch", broken)
        self.assertTrue(rejected)
        self.assertEqual(data["code"], "E_SCHEMA")
        active = self.cli.ok("learning_state", {"session_id": self.sid})["path"]
        self.assertEqual(active["path_id"], launched["path"]["path_id"])
        self.assertEqual(self.cli.ok("day_start", {"session_id": self.sid})["tasks"][0]["id"], first)

        revised = deepcopy(draft)
        revised["base_version"] = 1
        revised["first_exercises"][0]["prompt"] = "把昨天的餐费和公交费写成两行。"
        self.assertEqual(self.cli.ok("plan_launch", revised)["version"], 2)
        rejected, _ = self.cli.call("finish", {"task_id": first, "result": "ok"})
        self.assertTrue(rejected)


    def test_exam_scope_and_question_style_require_matched_sources(self):
        self.prepare()
        profile = {"units": ["unit-2", "unit-3"], "excluded_units": ["unit-1"], "language": "en",
                   "format": "scenario-short-answer"}
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "按样题完成阅读测验",
                                     "constraints": {"assessment_profile": profile}})
        draft = spreadsheet_plan(self.sid)
        tags = {"unit": "unit-2", "language": "en", "format": "scenario-short-answer"}
        draft["first_exercises"][0].update(prompt="A commuter records two expenses. Explain how to enter both.",
                                           assessment=tags)
        err, res = self.cli.call("plan_launch", draft)
        self.assertTrue(err)
        self.assertEqual(res["code"], "E_NORESEARCH")
        err, res = self.cli.call("research_log", {"session_id": self.sid, "question": "错误的扫描号",
                                                  "dig_id": "dig_nonexistent"})
        self.assertTrue(err)
        self.assertEqual(res["code"], "E_NOTFOUND")

        materials = self.root / "materials"
        materials.mkdir()
        (materials / "scope.txt").write_text("assessment scope: unit-2 and unit-3.", encoding="utf-8")
        (materials / "sample.txt").write_text("assessment sample: scenario short answer.", encoding="utf-8")
        scan = self.cli.ok("source_dig", {"session_id": self.sid, "root": str(materials),
                                         "keywords": ["assessment"]})
        refs = [
            {"kind": "scope", "path": "another.txt", "locator": "Scope, section 2",
             "observed": "week covers unit-2 and unit-3", "units": ["unit-2", "unit-3"]},
            {"kind": "question_style", "path": "sample.txt", "locator": "Sample, Question 1",
             "observed": "English scenario question with separate marking points",
             "language": "en", "format": "scenario-short-answer"},
        ]
        data = {"session_id": self.sid, "question": "核对测验口径", "dig_id": scan["dig_id"],
                "findings": ["两单元和情境短答"], "sources": refs}
        self.cli.ok("research_log", data)
        err, res = self.cli.call("plan_launch", draft)
        self.assertTrue(err)
        self.assertEqual(res["code"], "E_NORESEARCH")
        refs[0]["path"] = "scope.txt"
        self.cli.ok("research_log", data)

        wrong = deepcopy(draft)
        wrong["first_exercises"][0]["assessment"]["unit"] = "unit-1"
        err, res = self.cli.call("plan_launch", wrong)
        self.assertTrue(err)
        self.assertEqual(res["code"], "E_CONFLICT")
        wrong = deepcopy(draft)
        wrong["first_exercises"][0]["prompt"] = "请用完整的句子说明通勤者应当如何记录今天的这两笔开支。"
        err, res = self.cli.call("plan_launch", wrong)
        self.assertTrue(err)
        self.assertEqual(res["code"], "E_CONFLICT")

        path = self.cli.ok("plan_launch", draft)
        self.assertFalse(path["path"]["spec"]["launch"]["thin_evidence"])
        self.assertEqual(path["first_session"]["tasks"][0]["assessment"], tags)
        err, res = self.cli.call("task_add", {"session_id": self.sid, "node_code": "n01",
                                              "prompt": "Define a transaction.",
                                              "assessment": {**tags, "format": "definition"}})
        self.assertTrue(err)
        self.assertEqual(res["code"], "E_CONFLICT")
        changed = {**profile, "units": ["unit-3"]}
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "按样题完成阅读测验",
                                     "constraints": {"assessment_profile": changed}})
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["next_action"], "plan_launch")
        err, res = self.cli.call("day_start", {"session_id": self.sid})
        self.assertTrue(err)
        self.assertEqual(res["code"], "E_CONFLICT")

    def test_pending_answer_and_consumed_daily_time_do_not_count_as_progress(self):
        self.prepare()
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "做出可核对的月度支出汇总",
                                     "constraints": {"daily_minutes": 12}})
        draft = {**spreadsheet_plan(self.sid), "first_session_minutes": 12}
        launched = self.cli.ok("plan_launch", draft)
        first = launched["first_session"]["tasks"][0]["id"]
        pending = self.cli.ok("finish", {"task_id": first, "result": "ok", "answer": "两笔分别入账",
                                         "elapsed_s": 540})
        self.assertEqual(pending["verdict"], "待复核")
        self.assertIsNone(pending["review_interval_days"])
        retest = self.cli.ok("task_add", {"session_id": self.sid, "node_code": "n01",
                                          "prompt": "复测：登记去程和返程费用", "est_minutes": 7})
        day = self.cli.ok("day_start", {"session_id": self.sid})
        self.assertEqual(day["remaining_daily_minutes"], 3)
        self.assertEqual(day["tasks"], [])
        self.cli.ok("task_drop", {"session_id": self.sid, "task_id": retest["task_id"]})
        short = self.cli.ok("task_add", {"session_id": self.sid, "node_code": "n01",
                                         "prompt": "只登记一笔公交费", "est_minutes": 3})
        self.assertEqual(self.cli.ok("task_next", {"session_id": self.sid})["tasks"][0]["id"], short["task_id"])
        result = self.cli.ok("finish", {"task_id": short["task_id"], "result": "ok", "judged_by": "coach", "judge_reason": "观察到用正确字段分行并核对记录",
                                        "elapsed_s": 180})
        self.assertEqual(result["review_interval_days"], 1)
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["practice"]["ready_nodes"], ["n01"])
        report = self.cli.ok("week_report", {"session_id": self.sid})["stats"]
        self.assertEqual((report["clean"], report["pending_judge"]), (1, 1))
        self.cli.ok("judge_answer", {"session_id": self.sid, "task_id": first, "verdict": "ok", "reason": "两笔分行且类别独立"})
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["practice"]["ready_nodes"], ["n02"])
        self.assertEqual(self.cli.ok("day_start", {"session_id": self.sid})["remaining_daily_minutes"], 0)

    def test_checkpoint_requires_evidence_and_budget_includes_retest(self):
        self.prepare()
        draft = {**spreadsheet_plan(self.sid), "weeks": 1}
        for band in draft["bands"]:
            band["checkpoint"].update(minutes=10, retest_minutes=10)
        launched = self.cli.ok("plan_launch", draft)
        self.assertEqual(launched["path"]["spec"]["schedule"]["weeks"], 1.5)
        self.assertEqual(launched["path"]["spec"]["launch"]["assessment_minutes"], 40)
        err, res = self.cli.call("pass_band_manual", {"session_id": self.sid, "band_code": "B1"})
        self.assertTrue(err)
        self.assertEqual(res["code"], "E_CONFLICT")

        results = [{"id": "c1", "status": "pass", "evidence": "每行一笔，共六行"},
                   {"id": "c2", "status": "undecidable", "evidence": "没有金额列类型的证据"},
                   {"id": "c3", "status": "pass", "evidence": "六条都有类别"}]
        submission = {"session_id": self.sid, "band_code": "B1", "submission": "学员提交的六行表", "results": results}
        err, res = self.cli.call("checkpoint_record", submission)
        self.assertTrue(err)
        self.assertEqual(res["code"], "E_CONFLICT")

        before = self.cli.ok("band_gate", {"session_id": self.sid})
        self.assertEqual(before["card"]["next_tool"], "day_start")
        self.assertEqual([item["id"] for item in before["checkpoint"]["criteria"]], ["c1", "c2", "c3"])
        first = launched["first_session"]["tasks"][0]["id"]
        self.cli.ok("finish", {"task_id": first, "result": "ok", "judged_by": "coach", "judge_reason": "观察到用正确字段分行并核对记录"})
        for code, prompt in [("n01", "补一笔新交易"), ("n02", "找出重复行和空类别"),
                             ("n02", "修复另一张表中的金额格式")]:
            task = self.cli.ok("task_add", {"session_id": self.sid, "node_code": code, "prompt": prompt})
            self.cli.ok("finish", {"task_id": task["task_id"], "result": "ok", "judged_by": "coach", "judge_reason": "观察到用正确字段分行并核对记录"})
        gate = self.cli.ok("band_gate", {"session_id": self.sid})
        self.assertEqual(gate["card"]["next_tool"], "checkpoint_record")
        self.assertEqual(gate["checkpoint"]["criteria"], before["checkpoint"]["criteria"])
        placeholder = {**submission, "results": [{**entry, "status": "pass", "evidence": "."}
                                                   for entry in results]}
        err, rejected = self.cli.call("checkpoint_record", placeholder)
        self.assertTrue(err)
        self.assertEqual(rejected["code"], "E_SCHEMA")
        result = self.cli.ok("checkpoint_record", submission)
        self.assertEqual(result["status"], "undecidable")
        self.assertEqual(self.cli.ok("learning_state", {"session_id": self.sid})["practice"]["band_code"], "B1")
        results[1] = {"id": "c2", "status": "pass", "evidence": "六项均为数字，能直接求和"}
        artifact_path = self.root / "six_expenses.csv"
        artifact_path.write_text("date,amount,category\n2026-11-03,18,food\n", encoding="utf-8")
        evidence_args = {"session_id": self.sid, "task_id": first, "name": artifact_path.name,
                         "path": str(artifact_path)}
        artifact = self.cli.ok("attach_artifact", evidence_args)["artifact_id"]
        submission["submission_artifact_id"] = artifact
        artifact_path.write_text("tampered", encoding="utf-8")
        err, rejected = self.cli.call("checkpoint_record", submission)
        self.assertTrue(err)
        self.assertEqual(rejected["code"], "E_CONFLICT")
        artifact_path.write_text("date,amount,category\n2026-11-03,18,food\n", encoding="utf-8")
        passed = self.cli.ok("checkpoint_record", submission)
        self.assertEqual(passed["status"], "pass")
        self.assertEqual(passed["submission_artifact_id"], artifact)
        self.assertEqual(self.cli.ok("checkpoint_record", submission)["eval_id"], passed["eval_id"])
        err, rejected = self.cli.call("checkpoint_record", {**submission, "submission": "事后改写原始描述"})
        self.assertTrue(err)
        self.assertIn("已判定通过", rejected["message"])
        self.assertEqual(self.cli.ok("learning_state", {"session_id": self.sid})["practice"]["band_code"], "B2")
        self.cli.ok("pass_band_manual", {"session_id": self.sid, "band_code": "B2", "confirm_external": True,
                                         "note": "独立核对三类金额等于总额，模拟用户确认"})
        complete = self.cli.ok("band_gate", {"session_id": self.sid})
        self.assertTrue(complete["complete"])
        self.assertEqual(complete["stage"], "D")
        self.assertEqual(complete["card"]["next_tool"], "week_report")
        self.assertEqual(self.cli.ok("week_report", {"session_id": self.sid})["stage"], "E")
        complete = self.cli.ok("band_gate", {"session_id": self.sid})
        self.assertEqual(complete["card"]["next_tool"], "graduation")
        self.assertEqual(self.cli.ok("graduation", {"session_id": self.sid})["stage"], "G")


    def test_fourth_plan_keeps_idempotency_and_requires_recheck(self):
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        launched = self.cli.ok("plan_launch", draft)
        self.assertEqual(launched["version"], 1)
        self.cli.ok("pass_band_manual", {"session_id": self.sid, "band_code": "B1",
                                         "confirm_external": True, "note": "已核对六笔记录和金额列"})
        for version in (2, 3):
            draft.update(base_version=version - 1)
            draft["bands"][0]["name"] = "带内范围变更 v%d" % version
            revised = self.cli.ok("plan_launch", draft)
            self.assertEqual(revised["version"], version)
            if version == 2:
                self.assertEqual(revised["path"]["spec"]["launch"]["recheck_bands"], ["B1"])
        draft.update(base_version=3)
        draft["bands"][0]["name"] = "第四版"
        self.assertEqual(self.cli.ok("plan_launch", draft)["version"], 4)
        self.assertTrue(self.cli.ok("plan_launch", draft)["reused"])

    def test_four_starters_for_one_node_fail_before_save(self):
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        exercise = draft["first_exercises"][0]
        draft["first_exercises"] = [{**exercise, "minutes": 2, "prompt": "首练第 %d 题" % i} for i in range(4)]
        err, response = self.cli.call("plan_launch", draft)
        self.assertTrue(err)
        self.assertEqual(response["code"], "E_SCHEMA")
        self.assertIsNone(self.cli.ok("learning_state", {"session_id": self.sid})["path"])

    def test_missing_coach_evidence_does_not_finish_or_unlock(self):
        self.prepare()
        launch = self.cli.ok("plan_launch", spreadsheet_plan(self.sid))
        first = launch["first_session"]["tasks"][0]["id"]
        second = self.cli.ok("task_add", {"session_id": self.sid, "node_code": "n01",
                                          "prompt": "补录第二笔支出", "est_minutes": 4})["task_id"]
        for tool, task in (("finish", first), ("attempt_log", second)):
            for evidence in ({}, {"answer": "x1y2", "judge_reason": "."}):
                with self.subTest(tool=tool, evidence=evidence):
                    err, data = self.cli.call(tool, {"task_id": task, "result": "ok",
                                                     "judged_by": "coach", **evidence})
                    self.assertTrue(err)
                    self.assertEqual(data["code"], "E_SCHEMA")
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["practice"]["locked_nodes"], {"n02": ["n01"]})
        self.assertEqual(self.cli.ok("week_report", {"session_id": self.sid})["stats"]["total"], 0)
        pending = self.cli.ok("attempt_log", {"task_id": first, "result": "ok", "answer": "逐笔记入金额列"})
        self.assertEqual(pending["evidence"], "pending-judge")
        self.assertEqual(self.cli.ok("learning_state", {"session_id": self.sid})["pending_judgments"][0]["task_id"], first)
        self.cli.ok("judge_answer", {"session_id": self.sid, "task_id": first, "verdict": "ok",
                                     "reason": "两笔实额均放入金额列，行数正确"})

    def test_legacy_cap_and_missing_elapsed_are_enforced(self):
        old_sid = self.cli.ok("session_open", {"title": "旧路径", "raw_goal": "验证旧每日预算"})["session_id"]
        self.cli.ok("goal_confirm", {"session_id": old_sid, "terminal": "路径口径回归",
                                     "baseline": "零基础", "hours_week": 6,
                                     "constraints": {"daily_cap_min": 12}})
        self.cli.ok("research_log", {"session_id": old_sid, "question": "旧路径资料", "findings": ["旧资料"]})
        self.cli.ok("note_upsert", {"session_id": old_sid, "kind": "brief", "body_md": "旧简报"})
        self.cli.ok("gate_record", {"session_id": old_sid, "stage": "C",
                                     "dims": dict(measurable=4, feasible=4, evidence=3, prereq=4, risk=4)})
        self.sid = old_sid
        original = self.cli.ok("path_compile", {"session_id": self.sid, "spec": build_spec(self.sid)})
        preview = self.cli.ok("plan_upgrade_preview", {"session_id": self.sid})
        self.assertEqual(preview["path_id"], original["path_id"])
        self.assertTrue(preview["upgrade"]["older_contract"])
        self.assertTrue(preview["upgrade"]["warnings"])
        self.assertEqual(preview["draft"]["bands"][1]["skills"][0]["requires"], ["n02"])
        self.assertEqual(preview["draft"]["first_exercises"], [])
        self.assertEqual(preview["legacy_checks_for_review"][0]["n_tasks"], 4)
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["path"]["path_id"], original["path_id"])
        self.assertTrue(state["upgrade"]["required"])
        gate = self.cli.ok("band_gate", {"session_id": self.sid})
        self.assertIn("版本提醒", [field["label"] for field in gate["card"]["fields"]])
        error, _ = self.cli.call("pass_band_manual", {"session_id": self.sid, "band_code": "B1",
                                                       "confirm_external": True, "note": "ab12"})
        self.assertTrue(error)
        err, data = self.cli.call("pass_band_manual", {"session_id": self.sid, "band_code": "B1"})
        self.assertTrue(err)
        self.assertEqual(data["code"], "E_CONFLICT")
        first = self.cli.ok("task_add", {"session_id": self.sid, "node_code": "n01",
                                         "prompt": "第一道练习", "est_minutes": 9})["task_id"]
        self.cli.ok("task_add", {"session_id": self.sid, "node_code": "n01",
                                 "prompt": "第二道练习", "est_minutes": 7})
        work = self.cli.ok("finish", {"task_id": first, "result": "ok"})
        self.assertTrue(work["time_is_estimated"])
        self.assertEqual(work["budget_charge_s"], 540)
        day = self.cli.ok("task_next", {"session_id": self.sid})
        self.assertEqual(day["remaining_daily_minutes"], 3)
        self.assertEqual(day["tasks"], [])
        err, data = self.cli.call("pause_session", {"session_id": self.sid, "until": "2035-02-30"})
        self.assertTrue(err)
        self.assertEqual(data["code"], "E_SCHEMA")
        self.cli.ok("pause_session", {"session_id": self.sid, "until": date.today().isoformat()})
        self.assertNotIn("paused_until", self.cli.ok("day_start", {"session_id": self.sid}))
        future = (date.today() + timedelta(days=2)).isoformat()
        self.cli.ok("pause_session", {"session_id": self.sid, "until": future})
        for tool in ("day_start", "task_next"):
            paused = self.cli.ok(tool, {"session_id": self.sid})
            self.assertEqual((paused["paused_until"], paused["minutes"], paused["tasks"]),
                             (future, 0, []))
            self.assertEqual(paused["remaining_daily_minutes"], 3)
        self.cli.ok("pass_band_manual", {"session_id": self.sid, "band_code": "B1",
                                         "confirm_external": True, "note": "现场复查两组题型和口头说明"})
        draft = preview["draft"]
        draft["out_of_scope"] = ["进阶公式"]
        draft["weeks"] = 12
        draft["teaching_mode"] = "practice_only"
        draft["standard_based"] = False
        draft["first_exercises"] = spreadsheet_plan(self.sid)["first_exercises"]
        republished = self.cli.ok("plan_launch", draft)
        self.assertEqual(republished["version"], 2)
        current = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertFalse(current["upgrade"]["required"])
        self.assertEqual(current["upgrade"]["warnings"], [])
        self.assertEqual(current["practice"]["band_code"], "B1")
        self.cli.ok("pass_band_manual", {"session_id": self.sid, "band_code": "B1",
                                         "confirm_external": True, "note": "新版复测演示和书面步骤各一遍"})
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
            self.assertEqual(db.execute("SELECT status FROM path WHERE id=?", (original["path_id"],)).fetchone(),
                             ("archived",))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attempt WHERE task_id=?", (first,)).fetchone(), (1,))
            recorded = db.execute("SELECT path_id FROM manual_pass WHERE session_id=?", (self.sid,)).fetchall()
            self.assertEqual({row[0] for row in recorded}, {original["path_id"], republished["path_id"]})

    def test_guided_first_session_teaches_before_exercise_and_spends_daily_budget(self):
        goal = self.sid
        self.cli.ok("goal_confirm", {"session_id": goal, "terminal": "核对支出",
                                     "baseline": "尚不会核对", "hours_week": 2})
        self.cli.ok("research_log", {"session_id": goal, "question": "起点备课",
                                     "findings": ["先用一行一笔的小样练习"]})
        self.cli.ok("note_upsert", {"session_id": goal, "kind": "brief", "body_md": "案例简报"})
        self.cli.ok("gate_record", {"session_id": goal, "stage": "C",
                                     "dims": dict(measurable=4, feasible=4, evidence=3, prereq=4, risk=4)})
        draft = spreadsheet_plan(goal)
        draft.pop("teaching_mode")
        error, data = self.cli.call("plan_launch", draft)
        self.assertTrue(error)
        self.assertIn("teaching", data["message"])
        for band in draft["bands"]:
            for skill in band["skills"]:
                skill["teaching"] = learning_lesson(skill["name"])
        draft["weeks"] = 2
        draft["standard_based"] = True
        draft["guideline_basis"] = {"title": "演示账本练习口径", "edition": "第 2 版",
                                    "source": "演示资料，第一节", "as_of": date.today().isoformat()}
        plan = self.cli.ok("plan_launch", draft)
        day = plan["first_session"]
        self.assertIsNone(day["remaining_daily_minutes"])
        self.assertEqual(day["remaining_weekly_minutes"], 120)
        self.assertEqual(day["budget_source"], "weekly_sessions")
        self.assertEqual(day["teaching_minutes"], 3)
        self.assertEqual(day["card"]["next_tool"], "lesson_get")
        self.assertEqual(day["estimated_minutes"], 13)
        self.assertEqual(day["lessons"][0]["guideline_basis"]["edition"], "第 2 版")
        labels = [item["label"] for item in day["card"]["fields"]]
        self.assertLess(next(i for i, label in enumerate(labels) if label.startswith("先学")), labels.index("题目"))
        self.assertNotIn("参考标准行", json.dumps(day, ensure_ascii=False))
        self.assertEqual(plan["path"]["spec"]["launch"]["time_plan"]["unallocated_minutes"], 156)
        lesson_args = {"session_id": goal, "node_code": "n01", "completed": True, "elapsed_s": 180}
        self.assertEqual(self.cli.ok("lesson_get", lesson_args)["budget_charge_s"], 180)
        self.assertEqual(self.cli.ok("lesson_get", lesson_args)["budget_charge_s"], 0)
        self.cli.ok("finish", {"task_id": day["tasks"][0]["id"], "result": "ok",
                               "answer": "按两行分别登记金额", "elapsed_s": 600})
        after = self.cli.ok("day_start", {"session_id": goal})
        self.assertEqual(after["remaining_weekly_minutes"], 107)
        self.assertEqual(after["lessons"], [])

    def test_required_checklist_and_measurement_artifact(self):
        self.prepare()
        requirements = ["完成清单", "可复查", "按目标交付", "次数", "有效速度", "最长停顿", "有效占比"]
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "验证表格练习",
                                     "constraints": {"required_criteria": requirements}})
        draft = spreadsheet_plan(self.sid)
        gate = draft["bands"][0]["checkpoint"]
        gate["criteria"] += ["记录窗口内次数", "按活动分钟计算次数", "最长停顿在上限内", "活动比例达标"]
        gate["covers"] = {"c%d" % i: label for i, label in enumerate(requirements[:-1], 1)}
        error, payload = self.cli.call("plan_launch", draft)
        self.assertTrue(error)
        self.assertIn("有效占比", payload["message"])
        gate["covers"]["c7"] = "有效占比"
        gate["numeric_rules"] = [
            {"id": "c4", "metric": "count", "min": 19, "window_seconds": 120},
            {"id": "c5", "metric": "active_rate_per_minute", "min": 12, "max": 12},
            {"id": "c6", "metric": "max_gap_seconds", "max": 15},
            {"id": "c7", "metric": "active_fraction", "min": 0.8},
        ]
        la = self.cli.ok("plan_launch", draft)
        first = la["first_session"]["tasks"][0]["id"]
        self.cli.ok("finish", {"task_id": first, "result": "ok", "judged_by": "coach",
                               "judge_reason": "观察到两笔记录正确分行"})
        for code, prompt in [("n01", "确认第三笔录入"), ("n02", "修一笔金额错误"), ("n02", "整表排除重项")]:
            task = self.cli.ok("task_add", {"session_id": self.sid, "node_code": code, "prompt": prompt})
            self.cli.ok("finish", {"task_id": task["task_id"], "result": "ok", "judged_by": "coach",
                                   "judge_reason": "按独立样例正确复核了金额"})
        results = [{"id": "c%d" % i, "status": "pass", "evidence": "记录的金额和格式逐项核对一致"}
                   for i in (1, 2, 3)]
        data = {"duration_seconds": 120, "active_intervals": [[0, 50], [59, 109]],
                "event_seconds": [2 + 5 * i for i in range(10)] + [61 + 5 * i for i in range(10)]}
        params = {"session_id": self.sid, "band_code": "B1", "results": results,
                  "submission": "表格连续录入观测记录"}
        contradictory = {**data, "active_intervals": [[0, 120]],
                         "event_seconds": [x for x in data["event_seconds"] if x < 47 or x > 72]}
        error, response = self.cli.call("checkpoint_record", {**params, "measurement_data": contradictory})
        self.assertTrue(error)
        self.assertEqual(response["code"], "E_SCHEMA")
        reported = self.cli.ok("checkpoint_record", {**params, "measurement_data": data})
        self.assertEqual(reported["status"], "undecidable")
        self.assertEqual(reported["results"]["c5"]["value"], 12)
        self.assertEqual(reported["results"]["c5"]["calculated_status"], "pass")
        self.assertEqual(self.cli.ok("learning_state", {"session_id": self.sid})["practice"]["band_code"], "B1")
        self.assertTrue(self.cli.call("checkpoint_record", {**params, "results": results + [
            {"id": "c4", "status": "pass", "evidence": "试图直接写入结果"}]})[0])
        self.assertTrue(self.cli.call("pass_band_manual", {"session_id": self.sid, "band_code": "B1",
                        "confirm_external": True, "note": "试图略过机器判据"})[0])
        path = self.root / "observations.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        artifact = self.cli.ok("attach_artifact", {"session_id": self.sid, "name": path.name,
                                                    "path": str(path), "task_id": first})
        artifacts = self.cli.ok("list_artifacts", {"session_id": self.sid})
        self.assertEqual(artifacts["items"][0]["artifact_id"], artifact["artifact_id"])
        verified = self.cli.ok("checkpoint_record", {**params, "measurement_artifact_id": artifacts["items"][0]["artifact_id"]})
        self.assertEqual(verified["status"], "pass")
        self.assertEqual(verified["results"]["c6"]["value"], 14)
        self.assertEqual(self.cli.ok("learning_state", {"session_id": self.sid})["practice"]["band_code"], "B2")
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
            row = db.execute("SELECT body FROM eval WHERE id=?", (verified["eval_id"],)).fetchone()
            old = json.loads(row[0])
            old["measurement"].pop("revision")
            db.execute("UPDATE eval SET body=? WHERE id=?", (json.dumps(old), verified["eval_id"]))
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["next_action"], "plan_upgrade_preview")
        self.assertEqual(state["practice"]["band_code"], "B1")
        self.assertEqual(state["upgrade"]["measurement_recheck_bands"], ["B1"])
        self.assertTrue(self.cli.call("graduation", {"session_id": self.sid})[0])


    def test_first_session_extension_follows_first_activity_and_rejects_blank_title(self):
        error, payload = self.cli.call("session_open", {"title": "  ", "raw_goal": "学习记账"})
        self.assertTrue(error)
        self.assertEqual(payload["code"], "E_SCHEMA")
        self.prepare(daily_cap=False)
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "核对收支", "hours_week": 3})
        draft = {**spreadsheet_plan(self.sid), "first_session_minutes": 40}
        launched = self.cli.ok("plan_launch", draft)
        old_time = (date.today() - timedelta(days=1)).isoformat() + "T09:00:00"
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
            db.execute("UPDATE path SET created_at=? WHERE id=?", (old_time, launched["path_id"]))
            db.execute("UPDATE task SET created_at=? WHERE session_id=?", (old_time, self.sid))
        day = self.cli.ok("day_start", {"session_id": self.sid})
        self.assertEqual((day["budget_source"], day["minutes"]), ("weekly_sessions", 40))
        self.assertIsNone(day["daily_limit_minutes"])
        self.assertTrue(day["first_session_pending"])
        self.assertIsNone(day["first_study_day"])
        task_id = day["tasks"][0]["id"]
        self.cli.ok("finish", {"task_id": task_id, "result": "ok"})
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
            db.execute("UPDATE attempt SET created_at=? WHERE task_id=?", (old_time, task_id))
        day = self.cli.ok("day_start", {"session_id": self.sid})
        self.assertEqual((day["budget_source"], day["minutes"]), ("weekly_sessions", 60))
        self.assertEqual(day["first_study_day"], old_time[:10])
        self.assertFalse(day["one_time_extension_active"])
        self.assertEqual(day["first_session_minutes"], 40)
        draft = {**draft, "base_version": launched["version"], "first_session_minutes": 38}
        too_long = deepcopy(draft)
        too_long["bands"][0]["skills"][0]["minutes"] = 35
        too_long["first_exercises"][0]["minutes"] = 28
        rebuilt = self.cli.ok("plan_launch", too_long)
        self.assertEqual(rebuilt["first_session"]["minutes"], 60)
        self.assertEqual(rebuilt["first_session"]["tasks"][0]["est_minutes"], 28)
        self.assertEqual(rebuilt["first_session"]["first_study_day"], old_time[:10])

    def test_goal_material_and_model_research_publish_self_paced_course(self):
        raw = "我想用 SQLite 把收到的订单按类别汇总。"
        sid = self.cli.ok("session_open", {"raw_goal": raw})["session_id"]
        self.cli.ok("goal_confirm", {"session_id": sid, "terminal": "独立写出可复查的分类订单汇总"})
        locator = "https://sqlite.org/lang_select.html#resultset"
        self.cli.ok("research_log", {"session_id": sid, "question": "用户订单样表和 SQLite 的查询处理顺序",
                                     "findings": ["练习使用用户给出的 orders(category, total) 样表",
                                                  "先筛选输入行，再对筛选结果分组汇总"],
                                     "sources": ["用户提供的 orders(category, total) 摘要", locator]})
        self.cli.ok("note_upsert", {"session_id": sid, "kind": "brief", "body_md": "先筛选订单，再按类别汇总并核对。",
                                    "sources": [locator]})
        self.cli.ok("gate_record", {"session_id": sid, "stage": "C",
                                     "dims": dict(measurable=4, feasible=4, evidence=4, prereq=4, risk=4)})
        resources = [{"id": "sqlite-select", "title": "SQLite SELECT 文档", "kind": "official",
                      "tier": "primary", "nodes": ["filter", "group"], "confidence": 1, "url": locator}]
        draft = {
            "session_id": sid, "resources": resources, "standard_based": False,
            "bands": [
                {"name": "筛选原始订单", "skills": [{"code": "filter", "name": "筛选交易", "practice": "保留指定金额的订单",
                                                  "minutes": 20, "teaching": {
                       "minutes": 24, "resource_ids": ["sqlite-select"],
                       "explanation": "FROM 确定查询的数据表。WHERE 决定哪些订单进入结果，每一行单独比较金额。",
                       "example": {"prompt": "找出金额大于十元的订单。", "walkthrough":
                                   "使用 SELECT * FROM orders WHERE total > 10。十元订单不会被选中。"}}}],
                 "checkpoint": {"task": "提交筛选查询和结果", "criteria": ["表名正确", "条件正确", "结果能核对"]}},
                {"name": "按类别核对金额", "skills": [{"code": "group", "name": "汇总交易", "practice": "核对每组金额",
                                                  "requires": ["filter"], "minutes": 30,
                                                  "teaching": {"minutes": 16, "resource_ids": ["sqlite-select"],
                       "explanation": "GROUP BY 为每个类别创建一个分组，SUM 对组内金额求和，先保留可以手算的样例。",
                       "example": {"prompt": "为两种商品各算小计。", "walkthrough":
                                   "用 GROUP BY category 分组并以 SUM(total) 得到各组小计。"}}}],
                 "checkpoint": {"task": "输出分类汇总", "criteria": ["分类正确", "小计正确", "结果能复核"]}},
            ],
            "first_exercises": [{"node_code": "filter", "prompt": "找出金额至少 20 元的订单。",
                                 "minutes": 15, "reference": "SELECT * FROM orders WHERE total >= 20",
                                 "hints": ["选出数据表", "用 WHERE 筛选", "比较金额", "包含边界 20"]}],
        }
        course = self.cli.ok("plan_launch", draft)
        first = course["first_session"]
        self.assertEqual(first["estimated_minutes"], 39)
        self.assertEqual(first["lessons"][0]["resources"], resources)
        self.assertEqual((first["budget_source"], first["remaining_weekly_minutes"]), ("self_paced", None))
        self.assertEqual(course["path"]["spec"]["nodes"][0]["hours"] * 60, 39)
        state = self.cli.ok("learning_state", {"session_id": sid})
        self.assertEqual(state["session"]["raw_goal"], raw)
        self.assertEqual(state["practice"]["ready_nodes"], ["filter"])
        self.assertEqual(state["path"]["spec"]["edges"], [["filter", "group"]])
        error, _ = self.cli.call("task_add", {"session_id": sid, "node_code": "group",
                                               "prompt": "对尚未学习的分组内容出题"})
        self.assertTrue(error)
        self.assertIn("先用首练摸底", str(course["card"]))

    def test_flexible_week_and_short_first_sitting_allow_complete_teaching(self):
        self.prepare(daily_cap=False)
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "核对收支", "hours_week": 3,
                                     "constraints": {"daily_minutes": 25}})
        draft = spreadsheet_plan(self.sid)
        draft.update(weeks=2, sessions_per_week=3, session_minutes=60)
        draft.pop("first_session_minutes")
        draft.pop("teaching_mode")
        for band in draft["bands"]:
            for skill in band["skills"]:
                skill["teaching"] = learning_lesson(skill["name"])
        skill = draft["bands"][0]["skills"][0]
        skill["teaching"]["minutes"] = 24
        draft["first_exercises"][0]["minutes"] = 15
        course = self.cli.ok("plan_launch", draft)
        day = course["first_session"]
        self.assertEqual(course["path"]["spec"]["launch"]["time_plan"]["available_minutes"], 360)
        self.assertEqual((day["lessons"][0]["minutes"], day["tasks"]), (24, []))
        self.assertIn("lesson_first", {item["action"] for item in day["time_options"]})
        args = {"session_id": self.sid, "node_code": "n01", "completed": True, "elapsed_s": 24 * 60}
        self.cli.ok("lesson_get", args)
        lengthened = self.cli.ok("day_start", {"session_id": self.sid, "extension_minutes": 20})
        self.assertEqual(lengthened["remaining_daily_minutes"], 21)
        self.assertEqual(lengthened["remaining_weekly_minutes"], 156)
        self.assertTrue(lengthened["one_time_extension_active"])
        self.assertEqual(lengthened["tasks"][0]["est_minutes"], 15)
        self.assertEqual(self.cli.ok("day_start", {"session_id": self.sid})["extension_minutes"], 20)
        lesson_only = self.cli.ok("day_start", {"session_id": self.sid, "lesson_only": True})
        self.assertEqual(lesson_only["tasks"], [])
        yesterday = (date.today() - timedelta(days=1)).isoformat() + "T16:00:00"
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
            db.execute("UPDATE eval SET created_at=? WHERE kind='study_extension' AND session_id=?",
                       (yesterday, self.sid))
        self.assertEqual(self.cli.ok("day_start", {"session_id": self.sid})["extension_minutes"], 0)
        self.cli.ok("day_start", {"session_id": self.sid, "extension_minutes": 20})
        restored = self.cli.ok("day_start", {"session_id": self.sid, "extension_minutes": 0})
        self.assertEqual(restored["remaining_daily_minutes"], 1)
        self.assertEqual(restored["tasks"], [])
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "核对收支",
                                     "constraints": {"daily_minutes": None}})
        open_day = self.cli.ok("day_start", {"session_id": self.sid, "minutes": 60})
        self.assertIsNone(open_day["daily_limit_minutes"])
        self.assertEqual(open_day["minutes"], 60)
        self.assertEqual(open_day["tasks"][0]["est_minutes"], 15)

    def test_symbolic_answer_and_missing_hints_allow_verified_progress(self):
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        draft["first_exercises"][0]["hints"] = []
        path = self.cli.ok("plan_launch", draft)
        first = path["first_session"]["tasks"][0]["id"]
        for _ in range(2):
            hint = self.cli.ok("hint_next", {"task_id": first})
            self.assertEqual((hint["text"], hint["level"], hint["exhausted"]), ("", 0, True))
        attempt = self.cli.ok("finish", {"task_id": first, "answer": ">=", "result": "ok"})
        self.assertEqual((attempt["hint_level"], attempt["evidence"]), (0, "pending-judge"))
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.assertEqual(state["pending_judgments"], [{"task_id": first, "answer": ">="}])
        result = self.cli.ok("judge_answer", {"session_id": self.sid, "task_id": first, "verdict": "ok",
                                             "reason": "比较符号包含边界值，写法正确"})
        self.assertEqual(result["judge"], "ok")

    def test_explicit_time_and_charged_estimates_match(self):
        self.prepare(daily_cap=False)
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "核对收支", "hours_week": 3,
                                     "constraints": {"daily_minutes": 10}})
        draft = {**spreadsheet_plan(self.sid), "weeks": 1, "sessions_per_week": 3}
        launch = self.cli.ok("plan_launch", draft)
        self.assertEqual(launch["path"]["spec"]["schedule"]["weeks"], 3)
        self.assertEqual(launch["path"]["spec"]["goal"]["hours_week"], 3)
        starter = launch["first_session"]["tasks"][0]["id"]
        self.cli.ok("task_drop", {"session_id": self.sid, "task_id": starter})
        task = self.cli.ok("task_add", {"session_id": self.sid, "node_code": "n01",
                                       "prompt": "在样表上记录一笔支出"})
        self.cli.ok("task_add", {"session_id": self.sid, "node_code": "n01",
                                 "prompt": "练习复制两笔支出", "est_minutes": 4})
        day = self.cli.ok("day_start", {"session_id": self.sid})
        self.assertEqual([row["id"] for row in day["tasks"]], [task["task_id"]])
        self.assertEqual(day["estimated_minutes"], 7)
        finished = self.cli.ok("finish", {"task_id": task["task_id"], "result": "ok"})
        self.assertEqual(finished["budget_charge_s"], day["estimated_minutes"] * 60)
        self.assertEqual(self.cli.ok("day_start", {"session_id": self.sid})["remaining_daily_minutes"], 3)

    def test_recorded_research_decision_unblocks_launch(self):
        self.prepare()
        research = {"session_id": self.sid, "question": "分类标准如何统一？"}
        self.cli.ok("research_log", {**research, "conflicts": ["两份样表分类不同"]})
        draft = spreadsheet_plan(self.sid)
        error, result = self.cli.call("plan_launch", draft)
        self.assertTrue(error)
        self.assertEqual(result["code"], "E_NORESEARCH")
        self.cli.ok("research_log", {**research, "decision": "用用户的订单分类作为本课程统一口径"})
        launched = self.cli.ok("plan_launch", draft)
        self.assertEqual(launched["stage"], "D")
        self.assertFalse(any("调研冲突还没裁决" in warning for warning in launched["warnings"]))

    def test_stale_assessment_cannot_advance_or_graduate(self):
        self.prepare()
        self.cli.ok("plan_launch", spreadsheet_plan(self.sid))
        for code in ("B1", "B2"):
            self.cli.ok("pass_band_manual", {"session_id": self.sid, "band_code": code,
                                             "confirm_external": True, "note": "展示并复核记录和统计结果"})
        self.cli.ok("week_report", {"session_id": self.sid})
        self.assertEqual(self.cli.ok("band_gate", {"session_id": self.sid})["stage"], "F")
        state = self.cli.ok("learning_state", {"session_id": self.sid})
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": state["goal"]["terminal"],
                                     "constraints": {"required_criteria": ["复核对账凭证"]}})
        for tool, args in (("band_gate", {}), ("checkpoint_record", {"band_code": "B1"}),
                           ("pass_band_manual", {"band_code": "B1"}), ("graduation", {})):
            with self.subTest(tool=tool):
                error, result = self.cli.call(tool, {"session_id": self.sid, **args})
                self.assertTrue(error)
                self.assertIn("重新编译", result["message"])
        preview = self.cli.ok("graduation", {"session_id": self.sid, "preview": True})
        self.assertEqual(preview["stage"], "F")
        self.assertTrue(preview["assessment_needs_recompile"])
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "制作库存登记表"})
        for tool in ("day_start", "task_next", "band_gate", "graduation"):
            error, result = self.cli.call(tool, {"session_id": self.sid})
            self.assertTrue(error)
            self.assertIn("学习目标已变化", result["message"])

    def test_requested_time_plus_extension_and_live_weekly_rhythm(self):
        self.prepare(daily_cap=False)
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "核对收支", "hours_week": 3})
        draft = spreadsheet_plan(self.sid)
        draft.pop("first_session_minutes")
        draft["sessions_per_week"] = 2
        self.cli.ok("plan_launch", draft)
        cases = [
            ({"minutes": 30, "extension_minutes": 20}, 50, []),
            ({"minutes": 30}, 50, []),
            ({"minutes": 200, "extension_minutes": 0}, 180, ["本周仅余"]),
        ]
        for options, expected, warnings in cases:
            with self.subTest(options=options):
                day = self.cli.ok("day_start", {"session_id": self.sid, **options})
                self.assertEqual(day["minutes"], expected)
                for expected_warning in warnings:
                    self.assertIn(expected_warning, str(day["warnings"]))
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "核对收支", "hours_week": 2,
                                     "constraints": {"daily_minutes": 25}})
        day = self.cli.ok("day_start", {"session_id": self.sid})
        self.assertEqual((day["sessions_per_week"], day["session_minutes"], day["budget_source"]), (2, 60, "daily_limit"))
        capped = self.cli.ok("day_start", {"session_id": self.sid, "minutes": 30, "extension_minutes": 20})
        self.assertEqual((capped["minutes"], capped["daily_limit_minutes"]), (45, 45))
        self.assertIn("今天的可用时间", str(capped["warnings"]))

    def test_alignment_catches_later_content_and_discovers_required_ids(self):
        self.prepare()
        required = "方形闭合误差 1mm"
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "练习几何画线",
                                     "constraints": {"required_criteria": [required]}})
        draft = spreadsheet_plan(self.sid)
        draft.pop("teaching_mode")
        draft["first_session_minutes"] = 1
        for band in draft["bands"]:
            for skill in band["skills"]:
                skill["teaching"] = learning_lesson(skill["name"])
        first = draft["bands"][0]["skills"][0]["teaching"]
        first["explanation"] += "先画垂直线并逐次比对纸面上的竖线。"
        first["terms"] = ["垂直线"]
        later = draft["bands"][1]["skills"][0]["teaching"]
        later["explanation"] += "这里练方形闭合误差 1mm。"
        later["terms"] = ["方形闭合"]
        first_task = draft["first_exercises"][0]
        valid_prompt = first_task["prompt"]
        first_task["prompt"] = "另画一个方形并保持闭合误差 1mm。"
        err, data = self.cli.call("plan_launch", draft)
        self.assertTrue(err)
        self.assertIn("n03", data["message"])
        first_task["prompt"] = valid_prompt
        check = draft["bands"][0]["checkpoint"]
        original = check["criteria"][0]
        check["criteria"][0] = required
        err, data = self.cli.call("plan_launch", draft)
        self.assertTrue(err)
        self.assertIn("B1 c1", data["message"])
        check["criteria"][0] = original
        check["criterion_alignment"] = {"c1": {"nodes": ["n03"], "terms": ["方形闭合"]}}
        draft["bands"][1]["checkpoint"]["criteria"][0] = required
        err, data = self.cli.call("plan_launch", draft)
        self.assertTrue(err)
        self.assertIn("后续", data["message"])
        check["criterion_alignment"]["c1"] = {"nodes": ["n01"], "terms": ["不存在的术语"]}
        err, data = self.cli.call("plan_launch", draft)
        self.assertTrue(err)
        self.assertIn("未在指定讲解", data["message"])
        check["criterion_alignment"]["c1"]["terms"] = ["垂直线"]
        check["covers"] = {required: "c1"}
        err, data = self.cli.call("plan_launch", draft)
        self.assertTrue(err)
        self.assertIn('{"c1":', data["message"])
        check.pop("covers")
        first["resource_ids"] = ["missing-resource"]
        self.assertIn("未知", self.cli.call("plan_launch", draft)[1]["message"])
        first.pop("resource_ids")
        first_task["prompt"] = first["example"]["prompt"]
        self.assertIn("重复", self.cli.call("plan_launch", draft)[1]["message"])
        first_task["prompt"] = valid_prompt
        launched = self.cli.ok("plan_launch", draft)
        self.assertEqual(launched["checkpoints"][1]["criteria"][0], {"id": "c1", "text": required, "from_nodes": ["n03"]})
        self.assertEqual(launched["path"]["spec"]["bands"][1]["gate"]["covers"], {"c1": required})
        self.assertEqual(launched["first_session"]["lessons"][0]["node_code"], "n01")
        self.assertEqual(launched["first_session"]["tasks"], [])
        err, data = self.cli.call("task_add", {"session_id": self.sid, "node_code": "n01",
                                               "prompt": "方形闭合误差 1mm"})
        self.assertTrue(err)
        self.assertIn("n03", data["message"])

    def test_tool_contracts_and_secondary_flows_over_mcp(self):
        # Having an assessment requirement is valid before a learning path has been built.
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": "做一份汇总",
                                     "constraints": {"required_criteria": ["核查"]}})
        err, missing = self.cli.call("band_gate", {"session_id": self.sid})
        self.assertTrue(err)
        self.assertEqual(missing["code"], "E_NOTFOUND")
        self.prepare()
        args = {"session_id": self.sid}
        self.assertEqual(self.cli.ok("research_list", args)["count"], 1)
        self.assertTrue(self.cli.ok("note_get", {**args, "kind": "brief"})["found"])
        self.assertTrue(self.cli.ok("evidence_read", {**args, "kinds": ["brief"]})["items"][0]["available"])
        brief = "受众：新手\n## 术语\n- 样表\n## 判据\n| 10% | 20% | 30% |\n## 周期\n两阶段\n## 投入\n练一次\n## 冲突\n无"
        self.cli.ok("note_upsert", {**args, "kind": "brief", "body_md": brief})
        checked = self.cli.ok("brief_check", args)
        self.assertTrue(checked["pass"])
        self.assertTrue(any("合计 100" in warning for warning in checked["warnings"]))
        self.assertTrue(any("术语段" in warning for warning in checked["warnings"]))
        self.assertTrue(self.cli.ok("term_upsert", {**args, "term": "样表",
                                                    "senses": [{"sense": "练习表格"}],
                                                    "chosen": "练习表格"})["term_id"])
        plan = build_spec(self.sid)
        self.cli.ok("map_upsert", {**args, "nodes": plan["nodes"], "edges": plan["edges"]})
        bad = self.cli.call("gate_record", {**args, "stage": "C", "dims": {"measurable": 4, "extra": 1}})[1]
        for label in ("feasible", "evidence", "prereq", "risk", "extra"):
            self.assertIn(label, bad["message"])
        self.cli.ok("goal_confirm", {**args, "terminal": "做一份汇总", "constraints": {"required_criteria": []}})
        artifact = self.root / "audit.txt"
        artifact.write_text("核对样表", encoding="utf-8")
        plan["bands"][0]["gate"]["measure"]["checks"][0]["artifact"] = {"name": artifact.name}
        legacy = self.cli.ok("path_compile", {**args, "spec": plan})
        self.assertEqual(legacy["stage"], "D")
        task = self.cli.ok("task_add", {**args, "node_code": "n01", "prompt": "演示画线练习",
                                       "task_kind": "build", "ref_answer": "检查纸面的直线和边缘"})
        self.assertIn("直线", self.cli.ok("explain", {"task_id": task["task_id"]})["answer"])
        action = self.cli.ok("finish", {"task_id": task["task_id"], "result": "partial", "judged_by": "coach",
                                         "judge_reason": "纸面直线方向正确但末端弯曲明显"})
        self.assertIn("操作", action["verdict"])
        self.assertEqual(action["next_action"], "retry_same_node")
        self.assertIn("换一道", action["next"])
        self.cli.ok("pause_session", {**args, "until": (date.today()+timedelta(days=1)).isoformat()})
        self.cli.ok("resume_session", args)
        self.assertNotIn("paused_until", self.cli.ok("day_start", args))
        self.assertEqual(self.cli.ok("verify_artifacts", args)["items"][0]["verdict"], "missing")
        self.cli.ok("attach_artifact", {**args, "name": artifact.name, "path": str(artifact)})
        self.assertEqual(self.cli.ok("verify_artifacts", args)["items"][0]["verdict"], "ok")
        artifact.write_text("产物后续发生变动", encoding="utf-8")
        self.assertEqual(self.cli.ok("verify_artifacts", args)["items"][0]["verdict"], "hash_mismatch")
        template = {"key": "sample-audit"}
        self.cli.ok("template_io", {**template, "action": "save", "body": {"name": "测试模板"}})
        self.assertEqual(self.cli.ok("template_review", {**template, "verdict": "approved"})["status"], "approved")
        snap = self.cli.ok("backup_io", {"action": "snapshot", "scope": "tpl"})
        self.assertTrue(snap["snapshot"])
        self.assertTrue(self.cli.ok("backup_io", {"action": "list"})["backups"])

    def test_forecast_measurement_artifact_controls_checkpoint(self):
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        checkpoint = draft["bands"][0]["checkpoint"]
        checkpoint["criteria"] = ["命中率达到要求", "误报率在上限内", "概率误差在上限内"]
        checkpoint["numeric_rules"] = [
            {"id": "c1", "metric": "hit_rate", "min": 0.75, "min_samples": 2},
            {"id": "c2", "metric": "false_alarm_rate", "max": 0.25, "min_samples": 2},
            {"id": "c3", "metric": "brier", "max": 0.2, "min_samples": 4},
        ]
        first = self.cli.ok("plan_launch", draft)["first_session"]["tasks"][0]["id"]
        self.cli.ok("finish", {"task_id": first, "result": "ok", "judged_by": "coach",
                               "judge_reason": "逐笔核对录入的金额和类别一致"})
        for code, prompt in [("n01", "核对第二笔记录"), ("n02", "修复类别错误"), ("n02", "核对整张小表")]:
            task = self.cli.ok("task_add", {"session_id": self.sid, "node_code": code, "prompt": prompt})
            self.cli.ok("finish", {"task_id": task["task_id"], "result": "ok", "judged_by": "coach",
                                   "judge_reason": "独立完成样例并核对了分类明细"})
        forecasts = [{"probability": probability, "observed": observed}
                     for probability, observed in [(0.8, True), (0.9, True), (0.2, False), (0.1, False)]]
        sample = {"forecasts_by_criterion": {cid: forecasts for cid in ("c1", "c2", "c3")}}
        args = {"session_id": self.sid, "band_code": "B1", "submission": "提交概率记录和事后观测"}
        reported = self.cli.ok("checkpoint_record", {**args, "measurement_data": sample})
        self.assertEqual(reported["status"], "undecidable")
        file = self.root / "forecasts.json"
        file.write_text(json.dumps(sample), encoding="utf-8")
        artifact = self.cli.ok("attach_artifact", {"session_id": self.sid, "name": file.name, "path": str(file)})
        checked = self.cli.ok("checkpoint_record", {**args, "measurement_artifact_id": artifact["artifact_id"]})
        self.assertEqual(checked["status"], "pass")
        self.assertEqual(checked["results"]["c1"]["sample_count"], 2)
        self.assertEqual(checked["results"]["c2"]["value"], 0)
        self.assertAlmostEqual(checked["results"]["c3"]["value"], 0.025)
        self.assertEqual(self.cli.ok("learning_state", {"session_id": self.sid})["practice"]["band_code"], "B2")

    def test_named_brief_consistent_with_launch_and_recoverable_constraints(self):
        self.prepare()
        args = {"session_id": self.sid}
        incomplete = self.cli.ok("note_upsert", {**args, "kind": "brief", "audience": "起步",
                                                 "body_md": "受众：刚入门"})
        generic = self.cli.ok("note_upsert", {**args, "kind": "brief",
                   "body_md": "受众：初学。术语：分类。判据：核对。周期：分阶段。投入：五分钟。冲突：无。"})
        for audience, note_id, expected in (("起步", incomplete["note_id"], False), ("", generic["note_id"], True)):
            with self.subTest(audience=audience):
                check = self.cli.ok("brief_check", {**args, "audience": audience})
                note = self.cli.ok("note_get", {**args, "kind": "brief", "audience": audience})
                launched = self.cli.ok("plan_launch", {**spreadsheet_plan(self.sid), "brief_audience": audience})
                self.assertEqual((note["id"], check["note_id"], launched["brief_note_id"]), (note_id,) * 3)
                self.assertEqual((check["pass"], launched["brief_ok"]), (expected, expected))
                self.assertEqual(check["missing"], launched["brief_missing"])
        profile = {"units": ["u1"], "language": "en", "format": "short"}
        self.cli.ok("goal_confirm", {**args, "terminal": "学习记账",
                                     "constraints": {"assessment_profile": profile}})
        state = self.cli.ok("learning_state", args)
        self.assertFalse(state["goal"]["constraints"]["assessment_profile"]["require_local_scan"])
        self.cli.ok("goal_confirm", {**args, "terminal": state["path"]["spec"]["goal"]["terminal"],
                                     "constraints": {"assessment_profile": None}})
        self.assertNotIn("assessment_profile", self.cli.ok("learning_state", args)["goal"]["constraints"])

    def test_finish_reason_settles_and_empty_queue_returns_next_task(self):
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        draft["bands"][0]["skills"][0]["minutes"] = 3
        incomplete = {**draft, "resources": [{"title": "样表"}]}
        error, rejected = self.cli.call("plan_launch", incomplete)
        self.assertTrue(error)
        self.assertTrue(all(any(key in issue["message"] for issue in rejected["issues"])
                            for key in ("id", "kind", "tier", "nodes", "confidence")))
        first = self.cli.ok("plan_launch", draft)["first_session"]["tasks"][0]["id"]
        result = self.cli.ok("finish", {"task_id": first, "answer": "逐笔登记到金额列", "result": "ok",
                                      "judge_reason": "逐笔检查后，类型和金额都符合约定"})
        self.assertEqual((result["evidence"], result["checks_total"]), ("coach_judged", 1))
        self.assertEqual(result["checks"][0]["id"], "overall")
        self.assertEqual(self.cli.ok("learning_state", {"session_id": self.sid})["pending_judgments"], [])
        day = self.cli.ok("task_next", {"session_id": self.sid, "minutes": 5})
        self.assertEqual((day["tasks"], day["next_action"], day["card"]["next_tool"]), ([], "task_add", "task_add"))
        self.assertEqual(day["next_task"], {"node_code": "n01", "minutes": 5})

    def test_five_minute_sittings_separate_the_lesson_and_exercise(self):
        self.prepare(daily_cap=False)
        draft = spreadsheet_plan(self.sid)
        draft.pop("teaching_mode")
        draft.update(first_session_minutes=5, session_minutes=5)
        for band in draft["bands"]:
            for skill in band["skills"]:
                skill["minutes"] = 4
                skill["teaching"] = learning_lesson(skill["name"])
                skill["teaching"]["minutes"] = 4
        draft["first_exercises"][0]["minutes"] = 5
        launch = self.cli.ok("plan_launch", draft)
        first = launch["first_session"]
        self.assertEqual((first["teaching_minutes"], first["tasks"], first["next_action"]), (4, [], "lesson_get"))
        self.assertTrue(any("仅练习约 5 分钟" in item["label"] for item in first["time_options"]))
        self.cli.ok("lesson_get", {"session_id": self.sid, "node_code": "n01", "completed": True})
        second = self.cli.ok("day_start", {"session_id": self.sid, "minutes": 5})
        self.assertEqual((second["lessons"], second["tasks"][0]["est_minutes"]), ([], 5))

    def test_term_inference_and_per_node_link(self):
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        draft.pop("teaching_mode")
        for band in draft["bands"]:
            for skill in band["skills"]:
                skill["teaching"] = learning_lesson(skill["name"])
        lesson = draft["bands"][0]["skills"][1]["teaching"]
        lesson["explanation"] += "去除重项时先核对是否重复扣费。"
        lesson["terms"] = ["重复扣费"]
        task = draft["first_exercises"][0]
        original = task["prompt"]
        task.update(prompt="指出如何识别重复扣费", terms=[])
        error, data = self.cli.call("plan_launch", draft)
        self.assertTrue(error)
        self.assertIn("范围外", data["message"])
        task["prompt"] = original
        check = draft["bands"][0]["checkpoint"]
        check["criterion_alignment"] = {"c1": {"nodes": ["n01", "n02"], "terms": ["重复扣费"]}}
        error, data = self.cli.call("plan_launch", draft)
        self.assertTrue(error)
        self.assertIn("n01", data["message"])
        check["criterion_alignment"]["c1"]["nodes"] = ["n02"]
        self.assertEqual(self.cli.ok("plan_launch", draft)["version"], 1)

    def test_independent_success_rates_are_evaluated_end_to_end(self):
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        check = draft["bands"][0]["checkpoint"]
        check["numeric_rules"] = [{"id": "c1", "metric": "success_rate", "min": .8, "min_samples": 10},
                                  {"id": "c2", "metric": "success_rate", "min": .8, "min_samples": 10}]
        starter = self.cli.ok("plan_launch", draft)["first_session"]["tasks"][0]["id"]
        self.cli.ok("finish", {"task_id": starter, "result": "ok", "judge_reason": "观察到独立录入且金额正确"})
        for code, prompt in (("n01", "录入第二组"), ("n02", "检查第一组"), ("n02", "检查第二组")):
            task = self.cli.ok("task_add", {"session_id": self.sid, "node_code": code, "prompt": prompt})
            self.cli.ok("finish", {"task_id": task["task_id"], "result": "ok",
                                   "judge_reason": "独立完成了样例并核对分类细节"})
        params = {"session_id": self.sid, "band_code": "B1", "submission": "两组独立试做记录",
                  "results": [{"id": "c3", "status": "pass", "evidence": "核对六行均已填写类别"}]}
        path = self.root / "trials.json"
        for second, overall in ((7, "fail"), (9, "pass")):
            trials = {"c1": {"successes": 8, "attempts": 10}, "c2": {"successes": second, "attempts": 10}}
            path.write_text(json.dumps({"trials": trials}), encoding="utf-8")
            artifact = self.cli.ok("attach_artifact", {"session_id": self.sid, "name": path.name, "path": str(path)})
            result = self.cli.ok("checkpoint_record", {**params, "measurement_artifact_id": artifact["artifact_id"]})
            self.assertEqual(result["status"], overall)
            self.assertEqual((result["results"]["c1"]["value"], result["results"]["c2"]["value"]), (.8, second / 10))
            if overall == "fail":
                gate = self.cli.ok("band_gate", {"session_id": self.sid})
                self.assertEqual([(item["kind"], item["status"]) for item in gate["measure_report"]],
                                 [("numeric", "pass"), ("numeric", "fail"), ("rubric", "pass")])
        self.assertEqual(self.cli.ok("learning_state", {"session_id": self.sid})["practice"]["band_code"], "B2")

    def test_one_goal_to_single_stage_without_administrative_tools(self):
        goal = "学会在电子表格里把一笔支出正确记成一行"
        self.cli.ok("goal_confirm", {"session_id": self.sid, "terminal": goal})
        args = {"session_id": self.sid}
        self.assertEqual(self.cli.ok("learning_state", args)["next_action"], "plan_launch")
        draft = spreadsheet_plan(self.sid)
        draft.pop("teaching_mode")
        draft["bands"] = draft["bands"][:1]
        band = draft["bands"][0]
        band["skills"] = band["skills"][:1]
        band["skills"][0]["teaching"] = learning_lesson("记一笔支出")
        band["checkpoint"]["criteria"] = ["独立把每笔支出放入单独一行"]
        launch = self.cli.ok("plan_launch", draft)
        self.assertEqual((launch["stage"], launch["bands"], launch["gate_avg"]), ("D", 1, None))
        self.assertEqual(launch["first_session"]["lessons"][0]["node_code"], "n01")
        first = launch["first_session"]["tasks"][0]["id"]
        self.cli.ok("lesson_get", {**args, "node_code": "n01", "completed": True})
        self.cli.ok("finish", {"task_id": first, "result": "ok", "judge_reason": "逐笔核对了支出独立成行"})
        second = self.cli.ok("task_add", {**args, "node_code": "n01", "prompt": "把两笔午餐支出分别记入表中"})
        self.cli.ok("finish", {"task_id": second["task_id"], "result": "ok", "judge_reason": "新的两笔记录均独立成行"})
        state = self.cli.ok("learning_state", args)
        self.assertEqual(state["next_action"], "band_gate")
        checkpoint = self.cli.ok("checkpoint_record", {**args, "band_code": "B1",
                                 "submission": "提交可以查看的两行费用记录",
                                 "results": [{"id": "c1", "status": "pass",
                                              "evidence": "核对两笔费用各自占一行，金额正确"}]})
        self.assertEqual(checkpoint["status"], "pass")
        self.cli.ok("week_report", args)
        self.assertEqual(self.cli.ok("band_gate", args)["stage"], "F")
        self.assertEqual(self.cli.ok("graduation", args)["stage"], "G")

    def test_term_pacing_rejects_five_words_and_displays_the_split_lesson(self):
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        draft.pop("teaching_mode")
        draft["bands"] = draft["bands"][:1]
        first, second = draft["bands"][0]["skills"]
        first["name"], second["name"] = "辨认耳机单元", "认识声学部件"
        exercise = draft["first_exercises"][0]
        exercise["prompt"] = "辨认用线圈带动薄片的单元。"
        exercise["reference"] = "对应动圈。"
        cards = [
            {"term": "动圈", "oneline": "用线圈带动薄片发声", "contrast": "区别于用小簧片驱动的结构"},
            {"term": "动铁", "oneline": "小金属簧片受磁力带动", "contrast": "结构不靠整片线圈推拉"},
            {"term": "平板", "oneline": "电路铺在大片薄片上，让它一起动", "contrast": "受力面积比小簧片大"},
            {"term": "静电", "oneline": "电场给极薄的发声面施力", "contrast": "不靠线圈产生磁力"},
        ]
        terms = [card["term"] for card in cards]
        first["teaching"] = {
            "minutes": 5, "terms": terms, "new_terms": terms, "cards": cards,
            "explanation": "先认四种发声结构。动圈、动铁、平板、静电分别使用不同的力或结构。",
            "example": {"prompt": "用电场带动发声面的结构是哪种？", "walkthrough": "题面强调电场，所以是静电。"},
        }
        second["teaching"] = {
            "minutes": 5, "terms": ["动圈", "振膜", "耳放"], "new_terms": ["振膜", "耳放"],
            "cards": [{"term": "振膜", "oneline": "来回运动并推空气的薄片", "contrast": "它承担实际发声"},
                      {"term": "耳放", "oneline": "为耳机放大信号的设备", "contrast": "它负责提供信号而非发声"}],
            "explanation": "动圈的振膜推动空气，耳放负责提供电信号。",
            "example": {"prompt": "哪一部分带动空气？", "walkthrough": "在这两个部件中，振膜直接推动空气。"},
        }
        crowded = deepcopy(draft)
        lesson = crowded["bands"][0]["skills"][0]["teaching"]
        lesson["terms"].append("振膜")
        lesson["cards"].append(second["teaching"]["cards"][0])
        lesson["explanation"] += "振膜也会振动。"
        error, data = self.cli.call("plan_launch", crowded)
        self.assertTrue(error)
        self.assertIn("声明了 5 个新术语", data["message"])
        self.assertIsNone(self.cli.ok("learning_state", {"session_id": self.sid})["path"])

        launched = self.cli.ok("plan_launch", draft)
        lesson = launched["first_session"]["lessons"][0]
        self.assertEqual(lesson["new_terms"], terms)
        self.assertEqual([card["term"] for card in lesson["cards"]], terms)
        fields = launched["first_session"]["card"]["fields"]
        names = next(field for field in fields if field["label"] == "本课新词（4 个）")
        self.assertEqual(names["value"], "动圈 · 动铁 · 平板 · 静电")
        self.assertNotIn("耳放", str(launched["first_session"]))
        next_lesson = self.cli.ok("lesson_get", {"session_id": self.sid, "node_code": "n02"})["lesson"]
        self.assertEqual(next_lesson["new_terms"], ["振膜", "耳放"])

    def test_term_card_contract_and_lesson_edits_share_validation(self):
        self.prepare()
        draft = spreadsheet_plan(self.sid)
        starter = draft["bands"][0]["skills"][0]
        material = learning_lesson("记一笔支出")
        material["explanation"] += "先认识类别和金额，再核对每一行。"
        material.update(terms=["类别", "金额"], new_terms=["类别", "金额"], cards=[
            {"term": "类别", "oneline": "用来区分哪类消费", "contrast": "回答花在何处"},
            {"term": "金额", "oneline": "一次消费付出的数字", "contrast": "回答花了多少"},
        ])
        starter["teaching"] = material
        for update, issue in [
            ({"cards": material["cards"][:1]}, "缺少术语卡"),
            ({"cards": [*material["cards"], material["cards"][0]]}, "重复"),
            ({"max_new_terms": 1}, "最多 1 个"),
            ({"new_terms": [], "cards": []}, "没有在前置讲解"),
            ({"cards": [{**material["cards"][0], "oneline": "类别是消费类别"}, material["cards"][1]]}, "复述术语"),
        ]:
            with self.subTest(issue=issue):
                starter["teaching"] = {**material, **update}
                error, data = self.cli.call("plan_launch", draft)
                self.assertTrue(error)
                self.assertIn(issue, data["message"])
        starter["teaching"] = material
        launched = self.cli.ok("plan_launch", draft)
        args = {"session_id": self.sid, "node_code": "n01", "base_version": launched["version"]}
        error, data = self.cli.call("lesson_upsert", {**args, "teaching": {**material, "max_new_terms": 1}})
        self.assertTrue(error)
        self.assertIn("最多 1 个", data["message"])
        edit = {key: value for key, value in material.items() if key not in ("new_terms", "cards", "terms")}
        edit["explanation"] += "然后核对记录是否完整。"
        updated = self.cli.ok("lesson_upsert", {**args, "teaching": edit})
        self.assertEqual(updated["lesson"]["cards"], material["cards"])
        self.close_client()
        self.cli = Client(self.root)
        reading = self.cli.ok("lesson_get", {"session_id": self.sid, "node_code": "n01"})
        self.assertEqual(reading["lesson"]["new_terms"], ["类别", "金额"])
        self.assertIn("记录是否完整", reading["lesson"]["explanation"])

    def test_incomplete_standard_warns_and_old_path_can_add_teaching(self):
        self.prepare()
        draft = {**spreadsheet_plan(self.sid), "standard_based": True}
        launched = self.cli.ok("plan_launch", draft)
        self.assertIn("尚未记录标准", str(launched["card"]))
        args = {"session_id": self.sid, "node_code": "n01"}
        self.assertFalse(self.cli.ok("lesson_get", args)["found"])
        response = self.cli.ok("lesson_upsert", {**args, "base_version": 1,
                                                        "teaching": learning_lesson("记一笔支出")})
        self.assertEqual(response["lesson"]["minutes"], 3)
        self.assertEqual(self.cli.ok("day_start", {"session_id": self.sid})["lessons"][0]["node_code"], "n01")


    def test_planned_downstream_practice_unlocks_and_requires_sensory_evidence(self):
        self.prepare()
        args = {"session_id": self.sid}
        draft = spreadsheet_plan(self.sid)
        band = draft["bands"][0]
        draft["bands"] = [band]
        band["skills"][0]["teaching"] = learning_lesson("记一笔支出")
        band["checkpoint"].update(
            criteria=["从口述中准确读出金额列"],
            criterion_alignment={"c1": {"nodes": ["n01"], "terms": ["金额列"]}},
            sensory_evidence={"c1": "audio"},
        )
        draft["practice_exercises"] = [
            {**draft["first_exercises"][0], "node_code": code, "prompt": prompt}
            for code, prompt in [("n01", "把面包和牛奶分别录入两行。"), ("n02", "排查没有类别的明细。"),
                                 ("n02", "清理重复记录并逐行复核。")]
        ]
        preview = self.cli.ok("plan_launch", {**draft, "preview": True})
        self.assertEqual(preview["nodes_without_practice"], [])
        self.assertIsNone(self.cli.ok("learning_state", args)["path"])
        launch = self.cli.ok("plan_launch", draft)
        self.assertEqual(launch["checkpoints"][0]["criteria"][0]["from_nodes"], ["n01"])
        self.assertEqual(launch["checkpoints"][0]["criteria"][0]["media_kind"], "audio")
        self.cli.ok("lesson_get", {**args, "node_code": "n01", "completed": True})
        day = self.cli.ok("day_start", args)
        self.assertEqual([task["node_code"] for task in day["tasks"]], ["n01", "n01"])
        hidden = self._pending_preloaded_task("n02")
        error, rejected = self.cli.call("finish", {"task_id": hidden, "result": "ok"})
        self.assertEqual((error, rejected["code"]), (True, "E_CONFLICT"))
        for index, task in enumerate(day["tasks"]):
            if index == 0:
                self.cli.ok("hint_next", {"task_id": task["id"]})
            done = self.cli.ok("finish", {"task_id": task["id"], "result": "ok",
                                          "judge_reason": "核对笔数与金额均已逐行写对"})
            self.assertEqual(done["node_passed"], bool(index))
            if index == 0:
                self.assertIn("一级提示", done["interval_reason"])
                self.assertNotIn("独立做对", done["interval_reason"])
        day = self.cli.ok("day_start", args)
        self.assertEqual([task["node_code"] for task in day["tasks"]], ["n02", "n02"])
        for task in day["tasks"]:
            self.cli.ok("finish", {"task_id": task["id"], "result": "ok",
                                   "judge_reason": "缺失分类与重复记录均已检查和处置"})
        submission = {**args, "band_code": "B1", "submission": "口述逐行核对消费金额",
                      "results": [{"id": "c1", "status": "pass",
                                   "evidence": "录音中按题面依次读出两笔并报出对应金额"}]}
        error, rejected = self.cli.call("checkpoint_record", submission)
        self.assertEqual((error, rejected["code"]), (True, "E_SCHEMA"))
        recording = self.root / "practice.wav"
        with wave.open(str(recording), "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(160))
        artifact = self.cli.ok("attach_artifact", {**args, "name": "练习录音", "path": str(recording)})["artifact_id"]
        checkpoint = self.cli.ok("checkpoint_record", {**submission, "submission_artifact_id": artifact})
        self.assertEqual(checkpoint["results"]["c1"]["source"], "manual_media_observation")
        self.cli.ok("week_report", args)
        self.assertEqual(self.cli.ok("band_gate", args)["stage"], "F")
        self.assertEqual(self.cli.ok("graduation", args)["stage"], "G")
        recording.write_bytes(b"edited recording")
        audit = self.cli.ok("verify_artifacts", {**args, "band_code": "B1"})
        self.assertEqual([(item["artifact_id"], item["verdict"]) for item in audit["items"]],
                         [(artifact, "hash_mismatch")])

    def _pending_preloaded_task(self, node_code):
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db:
            return db.execute("SELECT id FROM task WHERE session_id=? AND node_code=? LIMIT 1",
                              (self.sid, node_code)).fetchone()[0]

    def test_review_cards_and_public_tool_contract(self):
        self.prepare()
        args = {"session_id": self.sid}
        tools = {tool["name"]: tool for tool in self.cli.rpc("tools/list")["result"]["tools"]}
        self.assertEqual(len(tools), 42)
        self.assertIn("practice_exercises", tools["plan_launch"]["inputSchema"]["properties"])
        self.assertIn("review_terms", tools["lesson_get"]["inputSchema"]["properties"])
        err, rejected = self.cli.call("term_upsert", {**args, "term": "表", "senses": [{}], "chosen": "表"})
        self.assertEqual((err, rejected["code"]), (True, "E_SCHEMA"))
        draft = spreadsheet_plan(self.sid)
        lesson = learning_lesson("表")
        lesson["explanation"] += "先找到表的类别列。"
        lesson.update(terms=["表", "类别"], new_terms=["表", "类别"], cards=[
            {"term": "类别", "oneline": "区分消费花在什么地方", "contrast": "不同于消费金额"},
            {"term": "表", "alias": "支出清单", "oneline": "按行列组织信息的表格", "contrast": "不同于散写的备忘"},
        ])
        draft["bands"][0]["skills"][0]["teaching"] = lesson
        for change, reason in [
            ({"cards": None}, "同时填写"),
            ({"new_terms": ["表", "类别", "表头"]}, "也要列入 terms"),
            ({"cards": [*lesson["cards"], {"term": "表头", "oneline": "列上端的名称", "contrast": "不同于数值"}]},
             "只能对应本课新词"),
            ({"cards": [lesson["cards"][0], {**lesson["cards"][1], "alias": " 类 别 "}]}, "别名"),
        ]:
            invalid = {**lesson, **change}
            if invalid.get("cards") is None:
                invalid.pop("cards")
            draft["bands"][0]["skills"][0]["teaching"] = invalid
            err, data = self.cli.call("plan_launch", draft)
            self.assertEqual((err, data["code"]), (True, "E_SCHEMA"))
            self.assertIn(reason, data["message"])
        draft["bands"][0]["skills"][0]["teaching"] = lesson
        launch = self.cli.ok("plan_launch", draft)
        self.assertEqual([card["term"] for card in launch["first_session"]["lessons"][0]["cards"]],
                         ["表", "类别"])
        self.assertIn("支出清单", str(launch["first_session"]["card"]))
        node = {**args, "node_code": "n01"}
        self.cli.ok("lesson_get", {**node, "completed": True})
        self.assertEqual(self.cli.ok("day_start", args)["term_reviews"], [])
        for round_no, gap in enumerate((1, 2, 4), 1):
            yesterday = (date.today() - timedelta(days=gap)).isoformat()
            with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
                if round_no == 1:
                    db.execute("UPDATE eval SET created_at=? WHERE session_id=? AND kind='lesson_completed'",
                               (yesterday + "T12:00:00", self.sid))
                else:
                    db.execute("UPDATE eval SET body=json_set(body, '$.date', ?) WHERE id="
                               "(SELECT id FROM eval WHERE session_id=? AND kind='term_review' ORDER BY rowid DESC LIMIT 1)",
                               (yesterday, self.sid))
            entry = self.cli.ok("day_start", args)["term_reviews"][0]
            self.assertEqual([card["review_number"] for card in entry["cards"]], [round_no, round_no])
            self.assertEqual(self.cli.ok("lesson_get", {**node, "review_terms": ["表", "类别"]})["reviewed_terms"],
                             ["表", "类别"])
            self.assertEqual(self.cli.ok("lesson_get", {**node, "review_terms": ["表"]})["reviewed_terms"], [])
            self.assertEqual(self.cli.ok("day_start", args)["term_reviews"], [])

    def test_preview_reports_multiple_lessons_and_brief_reuses_matching_audience(self):
        self.prepare()
        args = {"session_id": self.sid}
        brief = "先说明怎么学习术语。\n## 受众\n零基础\n## 术语\n- 明细\n- 合计\n" \
                "## 判据\n完成 10 手牌、20 手牌、30 手牌举例。\n## 节奏\n每周三次\n## 投入\n一小时\n## 冲突\n无"
        note = self.cli.ok("note_upsert", {**args, "kind": "brief", "audience": "**零基础**", "body_md": brief})
        checked = self.cli.ok("brief_check", {**args, "audience": "零基础"})
        self.assertEqual((checked["pass"], checked["note_id"], checked["warnings"], checked["audience_fallback"]),
                         (True, note["note_id"], [], False))
        fallback = self.cli.ok("brief_check", {**args, "audience": "另一班"})
        self.assertEqual((fallback["pass"], fallback["note_id"], fallback["audience_fallback"]),
                         (True, note["note_id"], True))
        draft = {**spreadsheet_plan(self.sid), "preview": True, "teaching_mode": "guided"}
        err, rejected = self.cli.call("plan_launch", draft)
        self.assertEqual((err, rejected["code"]), (True, "E_SCHEMA"))
        self.assertEqual(len(rejected["issues"]), 3)
        self.assertIsNone(self.cli.ok("learning_state", args)["path"])

    def test_local_material_limits_and_confirmed_recovery(self):
        args = {"session_id": self.sid}
        materials = self.root / "materials"
        materials.mkdir()
        (materials / "练习.txt").write_text("练习材料", encoding="utf-8")
        scan = self.cli.ok("source_dig", {**args, "root": str(materials), "keywords": ["练习"], "max_files": 1})
        self.assertEqual((scan["hits"], scan["scanned"]), (1, 1))
        self.assertTrue(scan["scan_limit_reached"])
        with tempfile.TemporaryDirectory() as other:
            err, data = self.cli.call("source_dig", {**args, "root": other, "keywords": ["练习"]})
            self.assertEqual((err, data["code"]), (True, "E_SCHEMA"))
        snapshot = self.cli.ok("backup_io", {"action": "snapshot"})["snapshot"]
        after = self.cli.ok("session_open", {"raw_goal": "测试恢复期间保留的数据"})["session_id"]
        err, denied = self.cli.call("backup_io", {"action": "restore", "snapshot": snapshot})
        self.assertEqual((err, denied["code"]), (True, "E_CONFLICT"))
        err, denied = self.cli.call("backup_io", {"action": "restore", "snapshot": snapshot, "confirm": True})
        self.assertEqual((err, denied["code"]), (True, "E_CONFLICT"))
        restored = restore_locally(self.root, snapshot)
        err, missing = self.cli.call("learning_state", {"session_id": after})
        self.assertEqual((err, missing["code"]), (True, "E_NOTFOUND"))
        restore_locally(self.root, restored["recovery_snapshot"])
        self.assertEqual(self.cli.ok("learning_state", {"session_id": after})["session_id"], after)


    def test_republishing_preserves_unchanged_lesson_and_recall_without_charging_twice(self):
        self.prepare()
        args = {"session_id": self.sid}
        draft = spreadsheet_plan(self.sid)
        lesson = learning_lesson("支出表")
        lesson.update(terms=["金额列"], new_terms=["金额列"], cards=[
            {"term": "金额列", "oneline": "集中登记每笔费用的数值", "contrast": "与日期信息分开"}
        ])
        draft["bands"][0]["skills"][0]["teaching"] = lesson
        before = self.cli.ok("plan_launch", draft)
        node = {**args, "node_code": "n01"}
        self.cli.ok("lesson_get", {**node, "completed": True, "elapsed_s": 60})
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
            completed_at = (date.today() - timedelta(days=1)).isoformat() + "T12:00:00"
            db.execute("UPDATE eval SET created_at=? WHERE session_id=? AND kind='lesson_completed'",
                       (completed_at, self.sid))
        self.assertEqual(self.cli.ok("day_start", args)["term_reviews"][0]["cards"][0]["review_number"], 1)
        self.cli.ok("lesson_get", {**node, "review_terms": ["金额列"]})
        draft.update(base_version=before["version"], sessions_per_week=2)
        second = self.cli.ok("plan_launch", draft)
        self.assertEqual(second["version"], 2)
        read = self.cli.ok("lesson_get", {**node, "completed": True})
        self.assertEqual((read["completed"], read["budget_charge_s"]), (True, 0))
        self.assertEqual(self.cli.ok("day_start", args)["term_reviews"], [])
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db:
            rows = db.execute("SELECT body, created_at FROM eval WHERE session_id=? AND kind='lesson_completed'",
                              (self.sid,)).fetchall()
        self.assertEqual([(json.loads(body)["budget_charge_s"], created) for body, created in rows],
                         [(60, completed_at), (0, completed_at)])
        draft["base_version"] = second["version"]
        lesson["explanation"] += "新版讲解补充了金额的录入规则。"
        self.cli.ok("plan_launch", draft)
        self.assertFalse(self.cli.ok("lesson_get", node)["completed"])

    def test_checkpoint_remediation_follows_criterion_to_prior_stage(self):
        self.prepare()
        args = {"session_id": self.sid}
        draft = spreadsheet_plan(self.sid)
        draft["bands"][0]["skills"][0]["teaching"] = learning_lesson("记一笔支出")
        draft["bands"][1]["checkpoint"]["criterion_alignment"] = {
            "c1": {"nodes": ["n01"], "terms": ["金额列"]},
        }
        first = self.cli.ok("plan_launch", draft)["first_session"]["tasks"][0]["id"]
        self.cli.ok("finish", {"task_id": first, "result": "ok",
                               "judge_reason": "独立逐行核对了笔数和每行金额"})

        def practice(code, prompt):
            task = self.cli.ok("task_add", {**args, "node_code": code, "prompt": prompt})
            self.cli.ok("finish", {"task_id": task["task_id"], "result": "ok",
                                   "judge_reason": "重新录入并逐项核对了每笔金额与类别"})
            return task["task_id"]

        evidence_task = practice("n01", "把早餐和车费逐笔登记")
        practice("n02", "找出未分类的三笔开支")
        practice("n02", "复核重复的交易记录")
        evidence = "检查工作表中的逐行金额和每类费用，已保留核对记录"
        results = [{"id": "c%d" % index, "status": "pass", "evidence": evidence} for index in (1, 2, 3)]
        self.cli.ok("checkpoint_record", {**args, "band_code": "B1", "submission": evidence, "results": results})
        practice("n03", "对照合计核对餐费的总数")
        practice("n03", "把两类开支分别做成汇总表")
        document = self.root / "practice.txt"
        document.write_text("两笔开支分别录入两个金额。", encoding="utf-8")
        artifact = self.cli.ok("attach_artifact", {**args, "task_id": evidence_task, "path": str(document),
                                                    "name": "早期练习原件"})["artifact_id"]
        results[0].update(status="fail", evidence="单独核对发现有一笔金额放错列", artifact_id=artifact)
        self.assertEqual(self.cli.ok("checkpoint_record",
                         {**args, "band_code": "B2", "submission": evidence, "results": results})["status"], "fail")
        scope = self.cli.ok("learning_state", args)["practice"]
        self.assertEqual((scope["ready_nodes"], scope["remedial_nodes"]), (["n01"], ["n01"]))
        gate = self.cli.ok("band_gate", args)
        self.assertEqual(gate["checkpoint"]["remedial_nodes"], ["n01"])
        practice("n01", "专练金额列与备注列的区分")

    def test_mcp_negotiates_version_and_returns_equivalent_structured_results(self):
        for version in ("2025-06-18", "2025-11-25"):
            self.close_client()
            self.cli = Client(self.root)
            info = self.cli.rpc("initialize", {"protocolVersion": version})["result"]
            self.assertEqual(info["protocolVersion"], version)
            self.assertEqual(info["serverInfo"]["version"], SERVER_VERSION)
        for name, args in [("learning_state", {"session_id": self.sid}), ("day_start", {"minutes": 4})]:
            result = self.cli.rpc("tools/call", {"name": name, "arguments": args})["result"]
            self.assertEqual(result["structuredContent"], json.loads(result["content"][0]["text"]))


    def test_removed_node_pending_answer_does_not_block_current_course(self):
        self.prepare()
        args = {"session_id": self.sid}
        draft = spreadsheet_plan(self.sid)
        first = self.cli.ok("plan_launch", draft)["first_session"]["tasks"][0]["id"]
        second = self.cli.ok("task_add", {**args, "node_code": "n01", "prompt": "录入两条新的收支明细"})["task_id"]
        for task in (first, second):
            self.cli.ok("finish", {"task_id": task, "result": "ok", "judge_reason": "逐行核对项目和交易金额均正确"})
        obsolete = self.cli.ok("task_add", {**args, "node_code": "n02", "prompt": "找到重复明细并标记"})["task_id"]
        self.cli.ok("finish", {"task_id": obsolete, "result": "ok", "answer": "检查后发现两个重复项目"})
        draft["base_version"] = 1
        draft["bands"] = draft["bands"][:1]
        draft["bands"][0]["skills"] = draft["bands"][0]["skills"][:1]
        self.cli.ok("plan_launch", draft)
        current = self.cli.ok("learning_state", args)
        self.assertEqual(current["pending_judgments"], [])
        self.assertEqual(self.cli.ok("day_start", args)["next_step"],
                         {"tool": "band_gate", "arguments": args})
        resolved = self.cli.ok("judge_answer", {**args, "task_id": obsolete, "verdict": "ok",
                                                 "reason": "核对草稿已标记两个重复项目"})
        self.assertEqual(resolved["judge"], "ok")


    def test_answer_key_and_mastery_progress_use_distinct_timed_evidence(self):
        self.prepare()
        args = {"session_id": self.sid}
        draft = spreadsheet_plan(self.sid)
        draft["bands"] = draft["bands"][:1]
        draft["bands"][0]["skills"] = draft["bands"][0]["skills"][:1]
        tasks = [*draft["first_exercises"], {**draft["first_exercises"][0], "prompt": "把 8 元与 3 元相加。"}]
        for task, expected, family in zip(tasks, ("22", "11"), ("合计", "核对总额")):
            task.update(verification={"type": "numeric", "expected": expected, "tolerance": 0.01}, minutes=3,
                        problem_family=family, transfer_context="家庭支出")
        draft["first_exercises"] = tasks
        launched = self.cli.ok("plan_launch", draft)
        first, second = launched["first_session"]["tasks"]
        self.assertNotIn("verification", first)
        self.assertEqual(first["verification_type"], "numeric")
        missing = self.cli.ok("finish", {"task_id": first["id"], "result": "ok"})
        self.assertEqual((missing["result"], missing["assurance"], missing["attempt_id"]),
                         ("undecidable", "pending", None))
        for task, answer in ((first, "22.005"), (second, "11")):
            outcome = self.cli.ok("finish", {"task_id": task["id"], "result": "fail", "answer": answer})
            self.assertEqual((outcome["result"], outcome["assurance"]), ("ok", "deterministic"))
        self.assertEqual(outcome["mastery"]["status"], "independent")
        err, denied = self.cli.call("judge_answer", {**args, "task_id": first["id"], "verdict": "fail",
                                                    "reason": "换一种证据口径重新判题"})
        self.assertEqual((err, denied["code"]), (True, "E_CONFLICT"))
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
            earlier = (date.today() - timedelta(days=2)).isoformat() + "T08:00:00"
            db.execute("UPDATE attempt SET created_at=? WHERE session_id=?", (earlier, self.sid))
        for role, answer, status in (("practice", "15", "delayed"), ("transfer", "18", "transfer")):
            with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
                db.execute("UPDATE review SET due_at=? WHERE session_id=?", (earlier, self.sid))
            task = self.cli.ok("task_add", {**args, "node_code": "n01", "kind": "review", "practice_role": role,
                                           "prompt": "另一种支出情境，合计应填多少？题号 " + answer,
                                           "problem_family": "合计",
                                           "transfer_context": "交通票价" if role == "transfer" else "家庭支出",
                                           "transfer_criterion": "从不同票价项目识别需计入总额的各笔开支",
                                           "verification": {"type": "numeric", "expected": answer}})
            outcome = self.cli.ok("finish", {"task_id": task["task_id"], "result": "ok", "answer": answer})
            if role == "transfer":
                self.assertEqual(outcome["mastery"]["status"], "delayed")
                task = self.cli.ok("task_add", {**args, "node_code": "n01", "kind": "review",
                                               "practice_role": "transfer", "problem_family": "合计",
                                               "prompt": "列出团队出游中公交与接驳车的费用和合计。",
                                               "transfer_context": "团队出游",
                                               "transfer_criterion": "逐项记录公交与接驳开支并计算总额"})
                self.cli.ok("finish", {"task_id": task["task_id"], "result": "ok",
                                       "answer": "分项目列出公交8元、接驳10元，两笔独立记录，合计18元。"})
                self.cli.ok("judge_answer", {**args, "task_id": task["task_id"], "verdict": "ok",
                                                      "reason": "核对了公交和接驳两项开支以及计算过程。"})
                outcome = {"mastery": self.cli.ok("learning_state", args)["mastery"]["n01"]}
            self.assertEqual(outcome["mastery"]["status"], status)
        self.assertEqual(outcome["mastery"]["assurance"], ["deterministic", "model_review"])

    def test_verified_source_quote_is_tied_to_scanned_local_document(self):
        args = {"session_id": self.sid}
        materials = self.root / "materials"
        materials.mkdir()
        (materials / "source.txt").write_text("演示说明：每一行只记录一笔交易。", encoding="utf-8")
        dig = self.cli.ok("source_dig", {**args, "root": str(materials), "keywords": ["演示说明"]})
        entry = {"locator": "第 1 行", "path": "source.txt", "quote": "每一行只记录一笔交易"}
        req = {**args, "dig_id": dig["dig_id"], "question": "交易登记练习", "sources": [entry]}
        self.cli.ok("research_log", req)
        row = self.cli.ok("research_list", args)["items"][0]
        from hashlib import sha256
        self.assertEqual(row["sources"][0]["source_assurance"], "matched_local_quote")
        self.assertEqual(row["sources"][0]["source_sha256"],
                         sha256((materials / "source.txt").read_bytes()).hexdigest())
        self.assertIn("source_verified_at", row["sources"][0])
        req["sources"] = [{**entry, "quote": "每一行记录十笔交易"}]
        err, result = self.cli.call("research_log", req)
        self.assertEqual((err, result["code"]), (True, "E_SCHEMA"))


    def test_protocol_waits_for_initialized_notification_and_keeps_connection_usable(self):
        self.close_client()
        self.cli = Client(self.root)
        proc = self.cli.proc

        def raw(method, request_id):
            message = {"jsonrpc": "2.0", "id": request_id, "method": method}
            proc.stdin.write(json.dumps(message) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())

        self.assertEqual(raw("tools/list", 10)["error"]["code"], -32002)
        self.assertIn("result", raw("initialize", 11))
        self.assertEqual(raw("tools/list", 12)["error"]["code"], -32002)
        self.cli.notify("notifications/initialized")
        self.assertEqual(len(raw("tools/list", 13)["result"]["tools"]), 42)
        self.assertIn("result", raw("ping", 14))


    def test_human_grade_revision_reopens_only_affected_checkpoint(self):
        from store import Store
        self.prepare()
        args = {"session_id": self.sid}
        draft = spreadsheet_plan(self.sid)
        draft["bands"] = draft["bands"][:1]
        band = draft["bands"][0]
        band["skills"] = band["skills"][:1]
        band["checkpoint"]["criteria"] = ["逐笔核对费用金额"]
        draft["first_exercises"][0]["verification"] = {"type": "numeric", "expected": "12"}
        first = self.cli.ok("plan_launch", draft)["first_session"]["tasks"][0]["id"]
        failed = self.cli.ok("finish", {"task_id": first, "answer": "1.1e1"})
        self.assertEqual((failed["result"], failed["mastery"]["assessment_outcome"]), ("fail", "needs_practice"))
        with closing(Store(self.root)) as st, st.operation():
            fixed = st.judge_answer(first, "ok", "按题面重算，两项费用的和应是十一",
                                    human=True, corrected_key={"type": "numeric", "expected": "11"})
            revision = st.judgment_history(self.sid)[0]
            self.assertEqual((revision["previous"]["assurance"], revision["previous"]["result"]),
                             ("deterministic", "fail"))
            self.assertEqual(revision["previous_key"]["expected"], "12")
            self.assertEqual(revision["corrected_key"]["expected"], "11")
        self.assertEqual(fixed["assurance"], "human_review")
        visible = self.cli.ok("evidence_read", {**args, "kinds": ["judgment_history"]})["items"][0]["payload"][0]
        self.assertNotIn("corrected_key", visible)
        repeated = self.cli.ok("task_add", {**args, "node_code": "n01", "prompt": draft["first_exercises"][0]["prompt"] + "？"})
        self.cli.ok("finish", {"task_id": repeated["task_id"], "result": "ok", "answer": "演示答题",
                               "judge_reason": "检查答案金额和行数无误"})
        state = self.cli.ok("learning_state", args)
        self.assertEqual(state["mastery"]["n01"]["independent_tasks"], 1)
        self.assertFalse(state["practice"]["checkpoint_ready"])
        distinct = self.cli.ok("task_add", {**args, "node_code": "n01", "prompt": "另外整理地铁和午餐的两项开支"})
        self.cli.ok("finish", {"task_id": distinct["task_id"], "result": "ok", "answer": "地铁四元，午餐二十五元",
                               "judge_reason": "检查参考记录和学习者提供的两项费用一致"})
        checkpoint = {**args, "band_code": "B1", "submission": "已提交两行原始账单和费用表",
                      "results": [{"id": "c1", "status": "pass", "evidence": "两笔花费逐项核对并保留了费用行"}]}
        approved = self.cli.ok("checkpoint_record", checkpoint)
        self.assertIn(failed["attempt_id"], approved["practice_evidence"]["n01"])
        self.cli.ok("week_report", args)
        self.cli.ok("band_gate", args)
        first_graduation = self.cli.ok("graduation", args)
        self.assertEqual(first_graduation["stage"], "G")
        self.assertEqual(first_graduation["graduation_validity"]["status"], "valid")
        with closing(Store(self.root)) as st, st.operation():
            invalid = st.judge_answer(distinct["task_id"], "fail", "确认迁移作答漏了单独登记交通支出这一步", human=True)
        self.assertEqual(invalid["checkpoint_reviews"], ["B1"])
        gate = self.cli.ok("band_gate", args)
        review = gate["checkpoint_results"]["B1"]
        self.assertEqual((review["status"], review["original_status"], review["eval_id"]),
                         ("needs_review", "pass", approved["eval_id"]))
        self.assertEqual(self.cli.call("graduation", args)[1]["code"], "E_CONFLICT")
        reopened = self.cli.ok("learning_state", args)
        self.assertEqual(reopened["next_action"], "day_start")
        self.assertEqual(reopened["graduation_validity"]["status"], "needs_review")
        self.assertEqual(self.cli.call("checkpoint_record", checkpoint)[1]["code"], "E_CONFLICT")
        for prompt in ("重新把午餐和方便面费用分行登记", "用另一份购物记录写出两笔单独账目"):
            extra = self.cli.ok("task_add", {**args, "node_code": "n01", "prompt": prompt})
            self.cli.ok("finish", {"task_id": extra["task_id"], "result": "ok",
                                   "judge_reason": "每项费用在不同记录行，金额已经核对正确"})
        self.assertNotEqual(self.cli.ok("checkpoint_record", checkpoint)["eval_id"], approved["eval_id"])
        current = self.cli.ok("learning_state", args)
        self.assertEqual(current["graduation_validity"]["status"], "needs_confirmation")
        terminal = current["goal"]["terminal"]
        self.cli.ok("goal_confirm", {**args, "terminal": terminal, "constraints": {"required_mastery": "delayed"}})
        self.assertEqual(self.cli.call("graduation", args)[1]["code"], "E_CONFLICT")
        self.assertEqual(self.cli.ok("graduation", {**args, "preview": True})["mastery_gaps"]["n01"]["required"],
                         "delayed")
        planned = self.cli.ok("day_start", args)["practice"]["mastery_practice"]["n01"]
        self.assertEqual((planned["purpose"], planned["available"]), ("delayed", False))
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
            db.execute("UPDATE attempt SET created_at=? WHERE session_id=?",
                       ((date.today() - timedelta(days=2)).isoformat() + "T07:00:00", self.sid))
        next_task = self.cli.ok("day_start", args)["next_task"]
        self.assertEqual((next_task["node_code"], next_task["assessment_purpose"]), ("n01", "delayed"))
        self.cli.ok("goal_confirm", {**args, "terminal": terminal, "constraints": {"required_mastery": None}})
        final = self.cli.ok("graduation", args)
        self.assertEqual(final["graduation_validity"]["status"], "valid")
        self.assertEqual(len(final["graduation_history"]), 2)
        self.assertEqual(len(self.cli.ok("graduation", args)["graduation_history"]), 2)

    def test_transfer_requires_a_documented_new_context(self):
        from problem_identity import changed_context, check_problem_context, same_problem
        from errors import ToolError
        from answer_verification import check_answer
        self.assertTrue(same_problem("8 + 3 = ?", "８＋３＝？"))
        self.assertFalse(same_problem("8 + 3 = ?", "8 + 4 = ?"))
        with self.assertRaises(ToolError):
            check_problem_context("transfer", "文字题", "")
        source = {"problem_family": "合计", "transfer_context": "家用预算"}
        self.assertFalse(changed_context(source, [source]))
        self.assertTrue(changed_context({**source, "transfer_context": "公交票价"}, [source]))
        self.assertEqual(check_answer({"type": "exact", "expected": "totalCost", "case_sensitive": True}, "totalcost")[0], "fail")
        self.assertEqual(check_answer({"type": "numeric", "expected": "0.005"}, "5e-3")[0], "ok")


    def test_grade_changes_are_trailed_and_practiced_node_scope_is_stable(self):
        self.prepare()
        args = {"session_id": self.sid}
        draft = spreadsheet_plan(self.sid)
        first = self.cli.ok("plan_launch", draft)["first_session"]["tasks"][0]["id"]
        self.cli.ok("finish", {"task_id": first, "answer": "每笔支出使用一行"})
        for version in ("ok", "partial"):
            self.cli.ok("judge_answer", {**args, "task_id": first, "verdict": version,
                                         "reason": "逐次记录评分的详细依据"})
        history = self.cli.ok("evidence_read", {**args, "kinds": ["judgment_history"]})["items"][0]["payload"]
        self.assertEqual((history[0]["previous"]["result"], history[0]["current"]["result"]), ("ok", "partial"))
        self.assertEqual(len(history), 2)
        options = {"task_id": first, "limit": 1, "since": date.today().isoformat()}
        query = {**args, "kinds": ["judgment_history"], "judgment_history": options}
        page = self.cli.ok("evidence_read", query)["items"][0]
        options["before"] = page["next_before"]
        previous = self.cli.ok("evidence_read", query)["items"][0]
        self.assertEqual(len(page["payload"]), 1)
        self.assertEqual(previous["payload"][0]["current"]["result"], "ok")
        self.assertIsNone(previous["next_before"])
        updated = deepcopy(draft)
        updated["base_version"] = 1
        updated["bands"][0]["skills"][0]["practice"] = "改学费用图表设计"
        error, result = self.cli.call("plan_launch", updated)
        self.assertEqual((error, result["code"]), (True, "E_CONFLICT"))
        state = self.cli.ok("learning_state", args)
        self.assertEqual(state["mastery"]["n01"]["assessment_outcome"], "needs_practice")

    def test_exam_sources_can_require_attributed_quotes(self):
        from assessment_policy import assessment_sources
        from errors import ToolError
        profile = {"units": ["A"], "language": "en", "format": "written",
                   "require_source_quotes": True}
        scope = {"kind": "scope", "locator": "https://example.org/syllabus",
                 "observed": "Unit A is in the scope", "units": ["A"]}
        sample = {"kind": "question_style", "locator": "https://example.org/sample",
                  "observed": "Example of written answers", "language": "en", "format": "written"}
        with self.assertRaises(ToolError) as bad:
            assessment_sources(profile, [{"sources": [scope, sample]}], {})
        self.assertEqual(bad.exception.code, "E_NORESEARCH")
        sources = [{**item, "quote": item["observed"], "source_assurance": "reported_quote"}
                   for item in (scope, sample)]
        self.assertIn("question_style", assessment_sources(profile, [{"sources": sources}], {}))


    def test_question_identity_matches_independent_audit_examples(self):
        from problem_identity import QuestionSet, compare_questions, same_problem
        self.assertTrue(same_problem("8+3=?", "请计算8+3的结果"))
        self.assertTrue(same_problem("Read the text and explain the claim.", "read the text and explain the claim."))
        self.assertFalse(same_problem("请根据上面的实验数据和已知条件，判断这个物体所受到的合力方向是向左还是向右。",
                                      "请根据上面的实验数据和已知条件，判断这个物体所受到的合力方向是向上还是向右。"))
        self.assertFalse(same_problem("Write a value for " + chr(96) + "totalCost" + chr(96),
                                      "Write a value for " + chr(96) + "totalcost" + chr(96)))
        left = "请认真阅读上面的实验数据和已知条件，根据题面所述的信息说明这个实验证据如何支持给出的结论。"
        right = left.replace("认真", "仔细")
        self.assertEqual(compare_questions(left, right), "review")
        questions = QuestionSet()
        self.assertEqual(questions.add(left), "distinct")
        self.assertEqual(questions.add(right), "review")
        for value in range(100):
            questions.add("%d+3=?" % value)
        self.assertEqual(len(questions.recent), 8)
        self.assertEqual(questions.add(right), "review")
        self.assertEqual(questions.add(left), "duplicate")


    def test_graduation_validity_tracks_goal_and_assessment_changes(self):
        self.prepare()
        args = {"session_id": self.sid}
        draft = spreadsheet_plan(self.sid)
        draft["bands"] = draft["bands"][:1]
        draft["bands"][0]["skills"] = draft["bands"][0]["skills"][:1]
        root = self.cli.ok("plan_launch", draft)["first_session"]["tasks"][0]["id"]
        extra = self.cli.ok("task_add", {**args, "node_code": "n01", "prompt": "把午饭和交通费分别登记"})["task_id"]
        for task in (root, extra):
            self.cli.ok("finish", {"task_id": task, "result": "ok",
                                   "judge_reason": "独立核对两笔应登记的金额和分类"})
        checkpoint = {**args, "band_code": "B1", "submission": "已提交一份可读取的逐笔费用登记",
                      "results": [{"id": "c%d" % index, "status": "pass", "evidence": "已经逐笔核对原有记录和金额列"}
                                  for index in (1, 2, 3)]}
        self.cli.ok("checkpoint_record", checkpoint)
        self.cli.ok("week_report", args)
        self.cli.ok("band_gate", args)
        before = self.cli.ok("graduation", args)
        self.assertEqual(before["graduation_validity"]["status"], "valid")
        goal = self.cli.ok("learning_state", args)["goal"]["terminal"]
        self.cli.ok("goal_confirm", {**args, "terminal": "比较三个不同月份的支出结构"})
        for extra in ({}, {"summary_only": True}):
            state = self.cli.ok("learning_state", {**args, **extra})
            self.assertEqual(state["graduation_validity"]["status"], "needs_review")
            self.assertTrue(state["graduation_validity"]["plan_issues"]["goal_changed"])
            self.assertEqual(state["graduation_validity"]["last_confirmation"]["eval_id"],
                             before["graduation_history"][0]["eval_id"])
        preview = self.cli.ok("graduation", {**args, "preview": True})
        self.assertEqual(preview["graduation_validity"]["status"], "needs_review")
        self.assertEqual(self.cli.call("graduation", args)[1]["code"], "E_CONFLICT")
        profile = {"units": ["A"], "language": "en", "format": "written"}
        self.cli.ok("goal_confirm", {**args, "terminal": goal, "constraints": {"assessment_profile": profile}})
        state = self.cli.ok("learning_state", args)
        self.assertEqual(state["next_action"], "plan_launch")
        self.assertTrue(state["graduation_validity"]["plan_issues"]["assessment_changed"])
        self.cli.ok("goal_confirm", {**args, "terminal": goal, "constraints": {"assessment_profile": None}})
        self.assertEqual(self.cli.ok("learning_state", args)["graduation_validity"]["status"], "valid")
        with closing(sqlite3.connect(self.root / "data" / "study.db")) as db, db:
            db.execute("UPDATE review SET due_at=? WHERE session_id=?", ("2000-01-01T00:00:00", self.sid))
        retest = self.cli.ok("task_add", {**args, "node_code": "n01", "kind": "review",
                                          "prompt": "核对一个新样本的两笔旅游支出"})["task_id"]
        self.cli.ok("finish", {"task_id": retest, "result": "ok",
                               "judge_reason": "新样例金额符合记录且每笔各成一行"})
        self.assertEqual(self.cli.ok("learning_state", args)["graduation_validity"]["status"], "needs_confirmation")
        self.assertEqual(len(self.cli.ok("graduation", args)["graduation_history"]), 2)

    def test_assessment_sources_are_rechecked_on_use(self):
        from planning_workflow import _current_assessment_research
        from store import Store
        from hashlib import sha256
        folder = self.root / "materials"
        folder.mkdir()
        file = folder / "exam.txt"
        content = b"Written scope and example."
        file.write_bytes(content)
        source = {"path": file.name, "source_sha256": sha256(content).hexdigest()}
        scans = {"scan": {"id": "scan", "root": str(folder), "matched_paths": [file.name]}}
        research = [{"dig_id": "scan", "sources": [source]}]
        with closing(Store(self.root)) as store:
            self.assertEqual(_current_assessment_research(store, research, scans), research)
            file.write_bytes(b"Revised examination scope.")
            self.assertEqual(_current_assessment_research(store, research, scans)[0]["sources"], [])
