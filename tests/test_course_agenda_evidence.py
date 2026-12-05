"""Agenda overrides and deferred activity stay consistent across entry points."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfoNotFoundError

from errors import ToolError
from learning_core import agenda, cycles
from store import Store


class AgendaConsistency(TestCase):
    def test_offset_change_within_same_day_preserves_daily_override_only_for_that_day(self):
        noon = datetime(2026, 6, 25, 12, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, closing(Store(root)) as store:
            with patch("learning_core.retention.now", return_value=noon):
                agenda.update(store.main, {"today_only": True, "minutes": 24, "new_cards": 4, "timezone_offset": 0})
                today = agenda.today(store, 480)
                self.assertEqual((today["minutes"], today["new_cards"]), (24, 4))
            with patch("learning_core.retention.now", return_value=noon + timedelta(hours=7)):
                self.assertEqual(agenda.today(store, 480)["minutes"], 30)
                self.assertEqual(agenda.today(store, 0)["minutes"], 24)

    def test_default_utc_needs_no_iana_database(self):
        at = datetime(2026, 6, 25, 22, tzinfo=timezone.utc)
        with patch("learning_core.agenda.ZoneInfo", side_effect=ZoneInfoNotFoundError):
            self.assertEqual(agenda.day_window(at, 0, "UTC"), agenda.day_window(at, 0))
            with self.assertRaises(ToolError):
                agenda.day_window(at, 0, "Invalid/Zone")

    def test_missed_cannot_bypass_or_predate_a_defer(self):
        now = datetime(2026, 6, 25, 12, tzinfo=timezone.utc)
        until = now + timedelta(days=1)
        with TemporaryDirectory() as root, closing(Store(root)) as store:
            db = store.main
            plan = cycles.create(store, {"title": "Vocabulary", "domain": "Language", "goal": "Recall a phrase",
                "tasks": [{"title": "Read the dialogue", "minutes": 5, "due_at": (now-timedelta(hours=1)).isoformat(),
                           "recovery": "Pause for a break"}]})
            cycles.confirm(db, plan["cycle_id"])
            task = cycles.inspect(db)["plans"][0]["cycles"][0]["tasks"][0]["id"]
            with patch("learning_core.retention.now", return_value=now):
                agenda.change(db, {"task": "practice:"+task, "action": "defer", "until": until.isoformat(),
                                      "timezone_offset": 0})
            with patch("learning_core.cycles.now", return_value=now):
                with self.assertRaises(ToolError):
                    cycles.record(db, {"task_id": task, "outcome": "missed"})
            with patch("learning_core.cycles.now", return_value=until+timedelta(hours=1)):
                with self.assertRaises(ToolError):
                    cycles.record(db, {"task_id": task, "outcome": "missed", "occurred_at": now.isoformat()})
                self.assertEqual(cycles.record(db, {"task_id": task, "outcome": "missed"})["outcome"], "missed")
