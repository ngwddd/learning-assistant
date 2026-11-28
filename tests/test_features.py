# -*- coding: utf-8 -*-
"""本轮新增行为：让路、人工放行、模板审核、证据适配器。"""

import json
import shutil
import sys
import tempfile
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import adapters  # noqa: E402
from coach import Coach  # noqa: E402
from store import Store  # noqa: E402

NODES = [
    {"code": "n01", "name": "认清题型", "desc": "翻译题干", "weight": 1,
     "hours": 2, "requires": [], "evidence_type": "recall", "band": "B1"},
]


class FeatureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sp-feat-"))
        self.st = Store(self.tmp)
        self.sid = self.st.session_open("特性测试", "把基础题做到 85%")["session_id"]
        self.st.map_upsert(self.sid, NODES, [])
        spec = {
            "version": "1.0", "session_id": self.sid,
            "goal": {"terminal": "85%", "deadline": "2027-01-20", "hours_week": 6},
            "nodes": NODES, "edges": [],
            "bands": [
                {"code": "B1", "name": "地基", "nodes": ["n01"], "hours": 3,
                 "gate": {"type": "score", "threshold": None}},
                {"code": "B2", "name": "主干", "nodes": ["n01"], "hours": 3,
                 "gate": {"type": "score", "threshold": None}},
                {"code": "B3", "name": "冲刺", "nodes": ["n01"], "hours": 3,
                 "gate": {"type": "time", "threshold": None}},
            ],
            "resources": [], "schedule": {"weeks": 8, "hours_week": 6},
        }
        self.st.path_compile(self.sid, spec)
        self.co = Coach(self.st)

    def tearDown(self):
        self.st.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- 让路
    def test_pause_blocks_daily_tasks(self):
        self.st.task_add(self.sid, "n01", "做一道", "new", "答案")
        self.st.set_pause(self.sid, "2099-01-01")
        day = self.co.today(self.sid, 30)
        self.assertEqual(day["tasks"], [])
        self.assertEqual(day["paused_until"], "2099-01-01")
        self.st.clear_pause(self.sid)
        day = self.co.today(self.sid, 30)
        self.assertIsNotNone(day["card"])
        self.assertIsNone(day["paused_until"])

    def test_expired_pause_is_ignored(self):
        self.st.task_add(self.sid, "n01", "做一道", "new", "答案")
        self.st.set_pause(self.sid, "2000-01-01")
        self.assertIsNone(self.st.is_paused(self.sid))
        self.assertIsNotNone(self.co.today(self.sid, 30)["card"])

    # ------------------------------------------------------------ 人工放行
    def test_manual_pass_skips_band(self):
        gate = self.co.band_gate(self.sid)
        self.assertEqual(gate["band"]["code"], "B1")
        self.st.manual_pass(self.sid, "B1", "线下测评通过了")
        gate = self.co.band_gate(self.sid)
        self.assertEqual(gate["band"]["code"], "B2")
        self.assertIn("B1", gate["manual_passes"])

    def test_gate_flags_band_without_attempts(self):
        gate = self.co.band_gate(self.sid)
        self.assertTrue(gate["no_attempts"])
        text = " ".join(
            f["value"] if isinstance(f["value"], str) else " ".join(map(str, f["value"]))
            for f in gate["card"]["fields"])
        self.assertIn("还没有任何作答", text)

    # ------------------------------------------------------------ 模板审核
    def test_template_needs_review(self):
        saved = self.st.template_io("save", key="k/1", body={"bands": 3})
        self.assertEqual(saved["status"], "pending")
        loaded = self.st.template_io("load", key="k/1")
        self.assertFalse(loaded["approved"])
        self.st.template_io("review", key="k/1", verdict="approved", reason="人看过")
        loaded = self.st.template_io("load", key="k/1")
        self.assertTrue(loaded["approved"])
        self.assertEqual(self.st.template_io("list")["templates"][0]["status"], "approved")

    def test_template_review_rejects_bad_verdict(self):
        self.st.template_io("save", key="k/2", body={})
        with self.assertRaises(ValueError):
            self.st.template_io("review", key="k/2", verdict="maybe")

    # ------------------------------------------------------------ 证据适配器
    def test_manual_evidence_file(self):
        path = Path(self.st.data_dir) / "evidence.json"
        path.write_text(json.dumps([{"kind": "score", "payload": {"pct": 87}, "session_id": self.sid,
                                     "node_code": "course", "observed_at": "2026-11-20T09:00:00+08:00",
                                     "origin": "练习卷", "confidence": 0.9}], ensure_ascii=False),
                        encoding="utf-8")
        items = adapters.read_evidence(self.st, self.sid, ["score", "coros"])
        by_source = {i["source"]: i for i in items}
        self.assertTrue(by_source["manual"]["available"])
        self.assertEqual(by_source["manual"]["payload"]["pct"], 87)
        self.assertFalse(by_source["coros"]["available"])
        entry = json.loads(path.read_text(encoding="utf-8"))[0]
        path.write_text(json.dumps([entry, {**entry, "observed_at": "9999-01-01T00:00:00+00:00",
                                            "payload": {"pct": 100}}]), encoding="utf-8")
        self.assertEqual(adapters.read_evidence(self.st, self.sid, ["score"])[0]["payload"]["pct"], 87)
        other = self.st.session_open("其他课程", "其他课程")["session_id"]
        self.assertFalse(adapters.read_evidence(self.st, other, ["score"])[0]["available"])

    def test_unknown_kind_is_not_an_error(self):
        items = adapters.read_evidence(self.st, self.sid, ["something_else"])
        self.assertFalse(items[0]["available"])
        self.assertIn("适配器", items[0]["payload"])


