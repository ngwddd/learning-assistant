import unittest
from tempfile import TemporaryDirectory
from tests.test_phase2 import expect, running


class MemoryFixRegression(unittest.TestCase):
    def test_reverse_prompt_exposure_across_decks_expires(self):
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch

        start = datetime(2026, 1, 10, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, running(root, None) as call:
            first = {"front": "Helsinki", "back": "Finland", "kind": "bidirectional"}
            second = {"front": "Finland", "back": "Helsinki", "kind": "bidirectional"}
            with patch("learning_clock.current", return_value=start):
                _, (visible,) = self._add(call, "First deck", [first])
                _, (tested,) = self._add(call, "Second deck", [second])
                expect(call, "memory/start", {"id": visible["id"], "direction": "forward", "mode": "quick"})
                self.assertEqual(self._recall(call, tested, "Helsinki")[1]["verdict"], "assisted")
            with patch("learning_clock.current", return_value=start + timedelta(minutes=17)):
                self.assertEqual(self._recall(call, tested, "Helsinki")[1]["verdict"], "correct")

    def _add(self, call, title, cards):
        batch = expect(call, "memory/import", {"title": title, "cards": cards})["batch"]
        return batch, expect(call, "memory/items", {"batch": batch})["items"]

    def _recall(self, call, card, answer, mode="quick"):
        event = expect(call, "memory/start", {"id": card["id"], "mode": mode, "direction": "forward"})["event_id"]
        result = expect(call, "memory/recall", {"event_id": event, "action": "submit", "answer": answer})
        return event, result

    def test_archiving_preserves_submitted_pending_review_for_restore(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            batch, (card,) = self._add(call, "Open", [{"front": "Define datum", "back": "A value", "kind": "open"}])
            event, result = self._recall(call, card, "One value")
            self.assertEqual(result["verdict"], "pending")
            expect(call, "memory/change", {"id": card["id"], "action": "archive"})
            self.assertEqual(expect(call, "memory/stats", {"batch": batch})["pending_reviews"], [])
            expect(call, "memory/review_details", {"event_id": event}, 404)
            expect(call, "memory/change", {"id": card["id"], "action": "restore"})
            self.assertEqual(expect(call, "memory/review_details", {"event_id": event})["submitted"], "One value")
            pending = expect(call, "memory/stats", {"batch": batch})["pending_reviews"]
            self.assertEqual([row["id"] for row in pending], [event])

    def test_first_independent_includes_long_term_and_limited_round_rotates(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            batch, cards = self._add(call, "Deck", [{"front": f"Card {i}", "back": f"answer {i}"} for i in range(3)])
            answers = {card["id"]: f"answer {card['front'][-1]}" for card in cards}
            expect(call, "memory/change", {"id": cards[0]["id"], "action": "promote"})
            _, result = self._recall(call, cards[0], "wrong", "long")
            self.assertEqual(result["verdict"], "miss")
            first = expect(call, "memory/stats", {"batch": batch})["first_recall"]
            self.assertEqual(first, {"correct": 0, "measured": 1})
            pending = {"batch": batch, "mode": "quick"}
            first_round = expect(call, "memory/round", pending)["queue"][:2]
            self.assertNotIn(cards[0]["id"], [row["id"] for row in first_round])
            for card in first_round:
                self._recall(call, card, answers[card["id"]])
            second_round = expect(call, "memory/round", pending)["queue"][:2]
            self.assertIn(cards[0]["id"], [row["id"] for row in second_round])
            first = expect(call, "memory/stats", {"batch": batch})["first_recall"]
            self.assertEqual(first, {"correct": 2, "measured": 3})

    def test_merge_candidates_only_return_equal_content_and_history_has_provenance(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            _, (a,) = self._add(call, "Old Deck", [{"front": "Direction", "back": "North"}])
            batch, (b,) = self._add(call, "New Deck", [{"front": "Direction", "back": "north"}])
            self._add(call, "Unrelated", [{"front": "Direction", "back": "West"}])
            candidates = expect(call, "memory/merge_candidates", {"id": a["id"]})["items"]
            self.assertEqual([row["id"] for row in candidates], [b["id"]])
            self.assertNotIn("back", candidates[0])
            prior, _ = self._recall(call, a, "West")
            expect(call, "memory/change", {"id": a["id"], "other_id": b["id"], "action": "merge"})
            stats = expect(call, "memory/stats", {"batch": batch})
            self.assertEqual([row["id"] for row in stats["events"]], [prior])
            self.assertEqual(stats["event_labels"][a["id"]]["title"], "Old Deck")
            self.assertTrue(stats["event_labels"][a["id"]]["merged"])

    def test_open_attempt_state_survives_refresh_but_can_be_abandoned(self):
        with TemporaryDirectory() as root, running(root, None) as call:
            batch, (card,) = self._add(call, "Hints", [{"front": "How much?", "back": "five", "hint": "Count the fingers"}])
            request = {"id": card["id"], "mode": "quick", "direction": "forward", "revision": card["revision"]}
            first = expect(call, "memory/start", request)["event_id"]
            expect(call, "memory/recall", {"event_id": first, "action": "hint"})
            self.assertEqual(expect(call, "memory/current_recall", {"event_id": first})["assistance"], "hint")
            expect(call, "memory/recall", {"event_id": first, "action": "abandon"})
            self.assertEqual(expect(call, "memory/current_recall", {"event_id": first}, 409)["code"], "E_RECALL_UNAVAILABLE")
            second, result = self._recall(call, card, "five")
            self.assertNotEqual(first, second)
            self.assertEqual(result["verdict"], "correct")
            item = expect(call, "memory/change", {"id": card["id"], "action": "edit", "front": "A new prompt"})
            self.assertGreater(item["revision"], card["revision"])
            self.assertEqual(expect(call, "memory/start", request, 409)["code"], "E_RECALL_UNAVAILABLE")
            old_tab = expect(call, "memory/change", {"id": card["id"], "action": "edit", "front": "How much?",
                                                     "back": "six", "base_revision": card["revision"]}, 409)
            self.assertEqual(old_tab["code"], "E_CONFLICT")

    def test_card_forecast_end_date_and_tag_only_change_keep_measured_progress(self):
        from datetime import datetime, timezone, timedelta
        from unittest.mock import patch
        t = datetime(2026, 1, 10, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, running(root, None) as call, patch("learning_clock.current", return_value=t):
            batch, (card,) = self._add(call, "Bounded", [{"front": "Capital of Peru?", "back": "Lima"}])
            self.assertEqual(self._recall(call, card, "Lima")[1]["verdict"], "correct")
            scheduled = expect(call, "memory/change", {"id": card["id"], "action": "promote",
                                                         "until": (t + timedelta(days=3)).isoformat()})
            self.assertEqual(expect(call, "agenda/today", {})["memory_due_within_7_days"], 1)
            relabeled = expect(call, "memory/change", {"id": card["id"], "action": "edit", "front": card["front"], "tag": "Week 2"})
            self.assertEqual(relabeled["revision"], card["revision"])
            self.assertEqual(relabeled["directions"], scheduled["directions"])
            self.assertEqual(expect(call, "memory/stats", {"batch": batch})["covered"], 1)

    def test_utc_and_local_task_due_times_are_compared_as_the_same_instant(self):
        from datetime import datetime, timezone, timedelta
        from pathlib import Path
        from e2e_mcp import Client
        with TemporaryDirectory() as root:
            cli = Client(Path(root))
            try:
                sid = cli.ok("session_open", {"title": "Study", "raw_goal": "Study measurement"})["session_id"]
                future = datetime.now(timezone.utc) + timedelta(hours=1)
                request = {"session_id": sid, "node_code": "n01", "kind": "review", "est_minutes": 5}
                for prompt, deadline in (("UTC future", future.isoformat().replace("+00:00", "Z")),
                                         ("Local future", future.astimezone().replace(tzinfo=None).isoformat())):
                    cli.ok("task_add", {**request, "prompt": prompt, "due_at": deadline})
                ready = cli.ok("task_add", {**request, "prompt": "Due now"})["task_id"]
                for tool in ("task_next", "day_start"):
                    self.assertEqual([row["id"] for row in cli.ok(tool, {"session_id": sid, "minutes": 30})["tasks"]],
                                     [ready])
            finally:
                cli.close()
                cli.proc.stdout.close()
                cli.proc.stderr.close()
