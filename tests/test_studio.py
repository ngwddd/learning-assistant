"""Regression tests through the real authenticated web service."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from threading import Event
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from learning_services import exam_bank, video_resources
from scripts.review_exam import resolve, reconcile_release
from storage.common import transaction
from storage import exam_records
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

    def test_node_objective_accepts_common_labels_without_conflating_integrals(self):
        for family, names in (
            ("force", ("Newton's second law", "Newton’s second law", "牛顿第二定律")),
            ("integral", ("Definite integral", "Definite integrals", "定积分", "不定积分与定积分的区别")),
        ):
            aliases = exam_bank.OBJECTIVE_ALIASES[family]
            for name in names:
                with self.subTest(name=name):
                    self.assertTrue(exam_bank.objective_matches({"name": name}, "", aliases))
        for unrelated in ("不定积分", "Indefinite integrals", "indefinite integral"):
            self.assertFalse(exam_bank.objective_matches({"name": unrelated}, "", exam_bank.OBJECTIVE_ALIASES["integral"]))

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
            restarted = expect(call, "exam/start", identity)["paper"]
            self.assertEqual(restarted, saved)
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


    def test_cutoff_uses_server_clock_and_preserves_actual_draft_revision(self):
        start = datetime(2026, 4, 2, 15, 45, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            target = {**scope, "node_code": "n01"}
            prepared = expect(call, "exam/prepare", {**target, "track": "math", "duration_minutes": 10})["paper"]
            identity = {"paper_id": prepared["id"]}
            with patch("learning_services.studio.exam_now", return_value=start):
                active = expect(call, "exam/start", identity)["paper"]
            self.assertEqual(datetime.fromisoformat(active["server_time"]), start)
            self.assertFalse(active["expired"])
            cutoff = start + timedelta(minutes=10)
            key = "same-save-request-after-lost-reply"
            item_id = active["items"][0]["id"]
            draft = {**identity, "revision": active["revision"], "answers": [{"id": item_id, "answer": "42"}]}
            with patch("learning_services.studio.exam_now", return_value=cutoff - timedelta(milliseconds=1)):
                saved = expect(call, "exam/save", draft, key=key)["paper"]
            self.assertFalse(saved["expired"])
            submit = {**draft, "revision": saved["revision"],
                      "answers": [{"id": item_id, "answer": "99"}], "independent": True}
            with patch("learning_services.studio.exam_now", return_value=cutoff):
                latest = expect(call, "exam/save", draft, key=key)["paper"]
                self.assertTrue(latest["expired"])
                self.assertEqual(latest["items"][0]["answer"], "42")
                expect(call, "exam/save", draft, 409)  # Another tab has the superseded revision.
                expect(call, "exam/submit", {**submit, "use_saved": False}, 409)
                with_review = expect(call, "exam/submit", {**submit, "answers": [], "use_saved": True})["paper"]
                self.assertEqual(with_review["score"]["items"][0]["answer"], "42")

    def test_capacity_options_and_repeated_english_papers(self):
        baseline = exam_bank.bank("language")
        generated = exam_bank.bank("language", generated=True)
        for family in ("past", "pronoun"):
            self.assertGreater(sum(i["family"] == family for i in generated), sum(i["family"] == family for i in baseline))
        for track in exam_bank.TRACKS:
            groups = exam_bank.candidate_groups(track, [])
            self.assertEqual(exam_bank.available_sizes(groups), [3, 6])
            fingerprints = set()
            for _ in range(4):
                paper = exam_bank.freeze(track, [], [], fingerprints, size=6)
                self.assertEqual(len({i["family"] for i in paper}), 6)
                self.assertFalse(fingerprints & {i["fingerprint"] for i in paper})
                fingerprints.update(i["fingerprint"] for i in paper)
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            target = {**scope, "node_code": "n01"}
            choices = expect(call, "exam/state", {**target, "include_choices": True})["choices"]
            self.assertEqual(choices["language"], {"node": [], "specialty": [3, 6]})

    def test_release_retirement_is_applied_and_persists_across_rollback(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            prepared = expect(call, "exam/prepare", {**scope, "node_code": "n01", "track": "math"})["paper"]
            identity = {"paper_id": prepared["id"]}
            picked = {}
            with closing(Store(Path(root) / "alpha")) as st, st.operation():
                for item in exam_records.paper(st.main, prepared["id"])["items"]:
                    key = (item["fingerprint"], item["revision"])
                    picked[key] = {"fingerprint": key[0], "revision": key[1], "approved_by": "fixture",
                                   "policy_version": "test.1", "effective_at": "2025-01-01T00:00:00+00:00",
                                   "reason": "题意更新"}
            active = expect(call, "exam/start", identity)["paper"]
            with patch("learning_services.exam_bank.retirement_log", return_value=picked):
                submission = {**identity, "revision": active["revision"], "answers": [], "independent": True}
                expect(call, "exam/submit", submission, 409)
                reviewed = expect(call, "exam/submit", {**submission, "confirm_blank": True})["paper"]
                self.assertEqual(expect(call, "exam/history", {})["papers"][0]["id"], reviewed["id"])
                self.assertEqual(reviewed["score"]["possible"], 0)
                self.assertEqual(reviewed["original_score"]["possible"], 3)
                self.assertEqual(len(reviewed["reviews"]), 3)
                with closing(Store(Path(root) / "alpha")) as st, st.operation(), transaction(st.main, immediate=True):
                    self.assertEqual(reconcile_release(st), 0)
            # A deployment or rollback without the rule list still honors recorded voids.
            after = expect(call, "exam/state", identity)["paper"]
            self.assertEqual(after["score"]["possible"], 0)
            self.assertEqual({r["approved_by"] for r in after["reviews"]}, {"fixture"})

    def test_history_applies_retirement_before_paper_is_reopened(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            prepared = expect(call, "exam/prepare", {**scope, "node_code": "n01", "track": "math"})["paper"]
            identity = {"paper_id": prepared["id"]}
            active = expect(call, "exam/start", identity)["paper"]
            expect(call, "exam/submit", {**identity, "revision": active["revision"],
                                         "answers": [], "confirm_blank": True})
            with closing(Store(Path(root) / "alpha")) as st, st.operation():
                item = exam_records.paper(st.main, prepared["id"])["items"][0]
            key = item["fingerprint"], item["revision"]
            decision = {"fingerprint": key[0], "revision": key[1], "approved_by": "fixture",
                        "policy_version": "test.2", "effective_at": "2025-01-01T00:00:00+00:00", "reason": "退役"}
            with patch("learning_services.exam_bank.retirement_log", return_value={key: decision}):
                self.assertEqual(expect(call, "exam/history", {})["papers"][0]["possible"], 2)
                self.assertEqual(expect(call, "exam/state", identity)["paper"]["score"]["possible"], 2)