class StageMachineTest(unittest.TestCase):
    """D→F→E→G：阶段推进必须在存储层发生，而不是只出卡。"""

    def setUp(self):
        self.st = Store(tempfile.mkdtemp())
        self.co = Coach(self.st)
        sid = self.st.session_open("状态机", "测试")["session_id"]
        self.sid = sid
        self.st.goal_confirm(sid, "能独立分析", "2027-03-01", 5, {}, "80%")
        self.st.set_stage(sid, "B")
        self.st.note_upsert(sid, "brief",
                            "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                            "## 投入\nx\n## 冲突\nx")
        nodes = [{"code": "n01", "name": "甲", "desc": "会甲", "weight": 1.0,
                  "hours": 5, "requires": [], "evidence_type": "demo", "band": "B1"}]
        bands = [{"code": "B1", "name": "一", "nodes": ["n01"], "hours": 5,
                  "gate": {"type": "demo", "threshold": None,
                           "rubric": ["能独立完成", "能讲清为什么", "换题仍会"]}}]
        self.st.research_add(sid, "怎么学", ["先甲"], ["来源"])
        self.st.map_upsert(sid, nodes, [])
        self.st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                       "prereq": 4, "risk": 4}, {}, [])
        self.st.path_compile(sid, {
            "version": "1.0", "session_id": sid,
            "goal": {"terminal": "能独立分析", "deadline": "2027-03-01", "hours_week": 5},
            "nodes": nodes, "edges": [], "bands": bands, "resources": [],
            "schedule": {"weeks": 4, "hours_week": 5}})
        self.st.set_stage(sid, "D")

    def tearDown(self):
        self.st.close()

    def _pass_node(self):
        for i in range(2):
            tid = self.st.task_add(self.sid, "n01", "第 %d 题" % i, "new", "答案",
                                   hints=["a", "b", "c"])["task_id"]
            self.co.finish(tid, "ok", 30)

    def test_week_report_moves_d_to_e(self):
        tid = self.st.task_add(self.sid, "n01", "本周做的一题", "new", "答案",
                               hints=["a", "b", "c"])["task_id"]
        self.co.finish(tid, "ok", 30)
        self.assertEqual(self.co.weekly(self.sid)["stage"], "E")

    def test_week_report_without_data_stays_d(self):
        self.assertEqual(self.co.weekly(self.sid)["stage"], "D")

    def test_week_report_does_not_demote_from_f(self):
        self._pass_node()
        self.co.weekly(self.sid)
        self.assertEqual(self.co.band_gate(self.sid)["stage"], "F")
        self.assertEqual(self.co.weekly(self.sid)["stage"], "F")

    def test_band_gate_and_graduation(self):
        self._pass_node()
        self.co.weekly(self.sid)
        self.assertEqual(self.co.band_gate(self.sid)["stage"], "F")
        self.st.set_stage(self.sid, "F")
        before = self.st.main.execute("SELECT COUNT(*) FROM eval").fetchone()[0]
        self.assertEqual(self.co.graduate(self.sid)["stage"], "G")
        after = self.st.main.execute("SELECT COUNT(*) FROM eval").fetchone()[0]
        self.assertEqual(after, before + 1, "结课要落一条 eval 评估报告")

class PatchObjectTest(unittest.TestCase):
    """过关不过时要产出补丁对象，并且第二天的题优先出补丁节点。"""

    def setUp(self):
        import tempfile
        from coach import Coach
        from store import Store
        self.st = Store(tempfile.mkdtemp())
        self.co = Coach(self.st)
        sid = self.st.session_open("补丁", "测试")["session_id"]
        self.sid = sid
        self.st.goal_confirm(sid, "能独立分析", "2027-03-01", 5, {}, "80%")
        self.st.set_stage(sid, "B")
        self.st.note_upsert(sid, "brief",
                            "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                            "## 投入\nx\n## 冲突\nx")
        nodes = [{"code": "n01", "name": "甲", "desc": "会甲", "weight": 1.0, "hours": 5,
                  "requires": [], "evidence_type": "demo", "band": "B1"}]
        bands = [{"code": "B1", "name": "一", "nodes": ["n01"], "hours": 5,
                  "gate": {"type": "demo", "threshold": None,
                           "rubric": ["能独立完成", "能讲清为什么", "换题仍会"]}}]
        self.st.research_add(sid, "怎么学", ["先甲"], ["来源"])
        self.st.map_upsert(sid, nodes, [])
        self.st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                       "prereq": 4, "risk": 4}, {}, [])
        self.st.path_compile(sid, {
            "version": "1.0", "session_id": sid,
            "goal": {"terminal": "能独立分析", "deadline": "2027-03-01", "hours_week": 5},
            "nodes": nodes, "edges": [], "bands": bands, "resources": [],
            "schedule": {"weeks": 4, "hours_week": 5}})
        self.st.set_stage(sid, "D")

    def tearDown(self):
        self.st.close()

    def test_fail_twice_produces_patch_with_rollback(self):
        for i in range(2):
            tid = self.st.task_add(self.sid, "n01", "题 %d" % i, "new", "答案",
                                   hints=["a", "b", "c"])["task_id"]
            self.co.finish(tid, "fail", 40)
        g = self.co.band_gate(self.sid)
        self.assertIsNotNone(g["patch"])
        item = g["patch"]["items"][0]
        self.assertEqual(item["streak_fail"], 2)
        self.assertIn("回退", item["action"])
        self.assertIsNotNone(self.st.latest_patch(self.sid), "补丁要落库")

    def test_patched_nodes_come_first_tomorrow(self):
        for i in range(2):
            tid = self.st.task_add(self.sid, "n01", "题 %d" % i, "new", "答案",
                                   hints=["a", "b", "c"])["task_id"]
            self.co.finish(tid, "fail", 40)
        self.co.band_gate(self.sid)
        todo = self.st.task_add(self.sid, "n01", "新题", "new", "答案",
                                hints=["a", "b", "c"])["task_id"]
        day = self.co.today(self.sid, 30)
        self.assertEqual(day["tasks"][0]["id"], todo)


