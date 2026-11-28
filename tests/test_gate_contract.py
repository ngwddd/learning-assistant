# -*- coding: utf-8 -*-
"""门合同（server._check_measure）：把「门必须可判」写成可执行的负例。

这一层不起服务、不写库，只测形状与算术 —— 编译拒绝的判定逻辑都在这里。
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402


def band(**over):
    b = {
        "code": "B1", "name": "第一段", "nodes": ["n01"], "hours": 6,
        "n_tasks": 4, "samples": 4,
        "gate": {"type": "demo", "threshold": None, "rubric": ["a", "b", "c"],
                 "measure": {
                     "checks": [{"id": "rate", "kind": "rate", "metric": "pass_rate",
                                 "op": ">=", "value": 0.9, "n_min": 4}],
                     "pass_if": "all(checks)",
                     "resample": {"seed": "auto", "n": 2}}},
    }
    b.update(over)
    return b


def checks(*items, **over):
    b = band(**over)
    b["gate"]["measure"]["checks"] = list(items)
    return b


class GateContractTest(unittest.TestCase):
    def _code(self, b):
        with self.assertRaises(server.ToolError) as ctx:
            server._check_measure(b)
        return ctx.exception.code

    def test_valid_band_returns_summary(self):
        got = server._check_measure(band())
        self.assertEqual(got["band"], "B1")
        self.assertEqual(got["checks"], 1)
        self.assertEqual(got["n_tasks"], 4)

    def test_missing_measure_is_nogate(self):
        b = band()
        b["gate"].pop("measure")
        self.assertEqual(self._code(b), "E_NOGATE")

    def test_empty_checks_is_nogate(self):
        self.assertEqual(self._code(checks()), "E_NOGATE")

    def test_missing_pass_if(self):
        b = band()
        b["gate"]["measure"].pop("pass_if")
        self.assertEqual(self._code(b), "E_SCHEMA")

    def test_missing_resample(self):
        b = band()
        b["gate"]["measure"].pop("resample")
        self.assertEqual(self._code(b), "E_SCHEMA")

    def test_n_min_over_capacity(self):
        b = band()
        b["gate"]["measure"]["checks"][0]["n_min"] = 5        # band.samples = 4
        self.assertEqual(self._code(b), "E_NOGATE")

    def test_declared_samples_restores_capacity(self):
        b = band(samples=12)
        b["gate"]["measure"]["checks"][0]["n_min"] = 12
        got = server._check_measure(b)
        self.assertEqual(got["samples"], 12)

    def test_n_min_without_samples(self):
        b = band()
        b.pop("samples")
        self.assertEqual(self._code(b), "E_SCHEMA")

    def test_samples_per_task_is_retired(self):
        b = band()
        b["gate"]["measure"]["checks"][0]["samples_per_task"] = 3
        self.assertEqual(self._code(b), "E_SCHEMA")

    def test_exact_match_is_rejected(self):
        self.assertEqual(self._code(checks(
            {"id": "c", "kind": "recompute", "metric": "cfu", "op": "exact_match"})),
            "E_SCHEMA")

    def test_fields_need_round_to(self):
        self.assertEqual(self._code(checks(
            {"id": "c", "kind": "recompute", "op": "fields",
             "fields": ["value", "unit", "round"]})), "E_SCHEMA")
        ok = server._check_measure(checks(
            {"id": "c", "kind": "recompute", "op": "fields",
             "fields": ["value", "unit", "round"], "round_to": 1}))
        self.assertEqual(ok["band"], "B1")

    def test_unknown_field_name(self):
        self.assertEqual(self._code(checks(
            {"id": "c", "kind": "recompute", "op": "fields", "fields": ["value", "colour"]})),
            "E_SCHEMA")

    def test_decision_table_needs_triples(self):
        self.assertEqual(self._code(checks(
            {"id": "t", "kind": "decision_table", "metric": "verdict",
             "op": "==", "n_min": 4})), "E_SCHEMA")
        ok = server._check_measure(checks(
            {"id": "t", "kind": "decision_table", "metric": "verdict", "op": "==",
             "triples": ["verdict", "indicator", "scheme"],
             "credit": "all_or_nothing", "n_min": 4}))
        self.assertEqual(ok["band"], "B1")

    def test_decision_table_cannot_score_partially(self):
        self.assertEqual(self._code(checks(
            {"id": "t", "kind": "decision_table", "op": "==", "n_min": 4,
             "triples": ["verdict", "indicator"], "credit": "count_verdict_only"})),
            "E_SCHEMA")

    def test_hard_fail_must_be_zero(self):
        self.assertEqual(self._code(checks(
            {"id": "h", "kind": "hard_fail", "op": "==", "value": 1})), "E_SCHEMA")

    def test_hard_fail_needs_detect(self):
        # 零容忍项没有检出方式 = 判卷者只能猜
        self.assertEqual(self._code(checks(
            {"id": "h", "kind": "hard_fail", "op": "==", "value": 0})), "E_SCHEMA")
        ok = server._check_measure(checks(
            {"id": "h", "kind": "hard_fail", "op": "==", "value": 0,
             "detect": "报告里出现「无需复检」句式就判不过"}))
        self.assertEqual(ok["band"], "B1")

    def test_decision_table_min_pass_range(self):
        base = {"id": "t", "kind": "decision_table", "op": "==", "n_min": 10,
                "triples": ["verdict", "indicator"]}
        self.assertEqual(self._code(checks(dict(base, min_pass=11), n_tasks=10, samples=10)),
                         "E_SCHEMA")
        ok = server._check_measure(checks(dict(base, min_pass=8), n_tasks=10, samples=10))
        self.assertEqual(ok["checks"], 1)

    def test_cell_equal_names_both_sides(self):
        self.assertEqual(self._code(checks(
            {"id": "c", "kind": "cell_equal", "op": "=="})), "E_SCHEMA")
        ok = server._check_measure(checks(
            {"id": "c", "kind": "cell_equal", "op": "==",
             "left": "all_units_total", "right": "incremental_total"}))
        self.assertEqual(ok["band"], "B1")

    def test_tolerance_needs_kind(self):
        self.assertEqual(self._code(checks(
            {"id": "r", "kind": "recompute", "op": ">=", "value": 0.9,
             "tolerance": 0.01})), "E_SCHEMA")
        ok = server._check_measure(checks(
            {"id": "r", "kind": "recompute", "op": ">=", "value": 0.9,
             "tolerance": 0.01, "tolerance_kind": "abs"}))
        self.assertEqual(ok["checks"], 1)

    def test_from_nodes_must_belong_to_band(self):
        self.assertEqual(self._code(checks(
            {"id": "c", "kind": "rate", "n_min": 1, "from_nodes": ["n09"]})), "E_SCHEMA")
        ok = server._check_measure(checks(
            {"id": "c", "kind": "rate", "n_min": 1, "from_nodes": ["n01"]}))
        self.assertEqual(ok["band"], "B1")

    def test_unknown_kind(self):
        self.assertEqual(self._code(checks(
            {"id": "x", "kind": "vibes", "op": "=="})), "E_SCHEMA")


if __name__ == "__main__":
    unittest.main()
