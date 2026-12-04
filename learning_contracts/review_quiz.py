"""Contracts shared by quiz generation and workspace recovery."""
from hashlib import sha256
from fractions import Fraction
import json
from operator import add, mul, sub, truediv
import re
from unicodedata import category, normalize

from answer_verification import _number, quantity, width_fold
from .validation import input_schema

TEXT = {"type": "string", "minLength": 1, "maxLength": 800}
CHOICE_IDS = ("a", "b", "c", "d")
OPERATORS = {"+": add, "-": sub, "×": mul, "*": mul, "÷": truediv, "/": truediv}
ARITHMETIC = re.compile(
    r"(?:(?:计算|Calculate)\s*)?([+-]?\d{1,12}(?:\.\d{1,8})?)\s*"
    r"([+×*/÷-])\s*([+-]?\d{1,12}(?:\.\d{1,8})?)(?:\s*=\s*\?)?\??", re.IGNORECASE,
)


def item_key(item, *, legacy=False):
    if "options" in item:
        selected = next(value for value in item["options"] if value["id"] == item["correct_id"])
        pair = (selected["zh"], selected["en"])
    else:
        pair = (item["options_zh"][item["correct"]], item["options_en"][item["correct"]])
    text = (item["zh"], item["en"], *pair, item["explanation_zh"], item["explanation_en"])
    canonical = ([" ".join(normalize("NFKC", value).casefold().split()) for value in text] if legacy else
                 ["v2", *(" ".join(width_fold(value).split()) for value in text)])
    return sha256(json.dumps(canonical, ensure_ascii=False).encode("utf8")).hexdigest()
CHOICE = input_schema({"id": {"type": "string", "enum": list(CHOICE_IDS)}, "zh": TEXT, "en": TEXT},
                      ["id", "zh", "en"], allow_extensions=False)
ITEM = input_schema({"zh": TEXT, "en": TEXT, "options": {"type": "array", "minItems": 4,
                     "maxItems": 4, "items": CHOICE}, "correct_id": CHOICE["properties"]["id"],
                     "explanation_zh": TEXT, "explanation_en": TEXT},
                    ["zh", "en", "options", "correct_id", "explanation_zh", "explanation_en"],
                    allow_extensions=False)
SCHEMA = input_schema({"items": {"type": "array", "minItems": 3, "maxItems": 3, "items": ITEM}},
                      ["items"], allow_extensions=False)


def _signature(value):
    return "".join(char for char in normalize("NFKC", value).casefold()
                   if not (char.isspace() or category(char).startswith("P")))


def _option_signature(value, *, legacy):
    text = width_fold(value)
    if legacy and re.search(r"\d", text):
        return " ".join(text.split())
    measured = quantity(value)
    if measured is not None:
        return measured
    number = _number(value)
    if number is not None:
        return ("number", number)
    if re.search(r"\d", text):
        return " ".join(text.split())
    return _signature(text)


def _text(value):
    return isinstance(value, str) and 0 < len(value) <= 800 and bool(value.strip())


def check_exact_arithmetic(items):
    """Verify only explicit single-operation questions with plain numeric choices."""
    for item in items:
        for lang in ("zh", "en"):
            prompt = width_fold(item[lang]).strip().replace("−", "-")
            match = ARITHMETIC.fullmatch(prompt)
            if not match:
                continue
            options = {option["id"]: _number(option[lang]) for option in item["options"]}
            if any(value is None for value in options.values()):
                continue
            left, operation, right = match.groups()
            if operation in ("/", "÷") and not Fraction(right):
                raise ValueError("复习题不能除以零")
            expected = OPERATORS[operation](Fraction(left), Fraction(right))
            if Fraction(options[item["correct_id"]]) != expected:
                raise ValueError("复习题答案与基础算式不符")


def validate_quiz(items, answers, *, legacy=True, sizes=(1, 3, 4)):
    if not isinstance(items, list) or len(items) not in sizes or not isinstance(answers, dict):
        raise ValueError("复习题组或答卷结构无效")
    prompts = {"zh": set(), "en": set()}
    for item in items:
        if not isinstance(item, dict) or not all(
            _text(item.get(key)) for key in ("zh", "en", "explanation_zh", "explanation_en")
        ):
            raise ValueError("复习题缺少题干或解析")
        if "options" not in item and legacy:
            if (type(item.get("correct")) is not int or item["correct"] not in range(4)
                    or any(not isinstance(item.get("options_" + lang), list)
                           or len(item["options_" + lang]) != 4
                           or not all(map(_text, item["options_" + lang])) for lang in prompts)):
                raise ValueError("历史复习题选项或答案索引无效")
            continue
        options = item.get("options")
        if (not isinstance(options, list) or len(options) != 4
                or not all(isinstance(option, dict) and option.get("id") in CHOICE_IDS for option in options)
                or len({option["id"] for option in options}) != 4 or item.get("correct_id") not in CHOICE_IDS):
            raise ValueError("复习题选项或正确答案 ID 无效")
        for lang, seen in prompts.items():
            signature = _signature(item[lang])
            if not signature or signature in seen:
                raise ValueError("复习题题干为空或重复")
            seen.add(signature)
            if not all(_text(option.get(lang)) for option in options):
                raise ValueError("复习题选项为空")
            if len({_option_signature(option[lang], legacy=legacy) for option in options}) != 4:
                raise ValueError("复习题选项重复")
        if not legacy:
            for option in options:
                left, right = (quantity(option[lang]) or _number(option[lang]) for lang in ("zh", "en"))
                if left != right and (isinstance(left, tuple) or isinstance(right, tuple) or
                                      left is not None and right is not None):
                    raise ValueError("复习题中英文数值选项不一致或单位未能核对")
    if any(index not in {str(n) for n in range(len(items))} or type(choice) is not int or choice not in range(4)
           for index, choice in answers.items()):
        raise ValueError("复习题作答索引无效")
