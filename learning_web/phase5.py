"""HTTP contracts for the workspace knowledge network and capability profile."""

from learning_core import knowledge

ID = {"type": "string", "minLength": 1, "maxLength": 128}
FLAG = {"type": "boolean"}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 50}
ROUTES = {
    "network/list": ({"parent_id": ID, "before_id": ID, "include_archived": FLAG, "limit": LIMIT,
                      "query": {"type": "string", "maxLength": 200}}, []),
    "network/detail": ({"id": ID}, ["id"]),
    "network/archive": ({"id": ID, "archive": FLAG}, ["id", "archive"]),
    "network/course": ({"id": ID, "session_id": ID, "goal": {"type": "string", "maxLength": 3000, "pattern": r"\S"}}, ["id"]),
    "profile/abilities": ({"limit": LIMIT, "before_id": ID}, []),
}
READ_ONLY = {"network/list", "network/detail", "profile/abilities"}


def execute(store, route, args):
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
