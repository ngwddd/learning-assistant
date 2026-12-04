"""Evidence provenance, partial coverage and independent assessment regressions."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from coaching.progress import LearningProgress
from store import Store
from tests.test_phase1_http import running
from tests.test_phase2 import WebModel, create, expect


class CourseRecallTest(TestCase):
    def test_coverage_uses_current_aligned_card_revisions_and_directions(self):
        time = datetime(2026, 12, 2, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, running(root, WebModel()) as call, patch(
                "learning_clock.current", return_value=time) as clock:
            scope, _ = create(call)
            sid = scope["session_id"]
            anchor = {**scope, "node_code": "n01"}
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                path = store.path_active(sid)
                lesson = path["spec"]["lessons"]["n01"]
                definitions = {"支出": "付款造成的资金减少", "类别": "用于汇总记录的分组"}
                lecture = {**lesson, "terms": list(definitions), "new_terms": list(definitions),
                           "cards": [{"term": term, "oneline": text} for term, text in definitions.items()]}
                store.lesson_save(sid, path["id"], "n01", lecture)

            def project():
                course = expect(call, "profile/abilities", {})["courses"][0]
                return next(node for node in course["nodes"] if node["code"] == "n01")

            def recall(card, answer, direction="forward", *, assisted=False):
                event = expect(call, "memory/start", {"id": card, "mode": "quick", "direction": direction})
                data = {"event_id": event["event_id"]}
                if assisted:
                    expect(call, "memory/recall", {**data, "action": "reveal"})
                return expect(call, "memory/recall", {**data, "action": "submit", "answer": answer})["verdict"]

            unrelated = expect(call, "memory/import", {**anchor, "title": "标签",
                                "cards": [{"front": "猫", "back": "小型动物"}]})["batch"]
            card, = expect(call, "memory/items", {"batch": unrelated})["items"]
            self.assertEqual(recall(card["id"], "小型动物"), "correct")
            self.assertIsNone(project()["evidence_vector"]["R"])
            self.assertEqual(project()["evidence_details"]["R"]["state"], "unmeasured")
            batch = expect(call, "memory/from_lesson", anchor)["batch"]
            self.assertEqual(expect(call, "memory/from_lesson", anchor)["batch"], batch)
            cards = {card["front"]: card["id"] for card in expect(call, "memory/items", {"batch": batch})["items"]}
            debit, category = cards["支出"], cards["类别"]
            self.assertEqual(recall(debit, definitions["支出"], assisted=True), "assisted")
            self.assertEqual(project()["evidence_details"]["R"]["sample_count"], 0)
            # Measure later independent mastery only after the recent answer exposure expires.
            clock.return_value += timedelta(minutes=16)
            self.assertEqual(recall(debit, "不确定"), "miss")
            clock.return_value += timedelta(minutes=1)
            self.assertEqual(recall(category, definitions["类别"]), "correct")
            node = project()
            self.assertFalse(node["evidence_vector"]["R"])
            self.assertEqual(node["evidence_details"]["R"]["covered"], 1)
            self.assertEqual(node["evidence_details"]["R"]["state"], "counterevidence")
            self.assertIn("R", [step["dimension"] for step in node["next_steps"]])
            clock.return_value += timedelta(minutes=16)
            self.assertEqual(recall(debit, definitions["支出"]), "correct")
            self.assertTrue(project()["evidence_vector"]["R"])
            duplicate = expect(call, "memory/change", {"id": debit, "action": "edit", "front": "支出",
                                                       "back": definitions["支出"]})
            self.assertTrue(duplicate["reused"])
            self.assertTrue(project()["evidence_vector"]["R"])
            clock.return_value += timedelta(days=61)
            self.assertEqual(project()["evidence_details"]["R"]["state"], "stale")
            clock.return_value += timedelta(minutes=1)
            edit = {"id": debit, "action": "edit", "front": "支出", "back": definitions["支出"], "kind": "bidirectional"}
            expect(call, "memory/change", edit)
            self.assertEqual(recall(debit, "支出", "reverse"), "correct")
            self.assertEqual(project()["evidence_details"]["R"]["state"], "partial")
            clock.return_value += timedelta(minutes=16)
            self.assertEqual(recall(debit, definitions["支出"]), "correct")
            self.assertEqual(recall(category, definitions["类别"]), "correct")
            self.assertEqual(project()["evidence_details"]["R"]["directions"], {"forward": 2, "reverse": 1})
            expect(call, "memory/change", {**edit, "front": "猫", "back": "小型动物"})
            recall(debit, "小型动物")
            self.assertEqual(project()["evidence_details"]["R"]["covered"], 1)
            expect(call, "memory/change", {"id": category, "action": "archive"})
            self.assertIsNone(project()["evidence_vector"]["R"])
            new_batch = expect(call, "memory/from_lesson", anchor)["batch"]
            new_card = next(x for x in expect(call, "memory/items", {"batch": new_batch})["items"] if x["front"] == "支出")
            clock.return_value += timedelta(minutes=16)
            recall(new_card["id"], definitions["支出"])
            self.assertEqual(project()["evidence_details"]["R"]["covered"], 1)
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                store.lesson_save(sid, path["id"], "n01", {**lecture, "minutes": lecture["minutes"] + 1})
            self.assertEqual(project()["evidence_details"]["R"]["state"], "unmeasured")


class IndependentEvidenceTest(TestCase):
    def test_assistance_family_change_and_recorded_exposure(self):
        from storage.common import content_digest
        from storage.history import node_identity

        node = {"code": "x", "name": "物理", "desc": "比较速度", "requires": []}
        other = {**node, "desc": "比较能量"}
        spec = {"launch": {}, "nodes": [node]}
        spec["launch"]["teaching_mode"] = "guided"
        objective = content_digest(node_identity(node))

        class Fixture:
            def goal_get(self, _sid):
                return {"terminal": "physics"}
            def path_active(self, _sid):
                return None
            def path_objective_history(self, _sid):
                return {"x": {objective}}
            def mastery_contacts(self, _sid):
                return {"x": [datetime(2026, 1, 2, 8).astimezone()]}

        def row(ident, prompt, *, hint=0, family="speed", when="2026-01-01T09:00:00",
                digest=objective, kind="solve"):
            return {"node_code": "x", "created_at": when, "hint_level": hint, "task_id": ident,
                    "task_prompt": prompt, "task_kind": kind, "evidence": "deterministic",
                    "task_practice_role": "practice", "task_problem_context": {
                        "problem_family": family, "objective_digest": digest}}

        with patch("learning_clock.current", return_value=datetime(2026, 1, 4, 10).astimezone()):
            subject = LearningProgress()
            subject.st = Fixture()
            first = row("a", "计算 3 秒和 2 米下的速度")
            with_hint = row("b", "计算 9 秒和 1 米下的速度", hint=1)
            variant = row("c", "计算 9 秒和 1 米下的速度")
            incompatible = row("d", "解释两个量的量纲", digest=content_digest(node_identity(other)), kind="explain")
            status = subject.mastery("sid", spec, evaluated=[(with_hint, "ok")])["x"]
            self.assertEqual(status["assessment_outcome"], "assisted_only")
            self.assertIsNone(status["evidence_vector"]["I"])
            status = subject.mastery("sid", spec, evaluated=[(first, "ok"), (variant, "ok"), (incompatible, "ok")])["x"]
            self.assertEqual(status["evidence_details"]["I"]["state"], "partial")
            self.assertIsNone(status["evidence_vector"]["U"])
            distinct = row("e", "解释速度和速率", family="concept", when="2026-01-02T11:00:00", kind="explain")
            statuses = [(first, "ok"), (distinct, "ok"),
                        (row("g", "绘制受力图并求合力", family="force", when="2026-01-02T11:00:00"), "ok")]
            status = subject.mastery("sid", spec, evaluated=statuses)["x"]
            self.assertTrue(status["evidence_vector"]["U"])
            self.assertTrue(status["evidence_vector"]["I"])
            self.assertIsNone(status["evidence_vector"]["D"])
            retest = row("f", "判断在给定路线上哪一个对象速度为负", family="judgment", when="2026-01-03T12:00:00")
            status = subject.mastery("sid", spec, evaluated=[*statuses, (retest, "ok")])["x"]
            self.assertEqual(status["evidence_details"]["D"]["interval_seconds"], 25 * 3600)
            self.assertIsNone(status["evidence_vector"]["T"])
            status = subject.mastery("sid", spec, evaluated=[*statuses, (retest, "fail")])["x"]
            self.assertEqual(status["assessment_outcome"], "needs_practice")
            self.assertFalse(status["evidence_vector"]["I"])


    def test_application_types_and_freshness_control_graduation_gap(self):
        from problem_identity import objective_digest
        from unittest.mock import Mock
        from datetime import timedelta

        node = {"code": "n", "name": "数学导数", "desc": "独立应用求导"}
        spec = {"nodes": [node], "launch": {"teaching_mode": "guided"}}
        recent = datetime(2026, 11, 28, 11).astimezone()
        subject = LearningProgress()
        subject.st = Mock()
        subject.st.path_active.return_value = None
        subject.st.path_objective_history.return_value = {"n": {objective_digest(node)}}
        subject.st.goal_get.return_value = {"terminal": "数学", "constraints": {"required_mastery": "independent"}}
        subject.st.mastery_contacts.return_value = {}
        rows = [{"node_code": "n", "created_at": recent.isoformat(), "hint_level": 0,
                 "task_id": str(i), "task_prompt": prompt, "task_kind": "explain", "evidence": "deterministic",
                 "task_practice_role": "practice", "task_problem_context": {"problem_family": family}}
                for i, (prompt, family) in enumerate((("求函数的导数", "derivative"), ("解释实验结果", "analysis")))]
        with patch("learning_clock.current", return_value=recent):
            mastery = subject.mastery("sid", spec, evaluated=[(row, "ok") for row in rows])
            self.assertTrue(mastery["n"]["evidence_vector"]["U"])
            self.assertIsNone(mastery["n"]["evidence_vector"]["I"])
            for row in rows:
                row["task_kind"] = "solve"
            mastery = subject.mastery("sid", spec, evaluated=[(row, "ok") for row in rows])
            self.assertEqual(subject.mastery_gaps("sid", spec, mastery), {})
        with patch("learning_clock.current", return_value=recent + timedelta(days=61)):
            mastery = subject.mastery("sid", spec, evaluated=[(row, "ok") for row in rows])
            self.assertEqual(mastery["n"]["historical_mastery"], "independent")
            self.assertTrue(mastery["n"]["revalidation_required"])
            self.assertEqual(subject.mastery_gaps("sid", spec, mastery)["n"]["current"], "unassessed")