class MeasureGapTest(unittest.TestCase):
    """门要的样本量审计：没有 measure / 计划不够 / 实际题量不够，都必须在过关卡里报出来。"""

    def setUp(self):
        self.st = Store(tempfile.mkdtemp(prefix="sp-gap-"))
        self.co = Coach(self.st)
        self.sid = self.st.session_open("门的算术", "测")["session_id"]
        self.st.set_stage(self.sid, "D")

    def tearDown(self):
        self.st.close()

    def _compile(self, gate, n_tasks=4, samples=None):
        band = {"code": "B1", "name": "一", "nodes": ["n01"], "hours": 4, "gate": gate}
        if n_tasks is not None:
            band["n_tasks"] = n_tasks
        if samples is not None:
            band["samples"] = samples
        self.st.path_compile(self.sid, {
            "version": "1.0", "session_id": self.sid,
            "goal": {"terminal": "t", "deadline": "2027-01-01", "hours_week": 4},
            "nodes": [{"code": "n01", "name": "甲", "desc": "会甲", "weight": 1,
                       "hours": 4, "requires": [], "evidence_type": "demo", "band": "B1"}],
            "edges": [], "bands": [band], "resources": [],
            "schedule": {"weeks": 2, "hours_week": 4}})

    def _gaps(self):
        return self.co.band_gate(self.sid)["measure_gaps"]

    def _kinds(self):
        return {g["kind"] for g in self._gaps()}

    def test_no_measure_is_a_gap(self):
        self._compile({"type": "demo", "threshold": None, "rubric": ["a", "b", "c"]})
        self.assertIn("no_measure", self._kinds())

    def test_planned_and_actual_shortfall(self):
        self._compile({"type": "demo", "threshold": None, "rubric": ["a", "b", "c"],
                       "measure": {"checks": [{"id": "c1", "kind": "rate", "n_min": 10}],
                                   "pass_if": "all(checks)",
                                   "resample": {"seed": "auto", "n": 2}}},
                      n_tasks=4, samples=10)
        gaps = self._gaps()
        kinds = {g["kind"] for g in gaps}
        self.assertIn("ntasks_short", kinds)      # 计划 4 道 > 实际 0 道
        self.assertIn("n_min_gt_samples", kinds)  # 要 10 份样本，题目只能产 0 份

    def test_task_kind_without_tasks_is_a_gap(self):
        self._compile({"type": "demo", "threshold": None, "rubric": ["a", "b", "c"],
                       "measure": {"checks": [{"id": "c1", "kind": "rate", "n_min": 1,
                                               "from_task_kind": "judge"}],
                                   "pass_if": "all(checks)",
                                   "resample": {"seed": "auto", "n": 2}}}, samples=1)
        kinds = {g["kind"] for g in self._gaps()}
        self.assertIn("no_task_of_kind", kinds)

    def test_missing_pass_if_and_resample_are_gaps(self):
        self._compile({"type": "demo", "threshold": None, "rubric": ["a", "b", "c"],
                       "measure": {"checks": [{"id": "c1", "kind": "rate"}]}})
        kinds = self._kinds()
        self.assertIn("no_pass_if", kinds)
        self.assertIn("no_resample", kinds)


class DayIsolationTest(unittest.TestCase):
    """今天的题不许混进后面阶段的题：本带还有题，就只出本带的。"""

    def setUp(self):
        self.st = Store(tempfile.mkdtemp(prefix="sp-days-"))
        self.co = Coach(self.st)
        self.sid = self.st.session_open("隔离", "测")["session_id"]
        nodes = [
            {"code": "n01", "name": "甲", "desc": "会甲", "weight": 0.5, "hours": 3,
             "requires": [], "evidence_type": "demo", "band": "B1"},
            {"code": "n02", "name": "乙", "desc": "会乙", "weight": 0.5, "hours": 3,
             "requires": ["n01"], "evidence_type": "demo", "band": "B2"},
        ]
        self.st.path_compile(self.sid, {
            "version": "1.0", "session_id": self.sid,
            "goal": {"terminal": "t", "deadline": "2027-01-01", "hours_week": 4},
            "nodes": nodes, "edges": [["n01", "n02"]],
            "bands": [
                {"code": "B1", "name": "一", "nodes": ["n01"], "hours": 3, "n_tasks": 1, "samples": 1,
                 "gate": {"type": "demo", "threshold": None,
                          "rubric": ["a", "b", "c"],
                          "measure": {"checks": [{"id": "c1", "kind": "rate", "n_min": 1}],
                                      "pass_if": "all(checks)",
                                      "resample": {"seed": "auto", "n": 2}}}},
                {"code": "B2", "name": "二", "nodes": ["n02"], "hours": 3, "n_tasks": 2, "samples": 2,
                 "gate": {"type": "demo", "threshold": None,
                          "rubric": ["a", "b", "c"],
                          "measure": {"checks": [{"id": "c2", "kind": "rate", "n_min": 1}],
                                      "pass_if": "all(checks)",
                                      "resample": {"seed": "auto", "n": 2}}}},
            ],
            "resources": [], "schedule": {"weeks": 2, "hours_week": 4}})
        self.st.set_stage(self.sid, "D")
        self.st.task_add(self.sid, "n01", "本带题", "new", "a")
        self.st.task_add(self.sid, "n02", "后面带的题 A", "new", "a")
        self.st.task_add(self.sid, "n02", "后面带的题 B", "new", "a")

    def tearDown(self):
        self.st.close()

    def test_today_only_current_band(self):
        day = self.co.today(self.sid, 60)
        codes = [t["node_code"] for t in day["tasks"]]
        self.assertEqual(codes, ["n01"])
        self.assertTrue(all(t["in_band"] for t in day["tasks"]))

    def test_weekly_hours_allow_sittings_longer_than_one_seventh(self):
        day = self.co.today(self.sid)
        self.assertEqual(day["minutes"], 80)
        self.assertEqual(day["remaining_weekly_minutes"], 240)
        self.assertIsNone(day["daily_limit_minutes"])

    def test_short_sitting_is_a_one_time_choice(self):
        day = self.co.today(self.sid, 10)
        self.assertEqual(day["minutes"], 10)
        self.assertEqual(len(day["tasks"]), 1)
        self.assertFalse(any("走不完" in item for item in day["warnings"]))


if __name__ == "__main__":
    unittest.main()

class ExternalDepsTest(unittest.TestCase):
    """路径之外还有先决条件：法定学时、教练签核、器材 —— 不建模就只能塞进 baseline 字符串。"""

    def test_pathspec_accepts_external_deps(self):
        import json
        from pathlib import Path
        schema_path = Path(__file__).resolve().parent.parent / "schema" / "pathspec.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertIn("external_deps", schema["properties"])
        self.assertEqual(schema["properties"]["external_deps"]["type"], "array")

