"""Build and apply versioned downstream changes while preserving prior evidence."""

from copy import deepcopy
from hashlib import sha256

from errors import ToolError
from path_compiler import compile_path
from planner import build_plan
from storage.common import _json, _load
from study_schedule import course_timing
from .requirements import need_session, require_current_plan


def history(store, sid):
    need_session(store, sid)
    return [dict(row) for row in store.main.execute(
        "SELECT id AS path_id, version, status, created_at FROM path WHERE session_id=? ORDER BY version DESC", (sid,))]


def waterline(store, sid):
    tables = ("task", "attempt", "eval", "manual_pass", "review", "research", "goal")
    rows = [[tuple(row) for row in store.main.execute(
        f"SELECT * FROM {table} WHERE session_id=? ORDER BY rowid", (sid,))] for table in tables]
    return sha256(_json([store.get_session(sid)["stage"], rows]).encode()).hexdigest()


def active_plan(store, sid):
    need_session(store, sid)
    active = store.path_active(sid)
    if not active or not active["spec"].get("launch"):
        raise ToolError("E_CONFLICT", "请先发布教学路径")
    require_current_plan(store, sid, active["spec"])
    return active


def replacement_scope(store, sid, active, anchor, selected=None):
    bands = active["spec"]["bands"]
    index = next((i for i, row in enumerate(bands) if row["code"] == anchor), None)
    if index is None:
        raise ToolError("E_NOTFOUND", "找不到调节锚点")
    available = [row["code"] for row in bands[index + 1:]]
    if selected is not None and (len(set(selected)) != len(selected) or not set(selected) <= set(available)):
        raise ToolError("E_SCHEMA", "只能更改锚点之后的指定阶段")
    chosen = selected if selected is not None else available
    if not chosen:
        raise ToolError("E_CONFLICT", "锚点后没有待替换的阶段")
    changed = {code for band in bands if band["code"] in chosen for code in band["nodes"]}
    practiced = {row["node_code"] for row in store.attempts(sid)}
    _, read = store.lesson_snapshot(sid, active["id"])
    checked = store.checkpoint_results(sid, active["id"])
    manually = {item["band_code"] for item in store.manual_passes(sid) if item["path_id"] == active["id"]}
    if changed & (practiced | read) or set(chosen) & (checked.keys() | manually):
        raise ToolError("E_CONFLICT", "所选阶段已有学习记录，请缩小调节范围")
    if any(changed.intersection(node["requires"]) for node in active["spec"]["nodes"] if node["code"] not in changed):
        raise ToolError("E_CONFLICT", "所选阶段是其他保留阶段的前置，请同时选中受影响的后续阶段")
    return [row["code"] for row in bands if row["code"] in chosen]


def merge_replacement(store, sid, active, anchor, chosen, segment):
    spec = deepcopy(active["spec"])
    goal = store.goal_get(sid)
    # The segment is validated as a course first. The combined path is validated again before applying.
    if goal["constraints"].get("assessment_profile") or goal["constraints"].get("required_criteria"):
        raise ToolError("E_CONFLICT", "正式考核路径请使用现有课程版本升级入口")
    replacement, _ = build_plan(sid, goal, segment, [])
    old_codes = {node["code"] for node in spec["nodes"]}
    version = active["version"] + 1
    prefix = f"r{version}_"
    maximum = store.main.execute(
        "SELECT MAX(CAST(SUBSTR(json_extract(b.value,'$.code'),2) AS INTEGER)) "
        "FROM path p, json_each(p.spec,'$.bands') b WHERE p.session_id=?", (sid,)).fetchone()[0] or 0
    band_codes = {row["code"]: f"B{maximum + index}" for index, row in enumerate(replacement["bands"], 1)}
    while any(prefix + node["code"] in old_codes for node in replacement["nodes"]):
        prefix += "_"
    removed = {code for band in spec["bands"] if band["code"] in chosen for code in band["nodes"]}
    anchor_nodes = next(band["nodes"] for band in spec["bands"] if band["code"] == anchor)
    kept_nodes = [node for node in spec["nodes"] if node["code"] not in removed]
    fresh_nodes = []
    for node in replacement["nodes"]:
        requires = [prefix + code for code in node["requires"]] or list(anchor_nodes)
        fresh_nodes.append({**node, "code": prefix + node["code"], "band": band_codes[node["band"]], "requires": requires})
    fresh_bands = []
    for band in replacement["bands"]:
        gate = band["gate"]
        checks = [{**check, "id": prefix + check["id"],
                   "from_nodes": [prefix + code for code in check["from_nodes"]]} for check in gate["measure"]["checks"]]
        fresh_bands.append({**band, "code": band_codes[band["code"]], "nodes": [prefix + code for code in band["nodes"]],
                            "gate": {**gate, "measure": {**gate["measure"], "checks": checks}}})
    insert = next(i for i, band in enumerate(spec["bands"]) if band["code"] in chosen)
    spec["bands"] = [*spec["bands"][:insert], *fresh_bands,
                     *(row for row in spec["bands"][insert:] if row["code"] not in chosen)]
    order = {band["code"]: index for index, band in enumerate(spec["bands"])}
    spec["nodes"] = sorted([*kept_nodes, *fresh_nodes], key=lambda node: order[node["band"]])
    spec["edges"] = [[req, node["code"]] for node in spec["nodes"] for req in node["requires"]]
    overrides, _ = store.lesson_snapshot(sid, active["id"])
    spec["lessons"] = {code: lesson for code, lesson in {**spec.get("lessons", {}), **overrides}.items() if code not in removed}
    spec["lessons"].update({prefix + code: lesson for code, lesson in replacement["lessons"].items()})
    return spec


