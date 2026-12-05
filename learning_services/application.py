"""Private web use cases over the same learning services used by MCP."""

from contextlib import nullcontext
import json
import re
from pathlib import Path

from domain_constants import TASK_KINDS
from errors import ToolError
from learning_policy import has_observation
from learning_core.activities import REMEDIES
from learning_core import domain
from learning_core.goals import confirm_goal, open_goal
from learning_core.plans import get_learning_state, publish_plan
from learning_core.practice import check_task_session, record_feedback, start_day, submit_attempt
from learning_core.teaching import get_lesson
from storage.common import transaction
from storage.workspace_lock import workspace_lifecycle, workspace_lock
from storage.workspace import WorkspaceRepository
from learning_contracts.workspace import WorkspaceAccess
from learning_contracts.operations import operation_inputs
from learning_contracts.validation import check_arguments, input_schema
from . import course, ongoing, library, planning, intake, studio
from learning_ai import gateway, prompts
from learning_ai.provider import network_status
from storage import model_records as records
from learning_contracts.results import public_result
from learning_contracts.generation import INPUTS as _EXTRAS

_OPERATION_INPUTS = operation_inputs(TASK_KINDS)
def _learning_state(store, args):
    state = get_learning_state(store, args, review_details=True)
    sid = state.get("session_id")
    if sid and not state.get("path"):
        planning.require_visible_course(store, sid)
        draft = planning.initial_drafts(store, sid).fetchone()
        if draft:
            plan = json.loads(draft["plan"])
            state["draft"] = {"draft_id": draft["id"], "outline": planning.draft_outline(plan),
                              "exercise_pending": plan.get("_exercise_pending", False),
                              "material_refs": plan.get("_context_basis", {}).get("materials", [])}
    if state.get("path"):
        _, seen = store.lesson_snapshot(state["session_id"], state["path"]["path_id"])
        state["completed_lessons"] = sorted(seen)
    return state


_SERVICES = {
    "goals/open": ("session_open", open_goal),
    "goals/confirm": ("goal_confirm", confirm_goal),
    "learning/state": ("learning_state", _learning_state),
    "learning/day": ("day_start", start_day),
    "learning/lesson": ("lesson_get", get_lesson),
}
_WRITE = (set(_SERVICES) | set(_EXTRAS) | set(course.ROUTES) | set(ongoing.ROUTES) | set(library.ROUTES) | set(studio.ROUTES)) - (
    {"learning/state"} | course.READ_ONLY | ongoing.READ_ONLY | library.READ_ONLY | studio.READ_ONLY)
_MODEL_ROUTES = {"plans/generate", "learning/evaluate"} | course.MODEL | ongoing.MODEL | {"quiz/prepare", "quiz/lesson", "quiz/variant", "network/translate"}


