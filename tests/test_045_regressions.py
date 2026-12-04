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
    def test_rc2_equivalent_numbers_dimensions_and_card_modes(self):
        from learning_core.retention import card_duplicates, matches
        for expected, answer in (("0.5", "50%"), ("-0.5", "1/-2"), ("0.75", "¾"), ("6.25", "2.5^2")):
            with self.subTest(answer=answer):
                self.assertEqual(check_answer({"type": "numeric", "expected": expected}, answer)[0], "ok")
        self.assertEqual(check_answer({"type": "numeric", "expected": "1", "unit": "N"}, "1000 mN")[0], "ok")
        self.assertNotEqual(check_answer({"type": "numeric", "expected": "1", "unit": "N"}, "1 mA")[0], "ok")
        self.assertTrue(matches("米每秒", "m/s", "front_back"))
        self.assertFalse(matches("一百一", "101", "front_back"))
        self.assertEqual(len(card_duplicates([{"front":"fraction", "back":"1/2"}, {"front":"fraction", "back":"0.5"}])), 1)
        self.assertIsNone(corrected_inquiry("骑车转弯内倾与向心力", "支持力不提供向心力。"))

    def test_rc2_choice_sign_and_bilingual_unit_scale(self):
        from learning_contracts.review_quiz import validate_quiz
        values = ["5", "-5", "10", "-10"]
        item = {"zh": "选出向左五牛顿", "en": "Choose five newtons to the left",
                "options": [{"id": key, "zh": value, "en": value} for key, value in zip("abcd", values)],
                "correct_id": "b", "explanation_zh": "左为负", "explanation_en": "Left is negative"}
        validate_quiz([item], {}, legacy=False)
        validate_quiz([item], {}, legacy=True)
        item["options"][0].update(zh="1 mA", en="1 MA")
        with self.assertRaisesRegex(ValueError, "中英文数值选项不一致"):
            validate_quiz([item], {}, legacy=False)

    def test_rc2_word_hidden_styles_and_wrapped_cells(self):
        from io import BytesIO
        from zipfile import ZipFile
        from learning_services.intake import _word_text

        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        source = BytesIO()
        with ZipFile(source, "w") as archive:
            archive.writestr("word/styles.xml", f"""<w:styles xmlns:w="{ns}">
              <w:style w:styleId="hidden"><w:rPr><w:vanish/></w:rPr></w:style>
              <w:style w:styleId="inherited"><w:basedOn w:val="hidden"/></w:style>
            </w:styles>""")
            archive.writestr("word/document.xml", f"""<w:document xmlns:w="{ns}"><w:body><w:p>
              <w:r><w:t>Visible</w:t></w:r>
              <w:r><w:rPr><w:vanish/></w:rPr><w:t>Hidden answer A</w:t></w:r>
              <w:r><w:rPr><w:rStyle w:val="inherited"/></w:rPr><w:t>Hidden answer B</w:t></w:r>
            </w:p><w:tbl><w:sdt><w:sdtContent><w:tr><w:tc><w:p>
              <w:r><w:t>Wrapped table row</w:t></w:r>
            </w:p></w:tc></w:tr></w:sdtContent></w:sdt></w:tbl></w:body></w:document>""")
        excerpt, warnings = _word_text(source.getvalue())
        self.assertIn("Wrapped table row", excerpt)
        self.assertNotIn("Hidden answer", excerpt)
        self.assertIn("word_hidden_omitted", warnings)

    def test_reveal_survives_mode_switch_and_reopen(self):
        from datetime import timedelta
        from unittest.mock import patch

        start = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)
        with TemporaryDirectory() as root:
            with closing(Store(root)) as st, patch("learning_core.retention.now", return_value=start):
                batch = retention.import_cards(st.main, [{"front": "Term", "back": "Answer"}], "Deck", {})
                ident = retention.items(st.main, batch)[0]["id"]
                first = retention.start(st.main, ident, "forward", "quick", 0)["event_id"]
                retention.evidence(st.main, first, "reveal", {})
                st.main.commit()
            with closing(Store(root)) as st:
                for minutes, verdict in ((1, "assisted"), (17, "correct")):
                    with patch("learning_core.retention.now", return_value=start + timedelta(minutes=minutes)):
                        event = retention.start(st.main, ident, "forward", "test", 0)["event_id"]
                        self.assertNotEqual(event, first)
                        result = retention.evidence(st.main, event, "submit", {"answer": "Answer"})
                        self.assertEqual(result["verdict"], verdict)
                        if verdict == "assisted":
                            self.assertEqual(retention.statistics(st.main, batch)["independent_coverage"], 0)

    def test_feedback_exposes_equivalent_card_in_another_deck(self):
        with TemporaryDirectory() as root, closing(Store(root)) as st:
            cards = [{"front": "Capital of France", "back": "Paris"}]
            first, second = [retention.items(st.main, retention.import_cards(
                st.main, cards, title, {}))[0]["id"] for title in ("First", "Second")]
            attempt = retention.start(st.main, first, "forward", "test", 0)["event_id"]
            feedback = retention.evidence(st.main, attempt, "submit", {"answer": "Lyon"})
            self.assertEqual(feedback["answer"], "Paris")
            retry = retention.start(st.main, second, "forward", "test", 0)["event_id"]
            self.assertEqual(retention.evidence(st.main, retry, "submit", {"answer": "Paris"})["verdict"], "assisted")

    def test_future_missed_observation_preserves_planned_state(self):
        from datetime import timedelta
        from unittest.mock import patch
        from errors import ToolError
        from learning_core import cycles

        current = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)
        deadline = current + timedelta(days=2)
        with TemporaryDirectory() as root, closing(Store(root)) as st:
            plan = cycles.create(st, {"title": "Music", "goal": "Record practice", "domain": "music",
                                      "tasks": [{"title": "Chord", "due_at": deadline.isoformat(),
                                                 "minutes": 15, "recovery": "Pause if needed"}]})
            cycles.confirm(st.main, plan["cycle_id"])
            slot = cycles.inspect(st.main)["plans"][0]["cycles"][0]["tasks"][0]
            submission = {"task_id": slot["id"], "outcome": "missed"}
            with patch("learning_core.cycles.now", return_value=current):
                with self.assertRaisesRegex(ToolError, "计划时间未到"):
                    cycles.record(st.main, submission)
            after = cycles.inspect(st.main)["plans"][0]["cycles"][0]["tasks"][0]
            self.assertEqual((after["state"], after["observation"]), ("planned", None))
            with patch("learning_core.cycles.now", return_value=deadline):
                self.assertEqual(cycles.record(st.main, submission)["outcome"], "missed")

    def test_premature_historical_miss_requeues_only_once(self):
        from learning_core import cycles
        with TemporaryDirectory() as root, closing(Store(root)) as st:
            goal = "Play C"
            task = {"title": goal, "due_at": "2026-12-05T12:00:00+00:00", "minutes": 5, "recovery": "Rest"}
            plan = cycles.create(st, {"title": goal, "goal": goal, "domain": "music", "tasks": [task]})
            cycles.confirm(st.main, plan["cycle_id"])
            slot = cycles.inspect(st.main)["plans"][0]["cycles"][0]["tasks"][0]
            st.main.execute("UPDATE practice_slot SET state='missed' WHERE id=?", (slot["id"],))
            st.main.execute("INSERT INTO practice_observation VALUES (?,?,?,?)",
                            ("legacy", slot["id"], "2026-12-04T12:00:00+00:00", '{"outcome":"missed"}'))
            st.main.execute("SAVEPOINT reviewed_history")
            cycles.close(st.main, {"cycle_id": plan["cycle_id"], "feedback": "Previously reviewed"})
            note = cycles.correct_missed(st.main, slot["id"])
            self.assertEqual(note["added"], [])
            self.assertEqual(note, cycles.correct_missed(st.main, slot["id"]))
            self.assertEqual(len(cycles.inspect(st.main)["plans"][0]["cycles"][0]["changes"]), 1)
            st.main.execute("ROLLBACK TO reviewed_history")
            st.main.execute("RELEASE reviewed_history")
            first = cycles.correct_missed(st.main, slot["id"])
            self.assertEqual(first, cycles.correct_missed(st.main, slot["id"]))
            result = cycles.adjust(st.main, {"goal": goal, "cycle_id": plan["cycle_id"], "tasks": [task]})
            self.assertEqual(result["replaced"], [])
            tasks = cycles.inspect(st.main)["plans"][0]["cycles"][0]["tasks"]
            self.assertCountEqual([row["state"] for row in tasks], ["missed", "planned", "planned"])

    def test_word_style_chain_and_direct_override(self):
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        source = BytesIO()
        with ZipFile(source, "w") as archive:
            archive.writestr("word/styles.xml", f"""<w:styles xmlns:w="{ns}">
              <w:style w:styleId="base"><w:rPr><w:vertAlign w:val="superscript"/></w:rPr></w:style>
              <w:style w:styleId="power"><w:basedOn w:val="base"/></w:style>
              <w:style w:styleId="removed"><w:rPr><w:strike/></w:rPr></w:style>
              <w:style w:styleId="hidden"><w:rPr><w:vanish/></w:rPr></w:style>
            </w:styles>""")
            archive.writestr("word/document.xml", f"""<w:document xmlns:w="{ns}"><w:body>
              <w:p><w:r><w:t>3 m</w:t></w:r>
                <w:r><w:rPr><w:rStyle w:val="power"/></w:rPr><w:t>2</w:t></w:r></w:p>
              <w:p><w:r><w:rPr><w:rStyle w:val="removed"/></w:rPr><w:t>100</w:t></w:r>
                <w:r><w:rPr><w:rStyle w:val="removed"/><w:strike w:val="off"/></w:rPr><w:t>25</w:t></w:r></w:p>
              <w:p><w:r><w:rPr><w:rStyle w:val="hidden"/><w:vanish w:val="0"/></w:rPr>
                <w:t>Visible override</w:t></w:r></w:p>
              <w:p><w:r><w:rPr><w:rStyle w:val="power"/><w:strike/></w:rPr><w:t>2</w:t></w:r></w:p></w:body></w:document>""")
        excerpt, _ = intake._word_text(source.getvalue())
        self.assertEqual(excerpt.splitlines(), ["3 m²", "〔划掉：100〕25", "Visible override", "〔划掉：²〕"])

    def test_quantity_ratio_and_bounded_expressions(self):
        for expected, value in (("4", "(-2)^2"), ("-4", "-2^2"), ("1.5", "1½"), ("1000", "1*10^3")):
            self.assertEqual(check_answer({"type": "numeric", "expected": expected}, value)[0], "ok")
        self.assertEqual(check_answer({"type": "numeric", "expected": "10", "unit": "m/s"}, "36 km/h")[0], "ok")
        self.assertEqual(check_answer({"type": "numeric", "expected": "0.5", "unit": "N"}, "50% N")[0], "undecidable")

    def test_agenda_usage_does_not_include_next_day_rows(self):
        from unittest.mock import patch
        from learning_core import cycles

        current = datetime(2026, 12, 4, 18, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, closing(Store(root)) as st:
            with patch("learning_core.cycles.now", return_value=datetime(2026, 12, 5, 18, tzinfo=timezone.utc)):
                plan = cycles.create(st, {"title": "Music", "goal": "Observe", "domain": "music",
                                          "tasks": [{"title": "Chord", "due_at": "2026-12-05T01:00:00Z",
                                                     "minutes": 20, "recovery": "Pause"}]})
                cycles.confirm(st.main, plan["cycle_id"])
                task = cycles.inspect(st.main)["plans"][0]["cycles"][0]["tasks"][0]
                cycles.record(st.main, {"task_id": task["id"], "outcome": "completed",
                                        "actual_minutes": 20, "activity": "Practiced"})
            with patch("learning_core.retention.now", return_value=current):
                self.assertEqual(agenda.today(st, 0)["spent_minutes"], 0)

    def test_quiz_identity_keeps_unit_case_and_superscripts(self):
        from problem_identity import compare_questions, quiz_fingerprint

        for left, right in (("把 2 mA 换成安培", "把 2 MA 换成安培"), ("计算10³", "计算103")):
            self.assertEqual(compare_questions(left, right), "distinct")
            self.assertNotEqual(quiz_fingerprint(left), quiz_fingerprint(right))
        self.assertEqual(quiz_fingerprint("What is a table?"), quiz_fingerprint("what is a table?"))

    def test_today_override_expires_at_local_midnight(self):
        from datetime import timedelta
        from unittest.mock import patch

        current = datetime(2026, 12, 4, 14, tzinfo=timezone.utc)
        with TemporaryDirectory() as root, closing(Store(root)) as st:
            agenda.update(st.main, {"minutes": 35, "new_cards": 4})
            with patch("learning_core.retention.now", return_value=current):
                agenda.update(st.main, {"minutes": 12, "new_cards": 1, "today_only": True, "timezone_offset": 480})
                self.assertEqual(agenda.today(st, 480)["minutes"], 12)
            with patch("learning_core.retention.now", return_value=current + timedelta(hours=3)):
                self.assertEqual(agenda.today(st, 480)["minutes"], 35)

    def test_document_warnings_survive_edit_and_snapshot(self):
        with TemporaryDirectory() as root, closing(Store(root)) as st:
            initial = knowledge.save_material(st.main, {"title": "Extract", "content": "Body",
                "extraction": {"truncated": True, "warnings": ["word_header_footer", "word_style_partial"]}})
            latest = knowledge.save_material(st.main, {"id": initial["id"], "base_revision": initial["revision"],
                "title": "Extract", "content": "Body with notes", "extraction": {"truncated": False}})
            expected = {"truncated": True, "warnings": ["word_header_footer", "word_style_partial"]}
            self.assertEqual(knowledge.read_material(st.main, initial["id"], latest["revision"])["extraction"], expected)
            st.main.commit()
            snapshot = st.snapshot()["snapshot"]
            self.assertEqual(st.restore(snapshot)["scope"], "main")
            self.assertEqual(knowledge.read_material(st.main, initial["id"])["extraction"], expected)

    def test_original_quantities_compare_value_and_temperature_scale(self):
        from learning_services.review_ui import _quantities
        self.assertEqual(_quantities("0.50 V 和 20°C"), _quantities("0.5 伏 and 20 摄氏度"))
        self.assertNotEqual(_quantities("20°C"), _quantities("30°C"))
        self.assertNotEqual(_quantities("1 mA"), _quantities("1 MA"))

    def test_short_exam_and_four_week_algebra_intents(self):
        from learning_services.course import infer_intent
        self.assertEqual(infer_intent("我要限时测评，3题、5分钟"), "exam")
        self.assertEqual(infer_intent("A four-week algebra course with one exercise each day"), "learn")
        self.assertEqual(infer_intent("What is a timed test?"), "answer")
        self.assertEqual(infer_intent("What is algebra?"), "answer")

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
        self.assertIsNotNone(corrected_inquiry("课堂记录", "自行车在平路转弯时，支持力有水平分量。"))
        self.assertIsNone(corrected_inquiry("自行车在平路转弯", "只有路面倾斜时，支持力有水平分量。"))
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