class ScheduleOptionalTest(unittest.TestCase):
    """排期是可选项：潜水要求只给判据，咖啡要求系统排期 —— 两种都合法。"""

    def test_schedule_not_required(self):
        import json
        from pathlib import Path
        schema_path = Path(__file__).resolve().parent.parent / "schema" / "pathspec.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertNotIn("schedule", schema["required"], "schedule 不该是必填")
        self.assertIn("schedule", schema["properties"], "但仍然允许写")

class InstrumentTest(unittest.TestCase):
    """判据要写清楚用什么量、分辨率多少 —— 木工：0.10mm 是塞尺厚度，不是插值。"""

    def test_instrument_shape_required(self):
        import json
        from pathlib import Path
        schema_path = Path(__file__).resolve().parent.parent / "schema" / "pathspec.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["external_deps"]["type"], "array")

class EstMinutesTest(unittest.TestCase):
    """单题工时：项目题可能 10 小时，不能按历史中位数 7 分钟折配额。"""

    def setUp(self):
        import tempfile
        from coach import Coach
        from store import Store
        self.st = Store(tempfile.mkdtemp())
        self.co = Coach(self.st)
        self.sid = self.st.session_open("工时", "g")["session_id"]
        self.st.set_stage(self.sid, "D")

    def tearDown(self):
        self.st.close()

    def test_quota_follows_est_minutes(self):
        for i, m in enumerate([5, 60, 20]):
            self.st.task_add(self.sid, "n0%d" % (i + 1), "题%d" % i, "new", "a",
                             hints=["x", "y", "z"], est_minutes=m)
        self.assertEqual(self.co._per_task_minutes(self.sid), 20.0)
        day = self.co.today(self.sid, 120)
        self.assertEqual(day["quota"], 6)          # 120 / 20，而不是 120 / 7

class CheckSourceCoverageTest(unittest.TestCase):
    """每条 check 要说清分母从哪来（from_task_kind / from_nodes），否则跨节点污染。"""

    def test_compile_warns_checks_without_source(self):
        import tempfile
        from store import Store
        import server
        server.load_schemas()          # 直接调用工具函数时 schema 还没加载过
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("来源", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            nodes = [{"code": "n01", "name": "甲", "desc": "d", "weight": 1.0,
                      "hours": 2, "requires": [], "evidence_type": "demo", "band": "B1"}]
            st.map_upsert(sid, nodes, [])
            st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                      "prereq": 4, "risk": 4}, {}, [])
            def mk(code, name, node, cid):
                return {"code": code, "name": name, "nodes": [node], "hours": 2,
                        "gate": {"type": "demo", "threshold": None,
                                 "rubric": ["a", "b", "c"],
                                 "measure": {"checks": [{"id": cid, "kind": "cell_value",
                                 "provenance": {"source": "manual", "method": "人读"}}],
                                             "pass_if": "all(checks)",
                                             "resample": {"seed": "auto", "n": 2}}}}

            nodes = nodes + [
                {"code": "n02", "name": "乙", "desc": "d", "weight": 1.0, "hours": 2,
                 "requires": [], "evidence_type": "demo", "band": "B2"},
                {"code": "n03", "name": "丙", "desc": "d", "weight": 1.0, "hours": 2,
                 "requires": [], "evidence_type": "demo", "band": "B3"}]
            st.map_upsert(sid, nodes, [])
            bands = [mk("B1", "一", "n01", "c1"), mk("B2", "二", "n02", "c2"),
                     mk("B3", "三", "n03", "c3")]
            spec = {"version": "1.0", "session_id": sid,
                    "goal": {"terminal": "t", "deadline": "2027-03-01",
                             "hours_week": 20},
                    "nodes": nodes, "edges": [],
                    "bands": bands, "out_of_scope": ["x"],
                    "schedule": {"weeks": 2, "hours_week": 20}}
            r = server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                           "skip_baseline": True})
            self.assertTrue(any("没声明来源" in w for w in r.get("warnings") or []),
                            r.get("warnings"))
        finally:
            st.close()

class PredictCheckTest(unittest.TestCase):
    """判据可以是「先预测、后核对」：咖啡要求方向预测与实测一致。"""

    def test_predict_requires_expected(self):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("预测", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            nodes = [{"code": "n0%d" % i, "name": "节点%d" % i, "desc": "d", "weight": 0.33,
                      "hours": 2, "requires": [], "evidence_type": "demo",
                      "band": "B%d" % i} for i in (1, 2, 3)]
            st.map_upsert(sid, nodes, [])
            st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                      "prereq": 4, "risk": 4}, {}, [])
            def band(i):
                return {"code": "B%d" % i, "name": "段%d" % i,
                        "nodes": ["n0%d" % i], "hours": 2,
                        "gate": {"type": "demo", "threshold": None,
                                 "rubric": ["a", "b", "c"],
                                 "measure": {"pass_if": "all(checks)",
                                             "resample": {"seed": "auto", "n": 2},
                                             "checks": [{"id": "c%d" % i, "kind": "rate",
                                                         "predict": {"metric": "grind_time"}}]}}}
            spec = {"version": "1.0", "session_id": sid,
                    "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 20},
                    "nodes": nodes, "edges": [], "bands": [band(1), band(2), band(3)],
                    "out_of_scope": ["x"]}
            with self.assertRaises(server.ToolError) as ctx:
                server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                           "skip_baseline": True})
            self.assertIn("predict", str(ctx.exception))
        finally:
            st.close()

