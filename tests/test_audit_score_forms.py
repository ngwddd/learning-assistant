"""Tests for equivalent answer notation and safe operational feedback."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from answer_verification import check_answer
from learning_web.backup import restore
from learning_services.exam_bank import bank


class AuditScoreForms(TestCase):
    def test_equivalent_and_distinct_numeric_notation(self):
        cases = [
            ("1", "", "-0^0", "fail"), ("-1", "", "-0^0", "ok"), ("1", "", "(-0)^0", "ok"),
            ("0.004", "A", "(-2)^2 mA", "ok"), ("122.5", "", "245⁄2", "ok"),
            ("20", "°C", "20 ℃", "ok"), ("68", "°F", "68 ℉", "ok"),
            ("9", "m²", "9 m^2", "ok"), ("9", "m²", "9 m₂", "undecidable"),
            ("4000", "V", "4\u2009000 V", "ok"), ("4000", "V", "4\u202f000 V", "ok"),
            ("4000", "V", "4 000 V", "ok"), ("4000", "V", "4 00 V", "undecidable"),
        ]
        for expected, unit, submitted, verdict in cases:
            key = {"type": "numeric", "expected": expected}
            if unit:
                key["unit"] = unit
            with self.subTest(answer=submitted):
                self.assertEqual(check_answer(key, submitted)[0], verdict)

    def test_restore_rejects_conflict_before_unpacking(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "existing"
            target.mkdir()
            with patch("learning_web.backup.gzip.GzipFile", side_effect=AssertionError("unexpected unpack")):
                with self.assertRaisesRegex(FileExistsError, "destination already exists"):
                    restore(Path(tmp) / "archive", target)

    def test_pronoun_case_matches_role(self):
        for word, role in (("she", "主格代词"), ("her", "宾格代词")):
            items = [p for p in bank("language", generated=True)
                     if p["family"] == "pronoun" and p["key"]["expected"] == word]
            self.assertTrue(items)
            for item in items:
                self.assertEqual(item["objective"], role)
                self.assertIn(role, item["rubric"])

    def test_smoke_uses_each_newly_assigned_loopback_port(self):
        from scripts import container_smoke as smoke
        with patch.object(smoke, "URL"), patch.object(smoke, "docker") as docker, \
             patch.object(smoke.subprocess, "check_output", side_effect=["127.0.0.1:51001", "127.0.0.1:51009"]), \
             patch.object(smoke, "request", return_value={"ok": True}):
            for port in (51001, 51009):
                smoke.start()
                self.assertEqual(smoke.URL, f"http://127.0.0.1:{port}")
                self.assertIn("127.0.0.1::8080", docker.call_args.args)

    def test_acceptance_summary_includes_all_phases(self):
        import contextlib
        import io
        import subprocess
        import verify_mvp
        def run(argv, **kwargs):
            return subprocess.CompletedProcess(argv, int("scripts/verify_phase7_local.py" in argv), "", "")
        output = io.StringIO()
        with patch.object(verify_mvp.subprocess, "run", side_effect=run) as runner, \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(verify_mvp.main())
        self.assertEqual(runner.call_count, 10)
        self.assertIn("9/10", output.getvalue())

    def test_documented_accounts_command_selects_anonymous_smoke(self):
        import shlex
        from scripts import verify_hosted_preview as probe
        doc = Path(__file__).resolve().parents[1] / "docs" / "DEPLOYMENT.md"
        command = next(line for line in doc.read_text(encoding="utf8").splitlines()
                       if line.startswith("python scripts/verify_hosted_preview.py "))
        args = shlex.split(command)[1:]
        with patch("sys.argv", args), patch.object(probe, "verify_accounts") as verify:
            probe.main()
        self.assertIsNone(verify.call_args.args[2])
        self.assertIsNone(verify.call_args.args[3])
