"""Shared command and learning-state requirements."""

from errors import ToolError
from assessment_policy import assessment_needs_recompile, plan_goal_changed


def need(args, key, kind=str):
    if key not in args or args[key] in (None, ""):
        raise ToolError("E_SCHEMA", "缺少参数 %s" % key)
    value = args[key]
    if kind is int and not isinstance(value, int):
        raise ToolError("E_SCHEMA", "%s 应为整数" % key)
    if kind is list and not isinstance(value, list):
        raise ToolError("E_SCHEMA", "%s 应为数组" % key)
    if kind is dict and not isinstance(value, dict):
        raise ToolError("E_SCHEMA", "%s 应为对象" % key)
    return value


def need_session(st, sid):
    session = st.get_session(sid)
    if not session:
        raise ToolError("E_NOTFOUND", "会话不存在：%s" % sid)
    return session



def require_current_plan(st, sid, spec):
    goal = st.goal_get(sid)
    if plan_goal_changed(goal, spec):
        raise ToolError("E_CONFLICT", "学习目标已变化，请按新目标重新编译路径")
    if assessment_needs_recompile(goal, spec):
        raise ToolError("E_CONFLICT", "考核口径已变化，请核对资料并重新编译路径")