class Application:
    def __init__(self, workspace, provider=None, *, call_limit=25, token_limit=250_000, prices=None,
                 repository: WorkspaceAccess | None = None):
        self.workspace = Path(workspace)
        self.repository = repository if repository is not None else WorkspaceRepository(self.workspace)
        self.model_lock = self.workspace / "data" / "web" / "model.lock"
        self.workspace.parent.mkdir(parents=True, exist_ok=True)
        with workspace_lifecycle(self.workspace.resolve()):
            self.model_lock.parent.mkdir(parents=True, exist_ok=True)
        self.provider = provider
        self.call_limit = call_limit
        self.token_limit = token_limit
        self.prices = prices

    def store(self):
        return self.repository.open()

    def execute(self, route, args, key, *, authorize=None):
        if route in _SERVICES:
            name, function = _SERVICES[route]
            schema = input_schema(*_OPERATION_INPUTS[name], allow_extensions=False)
        elif route in studio.ROUTES:
            schema = input_schema(*studio.ROUTES[route], allow_extensions=False)
        elif route in library.ROUTES:
            schema = input_schema(*library.ROUTES[route], allow_extensions=False)
        elif route in ongoing.ROUTES:
            schema = input_schema(*ongoing.ROUTES[route], allow_extensions=False)
        elif route in _EXTRAS or route in course.ROUTES:
            schema = input_schema(*(_EXTRAS[route] if route in _EXTRAS else course.ROUTES[route]), allow_extensions=False)
        else:
            raise ToolError("E_NOTFOUND", "接口不存在")
        check_arguments(args, schema)
        if authorize:
            with authorize():
                pass
        if route == "library/extract":
            with self.store() as store:
                studio.guard(store, route)
            return 200, intake.extract(args)
        activity_view = route == "learning/lesson" and args.get("activity", {}).get("action") == "view"
        graduation_preview = route == "learning/graduate" and args.get("preview") is True
        if route not in _WRITE or activity_view or graduation_preview:
            with self.store() as store:
                studio.guard(store, route)
                return 200, public_result(route, self._mutate(store, route, args))
        if not key or not 1 <= len(key) <= 128:
            raise ToolError("E_SCHEMA", "写入请求需要 Idempotency-Key")
        digest = records.request_digest(route, args)
        if route == 'media/check':
            with self.store() as store:
                cached = self._cached(store, route, key, digest)
                if cached is not None:
                    return cached
                studio.media(store, 'media/list', args)
            checked = studio.video.inspect_resource(args['resource_id'])
            return self._commit(route, key, digest, lambda store: studio.media(store, route, args, checked), authorize)
        if route == "exam/start":
            # The same cross-process lease covers provider work and exam activation.
            with workspace_lock(self.model_lock, timeout=0, model=True):
                if network_status()["past_deadline"]:
                    raise ToolError("E_MODEL_BUSY", "模型请求仍在结束，请稍后开始测评")
                return self._commit(route, key, digest, lambda store: self._mutate(store, route, args), authorize)
        recall = route == "learning/lesson" and args.get("activity", {}).get("action") == "recall"
        linked_media = route == "media/record" and args.get("action") == "recall" and args.get("activity_revision")
        if route in _MODEL_ROUTES or (recall or linked_media) and self.provider is not None:
            try:
                return self._model_request(route, args, key, digest, recall, linked_media, authorize)
            except ToolError as error:
                if not (recall or linked_media) or error.code != "E_MODEL_BUSY":
                    raise
        return self._commit(route, key, digest, lambda store: self._mutate(store, route, args), authorize)

    def _model_request(self, route, args, key, digest, recall, linked_media, authorize):
        # The operation lock spans inference. The learning database lock does not.
        with workspace_lock(self.model_lock, timeout=0, model=True):
            with self.store() as store:
                cached = self._cached(store, route, key, digest)
                if cached is not None:
                    return cached
            if linked_media:
                lesson_args = {field: args[field] for field in ("session_id", "node_code")}
                lesson_args["activity"] = {"action": "recall", "revision": args["activity_revision"],
                                           "answer": args.get("answer", "")}
                review = self._guided_recall(lesson_args)
                finalize = lambda store: studio.media(store, route, args, advance=review)
            elif recall:
                finalize = self._guided_recall(args)
            elif route == "network/translate":
                finalize = library.review_ui.prepare_translation(self, args)
            elif route in ("quiz/prepare", "quiz/lesson", "quiz/variant"):
                finalize = library.review_ui.prepare(self, args, variant=route == "quiz/variant")
            elif route in ongoing.MODEL:
                finalize = ongoing.prepare_model(self, route, args)
            elif route in course.MODEL:
                finalize = course.prepare_model(self, route, args)
            else:
                finalize = self.generate(args) if route == "plans/generate" else self.evaluate(args)
            return self._commit(route, key, digest, finalize, authorize)

    def _guided_recall(self, args):
        command = args["activity"]
        with self.store() as store:
            current = get_lesson(store, {**args, "activity": {"action": "view"}}, record_view=False)["activity"]
            lesson = get_lesson(store, {field: args[field] for field in ("session_id", "node_code")}, record_view=False).get("lesson", {})
            reference = {field: lesson.get(field) for field in ("terms", "explanation", "example")}
            sid, code = args["session_id"], args["node_code"]
            _, ability, goal = course._method_target(store, sid, code)
            strategy = domain.strategies(store, sid, goal, [ability])[code]
            if current["revision"] != command["revision"] or "recall" not in current["allowed_actions"]:
                raise ToolError("E_CONFLICT", "请重新打开当前学习步骤")
        answer = command.get("answer", "").strip()
        diagnosis = None
        source = "local"
        if answer:
            schema = input_schema({
                "category": {"enum": ["ready", *REMEDIES]},
                "quote": {"type": "string", "maxLength": 100},
            }, ["category", "quote"], allow_extensions=False)
            try:
                value, _ = self._model("guided_recall",
                                    "仅判断回忆缺漏。quote 只能逐字引用学生的一段话。禁止输出答案、解题步骤和命令。",
                                    {"objective": current["objective"], "lesson_reference": reference, "prerequisites": current["prerequisite_ids"], "node_strategy": strategy, "student_recall": answer}, schema, 180)
                source = "model"
                if value["category"] != "ready":
                    quote = value["quote"].strip()
                    diagnosis = {"category": value["category"], "quote": quote if quote in answer else ""}
            except ToolError as error:
                if error.code not in ("E_MODEL_OUTPUT", "E_MODEL_CONFIG", "E_MODEL_TIMEOUT", "E_MODEL_BUDGET",
                                       "E_BUDGET", "E_MODEL_UPSTREAM", "E_MODEL_RATE", "E_MODEL_QUOTA", "E_MODEL_AUTH", "E_MODEL_BUSY"):
                    raise
        return lambda store: get_lesson(store, args, diagnosis=diagnosis, guidance_source=source)

    @staticmethod
    def _cached(store, route, key, digest):
        studio.guard(store, route)
        cached = records.receipt(store.main, key, digest)
        if cached is not None:
            code, result = cached
            if route.startswith('exam/') and code == 200 and result.get('paper'):
                result = studio.exam(store, 'exam/state', {'paper_id': result['paper']['id']})
            return code, public_result(route, result) if code == 200 else result

    def _commit(self, route, key, digest, finalize, authorize=None):
        with self.store() as store, (authorize(write=True) if authorize else nullcontext()), \
                transaction(store.main, immediate=True):
            cached = self._cached(store, route, key, digest)
            if cached is not None:
                return cached
            result = public_result(route, finalize(store))
            records.save_receipt(store.main, key, digest, (200, result))
            return 200, result

    def _mutate(self, store, route, args):
        if route in studio.ROUTES:
            return studio.execute(store, route, args)
        if route in library.ROUTES:
            return library.execute(store, route, args)
        if route in ongoing.ROUTES:
            return ongoing.execute(store, route, args)
        if route in course.ROUTES:
            value = course.execute_local(store, route, args)
            if route == "model/status":
                value.update(call_limit=self.call_limit, token_limit=self.token_limit,
                             model_configured=self.provider is not None)
            return value
        if route == "plans/publish":
            plan, bound_goal = records.read_draft(store.main, args["draft_id"])
            planning.require_visible_course(store, plan["session_id"])
            if plan.get("kind") == "replan":
                raise ToolError("E_CONFLICT", "请通过调节草案确认入口应用")
            if plan.pop("_exercise_pending", False):
                raise ToolError("E_CONFLICT", "首练待核验，请先生成合格的首练")
            if store.goal_get(plan["session_id"]) != bound_goal:
                raise ToolError("E_CONFLICT", "目标有变化，请重新生成草案")
            basis = plan.pop("_context_basis", None)
            if basis is not None and planning.plan_basis(store, plan["session_id"], bound_goal,
                    basis.get("material_ids"), basis.get("material_refs")) != basis:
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
        result = _SERVICES[route][1](store, args)
        if route == "learning/lesson" and result.get("activity", {}).get("kind") == "independent_test":
            assessment = studio.exam(store, "exam/state", {field: args[field] for field in ("session_id", "node_code")})
            result["activity"]["assessment_tracks"] = assessment["node_tracks"]
        return result

    def _model(self, task, instructions, context, schema, output_tokens):
        return gateway.generate(self.store, self.provider, task, instructions, context, schema, output_tokens,
                                call_limit=self.call_limit, token_limit=self.token_limit, prices=self.prices)

    def generate(self, args):
        return planning.generate(self, args)

    def generate_checked_exercises(self, task, instructions, context, schema, output_tokens, exercise_items):
        usages = []
        for attempt in range(2):
            try:
                value, usage = self._model(task, instructions, context, schema, output_tokens)
                usages.append(usage)
                prompts.prepare_exercises(exercise_items(value))
            except ToolError as error:
                if error.code not in {"E_MODEL_OUTPUT", "E_SCHEMA"}:
                    raise
                if attempt:
                    raise ToolError("E_MODEL_OUTPUT", "练习生成没有通过核对，请重试生成。") from None
                instructions = prompts.retry_exercise(instructions)
            else:
                return value, {**usage, "generation_attempts": attempt + 1,
                               "returned_run_ids": [item["run_id"] for item in usages if "run_id" in item]}

    def check_alignment(self, context, exercises):
        context = {key: context[key] for key in ("node", "practice", "lesson", "node_strategy", "domain_strategy",
                   "learner_goal", "first_exercise", "practice_role") if key in context}
        goal = context.get("learner_goal", "")
        if context.get("first_exercise") and _frictionless_bank(goal) and re.search(
            r"(?:水平|平坦|平直)路(?:面|段)|平路|(?:flat|level|horizontal) (?:road|surface|turn)", goal, re.I
        ) and re.search(r"首练|一道|简答|练习|first exercise|short.answer", goal, re.I):
            for item in exercises:
                reference = item["reference"]
                if (not _frictionless_bank(item["prompt"])
                        or not re.search(r"支持力|法向力|normal (?:force|reaction)", reference, re.I)
                        or not re.search(r"水平[^，。]{0,10}分量|向圆心的分量|(?:horizontal|inward|radial) component",
                                         reference, re.I)):
                    raise ToolError("E_EXERCISE_ALIGNMENT", "首练需考查无摩擦倾斜弯道上支持力的水平分量")
        context["exercises"] = [{"prompt": item["prompt"], "reference": item["reference"],
                                 "answer_key": prompts.exercise_verification(item),
                                 "criteria": item["criteria"]} for item in exercises]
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
            path, goal = store.path_active(sid), store.goal_get(sid)
            ability = next((n for n in path["spec"]["nodes"] if n["code"] == task["node_code"]), None) if path else None
            strategy = domain.strategies(store, sid, goal, [ability])[ability["code"]] if goal and ability else {}
        context = {"prompt": task["prompt"][:8000], "reference": (task.get("ref_answer") or "")[:8000],
                   "answer": answer[:8000], "node_strategy": strategy, "supporting_evidence": [*evidence, extra] if extra else evidence}
        if task.get("practice_role") == "transfer":
            context["transfer_rubric"] = json.loads(task["problem_context"] or "{}")
            context["answer_key"] = json.loads(task["verification"]) if task["verification"] else None
        criteria = json.loads(task["problem_context"] or "{}").get("grading_criteria", [])
        frozen = [{"id": f"c{index}", **criterion} for index, criterion in enumerate(criteria, 1)]
        instructions = prompts.EVALUATE
        if frozen:
            context["frozen_criteria"] = frozen
            instructions += "\n" + prompts.FROZEN_EVALUATION
        result, usage = self._model("answer_review", instructions, context, prompts.EVALUATION_SCHEMA, 1150 if frozen else 900)
        result = _constrain_grade(result, context["answer"], context["supporting_evidence"], frozen)
        reasoning = [{key: check[key] for key in ("id", "criterion", "evidence")} for check in result["checks"]
                     if check.get("kind") == "reasoning" and check["status"] in {"correct", "partial"}]
        if reasoning:
            checked, _ = self._model("reasoning_check", prompts.REASONING_CHECK,
                                     {**{key: context[key] for key in ("prompt", "reference")}, "checks": reasoning},
                                     prompts.REASONING_SCHEMA, 400)
            accepted = set(checked["supported"])
            if any(item["id"] not in accepted for item in reasoning):
                positive = {item["id"] for item in reasoning}
                for item in result["checks"]:
                    if item["id"] in positive - accepted:
                        item.update(status="missing", passed=False, feedback="这段引文没有充分支持该推理判据，请补充具体过程。")
                remaining = {item["status"] for item in result["checks"] if item["required"]}
                result["verdict"] = "partial" if remaining & {"correct", "partial"} else "undecidable"
                result["reason"] = "请按逐项反馈补足推理依据。"
        if task.get("practice_role") == "transfer" and result["verdict"] == "ok" and not any(has_observation(item) for item in (answer, *context["supporting_evidence"])):
            # The model must not certify transfer solely from a final value.
            result["verdict"] = "undecidable"
            result["checks"] = []
            result["reason"] = "仅提供最终结果，无法核对迁移题要求的操作过程。请补交实际步骤。"

        def finalize(store):
            _, current_revision, _ = _pending_answer(store, sid, tid, attempt_id)
            if revision != current_revision:
                raise ToolError("E_CONFLICT", "作答复核状态有变化，请刷新后再操作")
            feedback = record_feedback(store, {"session_id": sid, "task_id": tid, **result}, supporting_evidence=extra)
            return {**feedback, "usage": usage,
                    "review_status": "needs_evidence" if feedback["judge"] == "undecidable" else "completed"}

        return finalize


