"""HTTP contracts for the workspace knowledge network and capability profile."""

from learning_core import knowledge

from learning_contracts.library import ROUTES, READ_ONLY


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
