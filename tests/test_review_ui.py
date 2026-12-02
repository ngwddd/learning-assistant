from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from learning_ai.provider import Generation
from learning_services.review_ui import topic_label
from learning_web.backup import backup, restore
from store import Store
from tests.test_phase1_http import running
from tests.test_phase2 import WebModel, create, expect


class QuizModel(WebModel):
    review_calls = 0
    translation_calls = 0

    def generate(self, task, instructions, context, schema, **kwargs):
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
                "options_zh": ["结构化数据集合", "铅笔", "时钟", "天气"],
                "options_en": ["Structured data collection", "Pencil", "Clock", "Weather"],
                "correct": 0, "explanation_zh": "数据库便于管理数据。", "explanation_en": "It stores managed data."}
        return Generation({"items": [dict(item) for _ in range(3)]}, "fixture", 100, 100)


class ReviewFlowTest(TestCase):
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
            self.assertNotIn("correct", prepared["items"][0])
            self.assertEqual(expect(call, "quiz/prepare", {"id": ident}), prepared)
            self.assertEqual(model.review_calls, 1)
            option = prepared["items"][0]["options_en"].index("Structured data collection")
            answered = expect(call, "quiz/submit", {"id": ident, "index": 0, "option": option})
            self.assertEqual(answered["items"][0]["correct"], option)
            self.assertEqual(expect(call, "quiz/state", {"id": ident}), answered)
            self.assertNotIn("correct", answered["items"][1])
            expect(call, "quiz/state", {"id": ident}, 404, token="beta")

            scope, _ = create(call)
            lesson = expect(call, "quiz/lesson", {**scope, "node_code": "n01"})
            self.assertNotEqual(lesson["id"], ident)
            expect(call, "workspace/hide", {"id": ident, "kind": "inquiry"})
            expect(call, "quiz/state", {"id": ident}, 404)
            expect(call, "workspace/hide", {"id": scope["session_id"], "kind": "course"})
            history = expect(call, "workspace/recent", {})["history"]
            self.assertNotIn(scope["session_id"], {row["id"] for row in history})
            expect(call, "learning/state", scope)
            work = Path(root)
            archive = backup(work/"alpha", work/"backups")
            restore(archive, work/"restored")
            with closing(Store(work/"restored")) as store:
                self.assertEqual(store.main.execute("SELECT COUNT(*) FROM web_quiz").fetchone()[0], 2)
