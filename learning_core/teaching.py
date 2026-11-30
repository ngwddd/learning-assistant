"""Shared lesson lookup, completion and spaced term practice."""

from errors import ToolError
from learning_core.lessons import lesson_inventory, lesson_view
from storage.common import transaction
from term_reviews import confirm_term_reviews
from .retention import record_source_contact
from .requirements import need, need_session, require_current_plan


def _active_node(st, args):
    sid, code = need(args, "session_id"), need(args, "node_code")
    need_session(st, sid)
    path = st.path_active(sid)
    if not path or not any(node["code"] == code for node in path["spec"].get("nodes", [])):
        raise ToolError("E_NOTFOUND", "当前路径没有能力点 %s" % code)
    require_current_plan(st, sid, path["spec"])
    return sid, code, path


def get_lesson(st, args):
    sid, code, path = _active_node(st, args)
    inventory, completed = lesson_inventory(st, path)
    lesson = lesson_view(path["spec"], code, inventory.get(code))
    if not lesson:
        return {"ok": True, "found": False, "node_code": code, "next_action": "lesson_upsert"}
    response = {"ok": True, "found": True, "lesson": lesson, "completed": code in completed}
    if args.get("completed"):
        if args.get("content_digest", lesson["content_digest"]) != lesson["content_digest"]:
            raise ToolError("E_CONFLICT", "讲解内容已更新，请重新打开后再确认")
        actual = args.get("elapsed_s", 0)
        with transaction(st.main, immediate=True):
            response.update(st.lesson_complete(sid, path["id"], code, actual or lesson["minutes"] * 60,
                                               not bool(actual)))
            overrides, _ = st.lesson_snapshot(sid, path["id"])
            record_source_contact(st.main, "lesson", path_id=path["id"], node_code=code,
                                  lesson_version=(lesson["content_digest"], code not in overrides))
        response["completed"] = True
    if args.get("review_terms"):
        response.update(confirm_term_reviews(st, path, code, args["review_terms"]))
    return response
