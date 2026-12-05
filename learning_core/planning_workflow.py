"""Publish a model draft and recover the learner-facing state without MCP dependencies."""

from collections import Counter
from hashlib import sha256
from pathlib import Path

import cards
from assessment_policy import assessment_needs_recompile, plan_goal_changed
from learning_core.coach import Coach
from errors import ToolError
from learning_policy import optional_plan_inputs
from local_inputs import open_checked
from learning_core.path_compiler import compile_path
from learning_core.plan_upgrade import path_upgrade_status
from learning_core.planner import build_plan


def launch_plan(st, session, args):
    sid = session["id"]
    goal = st.goal_get(sid)
    if not goal or session["stage"] == "A":
        raise ToolError("E_CONFLICT", "先确认学习目标，再提交模型生成的教学路径")
    research = st.research_list(sid)
    profile = goal["constraints"].get("assessment_profile")
    scans = {row["id"]: row for row in st.digs(sid)} if profile else {}
    if profile:
        research = _current_assessment_research(st, research, scans)
    spec, starters = build_plan(sid, goal, args, research,
                                {key: row["matched_paths"] for key, row in scans.items()})
    gate = next((gate for gate in reversed(st.gates(sid)) if gate["stage"] == "C"), None)
    _attach_launch_notes(st, sid, spec, gate)
    options = {"brief_audience": (args.get("brief_audience") or "").strip(), "preview": args.get("preview", False)}
    result = compile_path(st, sid, spec, options, starters=starters,
                          base_version=args.get("base_version", 0), expected_goal=goal,
                          advisory_gate=gate)
    if args.get("preview"):
        return {**result, "checkpoints": _criteria(spec), "timing": spec["launch"]["time_plan"],
                "nodes_without_practice": sorted({node["code"] for node in spec["nodes"]}
                                                 - {task["node_code"] for task in starters})}
    state = learning_state(st, st.get_session(sid))
    return {"ok": True, **result, "path": state["path"], "card": state["card"],
            "practice": state["practice"], "checkpoints": _criteria(state["path"]["spec"]),
            "first_session": Coach(st).daily_study(sid)}


def _current_assessment_research(st, records, scans):
    hashes = {}

    def current(source, scan):
        if not isinstance(source, dict) or "source_sha256" not in source:
            return True
        name = source.get("path")
        if not scan or not isinstance(name, str) or name not in scan["matched_paths"]:
            return False
        identifier = (scan["id"], name)
        if identifier not in hashes:
            try:
                path = st.local_input(Path(scan["root"]) / name)
                with open_checked(path) as file:
                    content = file.read(1_000_001)
                hashes[identifier] = sha256(content).hexdigest() if len(content) <= 1_000_000 else None
            except (OSError, ToolError):
                hashes[identifier] = None
        return hashes[identifier] == source["source_sha256"]

    return [{**record, "sources": [source for source in record["sources"]
                                   if current(source, scans.get(record.get("dig_id")))]}
            for record in records]


def _criteria(spec):
    checkpoints = []
    for band in spec["bands"]:
        gate = band["gate"]
        media = gate.get("sensory_evidence", {})
        criteria = []
        for check in gate["measure"]["checks"]:
            cid = check["criterion_id"]
            item = {"id": cid, "text": check["detect"], "from_nodes": check["from_nodes"]}
            if cid in media:
                item["media_kind"] = media[cid]
            criteria.append(item)
        checkpoints.append({"band_code": band["code"], "criteria": criteria})
    return checkpoints


