from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from learning_ai.provider import Generation
from learning_contracts.review_quiz import check_exact_arithmetic, validate_quiz
from learning_services.review_ui import topic_label
from learning_web.backup import backup, restore
from store import Store
from tests.test_phase1_http import running
from tests.test_phase2 import WebModel, create, expect


class QuizModel(WebModel):
    review_calls = 0
    translation_calls = 0

    def generate(self, task, instructions, context, schema, **kwargs):
        if task == "review_quiz_check":
            kwargs["on_request"]()
            return Generation({"valid": True}, "fixture", 25, 5)
        if task == "translate_inquiry":
            self.translation_calls += 1
            if kwargs.get("on_request"):
                kwargs["on_request"]()
            return Generation({"zh": "结构化数据集合", "en": "Structured data collection"}, "fixture", 100, 50)
        if task != "review_quiz":
            return super().generate(task, instructions, context, schema, **kwargs)
        self.review_calls += 1
        if kwargs.get("on_request"):
            kwargs["on_request"]()
        item = {"zh": "哪个是数据库？", "en": "Which is a database?",
                "options": [{"id": key, "zh": zh, "en": en} for key, zh, en in zip(
                    "abcd", ("结构化数据集合", "铅笔", "时钟", "天气"),
                    ("Structured data collection", "Pencil", "Clock", "Weather"))],
                "correct_id": "a", "explanation_zh": "数据库便于管理数据。", "explanation_en": "It stores managed data."}
        items = [dict(item, zh=zh, en=en) for zh, en in zip(
            ("哪个是数据库？", "哪一种能保存结构化记录？", "如何集中管理数据？"),
            ("Which is a database?", "What stores structured records?", "What helps manage data centrally?"))]
        if context.get("seen_questions"):
            items = [{**item, "zh": "课程签到记录应保存到哪里？",
                      "en": "Where would you store attendance records for a class?"}]
        return Generation({"items": items[:schema.get("properties", {}).get("items", {}).get("maxItems", 3)]},
                          "fixture", 100, 100)


