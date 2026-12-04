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
            expect(call, "learning/lesson", {**scope, "node_code": "n01", "completed": True})
            request = {**scope, "node_code": "n01", "diagnostic": {"course_id": old["session_id"], "node_code": "n01"}}
            task = expect(call, "learning/next_exercise", request)["task_id"]
            logged = expect(call, "learning/submit", {**scope, "task_id": task, "answer": "15"})
            expect(call, "learning/evaluate", {**scope, "task_id": task, "attempt_id": logged["attempt_id"]})
            [evidence] = expect(call, "learning/diagnostics", scope)["diagnostics"]
            self.assertEqual((evidence["task_id"], evidence["attempt_id"], evidence["result"]), (task, logged["attempt_id"], "ok"))
            self.assertEqual((evidence["source_course"], evidence["source_node"]), (old["session_id"], "n01"))
            self.assertEqual(len(evidence["source_digest"]), 64)
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                store.judge_answer(task, "fail", "人工对照诊断题判据后确认未通过", human=True)
            [regraded] = expect(call, "learning/diagnostics", scope)["diagnostics"]
            self.assertEqual(regraded["result"], "fail")
            self.assertEqual(regraded["attempts"][0]["id"], logged["attempt_id"])
            self.assertEqual(regraded["attempts"][0]["revisions"], regraded["revisions"])
            self.assertEqual([revision["current"]["assurance"] for revision in regraded["revisions"]],
                             ["model_review", "human_review"])
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                path = store.path_active(sid)
                context = model_context(store, sid, path, "B2", ["B3"], "用 Python 记录两笔支出")
                self.assertEqual(context["prior_ability_candidates"], candidates)
            stale = expect(call, "plans/generate", scope)["draft_id"]
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                store.judge_answer(more, "fail", "人工复核发现独立作答未达到对应标准", human=True)
                store.restore(store.snapshot()["snapshot"])
            expect(call, "plans/publish", {"draft_id": stale}, expected=409)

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
            # The identically worded card in the other deck just displayed its answer.
            clock.return_value += timedelta(minutes=16)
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


    def test_opening_saved_knowledge_updates_only_observed_revision(self):
        initial = datetime(2026, 2, 1, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, patch("learning_clock.current", return_value=initial) as clock, running(root, WebModel()) as call:
            note = expect(call, "knowledge/answer", {"question": "记录两个数"})["knowledge_id"]
            batch = expect(call, "memory/import", {"knowledge_id": note, "title": "知识",
                           "cards": [{"front": "三加五", "back": "8"}]})["batch"]
            [card] = expect(call, "memory/items", {"batch": batch})["items"]
            expect(call, "memory/change", {"id": card["id"], "action": "promote"})
            def recall(key):
                event = expect(call, "memory/start", {"id": card["id"], "direction": "forward", "mode": "long"},
                               key=key)["event_id"]
                expect(call, "memory/recall", {"event_id": event, "action": "submit", "answer": "8"})
                return event
            recall("first")
            clock.return_value += timedelta(days=31)
            expect(call, "network/open", {"id": note}, key="opened")
            clock.return_value += timedelta(hours=3)
            expect(call, "network/detail", {"id": note})
            expect(call, "network/open", {"id": note}, key="opened")
            event = recall("delayed")
            stats = expect(call, "memory/stats", {"batch": batch})
            self.assertEqual(next(row["retention_s"] for row in stats["events"] if row["id"] == event), 10800)
            self.assertEqual(stats["30d"]["measured"], 0)

    def test_planning_material_revisions_preferences_and_restore(self):
        model = ObservedModel()
        with TemporaryDirectory() as root, running(root, model) as call:
            item = expect(call, "library/save", {"title": "本地账单样例", "content": "初始示例"})["id"]
            expect(call, "library/detail", {"id": item}, expected=404, token="beta")
            expect(call, "profile/preference_save", {"style": "practice", "minutes": 25})
            self.assertEqual(expect(call, "profile/preferences", {}, token="beta")["style"], "balanced")
            sid = expect(call, "goals/open", {"raw_goal": "学习记账"})["session_id"]
            scope = {"session_id": sid}
            expect(call, "goals/confirm", {**scope, "terminal": "建立可核对的账单"})
            request = {**scope, "material_ids": [item]}
            stale = expect(call, "plans/generate", request)["draft_id"]
            update = {"id": item, "base_revision": 1, "title": "账单", "content": "更新示例"}
            expect(call, "library/save", update)
            expect(call, "library/save", update, expected=409)
            history = expect(call, "library/versions", {"id": item})["versions"]
            self.assertEqual([(row["revision"], row["title"]) for row in history], [(2, "账单"), (1, "本地账单样例")])
            earlier = expect(call, "library/open", {"id": item, "revision": 1})
            self.assertEqual(earlier["content"], "初始示例")
            expect(call, "plans/publish", {"draft_id": stale}, expected=409)
            pinned = {"id": item, "revision": 1}
            draft = expect(call, "plans/generate", {**scope, "material_refs": [pinned]})
            self.assertEqual(draft["material_refs"][0]["revision"], 1)
            self.assertEqual(model.contexts["course_plan"]["workspace_materials"][0]["content"], "初始示例")
            self.assertEqual(expect(call, "learning/state", scope)["draft"]["material_refs"], draft["material_refs"])
            fresh = expect(call, "plans/generate", request)["draft_id"]
            context = model.contexts["course_plan"]
            self.assertEqual(context["learning_preferences"]["minutes"], 25)
            self.assertEqual(context["workspace_materials"][0]["content"], "更新示例")
            expect(call, "plans/publish", {"draft_id": fresh})
            expect(call, "library/archive", {"id": item, "archive": True})
            expect(call, "plans/generate", request, expected=409)
            comparison = expect(call, "plans/compare", {**scope, "older": 1, "newer": 1})
            self.assertEqual(comparison["newer"]["materials"][0]["revision"], 2)
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                store.restore(store.snapshot()["snapshot"])
            self.assertEqual(expect(call, "library/detail", {"id": item})["revision"], 2)

    def test_contact_tracks_only_the_relevant_source_revision(self):
        start = datetime(2026, 2, 1, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, patch("learning_clock.current", return_value=start) as clock, running(root, WebModel()) as call:
            note = expect(call, "knowledge/answer", {"question": "复习知识来源"})["knowledge_id"]
            scope, _ = create(call)
            original = expect(call, "library/save", {"title": "固定来源", "content": "示例版本一"})
            expect(call, "library/save", {"id": original["id"], "base_revision": 1, "title": "新版", "content": "示例版本二"})

            def card(source):
                batch = expect(call, "memory/import", {"title": "知识", "cards": [{"front": "三加五", "back": "8"}],
                                                        **source})["batch"]
                return expect(call, "memory/items", {"batch": batch})["items"][0]["id"]

            same = card({"knowledge_id": note})
            different = card({"knowledge_id": note})
            material = card({"material_id": original["id"], "material_revision": 1})
            lesson = card({**scope, "node_code": "n01"})
            for ident, back in ((same, "8"), (different, "9")):
                expect(call, "memory/change", {"id": ident, "action": "edit", "front": "三加五", "back": back})
            for ident in (same, different, material, lesson):
                expect(call, "memory/change", {"id": ident, "action": "promote"})

            def recall(ident, answer):
                event = expect(call, "memory/start", {"id": ident, "direction": "forward", "mode": "long"})["event_id"]
                expect(call, "memory/recall", {"event_id": event, "action": "submit", "answer": answer})
                return event

            for ident, answer in ((same, "8"), (different, "9"), (material, "8"), (lesson, "8")):
                recall(ident, answer)
            clock.return_value += timedelta(days=31)
            expect(call, "network/open", {"id": note})
            expect(call, "library/open", {"id": original["id"], "revision": 1})
            expect(call, "learning/lesson", {**scope, "node_code": "n01", "completed": True})
            clock.return_value += timedelta(hours=2)
            expect(call, "library/open", {"id": original["id"], "revision": 2})
            events = [recall(ident, answer) for ident, answer in ((same, "8"), (different, "9"), (material, "8"), (lesson, "8"))]
            checks = {event["id"]: (event["retention_s"], event["contact_source"]) for event in expect(call, "memory/stats", {})["events"]}
            self.assertEqual([checks[event] for event in events],
                             [(7200, "knowledge"), (31 * 86400 + 7200, "recall"), (7200, "material"), (7200, "lesson")])
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                store.restore(store.snapshot()["snapshot"])

    def test_lesson_acknowledgement_checks_the_rendered_version(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            args = {**scope, "node_code": "n01"}
            start = expect(call, "learning/lesson", args)["lesson"]["content_digest"]
            batch = expect(call, "memory/import", {**args, "title": "旧版讲解卡",
                           "cards": [{"front": "题目", "back": "参考"}]})["batch"]
            old, = expect(call, "memory/items", {"batch": batch})["items"]
            self.assertEqual(old["source"]["lesson_digest"], start)
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                sid = scope["session_id"]
                path = store.path_active(sid)
                lesson = path["spec"]["lessons"]["n01"]
                store.lesson_save(sid, path["id"], "n01", {**lesson, "explanation": "每一笔费用都先按类别分别记录，再核对金额。"})
            current = expect(call, "learning/lesson", args)["lesson"]["content_digest"]
            self.assertNotEqual(start, current)
            expect(call, "learning/lesson", {**args, "completed": True, "content_digest": start}, expected=409)
            expect(call, "learning/lesson", {**args, "completed": True, "content_digest": current})
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                self.assertFalse(store.main.execute("SELECT 1 FROM memory_contact WHERE item_id=?", (old["id"],)).fetchone())
