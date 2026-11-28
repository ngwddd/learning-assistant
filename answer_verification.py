"""Check a submitted response against a precommitted, data-only answer key."""

from decimal import Decimal, localcontext
import re
from unicodedata import normalize

from errors import ToolError


_NUMBER = re.compile(r"[+-]?(?:[0-9]{1,30}(?:\.[0-9]{1,20})?|\.[0-9]{1,20})(?:[eE]([+-]?[0-9]{1,3}))?\Z")


def _number(text):
    text = normalize("NFKC", text).strip()
    match = _NUMBER.fullmatch(text)
    if not match or abs(int(match.group(1) or 0)) > 100:
        return None
    return Decimal(text)


def validate_key(rule):
    if rule and rule["type"] == "numeric" and _number(rule["expected"]) is None:
        raise ToolError("E_SCHEMA", "数字答案键需要十进制数字。单位和格式写在题面。")
    if rule and rule["type"] == "numeric" and "case_sensitive" in rule:
        raise ToolError("E_SCHEMA", "大小写设置只适用于文本答案键")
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
            context.prec = 256
            matches = abs(observed - _number(rule["expected"])) <= Decimal(str(rule.get("tolerance", 0)))
    else:
        observed = normalize("NFKC", answer).strip()
        expected = normalize("NFKC", rule["expected"]).strip()
        matches = observed == expected if rule.get("case_sensitive", False) else observed.casefold() == expected.casefold()
    return ("ok", "提交的作答符合预设答案键") if matches else ("fail", "提交的作答与预设答案键不一致")


def assurance(evidence):
    return {"deterministic": "deterministic", "human_review": "human_review", "coach_judged": "model_review",
            "judged": "model_review", "pending-judge": "pending", "self-report": "self_report"}.get(
                evidence, "unclassified")
