"""Phase 3 RC2 acceptance at the HTTP and persistence boundaries."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from learning_core.domain import profile
from learning_core.method_execution import STEPS
from learning_web.research import apply_comparison
from storage.backups import _check_event_references
from store import Store
from tests.test_phase1_http import running
from tests.test_phase2 import WebModel, expect


class DomainRC2Test(TestCase):
    def test_profile_honors_negation_multiple_subjects_and_self_description(self):
        self.assertEqual(profile({"terminal": "我是一名跑步专家，想学习周期化训练"})["level"], "expert")
        combined = profile({"terminal": "使用 Python 进行数学建模"})
        self.assertEqual(set(combined["domains"]), {"programming", "mathematics"})
        self.assertEqual(combined["domain"], "programming")
        baseline = profile({"terminal": "数学证明", "constraints": {"baseline": "尚未掌握定义，不能独立证明"}})
        self.assertEqual(baseline["support"], "guided")
        self.assertEqual(profile({"terminal": "古琴指法"})["confidence"], "needs_confirmation")
        self.assertNotEqual([x[0] for x in STEPS["proof"]], [x[0] for x in STEPS["code"]])
        self.assertNotEqual([x[0] for x in STEPS["code"]], [x[0] for x in STEPS["training"]])

    def _goal(self, call, title):
        scope = {"session_id": expect(call, "goals/open", {"raw_goal": title})["session_id"]}
        expect(call, "goals/confirm", {**scope, "terminal": title})
        return scope

    def test_prepublication_source_is_in_model_context_and_survives_snapshot(self):
        model = WebModel()
        result = {"depth": "R2", "state": "provisional", "tracks": {
            "content": {"question": "Definition", "sources": [{"id": "content-1", "status": "direct_read",
                "title": "Primary reference", "locator": "Section 1", "excerpt": "Two distinct subsequences."}]}
        }}
        with TemporaryDirectory() as root, running(root, model) as call, patch(
            "learning_web.phase2.research.research", return_value=result
        ):
            scope = self._goal(call, "数学与数列")
            saved = expect(call, "domain/research", {**scope, "topic": "sequence proof", "depth": "R2"})
            self.assertIsNone(saved["path_id"])
            draft = expect(call, "plans/generate", {**scope, "subjects": ["实分析"]})
            context = next(context for task, context in model.calls if task == "course_plan")
            self.assertEqual(context["research_sources"]["content"][0]["locator"], "Section 1")
            self.assertEqual(context["learner_confirmed_subjects"], ["实分析"])
            expect(call, "plans/publish", {"draft_id": draft["draft_id"]})
            with closing(Store(Path(root) / "alpha")) as store:
                self.assertEqual(store.restore(store.snapshot()["snapshot"])["scope"], "main")

    def test_method_steps_require_order_and_changed_method_archives_obsolete_tasks(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope = self._goal(call, "数学考试")
            draft = expect(call, "plans/generate", scope)
            expect(call, "plans/publish", {"draft_id": draft["draft_id"]})
            node = {**scope, "node_code": "n01"}
            expect(call, "learning/lesson", {**node, "completed": True})
            change = expect(call, "domain/method", {**node, "method": "proof"})
            self.assertGreater(change["archived_tasks"], 0)
            chain = expect(call, "domain/execution", node)
            self.assertEqual(chain["next_step"]["id"], "theory")
            command = {**node, "path_id": chain["path_id"], "revision_id": chain["revision_id"],
                       "step": "derive", "evidence": {"statement": "对每个整数定义数列的项", "basis": "独立记录初始定义及适用范围"}}
            expect(call, "domain/step", command, 409)
            command["step"] = "theory"
            updated = expect(call, "domain/step", command)
            self.assertEqual(updated["next_step"]["id"], "derive")
            self.assertEqual(updated["steps"][0]["assurance"], "recorded")
            expect(call, "domain/method", {**node, "method": "proof"})
            self.assertEqual(expect(call, "domain/execution", node)["next_step"]["id"], "derive")
            expect(call, "domain/method", {**node, "method": "code"})
            expect(call, "domain/step", command, 409)
            self.assertEqual(expect(call, "domain/execution", node)["next_step"]["id"], "design")
            with closing(Store(Path(root) / "alpha")) as store:
                _check_event_references(store.main)
                store._insert_eval(scope["session_id"], "method_step", {
                    "path_id": "invalid", "node_code": "n01", "identity": [],
                })
                with self.assertRaises(ValueError):
                    _check_event_references(store.main)

    def test_comparison_accepts_only_distinct_direct_sources_and_preserves_conflict(self):
        record = {"tracks": {"content": {"sources": [
            {"id": "primary", "url": "https://one.example/p", "status": "direct_read"},
            {"id": "second", "url": "https://two.example/p", "status": "direct_read"},
            {"id": "only-index", "url": "https://three.example/p", "status": "metadata_only"},
        ]}}}
        comparison = {"findings": [
            {"claim": "unsupported", "source_ids": ["primary", "only-index"], "relation": "agree", "limits": ""},
            {"claim": "different findings", "source_ids": ["primary", "second"], "relation": "conflict", "limits": "Different groups"},
        ]}
        apply_comparison(record, comparison)
        self.assertEqual(record["state"], "conflict_review")
        self.assertEqual([item["claim"] for item in record["comparison"]], ["different findings"])


    def test_compact_supplier_plan_is_normalized_to_the_shared_plan_contract(self):
        from learning_web.provider import Generation

        class CompactModel(WebModel):
            name = "other-compact-supplier"
            capabilities = WebModel.capabilities | {"compact_plan"}

            def generate(self, task, instructions, context, schema, **options):
                result = super().generate(task, instructions, context, schema, **options)
                if task != "course_plan":
                    return result
                candidate = result.value
                for band in candidate["bands"]:
                    checkpoint = band.pop("checkpoint")
                    band.update(**checkpoint, checkpoint_minutes=4, retest_minutes=2)
                    for item in band["skills"]:
                        lesson = item.pop("teaching")
                        item.update(lesson_minutes=lesson["minutes"], explanation=lesson["explanation"],
                                    example_prompt=lesson["example"]["prompt"], walkthrough=lesson["example"]["walkthrough"])
                return Generation(candidate, "fixture", 100, 200)

        with TemporaryDirectory() as root, running(root, CompactModel()) as call:
            scope = self._goal(call, "数学")
            draft = expect(call, "plans/generate", scope)
            path = expect(call, "plans/publish", {"draft_id": draft["draft_id"]})
            self.assertTrue(path["first_session"]["lessons"])
