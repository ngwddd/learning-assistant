"""Regression tests for the Phase 4 RC2 state transitions."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from learning_web.application import Application
from learning_web.provider import Generation
from store import Store
from tests.test_phase2 import expect
from tests.test_phase1_http import running


class ReviewFixture:
    name = "fixture"
    model = "review"
    capabilities = frozenset({"structured_output"})

    def generate(self, task, instructions, context, schema, **kwargs):
        assert task == "memory_recall_review"
        kwargs["on_request"]()
        return Generation({"verdict": "correct", "excerpt": context["answer"]}, "fixture", 10, 10)


class Phase4RC2(TestCase):
    def test_pending_recall_and_submission_clock_across_ninety_days(self):
        base = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, patch("learning_clock.current", return_value=base) as clock:
            app = Application(root, ReviewFixture())

            def post(route, body, key=None):
                return app.execute(route, body, key)[1]

            batch = post("memory/import", {"title": "Open recall", "cards": [
                {"front": "Why?", "back": "because density differs", "kind": "open"}]}, "new")["batch"]
            card = post("memory/items", {"batch": batch})["items"][0]["id"]
            post("memory/change", {"id": card, "action": "promote"}, "promote")
            recall = {"id": card, "direction": "forward", "mode": "long"}

            def submit(n):
                event = post("memory/start", recall, f"start-{n}")["event_id"]
                response = post("memory/recall", {"event_id": event, "action": "submit",
                                                "answer": "because density differs"}, f"answer-{n}")
                self.assertEqual(response["verdict"], "pending")
                return {"event_id": event}

            initial = submit(1)
            clock.return_value = base + timedelta(days=4)
            app = Application(root, ReviewFixture())
            self.assertEqual(post("memory/round", {"mode": "long"})["queue"], [])
            self.assertEqual(post("agenda/today", {})["pending_memory_reviews"], 1)
            self.assertEqual(post("memory/start", {**recall, "mode": "quick"}, "retry"),
                             {**initial, "status": "pending_review"})
            self.assertEqual(post("memory/model_review", initial, "judge-1")["due_at"], (base + timedelta(days=1)).isoformat())
            for number, day in ((2, 31), (3, 122)):
                clock.return_value = base + timedelta(days=day)
                event = submit(number)
                clock.return_value += timedelta(days=3)
                post("memory/model_review", event, f"judge-{number}")
            stats = post("memory/stats", {"batch": batch})
            self.assertEqual(stats["30d"], {"correct": 1, "measured": 1})
            self.assertEqual(stats["90d"], {"correct": 1, "measured": 1})
            first = stats["events"][0]
            self.assertEqual(first["submitted_at"], base.isoformat())
            self.assertEqual(first["evaluated_at"], (base + timedelta(days=4)).isoformat())
            self.assertEqual(first["scheduled_at"], first["evaluated_at"])
            self.assertEqual(stats["events"][1]["elapsed_s"], 31 * 86400)

    def test_global_disposition_revision_merge_and_cycle_history(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            card = {"front": "Question", "back": "Answer", "kind": "open", "hint": "Think of the source"}
            item_ids = []
            for title in ("Primary", "Duplicate"):
                result = expect(call, "memory/import", {"title": title, "cards": [card]})
                item_ids.append(expect(call, "memory/items", {"batch": result["batch"]})["items"][0]["id"])
            primary, duplicate = item_ids
            post = {"id": duplicate, "mode": "quick", "direction": "forward"}
            operation = {"task": f"memory:{duplicate}:forward"}
            open_event = expect(call, "memory/start", post)["event_id"]
            expect(call, "agenda/change", {**operation, "action": "pause"})
            expect(call, "memory/start", post, expected=409)
            expect(call, "memory/recall", {"event_id": open_event, "action": "hint"}, expected=409)
            expect(call, "agenda/change", {**operation, "action": "resume"})
            expect(call, "memory/recall", {"event_id": open_event, "action": "submit", "answer": "Answer"})
            expect(call, "memory/manual_review", {"event_id": open_event, "verdict": "inconclusive"})
            self.assertEqual(expect(call, "memory/round", {"mode": "reinforce"})["queue"][0]["id"], duplicate)
            expect(call, "memory/change", {"id": duplicate, "action": "promote"})
            event = expect(call, "memory/start", {**post, "mode": "long"})["event_id"]
            expect(call, "memory/recall", {"event_id": event, "action": "hint"})
            timing = expect(call, "memory/recall", {"event_id": event, "action": "submit", "answer": "Answer"})
            self.assertEqual(timing["verdict"], "assisted")
            expect(call, "memory/change", {"id": duplicate, "action": "merge", "other_id": primary})
            item = next(item for item in expect(call, "memory/items", {})["items"] if item["id"] == primary)
            self.assertEqual(item["directions"][0]["due_at"], timing["due_at"])
            history = expect(call, "memory/stats", {"batch": item["batch"]})["events"]
            self.assertEqual([entry["item_id"] for entry in history], [duplicate, duplicate])

            planned = {"title": "Test", "due_at": "2020-01-01T01:00:00Z", "minutes": 10, "recovery": "Stop when done"}
            cycle = expect(call, "practice/create", {"title": "Build", "domain": "Python", "goal": "Original", "tasks": [planned]})
            cycle_id = cycle["cycle_id"]
            identifier = expect(call, "practice/list", {})["plans"][0]["cycles"][0]["tasks"][0]["id"]
            expect(call, "practice/confirm", {"cycle_id": cycle_id})
            expect(call, "agenda/change", {"task": f"practice:{identifier}", "action": "pause"})
            expect(call, "practice/record", {"task_id": identifier, "outcome": "completed",
                                             "activity": "Completed check", "actual_minutes": 10}, expected=409)
            changed = expect(call, "practice/adjust", {"cycle_id": cycle_id, "goal": "Revised",
                                                       "replace": [identifier], "tasks": [{**planned, "title": "Better test"}]})
            history = expect(call, "practice/list", {})["plans"][0]["cycles"][0]["changes"][0]
            self.assertEqual((history["previous_goal"], history["next_goal"], history["replaced"], history["added"]),
                             ("Original", "Revised", [identifier], changed["added"]))
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                self.assertEqual(store.restore(store.snapshot()["snapshot"])["scope"], "main")

    def test_physical_and_unknown_domains_do_not_call_model(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            cases = [("游泳", "制定计划"), ("ciclismo", "改训练周期"), ("数学", "研究力量训练"),
                     ("Python", "程序用于 swimming 训练"), ("筋トレ", "記録"), ("未知项目", "安排实践")]
            for domain, goal in cases:
                with self.subTest(domain=domain):
                    result = expect(call, "practice/suggest", {"domain": domain, "goal": goal, "count": 3})
                    self.assertEqual(result["origin"], "observation_template")

    def test_professional_due_then_new_context_and_assurance(self):
        from scripts.verify_live_method_review import seed, PROOF
        from tests.test_domain_rc3 import ReviewModel

        class ProfessionalModel(ReviewModel):
            fail_review = False
            fail_next_answer = False

            def generate(self, task, instructions, context, schema, **options):
                if task == "answer_review" and self.fail_next_answer:
                    options["on_request"]()
                    return Generation({"verdict": "fail", "reason": "未提交能覆盖新情境的完整推导。", "checks": [{
                        "criterion": context["frozen_criteria"][0]["id"], "required": True, "status": "incorrect",
                        "evidence": context["answer"], "feedback": "请核对推导的边界。",
                    }]}, "fixture", 15, 20)
                if task in ("practice_question", "transfer_question"):
                    options["on_request"]()
                    previous = context["assessment_purpose"] != "transfer"
                    text = ("证明平方倒数数列趋于零，写出任意正数下的界。"
                            if previous else "在误差随迭代次数变化的模型中，推导统一的步数上界。")
                    values = {"prompt": text, "reference": "从量词和整数阈值核对所有后续项。",
                              "hints": ["先写量词", "再选择阈值", "检验任意后续索引"],
                              "minutes": 2, "answer_type": "open", "expected": "", "unit": "",
                              "criteria": [{"text": "给出覆盖任意正误差的阈值和推导", "kind": "reasoning"}]}
                    if "transfer_context" in schema["properties"]:
                        values.update(transfer_context="数值模拟的误差容忍与迭代停止控制",
                                      transfer_criterion="按任意误差容忍值给出并核验统一的迭代阈值")
                    return Generation(values, "fixture", 15, 20)
                return super().generate(task, instructions, context, schema, **options)

        clock = datetime(2026, 1, 2, 8)
        with TemporaryDirectory() as root, patch("learning_clock.current", return_value=clock) as timer:
            model = ProfessionalModel()
            app = Application(root, model)
            sid = seed(root, "数学：严格证明数列 1/n 的极限")
            scope = {"session_id": sid}
            node = {**scope, "node_code": "n01"}

            def post(route, body, key=None):
                return app.execute(route, body, key)[1]

            values = post("domain/execution", node)
            while values["next_step"]:
                step = values["next_step"]
                values = post("domain/step", {**node, "path_id": values["path_id"], "revision_id": values["revision_id"],
                              "step": step["id"], "evidence": {field["id"]: PROOF[field["id"]] for field in step["fields"]}},
                              step["id"])
            self.assertEqual(post("domain/review", node, "review")["status"], "evidence_passed")
            agenda_id = f"course:{sid}:n01"
            with app.store() as store, store.main:
                store.main.execute("DELETE FROM review WHERE session_id=?", (sid,))
            self.assertFalse(post("agenda/today", {})["scheduled"])
            timer.return_value += timedelta(days=1, minutes=2)
            self.assertEqual(post("agenda/today", {})["scheduled"][0]["purpose"], "delayed")
            post("agenda/change", {"task": agenda_id, "action": "pause"}, "pause")
            self.assertNotIn("n01", post("learning/state", scope)["practice"]["review_nodes"])
            post("agenda/change", {"task": agenda_id, "action": "resume"}, "resume")

            def complete(label):
                task = post("learning/next_exercise", {**node, "review": True}, label)["task_id"]
                self.assertEqual(post("learning/review_tasks", node)["tasks"][0]["id"], task)
                result = post("learning/submit", {**scope, "task_id": task,
                              "answer": "取正整数阈值超过容忍误差的倒数，再验证后续各项都低于容忍误差。"},
                              label + "-answer")
                post("learning/evaluate", {**scope, "task_id": task, "attempt_id": result["attempt_id"]}, label + "-judge")
                return result["attempt_id"]

            self.assertEqual(post("learning/state", scope)["practice"]["mastery_practice"]["n01"]["purpose"], "delayed")
            complete("delayed")
            self.assertEqual(post("agenda/today", {})["scheduled"][0]["purpose"], "transfer")
            complete("new-context")
            with app.store() as store:
                from coach import Coach
                spec = store.path_active(sid)["spec"]
                self.assertEqual(Coach(store).mastery(sid, spec)["n01"]["status"], "transfer")
                transfer = next(row for row in store.attempts(sid) if row["task_practice_role"] == "transfer")
                store.judge_answer(transfer["task_id"], "fail", "复核发现推导没有覆盖给定误差。", human=True)
                lower = Coach(store).mastery(sid, spec)["n01"]
                self.assertEqual((lower["status"], lower["assessment_outcome"]), ("delayed", "needs_practice"))
                self.assertEqual(lower["professional_evidence"]["reassessment_attempt_id"], transfer["id"])
            self.assertEqual(post("agenda/today", {})["scheduled"][0]["purpose"], "transfer")

            with app.store() as store:
                store.judge_answer(transfer["task_id"], "ok", "已核对完整作答覆盖指定新情境。", human=True)
            timer.return_value += timedelta(days=30)
            model.fail_next_answer = True
            complete("subsequent-review")
            with app.store() as store:
                current = Coach(store).mastery(sid, store.path_active(sid)["spec"])["n01"]
                self.assertEqual((current["status"], current["assessment_outcome"]), ("initial", "needs_practice"))
            self.assertEqual(post("agenda/today", {})["scheduled"][0]["purpose"], "delayed")
