"""JSON schemas for guided plans and assessment tools."""

from domain_constants import TASK_KINDS
from schema_catalog import read_schema

TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
CODE = {"type": "string", "pattern": r"^\S+$"}
PLAN_CONTRACT_VERSION = 2
MAX_NEW_TERMS = 4
MEDIA_KIND = {"type": "string", "enum": ["audio", "image"]}
GATE_TYPE = {"type": "string", "enum": ["demo", "recall", "score", "time"]}

LESSON = {
    "type": "object", "additionalProperties": False,
    "required": ["explanation", "example", "minutes"],
    "properties": {
        "explanation": TEXT,
        "minutes": {"type": "integer", "minimum": 1},
        "example": {"type": "object", "additionalProperties": False,
                    "required": ["prompt", "walkthrough"],
                    "properties": {"prompt": TEXT, "walkthrough": TEXT}},
        "terms": {"type": "array", "items": TEXT, "description": "讲解实际用到的术语，包括新词和前置课已讲的旧词"},
        "new_terms": {"type": "array", "items": TEXT,
                      "description": "本课首次引入的术语，最多四个。给每个新词填写一张 cards 术语卡。"},
        "max_new_terms": {"type": "integer", "minimum": 0, "maximum": MAX_NEW_TERMS,
                          "description": "本课新词上限，默认四个。可为短课设更低的上限。"},
        "cards": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["term", "oneline", "contrast"],
            "properties": {"term": TEXT, "oneline": TEXT, "contrast": TEXT, "alias": TEXT},
            "description": "用白话解释一个新词，并给一个短对比。别名可选。",
        }},
        "pitfalls": {"type": "array", "maxItems": 5, "items": TEXT},
        "resource_ids": {"type": "array", "maxItems": 8, "items": TEXT},
    },
}
GUIDELINE_BASIS = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "edition", "source", "as_of"],
    "properties": {"title": TEXT, "edition": TEXT, "source": TEXT,
                   "as_of": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}},
}
REQUIRED_CRITERIA = {"type": "array", "maxItems": 84, "items": TEXT}
NUMERIC_RULES = {
    "type": "array", "maxItems": 12,
    "items": {
        "type": "object", "additionalProperties": False,
        "required": ["id", "metric"],
        "properties": {
            "id": {**TEXT, "description": "判据编号，criteria 的第一项是 c1，后续依次 c2、c3"},
            "metric": {"type": "string", "enum": ["count", "active_rate_per_minute",
                       "max_gap_seconds", "active_fraction", "mean_abs_error", "max_abs_error",
                       "hit_rate", "false_alarm_rate", "false_alarm_ratio", "brier", "success_rate"]},
            "min": {"type": "number"}, "max": {"type": "number"},
            "min_samples": {"type": "integer", "minimum": 1},
            "probability_threshold": {"type": "number", "minimum": 0, "maximum": 1},
            "window_seconds": {"type": "number", "minimum": 0.001, "maximum": 86400},
            "event_gap_tolerance_seconds": {"type": "number", "minimum": 0.001, "maximum": 86400},
        },
    },
}
FORECAST_OBSERVATIONS = {"type": "array", "maxItems": 20000, "items": {
            "type": "object", "required": ["probability", "observed"], "additionalProperties": False,
            "properties": {"probability": {"type": "number", "minimum": 0, "maximum": 1},
                           "observed": {"type": "boolean"}}}}
ERROR_OBSERVATIONS = {"type": "array", "maxItems": 20000, "items": {
            "type": "number", "minimum": -1000000000, "maximum": 1000000000}}

MEASUREMENT_DATA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "duration_seconds": {"type": "number", "minimum": 0.001, "maximum": 86400},
        "event_seconds": {"type": "array", "maxItems": 20000, "items": {"type": "number", "minimum": 0}},
        "active_intervals": {"type": "array", "maxItems": 5000, "items": {
            "type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "number", "minimum": 0}}},
        "trials": {"type": "object", "description": "按成功率规则的判据 ID 分组，例如 c1 或 c2",
                   "additionalProperties": {"type": "object", "required": ["successes", "attempts"],
                   "additionalProperties": False, "properties": {
                       "successes": {"type": "integer", "minimum": 0, "maximum": 20000},
                       "attempts": {"type": "integer", "minimum": 1, "maximum": 20000}}}},
        "forecasts": FORECAST_OBSERVATIONS,
        "errors": ERROR_OBSERVATIONS,
        "forecasts_by_criterion": {"type": "object", "additionalProperties": FORECAST_OBSERVATIONS,
                                   "description": "预报样本按判据编号分组"},
        "errors_by_criterion": {"type": "object", "additionalProperties": ERROR_OBSERVATIONS,
                                "description": "误差样本按判据编号分组"},
    },
}

ASSESSMENT_PROFILE = {
    "type": "object", "additionalProperties": False,
    "required": ["units", "language", "format"],
    "properties": {
        "units": {"type": "array", "minItems": 1, "items": TEXT},
        "excluded_units": {"type": "array", "items": TEXT},
        "language": TEXT, "format": TEXT,
        "require_local_scan": {"type": "boolean"}, "require_source_quotes": {"type": "boolean"},
    },
}
ASSESSMENT_TAGS = {
    "type": "object", "additionalProperties": False,
    "required": ["unit", "language", "format"],
    "properties": {"unit": TEXT, "language": TEXT, "format": TEXT},
}
CHECKPOINT_RESULTS = {
    "type": "array", "minItems": 0, "maxItems": 12,
    "items": {
        "type": "object", "additionalProperties": False,
        "required": ["id", "status", "evidence"],
        "properties": {
            "id": TEXT,
            "status": {"type": "string", "enum": ["pass", "fail", "undecidable"]},
            "evidence": TEXT,
            "artifact_id": TEXT,
        },
    },
}

