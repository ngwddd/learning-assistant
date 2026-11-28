"""Private web use cases over the same learning services used by MCP."""

from contextlib import closing, contextmanager
from time import monotonic

from domain_constants import TASK_KINDS
from errors import ToolError
from learning_core.goals import confirm_goal, open_goal
from learning_core.plans import get_learning_state, preview_plan, publish_plan
from learning_core.practice import check_task_session, record_feedback, start_day, submit_attempt
from learning_core.requirements import need_session
from learning_core.teaching import get_lesson
from store import Store
from tools_registry import specs
from validate import SchemaError, validate
from . import prompts
from .records import WebRecords, encoded

_TRANSPORT_SCHEMAS = {name: (properties, required) for name, _, _, properties, required in specs({"TASK_KINDS": TASK_KINDS})}
_SERVICES = {
    "goals/open": ("session_open", open_goal),
    "goals/confirm": ("goal_confirm", confirm_goal),
    "learning/state": ("learning_state", get_learning_state),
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
    "learning/evaluate": ({"session_id": _ID, "task_id": _ID, "attempt_id": _ID}, ["session_id", "task_id", "attempt_id"]),
}
_WRITE = (set(_SERVICES) | set(_EXTRAS)) - {"learning/state"}
_HIDDEN = {"ref_answer", "verification", "reference", "hint1", "hint2", "hint3", "corrected_key", "previous_key"}


def _schema(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def _check(value, schema):
    errors = validate(value, schema)
    if errors:
        raise SchemaError(errors)


def public_result(value):
    if isinstance(value, dict):
        return {key: public_result(item) for key, item in value.items() if key not in _HIDDEN}
    if isinstance(value, list):
        return [public_result(item) for item in value]
    return value


class Application:
    def __init__(self, workspace, provider=None, *, call_limit=25, token_limit=250_000):
        self.workspace = workspace
        self.records = WebRecords(workspace)
        self.provider = provider
        self.call_limit = call_limit
        self.token_limit = token_limit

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
                return 200, public_result(function(store, args))
        if not key or not 1 <= len(key) <= 128:
            raise ToolError("E_SCHEMA", "写入请求需要 Idempotency-Key")
        cached = self.records.begin(key, route, args)
        if cached is not None:
            return cached
        try:
            result = self._mutate(route, args)
            response = (200, public_result(result))
        except (ToolError, SchemaError, ValueError) as error:
            response = error_response(error)
        self.records.finish(key, response)
        return response

    def _mutate(self, route, args):
        if route == "plans/generate":
            return self.generate(args)
        if route == "learning/evaluate":
            return self.evaluate(args)
        with self.store() as store:
            if route == "plans/publish":
                plan, bound_goal = self.records.read_draft(args["draft_id"])
                if store.goal_get(plan["session_id"]) != bound_goal:
                    raise ToolError("E_CONFLICT", "目标有变化，请重新生成草案")
                return publish_plan(store, plan)
            if route == "learning/submit":
                check_task_session(store, args["task_id"], args["session_id"])
                return submit_attempt(store, args)
            return _SERVICES[route][1](store, args)

    def _model(self, task, instructions, context, schema, output_tokens):
        if self.provider is None:
            raise ToolError("E_MODEL_CONFIG", "当前工作区未配置模型服务")
        if "structured_output" not in self.provider.capabilities:
            raise ToolError("E_MODEL_CONFIG", "该模型未启用结构化输出")
        estimated_input = len(encoded([instructions, context, schema]).encode()) + 512
        run = self.records.reserve(task, self.provider, prompts.VERSION, estimated_input + output_tokens,
                                   call_limit=self.call_limit, token_limit=self.token_limit)
        start = monotonic()
        result = None
        status = "E_MODEL_UPSTREAM"
        try:
            result = self.provider.generate(task, instructions, context, schema, max_output_tokens=output_tokens)
            if validate(result.value, schema):
                raise ToolError("E_MODEL_OUTPUT", "模型输出不符合生成契约")
            status = "ok"
            return result.value, {"run_id": run, "input_tokens": result.input_tokens,
                                  "output_tokens": result.output_tokens}
        except ToolError as error:
            status = error.code
            raise
        finally:
            self.records.settle(run, status, int((monotonic() - start) * 1000), result)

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
        try:
            _check(plan, _schema(*_TRANSPORT_SCHEMAS["plan_launch"]))
            with self.store() as store:
                if store.goal_get(sid) != goal:
                    raise ToolError("E_CONFLICT", "目标有变化，请重新生成草案")
                preview = preview_plan(store, plan)
                draft_id = self.records.draft(plan, goal)
        except (ValueError, SchemaError) as error:
            raise ToolError("E_MODEL_OUTPUT", str(error)) from None
        outline = [{"name": band["name"], "skills": [node["name"] for node in band["skills"]]}
                   for band in plan["bands"]]
        return {"draft_id": draft_id, "preview": preview, "outline": outline, "usage": usage}

    def evaluate(self, args):
        sid, tid, attempt_id = (args[key] for key in ("session_id", "task_id", "attempt_id"))
        with self.store() as store:
            check_task_session(store, tid, sid)
            task = store.get_task(tid)
            answer = _pending_answer(store, sid, tid, attempt_id)
        context = {"prompt": task["prompt"][:8000], "reference": (task.get("ref_answer") or "")[:8000],
                   "answer": answer[:8000]}
        result, usage = self._model("answer_review", prompts.EVALUATE, context, prompts.EVALUATION_SCHEMA, 700)
        with self.store() as store:
            _pending_answer(store, sid, tid, attempt_id)
            feedback = record_feedback(store, {"session_id": sid, "task_id": tid, **result})
        return {**feedback, "usage": usage}


def _pending_answer(store, sid, tid, attempt_id):
    row = store.main.execute(
        "SELECT id,answer,evidence FROM attempt WHERE session_id=? AND task_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1",
        (sid, tid)).fetchone()
    if not row or row["id"] != attempt_id or row["evidence"] != "pending-judge" or not row["answer"]:
        raise ToolError("E_CONFLICT", "这份作答已变更或无需模型复核")
    return row["answer"]


def error_response(error):
    code = (error.code if isinstance(error, ToolError) else "E_SCHEMA")
    status = {"E_NOTFOUND": 404, "E_CONFLICT": 409, "E_MODEL_RATE": 429, "E_MODEL_BUDGET": 429,
              "E_MODEL_TIMEOUT": 504, "E_MODEL_CONFIG": 503, "E_MODEL_AUTH": 503, "E_MODEL_QUOTA": 503,
              "E_MODEL_OUTPUT": 502, "E_MODEL_UPSTREAM": 502}.get(code, 400)
    return status, {"ok": False, "code": code, "message": error.message if isinstance(error, ToolError) else str(error)}