def _attach_launch_notes(st, sid, spec, gate):
    launch = spec["launch"]
    last_gate = gate or {}
    risks = list(last_gate.get("risks", []))
    launch["audit"] = {"risks": risks}
    if last_gate:
        launch["audit"]["avg"] = last_gate["avg"]
    unbudgeted = launch["unbudgeted_checkpoints"]
    if unbudgeted:
        risks.append("未给以下阶段单列检查与复测时间：" + "、".join(unbudgeted))
    if launch["thin_evidence"]:
        risks.append("可核实材料有限，先按这版练习验证，资源和范围待补证")
    risks.extend(path_upgrade_status({"spec": spec}, {})["warnings"])
    risks.extend(launch["time_plan"]["warnings"])
    if launch["baseline_assumption"]:
        risks.append("先用首练摸底，做完可按实际水平调整后续难度。")
    active = st.path_active(sid)
    if active:
        current_launch = active["spec"].get("launch", {})
        if current_launch.get("digest") == launch["digest"]:
            prior = current_launch.get("recheck_bands", [])
        else:
            prior_checks = {code for code, item in st.checkpoint_results(sid, active["id"]).items()
                            if item["status"] == "pass"}
            prior_checks.update(row["band_code"] for row in st.manual_passes(sid))
            prior = sorted(prior_checks)
        if prior:
            launch["recheck_bands"] = prior
            risks.append("旧版检查继续留档，新版须重新确认：" + "、".join(prior))


def learning_state(st, session, *, summary_only=False, review_details=False):
    sid = session["id"]
    goal = st.goal_get(sid)
    active = st.path_active(sid)
    if not active:
        action = "goal_confirm" if session["stage"] == "A" else "plan_launch"
        if summary_only:
            return _summary_header(session, goal, action)
        return {"ok": True, "session_id": sid, "session": session, "goal": goal, "path": None,
                "brief": st.note_get(sid, "brief"), "next_action": action,
                "research_count": len(st.research_list(sid)), "optional_plan_inputs": optional_plan_inputs(goal)}
    spec = active["spec"]
    launch = spec.get("launch")
    changed_goal = plan_goal_changed(goal, spec)
    coach = Coach(st)
    checkpoint_results = st.checkpoint_results(sid, active["id"])
    status = path_upgrade_status(active, checkpoint_results)
    evaluated = list(coach._guided_assessments(sid, launch)) if launch else None
    passed = (sorted(coach.method_aware_passes(sid, active, coach.practice_evidence(sid, launch, evaluated=evaluated)))
              if launch else coach.passed_nodes(sid))
    mastery = coach.mastery(sid, spec, evaluated=evaluated)
    practice = coach.practice_scope(sid, spec, passed=passed, mastery=mastery)
    stale_assessment = assessment_needs_recompile(goal, spec)
    action = _next_action(session["stage"], practice, status, stale_assessment or changed_goal)
    pending = coach.pending_for_scope(sid, practice, include_inconclusive=review_details)
    mastery_gaps = coach.mastery_gaps(sid, spec, mastery)
    if action == "graduation" and mastery_gaps:
        action = "day_start"
    plan_issues = coach.graduation_plan_issues(sid, active, goal=goal, upgrade=status)
    if plan_issues.get("plan_upgrade_required") and action not in ("plan_launch", "plan_upgrade_preview"):
        action = "plan_upgrade_preview"
    validity = coach.graduation_validity(sid, active,
                                         complete=practice["complete"] if practice else coach._all_bands_closed(sid),
                                         mastery_gaps=mastery_gaps, stage=session["stage"], plan_issues=plan_issues)
    if summary_only:
        legacy_band = coach.current_band(sid) if practice is None else None
        summary = _resume_summary(st, session, goal, active, practice, passed, pending, action, legacy_band)
        summary["graduation_validity"] = validity
        if review_details:
            summary["pending_judgments"] = _pending_judgments(pending, details=True)
        if mastery_gaps:
            summary["mastery_gaps"] = mastery_gaps
        if mastery:
            summary["mastery_counts"] = dict(Counter(item["status"] for item in mastery.values()))
        return summary
    audit = (launch or {}).get("audit", {})
    risks = list(dict.fromkeys([*audit.get("risks", []), *status["warnings"]]))
    if changed_goal:
        risks.append("学习终点已更新。先为新终点调整教学路径，再继续学习。")
    card = cards.path_plan(spec, {**audit, "risks": risks},
                           next_hint=("先读本节讲解，再开始第一道练习。" if launch.get("teaching_mode") == "guided" else
                                      "打开今天的学习任务。") if launch else "")
    active_band = practice.get("band_code") if practice else None
    latest = checkpoint_results.get(active_band)
    feedback = None
    if latest and latest["status"] != "pass":
        band = next(item for item in spec["bands"] if item["code"] == active_band)
        feedback = {**latest, "criteria": [{"id": "c%d" % i, "criterion": text}
                                          for i, text in enumerate(band["gate"]["rubric"], 1)]}
    return {"ok": True, "session_id": sid, "session": session, "goal": goal, "card": card,
            "path": {"path_id": active["id"], "version": active["version"], "spec": spec},
            "practice": practice, "passed_nodes": passed, "mastery": mastery, "mastery_gaps": mastery_gaps, "graduation_validity": validity,
            "next_action": action, "assessment_needs_recompile": stale_assessment,
            "goal_changed": changed_goal, "upgrade": status,
            "latest_stage_feedback": feedback,
            "pending_judgments": _pending_judgments(pending, details=review_details)}


