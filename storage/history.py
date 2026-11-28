"""Select reusable evidence by content identity across stored path versions."""

from storage.common import _load


def path_versions(store, sid):
    rows = store.main.execute("SELECT id,spec FROM path WHERE session_id=? ORDER BY version DESC", (sid,))
    return [{"id": row["id"], "spec": _load(row["spec"], {})} for row in rows]


def node_identity(node):
    return node["code"], node["name"], node.get("desc", ""), tuple(sorted(node.get("requires", [])))


def band_identity(spec, code):
    band = next((item for item in spec["bands"] if item["code"] == code), None)
    if not band:
        return None
    nodes = {node["code"]: node_identity(node) for node in spec["nodes"]}
    return band["name"], band["gate"], tuple(nodes[code] for code in band["nodes"])


def reusable_checkpoints(store, sid, target, sources, codes, *, historical):
    items = {path["id"]: store.checkpoint_results(sid, path["id"]) for path in sources}
    rows = {row["id"]: row["rowid"] for row in store.main.execute(
        "SELECT id,rowid FROM eval WHERE session_id=? AND kind='checkpoint'", (sid,))}
    newest_downgrade = {}
    if historical:
        for row in store.main.execute(
            "SELECT rowid,body FROM eval WHERE session_id=? AND kind='judgment_revision' ORDER BY rowid", (sid,)):
            revision = _load(row["body"], {})
            if revision.get("previous", {}).get("result") == "ok" and revision.get("current", {}).get("result") != "ok":
                newest_downgrade[revision["attempt_id"]] = row["rowid"]
    current_attempts = {row["id"]: row["result"] for row in store.attempts(sid)} if historical else {}
    reusable, review = {}, []
    for code in codes:
        identity = band_identity(target, code)
        matches = [items[path["id"]][code] for path in sources if code in items[path["id"]]
                   and identity == band_identity(path["spec"], code)]
        if not matches:
            continue
        # Inherited copies retain the original decision's order. A later checkpoint supersedes them.
        latest = max(matches, key=lambda check: rows[check.get("inherited_from", check["eval_id"])])
        original = latest.get("inherited_from", latest["eval_id"])
        evidence = [ident for attempts in latest.get("practice_evidence", {}).values() for ident in attempts]
        invalid = historical and (not evidence or any(
            current_attempts.get(ident) != "ok" or newest_downgrade.get(ident, 0) > rows[original] for ident in evidence))
        if latest["status"] != "pass" or invalid:
            review.append(code)
        else:
            reusable[code] = latest
    return reusable, review
