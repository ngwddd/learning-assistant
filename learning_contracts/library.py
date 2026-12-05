"""Input contracts and operation classifications."""



ID = {"type": "string", "minLength": 1, "maxLength": 128}
FLAG = {"type": "boolean"}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 50}
STYLE = {"type": "string", "enum": ["balanced", "examples", "practice", "theory"]}
TITLE = {"type": "string", "maxLength": 120, "pattern": r"\S"}
REVISION = {"type": "integer", "minimum": 1}
EXTRACTION_WARNINGS = ("pdf_reading_order", "word_comments_omitted", "word_formula_partial", "word_header_footer", "word_hidden_omitted",
                       "word_links_omitted", "word_notes_omitted", "word_numbering", "word_style_partial",
                       "word_symbol_omitted", "word_table_partial", "word_text_box")
QUIZ_SOURCES = {"material_refs": {"type": "array", "maxItems": 3, "items": {"type": "object",
                          "properties": {"id": ID, "revision": REVISION}, "required": ["id", "revision"],
                          "additionalProperties": False}},
               "materials": {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 3000}}}
ROUTES = {
    "workspace/recent": ({"before_id": ID}, []),
    "workspace/discard_draft": ({"id": ID}, ["id"]),
    "workspace/hide": ({"id": ID, "kind": {"enum": ["course", "inquiry"]}}, ["id", "kind"]),
    "quiz/state": ({"id": ID}, ["id"]),
    "quiz/history": ({"id": ID, "retest_id": ID}, ["id", "retest_id"]),
    "quiz/rounds": ({"id": ID, "before_id": ID}, ["id"]),
    "quiz/lesson": ({"session_id": ID, "node_code": ID}, ["session_id", "node_code"]),
    "quiz/prepare": ({"id": ID, "omit_explanation": FLAG, "count": {"enum": [1, 3]},
                      **QUIZ_SOURCES,
                      "scenario": {"enum": ["original", "variant"]},
                      "question": {"type": "string", "maxLength": 8000, "pattern": r"\S"}}, []),
    "quiz/retest": ({"id": ID, "variant_round_id": ID}, ["id"]),
    "quiz/variant": ({"id": ID, **QUIZ_SOURCES}, ["id"]),
    "quiz/submit": ({"id": ID, "index": {"type": "integer", "minimum": 0, "maximum": 3},
                     "option": {"type": "integer", "minimum": 0, "maximum": 3}, "retest_id": ID},
                    ["id", "index", "option"]),
    "network/translate": ({"id": ID}, ["id"]),
    "network/open": ({"id": ID}, ["id"]),
    "library/list": ({"include_archived": FLAG, "before_id": ID}, []),
    "library/extract": ({"filename": TITLE, "data": {"type": "string", "minLength": 1, "maxLength": 1398104},
                         "encoding": {"enum": ["utf-8", "gb18030", "windows-1252"]}},
                        ["filename", "data"]),
    "library/detail": ({"id": ID, "revision": REVISION}, ["id"]),
    "library/open": ({"id": ID, "revision": REVISION}, ["id"]),
    "library/versions": ({"id": ID}, ["id"]),
    "library/save": ({"id": ID, "base_revision": REVISION, "title": TITLE,
                     "full_replacement": FLAG,
                       "extraction": {"type": "object", "properties": {"truncated": FLAG, "page_limit": {"enum": [12]},
                           "warnings": {"type": "array", "maxItems": len(EXTRACTION_WARNINGS),
                                        "items": {"enum": list(EXTRACTION_WARNINGS)}}},
                                      "required": ["truncated"], "additionalProperties": False},
                       "content": {"type": "string", "maxLength": 3000, "pattern": r"\S"}}, ["title", "content"]),
    "library/archive": ({"id": ID, "archive": FLAG}, ["id", "archive"]),
    "profile/preferences": ({}, []),
    "profile/preference_save": ({"style": STYLE, "minutes": {"type": "integer", "minimum": 5, "maximum": 240}}, ["style"]),
    "learning/diagnostics": ({"session_id": ID, "node_code": ID}, ["session_id"]),
    "network/list": ({"parent_id": ID, "before_id": ID, "include_archived": FLAG, "limit": LIMIT,
                      "query": {"type": "string", "maxLength": 200}}, []),
    "network/detail": ({"id": ID, "memory_before_id": ID}, ["id"]),
    "network/archive": ({"id": ID, "archive": FLAG}, ["id", "archive"]),
    "network/course": ({"id": ID, "session_id": ID, "goal": {"type": "string", "maxLength": 3000, "pattern": r"\S"}}, ["id"]),
    "profile/abilities": ({"limit": LIMIT, "before_id": ID}, []),
}
READ_ONLY = {"workspace/recent", "quiz/state", "quiz/history", "quiz/rounds", "network/list", "network/detail", "profile/abilities", "library/list", "library/detail", "library/versions", "library/extract",
             "profile/preferences", "learning/diagnostics"}
