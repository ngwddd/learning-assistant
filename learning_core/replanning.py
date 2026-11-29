"""Build and apply versioned downstream changes while preserving prior evidence."""

from copy import deepcopy
from hashlib import sha256

from coach import Coach
from errors import ToolError
from path_compiler import compile_path
from planner import build_plan
from planning_workflow import _current_assessment_research
from storage.common import _json, _load
from storage.history import path_versions, reusable_checkpoints, reusable_manual_passes
from study_schedule import course_timing, planned_minutes
from .domain import confirmed_profile, research_basis, strategies
from .knowledge import pinned_materials, planning_inputs, preferences, reuse_candidates
from .method_execution import course_evidence, receipt
from .requirements import need_session, require_current_plan


def history(store, sid):
    need_session(store, sid)
    result = []
    for row in store.main.execute("SELECT id AS path_id,version,status,created_at,spec FROM path "
                                  "WHERE session_id=? ORDER BY version DESC", (sid,)):
        item = dict(row)
        item["change"] = _load(item.pop("spec"), {}).get("launch", {}).get("replan", {})
        result.append(item)
    return result


def compare_history(store, sid, older, newer):
    need_session(store, sid)
    def snapshot(version):
        row = store.main.execute("SELECT id,spec,status FROM path WHERE session_id=? AND version=?",
                                 (sid, version)).fetchone()
        if not row:
            raise ToolError("E_NOTFOUND", "课程版本不存在")
        spec = _load(row["spec"], {})
        overrides, _ = store.lesson_snapshot(sid, row["id"])
        methods = {}
        for event in store.main.execute(
                "SELECT body FROM eval WHERE session_id=? AND kind='node_method' "
                "AND json_extract(body,'$.path_id')=? ORDER BY rowid", (sid, row["id"])):
            method = _load(event[0], {})
            methods[method["node_code"]] = {"name": method["method"], "case": method.get("case_id")}
        planning = planning_inputs(store.main, sid, row["id"])
        materials = planning.get("materials", [])
        preference = planning.get("preferences")
        return {"path_id": row["id"], "version": version, "state": row["status"],
                "materials": materials, "preferences": preference,
                "nodes": [{**{key: node[key] for key in ("code", "name", "desc", "band", "requires") if key in node},
                           "method_override": methods.get(node["code"]),
                           "lesson_override": node["code"] in overrides,
                           "lesson_digest": sha256(_json(overrides.get(
                               node["code"], spec.get("lessons", {}).get(node["code"]))).encode()).hexdigest()}
                          for node in spec["nodes"]],
                "checks": {code: {"recorded_status": value.get("original_status", value["status"]),
                                  "current_status": value["status"]}
                           for code, value in store.checkpoint_results(sid, row["id"]).items()},
                "change": spec.get("launch", {}).get("replan", {})}
    left, right = snapshot(older), snapshot(newer)
    previous = {node["code"]: node for node in left["nodes"]}
    current = {node["code"]: node for node in right["nodes"]}
    return {"older": left, "newer": right, "kept": sorted(code for code in previous.keys() & current.keys()
                                                         if previous[code] == current[code]),
            "changed": sorted(code for code in previous.keys() & current.keys() if previous[code] != current[code]),
            "added": sorted(current.keys() - previous.keys()), "removed": sorted(previous.keys() - current.keys())}


def waterline(store, sid):
    tables = ("task", "attempt", "eval", "manual_pass", "review", "research", "goal",
              "note", "dig", "artifact", "term", "node", "edge")
    rows = [[tuple(row) for row in store.main.execute(
        f"SELECT * FROM {table} WHERE session_id=? ORDER BY rowid", (sid,))] for table in tables]
    active = store.path_active(sid)
    return sha256(_json([store.get_session(sid), active, rows, current_research(store, sid)]).encode()).hexdigest()


def current_research(store, sid):
    scans = {row["id"]: row for row in store.digs(sid)}
    return _current_assessment_research(store, store.research_list(sid), scans)


def _estimate_remaining(bands, closed):
    return planned_minutes([band for band in bands if band["code"] not in closed])


