"""Application services for maintenance."""

from errors import ToolError
from learning_core.requirements import need


def template_io(st, args):
    action = need(args, "action")
    try:
        if action == "save":
            res = st.template_io("save", key=need(args, "key"),
                                 body=need(args, "body", dict), notes=args.get("notes", ""))
        elif action == "list":
            res = st.template_io("list")
        elif action == "load":
            res = st.template_io("load", key=need(args, "key"), version=args.get("version"))
        elif action == "review":
            res = st.template_io("review", key=need(args, "key"),
                                 version=args.get("version"),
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


def backup_io(st, args):
    action = need(args, "action")
    if action == "snapshot":
        res = st.snapshot(args.get("scope", "main"))
    elif action == "list":
        res = st.backups()
    elif action == "restore":
        raise ToolError("E_CONFLICT", "请由用户在本机终端运行 server.py --restore 快照名，并在终端确认")
    else:
        raise ToolError("E_SCHEMA", "action 只能是 snapshot / list / restore")
    res["ok"] = True
    return res


def template_review(st, args):
    try:
        res = st.template_io("review", key=need(args, "key"),
                             version=args.get("version"),
                             verdict=args.get("verdict", "approved"),
                             reason=args.get("reason", ""))
    except LookupError as exc:
        raise ToolError("E_NOTFOUND", str(exc))
    except ValueError as exc:
        raise ToolError("E_SCHEMA", str(exc))
    res["ok"] = True
    return res
