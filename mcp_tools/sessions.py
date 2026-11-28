"""MCP handlers for sessions."""

from briefing import BRIEF_SECTIONS, _audience_key, brief_quality, brief_status
from errors import ToolError
from plan_contracts import ASSESSMENT_PROFILE
from learning_policy import optional_plan_inputs
from schema_catalog import SCHEMAS
from validate import SchemaError, validate
from .common import need, need_session


def t_session_open(st, args):
    raw_goal = need(args, "raw_goal")
    title = args.get("title", " ".join(raw_goal.split())[:60]).strip()
    if not title or not raw_goal.strip():
        raise ToolError("E_SCHEMA", "标题和原始目标须包含非空白内容")
    res = st.session_open(title, raw_goal)
    return {"ok": True, "session_id": res["session_id"], "stage": res["stage"],
            "note": "阶段 A：先出目标回执卡，确认后再进 B"}


def t_goal_confirm(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    before = st.goal_get(sid) or {}
    changes = args.get("constraints", {})
    constraints = {**before.get("constraints", {}), **changes}
    for key, value in changes.items():
        if value is None:
            constraints.pop(key, None)
    if "baseline" in args:
        constraints["baseline"] = args["baseline"]
    if "daily_minutes" in args.get("constraints", {}) and changes["daily_minutes"] is None:
        constraints.pop("daily_minutes", None)
        constraints.pop("daily_cap_min", None)
    daily = constraints.get("daily_minutes")
    if daily is not None and (type(daily) is not int or daily <= 0):
        raise ToolError("E_SCHEMA", "constraints.daily_minutes 要是正整数")
    profile = constraints.get("assessment_profile")
    if profile is not None:
        profile = {"require_local_scan": False, **profile}
        constraints["assessment_profile"] = profile
        errors = validate(profile, ASSESSMENT_PROFILE, "$.constraints.assessment_profile")
        if errors:
            raise SchemaError(errors)
        if set(profile["units"]) & set(profile.get("excluded_units", [])):
            raise ToolError("E_SCHEMA", "同一个考试单元不能同时纳入与排除")
    required = [item.strip() for item in constraints.get("required_criteria", [])]
    if len(set(required)) != len(required):
        raise ToolError("E_SCHEMA", "required_criteria 不能重复")
    if "required_criteria" in constraints:
        constraints["required_criteria"] = required
    res = st.goal_confirm(
        sid, terminal=need(args, "terminal"),
        deadline=args.get("deadline", before.get("deadline") or ""),
        hours_week=args.get("hours_week", before.get("hours_week") or 0),
        constraints=constraints,
        success_backup=args.get("success_backup", ""),
    )
    return {"ok": True, "goal": res, "stage": res["stage"],
            "optional_plan_inputs": optional_plan_inputs(st.goal_get(sid))}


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
