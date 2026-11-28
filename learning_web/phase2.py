"""Prototype Web commands over shared learning services."""

import re
from time import time

from coach import Coach
from errors import ToolError
from learning_policy import verified_attempt
from learning_core import replanning
from learning_core.assessment import band_gate, graduation, record_checkpoint
from learning_core.practice import add_task, check_task_session, next_hint, require_current_task_plan, week_report
from learning_core.requirements import need_session
from planning_workflow import _current_assessment_research

from . import prompts, records
from .provider import network_status

ID = {"type": "string", "minLength": 1, "maxLength": 128}
TEXT = {"type": "string", "minLength": 1, "maxLength": 8000, "pattern": r"\S"}
SID = {"session_id": ID}
TASK = {**SID, "task_id": ID}
ROUTES = {
    "knowledge/intent": ({"question": TEXT}, ["question"]),
    "model/status": ({}, []),
    "knowledge/answer": ({"question": TEXT, "parent": TEXT}, ["question"]),
    "learning/next_exercise": ({**SID, "node_code": ID, "review": {"type": "boolean"}}, ["session_id", "node_code"]),
    "learning/hint": (TASK, list(TASK)),
    "learning/checkpoint": ({**SID, "band_code": ID, "submission": TEXT}, ["session_id", "band_code", "submission"]),
    "learning/gate": (SID, list(SID)),
    "learning/week": (SID, list(SID)),
    "learning/graduate": ({**SID, "preview": {"type": "boolean"}}, list(SID)),
    "learning/sources": (SID, list(SID)),
    "plans/history": (SID, list(SID)),
    "plans/replan": ({**SID, "after_band": ID, "instruction": TEXT, "band_codes": {
        "type": "array", "items": ID, "minItems": 1, "maxItems": 24}},
        ["session_id", "after_band", "instruction"]),
    "plans/restore_preview": ({**SID, "version": {"type": "integer", "minimum": 1}}, ["session_id", "version"]),
    "plans/apply_replan": ({"draft_id": ID}, ["draft_id"]),
    "plans/cancel_replan": ({"draft_id": ID}, ["draft_id"]),
    "memory/save": ({"front": TEXT, "back": TEXT}, ["front", "back"]),
    "memory/list": ({}, []),
}
MODEL = {"knowledge/answer", "learning/next_exercise", "learning/checkpoint", "plans/replan"}
READ_ONLY = {"plans/history", "memory/list", "learning/sources", "knowledge/intent", "model/status"}


def _draft(store, result):
    value = {**result, "kind": "replan", "expires": int(time()) + 1800}
    ident = records.save_draft(store.main, value, result["goal"])
    return {"draft_id": ident, "base_version": result["version"], "diff": result["diff"], "expires": value["expires"]}


def _read_draft(store, ident):
    draft, _ = records.read_draft(store.main, ident)
    if draft.get("kind") != "replan" or draft["expires"] <= time():
        raise ToolError("E_CONFLICT", "调节草案已过期或类型不符")
    return draft


def infer_intent(question):
    if re.search(r"记忆卡|闪卡|帮我记|背诵|背下|flashcards?|memorize", question, re.IGNORECASE):
        return "memory"
    if re.search(r"想学|学会|学习计划|系统学习|课程|训练计划|(?:用|花|在).{1,18}(?:周|个月|天).{0,16}学"
                 r"|learn (?:to |how)|study plan|teach me", question, re.IGNORECASE):
        return "learn"
    if re.search(r"深入探索|循序探索|逐步探究|explore (?:how|why|the)", question, re.IGNORECASE):
        return "explore"
    return "answer"


def execute_local(store, route, args):
    sid = args.get("session_id")
    if route == "knowledge/intent":
        return {"mode": infer_intent(args["question"])}
    if route == "model/status":
        count, tokens, cost = store.main.execute(
            "SELECT COALESCE(SUM(requests),0),COALESCE(SUM(CASE WHEN input_tokens IS NOT NULL "
            "AND output_tokens IS NOT NULL THEN MAX(0,requests-1)*reserved_tokens+input_tokens+output_tokens "
            "ELSE requests*reserved_tokens END),0), SUM(CAST(cost_usd_estimate AS REAL)) FROM web_model_run"
        ).fetchone()
        return {"requests": count, "metered_tokens": tokens, "estimated_cost_usd": cost, **network_status()}
    if route == "learning/hint":
        check_task_session(store, args["task_id"], sid)
        require_current_task_plan(store, args["task_id"])
        return next_hint(store, args)
    if route == "learning/gate":
        return band_gate(store, args)
    if route == "learning/week":
        return week_report(store, args)
    if route == "learning/graduate":
        return graduation(store, args)
    if route == "plans/history":
        return {"versions": replanning.history(store, sid)}
    if route == "learning/sources":
        need_session(store, sid)
        items = store.research_list(sid)
        scans = {row["id"]: row for row in store.digs(sid)}
        current = _current_assessment_research(store, items, scans)
        return {"sources": [
            {"title": source.get("title") or source.get("locator") or "资料引文",
             "locator": source.get("locator"), "url": source.get("url"),
             "verified_at": source.get("source_verified_at"),
             "status": ("current" if any(source in row["sources"] for row in current
                                        if row["id"] == original["id"]) else "historical")
                        if source.get("source_sha256") else "reported"}
            for original in items for source in original["sources"] if isinstance(source, dict)]}
    if route == "plans/restore_preview":
        active = replanning.active_plan(store, sid)
        return _draft(store, replanning.restore_candidate(store, sid, active, args["version"]))
    if route in ("plans/apply_replan", "plans/cancel_replan"):
        ident = args["draft_id"]
        draft = _read_draft(store, ident)
        result = replanning.apply(store, draft) if route == "plans/apply_replan" else {"cancelled": True}
        store.main.execute("DELETE FROM web_draft WHERE id=?", (ident,))
        return result
    if route == "memory/list":
        return {"cards": [dict(row) for row in store.main.execute("SELECT id,front,back FROM web_memory ORDER BY rowid DESC")]}
    if route == "memory/save":
        cursor = store.main.execute("INSERT INTO web_memory (front,back) VALUES (?,?)", (args["front"], args["back"]))
        return {"id": cursor.lastrowid, "front": args["front"], "back": args["back"]}
    raise ToolError("E_NOTFOUND", "入口不存在")


