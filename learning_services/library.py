"""HTTP contracts for the workspace knowledge network and capability profile."""

from learning_core import knowledge
from teaching_policy import apply_inquiry_erratum
from . import review_ui

from learning_contracts.library import ROUTES, READ_ONLY


def execute(store, route, args):
    if route.startswith(("quiz/", "workspace/")):
        return review_ui.execute(store, route, args)
    if route == "network/open":
        ident = args["id"]
        result = knowledge.open_note(store.main, ident)
        note = result["note"]
        provenance = note.get("generation") or {}
        if provenance.get("used_materials") and "requires_temporary_materials" not in provenance:
            from errors import ToolError
            from storage.knowledge import material_scope, source_scope
            pins = []
            for ref in provenance.get("material_versions", []):
                try:
                    pins.append(knowledge.read_material(store.main, ref["id"], ref["revision"])["content"])
                except ToolError as error:
                    if error.code != "E_NOTFOUND":
                        raise
            scope = source_scope(store.main, note)
            provenance["requires_temporary_materials"] = scope is None or not scope <= material_scope(pins)
        cached = apply_inquiry_erratum(note["question"], note["answer"], note.get("generation")) or review_ui.translation(store.main, ident)
        if cached:
            result["localized_answer"] = cached
        return result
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
        result = knowledge.detail(store.main, args["id"], memory_before_id=args.get("memory_before_id"))
        note = result["note"]
        note["answer"] = apply_inquiry_erratum(note["question"], note["answer"], note.get("generation")) or note["answer"]
        return result
    if route == "network/course":
        return knowledge.to_course(store, args)
    if route == "network/archive":
        knowledge.get(store.main, args["id"])
        store.main.execute("UPDATE knowledge_note SET archived=? WHERE id=?", (int(args["archive"]), args["id"]))
        return {"id": args["id"], "archived": args["archive"]}
    profile = knowledge.profile(store, args.get("limit", 12), args.get("before_id"))
    for course in profile["courses"]:
        path = store.path_active(course["session_id"])
        if path:
            observations = node_exam_results(store.main, path["id"])
            for node in course["nodes"]:
                node["latest_node_exam"] = observations.get(node["code"])
    return profile


def node_exam_results(db, path_id):
    from storage import exam_records
    from . import exam_bank

    evidence = {}
    latest = db.execute("""
        SELECT id, node_code FROM exam_paper
        WHERE path_id=? AND status='scored' AND json_extract(items, '$[0].node_bound')=1
        ORDER BY rowid DESC
    """, (path_id,))
    for ident, code in latest:
        if evidence.get(code, {}).get("possible"):
            continue
        paper = exam_records.paper(db, ident)
        if not all(i.get("node_bound") for i in paper["items"]):
            continue
        score, _ = exam_bank.effective_grade(paper["items"], paper["answers"], paper["reviews"])
        if code in evidence and not score["possible"]:
            continue
        evidence[code] = {"paper_id": ident, "correct": score["correct"],
                                        "possible": score["possible"], "self_reported_independent": (
                                            None if paper["independent"] is None else bool(paper["independent"]))}
    return evidence