def prepare(store, sid, active, spec, *, reason):
    goal = store.goal_get(sid)
    spec = deepcopy(spec)
    current = active["spec"]
    total = round(sum(band["hours"] for band in spec["bands"]) * 60)
    first_minutes = current["launch"]["first_session_minutes"]
    timing = course_timing(goal, {"first_session_minutes": first_minutes}, total, 0)
    spec["schedule"] = {key: timing[key] for key in ("weeks", "hours_week", "sessions_per_week", "session_minutes")}
    timing["first_work_minutes"] = current["launch"]["time_plan"].get("first_work_minutes", 0)
    spec["launch"]["time_plan"] = timing
    spec["launch"]["first_session_minutes"] = timing["first_session_minutes"]
    spec["launch"]["assessment_minutes"] = sum((band["gate"].get("minutes") or 0) +
                                                (band["gate"].get("retest_minutes") or 0) for band in spec["bands"])
    spec["launch"]["unbudgeted_checkpoints"] = [b["code"] for b in spec["bands"] if b["gate"].get("minutes") is None]
    spec["launch"]["replan"] = {"from_path_id": active["id"], "reason": reason}
    spec["launch"].pop("digest", None)
    spec["launch"]["digest"] = sha256(_json(spec).encode()).hexdigest()
    before = {row["code"]: row for row in current["bands"]}
    after = {row["code"]: row for row in spec["bands"]}
    kept = [code for code in before if before[code] == after.get(code)]
    paths = {"kept": kept, "removed": [code for code in before if code not in kept],
             "added": [{"code": code, "name": band["name"]} for code, band in after.items() if code not in kept]}
    paths["remaining_minutes_delta"] = total - round(sum(band["hours"] for band in current["bands"]) * 60)
    compile_path(store, sid, spec, {"preview": True}, starters=[], base_version=active["version"], expected_goal=goal)
    return {"session_id": sid, "path_id": active["id"], "version": active["version"], "waterline": waterline(store, sid),
            "goal": goal, "spec": spec, "diff": paths}


def restore_candidate(store, sid, active, version):
    row = store.main.execute("SELECT spec FROM path WHERE session_id=? AND version=? AND status='archived'",
                             (sid, version)).fetchone()
    if not row:
        raise ToolError("E_NOTFOUND", "找不到历史路径版本")
    spec = _load(row["spec"], {})
    require_current_plan(store, sid, spec)
    if not spec.get("launch"):
        raise ToolError("E_CONFLICT", "历史路径需要先升级格式")
    return prepare(store, sid, active, spec, reason=f"restore-v{version}")


def apply(store, draft):
    sid = draft["session_id"]
    active = active_plan(store, sid)
    if (active["id"] != draft["path_id"] or store.goal_get(sid) != draft["goal"]
            or waterline(store, sid) != draft["waterline"]):
        raise ToolError("E_CONFLICT", "课程或学习进度有变化，请重新预览调节")
    old = {node["code"]: node for node in active["spec"]["nodes"]}
    pending = {node["code"] for node in draft["spec"]["nodes"] if old.get(node["code"]) == node}
    return compile_path(store, sid, draft["spec"], {}, starters=[], base_version=draft["version"],
                        expected_goal=draft["goal"], keep_pending=pending, inherit_bands=draft["diff"]["kept"])
