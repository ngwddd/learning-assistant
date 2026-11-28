# -*- coding: utf-8 -*-
"""教练测试：提示阶梯、结算判定、题量估算、过关判据。"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from coach import Coach  # noqa: E402
from store import Store  # noqa: E402


class VerifyAnswerTest(unittest.TestCase):
    """验算：没有答案只能算自评，交了答案才谈得上判卷。"""

    def setUp(self):
        import tempfile
        self.st = Store(tempfile.mkdtemp())
        self.co = Coach(self.st)
        self.sid = self.st.session_open("验算", "测试")["session_id"]
        self.st.set_stage(self.sid, "D")

    def tearDown(self):
        self.st.close()

    def _task(self, n=1):
        self.co.__dict__.setdefault("_i", 0)
        self.co._i += 1
        return self.st.task_add(self.sid, "n01", "题 %d" % self.co._i, "new", "答案",
                                hints=["a", "b", "c"])["task_id"]

    def test_finish_without_answer_is_self_report(self):
        tid = self._task()
        r = self.co.finish(tid, "ok", 30)
        self.assertEqual(r["evidence"], "self-report")
        self.assertIn("judge_answer", r["next"])

    def test_finish_with_answer_is_pending_judge(self):
        tid = self._task()
        r = self.co.finish(tid, "ok", 30, answer="y = 2x - e")
        self.assertEqual(r["evidence"], "pending-judge")
        self.assertFalse(self.st.unjudged(self.sid) == [])

    def test_judge_requires_answer(self):
        tid = self._task()
        self.co.finish(tid, "ok", 30)
        with self.assertRaises(ValueError):
            self.st.judge_answer(tid, "ok", "看着像对的")

    def test_judge_records_verdict(self):
        tid = self._task()
        self.co.finish(tid, "ok", 30, answer="y = 2x - e")
        res = self.st.judge_answer(tid, "partial", "切点算错，斜率对")
        self.assertEqual(res["judge"], "partial")
        self.assertEqual(self.st.unjudged(self.sid), [])


class CoachTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sp-coach-"))
        self.st = Store(self.tmp)
        self.sid = self.st.session_open("教练测试", "把基础题做到 85%")["session_id"]
        self.st.map_upsert(self.sid, [
            {"code": "n01", "name": "认清题型", "desc": "翻译题干", "weight": 1,
             "hours": 2, "requires": [], "evidence_type": "recall", "band": "B1"},
        ], [])
        self.co = Coach(self.st)

    def tearDown(self):
        self.st.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    _seq = 0

    def _task(self, hints=("h1", "h2", "h3")):
        type(self)._seq += 1
        prompt = "判断该用哪个知识点（%d）" % type(self)._seq
        return self.st.task_add(self.sid, "n01", prompt, "new",
                                "看给的是根还是系数", hints=list(hints))["task_id"]

    def test_hint_goes_one_level_at_a_time(self):
        tid = self._task()
        self.assertEqual(self.co.hint(tid)["level"], 1)
        self.assertEqual(self.co.hint(tid)["level"], 2)
        self.assertEqual(self.co.hint(tid)["level"], 3)
        self.assertTrue(self.co.hint(tid)["exhausted"])

    def test_hint_level_survives_new_coach(self):
        tid = self._task()
        self.co.hint(tid)
        fresh = Coach(self.st)
        self.assertEqual(fresh.hint(tid)["level"], 2)

    def test_verdict_depends_on_hint_level(self):
        t1 = self._task()
        self.assertEqual(self.co.finish(t1, "ok", 120)["verdict"], "本题过了")
        t2 = self._task()
        self.co.hint(t2)
        self.co.hint(t2)
        self.assertIn("没真会", self.co.finish(t2, "ok", 200)["verdict"])
        t3 = self._task()
        self.assertIn("没过", self.co.finish(t3, "fail", 200)["verdict"])

    def test_undecidable_is_neither_pass_nor_fail(self):
        """证据不足：既不算过也不算没过 —— 围棋与食品安全两个领域都要求这个第三值。"""
        tid = self._task()
        r = self.co.finish(tid, "undecidable", 30, note="录像丢了")
        self.assertIn("证据不足", r["verdict"])
        self.assertNotIn("没过", r["verdict"])
        self.assertIn("补齐证据", r["next"])

    def test_partial_and_fail_say_different_things(self):
        """三种结果必须给人话上的区别 —— 三个人格测试都指出过这条。"""
        t1 = self._task()
        t2 = self._task()
        partial = self.co.finish(t1, "partial", 100)
        fail = self.co.finish(t2, "fail", 100)
        self.assertNotEqual(partial["verdict"], fail["verdict"])
        self.assertIn("部分达标", partial["verdict"])
        self.assertIn("explain", fail["next"])
        self.assertIn("explain", partial["next"])

    def test_tool_internal_failure_has_distinct_code(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest.mock import Mock, patch
        from server import TOOL_MAP, call_tool

        fake = Mock(side_effect=KeyError("an internal field"))
        diagnostic = StringIO()
        with patch.dict(TOOL_MAP["learning_state"], fn=fake), redirect_stderr(diagnostic):
            failure, payload = call_tool(self.st, "learning_state", {})
        self.assertTrue(failure)
        self.assertEqual(payload["code"], "E_INTERNAL")
        self.assertNotIn("an internal field", payload["message"])
        self.assertIn("KeyError", diagnostic.getvalue())

    def test_quota_uses_history(self):
        for _ in range(3):
            tid = self._task()
            self.co.finish(tid, "ok", 180)          # 每题 3 分钟
        per = self.co._per_task_minutes(self.sid)
        self.assertLess(per, 7)
        day = self.co.today(self.sid, 30)
        self.assertGreaterEqual(day["quota"], 6)

    def test_node_is_not_passed_after_one_clean_attempt(self):
        tid = self._task()
        self.co.finish(tid, "ok", 100)
        self.assertEqual(self.co.passed_nodes(self.sid), [])

    def test_wrap_up_states_facts(self):
        tid = self._task()
        self.co.hint(tid)
        self.co.hint(tid)
        self.co.finish(tid, "ok", 300)
        card = self.co.wrap_up(self.sid)["card"]
        text = " ".join(f["value"] if isinstance(f["value"], str) else " ".join(f["value"])
                        for f in card["fields"])
        self.assertIn("提示", text)
        self.assertNotIn("-（", text)


if __name__ == "__main__":
    unittest.main()
