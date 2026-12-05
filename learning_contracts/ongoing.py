"""Input contracts and operation classifications."""

from .vocabulary import KINDS

ID = {"type": "string", "minLength": 1, "maxLength": 128}
TEXT = {"type": "string", "minLength": 1, "maxLength": 4000, "pattern": r"\S"}
OFFSET = {"type": "integer", "minimum": -840, "maximum": 840}
DAY_ZONE = {"timezone_offset": OFFSET, "timezone": {"type": "string", "maxLength": 80, "minLength": 1}}
MINS = {"type": "integer", "minimum": 1, "maximum": 1440}
ANCHOR = {"session_id": ID, "node_code": ID}

CARD_FIELDS = {"front": TEXT, "back": TEXT, "kind": {"enum": sorted(KINDS)},
               "tag": {"type": "string", "maxLength": 80}, "hint": {"type": "string", "maxLength": 400}}
CARD = {"type": "object", "properties": CARD_FIELDS, "required": ["front", "back"], "additionalProperties": False}
CARDS = {"type": "array", "minItems": 1, "maxItems": 200, "items": CARD}
TASK_FIELDS = {"title": TEXT, "due_at": ID, "minutes": MINS, "recovery": TEXT}
TASKS = {"type": "array", "minItems": 1, "maxItems": 90, "items":
         {"type": "object", "properties": TASK_FIELDS, "required": list(TASK_FIELDS), "additionalProperties": False}}
ROUTES = {
    "memory/extract": ({"material": {"type": "string", "minLength": 1, "maxLength": 10000},
                        "count": {"type": "integer", "minimum": 1, "maximum": 50}}, ["material", "count"]),
    "memory/from_lesson": (ANCHOR, list(ANCHOR)),
    "memory/import": ({**ANCHOR, "knowledge_id": ID, "material_id": ID,
                       "material_revision": {"type": "integer", "minimum": 1}, "title": ID, "material_label": ID,
                       "cards": CARDS}, ["title", "cards"]),
    "memory/preview_import": ({"cards": CARDS}, ["cards"]),
    "memory/items": ({"batch": ID}, []),
    "memory/merge_candidates": ({"id": ID}, ["id"]),
    "memory/change": ({"id": ID, "action": {"enum": ["edit", "pause", "resume", "archive", "restore", "promote", "merge", "defer"]},
                       **CARD_FIELDS, "until": ID, "other_id": ID, "base_revision": {"type": "integer", "minimum": 1}},
                      ["id", "action"]),
    "memory/round": ({"batch": ID, "mode": {"enum": ["quick", "missed", "reinforce", "test", "long"]}}, ["mode"]),
    "memory/start": ({"id": ID, "revision": {"type": "integer", "minimum": 1},
                      "direction": {"enum": ["forward", "reverse"]},
                      "mode": {"enum": ["quick", "missed", "reinforce", "test", "long"]}, "timezone_offset": OFFSET},
                     ["id", "direction", "mode"]),
    "memory/current_recall": ({"event_id": ID}, ["event_id"]),
    "memory/recall": ({"event_id": ID, "action": {"enum": ["hint", "reveal", "submit", "skip", "abandon"]},
                       "answer": {"type": "string", "maxLength": 4000}}, ["event_id", "action"]),
    "memory/manual_review": ({"event_id": ID, "verdict": {"enum": ["correct", "miss", "inconclusive"]}}, ["event_id", "verdict"]),
    "memory/model_review": ({"event_id": ID}, ["event_id"]),
    "memory/stats": ({"batch": ID}, []),
    "memory/review_details": ({"event_id": ID}, ["event_id"]),
    "practice/suggest": ({"goal": TEXT, "domain": ID,
                          "count": {"type": "integer", "minimum": 1, "maximum": 20},
                          "language": {"enum": ["zh", "en"]},
                          "cycle_id": ID}, ["goal", "domain", "count"]),
    "practice/create": ({**ANCHOR, "title": ID, "domain": ID, "goal": TEXT, "tasks": TASKS},
                        ["title", "domain", "goal", "tasks"]),
    "practice/confirm": ({"cycle_id": ID}, ["cycle_id"]),
    "practice/list": ({"plan_id": ID}, []),
    "practice/state": ({"plan_id": ID, "action": {"enum": ["pause", "resume", "stop"]}}, ["plan_id", "action"]),
    "practice/record": ({"task_id": ID, "outcome": {"enum": ["completed", "missed"]},
                         "activity": TEXT, "actual_minutes": MINS, "fatigue": {"type": "integer", "minimum": 0, "maximum": 10},
                         "recovery": TEXT, "performance": TEXT, "conditions": TEXT, "occurred_at": ID,
                         "origin": {"enum": ["user_report", "external_observation"]}, "reference": TEXT}, ["task_id", "outcome"]),
    "practice/correct_missed": ({"task_id": ID}, ["task_id"]),
    "practice/review": ({"cycle_id": ID, "feedback": TEXT}, ["cycle_id", "feedback"]),
    "practice/adjust": ({"cycle_id": ID, "goal": TEXT, "tasks": TASKS, "replace":
                         {"type": "array", "maxItems": 90, "items": ID}}, ["cycle_id", "goal", "tasks"]),
    "agenda/today": (DAY_ZONE, []),
    "agenda/preferences": ({**DAY_ZONE, "today_only": {"type": "boolean"}, "minutes": MINS,
                            "new_cards": {"type": "integer", "minimum": 0, "maximum": 200}},
                           ["minutes", "new_cards"]),
    "agenda/change": ({"task": {"type": "string", "maxLength": 300}, "action": {"enum": ["skip", "defer", "pause", "resume"]},
                       "until": ID, **DAY_ZONE, "priority": {"type": "integer", "minimum": 0, "maximum": 9}},
                      ["task", "action"]),
}
READ_ONLY = {"memory/items", "memory/current_recall", "memory/merge_candidates", "memory/round", "memory/stats", "memory/preview_import", "practice/list", "agenda/today"}
MODEL = {"memory/extract", "memory/model_review", "practice/suggest"}
