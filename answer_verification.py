"""Check a submitted response against a precommitted, data-only answer key."""

from decimal import Decimal
from fractions import Fraction
import re
from unicodedata import normalize

from errors import ToolError


_NUMBER = re.compile(r"[+-]?(?:[0-9]{1,30}(?:\.[0-9]{1,20})?|\.[0-9]{1,20})(?:[eE]([+-]?[0-9]{1,3}))?\Z")
_SCI_NOTATION = re.compile(r"([+-]?[0-9.]+)\s*[×·*]\s*10\s*\^\s*([+-]?[0-9]+)\Z")
_SUPERSCRIPT = str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "+-0123456789")
_SUPER_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_WIDTH = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
_WIDTH[0x3000] = " "
_VULGAR_FRACTIONS = {"½": (1, 2), "⅓": (1, 3), "⅔": (2, 3), "¼": (1, 4), "¾": (3, 4),
                     "⅕": (1, 5), "⅖": (2, 5), "⅗": (3, 5), "⅘": (4, 5), "⅛": (1, 8),
                     "⅜": (3, 8), "⅝": (5, 8), "⅞": (7, 8)}


def width_fold(text):
    return normalize("NFC", text.translate(_WIDTH))


def _numeric_text(text):
    text = width_fold(text).strip().replace("−", "-").replace("⁄", "/")
    exponent = rf"([⁺⁻]?[{_SUPER_DIGITS}]+)"
    if match := re.fullmatch(r"([+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+))\s*[×·*]\s*10" + exponent, text):
        return match[1] + "e" + match[2].translate(_SUPERSCRIPT)
    if match := re.fullmatch(r"([+-]?)10" + exponent, text):
        return match[1] + "1e" + match[2].translate(_SUPERSCRIPT)
    if re.fullmatch(r"[+-]?[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?", text):
        return text.replace(",", "")
    if re.fullmatch(r"[+-]?[0-9]{1,3}(?:[ \u2009\u202f\u00a0][0-9]{3})+(?:\.[0-9]+)?", text):
        return "".join(text.split())
    return text


def _number(text):
    text = _numeric_text(text)
    if text.endswith("%"):
        scalar = text[:-1].strip()
        number = _scalar(scalar)
        return Fraction(number) / 100 if number is not None else None
    return _scalar(text)


def _scalar(text):
    if text and (vulgar := _VULGAR_FRACTIONS.get(text[-1])):
        whole = text[:-1]
        if re.fullmatch(r"[+-]?[0-9]{0,12}", whole):
            return (int(whole.lstrip("+-") or "0") + Fraction(*vulgar)) * (-1 if whole.startswith("-") else 1)
    if notation := _SCI_NOTATION.fullmatch(text):
        text = notation[1] + "e" + notation[2]
    if fraction := re.fullmatch(r"([+-]?[0-9]{1,30})\s*/\s*([+-]?[0-9]{1,30})", text):
        if int(fraction[2]):
            return Fraction(int(fraction[1]), int(fraction[2]))
        return None
    power = re.fullmatch(
        r"(?P<base>[+-]?[0-9]{1,4}(?:\.[0-9]{1,8})?|\([+-]?[0-9]{1,4}(?:\.[0-9]{1,8})?\))"
        r"(?:\^([+-]?[0-9]{1,3})|([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3}))", text)
    if power:
        source = power["base"]
        base = Fraction(source.strip("()"))
        exponent = int(power[2] or power[3].translate(_SUPERSCRIPT))
        if abs(exponent) <= 100 and (base or exponent >= 0):
            return base ** exponent if source.startswith("(") else (abs(base) ** exponent) * (-1 if source.startswith("-") else 1)
        return None
    match = _NUMBER.fullmatch(text)
    if not match or abs(int(match.group(1) or 0)) > 100:
        return None
    return Decimal(text)


