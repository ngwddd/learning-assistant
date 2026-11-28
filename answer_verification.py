"""Check a submitted response against a precommitted, data-only answer key."""

from decimal import Decimal, localcontext
import re
from unicodedata import normalize

from errors import ToolError


_NUMBER = re.compile(r"[+-]?(?:[0-9]{1,30}(?:\.[0-9]{1,20})?|\.[0-9]{1,20})\Z")


def _number(text):
    text = normalize("NFKC", text).strip()
    return Decimal(text) if _NUMBER.fullmatch(text) else None


def validate_key(rule):
    if rule and rule["type"] == "numeric" and _number(rule["expected"]) is None:
        raise ToolError("E_SCHEMA", "数字答案键需要十进制数字。单位和格式写在题面。")
    if rule and rule["type"] == "exact" and "tolerance" in rule:
        raise ToolError("E_SCHEMA", "文本答案键不使用容差")


def check_answer(rule, answer):
    if not answer.strip():
        return "undecidable", "缺少原始作答，无法使用预设答案键核对"
    if rule["type"] == "numeric":
        observed = _number(answer)
        if observed is None:
            return "undecidable", "作答须提供一个可解析的十进制数字"
        with localcontext() as context:
            context.prec = 64
            matches = abs(observed - _number(rule["expected"])) <= Decimal(str(rule.get("tolerance", 0)))
    else:
        matches = normalize("NFKC", answer).strip().casefold() == normalize("NFKC", rule["expected"]).strip().casefold()
    return ("ok", "提交的作答符合预设答案键") if matches else ("fail", "提交的作答与预设答案键不一致")


def assurance(evidence):
    return {"deterministic": "deterministic", "human_review": "human_review", "coach_judged": "model_review",
            "judged": "model_review", "pending-judge": "pending", "self-report": "self_report"}.get(
                evidence, "unclassified")