SKILL_SCHEMA = {
    "type": "object",
    "required": ["code", "name", "practice", "minutes"],
    "additionalProperties": False,
    "properties": {
        "code": CODE, "name": TEXT, "practice": TEXT,
        "minutes": {"type": "integer", "minimum": 1},
        "requires": {"type": "array", "items": CODE},
        "teaching": LESSON,
    },
}

BAND_SCHEMA = {
    "type": "object",
    "required": ["name", "skills", "checkpoint"],
    "additionalProperties": False,
    "properties": {
        "name": TEXT,
        "skills": {"type": "array", "minItems": 1, "maxItems": 12, "items": SKILL_SCHEMA},
        "checkpoint": {
            "type": "object",
            "required": ["task", "criteria"],
            "additionalProperties": False,
            "properties": {
                "task": TEXT, "type": GATE_TYPE,
                "criteria": {"type": "array", "minItems": 1, "maxItems": 12, "items": TEXT,
                             "description": "按数组顺序编号 c1、c2、c3；covers 和 numeric_rules 使用这些编号"},
                "covers": {"type": "object", "additionalProperties": TEXT,
                           "description": "键是当前阶段的判据编号，值是目标 required_criteria 的原文",
                           "examples": [{"c1": "竖线偏移 ≤0.5mm"}]},
                "criterion_alignment": {"type": "object", "additionalProperties": {
                    "type": "object", "required": ["nodes", "terms"], "additionalProperties": False,
                    "properties": {"nodes": {"type": "array", "minItems": 1, "items": CODE},
                                   "terms": {"type": "array", "minItems": 1, "items": TEXT}}},
                    "description": "按 c1 等判据编号标明教过的能力点与涉及的术语"},
                "numeric_rules": NUMERIC_RULES,
                "sensory_evidence": {"type": "object", "additionalProperties": MEDIA_KIND,
                                     "description": "人工判据 ID 到 audio/image。通过必须附原始产物并记录观察。"},
                "minutes": {"type": "integer", "minimum": 1},
                "retest_minutes": {"type": "integer", "minimum": 1},
            },
        },
    },
}

ANSWER_VERIFICATION = {
    "type": "object", "additionalProperties": False, "required": ["type", "expected"],
    "properties": {"type": {"type": "string", "enum": ["numeric", "exact"]},
                   "expected": {**TEXT, "maxLength": 256},
                   "tolerance": {"type": "number", "minimum": 0, "maximum": 1000000},
                   "case_sensitive": {"type": "boolean"}},
}
PRACTICE_CRITERIA = {"type": "array", "minItems": 1, "maxItems": 6, "items": {
    "type": "object", "required": ["text", "kind"], "additionalProperties": False,
    "properties": {"text": {**TEXT, "maxLength": 240}, "kind": {"type": "string", "enum": ["result", "reasoning"]}}}}
PRACTICE_ROLE = {"type": "string", "enum": ["practice", "transfer"]}
PROBLEM_LABEL = {**TEXT, "maxLength": 120}

EXERCISE_SCHEMA = {
    "type": "object",
    "required": ["node_code", "prompt", "minutes", "reference", "hints"],
    "additionalProperties": False,
    "properties": {
        "node_code": CODE, "prompt": TEXT, "reference": TEXT,
        "minutes": {"type": "integer", "minimum": 1},
        "hints": {"type": "array", "items": TEXT},
        "task_kind": {"type": "string", "enum": list(TASK_KINDS)},
        "assessment": ASSESSMENT_TAGS, "verification": ANSWER_VERIFICATION, "practice_role": PRACTICE_ROLE, "problem_family": PROBLEM_LABEL, "transfer_context": PROBLEM_LABEL,
        "transfer_criterion": {**TEXT, "maxLength": 512},
        "terms": {"type": "array", "items": TEXT, "description": "本题实际要用的已讲术语"},
    },
}

PLAN_PROPERTIES = {
    "session_id": TEXT,
    "base_version": {"type": "integer", "minimum": 0},
    "force": {"type": "boolean"},
    "preview": {"type": "boolean", "description": "检查草案，返回时间、判据及待办，不保存"},
    "practice_exercises": {"type": "array", "maxItems": 252, "items": EXERCISE_SCHEMA,
                           "description": "为路径任意能力点备题，能力点就绪才发题。每点合计最多三道待做题。"},
    "brief_audience": {"type": "string"},
    "skip_research": {**TEXT, "description": "无法调研时用于通识路径，需记录原因。指定测评仍需要对应范围和样题。"},
    "teaching_mode": {"type": "string", "enum": ["guided", "practice_only"]},
    "standard_based": {"type": "boolean"},
    "guideline_basis": GUIDELINE_BASIS,
    "bands": {"type": "array", "minItems": 1, "maxItems": 7, "items": BAND_SCHEMA},
    "first_exercises": {"type": "array", "minItems": 1, "maxItems": 6, "items": EXERCISE_SCHEMA,
                        "description": "总共 1–6 题，同一个能力点至多 3 题"},
    "first_session_minutes": {"type": "integer", "minimum": 1},
    "weeks": {"type": "number", "minimum": 0.5},
    "sessions_per_week": {"type": "number", "minimum": 0.01},
    "session_minutes": {"type": "integer", "minimum": 1},
    "resources": read_schema("pathspec")["properties"]["resources"],
    "external_deps": {"type": "array", "items": {"type": "object"}},
    "budget": {"type": "object"},
    "out_of_scope": {"type": "array", "items": TEXT},
}

PLAN_REQUIRED = ["session_id", "bands", "first_exercises"]
