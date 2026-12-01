"""Compile release-owned teaching instructions before reserving the provider budget."""
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
import json
import os

from errors import ToolError
from . import prompts

ACTIONS = {
    "guided_recall": "diagnose_recall", "intent": "classify", "knowledge_answer": "answer_or_explore", "domain_profile": "suggest_profile",
    "course_plan": "propose_plan", "replan_segment": "propose_revision", "practice_question": "draft_question",
    "practice_alignment": "check_alignment", "answer_review": "review_submission",
    "method_lesson": "teach", "method_review": "review_method", "research_compare": "compare_sources",
    "checkpoint_review": "review_checkpoint", "practice_cycle_candidates": "propose_practice",
    "memory_candidates": "propose_cards", "memory_recall_review": "review_recall",
}


@lru_cache(maxsize=1)
def master():
    return files("learning_ai").joinpath("teaching_policy_v1.txt").read_text(encoding="utf8").strip()


STRATEGIES = {
    "mathematics": "优先核对定义域、单位与关键推导。",
    "programming": "分开核对设计、测试与边界，区分运行记录与参考输出。",
    "running": "记录实践与恢复，自报和实测分开。",
    "general": "按当前目标和已有证据选择方法。",
}


def compile_task(task, instructions, schema, context=None):
    if task not in ACTIONS:
        raise ToolError("E_MODEL_CONFIG", "此活动不允许模型介入")
    version = os.environ.get("STUDY_TEACHING_POLICY", "1.0.0")
    if version == "1.0.0":
        profile = (context or {}).get("domain_strategy")
        domain = profile.get("domain") if isinstance(profile, dict) else None
        strategy = STRATEGIES.get(domain, STRATEGIES["general"]) if isinstance(domain, str) else STRATEGIES["general"]
        instructions = f"{master()}\n{strategy}\n当前唯一授权任务：{task} / {ACTIONS[task]}。\n{instructions}"
    elif version != "legacy":
        raise ToolError("E_MODEL_CONFIG", "未知教学策略版本")
    digest = sha256(json.dumps([instructions, schema], ensure_ascii=False,
                               sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return instructions, {"policy_version": version, "task_prompt_version": prompts.VERSION,
                          "prompt_hash": digest, "strategy_version": "1", "schema_version": "1"}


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
