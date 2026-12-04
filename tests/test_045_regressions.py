"""Regression cases from the two v0.4.4 production reviews."""

from base64 import b64encode
from contextlib import closing
from datetime import datetime, timezone
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile
from zoneinfo import available_timezones

from answer_verification import check_answer
from learning_core import agenda, retention
from learning_services import exam_bank, intake
from storage import knowledge
from store import Store
from teaching_policy import corrected_inquiry


class ReleaseMaintenanceTests(TestCase):
    def test_exact_symbols_and_numeric_notation(self):
        for expected, answer in (("103", "10³"), ("x2", "x²"), ("H2O", "H₂O")):
            self.assertEqual(check_answer({"type": "exact", "expected": expected}, answer)[0], "fail")
        self.assertEqual(check_answer({"type": "exact", "expected": "ABC", "case_sensitive": True}, "ＡＢＣ")[0], "ok")
        for expected, answer in (("0.5", "1/2"), ("8", "2³"), ("1000", "10^3"), ("1000", "1,000")):
            self.assertEqual(check_answer({"type": "numeric", "expected": expected}, answer)[0], "ok")
        self.assertTrue(retention.matches("1 kΩ", "1000 Ω", "front_back"))
        self.assertTrue(retention.matches("一百个", "100", "front_back"))
        self.assertTrue(retention.matches("2 December", "2 december", "front_back"))
        cards = [{"front": "Current", "back": value} for value in ("1 mA", "0.001 A", "1 MA")]
        self.assertEqual(retention.card_duplicates(cards), [{"line": 2, "same_as": 1}])
        self.assertEqual(retention.unique_cards(cards), [cards[0], cards[2]])

    def test_switching_mode_and_plain_archiving_separate_study_statistics(self):
        with TemporaryDirectory() as root, closing(Store(root)) as store:
            db = store.main
            batch = retention.import_cards(db, [{"front": "First", "back": "Second"}], "Synthetic deck", {})
            ident = retention.items(db, batch)[0]["id"]
            quick = retention.start(db, ident, "forward", "quick", 0)
            retention.evidence(db, quick["event_id"], "hint", {})
            fresh = retention.start(db, ident, "forward", "test", 0)
            self.assertNotEqual(quick["event_id"], fresh["event_id"])
            self.assertEqual((fresh["mode"], fresh["assistance"]), ("test", "none"))
            retention.evidence(db, fresh["event_id"], "submit", {"answer": "Second"})
            retention.change(db, ident, "archive", {})
            statistics = retention.statistics(db, batch)
            self.assertEqual(statistics["merged_historical_events"], 0)
            self.assertEqual(statistics["archived_current_events"], 2)

    def test_exam_blank_and_legacy_teaching_are_kept_distinct(self):
        item = {"id": "one", "key": {"type": "numeric", "expected": "2"}, "prompt": "1 + 1",
                "objective": "addition", "rubric": "sum"}
        self.assertEqual(exam_bank.grade([item], {}, set())["items"][0]["mark"], "blank")
        self.assertEqual(exam_bank.grade([item], {"one": "cannot say"}, set())["items"][0]["mark"], "undecidable")
        revised = corrected_inquiry("骑车转弯内倾与向心力", "支持力可分解为水平分量。")
        self.assertIn("静摩擦", revised)
        self.assertIn("Static friction", revised)
        self.assertIsNone(corrected_inquiry("有倾角的公路弯道", "支持力可分解为水平分量。"))

    def test_fullwidth_knowledge_query_stays_accent_sensitive(self):
        with TemporaryDirectory() as root, closing(Store(root)) as store:
            ident = knowledge.record(store.main, "QA044 Élan", "Example")
            self.assertEqual(knowledge.list_notes(store.main, {"query": "ＱＡ０４４"})["nodes"][0]["id"], ident)
            self.assertEqual(knowledge.list_notes(store.main, {"query": "elan"})["nodes"], [])

    @skipUnless("America/New_York" in available_timezones(), "host IANA timezone data required")
    def test_dst_boundaries_use_the_offsets_at_each_midnight(self):
        for month, day, hours in ((3, 8, 23), (11, 1, 25)):
            observed = datetime(2026, month, day, 18, tzinfo=timezone.utc)
            local, begin, end = agenda.day_window(observed, 0, "America/New_York")
            self.assertEqual(local.day, day)
            self.assertEqual((end - begin).total_seconds(), hours * 3600)

    def test_word_preserves_nested_order_without_reading_both_alternates(self):
        document = BytesIO()
        w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        mc = "http://schemas.openxmlformats.org/markup-compatibility/2006"
        with ZipFile(document, "w") as archive:
            archive.writestr("word/document.xml", f'<w:document xmlns:w="{w}" xmlns:mc="{mc}"><w:body>'
                '<w:tbl><w:tr><w:trPr><w:gridBefore w:val="1"/></w:trPr><w:tc><w:p><w:r><w:t>前文</w:t></w:r></w:p>'
                '<w:tbl><w:tr><w:tc><w:sdt><w:sdtContent><w:p><w:r><w:t>5 mg</w:t></w:r></w:p></w:sdtContent></w:sdt></w:tc></w:tr></w:tbl>'
                '<w:p><w:r><w:t>后文</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
                '<w:p><w:r><w:rPr><w:strike/></w:rPr><w:t>10</w:t></w:r><w:r><w:t>20</w:t></w:r></w:p>'
                '<mc:AlternateContent><mc:Choice><w:p><w:r><w:t>Choice</w:t></w:r></w:p></mc:Choice>'
                '<mc:Fallback><w:p><w:r><w:t>Fallback</w:t></w:r></w:p></mc:Fallback></mc:AlternateContent>'
                '</w:body></w:document>')
            archive.writestr("word/header1.xml", "unit")
        result = intake.extract({"filename": "test.docx", "data": b64encode(document.getvalue()).decode()})
        content = result["content"]
        self.assertIn("（空） | 前文", content)
        self.assertLess(content.index("前文"), content.index("5 mg"))
        self.assertLess(content.index("5 mg"), content.index("后文"))
        self.assertIn("〔划掉：10〕20", content)
        self.assertIn("Fallback", content)
        self.assertNotIn("Choice", content)
        self.assertIn("word_header_footer", result["warnings"])
