"""Read-only migration of a saved path into the current draft vocabulary."""

from measurement import checkpoint_requires_recheck

from plan_contracts import PLAN_CONTRACT_VERSION


def path_upgrade_status(path, results):
    spec = path["spec"]
    launch = spec.get("launch", {})
    older = launch.get("contract_version", 0) != PLAN_CONTRACT_VERSION
    recheck = [band["code"] for band in spec.get("bands", [])
               if checkpoint_requires_recheck(band, results.get(band["code"]))]
    warnings = []
    if older:
        warnings.append("旧路径未按当前契约编译，可用 plan_upgrade_preview 生成升级草案")
    if recheck:
        warnings.append("旧版测量证据需要重新核对：" + "、".join(recheck))
    if launch.get("standard_based") and not launch.get("guideline_basis"):
        warnings.append("尚未记录标准名称、版本和复核日期，实际应用前应核对")
    if older and not any(launch.get(field) for field in ("standard_declared", "guideline_basis", "standard_based")):
        warnings.append("此路径未声明是否依赖外部标准，适用时请先核对并注明版本")
    return {"required": older or bool(recheck), "older_contract": older,
            "measurement_recheck_bands": recheck, "warnings": warnings}


def upgrade_draft(sid, path, lessons):
    spec = path["spec"]
    launch = spec.get("launch", {})
    nodes = {node["code"]: node for node in spec.get("nodes", [])}
    prerequisites = {code: list(node.get("requires", [])) for code, node in nodes.items()}
    for src, dst in spec.get("edges", []):
        if dst in prerequisites and src not in prerequisites[dst]:
            prerequisites[dst].append(src)
    bands, review = [], []
    for band in spec.get("bands", []):
        checkpoint = _checkpoint_draft(band)
        skills = [_skill_draft(nodes[code], prerequisites[code], lessons.get(code))
                  for code in band.get("nodes", []) if code in nodes]
        bands.append({"name": band["name"], "skills": skills, "checkpoint": checkpoint})
        gate = band.get("gate") or {}
        if not launch and (gate.get("measure") or gate.get("threshold") is not None or band.get("role")):
            review.append({"band_code": band["code"], "measure": gate.get("measure"),
                           "threshold": gate.get("threshold"), "role": band.get("role"),
                           "n_tasks": band.get("n_tasks"), "samples": band.get("samples")})
    draft = {"session_id": sid, "base_version": path["version"], "bands": bands,
             "first_exercises": [], "out_of_scope": spec.get("out_of_scope") or [],
             "resources": spec.get("resources") or []}
    for key in ("external_deps", "budget"):
        if key in spec:
            draft[key] = spec[key]
    schedule = spec.get("schedule") or {}
    for key in ("weeks", "sessions_per_week", "session_minutes"):
        if schedule.get(key):
            draft[key] = schedule[key]
    if launch.get("first_session_minutes"):
        draft["first_session_minutes"] = launch["first_session_minutes"]
    if launch.get("standard_declared") or launch.get("standard_based"):
        draft["standard_based"] = bool(launch.get("standard_based"))
    if launch.get("guideline_basis"):
        draft["guideline_basis"] = launch["guideline_basis"]
    return draft, review


def _checkpoint_draft(band):
    gate = band.get("gate") or {}
    checkpoint = {"task": gate.get("note") or "", "criteria": gate.get("rubric") or []}
    for key in ("type", "minutes", "retest_minutes", "covers", "numeric_rules", "criterion_alignment", "sensory_evidence"):
        if gate.get(key) is not None:
            checkpoint[key] = gate[key]
    return checkpoint


def _skill_draft(node, prerequisites, lesson):
    skill = {"code": node["code"], "name": node["name"], "practice": node.get("desc") or "",
             "minutes": max(1, round(60 * (node.get("hours") or 0))), "requires": prerequisites}
    if lesson:
        skill["teaching"] = lesson
    return skill