def model_context(store, sid, active, anchor, chosen, instruction):
    """ReplanContext includes task-level summaries and verified references without raw answers."""
    spec = active["spec"]
    goal = store.goal_get(sid)
    coach = Coach(store)
    mastery = coach.mastery(sid, spec)
    closed = coach._closed_bands(sid, active)
    overrides, read = store.lesson_snapshot(sid, active["id"])
    lessons = {**spec.get("lessons", {}), **overrides}
    preferred = sorted(spec["nodes"], key=lambda item: item["band"] != anchor)
    node_methods = strategies(store, sid, goal, preferred[:36])
    nodes = [{
        "id": node["code"], "band": node["band"], "ability": node["name"][:160],
        "practice": node.get("desc", "")[:220], "prerequisites": node["requires"],
        "read": node["code"] in read, "mastery": mastery.get(node["code"], {}).get("status", "unassessed"),
        "successful_independent_tasks": mastery.get(node["code"], {}).get("independent_tasks", 0),
        "method": node_methods[node["code"]]["method"],
        "lesson_summary": lessons.get(node["code"], {}).get("explanation", "")[:240],
    } for node in preferred[:36]]
    weak = [{"node": row["node_code"], "result": row["result"], "question": row["task_prompt"][:180],
             "feedback": (row.get("judge_reason") or "")[:160]} for row in reversed(store.attempts(sid))
            if row["result"] in ("fail", "partial", "undecidable") and row.get("task_prompt")][:8]
    research = []
    for item in reversed(current_research(store, sid)):
        for source in item["sources"]:
            if isinstance(source, dict) and source.get("source_sha256") and source.get("quote"):
                research.append({"locator": str(source.get("locator") or "")[:120],
                                 "quote": source["quote"][:360], "verified_at": source.get("source_verified_at")})
    check_minutes = sum((band["gate"].get("minutes") or 0) + (band["gate"].get("retest_minutes") or 0)
                        for band in spec["bands"] if band["code"] not in closed)
    constraints = goal["constraints"]
    return {"goal": {"terminal": goal["terminal"], "deadline": goal["deadline"], "hours_per_week": goal["hours_week"]},
            "constraints": {key: constraints[key] for key in ("daily_minutes", "daily_cap_min", "baseline",
                                                               "required_mastery") if key in constraints},
            "anchor": anchor, "instruction": instruction, "domain_strategy": confirmed_profile(store, sid, goal),
            "scope": [{"code": band["code"], "name": band["name"], "replace": band["code"] in chosen,
                       "checkpoint_closed": band["code"] in closed, "criterion": band["gate"].get("rubric", [])[:4]}
                      for band in spec["bands"]],
            "nodes": nodes, "omitted_node_count": max(0, len(preferred) - len(nodes)), "recent_gaps": weak,
            "remaining_minutes": _estimate_remaining(spec["bands"], closed), "remaining_checkpoint_minutes": check_minutes,
            "sources": research[:5], "domain_research": research_basis(store, sid, active["id"], goal),
            "teaching_mode": spec["launch"].get("teaching_mode", "guided"),
            "workspace_materials": pinned_materials(store.main, sid, active["id"]),
            "learning_preferences": preferences(store.main),
            "prior_ability_candidates": reuse_candidates(
                store, sid, goal["terminal"], (instruction, *(node["name"] for node in spec["nodes"] if node["band"] in chosen)))}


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
    basis = research_basis(store, sid, active["id"], goal)
    if basis.get("research_id"):
        spec["launch"]["domain_research_basis"] = {
            "research_id": basis["research_id"], "state": basis["state"],
            "source_ids": [item["id"] for item in basis["sources"] if item.get("id")],
        }
    # The segment is validated as a course first. The combined path is validated again before applying.
    if goal["constraints"].get("assessment_profile") or goal["constraints"].get("required_criteria"):
        raise ToolError("E_CONFLICT", "正式考核路径请使用现有课程版本升级入口")
    segment = deepcopy(segment)
    segment_skills = [skill for band in segment["bands"] for skill in band["skills"]]
    local_codes = {skill["code"] for skill in segment_skills}
    insert = next(i for i, band in enumerate(spec["bands"]) if band["code"] in chosen)
    earlier = {band["code"]: band["nodes"] for band in spec["bands"][:insert]}
    earlier_codes = {code for nodes in earlier.values() for code in nodes}
    external = {}
    for skill in segment_skills:
        dependencies = skill.get("requires", [])
        references = [code for code in dependencies if code not in local_codes
                      and (code in earlier_codes or code in earlier)]
        external[skill["code"]] = list(dict.fromkeys(
            node for code in references for node in earlier.get(code, [code])))
        skill["requires"] = [code for code in dependencies if code not in references]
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
        requires = ([prefix + code for code in node["requires"]] + external[node["code"]]) or list(anchor_nodes)
        fresh_nodes.append({**node, "code": prefix + node["code"], "band": band_codes[node["band"]], "requires": requires})
    fresh_bands = []
    for band in replacement["bands"]:
        gate = band["gate"]
        checks = [{**check, "id": prefix + check["id"],
                   "from_nodes": [prefix + code for code in check["from_nodes"]]} for check in gate["measure"]["checks"]]
        fresh_bands.append({**band, "code": band_codes[band["code"]], "nodes": [prefix + code for code in band["nodes"]],
                            "gate": {**gate, "measure": {**gate["measure"], "checks": checks}}})
    spec["bands"] = [*spec["bands"][:insert], *fresh_bands,
                     *(row for row in spec["bands"][insert:] if row["code"] not in chosen)]
    order = {band["code"]: index for index, band in enumerate(spec["bands"])}
    spec["nodes"] = sorted([*kept_nodes, *fresh_nodes], key=lambda node: order[node["band"]])
    spec["edges"] = [[req, node["code"]] for node in spec["nodes"] for req in node["requires"]]
    overrides, _ = store.lesson_snapshot(sid, active["id"])
    spec["lessons"] = {code: lesson for code, lesson in {**spec.get("lessons", {}), **overrides}.items() if code not in removed}
    spec["lessons"].update({prefix + code: lesson for code, lesson in replacement["lessons"].items()})
    return spec