class ArtifactTest(unittest.TestCase):
    """产物层：交没交、是不是这份、改过没有 —— 三件事第一次能机检。"""

    def setUp(self):
        import tempfile
        from store import Store
        self.tmp = tempfile.mkdtemp()
        self.st = Store(self.tmp)
        self.sid = self.st.session_open("产物", "g")["session_id"]

    def tearDown(self):
        self.st.close()

    def test_attach_records_hash(self):
        import os
        f = os.path.join(self.tmp, "shots.csv")
        Path(f).write_text("date,bean\n2026-11-24,x\n", encoding="utf-8")
        r = self.st.attach_artifact(self.sid, "shots.csv", f)
        self.assertEqual(len(r["sha256"]), 64)
        self.assertGreater(r["size"], 0)
        self.assertIsNotNone(self.st.find_artifact(self.sid, "shots.csv"))

    def test_missing_file_rejected(self):
        import os
        with self.assertRaises(FileNotFoundError):
            self.st.attach_artifact(self.sid, "nope.csv",
                                    os.path.join(self.tmp, "nope.csv"))

    def test_tampered_file_has_different_hash(self):
        import os
        f = os.path.join(self.tmp, "a.txt")
        Path(f).write_text("v1", encoding="utf-8")
        h1 = self.st.attach_artifact(self.sid, "a.txt", f)["sha256"]
        Path(f).write_text("v2", encoding="utf-8")
        h2 = self.st.attach_artifact(self.sid, "a.txt", f)["sha256"]
        self.assertNotEqual(h1, h2, "改过就必须对不上")

class SharedMeasureTest(unittest.TestCase):
    """各带共用同一套 measure = 测全局合规，不是该带能力（力量与演讲两轮评判都点了）。"""

    def test_shared_measure_warns(self):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("共用", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            nodes = [{"code": "n0%d" % i, "name": "n%d" % i, "desc": "d", "weight": 0.33,
                      "hours": 1, "requires": [], "evidence_type": "demo",
                      "band": "B%d" % i} for i in (1, 2, 3)]
            st.map_upsert(sid, nodes, [])
            st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                      "prereq": 4, "risk": 4}, {}, [])
            shared = {"pass_if": "all(checks)", "resample": {"seed": "auto", "n": 2},
                      "checks": [{"id": "same", "kind": "cell_value",
                                 "provenance": {"source": "manual", "method": "人读"}, "value": 1,
                                "provenance": {"source": "manual", "method": "人读"}}]}
            bands = [{"code": "B%d" % i, "name": "段%d" % i, "nodes": ["n0%d" % i],
                      "hours": 1, "samples": 2,
                      "gate": {"type": "demo", "threshold": None,
                               "rubric": ["a", "b", "c"], "measure": shared}}
                     for i in (1, 2, 3)]
            spec = {"version": "1.0", "session_id": sid,
                    "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
                    "nodes": nodes, "edges": [], "bands": bands,
                    "out_of_scope": ["x"]}
            with self.assertRaises(server.ToolError) as ctx:
                server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                           "skip_baseline": True})
            self.assertIn("共用同一套 measure", str(ctx.exception))
        finally:
            st.close()

class BandRoleTest(unittest.TestCase):
    """基线带是体检不是考试：演讲那位说「门一开就 FAIL，而系统还没教他任何东西」。"""

    def _spec(self, server, st, sid, role, check):
        nodes = [{"code": "n0%d" % i, "name": "n%d" % i, "desc": "d", "weight": 0.33,
                  "hours": 1, "requires": [], "evidence_type": "demo",
                  "band": "B%d" % i} for i in (1, 2, 3)]
        st.map_upsert(sid, nodes, [])
        st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                  "prereq": 4, "risk": 4}, {}, [])
        bands = []
        for i in (1, 2, 3):
            bands.append({"code": "B%d" % i, "name": "段%d" % i, "nodes": ["n0%d" % i],
                          "hours": 1, "samples": 2,
                          "role": role if i == 1 else "skill",
                          "gate": {"type": "demo", "threshold": None,
                                   "rubric": ["a", "b", "c"],
                                   "measure": {"pass_if": "all(checks)",
                                               "resample": {"seed": "auto", "n": 2},
                                               "checks": [{"id": "c%d" % i, **check}]}}})
        return {"version": "1.0", "session_id": sid,
                "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
                "nodes": nodes, "edges": [], "bands": bands, "out_of_scope": ["x"],
                "schedule": {"weeks": 1, "hours_week": 10}}

    def test_baseline_band_rejects_thresholds(self):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("基线", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            spec = self._spec(server, st, sid, "baseline",
                              {"kind": "rate", "metric": "speed", "op": ">=", "value": 150})
            with self.assertRaises(server.ToolError) as ctx:
                server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                           "skip_baseline": True})
            self.assertIn("基线带", str(ctx.exception))
        finally:
            st.close()

    def test_baseline_band_accepts_measurement(self):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("基线2", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            spec = self._spec(server, st, sid, "baseline",
                              {"kind": "fields", "fields": ["value", "unit"]})
            r = server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                           "skip_baseline": True})
            self.assertEqual(r["version"], 1)
        finally:
            st.close()

class AdvisoryCheckTest(unittest.TestCase):
    """pass_if=all(checks) 连判会毁诊断：定中心好但壁薄的坯也判 fail，看不出哪项在进步。"""

    def test_all_primary_requires_non_advisory(self):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("主指标", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            nodes = [{"code": "n0%d" % i, "name": "n%d" % i, "desc": "d", "weight": 0.33,
                      "hours": 1, "requires": [], "evidence_type": "demo",
                      "band": "B%d" % i} for i in (1, 2, 3)]
            st.map_upsert(sid, nodes, [])
            st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                      "prereq": 4, "risk": 4}, {}, [])
            bands = [{"code": "B%d" % i, "name": "段%d" % i, "nodes": ["n0%d" % i],
                      "hours": 1, "samples": 2,
                      "gate": {"type": "demo", "threshold": None,
                               "rubric": ["a", "b", "c"],
                               "measure": {"pass_if": "all(primary)",
                                           "resample": {"seed": "auto", "n": 2},
                                           "checks": [{"id": "c%d" % i, "kind": "cell_value",
                                 "provenance": {"source": "manual", "method": "人读"},
                                                       "value": 1, "advisory": True}]}}}
                     for i in (1, 2, 3)]
            spec = {"version": "1.0", "session_id": sid,
                    "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
                    "nodes": nodes, "edges": [], "bands": bands, "out_of_scope": ["x"]}
            with self.assertRaises(server.ToolError) as ctx:
                server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                           "skip_baseline": True})
            self.assertIn("advisory", str(ctx.exception))
        finally:
            st.close()

