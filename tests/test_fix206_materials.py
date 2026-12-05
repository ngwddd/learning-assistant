"""Targeted tests for audited study-material defects."""

from base64 import b64decode, b64encode
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from learning_services.intake import extract
from errors import ToolError
from storage.knowledge import read_material, save_material
from store import Store


def upload(filename, body, encoding=None):
    return {"filename": filename, "data": b64encode(body).decode("ascii"),
            **({"encoding": encoding} if encoding else {})}


def package(parts):
    document = BytesIO()
    with ZipFile(document, "w") as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return {"filename": "lesson.docx", "data": b64encode(document.getvalue()).decode("ascii")}


class WordIntakeTests(TestCase):
    transitional = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    strict = "http://purl.oclc.org/ooxml/wordprocessingml/main"
    package_relationships = "http://schemas.openxmlformats.org/package/2006/relationships"
    relations = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
    strict_relations = "http://purl.oclc.org/ooxml/officeDocument/relationships/"

    def relationships(self, kind, path, strict=False):
        prefix = self.strict_relations if strict else self.relations
        return (f'<Relationships xmlns="{self.package_relationships}"><Relationship Id="rId1" '
                f'Type="{prefix + kind}" Target="{path}"/></Relationships>')

    def doc(self, paragraphs, strict=False):
        namespace = self.strict if strict else self.transitional
        return f'<w:document xmlns:w="{namespace}"><w:body>{paragraphs}</w:body></w:document>'

    def test_h010_s105_custom_main_and_strict_word(self):
        content = '<w:p><w:r><w:t>Classroom unit: px.</w:t></w:r></w:p>'
        for strict in (False, True):
            with self.subTest(strict=strict):
                result = extract(package({
                    "_rels/.rels": self.relationships("officeDocument", "word/lesson%20notes.xml", strict),
                    "word/document.xml": self.doc('<w:p><w:r><w:t>Not the actual shortcut</w:t></w:r></w:p>'),
                    "word/lesson notes.xml": self.doc(content, strict),
                }))
                self.assertEqual(result["content"], "Classroom unit: px.")

    def test_s004_s005_graphics_accessible_text_and_comment_notice(self):
        body = ('<w:p><w:r><w:t>See the chart:</w:t></w:r>'
                '<w:commentRangeStart w:id="1"/><w:r><w:t> Time elapsed.</w:t></w:r>'
                '<w:commentRangeEnd w:id="1"/><w:r><w:commentReference w:id="1"/></w:r></w:p>'
                '<w:p><w:r><w:drawing><wp:inline '
                'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
                '<wp:docPr id="1" name="Figure 1" descr="Temperature rises from 18 °C to 30 °C."/>'
                '</wp:inline></w:drawing></w:r></w:p>')
        result = extract(package({"word/document.xml": self.doc(body)}))
        self.assertIn("Temperature rises from 18 °C to 30 °C.", result["content"])
        self.assertEqual(result["warnings"], ["word_comments_omitted"])

    def test_s006_inherited_numbering_and_explicit_numbering_off(self):
        body = ''.join(f'<w:p><w:pPr><w:pStyle w:val="Derived"/>{off}</w:pPr>'
                       f'<w:r><w:t>{line}</w:t></w:r></w:p>'
                       for line, off in (("First", ""), ("Second", '<w:numPr><w:numId w:val="0"/></w:numPr>')))
        styles = (f'<w:styles xmlns:w="{self.transitional}"><w:style w:type="paragraph" w:styleId="Base">'
                  '<w:pPr><w:numPr><w:numId w:val="5"/></w:numPr></w:pPr></w:style>'
                  '<w:style w:type="paragraph" w:styleId="Derived"><w:basedOn w:val="Base"/></w:style></w:styles>')
        result = extract(package({"word/document.xml": self.doc(body), "word/styles.xml": styles}))
        self.assertEqual(result["content"].splitlines(), ["〔Word 自动编号〕 First", "Second"])
        self.assertEqual(result["warnings"], ["word_numbering"])