class ReviewFlowTest(TestCase):
    def test_numeric_quiz_answer_has_independent_verification(self):
        item = {"zh": "计算 4 ÷ 8", "en": "Calculate 4 / 8", "correct_id": "a",
                "options": [{"id": key, "zh": value, "en": value}
                            for key, value in zip("abcd", ("0.5", "2", "4", "8"))]}
        check_exact_arithmetic([item])
        with self.assertRaisesRegex(ValueError, "基础算式"):
            check_exact_arithmetic([{**item, "correct_id": "b"}])

    def test_direct_quiz_withholds_answers_and_creates_no_answer_note(self):
        with TemporaryDirectory() as root, running(root, QuizModel()) as call:
            quiz = expect(call, "quiz/prepare", {"question": "Which concept describes stored data?", "count": 1,
                                                 "scenario": "original"})
            ident = quiz["id"]
            self.assertNotIn("correct", quiz["items"][0])
            self.assertNotIn("explanation_zh", quiz["items"][0])
            opened = expect(call, "network/open", {"id": ident})
            self.assertEqual(opened["note"]["answer"], "")
            self.assertTrue(opened["note"]["generation"]["quiz_only"])
            result = expect(call, "quiz/submit", {"id": ident, "index": 0, "option": 0})
            self.assertIn("explanation_zh", result["items"][0])
            workspace = Path(root) / "alpha"
            extracted = restore(backup(workspace, Path(root) / "archives"), Path(root) / "restored")
            self.assertEqual(extracted, Path(root) / "restored")
            with closing(Store(extracted)) as restored:
                self.assertEqual(restored.main.execute("SELECT answers FROM web_quiz WHERE note_id=?",
                                                       (ident,)).fetchone()[0], '{"0": 0}')
            with closing(Store(workspace)) as store, store.main:
                store.main.execute("UPDATE knowledge_note SET answer=? WHERE id=?", ("unexpected", ident))
            invalid = backup(workspace, Path(root) / "invalid-archives")
            with self.assertRaisesRegex(ValueError, "原题自测来源无效"):
                restore(invalid, Path(root) / "invalid-restored")

    def test_repeat_completed_variant_without_falling_back_to_original(self):
        with TemporaryDirectory() as root, running(root, QuizModel()) as call:
            quiz = expect(call, "quiz/prepare", {"question": "Database basics", "count": 1})
            ident = quiz["id"]
            expect(call, "quiz/submit", {"id": ident, "index": 0, "option": 0})
            first = expect(call, "quiz/variant", {"id": ident})["retest"]
            choice = first["items"][0]["options_en"].index("Pencil")
            expect(call, "quiz/submit", {"id": ident, "index": 0, "option": choice, "retest_id": first["id"]})
            repeated = expect(call, "quiz/retest", {"id": ident, "variant_round_id": first["id"]})["retest"]
            self.assertEqual(repeated["kind"], "variant")
            self.assertNotEqual(repeated["id"], first["id"])
            self.assertEqual(repeated["items"][0]["zh"], first["items"][0]["zh"])
            self.assertNotEqual(repeated["items"][0]["zh"], quiz["items"][0]["zh"])
            self.assertNotIn("selected", repeated["items"][0])
            self.assertNotIn("correct", repeated["items"][0])
            expect(call, "quiz/retest", {"id": ident, "variant_round_id": first["id"]}, 409)
            old = expect(call, "quiz/history", {"id": ident, "retest_id": first["id"]})
            self.assertEqual(old["items"][0]["selected"], choice)

    def test_pinned_quiz_source_survives_recovery(self):
        with TemporaryDirectory() as root, running(root, QuizModel()) as call:
            material = expect(call, "library/save", {"title": "Database notes", "content": "Database definition"})
            ref = {"id": material["id"], "revision": material["revision"]}
            quiz = expect(call, "quiz/prepare", {"question": "What is a database?", "count": 1, "material_refs": [ref]})
            self.assertTrue(quiz["variant_needs_sources"])
            expect(call, "quiz/submit", {"id": quiz["id"], "index": 0, "option": 0})
            expect(call, "quiz/variant", {"id": quiz["id"], "materials": ["unrelated"]}, expected=409)
            variant = expect(call, "quiz/variant", {"id": quiz["id"], "material_refs": [ref]})
            self.assertEqual(variant["retest"]["kind"], "variant")
            self.assertEqual(quiz["material_versions"][0]["id"], ref["id"])
            destination = restore(backup(Path(root) / "alpha", Path(root) / "archives"), Path(root) / "restored")
            with closing(Store(destination)) as store:
                frozen = json.loads(store.main.execute("SELECT generation FROM knowledge_note WHERE id=?", (quiz["id"],)).fetchone()[0])
                self.assertEqual(frozen["material_versions"], quiz["material_versions"])

    def test_quick_quiz_variant_and_stable_history_page(self):
        with TemporaryDirectory() as root, running(root, QuizModel()) as call:
            with closing(Store(Path(root) / "alpha")) as store, store.main:
                store.main.executemany("INSERT INTO knowledge_note(id,question,answer,created_at) VALUES (?,?,?,?)",
                                       [(f"note-{i:02}", "Understand databases", "Structured data", "2026-01-01")
                                        for i in range(30)])
            first = expect(call, "workspace/recent", {})
            second = expect(call, "workspace/recent", {"before_id": first["next"]})
            self.assertEqual([len(first["history"]), len(second["history"])], [25, 5])
            self.assertEqual(len({item["id"] for item in first["history"] + second["history"]}), 30)
            body = {"id": "note-00"}
            quiz = expect(call, "quiz/prepare", {**body, "count": 1})
            self.assertEqual(len(quiz["items"]), 1)
            expect(call, "quiz/submit", {**body, "index": 0, "option": 0})
            variant = expect(call, "quiz/variant", body)
            self.assertEqual(variant["retest"]["kind"], "variant")
            self.assertEqual(len(variant["retest"]["items"]), 1)
            self.assertIn("selected", variant["items"][0])
            self.assertNotIn("correct", variant["retest"]["items"][0])

    def test_correction_registry_is_pinned_to_an_exact_question(self):
        from learning_services.quiz_corrections import BUILT_INS, corrections, register
        replacement = next(iter(BUILT_INS.values()))[1]
        model = QuizModel()
        items = model.generate("review_quiz", "", {}, {}).value["items"]
        with TemporaryDirectory() as root, closing(Store(root)) as store, store.main:
            ident = "review-registered"
            store.main.execute("INSERT INTO knowledge_note (id,question,answer,created_at) VALUES (?,?,?,?)",
                               (ident, "Synthetic reference", "Example", "2026-01-01"))
            store.main.execute("INSERT INTO web_quiz (note_id,items,answers) VALUES (?,?,?)",
                               (ident, json.dumps(items), '{"0":1}'))
            duplicate = {**replacement, "options": [replacement["options"][0]] * 4}
            with self.assertRaisesRegex(ValueError, "选项"):
                register(store.main, ident, 0, "Invalid duplicate", duplicate)
            key = register(store.main, ident, 0, "Fixture correction", replacement)
            self.assertIn(key, corrections(store.main, [items[0]]))
            second = {**replacement, "zh": replacement["zh"] + "请选出水平方向的力。"}
            register(store.main, ident, 0, "Clarify direction", second)
            self.assertEqual(corrections(store.main, [items[0]])[key][1], second)
            from learning_contracts.review_quiz import item_key
            self.assertEqual(corrections(store.main, [replacement])[item_key(replacement)][1], second)
            self.assertFalse(corrections(store.main, [second]))
            self.assertEqual(store.main.execute("SELECT reason FROM quiz_erratum_history").fetchone()[0],
                             "Fixture correction")
            self.assertFalse(corrections(store.main, [{**items[0], "en": "Which normal force acts on a banked curve?"}]))
            from storage.backups import validate_workspace_snapshot
            validate_workspace_snapshot(store.main, "main")

    def test_legacy_erratum_distinguishes_exponents_after_restore(self):
        from learning_contracts.review_quiz import item_key
        from learning_services.quiz_corrections import BUILT_INS, corrections, register
        from storage.backups import validate_workspace_snapshot
        items = QuizModel().generate("review_quiz", "", {}, {}).value["items"]
        items[0]["zh"] = "计算 10³"
        other = {**items[0], "zh": "计算 103"}
        self.assertEqual(item_key(items[0], legacy=True), item_key(other, legacy=True))
        replacement = next(iter(BUILT_INS.values()))[1]
        with TemporaryDirectory() as root, closing(Store(root)) as store, store.main:
            db = store.main
            db.execute("INSERT INTO knowledge_note(id,question,answer,created_at) VALUES ('legacy','Q','A','2026-01-01')")
            db.execute("INSERT INTO web_quiz(note_id,items) VALUES ('legacy',?)", (json.dumps(items),))
            key = register(db, "legacy", 0, "first correction", replacement)
            db.execute("UPDATE quiz_erratum SET fingerprint=? WHERE fingerprint=?", (item_key(items[0], legacy=True), key))
            found = corrections(db, [items[0], other])
            self.assertEqual(set(found), {key})
            register(db, "legacy", 0, "second correction", {**replacement, "zh": replacement["zh"] + " 请说明。"})
            validate_workspace_snapshot(db, "main")
            self.assertEqual(db.execute("SELECT count(*) FROM quiz_erratum_history").fetchone()[0], 1)

    def test_retired_bicycle_question_keeps_first_choice_and_resumes_retest(self):
        model = QuizModel()
        items = model.generate("review_quiz", "", {}, {}).value["items"]
        items[0] = {
            "zh": "自行车在平路转弯时，什么提供向心力？", "en": "What provides centripetal force for a turning bicycle?",
            "options_zh": ["重力", "支持力与重力的合力", "静摩擦力", "离心力"],
            "options_en": ["Gravity", "Normal force plus weight", "Static friction", "Centrifugal force"],
            "correct": 1, "explanation_zh": "支持力有水平分量。", "explanation_en": "The normal force has a horizontal component.",
        }
        with TemporaryDirectory() as root:
            ident = "old-bicycle"
            work = Path(root)
            with running(root, model) as call:
                with closing(Store(work / "alpha")) as store, store.main:
                    store.main.execute("INSERT INTO knowledge_note(id,question,answer,created_at) VALUES (?,?,?,?)",
                                       (ident, "骑车转弯内倾与向心力", "旧讲解", "2026-01-01"))
                    store.main.execute("INSERT INTO web_quiz(note_id,items,answers) VALUES (?,?,?)",
                                       (ident, json.dumps(items), '{"0":1,"1":0,"2":0}'))
                request = {"id": ident}
                original = expect(call, "quiz/state", request)["items"][0]
                self.assertTrue(original["retired"])
                self.assertEqual(original["selected"], 1)
                self.assertNotIn("correct", original)
                self.assertIn("静摩擦", original["explanation_zh"])
                retest = expect(call, "quiz/retest", request)["retest"]
                self.assertNotIn("correct", retest["items"][0])
                choice = retest["items"][0]["options_en"].index("Static friction")
                replay = expect(call, "quiz/submit", {**request, "retest_id": retest["id"], "index": 0, "option": choice})
                self.assertEqual(replay["retest"]["items"][0]["correct"], choice)
                self.assertEqual(replay["items"][0]["selected"], 1)
                self.assertEqual(expect(call, "quiz/retest", request)["retest"], replay["retest"])
            with running(root, model) as call:
                self.assertEqual(expect(call, "quiz/state", {"id": ident}), replay)
                expect(call, "quiz/state", {"id": ident}, 404, token="beta")
            archive = backup(work / "alpha", work / "backups")
            restore(archive, work / "restored")
            with closing(Store(work / "restored")) as store:
                self.assertEqual(json.loads(store.main.execute(
                    "SELECT answers FROM web_quiz_retest").fetchone()[0]), {"0": choice})

    def test_answer_to_saved_draft_restore_publish_and_discard(self):
        with TemporaryDirectory() as root, running(root, QuizModel()) as call:
            note = expect(call, "knowledge/answer", {"question": "Learning from a question"})["knowledge_id"]
            args = {"id": note, "goal": "Learn to keep records"}
            sid = expect(call, "network/course", args, key="one-course")["session_id"]
            self.assertEqual(expect(call, "network/course", args, key="one-course")["session_id"], sid)
            scope = {"session_id": sid}
            expect(call, "goals/confirm", {**scope, "terminal": args["goal"]})
            draft = expect(call, "plans/generate", scope, key="one-draft")
            saved = expect(call, "learning/state", scope)["draft"]
            self.assertEqual((saved["draft_id"], saved["outline"]), (draft["draft_id"], draft["outline"]))
            self.assertEqual(expect(call, "workspace/recent", {})["pending_course"]["id"], sid)
            expect(call, "learning/state", scope, 404, token="beta")
            expect(call, "workspace/discard_draft", {"id": sid})
            expect(call, "plans/publish", {"draft_id": draft["draft_id"]}, 404)
            expect(call, "plans/generate", scope, 404)
            self.assertIsNone(expect(call, "workspace/recent", {})["pending_course"])
            started, _ = create(call)
            expect(call, "workspace/discard_draft", {"id": started["session_id"]}, 409)

    def test_history_quiz_resume_and_hide(self):
        model = QuizModel()
        with TemporaryDirectory() as root, running(root, model) as call:
            question = "database是什么？"
            self.assertEqual(topic_label(question), "database")
            ident = expect(call, "knowledge/answer", {"question": question})["knowledge_id"]
            self.assertEqual(expect(call, "workspace/recent", {})["history"][0]["title"], "database")
            localized = expect(call, "network/translate", {"id": ident})["answer"]
            self.assertIn("<<EN>>", localized)
            self.assertEqual(expect(call, "network/open", {"id": ident})["localized_answer"], localized)
            expect(call, "network/translate", {"id": ident})
            self.assertEqual(model.translation_calls, 1)
            prepared = expect(call, "quiz/prepare", {"id": ident})
            self.assertEqual(len(prepared["items"]), 3)
            history = expect(call, "workspace/recent", {})["history"]
            self.assertEqual(next(row["mode"] for row in history if row["id"] == ident), "memory")
            self.assertNotIn("correct", prepared["items"][0])
            self.assertEqual(expect(call, "quiz/prepare", {"id": ident}), prepared)
            self.assertEqual(model.review_calls, 1)
            option = prepared["items"][0]["options_en"].index("Structured data collection")
            answered = expect(call, "quiz/submit", {"id": ident, "index": 0, "option": option})
            self.assertEqual(answered["items"][0]["correct"], option)
            self.assertEqual(answered["items"][0]["options_zh"][option], "结构化数据集合")
            choice = {"id": ident, "index": 0, "option": option}
            self.assertEqual(expect(call, "quiz/submit", choice), answered)
            conflict = expect(call, "quiz/submit", {**choice, "option": (option + 1) % 4}, 409)
            self.assertEqual(conflict["code"], "E_CONFLICT")
            self.assertEqual(expect(call, "quiz/state", {"id": ident}), answered)
            self.assertNotIn("correct", answered["items"][1])
            expect(call, "quiz/state", {"id": ident}, 404, token="beta")

            scope, _ = create(call)
            lesson = expect(call, "quiz/lesson", {**scope, "node_code": "n01"})
            self.assertNotEqual(lesson["id"], ident)
            expect(call, "quiz/submit", {"id": lesson["id"], "index": 0, "option": 0})
            expect(call, "workspace/hide", {"id": ident, "kind": "inquiry"})
            expect(call, "quiz/state", {"id": ident})
            self.assertFalse(expect(call, "network/open", {"id": ident})["note"]["archived"])
            expect(call, "workspace/hide", {"id": scope["session_id"], "kind": "course"})
            history = expect(call, "workspace/recent", {})["history"]
            hidden = {row["id"] for row in history}
            self.assertNotIn(ident, hidden)
            self.assertNotIn(scope["session_id"], hidden)
            expect(call, "learning/state", scope)
            work = Path(root)
            archive = backup(work/"alpha", work/"backups")
            restore(archive, work/"restored")
            with closing(Store(work/"restored")) as store:
                self.assertEqual(store.main.execute("SELECT COUNT(*) FROM web_quiz").fetchone()[0], 2)

    def test_quiz_rejects_normalized_duplicates_and_invalid_archive(self):
        model = QuizModel()
        items = model.generate("review_quiz", "", {}, {}).value["items"]
        items[0]["en"] = "Ｃhoose a table?"
        items[1]["en"] = "Choose a table！"
        with self.assertRaises(ValueError):
            validate_quiz(items, {}, legacy=False)
        items[0]["en"], items[1]["en"] = "Choose a database", "Choose a table"
        with self.assertRaises(ValueError):
            validate_quiz(items, {"0": 4}, legacy=False)
        with TemporaryDirectory() as root, closing(Store(root)) as store:
            ident = store.main.execute("INSERT INTO knowledge_note (id, question, answer, created_at) "
                                       "VALUES ('quiz-note', 'question', 'answer', '2026-01-01') RETURNING id").fetchone()[0]
            store.main.execute("INSERT INTO web_quiz (note_id,items) VALUES (?,?)", (ident, "{broken"))
            from storage.backups import validate_workspace_snapshot
            with self.assertRaisesRegex(ValueError, "复习题"):
                validate_workspace_snapshot(store.main, "main")

    def test_course_explanation_after_grading_and_distinct_retry(self):
        class RetryModel(WebModel):
            def generate(self, task, instructions, context, schema, **kwargs):
                if task == "practice_question":
                    self.retry_context = context["previous_exercise"]
                    if kwargs.get("on_request"):
                        kwargs["on_request"]()
                    return Generation({"prompt": self.retry_prompt, "reference": "把两项金额分开，再相加。",
                                       "hints": ["分别定位费用", "把两项相加", "用分项复核合计"],
                                       "answer_type": "numeric", "expected": "13", "minutes": 2, "unit": "",
                                       "criteria": [{"text": "合计金额正确", "kind": "result"}]}, "fixture", 50, 25)
                return super().generate(task, instructions, context, schema, **kwargs)

        model = RetryModel()
        with TemporaryDirectory() as root, running(root, model) as call:
            course, published = create(call)
            lesson = {**course, "node_code": "n01"}
            exercise = published["first_session"]["tasks"][0]
            scope = {**course, "task_id": exercise["id"]}
            self.assertEqual(expect(call, "learning/state", course)["completed_lessons"], [])
            expect(call, "learning/explain", scope, 409)
            extra = expect(call, "learning/lesson_help", lesson)
            self.assertTrue(extra["answer"])
            self.assertEqual(expect(call, "learning/state", course)["completed_lessons"], [])
            expect(call, "learning/explain", scope, 404, token="beta")
            expect(call, "learning/lesson", {**lesson, "completed": True})
            self.assertEqual(expect(call, "learning/state", course)["completed_lessons"], ["n01"])
            self.assertEqual(expect(call, "learning/submit", {**scope, "answer": "3"})["result"], "fail")
            feedback = expect(call, "learning/explain", scope)
            self.assertIn("15", feedback["answer"])
            request = {**lesson, "retry_task_id": exercise["id"]}
            model.retry_prompt = exercise["prompt"]
            expect(call, "learning/next_exercise", request, 502)
            model.retry_prompt = "分别为六元水费和七元电费填写金额，核对账簿内二者合计。"
            new = expect(call, "learning/next_exercise", request)
            self.assertNotEqual(new["task_id"], exercise["id"])
            self.assertEqual(model.retry_context["verdict"], "fail")
