"""Versioned objective item blueprints with independent, precomputed acceptance keys."""
from fractions import Fraction
from decimal import Decimal
from datetime import datetime
from functools import lru_cache
from importlib.resources import files
import json
from itertools import combinations
from collections import Counter
import re
from random import SystemRandom
from uuid import uuid4

from answer_verification import check_answer, validate_key
from errors import ToolError
from problem_identity import fingerprint

TRACKS = {"math": "数学 · 微积分基础", "science": "物理 · 力学基础", "language": "英语 · 基础语法"}
KINDS = ("diagnostic", "recall", "consolidation", "variation", "transfer", "mixed", "mock")

# For each template the author-supplied test vectors include an independent reference result.
NUMERIC = {
    "math": (
        ("power", "幂法则", "f(x)=x^{a}。求 f′({b}) 的数值。", lambda a,b:a*b**(a-1), [(3,2,12),(4,3,108)]),
        ("sum", "线性组合求导", "f(x)={a}x²+{b}x，求 x=2 处的斜率。", lambda a,b:4*a+b, [(2,1,9),(3,2,14)]),
        ("integral", "定积分", "计算从 0 到 {b} 的定积分 ∫{a}x dx。", lambda a,b:Fraction(a*b*b,2), [(3,2,6),(2,5,25)]),
        ("secant", "平均变化率", "f(x)=x²。从 x={a} 到 x={b}，平均变化率是多少？", lambda a,b:Fraction(b*b-a*a,b-a), [(1,4,5),(2,6,8)]),
        ("chain", "复合求导", "f(x)=({a}x+1)²，在 x={b} 处的导数是多少？", lambda a,b:2*a*(a*b+1), [(2,3,28),(3,1,24)]),
        ("two_rates", "比较瞬时与平均变化率", "s(t)={a}t²。在 t={b} 时的瞬时速度减去从零到该时刻的平均速度，差为多少？只填数值。", lambda a,b:a*b, [(3,4,12),(5,3,15)]),
        ("tank", "用变化率解释储量", "水箱前 t 分钟累计流出 {a}t² 升水，且无进水。在第 {b} 分钟末，储水量变化率是多少升/分钟？保留正负号。", lambda a,b:-2*a*b, [(2,3,-12),(4,2,-16)]),
        ("motion", "导数的物理意义", "位置 s(t)={a}t² 米。求 t={b} 秒时的瞬时速度（m/s，只填数值）。", lambda a,b:2*a*b, [(5,3,30),(4,2,16)]),
    ),
    "science": (
        ("force", "牛顿第二定律", "物体质量 {a} kg，加速度 {b} m/s²。合力大小是多少 N？只填数值。", lambda a,b:a*b, [(3,4,12),(5,2,10)]),
        ("speed", "平均速率", "行程 {a} m，共耗时 {b} s。平均速率是多少 m/s？只填数值。", lambda a,b:Fraction(a,b), [(60,5,12),(45,9,5)]),
        ("work", "恒力做功", "恒力 {a} N 与位移同向，位移 {b} m。该力做功多少 J？只填数值。", lambda a,b:a*b, [(8,3,24),(7,4,28)]),
        ("energy", "平动动能", "质量 {a} kg 的小车速率 {b} m/s。平动动能是多少 J？只填数值。", lambda a,b:Fraction(a*b*b,2), [(2,4,16),(4,3,18)]),
        ("momentum", "动量大小", "质量 {a} kg 的球速率 {b} m/s。动量大小是多少 kg·m/s？只填数值。", lambda a,b:a*b, [(3,7,21),(6,2,12)]),
        ("net", "合力与方向", "取向右为正，同时受向右 {a} N 和向左 {b} N 两个力。合力是多少 N？只填带符号数值。", lambda a,b:a-b, [(8,3,5),(3,7,-4)]),
    ),
}
# Closed choices keep the grading contract explicit; free writing requires a different rubric.
ENGLISH = (
    ("count", "可数名词", "fewer / less", [("There are ___ chairs today.", "fewer"), ("There is ___ water today.", "less")]),
    ("past", "一般过去时", "go / went", [("Yesterday I ___ home early.", "went"), ("On Fridays I usually ___ by bus.", "go")]),
    ("copula", "主谓一致", "is / are", [("These boxes ___ empty.", "are"), ("The music ___ loud.", "is")]),
    ("article", "不定冠词", "a / an", [("She bought ___ umbrella.", "an"), ("He is ___ university student.", "a")]),
    ("pronoun", "宾格代词", "she / her", [("Please call ___ tomorrow.", "her"), ("Yesterday ___ called me.", "she")]),
    ("duration", "时间介词", "for / since", [("They have lived here ___ 2018.", "since"), ("I have waited ___ two hours.", "for")]),
)


