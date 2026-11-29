"""Read and render teaching material for the current learning path."""

from storage.common import content_digest
from teaching_policy import term_key


def lesson_inventory(st, path):
    if not path:
        return {}, set()
    overrides, completed = st.lesson_snapshot(path["session_id"], path["id"])
    return {**path["spec"].get("lessons", {}), **overrides}, completed


def lesson_view(spec, code, lesson):
    if not lesson:
        return None
    ids = set(lesson.get("resource_ids", []))
    node = next((item for item in spec.get("nodes", []) if item["code"] == code), {})
    view = {"node_code": code, "title": node.get("name", code), **lesson,
            "content_digest": content_digest(lesson),
            "resources": [item for item in spec.get("resources", []) if item.get("id") in ids],
            "guideline_basis": spec.get("launch", {}).get("guideline_basis")}
    if "cards" in lesson:
        by_term = {term_key(card["term"]): card for card in lesson["cards"]}
        view["cards"] = [{**by_term[term_key(term)], "term": term} for term in lesson["new_terms"]]
    return view