def _pending_judgments(pending, *, details):
    items = []
    for row in pending[:10]:
        item = {"task_id": row["task_id"], "answer": row["answer"]}
        if details:
            item.update(attempt_id=row["id"], node_code=row["node_code"], prompt=row["prompt"], review_status="pending")
            if row["judge"] == "undecidable":
                item.update(review_status="needs_evidence", reason=row["judge_reason"])
        items.append(item)
    return items


def _summary_header(session, goal, action):
    return {"ok": True, "session_id": session["id"], "title": session["title"],
            "stage": session["stage"], "goal": goal["terminal"] if goal else session["raw_goal"],
            "path_version": None, "next_step": {"tool": action, "arguments": {"session_id": session["id"]}}}


def _resume_summary(st, session, goal, active, practice, passed, pending, action, legacy_band):
    sid = session["id"]
    spec = active["spec"]
    nodes = {node["code"]: node["name"] for node in spec["nodes"]}
    scope = practice or {}
    band_code = scope.get("band_code")
    band = next((item for item in spec["bands"] if item["code"] == band_code), legacy_band)
    result = _summary_header(session, goal, action)
    result.update(path_version=active["version"],
                  current_stage={"code": band["code"], "name": band["name"]} if band else None,
                  ready_nodes=[{"code": code, "name": nodes[code]} for code in scope.get("ready_nodes", [])],
                  verified_nodes=len(set(passed) & nodes.keys()) if practice is not None else None,
                  total_nodes=len(nodes),
                  due_review_count=len(scope.get("review_nodes", [])))
    if action == "plan_launch":
        result["next_step"]["arguments"]["base_version"] = active["version"]
    if action == "day_start":
        paused = st.is_paused(sid)
        if paused:
            result["paused_until"] = paused
        elif practice is not None and pending:
            row = pending[0]
            result["next_step"] = {"tool": "judge_answer",
                                   "arguments": {"session_id": sid, "task_id": row["task_id"]}}
            result["pending_answer"] = {"node_code": row["node_code"], "prompt": row["prompt"],
                                        "answer": row["answer"]}
    return result


def _next_action(stage, practice, status, stale):
    if status["measurement_recheck_bands"]:
        return "plan_upgrade_preview"
    if stale:
        return "plan_launch"
    if (stage in ("F", "G") and practice and practice["complete"]) or (stage == "G" and practice is None):
        return "graduation"
    if practice and practice["complete"] and stage == "D":
        return "week_report"
    if practice and (practice["checkpoint_ready"] or practice["complete"]):
        return "band_gate"
    return "day_start"
