"""Shared web and MCP contracts for independent papers and optional media."""
from .course import ID, SID, TEXT

PAPER = {"paper_id": ID}
REV = {"revision": {"type": "integer", "minimum": 1}}
TARGET = {**SID, "node_code": ID}
TRACK = {"track": {"enum": ["math", "science", "language"]}}
ANSWERS = {"answers": {"type": "array", "maxItems": 6, "items": {
    "type": "object", "properties": {"id": ID, "answer": {"type": "string", "maxLength": 500}},
    "required": ["id", "answer"], "additionalProperties": False}}}
ROUTES = {
    "exam/state": ({**SID, **PAPER, "node_code": ID, "include_choices": {"type": "boolean"}}, []),
    "exam/history": ({"before_id": ID}, []),
    "exam/prepare": ({**TARGET, **TRACK, "purpose": {"enum": ["node", "specialty"]},
                       "size": {"enum": [3, 6]}, "duration_minutes": {"enum": [0, 10, 20]}}, [*TARGET, *TRACK]),
    "exam/start": (PAPER, list(PAPER)),
    "exam/save": ({**PAPER, **REV, **ANSWERS}, [*PAPER, *REV, *ANSWERS]),
    "exam/submit": ({**PAPER, **REV, **ANSWERS, "independent": {"type": "boolean"},
                     "use_saved": {"type": "boolean"}, "confirm_blank": {"type": "boolean"}},
                    [*PAPER, *REV, *ANSWERS, "independent"]),
    "exam/abort": ({**PAPER, **REV}, [*PAPER, *REV]),
    "exam/appeal": ({**PAPER, "item_id": ID, "reason": TEXT}, [*PAPER, "item_id", "reason"]),
    "media/list": (TARGET, list(TARGET)),
    "media/check": ({**TARGET, "resource_id": ID}, [*TARGET, "resource_id"]),
    "media/record": ({**TARGET, "path_id": ID, "resource_id": ID, "action": {"enum": ["recall", "skip", "watched", "opened"]},
                      "answer": TEXT, "activity_revision": ID}, [*TARGET, "path_id", "resource_id", "action"]),
}
READ_ONLY = {"exam/state", "exam/history", "media/list"}
