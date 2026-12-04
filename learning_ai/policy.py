"""Compile release-owned teaching instructions before reserving the provider budget."""
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
import json
import os
from unicodedata import normalize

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
    "translate_inquiry": "answer",
    "review_quiz": "question seen_questions learner_materials explanation",
    "review_quiz_check": "items seen_questions scenario_policy question source_example",
    "lesson_help": "topic original example",
    "guided_recall": "objective lesson_reference prerequisites node_strategy student_recall",
    "intent": "question",
    "knowledge_answer": "question relation parent learner_materials learner_material_versions memory",
    "domain_profile": "goal baseline rules",
    "course_plan": ("terminal hours_week deadline raw_goal materials constraints workspace_materials learning_preferences "
                    "domain_strategy research_sources research_basis related_inquiries prior_ability_candidates learner_confirmed_subjects"),
    "replan_segment": ("goal constraints anchor instruction domain_strategy scope nodes omitted_node_count recent_gaps "
                       "remaining_minutes remaining_checkpoint_minutes sources domain_research teaching_mode workspace_materials "
                       "learning_preferences prior_ability_candidates"),
    "practice_question": ("node practice lesson recent_prompts assessment_purpose node_strategy research previous_exercise "
                          "practice_role prior_ability_candidate"),
    "course_first_exercise": "node practice lesson domain_strategy learner_goal first_exercise",
    "practice_alignment": "node practice lesson node_strategy domain_strategy learner_goal first_exercise practice_role exercises",
    "answer_review": "prompt reference answer node_strategy supporting_evidence transfer_rubric answer_key frozen_criteria",
    "reasoning_check": "prompt reference checks",
    "method_lesson": "topic objective strategy terms sources",
    "method_review": "node scope method steps_to_review submissions node_strategy",
    "research_compare": "topic sources",
    "checkpoint_review": "domain_strategy method_requirements criteria submission",
    "practice_cycle_candidates": "goal domain count language previous_feedback observations",
    "memory_candidates": "material count",
    "memory_recall_review": "question reference answer",
}
_PRIVATE_FIELDS = frozenset({"account_id", "user_id", "username", "workspace_key", "workspace_namespace", "quota_policy",
                             "csrf_token", "csrf_digest", "token_digest", "password", "password_hash", "api_key",
                             "activation_code", "current_password", "new_password"})
_INQUIRY_RECORDS = {"parent": {"question", "previous_model_answer"}, "memory": {"front", "back", "kind", "revision"},
                    "learner_material_versions": {"title", "revision"}}
_PROFILE = frozenset("baseline_evidence confidence default_method domain domains goal_type level profile_id "
                     "research_depth safety subjects support".split())
_STRATEGY = frozenset("case_id confidence domains evidence execution exit_criterion label level method node_code "
                      "prerequisites reason source_ids steps subjects suggested_attempts support".split())
_OUTBOUND_RECORDS = {
    "domain_strategy": _PROFILE,
    "node_strategy": _STRATEGY,
    "learning_preferences": {"minutes", "style", "updated_at"},
    "previous_exercise": {"feedback", "prompt", "verdict"},
}
_OUTBOUND_ARRAYS = {
    "related_inquiries": {"answer", "id", "question", "source_status"},
    "frozen_criteria": {"id", "kind", "text"},
    "recent_gaps": {"node", "result", "question", "feedback"},
    "seen_questions": {"en", "zh"},
}


def _require_records(value, keys, *, multiple=False):
    items = value if multiple else [value]
    if not isinstance(items, list) or any(not isinstance(item, dict) or not item.keys() <= keys for item in items):
        raise ToolError("E_MODEL_CONFIG", "此任务含有未授权的模型上下文记录")


def _normalized_key(key):
    if not isinstance(key, str):
        return None
    return "".join(char for char in normalize("NFKC", key).casefold() if char.isalnum())


_PRIVATE_KEY_FORMS = frozenset(map(_normalized_key, _PRIVATE_FIELDS))


def validate_outbound(task, context):
    fields = _EGRESS_FIELDS.get(task)
    if fields is None or not isinstance(context, dict) or not context.keys() <= set(fields.split()):
        raise ToolError("E_MODEL_CONFIG", "此任务含有未授权的模型上下文字段")
    stack = [(context, 0)]
    while stack:
        value, depth = stack.pop()
        if isinstance(value, dict) and depth <= 20 and not ({_normalized_key(key) for key in value} &
                                                             (_PRIVATE_KEY_FORMS | {None})):
            stack.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, (list, tuple)) and depth <= 20:
            stack.extend((item, depth + 1) for item in value)
        elif value is not None and type(value) not in (str, int, float, bool):
            raise ToolError("E_MODEL_CONFIG", "此任务含有未授权的模型上下文内容")
    for field, keys in _OUTBOUND_RECORDS.items():
        if field in context:
            _require_records(context[field], keys)
    for field, keys in _OUTBOUND_ARRAYS.items():
        if field in context:
            _require_records(context[field], keys, multiple=True)
    if "constraints" in context:
        _require_records(context["constraints"], {"baseline", "daily_minutes", "daily_cap_min",
                                                  "required_mastery", "required_criteria"})
    if task == "knowledge_answer":
        for field, keys in _INQUIRY_RECORDS.items():
            if field in context and not (field == "parent" and isinstance(context[field], str)):
                _require_records(context[field], keys, multiple=field == "learner_material_versions")
    elif task == "domain_profile" and "rules" in context:
        _require_records(context["rules"], _PROFILE)
    elif task == "method_lesson" and "strategy" in context:
        _require_records(context["strategy"], _STRATEGY)


def outbound_context(task, context):
    validate_outbound(task, context)
    profile_field = "rules" if task == "domain_profile" else "domain_strategy"
    profile = context.get(profile_field, {})
    if "profile_id" in profile:
        return {**context, profile_field: {key: value for key, value in profile.items() if key != "profile_id"}}
    return context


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