# Roles describe the cognitive demand of each authored family.
ROLES = {
    "power": "diagnostic", "sum": "consolidation", "integral": "mock", "secant": "recall",
    "chain": "variation", "motion": "transfer", "two_rates": "mixed", "tank": "transfer",
    "force": "diagnostic", "speed": "recall", "work": "consolidation", "energy": "mock",
    "momentum": "variation", "net": "mixed", "count": "diagnostic", "past": "variation",
    "copula": "recall", "article": "consolidation", "pronoun": "mock", "duration": "variation",
}


# Reference calculations use finite algebraic identities or physical definitions.
VARIANT_REFERENCE = {
    "power": lambda exponent, x: sum(x ** (exponent - 1) for _ in range(exponent)),
    "sum": lambda a, b: ((9*a + 3*b) - (a+b)) // 2,
    "integral": lambda a, b: Fraction(b * (a*b), 2),
    "secant": lambda a, b: a+b,
    "chain": lambda a, b: a * ((a*b+2)**2 - (a*b)**2) // 2,
    "motion": lambda a, b: a*((b+1)**2 - (b-1)**2)//2,
    "two_rates": lambda a, b: a*((b+1)**2 - (b-1)**2)//2 - a*b,
    "tank": lambda a, b: a*((b-1)**2 - (b+1)**2)//2,
    "force": lambda a, b: sum([b]*a),
    "speed": lambda distance, seconds: len(range(seconds, distance+1, seconds)),
    "work": lambda a, b: sum([a]*b),
    "energy": lambda a, b: Fraction(sum([b*b]*a), 2),
    "momentum": lambda a, b: sum([b]*a),
    "net": lambda a, b: sum((a, -b)),
}


@lru_cache(maxsize=1)
def retirement_log():
    """Load shipped, append-only decisions. An empty list is a valid release."""
    path = files(__package__).joinpath("exam_retirements.json")
    data = json.loads(path.read_text(encoding="utf8"))
    if data["schema"] != 1:
        raise ValueError("Unknown exam retirement schema")
    index = {}
    for entry in data["decisions"]:
        key = (entry["fingerprint"], entry["revision"])
        if (key in index or not re.fullmatch(r"[0-9a-f]{64}", key[0]) or type(key[1]) is not int or key[1] < 1
                or any(not entry[k].strip() for k in ("approved_by", "reason", "policy_version"))
                or datetime.fromisoformat(entry["effective_at"]).utcoffset() is None):
            raise ValueError("Invalid or duplicate exam retirement decision")
        index[key] = entry
    return index


def retirement(item):
    entry = retirement_log().get((item["fingerprint"], item["revision"]))
    if entry and datetime.fromisoformat(entry["effective_at"]) <= datetime.now().astimezone():
        return entry
    return None


@lru_cache(maxsize=12)
def _templates(track, generated):
    return tuple(_build_bank(track, generated=generated))


def bank(track, *, generated=False):
    # Callers may annotate a frozen paper or an exported sample, never the cached bank.
    return [{**item, "key": dict(item["key"])} for item in _templates(track, generated)]


