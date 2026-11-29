"""Private web use cases over the same learning services used by MCP."""

from contextlib import closing, contextmanager
import json
from pathlib import Path
from threading import Lock
from time import monotonic

from domain_constants import TASK_KINDS
from errors import ToolError
from learning_policy import has_observation
from learning_core import knowledge
from learning_core.domain import confirmed_profile, research_basis, research_excerpts, strategy
from learning_core.goals import confirm_goal, open_goal
from learning_core.plans import get_learning_state, preview_plan, publish_plan
from learning_core.practice import check_task_session, record_feedback, start_day, submit_attempt
from learning_core.requirements import need_session
from learning_core.teaching import get_lesson
from storage.common import transaction
from storage.workspace_lock import workspace_lock
from store import Store
from tools_registry import specs
from validate import SchemaError, validate
from . import phase2, phase4, phase5, prompts, records
from .views import public_result

_TRANSPORT_SCHEMAS = {name: (properties, required) for name, _, _, properties, required in specs({"TASK_KINDS": TASK_KINDS})}
_SERVICES = {
    "goals/open": ("session_open", open_goal),
    "goals/confirm": ("goal_confirm", confirm_goal),
    "learning/state": ("learning_state", lambda store, args: get_learning_state(store, args, review_details=True)),
    "learning/day": ("day_start", start_day),
    "learning/lesson": ("lesson_get", get_lesson),
}
_ID = {"type": "string", "minLength": 1, "maxLength": 128}
_EXTRAS = {
    "plans/generate": ({"session_id": _ID, "materials": {"type": "array", "maxItems": 5,
                       "items": {"type": "string", "maxLength": 3000}},
                       "material_ids": {"type": "array", "maxItems": 3, "items": _ID},
                       "method_execution": {"type": "boolean"},
                       "subjects": {"type": "array", "maxItems": 6,
                                    "items": {"type": "string", "minLength": 1, "maxLength": 80}}}, ["session_id"]),
    "plans/publish": ({"draft_id": _ID}, ["draft_id"]),
    "learning/submit": ({"session_id": _ID, "task_id": _ID, "answer": {"type": "string", "pattern": r"\S",
                         "maxLength": 8000}, "elapsed_s": {"type": "integer", "minimum": 0}}, ["session_id", "task_id", "answer"]),
    "learning/evaluate": ({"session_id": _ID, "task_id": _ID, "attempt_id": _ID,
                           "supporting_evidence": {"type": "string", "pattern": r"\S", "maxLength": 4000}},
                          ["session_id", "task_id", "attempt_id"]),
}
_WRITE = (set(_SERVICES) | set(_EXTRAS) | set(phase2.ROUTES) | set(phase4.ROUTES) | set(phase5.ROUTES)) - (
    {"learning/state"} | phase2.READ_ONLY | phase4.READ_ONLY | phase5.READ_ONLY)
_MODEL_ROUTES = {"plans/generate", "learning/evaluate"} | phase2.MODEL | phase4.MODEL


