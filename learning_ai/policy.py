"""Compile release-owned teaching instructions before reserving the provider budget."""
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
import json
import os

from errors import ToolError
from learning_contracts.vocabulary import TEACHING_FOCUS
from . import prompts

ACTIONS = {
    "translate_inquiry": "translate_existing_explanation",
    "review_quiz": "draft_practice_choices", "review_quiz_check": "verify_practice_choices",
    "lesson_help": "explain_with_another_example",
    "guided_recall": "diagnose_recall", "intent": "classify", "knowledge_answer": "answer_or_explore", "domain_profile": "suggest_profile",
    "course_plan": "propose_plan", "replan_segment": "propose_revision", "practice_question": "draft_question",
    "course_first_exercise": "repair_first_exercise",
    "practice_alignment": "check_alignment", "answer_review": "review_submission", "reasoning_check": "verify_reasoning_quotes",
    "method_lesson": "teach", "method_review": "review_method", "research_compare": "compare_sources",
    "checkpoint_review": "review_checkpoint", "practice_cycle_candidates": "propose_practice",
    "memory_candidates": "propose_cards", "memory_recall_review": "review_recall",
}

_EGRESS_FIELDS = {
    "intent": frozenset({"question"}),
    "knowledge_answer": frozenset({"question", "relation", "parent", "learner_materials",
                                   "learner_material_versions", "memory"}),
    "memory_candidates": frozenset({"material", "count"}),
    "memory_recall_review": frozenset({"question", "reference", "answer"}),
    "reasoning_check": frozenset({"prompt", "reference", "checks"}),
}


def validate_outbound(task, context):
    fields = _EGRESS_FIELDS.get(task)
    if fields is not None and (not isinstance(context, dict) or not context.keys() <= fields):
        raise ToolError("E_MODEL_CONFIG", "此任务含有未授权的模型上下文字段")


@lru_cache(maxsize=1)
def master():
    return files("learning_ai").joinpath("teaching_policy_v1.txt").read_text(encoding="utf8").strip()


_COMPACT_SECTIONS = {
    "intent": (1, 6, 7),
    "translate_inquiry": (6, 7),
    "review_quiz": (4, 6, 7),
    "review_quiz_check": (4, 6, 7),
    "practice_alignment": (4, 5, 6, 7),
    "course_first_exercise": (4, 6, 7),
    "answer_review": (5, 6, 7),
    "reasoning_check": (5, 6, 7),
}


@lru_cache(maxsize=8)
def _task_policy(task, compact):
    full = master()
    if not compact or task not in _COMPACT_SECTIONS:
        return full
    introduction, *sections = full.split("\n\n【")
    return introduction + "".join("\n\n【" + sections[index - 1] for index in _COMPACT_SECTIONS[task])


def compile_task(task, instructions, schema, context=None, *, compact=False):
    if task not in ACTIONS:
        raise ToolError("E_MODEL_CONFIG", "此活动不允许模型介入")
    version = os.environ.get("STUDY_TEACHING_POLICY", "1.0.0")
    strategy_id = "legacy"
    if version == "1.0.0":
        context = context or {}
        profile = next((context.get(key) for key in ("node_strategy", "domain_strategy", "strategy")
                        if isinstance(context.get(key), dict)), {})
        domains = profile.get("domains", [])
        domain = profile.get("domain") or (domains[0] if isinstance(domains, list) and domains else None)
        domain = domain if isinstance(domain, str) and domain in TEACHING_FOCUS else "general"
        strategy_id = f"2:{domain}"
        focus = TEACHING_FOCUS[domain]
        if (task in ("course_plan", "replan_segment") and profile.get("confidence") == "needs_confirmation"
                and isinstance(domains, list) and len(domains) > 1):
            focus += " 目标涉及多个领域时，把需要厘清的范围纳入前置诊断，避免擅自缩小目标。"
        instructions = f"{_task_policy(task, compact)}\n{focus}\n当前唯一授权任务：{task} / {ACTIONS[task]}。\n{instructions}"
    elif version != "legacy":
        raise ToolError("E_MODEL_CONFIG", "未知教学策略版本")
    digest = sha256(json.dumps([instructions, schema], ensure_ascii=False,
                               sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return instructions, {"policy_version": version, "task_prompt_version": prompts.VERSION,
                          "prompt_hash": digest, "strategy_version": strategy_id,
                          "schema_version": "3" if task in {"answer_review", "course_plan", "practice_question"}
                          else "2" if task == "review_quiz" else "1"}


def allowed_output(value, schema):
    # A provider cannot add commands, state changes or grading evidence to a declared object.
    if isinstance(value, dict) and "properties" in schema:
        fields = schema["properties"]
        return value.keys() <= fields.keys() and all(allowed_output(v, fields[k]) for k, v in value.items())
    if isinstance(value, list) and "items" in schema:
        return all(allowed_output(item, schema["items"]) for item in value)
    return True


def semantic_output(task, value):
    if task in ("answer_review", "practice_alignment"):
        return bool(value["reason"].strip())
    if task in ("checkpoint_review", "method_review"):
        checks = value.get("results", value.get("checks", []))
        keys = [check.get("id", check.get("step")) for check in checks]
        return len(keys) == len(set(keys))
    return True
