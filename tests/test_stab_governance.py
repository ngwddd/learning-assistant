"""Regression checks for shared planning operations and transitive architecture rules."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from errors import ToolError
from learning_services import planning
from scripts.baseline_imports import layer_violations
from store import Store
from tests.test_store import EDGES, NODES


class GovernanceTest(TestCase):
    def test_contract_cannot_reach_storage_through_neutral_helper(self):
        graph = {"learning_contracts.course": ["helper"], "helper": ["storage.memory"], "storage.memory": []}
        self.assertIn(("learning_contracts.course", "storage.memory"), layer_violations(graph))
        graph = {"learning_core.retention": ["storage.memory"], "storage.memory": ["sqlite3"]}
        self.assertEqual(layer_violations(graph), [])
        graph["learning_core.retention"].append("sqlite3")
        self.assertIn(("learning_core.retention", "sqlite3"), layer_violations(graph))

    def test_shared_planning_preserves_map_and_advisory_gate(self):
        with TemporaryDirectory() as root, closing(Store(Path(root))) as store:
            scope = {"session_id": store.session_open("map", "study")["session_id"]}
            self.assertFalse(planning.map_get(store, scope)["found"])
            saved = planning.map_upsert(store, {**scope, "nodes": NODES, "edges": EDGES})
            self.assertEqual(saved["nodes"], len(NODES))
            self.assertEqual(planning.map_get(store, scope)["edges"], EDGES)
            with self.assertRaises(ToolError):
                planning.gate_record(store, {**scope, "stage": "C", "dims": {"risk": 2}})
            dims = dict.fromkeys(("measurable", "feasible", "evidence", "prereq", "risk"), 4)
            gate = planning.gate_record(store, {**scope, "stage": "C", "dims": dims})
            self.assertEqual(gate["verdict"], "NOT_JUDGED")
