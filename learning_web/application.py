"""Private web use cases over the same learning services used by MCP."""

from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic

from domain_constants import TASK_KINDS
from errors import ToolError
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
from . import prompts, records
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
                       "items": {"type": "string", "maxLength": 3000}}}, ["session_id"]),
    "plans/publish": ({"draft_id": _ID}, ["draft_id"]),
    "learning/submit": ({"session_id": _ID, "task_id": _ID, "answer": {"type": "string", "pattern": r"\S",
                         "maxLength": 8000}, "elapsed_s": {"type": "integer", "minimum": 0}}, ["session_id", "task_id", "answer"]),
    "learning/evaluate": ({"session_id": _ID, "task_id": _ID, "attempt_id": _ID,
                           "supporting_evidence": {"type": "string", "pattern": r"\S", "maxLength": 4000}},
                          ["session_id", "task_id", "attempt_id"]),
}
_WRITE = (set(_SERVICES) | set(_EXTRAS)) - {"learning/state"}
_MODEL_ROUTES = {"plans/generate", "learning/evaluate"}


def _schema(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def _check(value, schema):
    errors = validate(value, schema)
    if errors:
        raise SchemaError(errors)


class Application:
    def __init__(self, workspace, provider=None, *, call_limit=25, token_limit=250_000, prices=None):
        self.workspace = Path(workspace)
        self.model_lock = self.workspace / "data" / "web" / "model.lock"
        self.model_lock.parent.mkdir(parents=True, exist_ok=True)
        self.provider = provider
        self.call_limit = call_limit
        self.token_limit = token_limit
        self.prices = prices

    @contextmanager
    def store(self):
        with closing(Store(self.workspace)) as store, store.operation():
            yield store

    def execute(self, route, args, key):
        if route in _SERVICES:
            name, function = _SERVICES[route]
            schema = _schema(*_TRANSPORT_SCHEMAS[name])
        elif route in _EXTRAS:
            schema = _schema(*_EXTRAS[route])
        else:
            raise ToolError("E_NOTFOUND", "接口不存在")
        _check(args, schema)
        if route not in _WRITE:
            with self.store() as store:
                return 200, public_result(route, function(store, args))
        if not key or not 1 <= len(key) <= 128:
            raise ToolError("E_SCHEMA", "写入请求需要 Idempotency-Key")
        digest = records.request_digest(route, args)
        if route in _MODEL_ROUTES:
            # The operation lock spans inference. The learning database lock does not.
            with workspace_lock(self.model_lock):
                with self.store() as store:
                    cached = self._cached(store, route, key, digest)
                    if cached is not None:
                        return cached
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
        if route == "plans/publish":
            plan, bound_goal = records.read_draft(store.main, args["draft_id"])
            if store.goal_get(plan["session_id"]) != bound_goal:
                raise ToolError("E_CONFLICT", "目标有变化，请重新生成草案")
            return publish_plan(store, plan)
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
        cost = None
        status = "E_MODEL_UPSTREAM"
        try:
            result = self.provider.generate(task, instructions, context, schema,
                                            max_output_tokens=output_tokens, on_request=reserve)
            if self.prices and result.input_tokens is not None and result.output_tokens is not None:
                cost = str((self.prices[0] * result.input_tokens + self.prices[1] * result.output_tokens) / 1_000_000)
            if validate(result.value, schema):
                raise ToolError("E_MODEL_OUTPUT", "模型输出不符合生成契约")
            status = "ok"
            return result.value, {"run_id": run, "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
                                  "cost_usd_estimate": cost}
        except ToolError as error:
            status = error.code
            raise
        finally:
            with self.store() as store, transaction(store.main, immediate=True):
                records.settle_model(store.main, run, status, int((monotonic() - start) * 1000), result, cost)

    def generate(self, args):
        sid = args["session_id"]
        with self.store() as store:
            session = need_session(store, sid)
            goal = store.goal_get(sid)
            if not goal:
                raise ToolError("E_CONFLICT", "请先确认学习目标")
            active = store.path_active(sid)
            base_version = active["version"] if active else 0
        context = {key: goal[key] for key in ("terminal", "hours_week", "deadline")}
        context.update(raw_goal=session["raw_goal"][:4000], materials=args.get("materials", []),
                       constraints={key: goal["constraints"][key] for key in
                                    ("baseline", "daily_minutes", "required_mastery", "required_criteria")
                                    if key in goal["constraints"]})
        candidate, usage = self._model("course_plan", prompts.PLAN, context, prompts.PLAN_SCHEMA, 4500)
        plan = prompts.to_plan(sid, candidate, base_version)

        def finalize(store):
            if store.goal_get(sid) != goal:
                raise ToolError("E_CONFLICT", "目标有变化，请重新生成草案")
            try:
                _check(plan, _schema(*_TRANSPORT_SCHEMAS["plan_launch"]))
                preview = preview_plan(store, plan)
            except (ValueError, SchemaError):
                raise ToolError("E_MODEL_OUTPUT", "模型草案未通过课程结构校验") from None
            except ToolError as error:
                if error.code in ("E_SCHEMA", "E_EDGE", "E_CYCLE"):
                    raise ToolError("E_MODEL_OUTPUT", "模型草案未通过课程业务校验") from None
                raise
            draft_id = records.save_draft(store.main, plan, goal)
            outline = [{"name": band["name"], "skills": [node["name"] for node in band["skills"]]}
                       for band in plan["bands"]]
            return {"draft_id": draft_id, "preview": preview, "outline": outline, "usage": usage}

        return finalize

    def evaluate(self, args):
        sid, tid, attempt_id = (args[key] for key in ("session_id", "task_id", "attempt_id"))
        extra = args.get("supporting_evidence", "").strip()
        with self.store() as store:
            check_task_session(store, tid, sid)
            task = store.get_task(tid)
            answer, revision, evidence = _pending_answer(store, sid, tid, attempt_id)
        context = {"prompt": task["prompt"][:8000], "reference": (task.get("ref_answer") or "")[:8000],
                   "answer": answer[:8000], "supporting_evidence": [*evidence, extra] if extra else evidence}
        result, usage = self._model("answer_review", prompts.EVALUATE, context, prompts.EVALUATION_SCHEMA, 900)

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
        "AND kind='judgment_revision' AND json_extract(body, '$.attempt_id')=? ORDER BY rowid DESC LIMIT 3",
        (sid, attempt_id)).fetchall()
    return row["answer"], revisions[0][0] if revisions else None, [item[1] for item in reversed(revisions) if item[1]]


def error_response(error):
    code = (error.code if isinstance(error, ToolError) else "E_SCHEMA")
    status = {"E_NOTFOUND": 404, "E_CONFLICT": 409, "E_LEGACY_RECEIPT": 409, "E_MODEL_RATE": 429, "E_MODEL_BUDGET": 429,
              "E_MODEL_TIMEOUT": 504, "E_MODEL_CONFIG": 503, "E_MODEL_AUTH": 503, "E_MODEL_QUOTA": 503,
              "E_MODEL_OUTPUT": 502, "E_MODEL_UPSTREAM": 502}.get(code, 400)
    return status, {"ok": False, "code": code, "message": error.message if isinstance(error, ToolError) else str(error)}
