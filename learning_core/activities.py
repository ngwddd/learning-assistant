"""Opt-in lesson activities. Grading and mastery remain owned by the practice engine."""

from hashlib import sha256
from uuid import uuid4

from errors import ToolError
from learning_policy import has_answer, verified_attempt
from problem_identity import same_problem

ACTIONS = {
    "diagnostic": ("teach", "try"), "text_lesson": ("recall", "skip"),
    "guided_question": ("recall", "hint", "explain", "skip"),
    "worked_example": ("try",), "independent_test": ("check",),
    "remediation": ("teach", "try"), "review_pending": (),
}

REMEDIES = {
    "item_defect": "先指出题目缺少的条件，再用一道完整的新题核对。",
    "insufficient_evidence": "写下你的实际步骤，再独立完成新题。",
    "prerequisite": "先回到一个前置概念，写出它的定义和一个例子。",
    "concept": "比较一个符合定义的例子与一个反例。",
    "method": "指出原方法的适用条件，再选择另一种解法。",
    "calculation": "把计算分行，检查每一步的数值和单位。",
    "condition": "列出全部已知条件，圈出之前遗漏的一项。",
    "expression": "用一句完整的话写出你的结论及其依据。",
}

LABELS = {
    "diagnostic": "先想一想完成这个目标需要哪些基础。可以先学，也可以直接独立尝试。",
    "text_lesson": "读完讲解后，闭卷用自己的话说明关键思路。",
    "guided_question": "先写出自己的推理。遇到困难可以逐级求助，或直接看完整讲解。",
    "worked_example": "对照例题，找出自己卡住的一步。随后需要做一道新题。",
    "independent_test": "请在本节点完成一份新的无提示作答，再核对最近一次判分。",
    "remediation": "上次作答仍需补练。可以回看先修和例题，也可以换一道题。",
    "review_pending": "已记录本次独立作答。迁移和延迟复测由课程原有复习流程安排。",
}


def _public(state, lesson, node):
    kind = state["kind"]
    level = state["assistance"]
    text = LABELS[kind]
    if kind == "diagnostic" and node.get("requires"):
        text += "\n先回忆前置节点：" + "、".join(node["requires"])
    if kind in ("text_lesson", "remediation", "worked_example") and state.get("error"):
        text += "\n" + REMEDIES[state["error"]]
    if kind == "text_lesson" or level == 4 and kind == "worked_example":
        text += "\n" + lesson["explanation"]
    if kind == "worked_example":
        example = lesson.get("example") or {}
        text += "\n" + "\n".join(filter(None, (example.get("prompt"), example.get("walkthrough"))))
    if kind == "guided_question":
        text += "\n针对「" + node["name"] + "」，说明这一步的依据。"
        term = next(iter(lesson.get("terms") or []), node["name"])
        text += ("", f"\n先回想「{term}」的定义。", f"\n「{term}」在这里需要哪些条件？",
                 f"\n以「{(lesson.get('example') or {}).get('prompt', node['name'])}」为例，先列出已知条件，剩余推理由你完成。")[min(level, 3)]
    if kind == "guided_question" and state.get("diagnosis"):
        diagnosis = state["diagnosis"]
        if diagnosis["quote"]:
            text += "\n回看你的表述：「" + diagnosis["quote"] + "」"
        text += "\n" + REMEDIES[diagnosis["category"]]
    actions = [a for a in ACTIONS[kind] if a != "hint" or level < 3]
    return {k: state[k] for k in ("schema_version", "activity_id", "revision", "kind", "path_id",
            "path_version", "node_code", "assistance", "error", "attempt_id", "failures")} | {
        "objective_id": node["code"], "objective": node["name"], "prerequisite_ids": node.get("requires", []),
        "strategy_id": "guided_lesson.v1", "resource_ids": lesson.get("resource_ids", []),
        "fallback_kind": "text_lesson", "assessment_id": None,
        "estimated_minutes": lesson["minutes"] if kind == "text_lesson" else 2,
        "assistance_ceiling": 0 if kind == "independent_test" else 4, "allowed_actions": actions,
        "required_evidence": ["graded_fresh_attempt"] if kind == "independent_test" else [],
        "instruction": text.strip(), "guidance_source": state.get("guidance_source"), "status": "pending" if kind != "review_pending" else "awaiting_review",
    }