_VALUE_ONLY = re.compile(r"[+-]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[eE][+-]?\d+)?\s*[a-zA-ZµμΩ°℃℉元%²³/·^0-9-]*[。.]?")


def _frictionless_bank(text):
    return bool(re.search(r"无摩擦|不计摩擦|忽略摩擦|frictionless|no friction|negligible friction", text, re.I)
                and re.search(r"倾斜弯道|斜弯道|倾斜路面|倾斜的弯道|banked (?:curve|turn|road|track)", text, re.I))


_RESULT_PREFIX = re.compile(r"^(?:(?:答|结果|答案|电流(?:大小)?|结论|因此|所以)\s*(?:是|为|等于|[:：])?\s*|"
                            r"(?:the\s+)?(?:result|answer|current|force|conclusion)\s*(?:is|equals|[:=])?\s*|[a-z]\s*=\s*)",
                            re.IGNORECASE)


def _constrain_grade(result, answer, supporting_evidence, frozen=()):
    submitted = [answer, *supporting_evidence]
    checks = []
    unsupported = False
    model_checks = result["checks"]
    if frozen:
        model_checks = []
        for criterion in frozen:
            matched = [item for item in result["checks"] if item["criterion"] == criterion["id"]]
            item = matched[0] if len(matched) == 1 else {
                "status": "missing", "evidence": "", "feedback": "这项必做要求还需要复核。"}
            unsupported = unsupported or len(matched) != 1
            model_checks.append({**item, "criterion": criterion["text"], "required": True, "kind": criterion["kind"]})
    for index, check in enumerate(model_checks, 1):
        status = check["status"]
        evidence = check["evidence"].strip()
        matched = evidence and any(evidence in text for text in submitted)
        conclusion = _RESULT_PREFIX.sub("", evidence, count=1)
        needs_reasoning = check.get("kind") == "reasoning" and _VALUE_ONLY.fullmatch(conclusion)
        if status in {"correct", "partial"} and (not matched or needs_reasoning):
            status = "missing"
            unsupported = unsupported or check["required"]
            check = {**check, "feedback": ("这项需要公式、步骤或解释。现有引用只有结果。"
                                         if needs_reasoning else "模型引用未能在作答中核对，请补充或重新复核此项。")}
        if not matched or needs_reasoning:
            check = {**check, "evidence": ""}
        checks.append({**check, "status": status, "id": f"c{index}", "passed": status == "correct"})
    required = [check["status"] for check in checks if check["required"]]
    if result["verdict"] == "undecidable" or not required:
        verdict = "undecidable"
    elif all(status == "correct" for status in required):
        verdict = "undecidable" if frozen and result["verdict"] != "ok" else "ok"
        unsupported = unsupported or verdict == "undecidable"
    elif any(status in {"correct", "partial"} for status in required):
        verdict = "partial"
    elif "incorrect" in required:
        verdict = "fail"
    else:
        verdict = "undecidable"
    disagreement = bool(frozen and result["verdict"] != verdict)
    reason = "部分批改依据未能在作答中核对。可查看逐项反馈并重新复核。" if unsupported or disagreement else result["reason"]
    return {**result, "verdict": verdict, "reason": reason, "checks": checks}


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
            break
        excerpt = item[:limit]
        evidence.append(excerpt)
        remaining -= len(excerpt)
    return row["answer"], revisions[0][0] if revisions else None, evidence


def error_response(error):
    code = (error.code if isinstance(error, ToolError) else "E_SCHEMA")
    status = {"E_NOTFOUND": 404, "E_CONFLICT": 409, "E_RECALL_UNAVAILABLE": 409, "E_MODEL_BUSY": 409, "E_EXERCISE_ALIGNMENT": 422, "E_EXERCISE_DURATION": 422, "E_LEGACY_RECEIPT": 409, "E_MODEL_RATE": 429, "E_MODEL_BUDGET": 429,
              "E_MODEL_TIMEOUT": 504, "E_MODEL_CONFIG": 503, "E_MODEL_AUTH": 503, "E_MODEL_QUOTA": 503,
              "E_MODEL_OUTPUT": 502, "E_MODEL_UPSTREAM": 502}.get(code, 400)
    return status, {"ok": False, "code": code, "message": error.message if isinstance(error, ToolError) else str(error),
                    **({"status": "processing", "retry_after_s": 2} if code == "E_MODEL_BUSY" else {})}
