"""MCP handlers for sessions."""

from briefing import BRIEF_SECTIONS, _audience_key, brief_quality, brief_status
from errors import ToolError
from schema_catalog import SCHEMAS
from validate import SchemaError, validate
from .common import need, need_session
from learning_core.goals import open_goal, confirm_goal


def t_term_upsert(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    terms = {"version": "1.0", "session_id": sid, "term": need(args, "term"),
             "senses": need(args, "senses", list), "chosen": need(args, "chosen"),
             "basis": args.get("basis") or []}
    for index, sense in enumerate(terms["senses"]):
        if isinstance(sense, dict) and sense.keys() == {"sense"} and isinstance(sense["sense"], str):
            text = sense["sense"].strip()
            terms["senses"][index] = {"label": text, "def": text}
    errs = validate(terms, SCHEMAS["termcard"])
    if errs:
        raise SchemaError(errs)
    res = st.term_upsert(sid, terms["term"], terms["senses"], terms["chosen"], terms["basis"])
    return {"ok": True, **res}


def t_note_upsert(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    kind = need(args, "kind")
    res = st.note_upsert(sid, kind, need(args, "body_md"), args.get("sources") or [],
                         audience=(args.get("audience") or "").strip())
    stage = st.get_session(sid)["stage"]
    if kind == "brief":
        res["stage_note"] = "Domain Brief 已写入"
    return {"ok": True, **res, "stage": stage}


def t_note_get(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    kind = need(args, "kind")
    note = st.note_get(sid, kind, (args.get("audience") or "").strip() or None)
    if not note:
        return {"ok": True, "found": False, "kind": kind}
    return {"ok": True, "found": True, **note}


def t_brief_check(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    audience = (args.get("audience") or "").strip()
    note, issues = brief_status(st, sid, audience or None)
    warns = brief_quality((note or {}).get("body_md") or "") if note else []
    return {"ok": True, "pass": not issues, "missing": issues, "found": bool(note),
            "warnings": warns, "audience": (note or {}).get("audience") or audience,
            "note_id": (note or {}).get("id"),
            "audience_fallback": bool(note and audience and _audience_key(audience) !=
                                      _audience_key(note.get("audience") or "")),
            "required": [name for name, _ in BRIEF_SECTIONS],
            "note": "六类缺一不可：受众 / 术语 / 判据 / 周期 / 投入 / 冲突"}


def t_session_open(st, args):
    return open_goal(st, args)


def t_goal_confirm(st, args):
    return confirm_goal(st, args)