def prepare(store, sid, active, spec, *, reason, historical=False, instruction=None):
    goal = store.goal_get(sid)
    spec = deepcopy(spec)
    current = active["spec"]
    total = planned_minutes(spec["bands"])
    first_minutes = spec["launch"]["first_session_minutes"]
    previous_timing = spec["launch"]["time_plan"]
    rhythm = {"first_session_minutes": first_minutes,
              "sessions_per_week": spec["schedule"]["sessions_per_week"]}
    if previous_timing.get("session_minutes_explicit"):
        rhythm["session_minutes"] = spec["schedule"]["session_minutes"]
    timing = course_timing(goal, rhythm, total, previous_timing.get("first_work_minutes", 0))
    spec["schedule"] = {key: timing[key] for key in ("weeks", "hours_week", "sessions_per_week", "session_minutes")}
    spec["launch"]["time_plan"] = timing
    spec["launch"]["first_session_minutes"] = timing["first_session_minutes"]
    spec["launch"]["assessment_minutes"] = sum((band["gate"].get("minutes") or 0) +
                                                (band["gate"].get("retest_minutes") or 0) for band in spec["bands"])
    spec["launch"]["unbudgeted_checkpoints"] = [b["code"] for b in spec["bands"] if b["gate"].get("minutes") is None]
    spec["launch"]["replan"] = {"from_path_id": active["id"], "reason": reason}
    if instruction:
        spec["launch"]["replan"]["instruction"] = " ".join(instruction.split())[:500]
    spec["launch"].pop("digest", None)
    spec["launch"]["digest"] = sha256(_json(spec).encode()).hexdigest()
    before = {row["code"]: row for row in current["bands"]}
    after = {row["code"]: row for row in spec["bands"]}
    kept = [code for code in before if before[code] == after.get(code)]
    paths = {"kept": kept, "removed": [code for code in before if code not in kept],
             "added": [{"code": code, "name": band["name"]} for code, band in after.items() if code not in kept]}
    sources = path_versions(store, sid) if historical else [active]
    candidates = [band["code"] for band in spec["bands"]] if historical else kept
    inherited, review = reusable_checkpoints(store, sid, spec, sources, candidates, historical=historical)
    method = course_evidence(store, sid, {**active, "spec": spec})
    for band in spec["bands"]:
        code = band["code"]
        if item := inherited.get(code):
            required = {node: method[node] for node in band["nodes"] if node in method}
            if required and (not all(state["execution_passed"] for state in required.values())
                             or item.get("method_evidence") != {node: receipt(state) for node, state in required.items()}):
                review[code] = {"code": code, "checkpoint_id": item["eval_id"], "attempt_ids": [],
                                "reason": "旧阶段检查采用不同的学习方法或证据，需要复核"}
                inherited.pop(code)
    closed = Coach(store)._closed_bands(sid, active)
    manual = reusable_manual_passes(store, sid, spec, sources, candidates, review)
    new_closed = set(inherited) | set(manual) | (closed & set(kept))
    new_closed.difference_update(review)
    before_remaining = _estimate_remaining(current["bands"], closed)
    after_remaining = _estimate_remaining(spec["bands"], new_closed)
    paths.update(remaining_minutes_delta=after_remaining-before_remaining, before_remaining=before_remaining,
                 after_remaining=after_remaining, recovered_evidence=list(dict.fromkeys([*inherited, *manual])),
                 recheck=list(review), recheck_details=list(review.values()),
                 completed_kept=[code for code in kept if code in new_closed],
                 removed_details=[{"code": code, "name": before[code]["name"]} for code in paths["removed"]],
                 kept_details=[{"code": code, "name": before[code]["name"]} for code in kept],
                 unbudgeted_checkpoints=spec["launch"]["unbudgeted_checkpoints"])
    compile_path(store, sid, spec, {"preview": True}, starters=[], base_version=active["version"], expected_goal=goal)
    return {"session_id": sid, "path_id": active["id"], "version": active["version"], "waterline": waterline(store, sid),
            "goal": goal, "spec": spec, "diff": paths, "historical": historical,
            "skip_method_inheritance": [code for code, detail in review.items()
                                        if detail["reason"] == "旧阶段检查采用不同的学习方法或证据，需要复核"]}


