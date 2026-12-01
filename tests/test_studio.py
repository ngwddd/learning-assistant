"""Regression tests through the real authenticated web service."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from learning_services import exam_bank, video_resources
from scripts.review_exam import resolve
from storage.common import transaction
from store import Store
from tests.test_golden_baseline import client
from tests.test_phase1_http import running
from tests.test_phase2 import create, expect, WebModel
from learning_web.provider import Generation


class StudioTest(TestCase):
    def test_verified_bank(self):
        items = [item for track in exam_bank.TRACKS for item in exam_bank.bank(track)]
        self.assertEqual(len({i["fingerprint"] for i in items}), 40)
        self.assertEqual(set(i["kind"] for i in items), set(exam_bank.KINDS))
        for item in items:
            item["id"] = item["bank_id"]
            self.assertEqual(exam_bank.grade([item], {item["id"]: item["key"]["expected"]}, set())["correct"], 1)
            self.assertEqual(exam_bank.grade([item], {}, set())["correct"], 0)

    def test_independent_paper_and_media(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            target = {**scope, "node_code": "n01"}
            media = expect(call, "media/list", target)
            self.assertEqual(len(media["resources"]), 12)
            record = {**target, "path_id": media["path_id"], "resource_id": "math-1"}
            expect(call, "media/record", {**record, "action": "recall", "answer": "斜率描述局部变化"})
            expect(call, "media/check", {**target, "resource_id": "unknown"}, 404)
            before = expect(call, "exam/prepare", {**target, "track": "math"})["paper"]
            self.assertNotIn("items", before)
            identity = {"paper_id": before["id"]}
            active = expect(call, "exam/start", identity)["paper"]
            self.assertEqual(len(active["items"]), 3)
            for i in active["items"]:
                self.assertEqual(set(i), {"id", "prompt", "answer"})
            expect(call, "media/list", target, 409)
            with client(Path(root) / "alpha") as mcp:
                self.assertEqual(mcp.call("lesson_get", target)[1]["code"], "E_CONFLICT")
            expect(call, "exam/save", {**identity, "revision": active["revision"],
                                       "answers": [{"id":"different-paper", "answer":"15"}]}, 400)
            expect(call, "exam/state", identity, 404, token="beta")
            attempt = {**identity, "revision": active["revision"], "answers": [{"id":active["items"][0]["id"], "answer":"0"}]}
            saved = expect(call, "exam/save", attempt)["paper"]
            expect(call, "exam/save", attempt, 409)
            self.assertEqual(expect(call, "exam/state", scope)["paper"], saved)
            submission = {**attempt, "revision":saved["revision"], "independent":False}
            scored = expect(call, "exam/submit", submission, key="submit")
            self.assertEqual(expect(call, "exam/submit", submission, key="submit"), scored)
            self.assertEqual(scored["paper"]["score"]["possible"], 3)
            first = active["items"][0]["id"]
            expect(call, "exam/appeal", {**identity, "item_id":first, "reason":"请复核该题单位"})
            with closing(Store(Path(root) / "alpha")) as st, st.operation(), transaction(st.main, immediate=True):
                resolve(st, before["id"], first, "void", "题目撤回")
            reviewed = expect(call, "exam/state", identity)["paper"]
            self.assertEqual(reviewed["score"]["possible"], 2)
            self.assertEqual(len(reviewed["reviews"]), 2)
            second = expect(call, "exam/prepare", {**target, "track": "math"})["paper"]
            second = expect(call, "exam/start", {"paper_id": second["id"]})["paper"]
            self.assertFalse(set(second["objectives"]) & set(reviewed["objectives"]))
            expect(call, "exam/submit", submission, key="submit", expected=409)
            expect(call, "exam/abort", {"paper_id":second["id"], "revision":second["revision"]})
            self.assertEqual(expect(call, "media/list", target)["activities"][0]["action"], "recall")

    def test_unavailable_resource_has_no_external_target(self):
        entry = next(iter(video_resources.catalog().values()))
        projected = video_resources.public_entry(entry, {"level":"link_verified", "verified_at":"2000-01-01T00:00:00+00:00"})
        self.assertEqual(projected["level"], "expired")
        self.assertIsNone(projected["url"])


    def test_started_model_blocks_exam_activation(self):
        entered, release = Event(), Event()

        class SlowDiagnosis(WebModel):
            def generate(self, task, instructions, context, schema, **options):
                if task == "guided_recall":
                    entered.set()
                    if not release.wait(10):
                        raise AssertionError("Fixture was not released")
                    return Generation({"category": "condition", "quote": "把所有金额直接相加"}, "fixture", 50, 20)
                return super().generate(task, instructions, context, schema, **options)

        with TemporaryDirectory() as root, running(root, SlowDiagnosis()) as call, ThreadPoolExecutor() as pool:
            scope, _ = create(call)
            target = {**scope, "node_code": "n01"}
            def lesson(action, **data):
                return expect(call, "learning/lesson", {**target, "activity": {"action": action, **data}})["activity"]
            step = lesson("view")
            text = lesson("teach", revision=step["revision"])
            paper = expect(call, "exam/prepare", {**target, "track": "math"})["paper"]
            identity = {"paper_id": paper["id"]}
            pending = pool.submit(lesson, "recall", revision=text["revision"], answer="把所有金额直接相加")
            try:
                self.assertTrue(entered.wait(8))
                self.assertEqual(call("exam/start", identity)[1]["code"], "E_MODEL_BUSY")
            finally:
                release.set()
            guided = pending.result(timeout=10)
            self.assertIn("遗漏", guided["instruction"])
            self.assertIn("把所有金额直接相加", guided["instruction"])
            expect(call, "exam/start", identity)
            self.assertEqual(call("learning/lesson", {**target, "activity": {"action": "view"}})[0], 409)

    def test_generated_bank_and_objective_binding(self):
        exposed = set()
        prior = []
        latest_families = []
        for _ in range(12):
            items = exam_bank.freeze("math", latest_families, prior, exposed)
            self.assertFalse(exposed & {i["fingerprint"] for i in items})
            exposed.update(i["fingerprint"] for i in items)
            latest_families = [i["family"] for i in items]
        chain = {"name": "链式法则"}
        items = exam_bank.freeze("math", [], [], exposed, node=chain)
        self.assertEqual({i["family"] for i in items}, {"chain"})
        self.assertEqual(len({i["fingerprint"] for i in items}), 3)
        self.assertEqual(len(exam_bank.freeze("math", [], [], size=6)), 6)
        self.assertEqual(exam_bank.eligible_tracks({"name": "英语写作"}), [])

    def test_expired_paper_uses_last_saved_answers(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            target = {**scope, "node_code": "n01"}
            prepared = expect(call, "exam/prepare", {**target, "track": "math", "duration_minutes": 10})["paper"]
            identity = {"paper_id": prepared["id"]}
            p = expect(call, "exam/start", identity)["paper"]
            item_id = p["items"][0]["id"]
            save = {**identity, "revision": p["revision"], "answers": [{"id": item_id, "answer": "12"}]}
            saved = expect(call, "exam/save", save)["paper"]
            with closing(Store(Path(root) / "alpha")) as st, st.operation(), transaction(st.main, immediate=True):
                st.main.execute("UPDATE exam_paper SET started_at=? WHERE id=?", ("2020-01-01T00:00:00+00:00", p["id"]))
            submission = {**save, "revision": saved["revision"], "answers": [{"id": item_id, "answer": "99"}]}
            expect(call, "exam/save", submission, 409)
            scored = expect(call, "exam/submit", {**submission, "independent": True})["paper"]
            self.assertEqual(scored["score"]["items"][0]["answer"], "12")
