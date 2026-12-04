"""Check a submitted response against a precommitted, data-only answer key."""

from decimal import Decimal, localcontext
import re
from unicodedata import normalize

from errors import ToolError


_NUMBER = re.compile(r"[+-]?(?:[0-9]{1,30}(?:\.[0-9]{1,20})?|\.[0-9]{1,20})(?:[eE]([+-]?[0-9]{1,3}))?\Z")
_SCI_NOTATION = re.compile(r"([+-]?[0-9.]+)\s*[×·]\s*10\s*\^\s*([+-]?[0-9]+)\Z")
_SUPERSCRIPT = str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "+-0123456789")


def _numeric_text(text):
    # NFKC alone would turn 10³ into 103 and lose the exponent boundary.
    text = re.sub(r"([×·]\s*10)([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)(?![⁰¹²³⁴⁵⁶⁷⁸⁹\d])",
                  lambda match: match[1] + "^" + match[2].translate(_SUPERSCRIPT), text)
    return normalize("NFKC", text).strip().replace("−", "-")


def _number(text):
    text = _numeric_text(text)
    if notation := _SCI_NOTATION.fullmatch(text):
        text = notation[1] + "e" + notation[2]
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
    if rule and "unit" in rule and (rule["type"] != "numeric" or not re.fullmatch(
            r"[A-Za-zµμΩ°℃℉元%][A-Za-z0-9µμΩ°℃℉元%²³/·^* -]{0,23}", rule["unit"])):
        raise ToolError("E_SCHEMA", "数值答案的单位应是简短的单位符号")


def check_answer(rule, answer):
    if not answer.strip():
        return "undecidable", "缺少原始作答，无法使用预设答案键核对"
    if rule["type"] == "numeric":
        unit = rule.get("unit")
        numeric = _numeric_text(answer)
        if unit:
            normalized_unit = normalize("NFKC", unit).replace("·", "*")
            entered = numeric.replace("·", "*")
            if entered.endswith(normalized_unit):
                numeric = numeric[:-len(normalized_unit)].rstrip()
        observed = _number(numeric)
        if observed is None:
            return ("undecidable", f"请填写一个数值，可以附上单位 {unit}。" if unit
                    else "本题只核对最终数值，请填写一个数字，例如 4 或 4.0。")
        with localcontext() as context:
            context.prec = 256
            matches = abs(observed - _number(rule["expected"])) <= Decimal(str(rule.get("tolerance", 0)))
        expected_value = rule["expected"] + (f" {unit}" if unit else "")
        return ("ok", f"最终数值正确：{expected_value}。") if matches else (
            "fail", f"你提交的数值是 {observed}，本题参考值是 {expected_value}。请核对代入和计算。")
    else:
        observed = normalize("NFKC", answer).strip()
        expected = normalize("NFKC", rule["expected"]).strip()
        matches = observed == expected if rule.get("case_sensitive", False) else observed.casefold() == expected.casefold()
    return ("ok", "提交的作答符合预设答案键") if matches else ("fail", "提交的作答与预设答案键不一致")


def assurance(evidence):
    return {"deterministic": "deterministic", "human_review": "human_review", "coach_judged": "model_review",
            "judged": "model_review", "pending-judge": "pending", "self-report": "self_report"}.get(
                evidence, "unclassified")
