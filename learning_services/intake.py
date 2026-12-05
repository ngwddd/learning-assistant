"""Extract temporary study excerpts without retaining the uploaded file."""

from base64 import b64decode
from binascii import Error as Base64Error
from io import BytesIO
from threading import BoundedSemaphore
from pathlib import Path, PurePath
from posixpath import dirname, join, normpath
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
import shutil
import sys
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from errors import ToolError

_PDF_SLOTS = BoundedSemaphore(2)
FILE_LIMIT = 1024 * 1024
ENCODED_LIMIT = 4 * ((FILE_LIMIT + 2) // 3)
EXCERPT_LIMIT = 3000
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MATH = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_OP_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_STRICT_NAMESPACES = {
    "{http://purl.oclc.org/ooxml/wordprocessingml/main}": _WORD,
    "{http://purl.oclc.org/ooxml/officeDocument/math}": _MATH,
    "{http://purl.oclc.org/ooxml/drawingml/wordprocessingDrawing}":
        "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}",
}
_REL_TYPES = ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/",
              "http://purl.oclc.org/ooxml/officeDocument/relationships/")
_WORD_SPACING = {"br": "\n", "cr": "\n", "tab": "\t", "noBreakHyphen": "\u2011"}
_SUPER = str.maketrans("0123456789+-()", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁽⁾")
_SUB = str.maketrans("0123456789+-()", "₀₁₂₃₄₅₆₇₈₉₊₋₍₎")


def _word_paragraph(paragraph, warnings):
    content = "".join(_word_run(child, warnings) for child in paragraph)
    numbering = paragraph.find(_WORD + "pPr/" + _WORD + "numPr")
    num_id = numbering.find(_WORD + "numId") if numbering is not None else None
    if numbering is not None and (num_id is None or num_id.get(_WORD + "val") != "0"):
        warnings.add("word_numbering")
        return "〔Word 自动编号〕 " + content
    return content


def _word_branch(element):
    fallback = element.find(_MC + "Fallback")
    return fallback if fallback is not None else element.find(_MC + "Choice")


def _word_run(element, warnings, depth=0):
    if depth > 48:
        raise ValueError("Word document nesting exceeds extraction limit")
    name = element.tag.split("}", 1)[-1]
    if element.tag == _MC + "AlternateContent":
        branch = _word_branch(element)
        return _word_run(branch, warnings, depth + 1) if branch is not None else ""
    if element.tag in (_WORD + "t", _MATH + "t"):
        return element.text or ""
    if element.tag == _WORD + name and name in _WORD_SPACING:
        return _WORD_SPACING[name]
    if element.tag in (_WORD + "moveFrom", _WORD + "del"):
        return ""
    if element.tag in (_WORD + "footnoteReference", _WORD + "endnoteReference"):
        warnings.add("word_notes_omitted")
        return "〔注释见 Word 原件〕"
    if element.tag in (_WORD + "commentRangeStart", _WORD + "commentReference"):
        warnings.add("word_comments_omitted")
        return ""
    if element.tag == _WORD + "drawing":
        description = next((str(value).strip() for part in element.iter()
                            if part.tag.endswith("}docPr")
                            for value in (part.get("descr"), part.get("title")) if value and value.strip()), "")
        if description:
            return "〔图示说明：" + description + "〕"
    if element.tag == _WORD + "sym":
        warnings.add("word_symbol_omitted")
        return "〔符号见 Word 原件〕"
    if element.tag in (_WORD + "fldSimple", _WORD + "instrText"):
        field = element.get(_WORD + "instr", "") if element.tag.endswith("fldSimple") else element.text or ""
        if "HYPERLINK" in field.upper():
            warnings.add("word_links_omitted")
            label = "".join(_word_run(child, warnings, depth + 1) for child in element)
            return label + "〔链接见 Word 原件〕"
    if element.tag == _WORD + "txbxContent":
        warnings.add("word_text_box")
        parts = (_word_run(part, warnings, depth + 1).strip() for part in element if part.tag == _WORD + "p")
        return "\n〔Word 文本框〕 " + " / ".join(filter(None, parts)) + "\n"
    if element.tag == _WORD + "hyperlink" and element.attrib:
        warnings.add("word_links_omitted")
        return "".join(_word_run(child, warnings, depth + 1) for child in element) + "〔链接见 Word 原件〕"
    if element.tag == _WORD + "r":
        properties = element.find(_WORD + "rPr")
        formats = _run_properties(properties)
        struck = _on(formats, "strike") or _on(formats, "dstrike")
        vertical = formats.get(_WORD + "vertAlign")
        value = "".join(_word_run(child, warnings, depth + 1) for child in element if child is not properties)
        if value and vertical in ("superscript", "subscript"):
            if all(char in "0123456789+-()" for char in value):
                value = value.translate(_SUPER if vertical == "superscript" else _SUB)
            else:
                value = ("^(" if vertical == "superscript" else "_(") + value + ")"
        return "〔划掉：" + value + "〕" if struck and value else value
    if element.tag.startswith(_MATH):
        if name.endswith("Pr"):
            return ""
        if name in ("f", "sSup", "sSub"):
            left, right, operator = {"f": ("num", "den", "/"), "sSup": ("e", "sup", "^"),
                                     "sSub": ("e", "sub", "_")}[name]
            parts = [element.find(_MATH + field) for field in (left, right)]
            if all(part is not None for part in parts):
                first, second = (_word_run(part, warnings, depth + 1) for part in parts)
                return f"({first}){operator}({second})"
        if name not in ("oMath", "oMathPara", "r", "num", "den", "e", "sup", "sub"):
            warnings.add("word_formula_partial")
            return "〔Word 公式未完整提取〕"
    return "".join(_word_run(child, warnings, depth + 1) for child in element)


def _word_children(parent, tag):
    wrappers = {_WORD + name for name in ("sdt", "sdtContent", "customXml", "ins", "moveTo")}
    expected = _WORD + tag
    stack = [iter(parent)]
    while stack:
        child = next(stack[-1], None)
        if child is None:
            stack.pop()
        elif child.tag == expected:
            yield child
        elif child.tag in wrappers:
            if len(stack) >= 48:
                raise ValueError("Word table wrapper nesting exceeds extraction limit")
            stack.append(iter(child))


def _word_rows(table, cell_content, prefix="表格第 "):
    merged = {}
    for index, row in enumerate(_word_children(table, "tr"), 1):
        before = row.find(_WORD + "trPr/" + _WORD + "gridBefore")
        blanks = min(200, max(0, int(before.get(_WORD + "val", "0")))) if before is not None else 0
        cells = ["（空）"] * blanks
        next_merged = {}
        for cell in _word_children(row, "tc"):
            column = len(cells)
            pieces = list(cell_content(cell, index, column + 1))
            content = " / ".join(pieces).strip().replace("|", "\\|").replace("\n", " / ") or "（空）"
            span = cell.find(_WORD + "tcPr/" + _WORD + "gridSpan")
            width = 1 if span is None else max(1, min(200, int(span.get(_WORD + "val", "1"))))
            vertical = cell.find(_WORD + "tcPr/" + _WORD + "vMerge")
            if vertical is not None:
                if vertical.get(_WORD + "val") == "restart":
                    next_merged[column] = content
                elif column in merged:
                    next_merged[column] = merged[column]
                    content = "（同上：" + merged[column] + "）"
                else:
                    content = "（纵向合并）"
            cells.extend([content, *(["（合并）"] * (width - 1))])
        merged = next_merged
        yield prefix + str(index) + " 行 | " + " | ".join(cells)


def _word_blocks(parent, warnings, table_depth=0, *, row=0, column=0, wrapper_depth=0):
    if wrapper_depth > 48:
        raise ValueError("Word block nesting exceeds extraction limit")
    for element in parent:
        if element.tag == _WORD + "p":
            yield _word_paragraph(element, warnings)
        elif element.tag == _WORD + "tbl":
            if table_depth >= 2:
                warnings.add("word_table_partial")
                yield "〔更深的子表请查看 Word 原件〕"
            else:
                if table_depth:
                    yield f"子表（第 {row} 行，第 {column} 列）"
                yield from _word_rows(
                    element, lambda cell, r, c: _word_blocks(cell, warnings, table_depth + 1, row=r, column=c),
                    "子表第 " if table_depth else "表格第 ")
        elif element.tag == _MATH + "oMathPara":
            yield _word_run(element, warnings)
        elif element.tag in (_WORD + "sdt", _WORD + "sdtContent", _WORD + "moveTo", _WORD + "ins",
                             _WORD + "customXml", _MC + "AlternateContent"):
            branch = _word_branch(element) if element.tag == _MC + "AlternateContent" else element
            if branch is not None:
                yield from _word_blocks(branch, warnings, table_depth, row=row, column=column,
                                        wrapper_depth=wrapper_depth + 1)


_WORD_RUN_PROPERTIES = tuple(_WORD + name for name in ("vanish", "strike", "dstrike", "vertAlign"))
_OFF = {"0", "false", "off"}


def _run_properties(element):
    if element is None:
        return {}
    return {child.tag: child.get(_WORD + "val") for child in element if child.tag in _WORD_RUN_PROPERTIES}


def _on(properties, name):
    tag = _WORD + name
    return tag in properties and properties[tag] not in _OFF


def _style_reference(properties, name):
    style = properties.find(_WORD + name) if properties is not None else None
    return style.get(_WORD + "val") if style is not None else None


def _style_properties(styles, warnings):
    if styles is None:
        return {}, {}, {}, {}
    default = styles.find(_WORD + "docDefaults/" + _WORD + "rPrDefault/" + _WORD + "rPr")
    entries = {entry.get(_WORD + "styleId"): entry for entry in styles.findall(_WORD + "style")}
    defaults = {entry.get(_WORD + "type"): ident for ident, entry in entries.items()
                if entry.get(_WORD + "default") in ("1", "true", "on")}
    resolved, numbering = {}, {}
    for ident in entries:
        chain, visited, current = [], set(), ident
        while current in entries and current not in resolved:
            if current in visited or len(chain) >= 48:
                raise ValueError("Word style inheritance exceeds extraction limit")
            visited.add(current)
            entry = entries[current]
            conditional = entry.findall(_WORD + "tblStylePr")
            if any(_on(_run_properties(item.find(_WORD + "rPr")), "vanish") for item in conditional):
                raise ValueError("Word table uses conditional hidden text")
            if any(_run_properties(item.find(_WORD + "rPr")) for item in conditional):
                warnings.add("word_style_partial")
            chain.append((current, _run_properties(entry.find(_WORD + "rPr"))))
            current = _style_reference(entry, "basedOn")
        inherited = resolved.get(current, {})
        current_numbered = numbering.get(current, False)
        for key, properties in reversed(chain):
            inherited = {**inherited, **properties}
            resolved[key] = inherited
            num = entries[key].find(_WORD + "pPr/" + _WORD + "numPr")
            if num is not None:
                num_id = num.find(_WORD + "numId")
                if num_id is not None:
                    current_numbered = num_id.get(_WORD + "val") != "0"
            numbering[key] = current_numbered
    return _run_properties(default), defaults, resolved, numbering


def _materialize_word_styles(body, styles, warnings):
    base, defaults, indexed, numbering = _style_properties(styles, warnings)
    stack = [(body, base)]
    while stack:
        parent, inherited = stack.pop()
        for child in list(parent):
            if child.tag == _WORD + "r":
                properties = child.find(_WORD + "rPr")
                style = _style_reference(properties, "rStyle") or defaults.get("character")
                effective = {**inherited, **indexed.get(style, {}), **_run_properties(properties)}
                if _on(effective, "vanish"):
                    parent.remove(child)
                    warnings.add("word_hidden_omitted")
                    continue
                if effective:
                    if properties is None:
                        properties = ElementTree.SubElement(child, _WORD + "rPr")
                    for tag, value in effective.items():
                        existing = properties.find(tag)
                        if existing is None:
                            existing = ElementTree.SubElement(properties, tag)
                        if value is not None:
                            existing.set(_WORD + "val", value)
            elif child.tag in (_WORD + "p", _WORD + "tbl"):
                role, name = ("paragraph", "p") if child.tag == _WORD + "p" else ("table", "tbl")
                properties = child.find(_WORD + name + "Pr")
                style = _style_reference(properties, name + "Style") or defaults.get(role)
                if role == "paragraph" and numbering.get(style):
                    if properties is None:
                        properties = ElementTree.SubElement(child, _WORD + "pPr")
                    if properties.find(_WORD + "numPr") is None:
                        ElementTree.SubElement(properties, _WORD + "numPr")
                stack.append((child, {**inherited, **indexed.get(style, {})}))
            else:
                stack.append((child, inherited))


def _word_xml(raw):
    if len(raw) > 2 * FILE_LIMIT:
        raise ValueError
    xml = raw.decode("utf-8-sig")
    if "<!DOCTYPE" in xml:
        raise ValueError
    tree = ElementTree.fromstring(xml)
    for element in tree.iter():
        if "}" in element.tag:
            namespace, local = element.tag.split("}", 1)
            if normalized := _STRICT_NAMESPACES.get(namespace + "}"):
                element.tag = normalized + local
        for key, value in list(element.attrib.items()):
            if "}" in key:
                namespace, local = key.split("}", 1)
                if normalized := _STRICT_NAMESPACES.get(namespace + "}"):
                    del element.attrib[key]
                    element.set(normalized + local, value)
    return tree


def _word_part(book, part):
    with book.open(part) as stream:
        return _word_xml(stream.read(2 * FILE_LIMIT + 1))


def _related_part(book, rels, relationship, base=""):
    if rels not in book.namelist():
        return None
    permitted = {prefix + relationship for prefix in _REL_TYPES}
    for related in _word_part(book, rels).findall(_OP_REL + "Relationship"):
        if related.get("Type") not in permitted or related.get("TargetMode") == "External":
            continue
        target = urlsplit(related.get("Target", ""))
        if target.scheme or target.netloc or target.query or target.fragment:
            raise ValueError("Invalid Word part address")
        path = unquote(target.path)
        resolved = normpath(path.lstrip("/") if path.startswith("/") else join(base, path))
        if not path or resolved in (".", "..") or resolved.startswith("../") or "\\" in resolved:
            raise ValueError("Invalid Word part address")
        return resolved
    return None


def _word_text(data):
    with ZipFile(BytesIO(data)) as book:
        main = _related_part(book, "_rels/.rels", "officeDocument") or "word/document.xml"
        directory = dirname(main)
        rels = join(directory, "_rels", main.rsplit("/", 1)[-1] + ".rels")
        style_part = _related_part(book, rels, "styles", directory) or join(directory, "styles.xml")
        root = _word_part(book, main)
        styles = _word_part(book, style_part) if style_part in book.namelist() else None
        headers_present = any(name.startswith(("word/header", "word/footer")) and name.endswith(".xml")
                              for name in book.namelist())
    body = root.find(_WORD + "body")
    if body is None:
        body = root
    warnings = {"word_header_footer"} if headers_present else set()
    _materialize_word_styles(body, styles, warnings)
    lines = list(_word_blocks(body, warnings))
    return "\n".join(lines), sorted(warnings)


def pdf_available():
    return shutil.which("pdftotext") is not None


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
    warnings = []
    try:
        data = b64decode(args["data"], validate=True)
        if not 1 <= len(data) <= FILE_LIMIT:
            raise ToolError("E_SCHEMA", "每份文件最大 1 MB")
        if suffix == ".docx":
            text, warnings = _word_text(data)
        elif suffix == ".pdf":
            if not _PDF_SLOTS.acquire(blocking=False):
                raise ToolError("E_MODEL_BUSY", "文档读取正忙，请稍后重试")
            try:
                text = _pdf_text(data)
                warnings.append("pdf_reading_order")
            finally:
                _PDF_SLOTS.release()
        else:
            chosen = args.get("encoding")
            if chosen and suffix not in (".txt", ".csv", ".tsv"):
                raise ToolError("E_SCHEMA", "仅文本、CSV 和 TSV 可以指定文件编码。")
            encoding = ({"utf-8": "utf-8-sig", "windows-1252": "cp1252", "gb18030": "gb18030"}[chosen]
                        if chosen else "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
            try:
                text = data.decode(encoding)
            except UnicodeDecodeError:
                if chosen or suffix != ".txt" or encoding == "utf-16":
                    raise ToolError("E_SCHEMA", "文件编码无法识别，请明确选择编码或另存为 UTF-8。") from None
                try:
                    text = data.decode("gb18030")
                except UnicodeDecodeError as error:
                    raise ToolError("E_SCHEMA", "文件编码无法识别，请转换为 UTF-8 后重新上传") from error
    except (ValueError, KeyError, RuntimeError, BadZipFile, Base64Error, ElementTree.ParseError) as error:
        raise ToolError("E_SCHEMA", "文件无法读取，请检查格式、编码或密码保护") from error
    text = text.strip("\r\n") if suffix in (".csv", ".tsv") else text.strip()
    if not text and suffix == ".pdf":
        raise ToolError("E_SCHEMA", "PDF 前 12 页未检出可选文本。若正文在后续页，请拆分后上传；若是扫描件，请先 OCR")
    if not text.strip() or "\0" in text:
        raise ToolError("E_SCHEMA", "未提取到文字。扫描件请先进行 OCR")
    return {"content": text[:EXCERPT_LIMIT], "truncated": len(text) > EXCERPT_LIMIT,
            "page_limit": 12 if suffix == ".pdf" else None, **({"warnings": warnings} if warnings else {})}
