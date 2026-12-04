"""Course generation and submission requests."""

_ID = {"type": "string", "minLength": 1, "maxLength": 128}
INPUTS = {
    "plans/generate": ({"session_id": _ID, "materials": {"type": "array", "maxItems": 5,
                       "items": {"type": "string", "maxLength": 3000}},
                       "material_ids": {"type": "array", "maxItems": 3, "items": _ID},
                       "material_refs": {"type": "array", "maxItems": 3, "items": {"type": "object",
                           "properties": {"id": _ID, "revision": {"type": "integer", "minimum": 1}},
                           "required": ["id", "revision"], "additionalProperties": False}},
                       "repair_draft_id": _ID,
                       "method_execution": {"type": "boolean"},
                       "subjects": {"type": "array", "maxItems": 6,
                                    "items": {"type": "string", "minLength": 1, "maxLength": 80}}}, ["session_id"]),
    "plans/publish": ({"draft_id": _ID}, ["draft_id"]),
    "learning/submit": ({"session_id": _ID, "task_id": _ID, "answer": {"type": "string", "pattern": r"\S",
                         "maxLength": 8000}, "elapsed_s": {"type": "integer", "minimum": 0}}, ["session_id", "task_id", "answer"]),
    "learning/evaluate": ({"session_id": _ID, "task_id": _ID, "attempt_id": _ID,
                           "supporting_evidence": {"type": "string", "pattern": r"\S", "maxLength": 4000}},
                          ["session_id", "task_id", "attempt_id"]),
}
