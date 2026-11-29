"""Ordered method tasks with scoped evidence and independent checks for supported cases."""

from datetime import timedelta
import re

from errors import ToolError
from learning_policy import has_observation
from storage.common import _load
import learning_clock
from . import domain, domain_checks

# field names are also the submission contract used by the workbench.
STEPS = {
    "proof": (
        ("theory", "定理与前提", [("statement", "命题与假设"), ("basis", "定义或来源")]),
        ("derive", "推导", [("argument", "关键推导"), ("scope", "量词及适用范围")]),
        ("proof", "独立证明", [("proof", "完整论证"), ("check", "核对的关键步骤")]),
        ("counterexample", "反例与边界", [("example", "反例或边界"), ("explanation", "为何适用")]),
    ),
    "code": (
        ("design", "设计与接口", [("inputs", "输入及预期"), ("design", "实现思路")]),
        ("implementation", "编码", [("code", "实际代码")]),
        ("tests", "测试", [("normal", "正常输入及结果"), ("edge", "边界输入及结果")]),
        ("debug", "调试与复测", [("diagnosis", "分析或修改"), ("retest", "复测记录")]),
    ),
    "training": (
        ("assess", "评估现状", [("baseline", "现有活动记录"), ("purpose", "本期观察目标")]),
        ("practice", "记录实践", [("activity", "实际活动"), ("minutes", "已完成时长（分钟）")]),
        ("recovery", "观察恢复", [("observation", "实际恢复表现"), ("conditions", "当天条件")]),
        ("reflect", "周期复盘", [("comparison", "比较前后记录"), ("adjustment", "下一步及适用条件")]),
    ),
}
SPECIALIZED = {"proof", "code", "training"}

COMMON = (
    ("prepare", "准备", [("basis", "依据或前置概念")]),
    ("apply", "独立操作", [("artifact", "本次产物或过程")]),
    ("review", "核对", [("comparison", "核对过程"), ("revision", "修订或解释")]),
)


def _records(store, sid, node_code):
    for row in store.main.execute(
        "SELECT id,kind,body,created_at FROM eval WHERE session_id=? AND kind IN ('node_method','method_step','method_review') "
        "AND json_extract(body,'$.node_code')=? ORDER BY rowid", (sid, node_code)
    ):
        yield row["id"], row["kind"], {**_load(row["body"], {}), "recorded_at": row["created_at"]}


def execution(store, sid, path, node, goal):
    strategy = domain.strategies(store, sid, goal, [node])[node["code"]]
    method = strategy["method"]
    identity = domain._identity(node)
    revision = ""
    completed, reviews = {}, []
    for eid, kind, item in _records(store, sid, node["code"]):
        if item.get("identity") != identity:
            continue
        if kind == "node_method":
            revision = eid
            completed.clear()
        elif item.get("method") == method and item.get("revision_id", "") == revision:
            if kind == "method_review":
                reviews.append({**item, "id": eid})
            else:
                completed[item["step"]] = {**item, "id": eid}
    sequence = STEPS.get(method, COMMON)
    case_id = strategy.get("case_id")
    legacy = not path["spec"].get("launch", {}).get("method_execution")
    if method == "proof" and (case_id == "alternating" or (legacy and re.search(
        r"交替数列|振荡数列|alternating sequence", node["name"], re.I))):
        sequence = (*sequence[:2], ("proof", "独立核对交替数列", []), *sequence[3:])
    if method == "code" and (case_id == "passing_scores" or (legacy and re.search(
        r"筛选成绩|passing scores", node["name"], re.I))):
        sequence = (*sequence[:2], ("tests", "核对四份测试输出", []), *sequence[3:])
    steps = [{"id": step, "label": label, "fields": [{"id": key, "label": name} for key, name in fields],
              "assurance": completed.get(step, {}).get("assurance"),
              **({"case": "alternating" if method == "proof" else "passing_scores"} if not fields else {})}
             for step, label, fields in sequence]
    complete = all(item["assurance"] for item in steps)
    references = {item["id"]: completed[item["id"]]["id"] for item in steps if item["id"] in completed}
    latest = next((item for item in reversed(reviews) if item["steps"] == references), None)
    if revision:
        required = True
    else:
        required = method in SPECIALIZED
    required = (required and path["spec"].get("launch", {}).get("method_execution") is True
                and not path["spec"]["launch"].get("assessment_profile"))
    verified = complete and bool(latest and latest["status"] == "pass") and all(
        completed[step["id"]]["assurance"] in ("structured_proof_steps", "reference_outputs")
        for step in steps if step.get("case"))
    status = ("needs_revision" if latest and latest["status"] == "revise" else
              "evidence_passed" if verified else
              "recorded" if complete and method == "training" else
              "needs_review" if complete else "in_progress")
    next_step = (next((item for item in steps if item["id"] == latest["revise_step"]), None)
                 if status == "needs_revision" else next((item for item in steps if not item["assurance"]), None))
    return {"path_id": path["id"], "node_code": node["code"], "method": method, "revision_id": revision,
            "steps": steps, "next_step": next_step, "complete": complete, "required": required,
            "status": status, "verified": verified, "references": references,
            "guidance": {"task": domain.METHODS[method][1], "evidence": domain.METHODS[method][2],
                         "criterion": domain.METHODS[method][3]},
            "review": {key: latest[key] for key in ("status", "feedback", "revise_step")} if latest else None,
            "review_id": latest["id"] if latest else None, "verified_at": latest["recorded_at"] if verified else None,
            "execution_passed": verified or (complete and method == "training")}