def _build_bank(track, *, generated=False):
    if track not in TRACKS:
        raise ToolError("E_SCHEMA", "未知测评专项")
    rows = []
    def add(family, objective, prompt, key, kind, reference, variation):
        rows.append({"bank_id": f"{track}.{family}.{fingerprint(prompt)[:16]}", "revision": 1,
                     "family": family, "objective": objective, "kind": ROLES[family],
                     "difficulty": "应用" if ROLES[family] in ("transfer", "mixed") else "基础",
                     "difficulty_basis": "estimated", "variation_mode": variation,
                     "prompt": prompt, "key": {"type": kind, "expected": str(key)},
                     "rubric": reference, "level": "V2", "validator": "objective-bank.v1",
                     "fingerprint": fingerprint(prompt)})
    for family, objective, template, solve, vectors in NUMERIC.get(track, ()):
        variants = list(vectors)
        if generated:
            known = {(a, b) for a, b, _ in vectors}
            pairs = ((a, b) for a in range(2, 10) for b in range(a + 1, a + 8))
            if family == "speed":
                pairs = ((speed * seconds, seconds) for speed in range(2, 10) for seconds in range(3, 9))
            for a, b in pairs:
                if (a, b) in known:
                    continue
                expected = VARIANT_REFERENCE[family](a, b)
                if isinstance(expected, Fraction) and expected.denominator != 1:
                    expected = Decimal(expected.numerator) / expected.denominator
                variants.append((a, b, expected))
        for a, b, expected in variants:
            if Fraction(solve(a, b)) != Fraction(expected):
                raise ValueError("Template disagrees with independent reference: " + family)
            add(family, objective, template.format(a=a, b=b), expected, "numeric",
                objective + "；按题干指定单位判定数值。", "parameter")
    if track == "language":
        for family, objective, choices, examples in ENGLISH:
            variants = list(examples)
            if generated:
                if family == "copula":
                    for singular, plural in (("window","windows"), ("ticket","tickets"), ("flower","flowers"),
                                             ("pencil","pencils"), ("chair","chairs"), ("lamp","lamps")):
                        variants.extend([(f"The {singular} ___ red.", "is"), (f"The {plural} ___ red.", "are")])
                elif family == "article":
                    for noun, key in (("apple","an"), ("egg","an"), ("orange","an"), ("book","a"),
                                      ("pencil","a"), ("uniform","a"), ("hour","an"), ("European map","a")):
                        variants.append((f"I need ___ {noun}.", key))
                elif family == "count":
                    for noun, key in (("apples","fewer"), ("coins","fewer"), ("tickets","fewer"),
                                      ("rice","less"), ("sand","less"), ("milk","less")):
                        variants.append((f"We bought ___ {noun} this time.", key))
                elif family == "past":
                    for action in ("to the library", "to school", "to class", "to the park", "to work", "to the shops"):
                        variants.extend([(f"Yesterday I ___ {action}.", "went"),
                                         (f"Every Monday I ___ {action}.", "go")])
                elif family == "pronoun":
                    for position in ("the captain", "the coach", "the host", "the guide", "the nurse", "the teacher"):
                        variants.extend([(f"As {position}, ___ spoke first.", "she"),
                                         (f"I know {position}. I thanked ___ today.", "her")])
                else:
                    for number in range(2, 22):
                        variants.extend([(f"I have worked here ___ {number} months.", "for"),
                                         (f"I have lived here ___ {1990+number}.", "since")])
            for sentence, answer in variants:
                if choices.split(" / ").count(answer) != 1 or sentence.count("___") != 1:
                    raise ValueError("Invalid constrained language item: " + family)
                skill = ("一般现在时与过去时" if family == "past" else
                         ("主格代词" if answer == "she" else "宾格代词") if family == "pronoun" else objective)
                rubric = tense_feedback(answer) if family == "past" else skill + "；按句中语境选择，忽略大小写。"
                add(family, skill, f"Choose {choices}. {sentence} 只填所选单词。", answer, "exact", rubric, "lexical")
    if len({row["fingerprint"] for row in rows}) != len(rows):
        raise ValueError("Duplicate item prompt")
    for row in rows:
        validate_key(row["key"])
    return rows


