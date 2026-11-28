"""Publish a model draft and recover the learner-facing state without MCP dependencies."""

from collections import Counter

import cards
from assessment_policy import assessment_needs_recompile, plan_goal_changed
from coach import Coach
from errors import ToolError
from learning_policy import optional_plan_inputs
from path_compiler import compile_path
from plan_upgrade import path_upgrade_status
from planner import build_plan


def launch_plan(st, session, args):
    sid = session["id"]
    goal = st.goal_get(sid)
    if not goal or session["stage"] == "A":
        raise ToolError("E_CONFLICT", "先确认学习目标，再提交模型生成的教学路径")
    research = st.research_list(sid)
    profile = goal["constraints"].get("assessment_profile")
    scans = {row["id"]: row["matched_paths"] for row in st.digs(sid)} if profile else {}
    spec, starters = build_plan(sid, goal, args, research, scans)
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


def learning_state(st, session, *, summary_only=False):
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
    status = path_upgrade_status(active, st.checkpoint_results(sid, active["id"]))
    passed = coach.passed_nodes(sid)
    practice = coach.practice_scope(sid, spec, passed=passed)
    stale_assessment = assessment_needs_recompile(goal, spec)
    action = _next_action(session["stage"], practice, status, stale_assessment or changed_goal)
    pending = coach.pending_for_scope(sid, practice)
    mastery = coach.mastery(sid, spec)
    mastery_gaps = coach.mastery_gaps(sid, spec, mastery)
    if action == "graduation" and mastery_gaps:
        action = "day_start"
    validity = coach.graduation_validity(sid, active,
                                         complete=practice["complete"] if practice else coach._all_bands_closed(sid),
                                         mastery_gaps=mastery_gaps, stage=session["stage"])
    if summary_only:
        legacy_band = coach.current_band(sid) if practice is None else None
        summary = _resume_summary(st, session, goal, active, practice, passed, pending, action, legacy_band)
        summary["graduation_validity"] = validity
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
    return {"ok": True, "session_id": sid, "session": session, "goal": goal, "card": card,
            "path": {"path_id": active["id"], "version": active["version"], "spec": spec},
            "practice": practice, "passed_nodes": passed, "mastery": mastery, "mastery_gaps": mastery_gaps, "graduation_validity": validity,
            "next_action": action, "assessment_needs_recompile": stale_assessment,
            "goal_changed": changed_goal, "upgrade": status,
            "pending_judgments": [{"task_id": row["task_id"], "answer": row["answer"]}
                                  for row in pending[:10]]}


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
