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
        plan["pairs"][0]["diagnostic"] = {"a": 40, "b": 65}
        digest = freeze(plan)
        metrics = report(plan,[row,other],digest,now)["adaptive_minus_baseline"]
        self.assertEqual(metrics["baseline_retention_gap_pp"],25)
        self.assertEqual(metrics["adjusted_retention_gain_pp"],25)
        self.assertIsNone(metrics["time_to_mastery_seconds"])
        other["tested_at"]="2026-01-08T00:00:00Z"
        self.assertEqual(report(plan,[row,other],digest,now)["complete_pairs"],0)

    def test_busy_model_uses_idempotent_local_recall(self):
        from storage.workspace_lock import workspace_lock
        from tests.test_phase1_http import running
        from tests.test_phase2 import WebModel, create, expect

        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            base = {**scope, "node_code": "n01"}
            view = expect(call, "learning/lesson", {**base, "activity": {"action": "view"}})["activity"]
            teach = expect(call, "learning/lesson", {**base, "activity": {"action": "teach", "revision": view["revision"]}})
            args = {**base, "activity": {"action": "recall", "revision": teach["activity"]["revision"],
                                          "answer": "先核对原始记录，再按类别累计。"}}
            with workspace_lock(Path(root)/"alpha/data/web/model.lock", timeout=0, model=True):
                result = expect(call, "learning/lesson", args, key="busy-recall")
            self.assertEqual(result["activity"]["guidance_source"], "local")
            self.assertEqual(result, expect(call, "learning/lesson", args, key="busy-recall"))

    def test_subtitle_verification_expires_independently(self):
        from learning_services.video_resources import public_entry, catalog

        entry = catalog()["math-1"]
        fresh = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        link = {"verified_at": fresh, "level": "link_verified", "content_verified_at": fresh}
        self.assertEqual(public_entry(entry, link)["content_level"], "content_verified")
        link["content_verified_at"] = None
        result = public_entry(entry, link)
        self.assertEqual(result["playback_status"], "unverified")
        self.assertIsNone(result["segment"])
        self.assertEqual(result["url"], entry["url"])

    def test_strict_crossover_uses_frozen_assignment_and_blind_scores(self):
        from scripts.phase6_crossover import assignments, score_digest, seal_observations

        def forms(offset):
            return {window: f"{offset+index:064x}" for index, window in enumerate(("immediate", "24h", "7d"))}
        plan = {"consent": True, "data": "synthetic", "protocol": "paired-v2",
                "frozen_at": "2026-01-01T00:00:00Z", "seed": "9"*32, "baseline_version": "0.3.0",
                "adaptive_version": "0.3.1", "model": "fixture", "policy": "1.0.0",
                "materials_digest": "a"*64, "rubric_digest": "b"*64, "study_minutes": 20,
                "time_tolerance_minutes": 2, "mastery_min_pct": 80,
                "pairs": [{"id": str(i), "topics": [a,b], "matching_basis": "same rubric and placement score",
                           "diagnostic": {a: 50, b: 50}, "forms": {a: forms(i*20), b: forms(i*20+3)}}
                          for i, (a,b) in enumerate((("a","b"), ("c","d")))]}
        frozen = freeze(plan)
        design = assignments(plan)
        self.assertNotEqual(design["0"]["first_arm"], design["1"]["first_arm"])
        first = design["0"]["first_arm"]
        row = {"pair": "0", "arm": first, "topic": design["0"]["arms"][first], "window": "7d",
               "started_at": "2026-01-02T00:00:00Z", "learned_at": "2026-01-02T00:20:00Z",
               "tested_at": "2026-01-09T00:20:00Z", "minutes": 20, "cost_usd": .02, "independent": True,
               "retention": [3,4], "transfer": [2,4], "external_study": "none_reported",
               "independence_basis": "observer_attestation",
               "observation_id": "1"*32, "response_digest": "c"*64}
        row["test_form"] = plan["pairs"][0]["forms"][row["topic"]]["7d"]
        now = datetime(2026,1,15,tzinfo=timezone.utc)
        observations = report(plan, [row], frozen, now)["observations"]
        self.assertIn("unreviewed", {value["status"] for value in observations})
        seal = seal_observations(plan, [row], frozen)
        row["reviews"] = [{"reviewer": str(i)*32, "blinded": True, "score_digest": score_digest(row)}
                          for i in (2,3)]
        available = report(plan, [row], frozen, now, sealed=seal)
        self.assertIn("measured", {record["status"] for record in available["observations"]})
        self.assertEqual(available["complete_pairs"], 0)
        with self.assertRaises(ValueError):
            report(plan, [{**row, "cost_usd": .03}], frozen, now, sealed=seal)
        with self.assertRaises(ValueError):
            report({**plan, "seed":"8"*32}, [row], frozen, now)

    def test_restore_distinguishes_integrity_from_source_digest(self):
        from hashlib import sha256
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with closing(Store(root/"source")):
                pass
            archive = backup(root/"source", root/"archives")
            with self.assertRaisesRegex(ValueError, "external SHA-256"):
                restore(archive, root/"invalid", expected_sha256="0"*64)
            self.assertFalse((root/"invalid").exists())
            observed = {}
            expected = sha256(archive.read_bytes()).hexdigest()
            restore(archive, root/"verified", expected_sha256=expected,
                    require_manifest=True, verification=observed)
            self.assertEqual(observed, {"integrity": "manifest_verified",
                                        "source": "external_digest_matched", "sha256": expected})

    def test_platform_contacts_are_retained_for_node(self):
        from tests.test_phase1_http import running
        from tests.test_phase2 import WebModel, create, expect

        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            target = {**scope, "node_code": "n01"}
            sid = scope["session_id"]
            expect(call, "learning/lesson", target)
            with closing(Store(Path(root)/"alpha")) as store, store.operation():
                self.assertEqual(len(store.mastery_contacts(sid)["n01"]), 1)
                active = store.path_active(sid)
            expect(call, "media/record", {**target, "path_id": active["id"], "resource_id": "math-1",
                   "action": "recall", "answer": "我的视频学习记录。"})
            with closing(Store(Path(root)/"alpha")) as store, store.operation():
                self.assertEqual(len(store.mastery_contacts(sid)["n01"]), 2)

    def test_plain_derivative_paraphrases_share_structure(self):
        from problem_identity import structure_fingerprint
        self.assertEqual(structure_fingerprint("求该函数的导数"),
                         structure_fingerprint("计算该函数的瞬时变化率"))
        self.assertNotEqual(structure_fingerprint("求该函数的导数"),
                            structure_fingerprint("求该函数的定积分"))