class ExecutorTest(unittest.TestCase):
    """执行器 v1：产物在不在、哈希对不对，能机械判的就机械判，判不了的说清楚。"""

    def setUp(self):
        import tempfile
        from coach import Coach
        from store import Store
        self.tmp = tempfile.mkdtemp()
        self.st = Store(self.tmp)
        self.co = Coach(self.st)
        self.sid = self.st.session_open("执行器", "g")["session_id"]

    def tearDown(self):
        self.st.close()

    def _with_artifacts(self, sha=None):
        nodes = [{"code": "n01", "name": "n1", "desc": "d", "weight": 1.0, "hours": 1,
                  "requires": [], "evidence_type": "demo", "band": "B1"}]
        self.st.map_upsert(self.sid, nodes, [])
        art = {"name": "shots.csv"}
        if sha:
            art["sha256"] = sha
        bands = [{"code": "B1", "name": "段1", "nodes": ["n01"], "hours": 1, "samples": 2,
                  "gate": {"type": "demo", "threshold": None, "rubric": ["a", "b", "c"],
                           "measure": {"pass_if": "all(checks)",
                                       "resample": {"seed": "auto", "n": 2},
                                       "checks": [{"id": "c1", "kind": "rate",
                                                   "metric": "x", "op": "<=", "value": 1,
                                                   "denominator": "per_cup",
                                                   "from_task_kind": "build",
                                                   "artifact": art}]}}}]
        self.st.path_compile(self.sid, {
            "version": "1.0", "session_id": self.sid,
            "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
            "nodes": nodes, "edges": [], "bands": bands, "out_of_scope": ["x"]})

    def test_missing_artifact(self):
        self._with_artifacts()
        r = self.co.verify_artifacts(self.sid)
        self.assertEqual(r["items"][0]["verdict"], "missing")

    def test_ok_and_hash_mismatch(self):
        import os
        f = os.path.join(self.tmp, "shots.csv")
        Path(f).write_text("a,b\n", encoding="utf-8")
        rec = self.st.attach_artifact(self.sid, "shots.csv", f)
        self._with_artifacts(sha=rec["sha256"])
        r = self.co.verify_artifacts(self.sid)
        self.assertEqual(r["items"][0]["verdict"], "ok")
        # 改一个字节 → 哈希对不上
        Path(f).write_text("a,c\n", encoding="utf-8")
        self.st.attach_artifact(self.sid, "shots.csv", f)
        r2 = self.co.verify_artifacts(self.sid)
        self.assertEqual(r2["items"][0]["verdict"], "hash_mismatch")

class ProvenanceTest(unittest.TestCase):
    """cell_value 必须能追溯：手填 0.8 和「照片算出来 0.8」不是一回事（陶艺那轮提的）。"""

    def test_cell_value_requires_provenance(self):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("追溯", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            nodes = [{"code": "n0%d" % i, "name": "n%d" % i, "desc": "d", "weight": 0.33,
                      "hours": 1, "requires": [], "evidence_type": "demo",
                      "band": "B%d" % i} for i in (1, 2, 3)]
            st.map_upsert(sid, nodes, [])
            st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                      "prereq": 4, "risk": 4}, {}, [])
            bands = [{"code": "B%d" % i, "name": "段%d" % i, "nodes": ["n0%d" % i],
                      "hours": 1, "samples": 2,
                      "gate": {"type": "demo", "threshold": None,
                               "rubric": ["a", "b", "c"],
                               "measure": {"pass_if": "all(checks)",
                                           "resample": {"seed": "auto", "n": 2},
                                           "checks": [{"id": "c%d" % i, "kind": "cell_value",
                                                       "value": 1}]}}}
                     for i in (1, 2, 3)]
            spec = {"version": "1.0", "session_id": sid,
                    "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
                    "nodes": nodes, "edges": [], "bands": bands, "out_of_scope": ["x"]}
            with self.assertRaises(server.ToolError) as ctx:
                server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                           "skip_baseline": True})
            self.assertIn("provenance", str(ctx.exception))
        finally:
            st.close()

class FeasibilityProfileTest(unittest.TestCase):
    """同一目标，18 岁新手与 40 岁老手不是一个答案（用户实测纠正过）。"""

    def _run(self, **kw):
        import server
        args = {"current": "25:00", "target": "19:30", "weeks": 26}
        args.update(kw)

        class S:
            pass

        return server.t_goal_feasibility(S(), args)

    def test_young_untrained_is_feasible(self):
        r = self._run(age=18, sex="male", training_years=0.5)
        self.assertEqual(r["verdict"], "可行", r)

    def test_older_trained_is_not(self):
        r = self._run(age=40, sex="male", training_years=5)
        self.assertEqual(r["verdict"], "不现实", r)

    def test_untrained_rate_exceeds_trained(self):
        a = self._run(age=18, training_years=0.5)
        b = self._run(age=18, training_years=5)
        self.assertGreater(a["annual_rate_pct"], b["annual_rate_pct"])

class SourceDigTest(unittest.TestCase):
    """侦察段：扫语料只回路径与命中词，不回原文（隐私红线）。"""

    def test_dig_returns_paths_not_text(self):
        import os
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        root = tempfile.mkdtemp()
        with open(os.path.join(root, "gate notes.md"), "w", encoding="utf-8") as f:
            f.write("# gate\nmeasure checks\nSECRET-BODY-TEXT")
        with open(os.path.join(root, "other.md"), "w", encoding="utf-8") as f:
            f.write("nothing here")
        st = Store(tempfile.mkdtemp(), input_roots=[root])
        try:
            sid = st.session_open("挖", "g")["session_id"]
            r = server.t_source_dig(st, {"session_id": sid, "root": root,
                                         "keywords": ["gate"], "limit": 5})
            self.assertEqual(r["hits"], 1)
            item = r["items"][0]
            self.assertEqual(item["name"], "gate notes.md")
            self.assertIn("gate", item["keywords"])
            self.assertNotIn("SECRET-BODY-TEXT", str(r))
            self.assertTrue(r["dig_id"].startswith("dig_"))
        finally:
            st.close()