def _schema(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def _check(value, schema):
    errors = validate(value, schema)
    if errors:
        raise SchemaError(errors)


class Application:
    def __init__(self, workspace, provider=None, *, call_limit=25, token_limit=250_000, prices=None):
        self.workspace = Path(workspace)
        self._store_lock = Lock()
        self.model_lock = self.workspace / "data" / "web" / "model.lock"
        self.model_lock.parent.mkdir(parents=True, exist_ok=True)
        self.provider = provider
        self.call_limit = call_limit
        self.token_limit = token_limit
        self.prices = prices

    @contextmanager
    def store(self):
        with self._store_lock, closing(Store(self.workspace)) as store, store.operation():
            yield store

    def execute(self, route, args, key):
        if route in _SERVICES:
            name, function = _SERVICES[route]
            schema = _schema(*_TRANSPORT_SCHEMAS[name])
        elif route in phase5.ROUTES:
            schema = _schema(*phase5.ROUTES[route])
        elif route in phase4.ROUTES:
            schema = _schema(*phase4.ROUTES[route])
        elif route in _EXTRAS or route in phase2.ROUTES:
            schema = _schema(*(_EXTRAS[route] if route in _EXTRAS else phase2.ROUTES[route]))
        else:
            raise ToolError("E_NOTFOUND", "接口不存在")
        _check(args, schema)
        if route not in _WRITE:
            with self.store() as store:
                return 200, public_result(route, self._mutate(store, route, args))
        if not key or not 1 <= len(key) <= 128:
            raise ToolError("E_SCHEMA", "写入请求需要 Idempotency-Key")
        digest = records.request_digest(route, args)
        if route in _MODEL_ROUTES:
            # The operation lock spans inference. The learning database lock does not.
            with workspace_lock(self.model_lock, timeout=0, model=True):
                with self.store() as store:
                    cached = self._cached(store, route, key, digest)
                    if cached is not None:
                        return cached
                if route in phase4.MODEL:
                    finalize = phase4.prepare_model(self, route, args)
                elif route in phase2.MODEL:
                    finalize = phase2.prepare_model(self, route, args)
                else:
                    finalize = self.generate(args) if route == "plans/generate" else self.evaluate(args)
                return self._commit(route, key, digest, finalize)
        return self._commit(route, key, digest, lambda store: self._mutate(store, route, args))

    @staticmethod
    def _cached(store, route, key, digest):
        cached = records.receipt(store.main, key, digest)
        if cached is not None:
            code, result = cached
            return code, public_result(route, result) if code == 200 else result

    def _commit(self, route, key, digest, finalize):
        with self.store() as store, transaction(store.main, immediate=True):
            cached = self._cached(store, route, key, digest)
            if cached is not None:
                return cached
            result = public_result(route, finalize(store))
            records.save_receipt(store.main, key, digest, (200, result))
            return 200, result

    def _mutate(self, store, route, args):
        if route in phase5.ROUTES:
            return phase5.execute(store, route, args)
        if route in phase4.ROUTES:
            return phase4.execute(store, route, args)
        if route in phase2.ROUTES:
            value = phase2.execute_local(store, route, args)
            if route == "model/status":
                value.update(call_limit=self.call_limit, token_limit=self.token_limit)
            return value
        if route == "plans/publish":
            plan, bound_goal = records.read_draft(store.main, args["draft_id"])
            if plan.get("kind") == "replan":
                raise ToolError("E_CONFLICT", "请通过调节草案确认入口应用")
            if store.goal_get(plan["session_id"]) != bound_goal:
                raise ToolError("E_CONFLICT", "目标有变化，请重新生成草案")
            basis = plan.pop("_context_basis", None)
            if basis is not None and self._plan_basis(store, plan["session_id"], bound_goal, basis.get("material_ids")) != basis:
                raise ToolError("E_CONFLICT", "规划引用的资料、能力证据或课程状态已更新，请重新生成草案")
            published = publish_plan(store, plan)
            if basis and "preferences" in basis:
                store._insert_eval(plan["session_id"], "planning_materials", {
                    "path_id": published["path_id"], "materials": basis["materials"],
                    "preferences": basis["preferences"]})
            return published
        if route == "learning/submit":
            check_task_session(store, args["task_id"], args["session_id"])
            return submit_attempt(store, args)
        return _SERVICES[route][1](store, args)

    def _model(self, task, instructions, context, schema, output_tokens):
        if self.provider is None or "structured_output" not in self.provider.capabilities:
            raise ToolError("E_MODEL_CONFIG", "当前工作区未配置支持结构化输出的模型")
        estimated_input = len(records.encoded([instructions, context, schema]).encode()) + 512
        tokens = estimated_input + output_tokens
        with self.store() as store, transaction(store.main, immediate=True):
            run = records.start_model(store.main, task, self.provider, prompts.VERSION, tokens)

        def reserve():
            with self.store() as store, transaction(store.main, immediate=True):
                records.reserve_request(store.main, run, tokens,
                                        call_limit=self.call_limit, token_limit=self.token_limit)

        start = monotonic()
        result = None
        status = "E_MODEL_UPSTREAM"
        try:
            result = self.provider.generate(task, instructions, context, schema,
                                            max_output_tokens=output_tokens, on_request=reserve)
            if validate(result.value, schema):
                raise ToolError("E_MODEL_OUTPUT", "模型输出不符合生成契约")
            status = "ok"
        except ToolError as error:
            status = error.code
            raise
        finally:
            with self.store() as store, transaction(store.main, immediate=True):
                requests = store.main.execute("SELECT requests FROM web_model_run WHERE id=?", (run,)).fetchone()[0]
                usage = records.measure_usage(run, result, requests, tokens, self.prices)
                records.settle_model(store.main, run, status, int((monotonic() - start) * 1000),
                                     result, usage["cost_usd_estimate"])
        return result.value, usage

    @staticmethod
    def _plan_basis(store, sid, goal, material_ids=None):
        current = store.path_active(sid)
        basis = {"version": current["version"] if current else 0,
                "profile": confirmed_profile(store, sid, goal).get("profile_id"),
                "research": research_basis(store, sid, current["id"] if current else None, goal).get("research_id"),
                "inquiries": [item["id"] for item in knowledge.course_context(store.main, sid)]}
        if material_ids is not None:
            materials = [knowledge.read_material(store.main, ident, for_planning=True) for ident in material_ids]
            basis.update(material_ids=material_ids, materials=[
                {key: item[key] for key in ("id", "revision", "digest")} for item in materials],
                preferences=knowledge.preferences(store.main),
                candidates=knowledge.reuse_candidates(store, sid, goal["terminal"], (store.get_session(sid)["raw_goal"],)))
        return basis

    def generate(self, args):
        sid = args["session_id"]
        with self.store() as store:
            session = need_session(store, sid)
            goal = store.goal_get(sid)
            if not goal:
                raise ToolError("E_CONFLICT", "请先确认学习目标")
            active = store.path_active(sid)
            base_version = active["version"] if active else 0
            sources = research_excerpts(store, sid, active["id"] if active else None, goal)
            basis = research_basis(store, sid, active["id"] if active else None, goal)
            domain_profile = confirmed_profile(store, sid, goal)
            material_ids = list(dict.fromkeys(args.get("material_ids", [])))
            context_basis = self._plan_basis(store, sid, goal, material_ids)
            inquiry = knowledge.course_context(store.main, sid)
            candidates = context_basis["candidates"]
            materials = [{**ref, "content": knowledge.read_material(store.main, ref["id"])["content"]}
                         for ref in context_basis["materials"]]
        context = {key: goal[key] for key in ("terminal", "hours_week", "deadline")}
        context.update(raw_goal=session["raw_goal"][:4000], materials=args.get("materials", []),
                       constraints={key: goal["constraints"][key] for key in
                                    ("baseline", "daily_minutes", "required_mastery", "required_criteria")
                                    if key in goal["constraints"]})
        context["workspace_materials"] = materials
        context["learning_preferences"] = context_basis["preferences"]
        context["domain_strategy"] = domain_profile
        context["research_sources"] = sources
        context["research_basis"] = basis
        if inquiry:
            context["related_inquiries"] = inquiry
        if candidates:
            context["prior_ability_candidates"] = candidates
        context["learner_confirmed_subjects"] = args.get("subjects", [])
        compact = self.provider is not None and self.provider.name == "deepseek"
        instructions, schema = ((prompts.COMPACT_PLAN, prompts.COMPACT_PLAN_SCHEMA) if compact
                                else (prompts.PLAN, prompts.PLAN_SCHEMA))
        candidate, usage = self._model("course_plan", instructions, context, schema, 4500)
        if compact:
            candidate = prompts.compact_course(candidate)
        plan = prompts.to_plan(sid, candidate, base_version)
        alignment = None
        if candidate["first_exercises"] and candidate["bands"] and candidate["bands"][0]["skills"]:
            initial = candidate["bands"][0]["skills"][0]
            alignment = self.check_alignment(
                {"node": initial["name"], "practice": initial["practice"], "lesson": initial["teaching"]},
                candidate["first_exercises"])
            initial_strategy = strategy(context["domain_strategy"], {**initial, "desc": initial["practice"]})
            if initial_strategy["method"] in ("proof", "code", "training"):
                for exercise in plan["first_exercises"]:
                    exercise.pop("verification", None)

        def finalize(store):
            if store.goal_get(sid) != goal:
                raise ToolError("E_CONFLICT", "目标有变化，请重新生成草案")
            if self._plan_basis(store, sid, goal, material_ids) != context_basis:
                raise ToolError("E_CONFLICT", "规划引用的资料、能力证据或课程状态已更新，请重新生成草案")
            try:
                _check(plan, _schema(*_TRANSPORT_SCHEMAS["plan_launch"]))
                if args.get("method_execution"):
                    plan["method_execution"] = True
                if basis.get("research_id"):
                    plan["domain_research_basis"] = {"research_id": basis["research_id"], "state": basis["state"],
                                                     "source_ids": [item["id"] for item in basis["sources"] if item.get("id")]}
                preview = preview_plan(store, plan)
            except (ValueError, SchemaError):
                raise ToolError("E_MODEL_OUTPUT", "模型草案未通过课程结构校验") from None
            except ToolError as error:
                if error.code in ("E_SCHEMA", "E_EDGE", "E_CYCLE"):
                    raise ToolError("E_MODEL_OUTPUT", "模型草案未通过课程业务校验") from None
                raise
            draft_id = records.save_draft(store.main, {**plan, "_context_basis": context_basis}, goal)
            outline = [{"name": band["name"], "skills": [node["name"] for node in band["skills"]]}
                       for band in plan["bands"]]
            return {"draft_id": draft_id, "preview": preview, "outline": outline, "usage": usage,
                    "alignment_usage": alignment, "prior_ability_candidates": candidates}

        return finalize

    def check_alignment(self, context, exercises):
        context = {key: context[key] for key in ("node", "practice", "lesson")}
        context["exercises"] = [{"prompt": item["prompt"], "reference": item["reference"],
                                 "answer_key": ({"type": item["answer_type"], "expected": item["expected"]}
                                                if item["answer_type"] != "open" else None)} for item in exercises]
        verdict, usage = self._model("practice_alignment", prompts.ALIGN, context, prompts.ALIGN_SCHEMA, 500)
        if not verdict["aligned"]:
            raise ToolError("E_EXERCISE_ALIGNMENT", "练习与当前能力点未能对齐，请重新生成")
        return usage

    def evaluate(self, args):
        sid, tid, attempt_id = (args[key] for key in ("session_id", "task_id", "attempt_id"))
        extra = args.get("supporting_evidence", "").strip()
        with self.store() as store:
            check_task_session(store, tid, sid)
            task = store.get_task(tid)
            answer, revision, evidence = _pending_answer(store, sid, tid, attempt_id)
        context = {"prompt": task["prompt"][:8000], "reference": (task.get("ref_answer") or "")[:8000],
                   "answer": answer[:8000], "supporting_evidence": [*evidence, extra] if extra else evidence}
        if task.get("practice_role") == "transfer":
            context["transfer_rubric"] = json.loads(task["problem_context"] or "{}")
            context["answer_key"] = json.loads(task["verification"]) if task["verification"] else None
        result, usage = self._model("answer_review", prompts.EVALUATE, context, prompts.EVALUATION_SCHEMA, 900)
        if task.get("practice_role") == "transfer" and result["verdict"] == "ok" and not any(has_observation(item) for item in (answer, *context["supporting_evidence"])):
            result = {"verdict": "undecidable", "reason": "仅提供最终结果，无法核对迁移题要求的操作过程。请补交实际步骤。"}

        def finalize(store):
            _, current_revision, _ = _pending_answer(store, sid, tid, attempt_id)
            if revision != current_revision:
                raise ToolError("E_CONFLICT", "作答复核状态有变化，请刷新后再操作")
            feedback = record_feedback(store, {"session_id": sid, "task_id": tid, **result}, supporting_evidence=extra)
            return {**feedback, "usage": usage,
                    "review_status": "needs_evidence" if feedback["judge"] == "undecidable" else "completed"}

        return finalize


def _pending_answer(store, sid, tid, attempt_id):
    row = store.main.execute(
        "SELECT id,answer,evidence,judge FROM attempt WHERE session_id=? AND task_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1",
        (sid, tid)).fetchone()
    if (not row or row["id"] != attempt_id or not row["answer"] or
            not (row["evidence"] == "pending-judge" or (row["evidence"] == "judged" and row["judge"] == "undecidable"))):
        raise ToolError("E_CONFLICT", "这份作答已变更或无需模型复核")
    revisions = store.main.execute(
        "SELECT id,json_extract(body, '$.supporting_evidence') FROM eval WHERE session_id=? "
        "AND kind='judgment_revision' AND json_extract(body, '$.attempt_id')=? ORDER BY rowid DESC",
        (sid, attempt_id)).fetchall()
    items = list(dict.fromkeys(item[1] for item in reversed(revisions) if item[1]))
    remaining = 12_000
    evidence = []
    for index, item in enumerate(items, 1):
        # Represent all earlier entries in order when possible, with excerpts for long histories.
        limit = min(4000, remaining // max(1, len(items) - index + 1))
        if limit < 24:
            evidence.append(f"另有 {len(items) - index + 1} 条历史证据保留于记录，可由学习者按需补充")
            break
        excerpt = item[:limit]
        evidence.append(excerpt if len(item) <= limit else excerpt + "（节选）")
        remaining -= len(excerpt)
    return row["answer"], revisions[0][0] if revisions else None, evidence


def error_response(error):
    code = (error.code if isinstance(error, ToolError) else "E_SCHEMA")
    status = {"E_NOTFOUND": 404, "E_CONFLICT": 409, "E_MODEL_BUSY": 409, "E_EXERCISE_ALIGNMENT": 422, "E_LEGACY_RECEIPT": 409, "E_MODEL_RATE": 429, "E_MODEL_BUDGET": 429,
              "E_MODEL_TIMEOUT": 504, "E_MODEL_CONFIG": 503, "E_MODEL_AUTH": 503, "E_MODEL_QUOTA": 503,
              "E_MODEL_OUTPUT": 502, "E_MODEL_UPSTREAM": 502}.get(code, 400)
    return status, {"ok": False, "code": code, "message": error.message if isinstance(error, ToolError) else str(error),
                    **({"status": "processing", "retry_after_s": 2} if code == "E_MODEL_BUSY" else {})}
