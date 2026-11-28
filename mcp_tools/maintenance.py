"""MCP handlers for maintenance."""

from errors import ToolError
from .common import need


def t_template_io(st, args):
    action = need(args, "action")
    try:
        if action == "save":
            res = st.template_io("save", key=need(args, "key"),
                                 body=need(args, "body", dict), notes=args.get("notes", ""))
        elif action == "list":
            res = st.template_io("list")
        elif action == "load":
            res = st.template_io("load", key=need(args, "key"))
        elif action == "review":
            res = st.template_io("review", key=need(args, "key"),
                                 verdict=args.get("verdict", "approved"),
                                 reason=args.get("reason", ""))
        else:
            raise ToolError("E_SCHEMA", "action 只能是 save / review / list / load")
    except LookupError as exc:
        raise ToolError("E_NOTFOUND", str(exc)) from exc
    except ValueError as exc:
        raise ToolError("E_SCHEMA", str(exc)) from exc
    res["ok"] = True
    return res


def t_backup_io(st, args):
    action = need(args, "action")
    if action == "snapshot":
        res = st.snapshot(args.get("scope", "main"))
    elif action == "list":
        res = st.backups()
    elif action == "restore":
        if not args.get("confirm"):
            raise ToolError("E_CONFLICT", "恢复将替换当前库；核对快照名后传 confirm=true")
        try:
            res = st.restore(need(args, "snapshot"))
        except LookupError as exc:
            raise ToolError("E_NOTFOUND", str(exc)) from exc
        except ValueError as exc:
            raise ToolError("E_SCHEMA", str(exc)) from exc
    else:
        raise ToolError("E_SCHEMA", "action 只能是 snapshot / list / restore")
    res["ok"] = True
    return res


def t_template_review(st, args):
    try:
        res = st.template_io("review", key=need(args, "key"),
                             verdict=args.get("verdict", "approved"),
                             reason=args.get("reason", ""))
    except LookupError as exc:
        raise ToolError("E_NOTFOUND", str(exc))
    except ValueError as exc:
        raise ToolError("E_SCHEMA", str(exc))
    res["ok"] = True
    return res
