"""HTTP contracts for the workspace knowledge network and capability profile."""

from learning_core import knowledge

ID = {"type": "string", "minLength": 1, "maxLength": 128}
FLAG = {"type": "boolean"}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 50}
STYLE = {"type": "string", "enum": ["balanced", "examples", "practice", "theory"]}
TITLE = {"type": "string", "maxLength": 120, "pattern": r"\S"}
REVISION = {"type": "integer", "minimum": 1}
ROUTES = {
    "network/open": ({"id": ID}, ["id"]),
    "library/list": ({"include_archived": FLAG, "before_id": ID}, []),
    "library/detail": ({"id": ID, "revision": REVISION}, ["id"]),
    "library/open": ({"id": ID, "revision": REVISION}, ["id"]),
    "library/versions": ({"id": ID}, ["id"]),
    "library/save": ({"id": ID, "base_revision": REVISION, "title": TITLE,
                       "content": {"type": "string", "maxLength": 3000, "pattern": r"\S"}}, ["title", "content"]),
    "library/archive": ({"id": ID, "archive": FLAG}, ["id", "archive"]),
    "profile/preferences": ({}, []),
    "profile/preference_save": ({"style": STYLE, "minutes": {"type": "integer", "minimum": 5, "maximum": 240}}, ["style"]),
    "learning/diagnostics": ({"session_id": ID, "node_code": ID}, ["session_id"]),
    "network/list": ({"parent_id": ID, "before_id": ID, "include_archived": FLAG, "limit": LIMIT,
                      "query": {"type": "string", "maxLength": 200}}, []),
    "network/detail": ({"id": ID}, ["id"]),
    "network/archive": ({"id": ID, "archive": FLAG}, ["id", "archive"]),
    "network/course": ({"id": ID, "session_id": ID, "goal": {"type": "string", "maxLength": 3000, "pattern": r"\S"}}, ["id"]),
    "profile/abilities": ({"limit": LIMIT, "before_id": ID}, []),
}
READ_ONLY = {"network/list", "network/detail", "profile/abilities", "library/list", "library/detail", "library/versions",
             "profile/preferences", "learning/diagnostics"}


def execute(store, route, args):
    if route == "network/open":
        return knowledge.open_note(store.main, args["id"])
    if route == "library/list":
        return knowledge.library(store.main, args.get("include_archived", False), args.get("before_id"))
    if route == "library/detail":
        return knowledge.read_material(store.main, args["id"], args.get("revision"))
    if route == "library/open":
        return knowledge.open_material(store.main, args["id"], args.get("revision"))
    if route == "library/versions":
        return {"versions": knowledge.material_versions(store.main, args["id"])}
    if route == "library/save":
        return knowledge.save_material(store.main, args)
    if route == "library/archive":
        return knowledge.archive_material(store.main, args["id"], args["archive"])
    if route == "profile/preferences":
        return knowledge.preferences(store.main)
    if route == "profile/preference_save":
        return knowledge.set_preferences(store.main, args)
    if route == "learning/diagnostics":
        sid = args["session_id"]
        history = knowledge.diagnostic_history(store, sid)
        path = store.path_active(sid)
        node = next((row for row in path["spec"]["nodes"] if row["code"] == args.get("node_code")), None) if path else None
        candidates = knowledge.reuse_candidates(store, sid, store.goal_get(sid)["terminal"], (node["name"],)) if node else []
        return {"diagnostics": history, "candidates": candidates}
    if route == "network/list":
        return knowledge.list_notes(store.main, args)
    if route == "network/detail":
        return knowledge.detail(store.main, args["id"])
    if route == "network/course":
        return knowledge.to_course(store, args)
    if route == "network/archive":
        knowledge.get(store.main, args["id"])
        store.main.execute("UPDATE knowledge_note SET archived=? WHERE id=?", (int(args["archive"]), args["id"]))
        return {"id": args["id"], "archived": args["archive"]}
    return knowledge.profile(store, args.get("limit", 12), args.get("before_id"))
