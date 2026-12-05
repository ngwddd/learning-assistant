"""Deployment HTTP boundaries and backup round-trip."""

from base64 import b64encode
from contextlib import closing
from hashlib import pbkdf2_hmac
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from learning_web.http import make_server
from pathlib import Path
from io import BytesIO
import shutil
import sqlite3
import tarfile
from zipfile import ZipFile
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from learning_web.backup import ISOLATED_MARKER, MANIFEST, backup, restore
from project_version import SERVER_VERSION
from store import Store
from tests.test_phase1_http import running


class DeploymentTest(TestCase):
    def test_readiness_requires_a_complete_initial_pass_and_recovers_after_error(self):
        import sqlite3
        from learning_web.workspace_registry import WorkspaceReadiness

        now = 0
        keys = [f"ws-{index:02}" for index in range(17)]
        broken = False

        def next_batch(after, size):
            if broken:
                raise sqlite3.OperationalError("synthetic outage")
            return [key for key in keys if key > after][:size]

        readiness = WorkspaceReadiness(lambda: True, next_batch, lambda batch: True, clock=lambda: now)
        self.assertFalse(readiness.check())
        now += 1
        self.assertTrue(readiness.check())
        now += 10
        broken = True
        self.assertFalse(readiness.check())
        broken = False
        self.assertFalse(readiness.check())
        now += 1
        self.assertTrue(readiness.check())

    def test_readiness_keeps_a_failed_batch_until_a_clean_sweep(self):
        from learning_web.workspace_registry import WorkspaceReadiness

        now = 0
        damaged = {"a"}
        pages = {"": ["a", "b"], "b": ["c"]}
        readiness = WorkspaceReadiness(lambda: True, lambda after, size: pages[after],
                                       lambda keys: not damaged.intersection(keys),
                                       clock=lambda: now, batch_size=2)
        self.assertFalse(readiness.check())
        now += 10
        self.assertFalse(readiness.check())
        damaged.clear()
        now += 10
        self.assertFalse(readiness.check())
        now += 10
        self.assertTrue(readiness.check())

    def test_word_move_superscript_nested_rows_and_footnote_marker(self):
        from learning_services.intake import extract

        document = BytesIO()
        with ZipFile(document, "w") as archive:
            archive.writestr("word/document.xml",
                             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                             '<w:body><w:p><w:moveFrom><w:r><w:t>obsolete</w:t></w:r></w:moveFrom>'
                             '<w:moveTo><w:r><w:t>non</w:t><w:noBreakHyphen/><w:t>zero 10</w:t></w:r></w:moveTo>'
                             '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>3</w:t></w:r>'
                             '<w:r><w:footnoteReference w:id="1"/></w:r></w:p>'
                             '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>outer</w:t></w:r></w:p>'
                             '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>nested</w:t></w:r></w:p></w:tc>'
                             '</w:tr></w:tbl></w:tc></w:tr></w:tbl></w:body></w:document>')
        data = extract({"filename": "notes.docx", "data": b64encode(document.getvalue()).decode("ascii")})
        self.assertIn("non\u2011zero 10³〔注释见 Word 原件〕", data["content"])
        self.assertIn("子表（第 1 行，第 1 列）", data["content"])
        self.assertNotIn("obsolete", data["content"])
        self.assertEqual(data["warnings"], ["word_notes_omitted"])

    def test_file_intake_extracts_docx_and_long_text_without_saving(self):
        document = BytesIO()
        with ZipFile(document, "w") as archive:
            archive.writestr("word/document.xml",
                             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                             '<w:p><w:r><w:t>Contour lines</w:t></w:r></w:p>'
                             '<w:p><w:r><w:t>Equal elevation</w:t></w:r></w:p></w:document>')
        with TemporaryDirectory() as folder, running(folder, None) as call:
            encoded = b64encode(document.getvalue()).decode()
            status, excerpt = call("library/extract", {"filename": "geography.docx", "data": encoded})
            self.assertEqual((status, excerpt["content"]), (200, "Contour lines\nEqual elevation"))
            status, excerpt = call("library/extract", {"filename": "long.txt",
                                                       "data": b64encode(b"text " * 15000).decode()})
            self.assertEqual((status, len(excerpt["content"]), excerpt["truncated"]), (200, 3000, True))
            self.assertEqual(call("library/extract", {"filename": "broken.docx", "data": "dGVzdA=="})[0], 400)
            self.assertEqual(call("library/list", {})[1]["items"], [])

    def test_intake_preserves_word_table_cells_and_chinese_csv(self):
        from learning_services.intake import extract

        document = BytesIO()
        with ZipFile(document, "w") as archive:
            archive.writestr("word/document.xml",
                             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                             '<w:body><w:tbl><w:tr><w:tc><w:p><w:r><w:t>项目</w:t></w:r></w:p></w:tc>'
                             '<w:tc><w:p/></w:tc><w:tc><w:p><w:r><w:t>合计</w:t></w:r></w:p></w:tc>'
                             '</w:tr></w:tbl></w:body></w:document>')
        args = {"filename": "table.docx", "data": b64encode(document.getvalue()).decode("ascii")}
        self.assertEqual(extract(args)["content"], "表格第 1 行 | 项目 | （空） | 合计")
        text = "科目,成绩\n数学,90"
        args = {"filename": "grades.csv", "data": b64encode(text.encode("gb18030")).decode("ascii"),
                "encoding": "gb18030"}
        self.assertEqual(extract(args)["content"], text)

    def test_word_equations_and_layout_are_preserved_or_flagged(self):
        from learning_services.intake import extract

        document = BytesIO()
        with ZipFile(document, "w") as archive:
            archive.writestr("word/document.xml",
                             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                             'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
                             '<w:p><w:r><w:t>Voltage</w:t><w:br/><w:t>Current</w:t><w:tab/></w:r>'
                             '<m:oMath><m:f><m:num><m:r><m:t>V</m:t></m:r></m:num>'
                             '<m:den><m:r><m:t>R</m:t></m:r></m:den></m:f></m:oMath>'
                             '<m:oMath><m:m /></m:oMath></w:p>'
                             '<w:tbl><w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr>'
                             '<w:p><w:r><w:t>Group A</w:t></w:r></w:p></w:tc></w:tr>'
                             '<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc></w:tr></w:tbl></w:document>')
        args = {"filename": "equations.docx", "data": b64encode(document.getvalue()).decode("ascii")}
        result = extract(args)
        self.assertIn("Voltage\nCurrent\t(V)/(R)", result["content"])
        self.assertIn("（同上：Group A）", result["content"])
        self.assertEqual(result["warnings"], ["word_formula_partial"])

    @skipUnless(shutil.which("pdftotext"), "requires the deployed Poppler extractor")
    def test_pdf_text_and_empty_page(self):
        def pdf(text):
            content = (f"BT /F1 14 Tf 20 120 Td ({text}) Tj ET".encode() if text else b"")
            objects = (
                b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 160] "
                b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
                f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream",
            )
            output = bytearray(b"%PDF-1.4\n")
            positions = []
            for index, value in enumerate(objects, 1):
                positions.append(len(output))
                output.extend(f"{index} 0 obj\n".encode() + value + b"\nendobj\n")
            xref = len(output)
            output.extend(b"xref\n0 6\n0000000000 65535 f \n")
            for offset in positions:
                output.extend(f"{offset:010d} 00000 n \n".encode())
            output.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
            return b64encode(output).decode()

        with TemporaryDirectory() as folder, running(folder, None) as call:
            status, result = call("library/extract", {"filename": "chapter.pdf", "data": pdf("Fixture chapter 38")})
            self.assertEqual(status, 200, result)
            self.assertEqual(result["content"], "Fixture chapter 38")
            status, result = call("library/extract", {"filename": "blank.pdf", "data": pdf("")})
            self.assertEqual(status, 400)
            self.assertIn("OCR", result["message"])

    def test_password_workspace_needs_no_token_and_uses_independent_storage(self):
        salt = b"unique-test-salt"
        secret = b"local-example-password"
        digest = pbkdf2_hmac("sha256", secret, salt, 600_000)
        with TemporaryDirectory() as folder, make_server(
            ("127.0.0.1", 0), folder, {"legacy": "a" * 40}, private_ui=True, check_storage=True,
            password_hashes={"student": salt.hex() + "$" + digest.hex()},
        ) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                basic = "Basic " + b64encode(b"student:" + secret).decode()
                headers = {"Authorization": basic, "Origin": origin, "Content-Type": "application/json",
                           "X-Study-Workspace": "student", "Idempotency-Key": "student-open",
                           "X-Study-Bootstrap": "1"}

                def call(path, data=None, **overrides):
                    request = Request(origin + path, headers={**headers, **overrides},
                                      data=None if data is None else json.dumps(data).encode())
                    with urlopen(request, timeout=5) as response:
                        content = response.read()
                        return json.loads(content) if path.startswith("/v1/") and content else content

                self.assertTrue(call("/"))
                self.assertEqual(call("/v1/auth/workspace"), {"workspace": "student"})
                with self.assertRaises(HTTPError) as denied:
                    call("/", Authorization="Basic " + b64encode(b"student:wrong").decode())
                with denied.exception as response:
                    self.assertEqual(response.code, 401)
                with self.assertRaises(HTTPError) as denied:
                    call("/v1/learning/state", {}, **{"X-Study-Workspace": "legacy"})
                with denied.exception as response:
                    self.assertEqual(response.code, 401)
                with self.assertRaises(HTTPError) as denied:
                    call("/v1/learning/state", {}, Origin="https://wrong.example")
                with denied.exception as response:
                    self.assertEqual(response.code, 403)
                session = call("/v1/goals/open", {"raw_goal": "learn geometry"})["session_id"]
                self.assertEqual(call("/v1/learning/state", {"session_id": session})["session_id"], session)
                with self.assertRaises(HTTPError) as denied:
                    call("/v1/learning/state", {"session_id": session}, Authorization="Bearer " + "a" * 40)
                with denied.exception as response:
                    self.assertEqual(response.code, 404)
                for name in ("study.db", "templates.db"):
                    self.assertTrue((Path(folder) / "student" / "data" / name).is_file())
            finally:
                server.shutdown()
                thread.join()

    def test_private_ui_requires_login_for_page_and_assets(self):
        with TemporaryDirectory() as folder, make_server(
            ("127.0.0.1", 0), folder, {"test": "a" * 40}, private_ui=True
        ) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                for path in ("/", "/?utm_source=test", "/app.js?v=1", "/versionz?probe=1"):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(origin + path, timeout=5)
                    with error.exception as response:
                        self.assertEqual(response.code, 401)
                        self.assertIn("Basic", response.headers["WWW-Authenticate"])
                    credential = b64encode(("test:" + "a" * 40).encode()).decode()
                    with urlopen(Request(origin + path, headers={"Authorization": "Basic " + credential}), timeout=5) as response:
                        self.assertEqual(response.status, 200)
                        self.assertRegex(response.headers["X-Request-ID"], r"^[0-9a-f]{32}$")
                        if path.startswith("/versionz"):
                            self.assertEqual(json.load(response), {"version": SERVER_VERSION})
                with urlopen(origin + "/healthz?probe=1", timeout=5) as response:
                    self.assertEqual(response.status, 200)
            finally:
                server.shutdown()
                thread.join()

    def test_authenticated_rate_limit_is_per_workspace_and_origin_checked_first(self):
        with TemporaryDirectory() as folder, running(folder, None, requests_per_minute=1) as call:
            args = {"raw_goal": "learn geography"}
            self.assertEqual(call("goals/open", args, origin="https://wrong.example")[0], 403)
            self.assertEqual(call("goals/open?trace=1", args, origin="https://allowed.example")[0], 200)
            status, body = call("goals/open", args)
            self.assertEqual((status, body["code"], body["retry_after_s"]), (429, "E_RATE_LIMIT", 60))
            self.assertEqual(call("goals/open", args, token="beta")[0], 200)

    def test_archive_preserves_databases_and_material(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            workspace = root / "student"
            with closing(Store(workspace)) as store:
                goal = store.session_open("learn geography", "geography")["session_id"]
                store.template_io("save", key="map", body={"skill": "contours"})
            (workspace / "notes.txt").write_text("contour lines", encoding="utf8")
            archive = backup(workspace, root / "backups")
            with tarfile.open(archive) as saved:
                self.assertEqual(set(saved.getnames()), {"data/study.db", "data/templates.db", "notes.txt", MANIFEST})
                self.assertEqual(saved.extractfile("notes.txt").read(), b"contour lines")
            with closing(Store(restore(archive, root / "recovered"))) as store:
                self.assertEqual(store.get_session(goal)["id"], goal)
                self.assertEqual(store.template_io("load", key="map")["body"], {"skill": "contours"})
            self.assertEqual((root / "recovered" / "notes.txt").read_text(encoding="utf8"), "contour lines")
            self.assertTrue((root / "recovered" / ISOLATED_MARKER).is_file())
            with self.assertRaisesRegex(ValueError, "without a model provider"):
                make_server(("127.0.0.1", 0), root, {"recovered": "a" * 40}, provider=object())
            with self.assertRaises(FileExistsError):
                restore(archive, root / "recovered")
            with self.assertRaises(ValueError):
                backup(workspace, workspace / "backups")

    def test_invalid_archive_does_not_publish_workspace(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "invalid.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                entry = tarfile.TarInfo("data/study.db")
                data = b"not a sqlite database"
                entry.size = len(data)
                tar.addfile(entry, BytesIO(data))
            with self.assertRaises(sqlite3.DatabaseError) as error:
                restore(archive, root / "recovered")
            self.assertIn("database", str(error.exception))
            self.assertFalse((root / "recovered").exists())

    def test_archive_rejects_unsafe_members_before_publish(self):
        for names in (("../outside",), ("aux.txt",), ("a.txt", "A.txt"), ("data/study.db-wal",), ("link",)):
            with self.subTest(names=names), TemporaryDirectory() as folder:
                root = Path(folder)
                archive = root / "bad.tar.gz"
                with tarfile.open(archive, "w:gz") as tar:
                    for name in names:
                        entry = tarfile.TarInfo(name)
                        if name == "link":
                            entry.type = tarfile.SYMTYPE
                            entry.linkname = "notes.txt"
                        tar.addfile(entry)
                with self.assertRaises(ValueError):
                    restore(archive, root / "recovered")
                self.assertFalse((root / "recovered").exists())
        with TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "too-many.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                tar.addfile(tarfile.TarInfo("one"))
                tar.addfile(tarfile.TarInfo("two"))
            with patch("learning_web.backup.MAX_ARCHIVE_FILES", 1), self.assertRaisesRegex(ValueError, "extraction limits"):
                restore(archive, root / "recovered")
            self.assertFalse((root / "recovered").exists())

    def test_archive_rejects_broken_learning_references(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with closing(Store(root / "student")) as store:
                with store.main:
                    store.main.execute("INSERT INTO eval(id,session_id,kind,body,created_at) VALUES (?,?,?,?,?)",
                                       ("e", "missing", "unknown", "{}", "2026-11-30"))
            archive = backup(root / "student", root / "backups")
            with self.assertRaisesRegex(ValueError, "eval"):
                restore(archive, root / "recovered")
            self.assertFalse((root / "recovered").exists())

    def test_unauthenticated_requests_use_global_budget(self):
        with TemporaryDirectory() as folder, running(folder, None, preauth_per_minute=1) as call:
            args = {"raw_goal": "learn geography"}
            self.assertEqual(call("goals/open", args, token=None)[0], 401)
            self.assertEqual(call("goals/open", args, token="beta")[0], 429)
