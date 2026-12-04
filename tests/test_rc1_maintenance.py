"""Regressions for quantity grading, Unicode search and deferred-task priority."""

from contextlib import closing
from tempfile import TemporaryDirectory
from unittest import TestCase

from answer_verification import check_answer
from learning_core import agenda, domain, retention
from storage import knowledge
from store import Store


class CandidateMaintenanceTests(TestCase):
    def test_quantity_matches_respect_scientific_prefixes_and_chinese_counts(self):
        for wrong, reference in (("1 MA", "1 mA"), ("1 MV", "1 mV"), ("三个", "2个")):
            self.assertFalse(retention.matches(wrong, reference, "front_back"))
        for actual, reference in (("0.001 A", "1 mA"), ("0.001 V", "1 mV"), ("两个", "2"),
                                  ("二个", "2个"), ("零个", "0"), ("2×10³ mV", "2 V")):
            self.assertTrue(retention.matches(actual, reference, "front_back"))
        self.assertFalse(retention.matches("2个", "两个", "strict"))
        self.assertEqual(check_answer({"type": "numeric", "expected": "2000", "unit": "V"}, "2×10³ V")[0], "ok")
        self.assertEqual(check_answer({"type": "numeric", "expected": "0.002"}, "2×10⁻³")[0], "ok")
        self.assertEqual(check_answer({"type": "numeric", "expected": "2000"}, "2×10³0")[0], "undecidable")

    def test_recall_and_grade_use_the_same_quantity_rules(self):
        for actual, reference in (("１ ｍＡ", "1 mA"), ("12毫安", "0.012 A"),
                                  ("十二个", "12"), ("10³", "1000")):
            self.assertTrue(retention.matches(actual, reference, "front_back"))
        self.assertFalse(retention.matches("103", "10³", "front_back"))
        self.assertNotEqual(check_answer({"type": "numeric", "expected": "103"}, "10³")[0], "ok")
        for actual in ("１ ｍＡ", "0.001 A", "1 毫安"):
            self.assertEqual(check_answer({"type": "numeric", "expected": "1", "unit": "mA"}, actual)[0], "ok")
        self.assertNotEqual(check_answer({"type": "numeric", "expected": "1", "unit": "mA"}, "1 MA")[0], "ok")

    def test_search_keeps_accents_and_priority_survives_pause_resume(self):
        with TemporaryDirectory() as folder, closing(Store(folder)) as store:
            ident = knowledge.record(store.main, "ÉLAN-Study", "Small example")
            self.assertEqual(knowledge.list_notes(store.main, {"query": "élan-study"})["nodes"][0]["id"], ident)
            self.assertFalse(knowledge.list_notes(store.main, {"query": "elan-study"})["nodes"])
            agenda.change(store.main, {"task": "practice-synthetic", "action": "prioritize", "priority": 4})
            agenda.change(store.main, {"task": "practice-synthetic", "action": "pause"})
            agenda.change(store.main, {"task": "practice-synthetic", "action": "resume"})
            self.assertEqual(store.main.execute("SELECT priority FROM study_agenda").fetchone()[0], 4)
        self.assertFalse(domain.practice_observation_only("英语听力", "听懂短对话"))
        self.assertFalse(domain.practice_observation_only("Python 编程", "列表筛选"))
        self.assertTrue(domain.practice_observation_only("Python 编程", "安排健身训练"))
