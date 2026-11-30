"""Shared plan publication, preview and resumption."""

from errors import ToolError
from learning_core.lessons import lesson_inventory
from learning_core.plan_upgrade import path_upgrade_status, upgrade_draft
from learning_core.planning_workflow import launch_plan, learning_state
from .requirements import need, need_session


def publish_plan(st, args):
    session = need_session(st, need(args, "session_id"))
    return launch_plan(st, session, args)


def get_learning_state(st, args, *, review_details=False):
    sid = args.get("session_id")
    if not sid:
        return {"ok": True, "sessions": st.sessions(args.get("limit", 10), args.get("query", "")),
                "next_action": "select_session"}
    return learning_state(st, need_session(st, sid), summary_only=args.get("summary_only", False),
                          review_details=review_details)


def preview_legacy_upgrade(st, args):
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


def preview_plan(st, args):
    return publish_plan(st, {**args, "preview": True})