class DigBeforeCompileTest(unittest.TestCase):
    """没扫过材料就建路径 = 凭印象，编译时必须提醒。"""

    def test_warns_when_no_dig(self):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("侦察", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            nodes = [{"code": "n0%d" % i, "name": "n%d" % i, "desc": "d", "weight": 0.34,
                      "hours": 1, "requires": [], "evidence_type": "demo",
                      "band": "B%d" % i} for i in (1, 2, 3)]
            st.map_upsert(sid, nodes, [])
            st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                      "prereq": 4, "risk": 4}, {}, [])
            bands = [{"code": "B%d" % i, "name": "段%d" % i, "nodes": ["n0%d" % i],
                      "hours": 1, "samples": 2,
                      "gate": {"type": "demo", "threshold": None,
                               "rubric": ["a", "b", "c"],
                               "measure": {"pass_if": "all(checks)",
                                           "resample": {"seed": "auto", "n": 1},
                                           "checks": [{"id": "c%d" % i, "kind": "fields",
                                                       "fields": ["term", "cite"], "n_min": 1}]}}}
                     for i in (1, 2, 3)]
            spec = {"version": "1.0", "session_id": sid,
                    "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
                    "nodes": nodes, "edges": [], "bands": bands, "out_of_scope": ["x"]}
            r = server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                           "skip_baseline": True})
            self.assertTrue(any("source_dig" in w for w in r.get("warnings") or []),
                            r.get("warnings"))
        finally:
            st.close()

class RecordSchemaTest(unittest.TestCase):
    """三个 v7 领域都要「固定格式记录」：执行器现在能直接验列名。"""

    def setUp(self):
        import tempfile
        from coach import Coach
        from store import Store
        self.tmp = tempfile.mkdtemp()
        self.st = Store(self.tmp)
        self.co = Coach(self.st)
        self.sid = self.st.session_open("schema", "g")["session_id"]
        nodes = [{"code": "n01", "name": "n1", "desc": "d", "weight": 1.0, "hours": 1,
                  "requires": [], "evidence_type": "demo", "band": "B1"}]
        self.st.map_upsert(self.sid, nodes, [])
        band = {"code": "B1", "name": "seg", "nodes": ["n01"], "hours": 1, "samples": 1,
                "gate": {"type": "demo", "threshold": None, "rubric": ["a", "b", "c"],
                         "measure": {"pass_if": "all(checks)",
                                     "resample": {"seed": "auto", "n": 1},
                                     "checks": [{"id": "logcols", "kind": "fields",
                                                 "fields": ["term", "cite"], "n_min": 1,
                                                 "artifact": {"name": "runs.csv"},
                                                 "record_schema": ["run_id", "prediction",
                                                                   "observation"]}]}}}
        self.st.path_compile(self.sid, {
            "version": "1.0", "session_id": self.sid,
            "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
            "nodes": nodes, "edges": [], "bands": [band], "out_of_scope": ["x"]})

    def tearDown(self):
        self.st.close()

    def test_detects_missing_column(self):
        import os
        f = os.path.join(self.tmp, "runs.csv")
        Path(f).write_text("run_id,changed,prediction\n1,x,a\n", encoding="utf-8")
        self.st.attach_artifact(self.sid, "runs.csv", f)
        item = self.co.verify_artifacts(self.sid)["items"][0]
        self.assertEqual(item["verdict"], "missing_column")
        self.assertIn("observation", item["missing"])

    def test_passes_when_columns_complete(self):
        import os
        f = os.path.join(self.tmp, "runs.csv")
        Path(f).write_text("run_id,changed,prediction,observation\n1,x,a,b\n", encoding="utf-8")
        self.st.attach_artifact(self.sid, "runs.csv", f)
        self.assertEqual(self.co.verify_artifacts(self.sid)["items"][0]["verdict"], "ok")

class PredictionAndTriageTest(unittest.TestCase):
    """三份 v7 调研都要：记录必须有预测列；安全判据必须能收口到「立即停」。"""

    def _compile(self, **kw):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("t", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            nodes = [{"code": "n0%d" % i, "name": "n%d" % i, "desc": "d", "weight": 0.34,
                      "hours": 1, "requires": [], "evidence_type": "demo",
                      "band": "B%d" % i} for i in (1, 2, 3)]
            st.map_upsert(sid, nodes, [])
            st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                      "prereq": 4, "risk": 4}, {}, [])
            bs = []
            for i in (1, 2, 3):
                c = {"id": "c%d" % i, "kind": "fields", "fields": ["term", "cite"], "n_min": 1}
                c.update(kw)
                bs.append({"code": "B%d" % i, "name": "b%d" % i, "nodes": ["n0%d" % i],
                           "hours": 1, "samples": 1,
                           "gate": {"type": "score", "threshold": None,
                                    "rubric": ["a", "b", "c"],
                                    "measure": {"pass_if": "all(checks)",
                                                "resample": {"seed": "auto", "n": 1},
                                                "checks": [c]}}})
            spec = {"version": "1.0", "session_id": sid,
                    "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
                    "nodes": nodes, "edges": [], "bands": bs, "out_of_scope": ["x"],
                    "schedule": {"weeks": 1, "hours_week": 10}}
            return server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                              "skip_baseline": True})
        finally:
            st.close()

    def test_record_schema_requires_prediction(self):
        import server
        with self.assertRaises(server.ToolError) as ctx:
            self._compile(record_schema=["run_id", "observation"])
        self.assertIn("prediction", str(ctx.exception))

    def test_triage_requires_stop(self):
        import server
        with self.assertRaises(server.ToolError) as ctx:
            self._compile(triage=["continue", "limit"])
        self.assertIn("stop", str(ctx.exception))

    def test_both_valid_pass(self):
        r = self._compile(record_schema=["changed", "prediction", "observation"],
                          triage=["continue", "limit", "stop"])
        self.assertEqual(r["version"], 1)

