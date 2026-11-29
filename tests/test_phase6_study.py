"""Independent review and privacy regressions for the local pilot workflow."""

from copy import deepcopy
import json
from unittest import TestCase

from scripts.phase6_study import PROTOCOL, RUBRICS, freeze_plan, seal_records, summarize


class StudyProtocolTest(TestCase):
    def setUp(self):
        self.learner = "1" * 32
        self.reviewers = ["2" * 32, "3" * 32]
        self.observation = "4" * 32
        self.rubrics = json.loads(RUBRICS.read_text(encoding="utf-8"))
        self.data = {"protocol": PROTOCOL, "data": "synthetic", "teaching_staff": [], "sealed_at": "2026-01-02T16:30:00Z",
                     "participants": [{"id": self.learner, "arm": "intervention", "consented": True,
                                       "withdrawn": False, "consented_at": "2026-01-01T09:00:00Z"}],
                     "reviewers": [{"id": ident} for ident in self.reviewers],
                     "observations": [{"id": self.observation, "participant": self.learner, "item": "python-filter",
                                       "window": "24h", "baseline_at": "2026-01-01T10:00:00Z",
                                       "tested_at": "2026-01-02T11:00:00Z", "exposure": "none_reported",
                                       "assisted": False, "answer": "[60, 60, 71] / []. Keep 60 and duplicates."}]}

        self.plan = {"protocol": PROTOCOL, "data": "synthetic", "frozen_at": "2026-01-01T09:30:00Z",
                     "participants": [{"id": self.learner, "arm": "intervention"}],
                     "slots": [{"id": self.observation, "participant": self.learner, "item": "python-filter",
                                "baseline_item": "python-filter-alt", "window": "24h",
                                "window_closes_at": "2026-01-02T16:00:00Z"}]}
        self.plan_digest = freeze_plan(self.plan, self.rubrics)

    def seal(self, data=None):
        return seal_records(data or self.data, self.plan, self.rubrics, self.plan_digest)

    def test_two_independent_reviews_bind_to_blinded_packet(self):
        _, cases, reviewers = self.seal()
        packet = cases[self.observation]["packet"]
        self.assertEqual(set(packet), {"id", "item", "rubric_version", "prompt", "criteria", "answer", "evidence_digest"})
        votes = [{"observation": self.observation, "reviewer": ident, "blinded": True,
                  "reviewed_at": "2026-01-02T17:00:00Z", "rubric_version": packet["rubric_version"],
                  "evidence_digest": packet["evidence_digest"], "checks": {"normal": "pass", "boundary": "pass"},
                  "reason": "Checked the two returned lists and the inclusion condition."} for ident in self.reviewers]
        group = summarize(cases, reviewers, votes[:1])["intervention"]["24h"]
        self.assertEqual(group["outcomes"]["unreviewed"], 1)
        group = summarize(cases, reviewers, votes)["intervention"]["24h"]
        self.assertEqual((group["measured"], group["outcomes"]["correct"]), (1, 1))
        disagreement = deepcopy(votes)
        disagreement[0]["checks"]["normal"] = "fail"
        disagreement[1]["checks"]["boundary"] = "fail"
        group = summarize(cases, reviewers, disagreement)["intervention"]["24h"]
        self.assertEqual((group["measured"], group["flags"]["review_disagreement"]), (0, 1))
        mutated = deepcopy(self.data)
        mutated["observations"][0]["answer"] = "Changed after scoring."
        with self.assertRaises(ValueError):
            summarize(self.seal(mutated)[1], reviewers, votes)
        with self.assertRaises(ValueError):
            summarize(cases, reviewers - {self.reviewers[0]}, votes)

    def test_withdrawal_and_multiple_exclusions(self):
        self.data["observations"][0].update(tested_at="2026-01-01T12:00:00Z", exposure="additional", assisted=True)
        _, cases, reviewers = self.seal()
        report = summarize(cases, reviewers, [])["intervention"]["24h"]
        self.assertEqual(report["flags"], {"out_of_window": 1, "additional_contact": 1, "assisted": 1, "unreviewed": 1})
        self.data["participants"][0]["withdrawn"] = True
        self.data["observations"] = []
        row = summarize(self.seal()[1], set(), [])["intervention"]["24h"]
        self.assertEqual((row["scheduled"], row["outcomes"]["withdrawn"]), (1, 1))

    def test_seal_tracks_private_fields_without_identifying_the_blind_packet(self):
        original, cases, _ = self.seal()
        for field, value in {"tested_at": "2026-01-02T10:30:00Z", "exposure": "additional", "assisted": True}.items():
            changed = deepcopy(self.data)
            changed["observations"][0][field] = value
            seal, updated, _ = self.seal(changed)
            self.assertNotEqual(seal, original)
            self.assertEqual(cases[self.observation]["packet"], updated[self.observation]["packet"])
        self.plan["participants"][0]["arm"] = "control"
        with self.assertRaisesRegex(ValueError, "changed after freezing"):
            self.seal()

    def test_omitted_observation_keeps_denominator(self):
        self.data["observations"] = []
        _, cases, reviewers = self.seal()
        group = summarize(cases, reviewers, [])["intervention"]["24h"]
        self.assertEqual((group["scheduled"], group["measured"], group["outcomes"]["missing_record"]), (1, 0, 1))
