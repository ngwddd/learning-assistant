"""Regression tests for ordinary exercise generation time and pause gates."""
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from learning_services.practice import pause_session, resume_session
from store import Store
from tests.test_phase2 import WebModel, expect, running


class DurationFixture(WebModel):
    exercise_minutes = 2
    exercise_calls = 0

    def generate(self, task, *args, **kwargs):
        value = super().generate(task, *args, **kwargs)
        if task in ("course_plan", "course_first_exercise"):
            value.value["first_exercises"][0]["minutes"] = 2
        if task == "practice_question":
            self.exercise_calls += 1
            value.value["minutes"] = self.exercise_minutes
        return value


class CourseExerciseTimeTest(unittest.TestCase):
    def course(self, call):
        scope = {"session_id": expect(call, "goals/open", {"raw_goal": "每天最多八分钟学习记账"})["session_id"]}
        expect(call, "goals/confirm", {**scope, "constraints": {"daily_cap_min": 8},
                                      "terminal": "完成可核对的日常支出记录"})
        draft = expect(call, "plans/generate", scope)
        plan = expect(call, "plans/publish", {"draft_id": draft["draft_id"]})
        return scope, plan["first_session"]["tasks"][0]["id"]

    def test_pause_rejects_generation_before_model_and_resume_is_supported(self):
        model = DurationFixture()
        with TemporaryDirectory() as root, running(root, model) as call:
            scope, initial = self.course(call)
            node = {**scope, "node_code": "n01"}
            expect(call, "learning/submit", {**scope, "task_id": initial, "answer": "14", "elapsed_s": 30})
            with closing(Store(Path(root)/"alpha")) as db:
                pause_session(db, {**scope, "until": (datetime.now().date()+timedelta(days=1)).isoformat()})
            self.assertTrue(expect(call, "learning/day", scope)["paused_until"])
            expect(call, "learning/next_exercise", node, 409)
            self.assertEqual(model.exercise_calls, 0)
            with closing(Store(Path(root)/"alpha")) as db:
                self.assertEqual(db.tasks_for_node(scope["session_id"], "n01"), [])
                resume_session(db, scope)
            expect(call, "learning/next_exercise", node)
            self.assertEqual(model.exercise_calls, 1)

    def test_oversized_output_is_not_queued_and_a_short_retry_is_available(self):
        model = DurationFixture()
        model.exercise_minutes = 12
        with TemporaryDirectory() as root, running(root, model) as call:
            scope, initial = self.course(call)
            node = {**scope, "node_code": "n01"}
            expect(call, "learning/submit", {**scope, "task_id": initial, "answer": "14", "elapsed_s": 30})
            rejected = expect(call, "learning/next_exercise", node, 422)
            self.assertEqual(rejected["code"], "E_EXERCISE_DURATION")
            with closing(Store(Path(root)/"alpha")) as db:
                self.assertEqual(db.tasks_for_node(scope["session_id"], "n01"), [])
            model.exercise_minutes = 2
            short = expect(call, "learning/next_exercise", node)["task_id"]
            with closing(Store(Path(root)/"alpha")) as db:
                self.assertEqual(db.get_task(short)["est_minutes"], 2)

    def test_due_retest_does_not_bypass_exhausted_daily_budget(self):
        model = DurationFixture()
        t = datetime(2026, 1, 5, 8)
        with TemporaryDirectory() as root, running(root, model) as call, patch("learning_clock.current", return_value=t) as clock:
            scope, initial = self.course(call)
            node = {**scope, "node_code": "n01"}
            expect(call, "learning/submit", {**scope, "task_id": initial, "answer": "14"})
            clock.return_value += timedelta(days=1, minutes=1)
            expect(call, "learning/lesson", {**node, "completed": True, "elapsed_s": 480})
            self.assertEqual(expect(call, "learning/day", scope)["remaining_daily_minutes"], 0)
            self.assertIn("n01", expect(call, "learning/state", scope)["practice"]["review_nodes"])
            self.assertEqual(expect(call, "learning/review_tasks", node)["tasks"], [])
            self.assertEqual(expect(call, "learning/next_exercise", {**node, "review": True}, 422)["code"],
                             "E_EXERCISE_DURATION")
            self.assertEqual(model.exercise_calls, 0)
            clock.return_value += timedelta(days=1)
            task = expect(call, "learning/next_exercise", {**node, "review": True})["task_id"]
            self.assertEqual(expect(call, "learning/submit", {**scope, "task_id": task, "answer": "15"})["result"], "ok")
