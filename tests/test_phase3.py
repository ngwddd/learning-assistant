"""Phase 3 domain, independent evaluation, and source status regressions."""

from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from learning_core.domain import profile, strategy
from learning_web.research import read_reference
from tests.test_phase1_http import running
from tests.test_phase2 import WebModel, expect


class DomainTest(TestCase):
    def test_profiles_and_node_methods_are_independent(self):
        exam = profile({"terminal": "数学考试复习"})
        expert = profile({"terminal": "研究数学证明", "constraints": {"baseline": "已掌握定义"}})
        beginner = profile({"terminal": "研究数学证明"})
        self.assertEqual((exam["default_method"], expert["default_method"]), ("drill", "proof"))
        self.assertNotEqual(beginner["support"], expert["support"])
        labels = ("极限定义", "证明和反例", "计算题", "回忆定理")
        methods = [strategy(expert, {"code": str(index), "name": label})["method"]
                   for index, label in enumerate(labels)]
        self.assertEqual(methods, ["theory", "proof", "drill", "recall"])
        running_course = profile({"terminal": "学习跑步训练和恢复"})
        task = strategy(running_course, {"code": "r", "name": "训练观察"})
        self.assertEqual(task["execution"], "manual_record")
        self.assertIn("问答不计身体提升", task["exit_criterion"])
        self.assertEqual(profile({"terminal": "学习手工编织"})["domain"], "general")

    def course(self, call, title):
        sid = expect(call, "goals/open", {"raw_goal": title})["session_id"]
        scope = {"session_id": sid}
        expect(call, "goals/confirm", {**scope, "terminal": title})
        draft = expect(call, "plans/generate", scope)
        expect(call, "plans/publish", {"draft_id": draft["draft_id"]})
        return scope

    def test_method_change_and_independent_labs(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope = self.course(call, "数学考试")
            expect(call, "domain/method", {**scope, "node_code": "n01", "method": "proof"})
            current = expect(call, "domain/strategy", scope)
            self.assertEqual(current["nodes"]["n01"]["method"], "proof")
            self.assertEqual(current["nodes"]["n02"]["method"], "drill")
            expect(call, "domain/strategy", scope, 404, token="beta")
            answer = {**scope, "case": "alternating", "answer": {
                "bounded_by_one": True, "odd_limit": -1, "even_limit": 1,
                "rule": "finite_examples", "conclusion": "diverges"}}
            self.assertEqual(expect(call, "domain/lab", answer)["status"], "fail")
            answer["answer"]["rule"] = "same_limit_for_all_subsequences_if_convergent"
            self.assertEqual(expect(call, "domain/lab", answer)["status"], "pass")
            scope = self.course(call, "Python 编程")
            answer = {**scope, "case": "passing_scores",
                      "answer": {"outputs": [[72, 90, 60], [], [60, 61], [60, 60]]}}
            checked = expect(call, "domain/lab", answer)
            self.assertEqual((checked["status"], checked["assurance"]), ("pass", "reference_outputs"))
            answer["answer"]["outputs"][-1].pop()
            self.assertEqual(expect(call, "domain/lab", answer)["status"], "fail")

    def test_research_reads_visible_text_and_labels_metadata(self):
        def transport(url):
            if url.startswith("https://api.crossref.org/"):
                return b'{"message":{"items":[{"DOI":"10.1234/record","title":["Bibliographic result"]}]}}'
            return b"<h1>Public reference</h1><script>test case</script>"

        with patch("learning_web.research._get", side_effect=transport):
            direct = read_reference(("document", "https://docs.python.org/", "Public reference"))
            self.assertEqual(direct["status"], "direct_read")
            with TemporaryDirectory() as root, running(root, WebModel()) as call:
                scope = self.course(call, "Python 编程")
                body = {**scope, "topic": "Python testing", "depth": "R2"}
                result = expect(call, "domain/research", body)
                self.assertEqual(set(result["tracks"]), {"content", "method", "assessment"})
                self.assertEqual(result["state"], "provisional")
                assessment = result["tracks"]["assessment"]["sources"]
                self.assertEqual([item["status"] for item in assessment], ["unavailable", "metadata_only"])
                self.assertEqual(expect(call, "domain/strategy", scope)["research"], result)
