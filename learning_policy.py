"""Small shared policies for learning evidence, scheduling and task limits."""

from math import ceil
import re

PENDING_PER_NODE = 3
EVIDENCE_FRESH_DAYS = 60
PASS_HINT_MAX = 1
DEFAULT_TASK_MINUTES = 7
PLACEHOLDERS = {"ok", "pass", "yes", "done", "unknown", "none", "na", "todo", "tbd",
                "待补", "略", "无", "占位", "通过", "正确", "答对", "已通过", "合格", "符合要求"}


def has_evidence(value, minimum=4):
    letters = [char.casefold() for char in (value or "") if char.isalnum()]
    return (len(letters) >= minimum and len(set(letters)) >= min(2, minimum)
            and "".join(letters) not in PLACEHOLDERS)


def has_observation(value):
    """Require descriptive evidence rather than a short code or acknowledgement."""
    if not has_evidence(value):
        return False
    detail = re.sub("|".join(sorted(PLACEHOLDERS, key=lambda word: (-len(word), word))), "",
                    value.casefold())
    cjk = re.findall(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]", detail)
    words = set(re.findall(r"[^\W\d_]{2,}", value.casefold())) - PLACEHOLDERS
    return len(cjk) >= 4 or len(words) >= 2


def has_answer(value):
    content = (value or "").strip().casefold()
    return bool(content) and content not in {"todo", "tbd", "placeholder", "占位", "暂缺", "未做", "待补"}


def verified_attempt(attempt):
    if attempt.get("evidence") == "deterministic":
        return bool(has_answer(attempt.get("answer"))) and attempt.get("result") in ("ok", "fail")
    reason = has_observation(attempt.get("judge_reason"))
    if attempt.get("judge"):
        return has_answer(attempt.get("answer")) and reason
    return attempt.get("evidence") == "coach_judged" and reason


def checkpoint_requires_record(gate):
    return any(gate.get(policy) for policy in ("numeric_rules", "covers", "sensory_evidence"))


def assessment_tag_issue(profile, tags, prompt):
    if not profile:
        return None
    unit = tags.get("unit") if isinstance(tags, dict) else None
    if unit not in profile["units"] or unit in profile.get("excluded_units", []):
        return "题目必须标注已核对的考试单元：%s" % profile["units"]
    if tags.get("language") != profile["language"] or tags.get("format") != profile["format"]:
        return "题目语言与题型须符合已确认的资料口径"
    if profile["language"].lower().split("-")[0] == "en":
        cjk = sum("\u3400" <= char <= "\u9fff" for char in prompt)
        latin = sum(char.isascii() and char.isalpha() for char in prompt)
        if cjk > latin:
            return "题面主要是中文，与已确认的英语出题要求不符"
    return None


def daily_cap(constraints):
    for key in ("daily_minutes", "daily_cap_min"):
        value = constraints.get(key)
        if type(value) is int and value > 0:
            return value
    return None


def budget_seconds(elapsed_s, estimated_minutes):
    return elapsed_s or ceil((estimated_minutes or DEFAULT_TASK_MINUTES) * 60)


def optional_plan_inputs(goal):
    goal = goal or {}
    weekly = goal.get("hours_week") or 0
    missing = []
    if not str(goal.get("constraints", {}).get("baseline") or "").strip():
        missing.append("baseline")
    if not weekly:
        missing.append("hours_week")
    return missing
