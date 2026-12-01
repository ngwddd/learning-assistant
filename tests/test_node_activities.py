"""Exercise the same node across browser calls, MCP resumption and stale revisions."""
from tempfile import TemporaryDirectory
from pathlib import Path
from contextlib import closing
from store import Store
from itertools import product
from unittest import TestCase

from tests.test_phase1_http import running
from learning_ai.provider import Generation
from tests.test_phase2 import expect, WebModel
from tests.test_golden_baseline import client


SUBJECTS = (
    ("幂函数求导", "用幂法则求 x² 的导数", "指数移到系数，原指数减一。", "x² 在 x=3 处斜率是多少？", "6",
     "求 x³ 在 x=2 处的导数值。", "12", "numeric"),
    ("磁通量", "计算垂直磁场的平面磁通量", "磁场与面积法向平行时，磁通量等于磁感应强度乘面积。",
     "磁感应强度 2 T，面积 3 平方米，法向平行，磁通量是多少 Wb？", "6",
     "线圈平面平行于匀强磁场，穿过线圈的磁通量是多少 Wb？", "0", "numeric"),
    ("英语量词", "区分可数和不可数名词的比较数量", "可数复数用 fewer，不可数名词用 less。",
     "Choose fewer or less: We have ___ books.", "fewer",
     "Complete with less or fewer: There is ___ water today.", "less", "exact"),
)


class SubjectModel(WebModel):
    def __init__(self, sample):
        super().__init__()
        self.sample = sample

    def generate(self, task, instructions, context, schema, **kwargs):
        result = super().generate(task, instructions, context, schema, **kwargs)
        title, objective, explanation, first, first_key, new, new_key, key_type = self.sample
        if task == "course_plan":
            if self.sample in SUBJECTS:
                from learning_contracts.vocabulary import TEACHING_FOCUS
                expected = ("mathematics", "science", "language")[SUBJECTS.index(self.sample)]
                if TEACHING_FOCUS[expected] not in instructions:
                    raise AssertionError(f"Expected teaching strategy {expected}")
            result.value["bands"] = result.value["bands"][:1]
            band = result.value["bands"][0]
            band.update(name=title, checkpoint={"task": objective, "criteria": [objective]})
            band["skills"][0].update(name=title, practice=objective, teaching={"minutes": 3,
                "explanation": explanation, "example": {"prompt": "说明本节规则如何适用。", "walkthrough": explanation}})
            item = result.value["first_exercises"][0]
            item.update(prompt=first, reference=first_key, expected=first_key, answer_type=key_type)
        elif task == "practice_question":
            value = dict(result.value, prompt=new, reference=new_key, expected=new_key, answer_type=key_type)
            return Generation(value, result.request_id, result.input_tokens, result.output_tokens)
        return result


class NodeActivities(TestCase):
    def test_three_learning_routes(self):
        for route, subject in product(("direct", "recall", "remediation", "assisted"), SUBJECTS):
            with self.subTest(route=route, topic=subject[0]), TemporaryDirectory() as root:
                model = SubjectModel(subject)
                with running(root, model) as call:
                    sid = expect(call, "goals/open", {"raw_goal": subject[1]})["session_id"]
                    scope = {"session_id": sid}
                    expect(call, "goals/confirm", {**scope, "terminal": subject[1], "hours_week": 2})
                    draft = expect(call, "plans/generate", scope)
                    expect(call, "plans/publish", {"draft_id": draft["draft_id"]})
                    args = {**scope, "node_code": "n01"}
                    def act(action, revision=None, **data):
                        body = {"action": action, **data}
                        if revision:
                            body["revision"] = revision
                        return expect(call, "learning/lesson", {**args, "activity": body})["activity"]

                    start = act("view")
                    if route in ("direct", "assisted"):
                        step = act("try", start["revision"])
                    else:
                        step = act("teach", start["revision"])
                        step = act("recall", step["revision"], answer=subject[2])
                        if route == "recall":
                            step = act("recall", step["revision"], answer=subject[2])
                        else:
                            for level in range(1, 4):
                                step = act("hint", step["revision"])
                                self.assertEqual(step["assistance"], level)
                            step = act("explain", step["revision"])
                            self.assertEqual(step["assistance"], 4)
                            step = act("try", step["revision"])
                    self.assertEqual(step["assistance_ceiling"], 0)
                    stale = {**args, "activity": {"action": "try", "revision": start["revision"]}}
                    self.assertEqual(call("learning/lesson", stale)[0], 409)
                    self.assertEqual(call("learning/lesson", {**args, "activity": {"action": "check",
                                          "revision": step["revision"]}})[0], 409)
                    self.assertEqual(call("learning/next_exercise", {**args, "activity_revision": start["revision"]})[0], 409)
                    tid = expect(call, "learning/next_exercise", {**args, "activity_revision": step["revision"]})["task_id"]
                    self.assertEqual(act("view")["tasks"][0]["id"], tid)
                    if route == "assisted":
                        expect(call, "learning/hint", {**scope, "task_id": tid})
                    answer = ("fewer" if subject[7] == "exact" else "99") if route == "remediation" else subject[6]
                    submitted = expect(call, "learning/submit", {**scope, "task_id": tid, "answer": answer})
                    cmd = {**args, "activity": {"action": "check", "revision": step["revision"]}}
                    out = expect(call, "learning/lesson", cmd, key="confirm-activity")
                    self.assertEqual(out, expect(call, "learning/lesson", cmd, key="confirm-activity"))
                    self.assertEqual(call("learning/lesson", cmd)[0], 409)
                    self.assertEqual(out["activity"]["attempt_id"], submitted["attempt_id"])
                    self.assertEqual(out["activity"]["kind"], "remediation" if route in ("remediation", "assisted") else "review_pending")
                with client(Path(root) / "alpha") as mcp:
                    restored = mcp.ok("lesson_get", {**args, "activity": {"action": "view"}})
                    self.assertEqual(restored["activity"], out["activity"])
                    if route in ("remediation", "assisted"):
                        resume = mcp.ok("lesson_get", {**args, "activity": {"action": "teach", "difficulty": "concept",
                                         "revision": restored["activity"]["revision"]}})["activity"]
                        self.assertEqual(resume["kind"], "text_lesson")
                        self.assertIn("反例", resume["instruction"])

                if route == "direct":
                    with closing(Store(Path(root) / "alpha")) as st:
                        st.judge_answer(tid, "fail", "人工复核发现评分口径需要修订", human=True)
                    with running(root, None) as call:
                        self.assertEqual(act("view")["kind"], "remediation")
