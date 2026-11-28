"""MCP handlers for assessment."""

from hashlib import sha256
import json

from artifact_files import file_fingerprint
from local_inputs import open_checked
from measurement import MAX_MEASUREMENT_BYTES, MEASUREMENT_REVISION, checkpoint_requires_recheck, evaluate

from coach import Coach
from errors import ToolError
from learning_policy import checkpoint_requires_record, has_observation
from plan_upgrade import path_upgrade_status
from assessment_policy import assessment_needs_recompile, plan_goal_changed
from .common import need, need_session, require_current_plan


def t_band_gate(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    active = st.path_active(sid)
    if not active:
        raise ToolError("E_NOTFOUND", "尚未编译路径，请先生成学习方案")
    require_current_plan(st, sid, active["spec"])
    res = Coach(st).band_gate(sid)
    upgrade = path_upgrade_status(active, res["checkpoint_results"]) if active else None
    if upgrade and upgrade["warnings"]:
        res["card"]["fields"].append({"label": "版本提醒", "value": upgrade["warnings"], "kind": "list"})
    if upgrade and upgrade["measurement_recheck_bands"]:
        res["card"]["next_tool"] = "plan_upgrade_preview"
    return {"ok": True, "card": res["card"], "band": res["band"], "upgrade": upgrade,
            "stage": res["stage"], "complete": res["complete"], "checkpoint": res["checkpoint"],
            "checkpoint_results": res["checkpoint_results"],
            "gate_type": res["gate_type"], "remaining": res["remaining"],
            "measure_gaps": res.get("measure_gaps") or [],
            "measure_report": res.get("measure_report") or [],
            "measure_gate": res.get("measure_gate") or {},
            "patch": res.get("patch"),
            "remaining_names": res.get("remaining_names", []),
            "manual_passes": res.get("manual_passes", {})}


def t_checkpoint_record(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    path = st.path_active(sid)
    if not path or not path["spec"].get("launch"):
        raise ToolError("E_CONFLICT", "该工具适用于通过 plan_launch 生成的路径")
    require_current_plan(st, sid, path["spec"])
    code = need(args, "band_code")
    band = next((item for item in path["spec"]["bands"] if item["code"] == code), None)
    if band is None:
        raise ToolError("E_NOTFOUND", "当前路径没有阶段带 %s" % code)
    latest = st.checkpoint_results(sid, path["id"]).get(code)
    if checkpoint_requires_recheck(band, latest):
        raise ToolError("E_CONFLICT", "旧测量证据需要在新版路径复核，请先用 plan_upgrade_preview")
    rules = band["gate"].get("numeric_rules", [])
    expected = {"c%d" % i for i in range(1, len(band["gate"]["rubric"]) + 1)}
    manual_expected = expected - {rule["id"] for rule in rules}
    submitted = args.get("results", [])
    results = {item["id"]: {**{key: item[key] for key in ("status", "artifact_id") if key in item},
                            "evidence": item["evidence"].strip()} for item in submitted}
    if len(results) != len(submitted) or results.keys() != manual_expected:
        raise ToolError("E_SCHEMA", "只逐项填写人工判据：%s。数字判据由工具复算"
                        % ("、".join(sorted(manual_expected)) or "无"))
    submission_artifact = args.get("submission_artifact_id")
    description = args.get("submission", "").strip()
    if not (submission_artifact or args.get("measurement_artifact_id") or has_observation(description)):
        raise ToolError("E_SCHEMA", "提交可核对的作品描述或已登记产物 ID")
    body = {"submission": description, "results": results}
    if submission_artifact:
        body["submission_artifact_id"] = submission_artifact
    _validate_checkpoint_evidence(st, sid, band, body)
    computed, measurement_ref = _numeric_results(st, sid, band, args, rules)
    results.update(computed)
    statuses = {item["status"] for item in results.values()}
    body["status"] = "fail" if "fail" in statuses else "undecidable" if "undecidable" in statuses else "pass"
    if measurement_ref:
        body["measurement"] = measurement_ref
    if latest and all(latest.get(key) == value for key, value in body.items()):
        return {"ok": True, **latest}
    if latest and latest["status"] == "pass":
        raise ToolError("E_CONFLICT", "该阶段已判定通过，既有记录不可覆盖")
    coach = Coach(st)
    practice = coach.practice_scope(sid, path["spec"])
    if practice["band_code"] != code or not practice["checkpoint_ready"]:
        raise ToolError("E_CONFLICT", "先完成当前阶段的能力练习，再提交该阶段检查")
    if body["status"] == "pass":
        source_nodes = set(band["nodes"])
        for check in band["gate"].get("measure", {}).get("checks", []):
            source_nodes.update(check.get("from_nodes", []))
        evidence = coach.practice_evidence(sid, path["spec"]["launch"])
        body["practice_evidence"] = {node: evidence[node] for node in sorted(source_nodes & evidence.keys())}
    recorded = st.checkpoint_save(sid, path["id"], code, body)
    return {"ok": True, **recorded}


def _validate_checkpoint_evidence(st, sid, band, body):
    submission_artifact = body.get("submission_artifact_id")
    results = body["results"]
    for cid, item in results.items():
        if not has_observation(item["evidence"]):
            raise ToolError("E_SCHEMA", "%s 需要记录可核对的观察，不能用占位符" % cid)
    checks = band["gate"].get("measure", {}).get("checks", [])
    earlier = {check.get("criterion_id"): check.get("from_nodes", ()) for check in checks}
    allowed = {}
    if submission_artifact:
        allowed[submission_artifact] = {node for group in earlier.values() for node in group}
    for cid, item in results.items():
        if artifact_id := item.get("artifact_id"):
            allowed.setdefault(artifact_id, set()).update(earlier.get(cid, ()))
    verified = {}
    for artifact_id, source_nodes in allowed.items():
        artifact = _stage_artifact(st, sid, band, artifact_id, source_nodes)
        try:
            checksum, _, kind = file_fingerprint(artifact["path"])
        except OSError as exc:
            raise ToolError("E_CONFLICT", "产物不可读，请重新登记：%s" % artifact_id) from exc
        if checksum != artifact["sha256"]:
            raise ToolError("E_CONFLICT", "产物已变化，请重新登记：%s" % artifact_id)
        verified[artifact_id] = kind
    for cid, kind in band["gate"].get("sensory_evidence", {}).items():
        item = results[cid]
        if item["status"] == "undecidable":
            continue
        artifact_id = item.get("artifact_id") or submission_artifact
        if not artifact_id:
            raise ToolError("E_SCHEMA", "%s 需要登记并关联 %s 原始文件，或标记证据不足" % (cid, kind))
        if verified[artifact_id] != kind:
            raise ToolError("E_SCHEMA", "%s 的原始文件格式与 %s 要求不符" % (cid, kind))
        item.update(artifact_id=artifact_id, source="manual_media_observation", media_kind=kind)


def _stage_artifact(st, sid, band, artifact_id, source_nodes=()):
    artifact = st.artifact_get(sid, artifact_id)
    if not artifact:
        raise ToolError("E_NOTFOUND", "该会话没有此产物：%s" % artifact_id)
    if artifact["task_id"]:
        task = st.get_task(artifact["task_id"])
        if not task or (task["node_code"] not in band["nodes"] and task["node_code"] not in source_nodes):
            raise ToolError("E_CONFLICT", "产物关联的是其他阶段的题，且未列为本判据的来源：%s" % artifact_id)
    try:
        return {**artifact, "path": st.local_input(artifact["path"])}
    except (OSError, ToolError) as exc:
        raise ToolError("E_CONFLICT", "产物已不可访问，请在允许的资料目录中重新登记") from exc


def _numeric_results(st, sid, band, args, rules):
    artifact_id = args.get("measurement_artifact_id")
    reported = args.get("measurement_data")
    if artifact_id and reported is not None:
        raise ToolError("E_SCHEMA", "自报观测和已登记产物只能选一种")
    if not rules:
        if artifact_id or reported is not None:
            raise ToolError("E_SCHEMA", "当前阶段没有配置数字判据")
        return {}, None
    if artifact_id:
        sources = {node for check in band["gate"].get("measure", {}).get("checks", [])
                   if check.get("kind") == "numeric" for node in check.get("from_nodes", ())}
        record = _stage_artifact(st, sid, band, artifact_id, sources)
        try:
            with open_checked(record["path"]) as source:
                blob = source.read(MAX_MEASUREMENT_BYTES + 1)
        except OSError as exc:
            raise ToolError("E_CONFLICT", "测量产物不可读，请重新登记") from exc
        if len(blob) > MAX_MEASUREMENT_BYTES:
            raise ToolError("E_SCHEMA", "测量文件上限为 1 MB")
        if sha256(blob).hexdigest() != record["sha256"]:
            raise ToolError("E_CONFLICT", "测量文件已改变，请重新登记")
        try:
            data = json.loads(blob)
        except (ValueError, UnicodeError) as exc:
            raise ToolError("E_SCHEMA", "测量产物须为 UTF-8 JSON") from exc
        return evaluate(rules, data, "artifact"), {"artifact_id": artifact_id, "sha256": record["sha256"],
                                                    "revision": MEASUREMENT_REVISION, "criterion_grouped": True}
    if reported is not None:
        return evaluate(rules, reported, "reported"), {"reported": reported}
    return evaluate(rules, {}, "missing"), None


def t_graduation(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    active = st.path_active(sid)
    preview = args.get("preview", False)
    if active and not preview:
        require_current_plan(st, sid, active["spec"])
    upgrade = path_upgrade_status(active, st.checkpoint_results(sid, active["id"])) if active else None
    if upgrade and upgrade["measurement_recheck_bands"] and not preview:
        raise ToolError("E_CONFLICT", "旧测量证据需要在新版路径复核，请先用 plan_upgrade_preview")
    res = Coach(st).graduate(sid, preview=preview)
    res["upgrade"] = upgrade
    goal = st.goal_get(sid)
    res["assessment_needs_recompile"] = bool(active and assessment_needs_recompile(goal, active["spec"]))
    res["goal_changed"] = bool(active and plan_goal_changed(goal, active["spec"]))
    return {"ok": True, **res}


def t_verify_artifacts(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    res = Coach(st).verify_artifacts(sid, args.get("band_code", ""))
    if res["items"]:
        st.eval_save(sid, "artifact_check", res)
    return {"ok": True, **res}


def t_attach_artifact(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    task_id = args.get("task_id", "")
    if task_id:
        task = st.get_task(task_id)
        if not task or task["session_id"] != sid:
            raise ToolError("E_NOTFOUND", "产物关联题目不存在，或属于其他学习会话")
    try:
        res = st.attach_artifact(sid, need(args, "name"), need(args, "path"), task_id)
    except FileNotFoundError as exc:
        raise ToolError("E_NOTFOUND", "产物文件不存在") from exc
    except OSError as exc:
        raise ToolError("E_SCHEMA", "无法读取此产物，或文件超过 64 MiB") from exc
    return {"ok": True, **res,
            "note": "产物已登记：哈希入库存档，改一个字节就对不上"}


def t_list_artifacts(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    rows = st.list_artifacts(sid)
    return {"ok": True, "count": len(rows),
            "items": [{"artifact_id": r["id"], "name": r["name"], "sha256": r["sha256"][:12] + "…",
                       "size": r["size"], "task_id": r["task_id"]} for r in rows]}


def t_pass_band_manual(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    band_code = need(args, "band_code")
    path = st.path_active(sid)
    if not path or band_code not in {band["code"] for band in path["spec"]["bands"]}:
        raise ToolError("E_NOTFOUND", "当前路径没有阶段带 %s" % band_code)
    require_current_plan(st, sid, path["spec"])
    if not args.get("confirm_external") or not has_observation(args.get("note")):
        raise ToolError("E_CONFLICT", "人工放行需要明确确认外部测评，并写下证据和放行原因")
    if path["spec"].get("launch"):
        band = next(item for item in path["spec"]["bands"] if item["code"] == band_code)
        if checkpoint_requires_record(band["gate"]):
            raise ToolError("E_CONFLICT", "已配置必查项、感官证据或机器复算的阶段须提交 checkpoint_record")
        scope = Coach(st).practice_scope(sid, path["spec"])
        if scope["band_code"] != band_code:
            raise ToolError("E_CONFLICT", "人工确认只能作用于当前阶段带")
    if st.checkpoint_results(sid, path["id"]).get(band_code, {}).get("status") == "needs_review":
        raise ToolError("E_CONFLICT", "此阶段的学习证据有判分修正，请用 checkpoint_record 重新复核")
    res = st.manual_pass(sid, band_code, args.get("note", ""), path_id=path["id"])
    return {"ok": True, **res,
            "note": "人工放行已留痕：band_gate 会跳过这一段，但节点本身仍记为没稳"}
