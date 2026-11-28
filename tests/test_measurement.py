"""Safety checks for the numeric checkpoint contract."""

import unittest

from errors import ToolError
from measurement import evaluate, validate_rules


class MeasurementTest(unittest.TestCase):
    def test_absolute_error_metrics_only_require_error_samples(self):
        rules = [{"id": "c1", "metric": "mean_abs_error", "max": 2},
                 {"id": "c2", "metric": "max_abs_error", "max": 2}]
        result = evaluate(rules, {"errors_by_criterion": {"c1": [-3, 0, 3], "c2": [-1, 3]}}, "artifact")
        self.assertEqual((result["c1"]["value"], result["c1"]["status"]), (2, "pass"))
        self.assertEqual((result["c2"]["value"], result["c2"]["status"]), (3, "fail"))

    def test_wrong_window_and_zero_active_time_are_inconclusive(self):
        rules = [{"id": "c1", "metric": "count", "min": 0, "window_seconds": 120},
                 {"id": "c2", "metric": "active_rate_per_minute", "min": 1}]
        result = evaluate(rules, {"duration_seconds": 100, "event_seconds": [],
                                  "active_intervals": []}, "artifact")
        self.assertTrue(all(row["status"] == "undecidable" and row["value"] is None
                            for row in result.values()))

    def test_inconsistent_intervals_are_rejected(self):
        rule = {"id": "c1", "metric": "active_fraction", "min": 0.3}
        for changes in (
            {"active_intervals": [[0, 40], [30, 50]]},
            {"active_intervals": [[0, 40]], "event_seconds": [45]},
            {"active_intervals": [[0, 50]], "event_seconds": [3, 2]},
        ):
            with self.subTest(changes=changes), self.assertRaises(ToolError):
                evaluate([rule], {"duration_seconds": 50, **changes}, "artifact")


    def test_twenty_second_gap_cannot_be_overridden_by_claimed_activity(self):
        events = [0, 10, 20, 30, 40, 50, 59.4, 80, 90, 100, 110, 120]
        rules = [{"id": "c1", "metric": "max_gap_seconds", "max": 12},
                 {"id": "c2", "metric": "active_fraction", "min": 0.9}]
        observed = {"duration_seconds": 120, "event_seconds": events}
        with self.assertRaisesRegex(ToolError, "事件流与活动区间矛盾"):
            evaluate(rules, {**observed, "active_intervals": [[0, 120]]}, "artifact")
        gap = evaluate(rules, observed, "artifact")["c1"]
        self.assertAlmostEqual(gap["value"], 20.6)
        self.assertEqual(gap["status"], "fail")
        corrected = evaluate(rules, {**observed, "active_intervals": [[0, 59.4], [80, 120]]}, "artifact")
        self.assertEqual(corrected["c1"]["status"], "fail")
        self.assertEqual(corrected["c2"]["status"], "fail")

    def test_activity_with_unbounded_event_cadence_is_inconclusive(self):
        rule = {"id": "c1", "metric": "active_fraction", "min": 0.95}
        intervals = {"duration_seconds": 12, "active_intervals": [[0, 12]]}
        observed = {**intervals, "event_seconds": [2, 5, 8, 11]}
        self.assertEqual(evaluate([rule], intervals, "artifact")["c1"]["status"], "pass")
        self.assertEqual(evaluate([rule], observed, "artifact")["c1"]["status"], "undecidable")
        explicit = {**rule, "event_gap_tolerance_seconds": 3}
        self.assertEqual(evaluate([explicit], observed, "artifact")["c1"]["status"], "pass")

    def test_nonfinite_computed_rate_cannot_pass_or_leak_into_json(self):
        rule = {"id": "c1", "metric": "active_rate_per_minute", "min": 1,
                "event_gap_tolerance_seconds": 1}
        result = evaluate([rule], {"duration_seconds": 1, "event_seconds": [0],
                                  "active_intervals": [[0, 5e-324]]}, "artifact")
        self.assertEqual((result["c1"]["status"], result["c1"]["value"]), ("undecidable", None))

    def test_invalid_rule_bounds_and_criterion_ids(self):
        valid = {"id": "c1", "metric": "active_fraction", "min": 0.3, "max": 1}
        validate_rules([valid], {"c1"})
        cases = [[valid, valid], [{**valid, "id": "c2"}], [{**valid, "min": None, "max": None}],
                 [{**valid, "min": 0.7, "max": 0.6}], [{**valid, "min": -0.1}],
                 [{**valid, "max": 1.01}]]
        for rules in cases:
            with self.subTest(rules=rules), self.assertRaises(ToolError):
                validate_rules(rules, {"c1"})


    def test_forecasts_use_distinct_denominators_and_minimum_samples(self):
        forecasts = [{"probability": probability, "observed": observed}
                     for probability, observed in [(0.8, True), (0.4, True), (0.7, False),
                                                   (0.2, False), (0.1, False)]]
        rules = [{"id": "c1", "metric": "hit_rate", "min": 0.5, "min_samples": 2},
                 {"id": "c2", "metric": "false_alarm_rate", "max": 0.4, "min_samples": 3},
                 {"id": "c3", "metric": "false_alarm_ratio", "max": 0.4},
                 {"id": "c4", "metric": "brier", "max": 1, "min_samples": 6},
                 {"id": "c5", "metric": "brier", "max": 0.2}]
        grouped = {"forecasts_by_criterion": {rule["id"]: forecasts for rule in rules}}
        results = evaluate(rules, grouped, "artifact")
        for cid, value, count, status in (("c1", 0.5, 2, "pass"), ("c2", 1/3, 3, "pass"),
                   ("c3", 0.5, 2, "fail"), ("c5", 0.188, 5, "pass")):
            self.assertAlmostEqual(results[cid]["value"], value)
            self.assertEqual((results[cid]["sample_count"], results[cid]["status"]), (count, status))
        self.assertEqual(results["c4"]["status"], "undecidable")
        self.assertEqual(evaluate(rules, grouped, "reported")["c1"]["status"], "undecidable")
        no_events = {"forecasts_by_criterion": {"c1": [item for item in forecasts if not item["observed"]]}}
        self.assertEqual(evaluate(rules, no_events, "artifact")["c1"]["sample_count"], 0)


    def test_distinct_error_groups_and_inclusive_range(self):
        rules = [{"id": "c1", "metric": "mean_abs_error", "min": 0.5, "max": 1.0},
                 {"id": "c2", "metric": "mean_abs_error", "min": 0.5, "max": 1.0}]
        for sample, expected in [(0.4, "fail"), (0.5, "pass"), (1.0, "pass"), (1.1, "fail")]:
            with self.subTest(sample=sample):
                result = evaluate(rules, {"errors_by_criterion": {"c1": [sample], "c2": [0.8]}}, "artifact")
                self.assertEqual((result["c1"]["value"], result["c1"]["status"]), (sample, expected))
                self.assertEqual((result["c2"]["value"], result["c2"]["status"]), (0.8, "pass"))
        with self.assertRaises(ToolError) as raised:
            evaluate(rules, {"errors": [0.6]}, "artifact")
        self.assertEqual(raised.exception.code, "E_SCHEMA")
