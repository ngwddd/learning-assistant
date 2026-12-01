from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from learning_core.domain import profile
from learning_web.backup import backup, restore, portable_parts
from scripts.phase6_crossover import freeze, report
from store import Store


class V03Tests(TestCase):
    def test_known_legacy_ledger_archive(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with closing(Store(root/"src")) as store:
                for field in ("model_reported", "policy_meta"):
                    store.main.execute(f"ALTER TABLE web_model_run DROP COLUMN {field}")
                store.main.commit()
            archive = backup(root/"src", root/"backups")
            restore(archive, root/"restored")
            with closing(sqlite3.connect(root/"restored/data/study.db")) as db:
                self.assertLessEqual({"model_reported","policy_meta"},
                                     {r[1] for r in db.execute("PRAGMA table_info(web_model_run)")})
        for invalid in ("docs/a?.txt", "docs/CON", "docs/file.", "docs/bad\x01"):
            with self.assertRaises(ValueError):
                portable_parts(invalid, set())

    def test_domain_defaults(self):
        for goal, expected in (("math","mathematics"), ("physics","science"), ("grammar","language"),
                               ("Python","programming"), ("议论文","writing"), ("跑步","running")):
            self.assertEqual(profile({"terminal": goal})["domain"], expected)

    def test_crossover_missing_and_delayed(self):
        plan = {"consent":True,"data":"synthetic","frozen_at":"2026-01-01T00:00:00Z",
                "pairs":[{"id":"p","topics":["a","b"]}]}
        digest = freeze(plan)
        now = datetime(2026,1,15,tzinfo=timezone.utc)
        self.assertIsNone(report(plan, [], digest, now)["adaptive_minus_baseline"]["transfer"])
        row = {"pair":"p","arm":"baseline","topic":"a","learned_at":"2026-01-02T00:00:00Z",
               "tested_at":"2026-01-09T00:00:00Z","independent":True,"retention":[1,2],
               "transfer":[1,2],"minutes":20,"cost_usd":0}
        other = {**row,"arm":"adaptive","topic":"b","retention":[2,2]}
        self.assertEqual(report(plan,[row,other],digest,now)["adaptive_minus_baseline"]["retention"],50)
        other["tested_at"]="2026-01-08T00:00:00Z"
        self.assertEqual(report(plan,[row,other],digest,now)["complete_pairs"],0)
