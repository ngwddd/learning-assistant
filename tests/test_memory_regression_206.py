import unittest
from tempfile import TemporaryDirectory
from tests.test_phase2 import expect, running


class MemoryFixRegression(unittest.TestCase):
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

