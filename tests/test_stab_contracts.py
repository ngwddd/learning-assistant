"""Protect the frozen tool contract and cross-adapter learning state."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from learning_services.application import Application
from server import call_tool, tool_listing
from store import Store


class AdapterContractTests(TestCase):
    def test_published_tool_contract(self):
        listing = tool_listing()
        digest = hashlib.sha256(json.dumps(listing, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        frozen = Path(__file__).with_name("fixtures") / "stab_mcp_digest.txt"
        self.assertEqual(len(listing), 42)
        self.assertEqual(digest, frozen.read_text().strip())

    def test_adapters_share_goal_and_resume_state(self):
        with TemporaryDirectory() as root:
            app = Application(root)
            _, opened = app.execute("goals/open", {"raw_goal": "Compare two worked examples"}, "open")
            sid = opened["session_id"]
            with closing(Store(root)) as store:
                failed, confirmed = call_tool(store, "goal_confirm", {"session_id": sid, "terminal": "Explain the difference"})
                self.assertFalse(failed, confirmed)
                failed, mcp = call_tool(store, "learning_state", {"session_id": sid})
                self.assertFalse(failed, mcp)
            _, web = app.execute("learning/state", {"session_id": sid}, None)
            self.assertEqual(web["session"]["stage"], mcp["session"]["stage"])
            self.assertEqual(web["goal"]["terminal"], "Explain the difference")
            for key in ("session_id", "next_action"):
                self.assertEqual(web[key], mcp[key])
