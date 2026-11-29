"""Regression and first vertical-slice acceptance for 0.1.1."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from store import Store
from tests.test_phase1_http import running
from tests.test_phase2 import expect, WebModel


class Phase5Test(TestCase):
    def test_inquiry_branch_to_course_to_memory_and_back(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            first = expect(call, "knowledge/answer", {"question": "什么是复式记账？"})["knowledge_id"]
            branch = expect(call, "knowledge/answer", {"question": "如何核对一个实际账单？", "parent_id": first})["knowledge_id"]
            self.assertEqual(expect(call, "network/list", {"parent_id": first})["nodes"][0]["id"], branch)
            request = {"id": branch, "goal": "建立可核对的账单"}
            sid = expect(call, "network/course", request, key="one-conversion")["session_id"]
            self.assertEqual(expect(call, "network/course", request, key="one-conversion")["session_id"], sid)
            scope = {"session_id": sid}
            expect(call, "goals/confirm", {**scope, "terminal": request["goal"]})
            plan = expect(call, "plans/generate", scope)
            expect(call, "plans/publish", {"draft_id": plan["draft_id"]})
            sources = expect(call, "network/detail", {"id": branch})
            self.assertEqual(sources["note"]["source_status"], "unverified_model")
            self.assertEqual([entry["id"] for entry in sources["courses"]], [sid])
            card = expect(call, "memory/import", {**scope, "node_code": "n01", "knowledge_id": branch, "title": "公式",
                          "cards": [{"front": "为什么要核对？", "back": "发现遗漏"}]})
            item = expect(call, "memory/items", {"batch": card["batch"]})["items"][0]
            self.assertEqual(item["source"]["knowledge_id"], branch)
            self.assertEqual(item["source"]["session_id"], sid)
            expect(call, "memory/change", {"id": item["id"], "action": "promote"})
            back = expect(call, "knowledge/answer", {"question": "请再举一个例子", "memory_id": item["id"]})["knowledge_id"]
            self.assertEqual(expect(call, "network/detail", {"id": back})["memory"][0]["id"], item["id"])
            profile = expect(call, "profile/abilities", {})["courses"][0]
            self.assertEqual(profile["session_id"], sid)
            self.assertTrue(all(node["status"] == "unassessed" for node in profile["nodes"]))
            comparison = expect(call, "plans/compare", {**scope, "older": 1, "newer": 1})
            self.assertIn("n01", comparison["kept"])
            self.assertFalse(comparison["changed"])
            expect(call, "network/archive", {"id": branch, "archive": True})
            self.assertEqual(expect(call, "network/list", {"parent_id": first})["nodes"], [])
            self.assertEqual(expect(call, "network/list", {"parent_id": first, "include_archived": True})["nodes"][0]["id"], branch)
            with closing(Store(Path(root) / "alpha")) as store, store.operation():
                self.assertEqual(store.restore(store.snapshot()["snapshot"])["scope"], "main")
            self.assertEqual(expect(call, "network/detail", {"id": first})["note"]["id"], first)
            with TemporaryDirectory() as other_root, running(other_root, WebModel()) as other:
                expect(other, "network/detail", {"id": first}, expected=404)
                expect(other, "knowledge/answer", {"question": "Follow?", "parent_id": first}, expected=404)

    def test_latest_exposure_controls_retention_and_strict_symbols(self):
        initial = datetime(2026, 1, 1, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, patch("learning_clock.current", return_value=initial) as clock, running(root, None) as call:
            pack = expect(call, "memory/import", {"title": "Identifiers", "cards": [
                {"front": "Function's class name", "back": "Counter", "kind": "strict", "hint": "Starts with uppercase"}]})
            item = expect(call, "memory/items", {"batch": pack["batch"]})["items"][0]
            ident = item["id"]
            expect(call, "memory/change", {"id": ident, "action": "promote"})

            def start(mode):
                return expect(call, "memory/start", {"id": ident, "direction": "forward", "mode": mode})["event_id"]

            def submit(event, answer):
                return expect(call, "memory/recall", {"event_id": event, "action": "submit", "answer": answer})

            self.assertEqual(submit(start("long"), "Counter")["verdict"], "correct")
            clock.return_value += timedelta(days=31)
            quick = start("quick")
            expect(call, "memory/recall", {"event_id": quick, "action": "reveal"})
            self.assertEqual(submit(quick, "Counter")["verdict"], "assisted")
            clock.return_value += timedelta(hours=2)
            self.assertEqual(submit(start("long"), "Counter")["verdict"], "correct")
            stats = expect(call, "memory/stats", {"batch": pack["batch"]})
            self.assertEqual(stats["30d"]["measured"], 0)
            self.assertGreater(stats["events"][-1]["elapsed_s"], 30 * 86400)
            self.assertEqual(stats["events"][-1]["retention_s"], 7200)
            self.assertEqual(submit(start("test"), "counter")["verdict"], "miss")