def restore_candidate(store, sid, active, version):
    row = store.main.execute("SELECT id,spec FROM path WHERE session_id=? AND version=? AND status='archived'",
                             (sid, version)).fetchone()
    if not row:
        raise ToolError("E_NOTFOUND", "找不到历史路径版本")
    spec = _load(row["spec"], {})
    require_current_plan(store, sid, spec)
    if not spec.get("launch"):
        raise ToolError("E_CONFLICT", "历史路径需要先升级格式")
    if active["spec"]["launch"].get("method_execution"):
        spec["launch"]["method_execution"] = True
    overrides, _ = store.lesson_snapshot(sid, row["id"])
    spec["lessons"] = {**spec.get("lessons", {}), **overrides}
    return {**prepare(store, sid, active, spec, reason=f"restore-v{version}", historical=True),
            "restored_from": row["id"]}


def apply(store, draft):
    sid = draft["session_id"]
    active = active_plan(store, sid)
    if (active["id"] != draft["path_id"] or store.goal_get(sid) != draft["goal"]
            or waterline(store, sid) != draft["waterline"]):
        raise ToolError("E_CONFLICT", "课程或学习进度有变化，请重新预览调节")
    old = {node["code"]: node for node in active["spec"]["nodes"]}
    pending = {node["code"] for node in draft["spec"]["nodes"] if old.get(node["code"]) == node}
    historical = draft.get("historical", False)
    candidates = [band["code"] for band in draft["spec"]["bands"]] if historical else draft["diff"]["kept"]
    inherit = [code for code in candidates if code not in draft.get("skip_method_inheritance", [])]
    return compile_path(store, sid, draft["spec"], {}, starters=[], base_version=draft["version"],
                        expected_goal=draft["goal"], keep_pending=pending, inherit_bands=inherit, historical=historical)
