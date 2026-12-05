"""Question identity and transfer metadata. Similarity is a conservative heuristic."""

from collections import OrderedDict, deque
from difflib import SequenceMatcher
from functools import lru_cache
from hashlib import sha256
from typing import NamedTuple
import json
import re
from unicodedata import normalize

from answer_verification import bare_unit, width_fold
from errors import ToolError
from learning_policy import has_observation


def node_identity(node):
    return node["code"], node["name"], node.get("desc", ""), tuple(sorted(node.get("requires", [])))


def objective_digest(node):
    encoded = json.dumps(node_identity(node), ensure_ascii=False, sort_keys=True)
    return sha256(encoded.encode()).hexdigest()


def topic_label(question):
    text = " ".join(question.split()).strip("?!？！。")
    text = re.sub(r"^(?:请问|我想(?:了解|学习)|what (?:is|are)\s+)", "", text, flags=re.I)
    text = re.sub(r"(?:是什么|是什么意思|是做什么的)$", "", text).strip()
    return text[:56].strip() or question[:56]


def _key(value):
    text = normalize("NFKC", value).strip().strip("?!。！？")
    segments = re.split(r"(\x22[^\x22]*\x22|\x27[^\x27]*\x27|\x60[^\x60]*\x60)", text)
    for index in range(0, len(segments), 2):
        plain = " ".join(segments[index].split())
        plain = re.sub(r"\s*([=+*/^<>−])\s*", r"\1", plain)
        segments[index] = re.sub(r"(?<=[一-鿿]) (?=[一-鿿])", "", plain)
    return "".join(segments)


class QuestionIdentity(NamedTuple):
    kind: str
    text: str
    digest: str
    tokens: tuple


@lru_cache(maxsize=4096)
def question_identity(prompt):
    text = _key(prompt)
    options = re.findall(r"(?:^|\s)[A-D][.)、：:]", normalize("NFKC", prompt))
    code = (chr(96) in prompt or bool(re.search(
        r"(?m)^\s*(?:def\s+\w+\s*\(|class\s+\w+\s*[:(]|(?:from\s+\w+\s+)?import\s+\w+|\w+\s*=\s*['\"])"
        r"|\bSELECT\b.+\bFROM\b", prompt)))
    expression = re.fullmatch(
        r"(?:请)?(?:计算|求)\s*([0-9.+*/^()−\-]+)(?:的(?:结果|值))?[：:]?"
        r"|([0-9.+*/^()−\-]+)=\s*", text)
    if len(options) >= 2:
        kind = "choice"
    elif code:
        kind = "code"
        text = normalize("NFC", prompt).replace("\r\n", "\n").strip()
    elif expression and re.search(r"[+*/^−-]", expression.group(1) or expression.group(2)):
        kind, text = "arithmetic", (expression.group(1) or expression.group(2)).replace("−", "-")
    else:
        kind = "prose"
    if kind in ("prose", "choice"):
        text = text.casefold()
    tokens = tuple(re.findall(
        r"向[左右上下前后东西南北]|顺时针|逆时针|[增减大小升降正负]|不|未|至少|至多|"
        r"[a-zA-Z0-9.]+|[=+*/^<>%−-]", text))
    digest = sha256((kind + ":" + text).encode("utf-8")).hexdigest()
    return QuestionIdentity(kind, text, digest, tokens)


def fingerprint(prompt):
    return question_identity(prompt).digest


def _math_markers(text):
    text = width_fold(text)
    number_units = re.findall(r"([+-]?\d+(?:\.\d+)?)\s*([A-Za-zµμΩ]+(?:/[A-Za-z]+)?)", text)
    measurements = tuple((number, unit) for number, unit in number_units if bare_unit(unit))
    scripts = tuple(re.findall(r"\w*[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻₀-₉]+\w*", text))
    return measurements, scripts


def quiz_fingerprint(prompt):
    parts = (fingerprint(prompt), _math_markers(prompt))
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def compare_questions(left, right):
    if _math_markers(left) != _math_markers(right):
        return "distinct"
    return _compare(question_identity(left), question_identity(right))


def _compare(left, right):
    if left.digest == right.digest:
        return "duplicate"
    if (left.kind not in ("prose", "choice") or left.kind != right.kind or left.tokens != right.tokens
            or min(len(left.text), len(right.text)) < 24 or max(len(left.text), len(right.text)) > 512):
        return "distinct"
    similarity = SequenceMatcher(None, left.text, right.text, autojunk=False).ratio()
    return "review" if similarity >= 0.94 else "distinct"


def structure_fingerprint(prompt):
    """Conservative signature for detecting plain numeric substitutions."""
    item = question_identity(prompt)
    template = item.text
    if item.kind == "prose":
        template = re.sub(r"^(?:请)?(?:求(?:出)?|计算|确定|求解)\s*", "", template)
        template = re.sub(r"(?:瞬时变化率|导数值)", "导数", template)
        template = re.sub(r"^(?:find|calculate|compute|determine)\s+", "", template)
        template = re.sub(r"instantaneous rate of change|derivative value", "derivative", template)
        template = re.sub(r"^(.+)的导数$", r"导数:\1", template)
    if item.kind in ("prose", "choice"):
        # Quantified amounts, not number-like characters in names or code identifiers.
        template = re.sub(r"[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二三四五六七八九]+)?"
                          r"(?=元|角|分(?:钟|米|贝)|个|件|次|份|克|千克|米|升|小时|天|秒|辆|本|枚|颗|人)", "#", template)
    template = re.sub(r"\d+(?:[.,]\d+)?", "#", template)
    return item.kind, template


def same_problem(left, right):
    return compare_questions(left, right) == "duplicate"


class QuestionSet:
    """Deduplicate exact fingerprints and compare at most eight recent variants per attempt."""

    def __init__(self):
        self.seen = set()
        self.recent = deque(maxlen=8)
        self.earlier_by_signature = OrderedDict()

    def add(self, prompt):
        item = question_identity(prompt)
        if item.digest in self.seen:
            return "duplicate"
        signature = (item.kind, item.tokens) if item.kind in ("prose", "choice") and 24 <= len(item.text) <= 512 else None
        representative = self.earlier_by_signature.get(signature)
        candidates = list(self.recent)[-(7 if representative else 8):]
        if representative and representative not in candidates:
            candidates.append(representative)
        if any(_compare(item, previous) == "review" for previous in candidates):
            return "review"
        if signature:
            self.earlier_by_signature.setdefault(signature, item)
            self.earlier_by_signature.move_to_end(signature)
            if len(self.earlier_by_signature) > 512:
                self.earlier_by_signature.popitem(last=False)
        self.seen.add(item.digest)
        self.recent.append(item)
        return "distinct"


def check_problem_context(role, family, context, criterion=None):
    if role != "transfer":
        return
    if not (family or "").strip() or not (context or "").strip():
        raise ToolError("E_SCHEMA", "迁移题需注明题型 problem_family 和新情境 transfer_context")
    if not has_observation(criterion):
        raise ToolError("E_SCHEMA", "迁移题须用 transfer_criterion 说明要在新情境中观察到的操作或判断")


def changed_context(current, practiced):
    family = _key(current.get("problem_family", "")).casefold()
    context = _key(current.get("transfer_context", "")).casefold()
    previous = {_key(item.get("transfer_context", "")).casefold() for item in practiced
                if _key(item.get("problem_family", "")).casefold() == family}
    return bool(family and context and (previous - {""}) and context not in previous)