OBJECTIVE_ALIASES = {
    "power": ("幂法则", "power rule", "幂函数求导"), "chain": ("链式法则", "chain rule", "复合求导"),
    "integral": ("定积分", "definite integral", "definite integrals"), "force": ("牛顿第二定律", "newton's second law"),
    "count": ("可数名词", "countable nouns"), "article": ("不定冠词", "indefinite articles"),
}


def tense_feedback(answer):
    return ("时间语境表示重复发生的习惯，使用一般现在时。"
            if answer == "go" else "时间语境指已结束的过去时间，使用一般过去时。")


def objective_matches(node, objective, aliases=()):
    def normalize_label(value):
        return " ".join(value.casefold().replace("’", "'").replace("‘", "'").split())

    label = normalize_label(node.get("name", "") + " " + node.get("desc", ""))
    for term in (objective, *aliases):
        if term:
            term = normalize_label(term)
            boundary = r"(?<![a-z不])" if term.startswith("定积分") else r"(?<![a-z])"
            if re.search(boundary + re.escape(term) + r"(?![a-z])", label):
                return True
    return False


def eligible_tracks(node):
    return [track for track in TRACKS if any(objective_matches(node, item["objective"], OBJECTIVE_ALIASES.get(item["family"], ()))
                                             for item in bank(track))]


def candidate_groups(track, past_prompts, fingerprints=(), node=None, retired=()):
    retired = set(retired)
    seen = set(fingerprints) | {fingerprint(prompt) for prompt in past_prompts}
    groups = {}
    for item in bank(track, generated=True):
        if (retirement(item) or (item["fingerprint"], item["revision"]) in retired
                or item["fingerprint"] in seen):
            continue
        if node is not None and not objective_matches(node, item["objective"], OBJECTIVE_ALIASES.get(item["family"], ())):
            continue
        groups.setdefault(item["family"], []).append(item)
    return groups


def available_sizes(groups, *, bound=False):
    if bound:
        capacity = sum(map(len, groups.values()))
    else:
        capacity = len(groups) if len({ROLES[family] for family in groups}) > 1 else 0
    return [size for size in (3, 6) if size <= capacity]


def freeze(track, recent_families, past_prompts, fingerprints=(), node=None, size=3, retired=()):
    groups = candidate_groups(track, past_prompts, fingerprints, node, retired)

    random = SystemRandom()
    recent = Counter(recent_families)
    families = list(groups)
    random.shuffle(families)
    families.sort(key=lambda family: recent[family])
    if node is not None:
        pool = {family: random.sample(groups[family], len(groups[family])) for family in families}
        selected = []
        while len(selected) < size:
            layer = [pool[family].pop() for family in families if pool[family]]
            if not layer:
                raise ToolError("E_CONFLICT", "当前目标的未曝光试题不足，请继续节点练习")
            selected.extend(layer[:size-len(selected)])
        return [{**item, "id": uuid4().hex} for item in selected]
    count = size
    for selection in combinations(families, count):
        if not selection:
            continue
        if node is None and len({ROLES[f] for f in selection}) < 2:
            continue
        return [{**random.choice(groups[family]), "id": uuid4().hex} for family in selection]
    raise ToolError("E_CONFLICT", "符合目标的未曝光题目不足。可以返回课程做新练习，或选择其他专项。")


def grade(items, answers, voided):
    marks = []
    for item in items:
        answer = answers.get(item["id"], "")
        mark = "void" if item["id"] in voided else "blank" if not answer.strip() else check_answer(item["key"], answer)[0]
        reference = item["key"]["expected"]
        tense = item.get("family") == "past" and reference in {"go", "went"}
        marks.append({"id": item["id"], "prompt": item["prompt"], "answer": answer, "mark": mark,
                      "reference": reference, "rubric": tense_feedback(reference) if tense else item["rubric"],
                      "objective": "一般现在时与过去时" if tense else item["objective"]})
    return {"correct": sum(m["mark"] == "ok" for m in marks), "possible": sum(m["mark"] != "void" for m in marks),
            "items": marks}


def effective_grade(items, answers, reviews):
    voided = {review["item_id"] for review in reviews if review["action"] == "void"}
    voided.update(item["id"] for item in items if retirement(item))
    return grade(items, answers, voided), voided