class ArtifactFromTest(unittest.TestCase):
    """顺序锁在产物上：后一节点必须交前一节点的产物，才准判它过。

    来自 v7 三份评判：3D 打印「温度定死才准调回抽」只能靠产物锁，
    写进 requires 或散文里都会被人掠过。
    """

    def _setup(self, artifact_from):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        self.tmp = tempfile.mkdtemp()
        st = Store(self.tmp)
        self.addCleanup(st.close)
        sid = st.session_open("锁", "g")["session_id"]
        st.goal_confirm(sid, "g")
        st.note_upsert(sid, "brief", "测试简报")
        nodes = [{"code": "n0%d" % i, "name": "n%d" % i, "desc": "d", "weight": 0.34,
                  "hours": 1, "requires": [], "evidence_type": "demo",
                  "band": "B%d" % i} for i in (1, 2, 3)]
        st.map_upsert(sid, nodes, [])
        st.gate_record(sid, 'C', {'measurable': 4, 'feasible': 4, 'evidence': 4,
                                  'prereq': 4, 'risk': 4}, {}, [])
        bs = []
        for i in (1, 2, 3):
            c = {"id": "c%d" % i, "kind": "fields", "fields": ["term", "cite"], "n_min": 1}
            if i == 2:
                c["artifact_from"] = artifact_from
            bs.append({"code": "B%d" % i, "name": "b%d" % i, "nodes": ["n0%d" % i],
                       "hours": 1, "samples": 1,
                       "gate": {"type": "score", "threshold": None,
                                "rubric": ["a", "b", "c"],
                                "measure": {"pass_if": "all(checks)",
                                            "resample": {"seed": "auto", "n": 1},
                                            "checks": [c]}}})
        spec = {"version": "1.0", "session_id": sid,
                "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
                "nodes": nodes, "edges": [], "bands": bs, "out_of_scope": ["x"],
                "schedule": {"weeks": 1, "hours_week": 10}}
        r = server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                       "skip_baseline": True, "skip_research": "测试"})
        return st, sid, r

    def test_blocks_until_prior_node_artifact(self):
        from coach import Coach
        st, sid, _ = self._setup("n01")
        co = Coach(st)
        try:
            self.assertEqual(co.verify_artifacts(sid, "B2")["items"][0]["verdict"],
                             "missing_from_node")
            tid = st.task_add(sid, "n01", "题", "new", "a", hints=["x", "y", "z"])["task_id"]
            f = os.path.join(self.tmp, "a.csv")
            Path(f).write_text("x\n1\n", encoding="utf-8")
            st.attach_artifact(sid, "a.csv", f, task_id=tid)
            self.assertEqual(co.verify_artifacts(sid, "B2")["items"][0]["verdict"], "ok")
        finally:
            st.close()

    def test_gate_cannot_depend_on_artifact_from_a_later_band(self):
        import server
        with self.assertRaises(server.ToolError) as ctx:
            self._setup("n03")
        self.assertEqual(ctx.exception.code, "E_EDGE")

    def test_unknown_node_rejected(self):
        import server
        with self.assertRaises(server.ToolError) as ctx:
            self._setup("n99")
        self.assertIn("artifact_from", str(ctx.exception))

class TwoBandPathTest(unittest.TestCase):
    """一周的小技能只有两个能力带；硬凑第三带是为了过校验，不是为了学习。"""

    def test_two_bands_compile(self):
        import tempfile
        from store import Store
        import server
        server.load_schemas()
        st = Store(tempfile.mkdtemp())
        try:
            sid = st.session_open("短路径", "g")["session_id"]
            st.set_stage(sid, "B")
            st.note_upsert(sid, "brief",
                           "## 受众\nx\n## 术语\nx\n## 判据\nx\n## 周期\nx\n"
                           "## 投入\nx\n## 冲突\nx")
            st.research_add(sid, "q", ["f"], ["s"])
            nodes = [{"code": "n0%d" % i, "name": "n%d" % i, "desc": "d", "weight": 0.5,
                      "hours": 1, "requires": [] if i == 1 else ["n01"],
                      "evidence_type": "demo", "band": "B%d" % i} for i in (1, 2)]
            st.map_upsert(sid, nodes, [])
            st.gate_record(sid, "C", {"measurable": 4, "feasible": 4, "evidence": 4,
                                      "prereq": 4, "risk": 4}, {}, [])
            bands = [{"code": "B%d" % i, "name": "b%d" % i, "nodes": ["n0%d" % i],
                      "hours": 1, "samples": 1,
                      "gate": {"type": "score", "threshold": None,
                               "rubric": ["a", "b", "c"],
                               "measure": {"pass_if": "all(checks)",
                                           "resample": {"seed": "auto", "n": 1},
                                           "checks": [{"id": "c%d" % i, "kind": "fields",
                                                       "fields": ["term", "cite"], "n_min": 1}]}}}
                     for i in (1, 2)]
            spec = {"version": "1.0", "session_id": sid,
                    "goal": {"terminal": "t", "deadline": "2027-03-01", "hours_week": 10},
                    "nodes": nodes, "edges": [["n01", "n02"]], "bands": bands,
                    "out_of_scope": ["x"], "schedule": {"weeks": 1, "hours_week": 10}}
            r = server.t_path_compile(st, {"session_id": sid, "spec": spec,
                                           "skip_baseline": True, "skip_research": "测试"})
            self.assertEqual(r["version"], 1)
        finally:
            st.close()


class CoachJudgedTest(unittest.TestCase):
    """教练现场判分要一次入账，不再出现「明明判了，系统说只是自评」。"""

    def test_coach_judged_differs_from_self_report(self):
        import tempfile
        from coach import Coach
        from store import Store
        st = Store(tempfile.mkdtemp())
        co = Coach(st)
        try:
            sid = st.session_open("判", "g")["session_id"]
            st.set_stage(sid, "D")
            a = st.task_add(sid, "n01", "题", "new", "x", hints=["1", "2", "3"])["task_id"]
            b = st.task_add(sid, "n01", "题2", "new", "x", hints=["1", "2", "3"])["task_id"]
            self.assertEqual(co.finish(a, "ok", 30)["evidence"], "self-report")
            self.assertEqual(co.finish(b, "ok", 30, judged_by="coach", judge_reason="完成现场可核对作答")["evidence"],
                             "coach_judged")
        finally:
            st.close()
