"""MCP handlers for planning."""

from errors import ToolError
from lessons import lesson_inventory
from plan_upgrade import path_upgrade_status, upgrade_draft
from path_compiler import compile_path
from planning_workflow import launch_plan, learning_state
from schema_catalog import SCHEMAS
from validate import SchemaError, validate
from .common import need, need_session


def t_map_upsert(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    nodes = need(args, "nodes", list)
    edges = args.get("edges") or []
    errs = validate({"version": "1.0", "session_id": sid, "nodes": nodes, "edges": edges},
                    SCHEMAS["domainmap"])
    if errs:
        raise SchemaError(errs)
    try:
        res = st.map_upsert(sid, nodes, edges)
    except LookupError as exc:
        raise ToolError("E_EDGE", str(exc))
    return {"ok": True, **res}


def t_map_get(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    got = st.map_get(sid)
    if not got:
        return {"ok": True, "found": False}
    return {"ok": True, "found": True, **got}


def t_gate_record(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    dims = need(args, "dims", dict)
    try:
        res = st.gate_record(sid, need(args, "stage"), dims,
                             args.get("reasons") or {}, args.get("risks") or [])
    except ValueError as exc:
        raise ToolError("E_SCHEMA", str(exc))
    res["ok"] = True
    res["note"] = "只记录，不判定：verdict 恒为 NOT_JUDGED"
    return res


def t_path_compile(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    return compile_path(st, sid, need(args, "spec", dict), args)


def t_plan_launch(st, args):
    session = need_session(st, need(args, "session_id"))
    return launch_plan(st, session, args)


def t_plan_upgrade_preview(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    active = st.path_active(sid)
    if not active:
        raise ToolError("E_NOTFOUND", "当前会话没有可升级的路径")
    lessons, _ = lesson_inventory(st, active)
    draft, review = upgrade_draft(sid, active, lessons)
    status = path_upgrade_status(active, st.checkpoint_results(sid, active["id"]))
    return {"ok": True, "path_id": active["id"], "current_version": active["version"],
            "upgrade": status, "draft": draft, "legacy_checks_for_review": review,
            "requires_force": False,
            "next_tool": "plan_launch",
            "review_instructions": ["补齐首练、缺失讲解与排除范围，核对前置关系和时间预算",
                                    "逐项核对旧判据和适用标准，再提交新版草案"]}


def t_learning_state(st, args):
    sid = args.get("session_id")
    if not sid:
        return {"ok": True, "sessions": st.sessions(args.get("limit", 10), args.get("query", "")),
                "next_action": "select_session"}
    return learning_state(st, need_session(st, sid), summary_only=args.get("summary_only", False))
