"""Extract temporary study excerpts without retaining the uploaded file."""

from base64 import b64decode
from binascii import Error as Base64Error
from io import BytesIO
from threading import BoundedSemaphore
from pathlib import Path, PurePath
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
import shutil
import sys
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from errors import ToolError

_PDF_SLOTS = BoundedSemaphore(2)
FILE_LIMIT = 1024 * 1024
ENCODED_LIMIT = 4 * ((FILE_LIMIT + 2) // 3)
EXCERPT_LIMIT = 3000
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _word_text(data):
    with ZipFile(BytesIO(data)) as book, book.open("word/document.xml") as document:
        raw = document.read(2 * FILE_LIMIT + 1)
    if len(raw) > 2 * FILE_LIMIT:
        raise ValueError
    xml = raw.decode("utf-8-sig")
    if "<!DOCTYPE" in xml:
        raise ValueError
    root = ElementTree.fromstring(xml)
    body = root.find(_WORD + "body")
    if body is None:
        body = root
    lines = []
    for element in body:
        if element.tag != _WORD + "tbl":
            lines.extend("".join(t.text or "" for t in paragraph.iter(_WORD + "t"))
                         for paragraph in ([element] if element.tag == _WORD + "p" else element.iter(_WORD + "p")))
            continue
        for index, row in enumerate(element.findall(_WORD + "tr"), 1):
            cells = []
            for cell in row.findall(_WORD + "tc"):
                cells.append(" ".join("".join(t.text or "" for t in p.iter(_WORD + "t"))
                                      for p in cell.iter(_WORD + "p")).strip().replace("|", "\\|") or "（空）")
                span = cell.find(".//" + _WORD + "gridSpan")
                if span is not None:
                    cells.extend(["（合并）"] * max(0, min(200, int(span.get(_WORD + "val", "1"))) - 1))
            lines.append("表格第 " + str(index) + " 行 | " + " | ".join(cells))
    return "\n".join(lines)


def _pdf_text(data):
    executable = shutil.which("pdftotext")
    if not executable:
        raise ToolError("E_SCHEMA", "此部署尚未安装 PDF 文本提取器")
    command = [executable, "-q", "-f", "1", "-l", "12", "-enc", "UTF-8", "-nopgbrk"]
    if sys.platform.startswith("linux"):
        # Limits apply only to the worker, without preexec_fn in the threaded HTTP process.
        launcher = (
            "import os,resource,sys;"
            "resource.setrlimit(resource.RLIMIT_AS,(268435456,268435456));"
            "resource.setrlimit(resource.RLIMIT_FSIZE,(262144,262144));"
            "os.execv(sys.argv[1],sys.argv[1:])"
        )
        command = [sys.executable, "-I", "-c", launcher, *command]
    try:
        if sys.platform == "win32":
            # Windows builds may require real input and output paths.
            with TemporaryDirectory(prefix="study-pdf-") as folder:
                source, target = (Path(folder) / name for name in ("source.pdf", "excerpt.txt"))
                source.write_bytes(data)
                converted = run([*command, str(source), str(target)], stdout=DEVNULL, stderr=DEVNULL,
                                timeout=8, check=False)
                if converted.returncode or not target.is_file() or target.stat().st_size > 262144:
                    raise ValueError("PDF exceeds extraction constraints or cannot be decoded")
                return target.read_text("utf-8")
        with TemporaryFile() as output:
            converted = run([*command, "-", "-"], input=data, stdout=output, stderr=DEVNULL, timeout=8, check=False)
            if converted.returncode or output.tell() > 262144:
                raise ValueError("PDF exceeds extraction constraints or cannot be decoded")
            output.seek(0)
            return output.read(262144).decode("utf-8")
    except TimeoutExpired as error:
        raise ToolError("E_SCHEMA", "PDF 读取超时，请上传较短的文档") from error


def extract(args):
    suffix = PurePath(args["filename"]).suffix.casefold()
    if suffix not in (".txt", ".md", ".csv", ".tsv", ".docx", ".pdf"):
        raise ToolError("E_SCHEMA", "支持 TXT、Markdown、CSV、TSV、Word DOCX 和可选中文本的 PDF")
    try:
        data = b64decode(args["data"], validate=True)
        if not 1 <= len(data) <= FILE_LIMIT:
            raise ToolError("E_SCHEMA", "每份文件最大 1 MB")
        if suffix == ".docx":
            text = _word_text(data)
        elif suffix == ".pdf":
            if not _PDF_SLOTS.acquire(blocking=False):
                raise ToolError("E_MODEL_BUSY", "文档读取正忙，请稍后重试")
            try:
                text = _pdf_text(data)
            finally:
                _PDF_SLOTS.release()
        else:
            encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            try:
                text = data.decode(encoding)
            except UnicodeDecodeError:
                if suffix not in (".csv", ".tsv") or encoding == "utf-16":
                    raise
                try:
                    text = data.decode("gb18030")
                except UnicodeDecodeError as error:
                    raise ToolError("E_SCHEMA", "表格编码无法识别，请在 Excel 另存为 CSV UTF-8 后重新上传") from error
    except (ValueError, KeyError, RuntimeError, BadZipFile, Base64Error, ElementTree.ParseError) as error:
        raise ToolError("E_SCHEMA", "文件无法读取，请检查格式、编码或密码保护") from error
    text = text.strip()
    if not text or "\0" in text:
        raise ToolError("E_SCHEMA", "未提取到文字。扫描件请先进行 OCR")
    return {"content": text[:EXCERPT_LIMIT], "truncated": len(text) > EXCERPT_LIMIT,
            "page_limit": 12 if suffix == ".pdf" else None}
