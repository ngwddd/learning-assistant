"""Question identity and transfer metadata. Similarity is a conservative heuristic."""

from difflib import SequenceMatcher
from hashlib import sha256
import re
from unicodedata import normalize

from errors import ToolError


def _key(value):
    text = normalize("NFKC", value).strip().strip("?!。！？")
    segments = re.split(r"(\x22[^\x22]*\x22|\x27[^\x27]*\x27|\x60[^\x60]*\x60)", text)
    for index in range(0, len(segments), 2):
        plain = " ".join(segments[index].split())
        plain = re.sub(r"\s*([=+*/^<>−])\s*", r"\1", plain)
        segments[index] = re.sub(r"(?<=[一-鿿]) (?=[一-鿿])", "", plain)
    return "".join(segments)


def fingerprint(prompt):
    return sha256(_key(prompt).encode("utf-8")).hexdigest()


def same_problem(left, right):
    if fingerprint(left) == fingerprint(right):
        return True
    left, right = _key(left), _key(right)
    if not (24 <= min(len(left), len(right)) and max(len(left), len(right)) <= 512):
        return False
    # A changed operand, operator, unit token, or identifier may change the problem itself.
    tokens = r"[a-zA-Z0-9.]+|[=+*/^<>%−-]"
    return (re.findall(tokens, left) == re.findall(tokens, right)
            and SequenceMatcher(None, left, right, autojunk=False).ratio() >= 0.94)


def check_problem_context(role, family, context):
    if role == "transfer" and (not (family or "").strip() or not (context or "").strip()):
        raise ToolError("E_SCHEMA", "迁移题需注明题型 problem_family 和新情境 transfer_context")


def changed_context(current, practiced):
    family = _key(current.get("problem_family", "")).casefold()
    context = _key(current.get("transfer_context", "")).casefold()
    previous = {_key(item.get("transfer_context", "")).casefold() for item in practiced
                if _key(item.get("problem_family", "")).casefold() == family}
    return bool(family and context and (previous - {""}) and context not in previous)
