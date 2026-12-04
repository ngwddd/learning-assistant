"""Phase 3 integration and evidence-bound course advancement."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from learning_web.provider import Generation
from store import Store
from tests.test_phase1_http import running
from tests.test_phase2 import WebModel, expect


class ReviewModel(WebModel):
    fail_review = True

    def generate(self, task, instructions, context, schema, **options):
        if task != "method_review":
            return super().generate(task, instructions, context, schema, **options)
        options["on_request"]()
        return Generation({"checks": [{"step": step, "passed": True, "excerpt":
                                       "模型没有在证据里看到这段" if self.fail_review else
                                       str(next(iter(context["submissions"][step].values())))[:16]}
                                      for step in context["steps_to_review"]],
                           "feedback": "请核对推导前提，逐项说明每一条依赖条件。"}, "fixture", 60, 40)


def open_goal(call, goal):
    scope = {"session_id": expect(call, "goals/open", {"raw_goal": goal})["session_id"]}
    expect(call, "goals/confirm", {**scope, "terminal": goal})
    return scope


def publish(call, scope):
    draft = expect(call, "plans/generate", {**scope, "method_execution": True})
    return expect(call, "plans/publish", {"draft_id": draft["draft_id"]})


def write_step(call, node, state):
    step = state["next_step"]
    return expect(call, "domain/step", {**node, "path_id": state["path_id"], "revision_id": state["revision_id"],
                  "step": step["id"], "evidence": {item["id"]: item["label"] + "给出具体的数列和适用推理步骤"
                                                   for item in step["fields"]}})


class DomainRC3Test(TestCase):
    def test_domain_evidence_gates_the_course_and_new_method_reopens_it(self):
        model = ReviewModel()
        with TemporaryDirectory() as root, running(root, model) as call:
            scope = open_goal(call, "数学证明")
            launch = publish(call, scope)
            node = {**scope, "node_code": "n01"}
            expect(call, "learning/lesson", {**node, "completed": True})
            starter = launch["first_session"]["tasks"][0]["id"]
            other = expect(call, "learning/next_exercise", node)["task_id"]
            for tid in (starter, other):
                expect(call, "learning/submit", {**scope, "task_id": tid, "answer": "15"})
            self.assertFalse(expect(call, "learning/state", scope)["practice"]["checkpoint_ready"])
            expect(call, "domain/method", {**node, "method": "proof"})
            chain = expect(call, "domain/execution", node)
            while chain["next_step"]:
                chain = write_step(call, node, chain)
            self.assertEqual(chain["status"], "needs_review")
            self.assertFalse(expect(call, "learning/state", scope)["practice"]["checkpoint_ready"])
            declined = expect(call, "domain/review", node)
            self.assertEqual(declined["status"], "needs_revision")
            write_step(call, node, declined)
            model.fail_review = False
            passed = expect(call, "domain/review", node)
            self.assertEqual(passed["status"], "evidence_passed")
            self.assertTrue(expect(call, "learning/state", scope)["practice"]["checkpoint_ready"])
            req = {**scope, "band_code": "B1", "submission": "核对完整过程及两个适用条件，给出可复算的凭据。"}
            expect(call, "learning/checkpoint", req)
            directory = Path(root) / "alpha"
            with closing(Store(directory)) as store:
                check = store.checkpoint_results(scope["session_id"], launch["path_id"])["B1"]
                self.assertNotIn("n01", check["practice_evidence"])
                self.assertEqual(check["method_evidence"]["n01"]["review_id"], passed["review_id"])
                self.assertEqual(store.restore(store.snapshot()["snapshot"])["scope"], "main")
            expect(call, "domain/method", {**node, "method": "theory"})
            self.assertEqual(expect(call, "learning/state", scope)["practice"]["band_code"], "B1")
            self.assertFalse(expect(call, "learning/state", scope)["practice"]["checkpoint_ready"])

    def test_confirmed_unknown_profile_and_research_scope_feed_the_plan(self):
        model = ReviewModel()
        research = {"depth": "R3", "state": "conflict_review", "tracks": {"method": {"sources": [
            {"id": "method-1", "status": "direct_read", "title": "教程", "excerpt": "基础教学"},
            {"id": "method-2", "status": "abstract_read", "title": "摘要", "excerpt": "限资深练习者"}]}},
            "comparison": [{"claim": "需要区分适用人群", "source_ids": ["method-1", "method-3"],
                            "relation": "conflict", "limits": "学员经验不同"}]}
        with TemporaryDirectory() as root, running(root, model) as call, patch(
                "learning_web.phase2.research.research", return_value=research):
            scope = open_goal(call, "古琴指法")
            confirmed = expect(call, "domain/confirm", {**scope, "level": "beginner", "subjects": ["琴谱读法"],
                                                        "preferred_method": "literature"})
            expect(call, "domain/research", {**scope, "topic": "guqin techniques", "depth": "R3"})
            launch = publish(call, scope)
            context = next(ctx for name, ctx in model.calls if name == "course_plan")
            self.assertNotIn("profile_id", context["domain_strategy"])
            self.assertEqual(context["domain_strategy"]["subjects"], ["琴谱读法"])
            self.assertEqual(context["domain_strategy"]["default_method"], "literature")
            self.assertEqual(context["research_basis"]["state"], "conflict_review")
            self.assertEqual(context["research_basis"]["sources"][1]["use"], "abstract_only")
            result = expect(call, "domain/strategy", scope)
            self.assertEqual(result["profile"]["subjects"], ["琴谱读法"])
            self.assertEqual(result["profile"]["profile_id"], confirmed["profile_id"])
            node = {**scope, "node_code": "n01"}
            expect(call, "domain/confirm", {**node, "level": "expert", "subjects": ["指法"],
                                            "source_ids": ["method-1"]})
            result = expect(call, "domain/strategy", scope)
            self.assertEqual(result["nodes"]["n01"]["level"], "expert")
            self.assertEqual(result["nodes"]["n01"]["source_ids"], ["method-1"])
            with closing(Store(Path(root) / "alpha")) as store:
                self.assertEqual(store.path_active(scope["session_id"])["id"], launch["path_id"])
                self.assertEqual(store.restore(store.snapshot()["snapshot"])["scope"], "main")