_UNITS = {alias: (dimension, Fraction(factor)) for dimension, entries in (
    ("force", (("N", "1"), ("牛顿", "1"), ("newton", "1"), ("newtons", "1"),
               ("mN", ".001"), ("毫牛顿", ".001"), ("kN", "1000"), ("千牛顿", "1000"))),
    ("speed", (("m/s", "1"), ("米每秒", "1"), ("km/h", "5/18"), ("千米每小时", "5/18"))),
    ("mass", (("g", "1"), ("克", "1"), ("kg", "1000"), ("千克", "1000"), ("公斤", "1000"), ("mg", ".001"), ("毫克", ".001"))),
    ("length", (("m", "1"), ("km", "1000"), ("千米", "1000"), ("cm", ".01"), ("厘米", ".01"), ("mm", ".001"), ("毫米", ".001"))),
    ("voltage", (("V", "1"), ("伏特", "1"), ("mV", ".001"), ("毫伏", ".001"), ("MV", "1000000"), ("kV", "1000"))),
    ("current", (("A", "1"), ("安培", "1"), ("ampere", "1"), ("amperes", "1"), ("mA", ".001"), ("毫安", ".001"), ("MA", "1000000"),
                 ("µA", ".000001"), ("μA", ".000001"), ("微安", ".000001"))),
    ("resistance", (("Ω", "1"), ("ω", "1"), ("欧姆", "1"), ("kΩ", "1000"), ("千欧", "1000"), ("MΩ", "1000000"))),
) for alias, factor in entries}
_UNIT_VALUE = re.compile(r"(.+?)\s*(" + "|".join(map(re.escape, sorted(_UNITS, key=len, reverse=True))) + ")")


def quantity(text):
    """Normalize a supported, case-sensitive quantity to a dimension and base value."""
    def parse(value):
        parts = _UNIT_VALUE.fullmatch(value.strip())
        number = _number(parts[1]) if parts and "%" not in parts[1] else None
        if number is None:
            return None
        dimension, factor = _UNITS[parts[2]]
        return dimension, Fraction(number) * Fraction(factor)

    folded = width_fold(text)
    direct = parse(folded)
    if direct is not None:
        return direct
    main, marker, alias = folded.rpartition("(") if "(" in folded else (folded, "", "")
    measured = parse(main)
    if marker and (not alias.endswith(")") or parse(alias[:-1]) != measured):
        return None
    return measured


def bare_unit(text):
    return _UNITS.get(width_fold(text).strip())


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


def _unit_spelling(value):
    # Preserve meaningful subscript/superscript differences and SI case.
    return (width_fold(value).replace("·", "*").replace("²", "^2").replace("³", "^3")
            .replace("℃", "°C").replace("℉", "°F"))


def check_answer(rule, answer):
    if not answer.strip():
        return "undecidable", "缺少原始作答，无法使用预设答案键核对"
    if rule["type"] == "numeric":
        unit = rule.get("unit")
        numeric = width_fold(answer).strip()
        if unit:
            normalized_unit = _unit_spelling(unit)
            unit_parts = _UNITS.get(width_fold(unit))
            measured = quantity(numeric) if unit_parts else None
            if measured and measured[0] == unit_parts[0]:
                observed = measured[1] / Fraction(unit_parts[1])
            else:
                suffix = next((index for index in range(max(0, len(numeric) - 24), len(numeric))
                               if _unit_spelling(numeric[index:]) == normalized_unit), None)
                candidate = numeric[:suffix] if suffix is not None else numeric
                observed = _number(candidate) if "%" not in candidate else None
        else:
            observed = _number(numeric)
        if observed is None:
            return ("undecidable", f"请填写一个数值，可以附上单位 {unit}。" if unit
                    else "本题只核对最终数值，请填写一个数字，例如 4 或 4.0。")
        matches = abs(Fraction(observed) - Fraction(_number(rule["expected"]))) <= Fraction(str(rule.get("tolerance", 0)))
        expected_value = rule["expected"] + (f" {unit}" if unit else "")
        return ("ok", f"最终数值正确：{expected_value}。") if matches else (
            "fail", f"你提交的数值是 {observed}，本题参考值是 {expected_value}。请核对代入和计算。")
    else:
        observed = width_fold(answer).strip()
        expected = width_fold(rule["expected"]).strip()
        matches = observed == expected if rule.get("case_sensitive", False) else observed.casefold() == expected.casefold()
    return ("ok", "提交的作答符合预设答案键") if matches else ("fail", "提交的作答与预设答案键不一致")


def assurance(evidence):
    return {"deterministic": "deterministic", "human_review": "human_review", "coach_judged": "model_review",
            "judged": "model_review", "pending-judge": "pending", "self-report": "self_report"}.get(
                evidence, "unclassified")
