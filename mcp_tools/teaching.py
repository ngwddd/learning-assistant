"""Read a lesson, enrich an old plan or record reading time."""

from errors import ToolError
from lessons import lesson_inventory, lesson_view
from teaching_policy import validate_lesson_text
from term_reviews import confirm_term_reviews
from .common import need, need_session, require_current_plan


def _active_node(st, args):
    sid, code = need(args, "session_id"), need(args, "node_code")
    need_session(st, sid)
    path = st.path_active(sid)
    if not path or not any(node["code"] == code for node in path["spec"].get("nodes", [])):
        raise ToolError("E_NOTFOUND", "当前路径没有能力点 %s" % code)
    require_current_plan(st, sid, path["spec"])
    return sid, code, path


def t_lesson_get(st, args):
    sid, code, path = _active_node(st, args)
    inventory, completed = lesson_inventory(st, path)
    lesson = lesson_view(path["spec"], code, inventory.get(code))
    if not lesson:
        return {"ok": True, "found": False, "node_code": code, "next_action": "lesson_upsert"}
    response = {"ok": True, "found": True, "lesson": lesson, "completed": code in completed}
    if args.get("completed"):
        actual = args.get("elapsed_s", 0)
        response.update(st.lesson_complete(sid, path["id"], code, actual or lesson["minutes"] * 60,
                                           not bool(actual)))
        response["completed"] = True
    if args.get("review_terms"):
        response.update(confirm_term_reviews(st, path, code, args["review_terms"]))
    return response


def t_lesson_upsert(st, args):
    sid, code, path = _active_node(st, args)
    lesson = need(args, "teaching", dict)
    validate_lesson_text(lesson)
    if path["version"] != args["base_version"]:
        raise ToolError("E_CONFLICT", "请读回当前路径版本后再保存讲解")
    resources = {item["id"] for item in path["spec"].get("resources", []) if "id" in item}
    if set(lesson.get("resource_ids", [])) - resources:
        raise ToolError("E_SCHEMA", "讲解引用了不存在的学习资源")
    example = " ".join(lesson["example"]["prompt"].split()).casefold()
    if any(" ".join(task["prompt"].split()).casefold() == example for task in st.tasks_for_node(sid, code)):
        raise ToolError("E_SCHEMA", "讲解例题与待做题重复，换一个讲解例题")
    saved = st.lesson_save(sid, path["id"], code, lesson)
    return {"ok": True, **saved, "lesson": lesson_view(path["spec"], code, saved["lesson"])}
