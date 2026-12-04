"""Phase 4 acceptance across the HTTP workflow, SQLite reopen, and clock boundaries."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from learning_core.plans import publish_plan
from learning_web.application import Application
from store import Store
from tests.test_domain_rc3 import ReviewModel, open_goal
from tests.test_phase1_http import running
from tests.test_phase2 import expect


class Phase4Tests(TestCase):
    def test_equivalent_memory_units_while_strict_mode_keeps_exact_text(self):
        from learning_core.retention import matches

        self.assertTrue(matches("2 克（2 g）", "2 g", "normalized"))
        self.assertTrue(matches("2000 mg", "2 g", "normalized"))
        self.assertFalse(matches("2 克（3 g）", "2 g", "normalized"))
        self.assertFalse(matches("2 A", "2 g", "normalized"))
        self.assertFalse(matches("2 克", "2 g", "strict"))
        self.assertFalse(matches("2 克（2 g", "2 g", "normalized"))
        self.assertFalse(matches("unknown A", "2 A", "normalized"))

    def test_memory_import_deduplicates_without_overwriting_an_omitted_answer(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            cards = [{"front": "Library", "back": "Books"}, {"front": "Ｌibrary", "back": "books"},
                     {"front": "X", "back": "Y", "kind": "strict"},
                     {"front": "x", "back": "Y", "kind": "strict"}]
            imported = expect(call, "memory/import", {"title": "Vocabulary", "cards": cards})
            self.assertEqual((imported["imported"], imported["skipped"]), (3, 1))
            items = expect(call, "memory/items", {"batch": imported["batch"]})["items"]
            ident = next(item["id"] for item in items if item["front"] == "Library")
            unchanged = expect(call, "memory/change", {"id": ident, "action": "edit", "front": "Library"})
            self.assertTrue(unchanged["reused"])
            expect(call, "memory/change", {"id": ident, "action": "edit", "front": "Libraries"})
            event = expect(call, "memory/start", {"id": ident, "mode": "quick", "direction": "forward"})
            result = expect(call, "memory/recall", {"event_id": event["event_id"], "action": "submit", "answer": "Books"})
            self.assertEqual(result["verdict"], "correct")

    def test_fifty_cards_independent_assisted_misses_and_shuffled_retest(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            cards = [{"front": f"Word {i}", "back": f"Meaning {i}", "hint": "Look for the prefix"} for i in range(50)]
            batch = expect(call, "memory/import", {"title": "Vocabulary", "cards": cards})["batch"]
            args = {"batch": batch}
            queue = expect(call, "memory/round", {**args, "mode": "quick"})["queue"]
            self.assertEqual(len(queue), 50)
            for idx, card in enumerate(queue):
                event = expect(call, "memory/start", {"id": card["id"], "direction": card["direction"], "mode": "quick"})
                self.assertNotIn("answer", event)
                started_answer = event["prompt"].replace("Word", "Meaning")
                scope = {"event_id": event["event_id"]}
                if idx == 1:
                    expect(call, "memory/recall", {**scope, "action": "reveal"})
                if idx == 3:
                    break
                body = {**scope, "action": "submit", "answer": started_answer if idx == 0 else "unknown"}
                result = expect(call, "memory/recall", body, key=f"recall-{idx}")
                self.assertEqual(result["verdict"], ("correct", "assisted", "miss")[idx])
                self.assertEqual(expect(call, "memory/recall", body, key=f"recall-{idx}"), result)
                expect(call, "memory/recall", body, expected=409)
            stats = expect(call, "memory/stats", args)
            self.assertEqual((stats["covered"], stats["uncovered"], stats["immediate"]), (3, 47, {"correct": 1, "measured": 2}))
            self.assertIsNone(stats["predicted"])
            missed = expect(call, "memory/round", {**args, "mode": "missed"})["queue"]
            self.assertEqual([item["id"] for item in missed], [queue[2]["id"]])
            shuffled = expect(call, "memory/round", {**args, "mode": "test"})["queue"]
            self.assertCountEqual(shuffled, queue)
            self.assertNotEqual(shuffled, queue)

    def test_archived_recall_restores_schedule_without_resurrecting_merged_cards(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            data = {"title": "Vocabulary", "cards": [{"front": "Word", "back": "Meaning"}]}
            batch = expect(call, "memory/import", data)["batch"]
            ident = expect(call, "memory/items", {"batch": batch})["items"][0]["id"]
            duplicate_batch = expect(call, "memory/import", data)["batch"]
            duplicate = expect(call, "memory/items", {"batch": duplicate_batch})["items"][0]["id"]

            def change(action, **fields):
                return expect(call, "memory/change", {"id": ident, "action": action, **fields})

            change("archive")
            self.assertEqual(change("restore")["state"], "quick")
            change("promote")
            event = expect(call, "memory/start", {"id": ident, "direction": "forward", "mode": "long"})
            result = expect(call, "memory/recall", {"event_id": event["event_id"], "action": "submit", "answer": "Meaning"})
            change("archive")
            restored = change("restore")
            self.assertEqual(restored["state"], "paused")
            self.assertEqual(restored["directions"][0]["due_at"], result["due_at"])
            change("merge", other_id=duplicate)
            expect(call, "memory/change", {"id": ident, "action": "restore"}, expected=409)

    def test_timed_recall_promote_revision_pause_reopen_snapshot_and_legacy_card(self):
        start = datetime(2026, 1, 1, 2, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, patch("learning_clock.current", return_value=start) as clock:
            app = Application(root)
            def execute(route, data, key=None):
                return app.execute(route, data, key)[1]

            execute("memory/save", {"front": "Old card", "back": "Retained"}, "old-card")
            self.assertEqual(execute("memory/items", {})["items"][0]["front"], "Old card")
            cards = [{"front": "Capital", "back": "Answer", "kind": "bidirectional"},
                     {"front": "Other", "back": "Independent"}]
            batch = execute("memory/import", {"title": "Deck", "cards": cards}, "add")["batch"]
            pool = execute("memory/items", {"batch": batch})["items"]
            card = next(item["id"] for item in pool if item["front"] == "Capital")
            other = next(item["id"] for item in pool if item["front"] == "Other")
            def recall(item, mode, seq, answer, direction="forward"):
                event = execute("memory/start", {"id": item, "mode": mode, "direction": direction,
                                                "timezone_offset": -300}, f"start-{seq}")
                return execute("memory/recall", {"event_id": event["event_id"], "action": "submit", "answer": answer},
                               f"answer-{seq}")

            self.assertEqual(recall(card, "quick", 1, "Answer")["verdict"], "correct")
            execute("memory/change", {"id": card, "action": "promote"}, "promote")
            execute("memory/change", {"id": other, "action": "promote"}, "promote-other")
            initial = execute("memory/round", {"mode": "long", "batch": batch})["queue"]
            self.assertIn((card, "reverse"), [(row["id"], row["direction"]) for row in initial])
            self.assertNotIn((card, "forward"), [(row["id"], row["direction"]) for row in initial])
            clock.return_value = start + timedelta(days=1)
            self.assertEqual(recall(card, "long", 2, "Answer")["due_at"], (start + timedelta(days=4)).isoformat())
            execute("memory/change", {"id": card, "action": "pause"}, "pause")
            clock.return_value = start + timedelta(days=8)
            self.assertNotIn(card, [row["id"] for row in execute("memory/round", {"mode": "long"})["queue"]])
            app = Application(root)
            execute("memory/change", {"id": card, "action": "resume"}, "resume")
            self.assertEqual(recall(card, "long", 3, "Answer")["due_at"], (start + timedelta(days=15)).isoformat())
            self.assertEqual(execute("memory/stats", {"batch": batch})["7d"], {"correct": 1, "measured": 1})
            self.assertEqual(execute("memory/stats", {"batch": batch})["24h"], {"correct": 1, "measured": 1})
            other_due = recall(other, "long", 4, "Independent")["due_at"]
            execute("memory/change", {"id": card, "action": "edit", "front": "Revised", "back": "New answer"}, "revision")
            with closing(Store(root)) as store, store.operation():
                original = store.snapshot()["snapshot"]
                self.assertEqual(store.restore(original)["scope"], "main")
            recent = execute("memory/stats", {"batch": batch})
            self.assertEqual(len(recent["events"]), 4)
            self.assertTrue(any(event["revision"] == 1 and event["item_id"] == card for event in recent["events"]))
            self.assertEqual(next(item for item in execute("memory/items", {"batch": batch})["items"]
                                  if item["id"] == other)["directions"][0]["due_at"], other_due)

    def test_cycles_observations_confirmation_adjustment_and_unified_budget(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            def task(title, minutes=15):
                return {"title": title, "due_at": "2020-01-01T01:00:00Z", "minutes": minutes, "recovery": "按恢复表现记录"}
            data = expect(call, "practice/create", {"title": "跑步观察", "domain": "running", "goal": "建立活动及恢复基线",
                                                     "tasks": [task("观察一"), task("观察二")]})
            plans = expect(call, "practice/list", {})["plans"]
            cycle = plans[0]["cycles"][0]
            first, second = [item["id"] for item in cycle["tasks"]]
            submission = {"task_id": first, "outcome": "completed", "actual_minutes": 12, "activity": "记录完成情况",
                          "recovery": "今天恢复较慢", "fatigue": 7}
            expect(call, "practice/record", submission, expected=409)
            expect(call, "practice/confirm", {"cycle_id": data["cycle_id"]})
            original = expect(call, "practice/record", submission, key="real-observation")
            self.assertEqual(original["measurement_status"], "unknown")
            self.assertEqual(expect(call, "practice/record", submission, key="real-observation"), original)
            expect(call, "practice/record", submission, expected=409)
            args = {"cycle_id": cycle["id"], "goal": "反馈后降低负担", "tasks": [task("改为轻量观察", 5)]}
            expect(call, "practice/adjust", {**args, "replace": [first]}, expected=409)
            expect(call, "practice/adjust", {**args, "replace": [second]})
            current = expect(call, "practice/list", {})["plans"][0]["cycles"][0]["tasks"]
            self.assertEqual(next(item for item in current if item["id"] == first)["observation"]["actual_minutes"], 12)
            self.assertEqual(next(item for item in current if item["id"] == second)["state"], "superseded")
            changed = next(item for item in current if item["state"] == "planned")
            card = expect(call, "memory/import", {"title": "词卡", "cards": [{"front": "one", "back": "一"}]})["batch"]
            ident = expect(call, "memory/items", {"batch": card})["items"][0]["id"]
            expect(call, "memory/change", {"id": ident, "action": "promote"})
            expect(call, "agenda/preferences", {"minutes": 17, "new_cards": 0})
            agenda = expect(call, "agenda/today", {"timezone_offset": -60})
            self.assertEqual([row["kind"] for row in agenda["scheduled"]], ["practice"])
            self.assertEqual([row["kind"] for row in agenda["remaining"]], ["memory"])
            expect(call, "agenda/change", {"task": agenda["scheduled"][0]["id"], "action": "skip"})
            self.assertEqual(len(expect(call, "agenda/today", {})["deferred"]), 1)
            expect(call, "practice/state", {"plan_id": data["plan_id"], "action": "pause"})
            expect(call, "practice/record", {"task_id": changed["id"], "outcome": "missed"}, expected=409)
            expect(call, "practice/state", {"plan_id": data["plan_id"], "action": "resume"})
            expect(call, "practice/record", {"task_id": changed["id"], "outcome": "missed"})
            expect(call, "practice/review", {"cycle_id": cycle["id"], "feedback": "保留原观察，准备下一轮"})
            new = expect(call, "practice/adjust", args)
            self.assertNotEqual(new["cycle_id"], cycle["id"])
            self.assertEqual(len(expect(call, "practice/list", {})["plans"][0]["cycles"]), 2)
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                self.assertEqual(store.restore(store.snapshot()["snapshot"])["scope"], "main")
            other = Application(Path(root) / "unrelated")
            self.assertEqual(other.execute("practice/list", {}, None)[1]["plans"], [])
            self.assertEqual(other.execute("memory/items", {}, None)[1]["items"], [])

    def test_fixed_independent_step_cannot_certify_other_steps(self):
        with TemporaryDirectory() as root:
            model = ReviewModel()
            model.fail_review = False
            app = Application(root, model)
            with closing(Store(root)) as store, store.operation():
                goal = "数学：用两个子列证明交替数列有界但不收敛"
                sid = store.session_open(goal, goal)["session_id"]
                store.goal_confirm(sid, goal)
                publish_plan(store, {"session_id": sid, "teaching_mode": "practice_only", "method_execution": True,
                    "bands": [{"name": "交替数列", "skills": [{"code": "n01", "name": "交替数列-严格证明", "minutes": 20,
                               "practice": "核对前提、推导和反例"}], "checkpoint": {"task": "提供完整证明", "criteria": ["有效论证"]}}],
                    "first_exercises": [{"node_code": "n01", "prompt": "写出一个子列", "reference": "偶数子列",
                                         "minutes": 3, "hints": []}]})
            def post(route, data, key=None):
                return app.execute(route, data, key)[1]

            scope = {"session_id": sid}
            node = {**scope, "node_code": "n01"}
            post("domain/method", {**node, "method": "proof", "case_id": "alternating"}, "bind")
            progress = post("domain/execution", node)
            example = {"bounded_by_one": True, "odd_limit": -1, "even_limit": 1,
                       "rule": "same_limit_for_all_subsequences_if_convergent", "conclusion": "diverges"}
            for _ in range(4):
                step = progress["next_step"]
                values = example if step.get("case") else {
                    field["id"]: field["label"] + "：这里提供足够长的可核对证据文本。" for field in step["fields"]}
                progress = post("domain/step", {**node, "path_id": progress["path_id"], "revision_id": progress["revision_id"],
                                                "step": step["id"], "evidence": values}, step["id"])
            self.assertEqual(progress["status"], "needs_review")
            self.assertFalse(post("learning/state", scope)["practice"]["checkpoint_ready"])
            self.assertEqual(post("domain/review", node, "professional-review")["status"], "evidence_passed")
            after = post("learning/state", scope)
            self.assertTrue(after["practice"]["checkpoint_ready"])
            self.assertIn("n01", after["professional_retests"])

    def test_daily_new_card_limit_and_self_review_evidence(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            batch = expect(call, "memory/import", {"title": "Small deck", "cards": [
                {"front": "Open question", "back": "Reference", "kind": "open"},
                {"front": "Exact question", "back": "Exact answer"},
            ]})["batch"]
            for card in expect(call, "memory/items", {"batch": batch})["items"]:
                expect(call, "memory/change", {"id": card["id"], "action": "promote"})
            expect(call, "agenda/preferences", {"minutes": 30, "new_cards": 1})
            exact = next(card for card in expect(call, "memory/items", {"batch": batch})["items"] if card["kind"] == "front_back")
            expect(call, "agenda/change", {"task": f"memory:{exact['id']}:forward", "action": "resume", "priority": 9})
            first = expect(call, "agenda/today", {})["scheduled"]
            self.assertEqual(len(first), 1)
            item = first[0]
            event = expect(call, "memory/start", {"id": item["key"], "direction": item["direction"], "mode": "long"})
            expect(call, "memory/recall", {"event_id": event["event_id"], "action": "submit", "answer": "Exact answer"})
            self.assertEqual(expect(call, "agenda/today", {})["scheduled"], [])
            open_item = next(card for card in expect(call, "memory/items", {"batch": batch})["items"] if card["kind"] == "open")
            opened = expect(call, "memory/start", {"id": open_item["id"], "direction": "forward", "mode": "quick"})
            target = {"event_id": opened["event_id"]}
            self.assertEqual(expect(call, "memory/recall", {**target, "action": "submit", "answer": "Reference"})["verdict"],
                             "pending")
            self.assertEqual(expect(call, "memory/review_details", target)["reference"], "Reference")
            expect(call, "memory/manual_review", {**target, "verdict": "correct"})
            self.assertEqual(expect(call, "memory/stats", {"batch": batch})["immediate"]["measured"], 0)

    def test_confirmed_profile_change_rejects_outdated_course_draft(self):
        with TemporaryDirectory() as root, running(root, ReviewModel()) as call:
            scope = open_goal(call, "数学证明")
            draft = expect(call, "plans/generate", {**scope, "method_execution": True})
            expect(call, "domain/confirm", {**scope, "level": "expert", "subjects": ["数列极限"]})
            expect(call, "plans/publish", {"draft_id": draft["draft_id"]}, expected=409)
