"""Regression and first vertical-slice acceptance for cross-mode learning."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from learning_core.replanning import model_context
from store import Store
from tests.test_phase1_http import running
from tests.test_phase2 import create, expect, WebModel


class ObservedModel(WebModel):
    def __init__(self):
        super().__init__()
        self.contexts = {}

    def generate(self, task, instructions, context, schema, **kwargs):
        self.contexts[task] = context
        return super().generate(task, instructions, context, schema, **kwargs)


class Phase5Test(TestCase):
    def test_inquiry_branch_to_course_to_memory_and_back(self):
        model = ObservedModel()
        with TemporaryDirectory() as root, running(root, model) as call:
            first = expect(call, "knowledge/answer", {"question": "什么是复式记账？"})["knowledge_id"]
            branch = expect(call, "knowledge/answer", {"question": "如何核对一个实际账单？", "parent_id": first,
                                                        "relation": "application"})["knowledge_id"]
            self.assertEqual(expect(call, "network/list", {"parent_id": first})["nodes"][0]["id"], branch)
            matches = expect(call, "network/list", {"query": "实际账单"})["nodes"]
            self.assertEqual([(item["id"], item["relation"]) for item in matches], [(branch, "application")])
            request = {"id": branch, "goal": "建立可核对的账单"}
            sid = expect(call, "network/course", request, key="one-conversion")["session_id"]
            self.assertEqual(expect(call, "network/course", request, key="one-conversion")["session_id"], sid)
            scope = {"session_id": sid}
            expect(call, "goals/confirm", {**scope, "terminal": request["goal"]})
            plan = expect(call, "plans/generate", scope)
            expect(call, "plans/publish", {"draft_id": plan["draft_id"]})
            sources = expect(call, "network/detail", {"id": branch})
            self.assertEqual(sources["note"]["source_status"], "unverified_model")
            self.assertEqual([entry["id"] for entry in sources["courses"]], [sid])
            card = expect(call, "memory/import", {**scope, "node_code": "n01", "knowledge_id": branch, "title": "公式",
                          "cards": [{"front": "为什么要核对？", "back": "发现遗漏"}]})
            item = expect(call, "memory/items", {"batch": card["batch"]})["items"][0]
            self.assertEqual(item["source"]["knowledge_id"], branch)
            self.assertEqual(item["source"]["session_id"], sid)
            expect(call, "memory/change", {"id": item["id"], "action": "promote"})
            back = expect(call, "knowledge/answer", {"question": "请再举一个例子", "memory_id": item["id"]})["knowledge_id"]
            self.assertEqual(model.contexts["knowledge_answer"]["memory"]["back"], "发现遗漏")
            expect(call, "memory/change", {"id": item["id"], "action": "edit", "front": "如何对账？", "back": "核对余额"})
            details = expect(call, "network/detail", {"id": back})
            self.assertEqual(details["memory"][0]["id"], item["id"])
            basis = details["note"]["memory_basis"]
            self.assertEqual((basis["revision"], basis["back"], basis["current"]), (1, "发现遗漏", False))
            self.assertEqual(basis["source"]["knowledge_id"], branch)
            self.assertEqual(len(basis["source_digest"]), 64)
            self.assertEqual(details["note"]["generation"]["model"], model.model)
            for index in range(2):
                miss = expect(call, "memory/start", {"id": item["id"], "direction": "forward", "mode": "quick"})
                outcome = expect(call, "memory/recall", {"event_id": miss["event_id"], "action": "submit", "answer": "不会"})
                self.assertEqual(outcome.get("supplemental_learning", {}).get("knowledge_id"), branch if index else None)
            profile = expect(call, "profile/abilities", {})["courses"][0]
            self.assertEqual(profile["session_id"], sid)
            self.assertTrue(all(node["status"] == "unassessed" for node in profile["nodes"]))
            comparison = expect(call, "plans/compare", {**scope, "older": 1, "newer": 1})
            self.assertIn("n01", comparison["kept"])
            self.assertFalse(comparison["changed"])
            expect(call, "network/archive", {"id": branch, "archive": True})
            self.assertEqual(expect(call, "network/list", {"parent_id": first})["nodes"], [])
            self.assertEqual(expect(call, "network/list", {"parent_id": first, "include_archived": True})["nodes"][0]["id"], branch)
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                self.assertEqual(store.restore(store.snapshot()["snapshot"])["scope"], "main")
            self.assertEqual(expect(call, "network/detail", {"id": back})["note"]["memory_basis"], basis)
            self.assertEqual(expect(call, "network/detail", {"id": first})["note"]["id"], first)
            with TemporaryDirectory() as other_root, running(other_root, WebModel()) as other:
                expect(other, "network/detail", {"id": first}, expected=404)
                expect(other, "knowledge/answer", {"question": "Follow?", "parent_id": first}, expected=404)

    def test_latest_exposure_controls_retention_and_strict_symbols(self):
        initial = datetime(2026, 1, 1, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, patch("learning_clock.current", return_value=initial) as clock, running(root, None) as call:
            pack = expect(call, "memory/import", {"title": "Identifiers", "cards": [
                {"front": "Function's class name", "back": "Counter", "kind": "strict", "hint": "Starts with uppercase"}]})
            item = expect(call, "memory/items", {"batch": pack["batch"]})["items"][0]
            ident = item["id"]
            expect(call, "memory/change", {"id": ident, "action": "promote"})

            def start(mode):
                return expect(call, "memory/start", {"id": ident, "direction": "forward", "mode": mode})["event_id"]

            def submit(event, answer):
                return expect(call, "memory/recall", {"event_id": event, "action": "submit", "answer": answer})

            self.assertEqual(submit(start("long"), "Counter")["verdict"], "correct")
            clock.return_value += timedelta(days=31)
            quick = start("quick")
            expect(call, "memory/recall", {"event_id": quick, "action": "reveal"})
            self.assertEqual(submit(quick, "Counter")["verdict"], "assisted")
            clock.return_value += timedelta(hours=2)
            self.assertEqual(submit(start("long"), "Counter")["verdict"], "correct")
            stats = expect(call, "memory/stats", {"batch": pack["batch"]})
            self.assertEqual(stats["30d"]["measured"], 0)
            self.assertGreater(stats["events"][-1]["elapsed_s"], 30 * 86400)
            self.assertEqual(stats["events"][-1]["retention_s"], 7200)
            self.assertEqual(submit(start("test"), "counter")["verdict"], "miss")


    def test_prior_ability_guides_planning_without_new_credit(self):
        model = ObservedModel()
        with TemporaryDirectory() as root, running(root, model) as call:
            old, released = create(call)
            expect(call, "learning/lesson", {**old, "node_code": "n01", "completed": True})
            more = expect(call, "learning/next_exercise", {**old, "node_code": "n01"})["task_id"]
            for tid in (released["first_session"]["tasks"][0]["id"], more):
                expect(call, "learning/submit", {**old, "task_id": tid, "answer": "15"})
            goal = "在小型 Python 项目中记录两笔支出"
            sid = expect(call, "goals/open", {"raw_goal": goal})["session_id"]
            scope = {"session_id": sid}
            expect(call, "goals/confirm", {**scope, "terminal": goal})
            planned = expect(call, "plans/generate", scope)
            candidates = planned["prior_ability_candidates"]
            self.assertEqual([entry["course_id"] for entry in candidates], [old["session_id"]])
            self.assertEqual(candidates[0]["source_status"], "independent")
            self.assertTrue(candidates[0]["assessment_required"])
            self.assertEqual(model.contexts["course_plan"]["prior_ability_candidates"], candidates)
            expect(call, "plans/publish", {"draft_id": planned["draft_id"]})
            profile = expect(call, "profile/abilities", {})["courses"][0]
            self.assertEqual(profile["session_id"], sid)
            self.assertTrue(all(ability["status"] == "unassessed" for ability in profile["nodes"]))
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                path = store.path_active(sid)
                context = model_context(store, sid, path, "B2", ["B3"], "用 Python 记录两笔支出")
                self.assertEqual(context["prior_ability_candidates"], candidates)

    def test_merge_and_pending_recall_keep_separate_time_boundaries(self):
        initial = datetime(2026, 1, 1, 21, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, patch("learning_clock.current", return_value=initial) as clock, running(root, None) as call:
            ids = {}
            for label, kind in (("survivor", "front_back"), ("duplicate", "front_back"), ("open", "open"), ("next", "open")):
                batch = expect(call, "memory/import", {"title": label, "cards": [
                    {"front": "A", "back": "B", "kind": kind}]})["batch"]
                ids[label] = expect(call, "memory/items", {"batch": batch})["items"][0]["id"]
            for label in ("survivor", "open", "next"):
                expect(call, "memory/change", {"id": ids[label], "action": "promote"})

            def start(label, mode):
                return expect(call, "memory/start", {"id": ids[label], "direction": "forward", "mode": mode})["event_id"]

            def submit(event):
                return expect(call, "memory/recall", {"event_id": event, "action": "submit", "answer": "B"})

            submit(start("survivor", "long"))
            clock.return_value += timedelta(days=31)
            submit(start("duplicate", "quick"))
            expect(call, "memory/change", {"id": ids["duplicate"], "other_id": ids["survivor"], "action": "merge"})
            clock.return_value += timedelta(hours=2)
            retest = start("survivor", "long")
            submit(retest)
            stats = expect(call, "memory/stats", {})
            self.assertEqual(next(item for item in stats["events"] if item["id"] == retest)["retention_s"], 7200)
            self.assertEqual(stats["30d"]["measured"], 0)

            expect(call, "agenda/preferences", {"minutes": 30, "new_cards": 1})
            event = start("open", "long")
            running_today = expect(call, "agenda/today", {})
            self.assertEqual(running_today["new_memory_introduced"], 1)
            self.assertIn(ids["open"], [item["key"] for item in running_today["scheduled"]])
            self.assertNotIn(ids["next"], [item["key"] for item in running_today["scheduled"]])
            self.assertEqual(submit(event)["verdict"], "pending")
            self.assertEqual(expect(call, "agenda/today", {})["new_memory_introduced"], 1)
            clock.return_value += timedelta(hours=2)
            self.assertEqual(expect(call, "agenda/today", {})["new_memory_introduced"], 0)
            expect(call, "memory/manual_review", {"event_id": event, "verdict": "inconclusive"})
            self.assertEqual(expect(call, "agenda/today", {})["new_memory_introduced"], 0)
