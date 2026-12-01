"""Extract temporary study excerpts without retaining the uploaded file."""

from base64 import b64decode
from binascii import Error as Base64Error
from io import BytesIO
from threading import BoundedSemaphore
from pathlib import PurePath
from subprocess import DEVNULL, PIPE, TimeoutExpired, run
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
    return "\n".join("".join(node.text or "" for node in row.iter(_WORD + "t"))
                     for row in root.iter(_WORD + "p"))


def _pdf_text(data):
    try:
        converted = run(["pdftotext", "-q", "-f", "1", "-l", "12", "-enc", "UTF-8",
                         "-nopgbrk", "-", "-"], input=data, stdout=PIPE, stderr=DEVNULL,
                        timeout=8, check=False)
    except FileNotFoundError as error:
        raise ToolError("E_SCHEMA", "此部署尚未安装 PDF 文本提取器") from error
    except TimeoutExpired as error:
        raise ToolError("E_SCHEMA", "PDF 读取超时，请上传较短的文档") from error
    if converted.returncode:
        raise ValueError
    return converted.stdout.decode("utf-8")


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
            text = data.decode(encoding)
    except (ValueError, KeyError, RuntimeError, BadZipFile, Base64Error, ElementTree.ParseError) as error:
        raise ToolError("E_SCHEMA", "文件无法读取，请检查格式、编码或密码保护") from error
    text = text.strip()
    if not text or "\0" in text:
        raise ToolError("E_SCHEMA", "未提取到文字。扫描件请先进行 OCR")
    return {"content": text[:EXCERPT_LIMIT], "truncated": len(text) > EXCERPT_LIMIT,
            "page_limit": 12 if suffix == ".pdf" else None}
