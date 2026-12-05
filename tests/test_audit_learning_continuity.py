"""Regression coverage for historical schedules and transfer-evidence consistency."""
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from e2e_mcp import Client
from problem_identity import structure_fingerprint
from store import Store
import test_mvp as mvp
from tests.test_phase2 import WebModel, expect, running


class LearningContinuityTest(unittest.TestCase):
    def test_amount_notation_does_not_manufacture_transfer_evidence(self):
        prompts = ["公交四元，午餐十一元，合计多少？", "公交七元，午餐五元，合计多少？",
                   "公交4元，午餐11元，合计多少？"]
        self.assertEqual(len({structure_fingerprint(p) for p in prompts}), 1)
        self.assertNotEqual(structure_fingerprint(prompts[0]), structure_fingerprint("公交四元，午餐十一元，相差多少？"))

    def test_restoring_historical_course_keeps_original_week_budget(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            client = Client(Path(root) / "alpha")
            try:
                sid = client.ok("session_open", {"title": "Budget", "raw_goal": "Learn record keeping"})["session_id"]
                setup = mvp.LearningMVPTest()
                setup.cli, setup.sid = client, sid
                setup.prepare()
                launch = dict(mvp.spreadsheet_plan(sid), weeks=12, sessions_per_week=2, session_minutes=45)
                client.ok("plan_launch", launch)
                client.ok("plan_launch", dict(launch, weeks=8, base_version=1))
                preview = expect(call, "plans/restore_preview", {"session_id": sid, "version": 1})
                expect(call, "plans/apply_replan", {"draft_id": preview["draft_id"]})
                with closing(Store(Path(root) / "alpha")) as st:
                    schedule = st.path_active(sid)["spec"]["schedule"]
                self.assertEqual((schedule["weeks"], schedule["sessions_per_week"], schedule["session_minutes"]), (12, 2, 45))
            finally:
                client.close()
                client.proc.stdout.close()
                client.proc.stderr.close()
