"""MCP lesson operations."""

from errors import ToolError
from learning_core.lessons import lesson_view
from teaching_policy import validate_lesson_text
from learning_core.requirements import need
from learning_core.teaching import _active_node, get_lesson


def lesson_upsert(st, args):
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
    saved = st.lesson_save(sid, path["id"], code, lesson, expected=args.get("base_content_digest"), editing=True)
    return {"ok": True, **saved, "lesson": lesson_view(path["spec"], code, saved["lesson"])}
