"""Select reusable evidence by content identity across stored path versions."""

from learning_policy import checkpoint_requires_record, has_observation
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
    reusable, review = {}, {}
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
        invalid = historical and (not (evidence or latest.get("method_evidence")) or any(
            current_attempts.get(ident) != "ok" or newest_downgrade.get(ident, 0) > rows[original] for ident in evidence))
        if latest["status"] != "pass" or invalid:
            review[code] = {"code": code, "checkpoint_id": original,
                            "reason": ("阶段检查未通过或已经标记复核" if latest["status"] != "pass"
                                       else "原作答证据缺失或改判后不再满足原检查依据"),
                            "attempt_ids": evidence}
        else:
            reusable[code] = latest
    return reusable, review


def reusable_manual_passes(store, sid, target, sources, codes, review):
    available = {path["id"]: path["spec"] for path in sources}
    allowed = {band["code"] for band in target["bands"] if not checkpoint_requires_record(band["gate"])}
    selections = {}
    for row in store.main.execute("SELECT * FROM manual_pass WHERE session_id=? ORDER BY created_at DESC,rowid DESC", (sid,)):
        code = row["band_code"]
        source = available.get(row["path_id"])
        if (code in codes and code in allowed and code not in review and source
                and band_identity(target, code) == band_identity(source, code) and has_observation(row["note"])):
            selections.setdefault(code, dict(row))
    return selections