def advance(store, sid, code, path, lesson, request, *, diagnosis=None, guidance_source="local"):
    node = next(n for n in path["spec"]["nodes"] if n["code"] == code)
    digest = lesson["content_digest"]
    state = store.activity_snapshot(sid, path["id"], code, digest)
    if state is None:
        identity = sha256(f"{sid}/{path['id']}/{code}/{digest}".encode()).hexdigest()
        state = {"schema_version": 1, "activity_id": identity, "revision": identity, "path_id": path["id"],
                 "path_version": path["version"], "node_code": code, "content_digest": digest,
                 "kind": "diagnostic", "assistance": 0, "error": None, "attempt_id": None, "failures": 0}
    if state["kind"] == "review_pending":
        matched = next((a for a in store.activity_attempts(sid, code, state["watermark"], state.get("prior_task_ids"))
                        if a["id"] == state["attempt_id"]), None)
        if not matched or matched["result"] != "ok" or not verified_attempt(matched):
            state.update(kind="remediation", error="insufficient_evidence")
    action = request["action"]
    if action == "view":
        result = _public(state, lesson, node)
        if state["kind"] == "independent_test":
            result["tasks"] = store.activity_pending(sid, code, state["watermark"], state.get("prior_task_ids"))
        return result
    if request.get("revision") != state["revision"] or action not in _public(state, lesson, node)["allowed_actions"]:
        raise ToolError("E_CONFLICT", "活动或路径已变化，请重新读取当前步骤")
    if request.get("difficulty"):
        if action != "teach" or state["kind"] != "remediation" or request["difficulty"] not in REMEDIES:
            raise ToolError("E_SCHEMA", "困难类型仅用于选择补救讲解")
        state.update(error=request["difficulty"], error_source="learner_report")
    if action == "recall" and not has_answer(request.get("answer")):
        raise ToolError("E_SCHEMA", "请先写下回忆内容")
    if action == "check":
        attempts = store.activity_attempts(sid, code, state["watermark"], state.get("prior_task_ids"))
        if not attempts or not verified_attempt(attempts[-1]):
            raise ToolError("E_CONFLICT", "需要当前活动开始后新出的题目及已复核的作答")
        attempt = attempts[-1]
        seen = store.previous_prompts(sid, code, attempt["task_seq"])
        example = (lesson.get("example") or {}).get("prompt")
        if example:
            seen.append(example)
        independent = not attempt["hint_level"] and not any(same_problem(attempt["prompt"], p) for p in seen)
        passed = independent and (attempt.get("judge") or attempt["result"]) == "ok"
        state.update(kind="review_pending" if passed else "remediation", attempt_id=attempt["id"],
                     error=None if passed else ("insufficient_evidence" if not independent else "method"),
                     failures=state["failures"] + int(not passed))
    elif action == "recall" and diagnosis and state.get("guided_rounds", 0) < 2:
        state.update(kind="guided_question", diagnosis=diagnosis, guided_rounds=state.get("guided_rounds", 0)+1)
    elif action in ("try", "skip") or action == "recall" and state["kind"] == "guided_question":
        state.pop("diagnosis", None)
        state.pop("guided_rounds", None)
        # SQLite may reuse a deleted task's rowid. Preserve the identity of
        # tasks that already existed instead of relying on the counter alone.
        state.update(kind="independent_test", assistance=0, watermark=store.task_watermark(sid),
                     prior_task_ids=store.activity_task_ids(sid, code))
    elif action == "teach":
        state.update(kind="worked_example" if state["failures"] >= 2 else "text_lesson", assistance=0)
    elif action == "recall":
        state.update(kind="guided_question", assistance=0)
    elif action == "hint":
        state["assistance"] += 1
    elif action == "explain":
        state.update(kind="worked_example", assistance=4)
    state.update(revision=uuid4().hex, last_action=action, strategy_version="1",
                 delivered_level=state["assistance"], exposure_event=action in ("teach", "hint", "explain"))
    if action in ("hint", "explain"):
        state["requested_level"] = state["assistance"]
    if action == "recall":
        state["recall_response"] = request["answer"]
        state["guidance_source"] = guidance_source
    else:
        state.pop("recall_response", None)
        state.pop("guidance_source", None)
    store._insert_eval(sid, "node_activity", state)
    return _public(state, lesson, node)
