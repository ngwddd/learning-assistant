"""MCP handlers for practice."""

from datetime import date

from coach import Coach
from coaching.practice import _public_task
from errors import ToolError
from learning_policy import daily_cap
from assessment_policy import assessment_needs_recompile
from .common import need, need_session, require_current_plan
from learning_core.practice import (
    check_task_session as _check_task_session, log_attempt,
    add_task, next_hint, record_feedback, start_day, submit_attempt, week_report,
)


def t_task_add(st, args):
    return add_task(st, args)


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
    return next_hint(st, args)


def t_explain(st, args):
    task_id = need(args, "task_id")
    try:
        res = Coach(st).explanation(task_id)
    except LookupError as exc:
        raise ToolError("E_NOTFOUND", str(exc))
    res["ok"] = True
    return res


def t_week_report(st, args):
    return week_report(st, args)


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
