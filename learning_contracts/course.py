"""Input contracts and operation classifications."""

from .vocabulary import LEVELS, METHODS, RELATIONS
from domain_constants import RESEARCH_DEPTH

ID = {"type": "string", "minLength": 1, "maxLength": 128}
TEXT = {"type": "string", "minLength": 1, "maxLength": 8000, "pattern": r"\S"}
SID = {"session_id": ID}
TASK = {**SID, "task_id": ID}
ROUTES = {
    "knowledge/intent": ({"question": TEXT}, ["question"]),
    "knowledge/interpret": ({"question": TEXT}, ["question"]),
    "model/status": ({}, []),
    "domain/strategy": (SID, list(SID)),
    "domain/profile": ({**SID, "assist": {"type": "boolean"}}, list(SID)),
    "domain/confirm": ({**SID, "node_code": ID, "level": {"enum": list(LEVELS)},
                       "subjects": {"type": "array", "maxItems": 6, "items": ID}, "baseline_evidence": TEXT,
                       "preferred_method": {"enum": list(METHODS)},
                       "source_ids": {"type": "array", "maxItems": 8, "items": ID}},
                       ["session_id", "subjects", "level"]),
    "domain/review": ({**SID, "node_code": ID}, ["session_id", "node_code"]),
    "domain/lesson": ({**SID, "node_code": ID}, ["session_id", "node_code"]),
    "domain/execution": ({**SID, "node_code": ID}, ["session_id", "node_code"]),
    "domain/step": ({**SID, "node_code": ID, "path_id": ID, "revision_id": {"type": "string", "maxLength": 128},
                     "step": ID, "evidence": {"type": "object", "maxProperties": 10}},
                    ["session_id", "node_code", "path_id", "revision_id", "step", "evidence"]),
    "domain/lab": ({**SID, "case": {"enum": ["alternating", "passing_scores"]},
                    "answer": {"type": "object", "properties": {
                        "bounded_by_one": {"type": "boolean"}, "odd_limit": {"type": "integer"},
                        "even_limit": {"type": "integer"}, "rule": ID, "conclusion": ID,
                        "outputs": {"type": "array", "maxItems": 4, "items": {"type": "array", "maxItems": 5,
                                                                               "items": {"type": "integer"}}},
                    }, "additionalProperties": False}},
                   ["session_id", "case", "answer"]),
    "domain/method": ({**SID, "node_code": ID, "method": {"enum": list(METHODS)},
                       "case_id": {"enum": ["alternating", "passing_scores"]}},
                      ["session_id", "node_code", "method"]),
    "domain/research": ({**SID, "topic": {"type": "string", "minLength": 2, "maxLength": 120, "pattern": r"\S"},
                         "depth": {"enum": list(RESEARCH_DEPTH)}}, ["session_id", "topic", "depth"]),
    "knowledge/answer": ({"question": TEXT, "bilingual": {"type": "boolean"}, "parent": TEXT, "parent_id": ID, "omit_parent_answer": {"type": "boolean"}, "memory_id": ID,
                          "material_refs": {"type": "array", "maxItems": 3, "items": {
                              "type": "object", "properties": {"id": ID, "revision": {"type": "integer", "minimum": 1}},
                              "required": ["id", "revision"], "additionalProperties": False}},
                          "mode": {"enum": ["answer", "explore", "memory"]}, "with_practice": {"type": "boolean"},
                          "materials": {"type": "array", "maxItems": 4,
                                        "items": {"type": "string", "maxLength": 3000}},
                          "relation": {"enum": list(RELATIONS)}}, ["question"]),
    "learning/next_exercise": ({**SID, "node_code": ID, "review": {"type": "boolean"}, "activity_revision": ID,
                                "retry_task_id": ID, "optional_transfer": {"type": "boolean"},
                                "diagnostic": {"type": "object", "properties": {"course_id": ID, "node_code": ID},
                                               "required": ["course_id", "node_code"], "additionalProperties": False}},
                               ["session_id", "node_code"]),
    "learning/hint": (TASK, list(TASK)),
    "learning/explain": (TASK, list(TASK)),
    "learning/feedback": ({**SID, "attempt_id": ID}, list(SID)),
    "learning/lesson_help": ({**SID, "node_code": ID}, ["session_id", "node_code"]),
    "learning/checkpoint": ({**SID, "band_code": ID, "submission": TEXT}, ["session_id", "band_code", "submission"]),
    "learning/checkpoint_image": ({**SID, "band_code": ID,
                                    "data": {"type": "string", "minLength": 1, "maxLength": 1398104}},
                                   ["session_id", "band_code", "data"]),
    "learning/review_tasks": ({**SID, "node_code": ID, "optional_transfer": {"type": "boolean"}}, ["session_id", "node_code"]),
    "learning/gate": (SID, list(SID)),
    "learning/week": (SID, list(SID)),
    "learning/graduate": ({**SID, "preview": {"type": "boolean"}}, list(SID)),
    "learning/sources": (SID, list(SID)),
    "plans/history": (SID, list(SID)),
    "plans/compare": ({**SID, "older": {"type": "integer", "minimum": 1}, "newer": {"type": "integer", "minimum": 1}},
                      ["session_id", "older", "newer"]),
    "plans/replan": ({**SID, "after_band": ID, "instruction": TEXT, "band_codes": {
        "type": "array", "items": ID, "minItems": 1, "maxItems": 24}},
        ["session_id", "after_band", "instruction"]),
    "plans/restore_preview": ({**SID, "version": {"type": "integer", "minimum": 1}}, ["session_id", "version"]),
    "plans/apply_replan": ({"draft_id": ID}, ["draft_id"]),
    "plans/cancel_replan": ({"draft_id": ID}, ["draft_id"]),
    "memory/save": ({"front": TEXT, "back": TEXT}, ["front", "back"]),
    "memory/list": ({}, []),
}
MODEL = {"learning/lesson_help", "domain/review", "domain/lesson", "domain/profile", "knowledge/interpret", "domain/research", "knowledge/answer", "learning/next_exercise", "learning/checkpoint", "plans/replan"}
READ_ONLY = {"plans/compare", "learning/review_tasks", "domain/execution", "domain/strategy", "plans/history", "memory/list", "learning/sources", "knowledge/intent", "model/status"}
READ_ONLY.add("learning/feedback")