class TextIntakeTests(TestCase):
    def test_s097_ambiguous_csv_needs_an_explicit_legacy_encoding(self):
        text = "Müller,mañana\n"
        legacy = text.encode("cp1252")
        with self.assertRaisesRegex(ToolError, "文件编码无法识别"):
            extract(upload("names.csv", legacy))
        self.assertEqual(extract(upload("names.csv", legacy, "windows-1252"))["content"], text.rstrip())
        self.assertEqual(extract(upload("names.csv", text.encode("utf-8")))["content"], text.rstrip())

    def test_s098_tabular_boundaries_preserve_empty_cells(self):
        text = "\tPosition\tSpeed\r\nTime\t10\t5\r\nEnd\t\t"
        self.assertEqual(extract(upload("data.tsv", text.encode("utf-8")))["content"], text)
        self.assertEqual([len(row.split("\t")) for row in text.splitlines()], [3, 3, 3])

    def test_s084_explicit_replacement_separates_current_and_old_extract_scope(self):
        with TemporaryDirectory() as root, closing(Store(root)) as store:
            item = save_material(store.main, {"title": "Notes", "content": "Partial body",
                                              "extraction": {"truncated": True}})
            update = {"id": item["id"], "base_revision": item["revision"], "title": "Notes"}
            with self.assertRaises(ToolError):
                save_material(store.main, {**update, "content": "Partial body", "full_replacement": True})
            save_material(store.main, {**update, "content": "Final summary", "full_replacement": True})
            self.assertNotIn("extraction", read_material(store.main, item["id"]))
            self.assertTrue(read_material(store.main, item["id"], 1)["extraction"]["truncated"])

    def test_s106_crlf_LF_roundtrip_is_a_noop(self):
        with TemporaryDirectory() as root, closing(Store(root)) as store:
            content = "A,B\r\n3,4"
            item = save_material(store.main, {"title": "Lab measurements", "content": content})
            reopened = save_material(store.main, {"title": "Lab measurements", "id": item["id"],
                                                   "base_revision": 1, "content": "A,B\n3,4"})
            self.assertEqual(item, reopened)
            self.assertEqual(read_material(store.main, item["id"])["content"], content)


class CourseEvidenceTests(TestCase):
    def test_h037_image_upload_registers_evidence_but_does_not_grade(self):
        from learning_ai.prompts import to_plan
        from learning_core.assessment import record_checkpoint
        from learning_core.plans import publish_plan
        from tests.test_phase1_http import running
        from tests.test_phase2 import WebModel, expect

        model = WebModel()
        with TemporaryDirectory() as root, running(root, model) as call:
            sid = expect(call, "goals/open", {"raw_goal": "学习记账"})["session_id"]
            scope = {"session_id": sid}
            target = {**scope, "node_code": "n01"}
            expect(call, "goals/confirm", {**scope, "terminal": "做出可核对的账单", "hours_week": 2})
            candidate = model.generate("course_plan", "", {}, {}, max_output_tokens=2000).value
            candidate["bands"][0]["checkpoint"]["sensory_evidence"] = {"c1": "image"}
            workspace = Path(root) / "alpha"
            with closing(Store(workspace)) as st, st.operation():
                published = publish_plan(st, to_plan(sid, candidate, 0))
            expect(call, "learning/lesson", {**target, "completed": True})
            for task in (published["first_session"]["tasks"][0]["id"],
                         expect(call, "learning/next_exercise", target)["task_id"]):
                self.assertEqual(expect(call, "learning/submit", {**scope, "task_id": task, "answer": "15"})["result"], "ok")
            gate = expect(call, "learning/gate", scope)
            self.assertEqual(gate["checkpoint"]["sensory_evidence"], {"c1": "image"})
            request = {**scope, "band_code": "B1"}
            used = expect(call, "model/status", {})["requests"]
            expect(call, "learning/checkpoint", {**request, "submission": "按原始凭证核对两笔费用。"}, 409)
            png = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMB/axuLskAAAAASUVORK5CYII=")
            first = expect(call, "learning/checkpoint_image", {**request, "data": png})
            self.assertEqual(first, expect(call, "learning/checkpoint_image", {**request, "data": png}))
            self.assertFalse(first["confirmed"])
            self.assertEqual(expect(call, "model/status", {})["requests"], used)
            with closing(Store(workspace)) as st, st.operation():
                artifact = st.artifact_get(sid, first["artifact_id"])
                self.assertEqual(Path(artifact["path"]).read_bytes(), b64decode(png))
                self.assertNotIn("B1", st.checkpoint_results(sid))
                result = record_checkpoint(st, {**request, "submission_artifact_id": first["artifact_id"],
                    "results": [{"id": "c1", "status": "undecidable", "evidence": "图片只有一个样本像素，没有足够的可读凭证。"}]})
                self.assertEqual(result["status"], "undecidable")