def prepare_model(app, route, args):
    if route == "knowledge/answer":
        answer, usage = app._model("knowledge_answer", prompts.KNOWLEDGE, args, prompts.KNOWLEDGE_SCHEMA, 1200)
        return lambda _store: {**answer, "source_status": "unverified", "usage": usage}
    sid = args["session_id"]
    with app.store() as store:
        active = replanning.active_plan(store, sid)
        since = replanning.waterline(store, sid)
        if route == "plans/replan":
            anchor = args["after_band"]
            chosen = replanning.replacement_scope(store, sid, active, anchor, args.get("band_codes"))
            context = replanning.model_context(store, sid, active, anchor, chosen, args["instruction"])
        elif route == "learning/next_exercise":
            node = next((node for node in active["spec"]["nodes"] if node["code"] == args["node_code"]), None)
            kind = "review" if args.get("review", False) else "new"
            eligible = "review_nodes" if kind == "review" else "ready_nodes"
            practice = Coach(store).practice_scope(sid, active["spec"])
            if node is None or node["code"] not in practice[eligible]:
                raise ToolError("E_CONFLICT", "能力点尚未开放练习")
            target = practice["mastery_practice"].get(node["code"], {}) if kind == "review" else {}
            if target and not target["available"]:
                raise ToolError("E_CONFLICT", "专项复测尚未到期")
            transfer = target.get("practice_role") == "transfer"
            transfer_ready = transfer and any(
                row["node_code"] == node["code"] and row["result"] == "ok" and not row["hint_level"] and verified_attempt(row)
                and row["task_problem_context"].get("problem_family") == "web_learning_objective"
                for row in store.attempts(sid))
            purpose = "transfer_preparation" if transfer and not transfer_ready else target.get("purpose", "normal")
            transfer = transfer_ready
            if active["spec"]["launch"].get("assessment_profile"):
                raise ToolError("E_CONFLICT", "正式考核的题目继续使用 MCP")
            prior = [row[0] for row in store.main.execute(
                "SELECT prompt FROM task WHERE session_id=? AND node_code=? ORDER BY rowid DESC LIMIT 6", (sid, node["code"]))]
            overrides, _ = store.lesson_snapshot(sid, active["id"])
            context = {"node": node["name"], "practice": node["desc"],
                       "lesson": overrides.get(node["code"], active["spec"].get("lessons", {}).get(node["code"], {})),
                       "recent_prompts": prior, "assessment_purpose": purpose}
        else:
            gate = band_gate(store, {"session_id": sid})
            check = gate.get("checkpoint") or {}
            if (gate.get("band") or {}).get("code") != args["band_code"] or not check.get("criteria"):
                raise ToolError("E_CONFLICT", "请先完成当前阶段练习")
            if next(band for band in active["spec"]["bands"] if band["code"] == args["band_code"])["gate"].get("numeric_rules"):
                raise ToolError("E_CONFLICT", "量化考核继续使用 MCP 提交原始量测")
            context = {"criteria": [{"id": row["id"], "criterion": row.get("criterion")}
                                    for row in check["criteria"]], "submission": args["submission"]}

    alignment = None
    if route == "plans/replan":
        answer, usage = app._model("replan_segment", prompts.REPLAN, context, prompts.REPLAN_SCHEMA, 4500)
        segment = {"bands": answer["bands"], "first_exercises": [],
                   "first_session_minutes": active["spec"]["launch"]["first_session_minutes"]}
    elif route == "learning/next_exercise":
        answer, usage = app._model("practice_question", prompts.TRANSFER if transfer else prompts.PRACTICE, context,
                                   prompts.TRANSFER_SCHEMA if transfer else prompts.EXERCISE_SCHEMA, 1000)
        alignment = app.check_alignment(context, [answer])
    else:
        answer, usage = app._model("checkpoint_review", prompts.CHECKPOINT, context, prompts.CHECKPOINT_SCHEMA, 1000)

    def finish(store):
        current = replanning.active_plan(store, sid)
        if current["id"] != active["id"] or replanning.waterline(store, sid) != since:
            raise ToolError("E_CONFLICT", "其他设备已更新进度，请刷新后重试")
        if route == "plans/replan":
            combined = replanning.merge_replacement(store, sid, current, anchor, chosen, segment)
            result = _draft(store, replanning.prepare(store, sid, current, combined, reason="replace"))
        elif route == "learning/next_exercise":
            exercise = prompts.exercise_args(answer)
            exercise.update(problem_family="web_learning_objective", transfer_context=answer["prompt"])
            if transfer:
                exercise.update(practice_role="transfer", transfer_context=answer["transfer_context"],
                                transfer_criterion=answer["transfer_criterion"])
            result = add_task(store, {"session_id": sid, "node_code": node["code"], "kind": kind, **exercise})
        else:
            result = record_checkpoint(store, {**args, "results": answer["results"]}, assessment_origin="model_review")
        return {**result, "usage": usage, **({"alignment_usage": alignment} if alignment else {})}

    return finish
