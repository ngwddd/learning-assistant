"""Opt-in transfer measurement after the required course is finished."""
from datetime import datetime, timedelta
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import learning_clock
from tests.test_phase1_http import running
from tests.test_phase2 import WebModel, create, expect


class OptionalTransferTest(TestCase):
    def test_regular_course_can_request_an_actual_transfer_assessment(self):
        class Model(WebModel):
            def generate(self, task, instructions, context, schema, **options):
                result = super().generate(task, instructions, context, schema, **options)
                if task == "course_plan":
                    result.value["bands"] = result.value["bands"][:1]
                if task == "practice_question" and context.get("assessment_purpose") == "transfer":
                    result.value.update(
                        prompt="为社区展会记录交通与印刷支出，各 7 元和 8 元，分别分类并说明如何核对。",
                        transfer_context="为社区展会核对交通与印刷票据",
                        transfer_criterion="独立列出展会的两类支出，核对票据再合计",
                    )
                return result

        clock = datetime.now()
        with TemporaryDirectory() as root, patch.object(learning_clock, "current", lambda: clock), running(root, Model()) as call:
            scope, plan = create(call)
            node = {**scope, "node_code": "n01"}
            request = {**node, "review": True, "optional_transfer": True}
            expect(call, "learning/next_exercise", request, 409)
            expect(call, "learning/lesson", {**node, "completed": True})
            additional = expect(call, "learning/next_exercise", node)["task_id"]
            for tid in (plan["first_session"]["tasks"][0]["id"], additional):
                result = expect(call, "learning/submit", {**scope, "task_id": tid, "answer": "15"})
            expect(call, "learning/checkpoint", {**scope, "band_code": "B1",
                   "submission": "将书籍与交通拆成两条，再按原始票据逐笔核对。"})
            clock += timedelta(days=result["review_interval_days"], minutes=1)
            delayed = expect(call, "learning/next_exercise", {**node, "review": True})["task_id"]
            expect(call, "learning/submit", {**scope, "task_id": delayed, "answer": "15"})
            progress = expect(call, "learning/state", scope)["practice"]
            self.assertTrue(progress["complete"])
            self.assertFalse(progress["review_nodes"])
            self.assertFalse(progress["mastery_practice"])
            transfer = expect(call, "learning/next_exercise", request)["task_id"]
            view = expect(call, "learning/review_tasks", {**node, "optional_transfer": True})
            self.assertEqual(view["tasks"][0]["id"], transfer)
            self.assertIn("社区展会", view["tasks"][0]["prompt"])
            submitted = expect(call, "learning/submit", {**scope, "task_id": transfer, "answer": "15"})
            audited = expect(call, "learning/evaluate", {**scope, "task_id": transfer, "attempt_id": submitted["attempt_id"]})
            self.assertEqual(audited["review_status"], "needs_evidence")
            expect(call, "learning/evaluate", {**scope, "task_id": transfer, "attempt_id": submitted["attempt_id"],
                   "supporting_evidence": "把展会公交费7元和材料印刷费8元分别记录；核对两个票据后合计15元。"})
            ability = expect(call, "profile/abilities", {})["courses"][0]["nodes"][0]["evidence_vector"]
            self.assertTrue(ability["D"] and ability["T"])
