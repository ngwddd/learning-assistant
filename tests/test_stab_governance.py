"""Regression checks for shared planning operations and transitive architecture rules."""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from errors import ToolError
from learning_services import planning
from scripts.baseline_imports import layer_violations
from storage.workspace import WorkspaceRepository
from storage.schema import apply_schema
from store import Store
from tests.test_store import EDGES, NODES


class GovernanceTest(TestCase):
    def test_incomplete_schema_group_rolls_back_and_can_retry(self):
        with closing(sqlite3.connect(":memory:")) as db:
            with self.assertRaises(sqlite3.OperationalError):
                apply_schema(db, "CREATE TABLE a(id); CREATE TABLE a(id);")
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(), [])
            apply_schema(db, "CREATE TABLE a(id); CREATE TABLE b(id);")
            self.assertFalse(db.in_transaction)

    def test_warm_workspace_detects_schema_change_and_legacy_cards(self):
        with TemporaryDirectory() as root:
            repository = WorkspaceRepository(root)
            with repository.open() as store, store.main:
                store.main.execute("INSERT INTO web_memory(front,back) VALUES ('Q','A')")
            with repository.open() as store:
                self.assertEqual(store.main.execute("SELECT back FROM memory_content").fetchone()[0], "A")
                with self.assertRaisesRegex(sqlite3.DatabaseError, "not authorized"):
                    store.main.execute("DROP INDEX idx_recall_long_submitted")
            with closing(Store(root)) as maintenance, maintenance.operation():
                maintenance.main.execute("DROP INDEX idx_recall_long_submitted")
            with repository.open() as store:
                self.assertIsNotNone(store.main.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='idx_recall_long_submitted'").fetchone())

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
