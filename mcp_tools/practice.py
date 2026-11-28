"""MCP handlers for practice."""

from datetime import date

from coach import Coach, hint_ladder_issue
from coaching.practice import _public_task
from domain_constants import TASK_KINDS
from errors import ToolError
from learning_policy import daily_cap
from lessons import lesson_inventory
from teaching_policy import lesson_prerequisites, validate_taught_content
from assessment_policy import assessment_needs_recompile, check_assessment_tags
from .common import need, need_session, require_current_plan
from learning_core.practice import (
    check_task_session as _check_task_session, log_attempt,
    record_feedback, start_day, submit_attempt,
)


def t_task_add(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    node_code = need(args, "node_code")
    active = st.path_active(sid)
    spec = (active or {}).get("spec", {})
    require_current_plan(st, sid, spec)
    scope = Coach(st).practice_scope(sid, spec)
    if scope:
        allowed = scope["review_nodes"] if args.get("kind") == "review" else scope["ready_nodes"]
        if node_code not in allowed:
            raise ToolError("E_CONFLICT", "当前可练的能力点：%s，请先读 learning_state" % allowed)
    profile = spec.get("launch", {}).get("assessment_profile")
    prompt = need(args, "prompt")
    check_assessment_tags(profile, args.get("assessment"), prompt)
    if scope:
        lessons, _ = lesson_inventory(st, active)
        validate_taught_content("练习 " + node_code, prompt + "\n" + args.get("ref_answer", ""), args.get("terms", []),
                               lesson_prerequisites(spec["nodes"], node_code), lessons,
                               {node["code"]: node["name"] for node in spec["nodes"]})
    hint_warning = hint_ladder_issue(args.get("hints") or [])
    task_kind = args.get("task_kind") or "solve"
    if task_kind not in TASK_KINDS:
        raise ToolError("E_SCHEMA", "task_kind 只认 %s" % "/".join(TASK_KINDS))
    samples = args.get("samples", 1)
    try:
        res = st.task_add(sid, node_code, need(args, "prompt"),
                          args.get("kind", "new"), args.get("ref_answer", ""),
                          args.get("due_at", ""), hints=args.get("hints") or [],
                          task_kind=task_kind, samples=samples,
                          est_minutes=float(args.get("est_minutes") or 0), assessment=args.get("assessment"),
                          verification=args.get("verification"), practice_role=args.get("practice_role", "practice"),
                          problem_family=args.get("problem_family"), transfer_context=args.get("transfer_context"),
                          transfer_criterion=args.get("transfer_criterion"))
    except ValueError as exc:
        raise ToolError("E_CONFLICT", str(exc))
    out = {"ok": True, **res}
    if hint_warning:
        out["hint_warning"] = hint_warning
    return out


def t_task_next(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    active = st.path_active(sid)
    goal = st.goal_get(sid) or {}
    if "extension_minutes" in args or args.get("lesson_only") or goal.get("hours_week") or daily_cap(goal.get("constraints", {})) or (active and (
        active["spec"].get("launch") or assessment_needs_recompile(goal, active["spec"])
    )):
        return t_day_start(st, args)
    minutes = args.get("minutes", 30)
    paused = st.is_paused(sid)
    if paused:
        return t_day_start(st, args)
    res = st.task_next(sid, minutes)
    res["tasks"] = [_public_task(t) for t in res["tasks"]]
    res["ok"] = True
    if not res["tasks"]:
        res["hint"] = "没有待做题：先用 task_add 出题，或把日常段标为暂停"
    return res


def t_hint_next(st, args):
    task_id = need(args, "task_id")
    try:
        res = Coach(st).hint(task_id)
    except LookupError as exc:
        raise ToolError("E_NOTFOUND", str(exc))
    res["ok"] = True
    return res


def t_explain(st, args):
    task_id = need(args, "task_id")
    try:
        res = Coach(st).explanation(task_id)
    except LookupError as exc:
        raise ToolError("E_NOTFOUND", str(exc))
    res["ok"] = True
    return res


def t_week_report(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    res = Coach(st).weekly(sid)
    return {"ok": True, **res}


def t_pause_session(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    until = need(args, "until")
    try:
        if date.fromisoformat(until).isoformat() != until:
            raise ValueError()
    except ValueError as exc:
        raise ToolError("E_SCHEMA", "until 必须是 YYYY-MM-DD，指定日期当天恢复") from exc
    res = st.set_pause(sid, until)
    return {"ok": True, **res,
            "note": "到 %s 之前 day_start 不出题；到期自动恢复。" % until}


def t_resume_session(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    return {"ok": True, **st.clear_pause(sid)}


def t_task_drop(st, args):
    tid = need(args, "task_id")
    _check_task_session(st, tid, need(args, "session_id"))
    try:
        res = st.task_drop(tid)
    except KeyError:
        raise ToolError("E_NOTFOUND", "题不存在")
    except ValueError as exc:
        raise ToolError("E_CONFLICT", str(exc))
    return {"ok": True, **res, "note": "没作答的题才能删"}




def t_attempt_log(st, args):
    return log_attempt(st, args)


def t_judge_answer(st, args):
    return record_feedback(st, args)


def t_day_start(st, args):
    return start_day(st, args)


def t_finish(st, args):
    return submit_attempt(st, args)