def course_evidence(store, sid, path, nodes=None):
    spec = path["spec"]
    contract = spec.get("launch", {})
    if not contract.get("method_execution") or contract.get("assessment_profile"):
        return {}
    goal = store.goal_get(sid)
    selected = spec["nodes"] if nodes is None else [node for node in spec["nodes"] if node["code"] in nodes]
    result = {}
    for node in selected:
        state = execution(store, sid, path, node, goal)
        if state["required"]:
            result[node["code"]] = state
    return result


def receipt(state):
    return {"events": list(state["references"].values()), "review_id": state["review_id"],
            "method": state["method"], "status": state["status"], "revision_id": state["revision_id"]}


def review_context(store, sid, path, node, goal):
    state = execution(store, sid, path, node, goal)
    if state["status"] != "needs_review":
        raise ToolError("E_CONFLICT", "请先完成所有步骤，或按复核意见修订证据")
    submissions = {eid: item["evidence"] for eid, kind, item in _records(store, sid, node["code"])
                   if kind == "method_step" and eid in state["references"].values()}
    return state, {step: submissions[eid] for step, eid in state["references"].items()}


def record_review(store, sid, path, node, goal, basis, submissions, verdict):
    state = execution(store, sid, path, node, goal)
    if (state["path_id"], state["revision_id"], state["references"], state["status"]) != (
        basis["path_id"], basis["revision_id"], basis["references"], "needs_review"
    ):
        raise ToolError("E_CONFLICT", "证据已更新，请重新发起复核")
    valid_steps = {step["id"] for step in state["steps"] if not step.get("case")}
    reported = {item["step"]: item for item in verdict["checks"]}
    def observed(step):
        check = reported.get(step, {})
        excerpt = check.get("excerpt", "").strip()
        return (check.get("passed") is True and len(excerpt) >= 8
                and any(excerpt in str(value) for value in submissions[step].values()))
    failed = [step for step in state["references"] if step in valid_steps and not observed(step)]
    review_status = "pass" if not failed and set(reported) == valid_steps else "revise"
    first = failed[0] if failed else next((item["id"] for item in state["steps"] if item["id"] in valid_steps), "")
    feedback = verdict["feedback"] if has_observation(verdict["feedback"]) else "请补充可核对的操作、证据或推理。"
    store._insert_eval(sid, "method_review", {"path_id": path["id"], "node_code": node["code"],
                       "identity": domain._identity(node), "method": state["method"], "revision_id": state["revision_id"],
                       "steps": state["references"], "revise_step": first if review_status == "revise" else "",
                       "status": review_status, "feedback": feedback, "checks": verdict["checks"]})
    if review_status == "pass" and state["required"]:
        due = (learning_clock.current() + timedelta(days=1)).isoformat(timespec="seconds")
        store.main.execute("INSERT OR IGNORE INTO review (session_id,node_code,due_at) VALUES (?,?,?)",
                           (sid, node["code"], due))
    return execution(store, sid, path, node, goal)


def submit(store, sid, path, node, goal, args):
    state = execution(store, sid, path, node, goal)
    step = state["next_step"]
    if (state["path_id"] != args["path_id"] or state["revision_id"] != args["revision_id"] or
            not step or step["id"] != args["step"]):
        raise ToolError("E_CONFLICT", "学习步骤或方法已变，请刷新后继续")
    answer = args["evidence"]
    case = step.get("case")
    if case:
        verdict = (domain_checks.check_alternating_proof(answer) if case == "alternating"
                   else domain_checks.check_python_results(answer.get("outputs")))
        if verdict["status"] != "pass":
            return {**state, "feedback": verdict}
        assurance = verdict["assurance"]
    else:
        for field in step["fields"]:
            key = field["id"]
            value = answer.get(key)
            valid = (type(value) is int and value > 0 if key == "minutes"
                     else isinstance(value, str) and (bool(value.strip()) if key == "code" else has_observation(value)))
            if not valid:
                raise ToolError("E_SCHEMA", "请提供具体证据：" + field["label"])
        statements = [" ".join(str(answer[item["id"]]).casefold().split()) for item in step["fields"]]
        if len(set(statements)) != len(statements):
            raise ToolError("E_SCHEMA", "请针对各项要求分别提交证据")
        assurance = "recorded"
    saved = {key: answer[key] for key in answer if key in {item["id"] for item in step["fields"]}} if not case else answer
    store._insert_eval(sid, "method_step", {"path_id": path["id"], "node_code": node["code"],
                       "identity": domain._identity(node), "method": state["method"], "revision_id": state["revision_id"],
                       "step": step["id"], "evidence": saved, "assurance": assurance})
    return execution(store, sid, path, node, goal)
