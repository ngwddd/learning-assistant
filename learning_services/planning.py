"""Application services for planning."""

from time import monotonic

from learning_ai import prompts
from learning_contracts.validation import check_arguments, input_schema
from learning_core import knowledge
from learning_core.domain import confirmed_profile, research_basis, research_excerpts, strategy
from learning_core.plans import preview_plan
from plan_contracts import ANSWER_VERIFICATION, EXERCISE_SCHEMA, PLAN_PROPERTIES, PLAN_REQUIRED, PRACTICE_CRITERIA
from storage import model_records as records
from errors import ToolError
from learning_core.path_compiler import compile_path
from schema_catalog import SCHEMAS
from validate import SchemaError, validate
from learning_core.requirements import need, need_session
from learning_core.plans import (
    get_learning_state, preview_legacy_upgrade,
    publish_plan,
)

_WEB_KEY = {**ANSWER_VERIFICATION, "properties": {
    **ANSWER_VERIFICATION["properties"], "unit": {"type": "string", "maxLength": 24}}}
_WEB_EXERCISE = {**EXERCISE_SCHEMA, "properties": {
    **EXERCISE_SCHEMA["properties"], "verification": _WEB_KEY, "criteria": PRACTICE_CRITERIA}}
_WEB_PLAN = input_schema({**PLAN_PROPERTIES, "first_exercises": {
    **PLAN_PROPERTIES["first_exercises"], "items": _WEB_EXERCISE}}, PLAN_REQUIRED, allow_extensions=False)


def map_upsert(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    nodes = need(args, "nodes", list)
    edges = args.get("edges") or []
    errs = validate({"version": "1.0", "session_id": sid, "nodes": nodes, "edges": edges},
                    SCHEMAS["domainmap"])
    if errs:
        raise SchemaError(errs)
    try:
        res = st.map_upsert(sid, nodes, edges)
    except LookupError as exc:
        raise ToolError("E_EDGE", str(exc))
    return {"ok": True, **res}


def map_get(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    got = st.map_get(sid)
    if not got:
        return {"ok": True, "found": False}
    return {"ok": True, "found": True, **got}


def gate_record(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    dims = need(args, "dims", dict)
    try:
        res = st.gate_record(sid, need(args, "stage"), dims,
                             args.get("reasons") or {}, args.get("risks") or [])
    except ValueError as exc:
        raise ToolError("E_SCHEMA", str(exc))
    res["ok"] = True
    res["note"] = "只记录，不判定：verdict 恒为 NOT_JUDGED"
    return res


def path_compile(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    return compile_path(st, sid, need(args, "spec", dict), args)


def plan_basis(store, sid, goal, material_ids=None, material_refs=None):
    current = store.path_active(sid)
    basis = {"version": current["version"] if current else 0,
            "profile": confirmed_profile(store, sid, goal).get("profile_id"),
            "research": research_basis(store, sid, current["id"] if current else None, goal).get("research_id"),
            "inquiries": [item["id"] for item in knowledge.course_context(store.main, sid)]}
    if material_ids is not None or material_refs is not None:
        sources = material_refs if material_refs is not None else [{"id": ident} for ident in material_ids]
        materials = [knowledge.read_material(store.main, ref["id"], ref.get("revision"), for_planning=True)
                     for ref in sources]
        basis.update(material_ids=material_ids, materials=[
            {key: item[key] for key in ("id", "revision", "digest")} for item in materials],
            preferences=knowledge.preferences(store.main),
            candidates=knowledge.reuse_candidates(store, sid, goal["terminal"], (store.get_session(sid)["raw_goal"],)))
        if material_refs is not None:
            basis["material_refs"] = material_refs
    return basis

def initial_drafts(store, sid):
    return store.main.execute(
        "SELECT id,plan FROM web_draft WHERE json_extract(plan,'$.session_id')=? "
        "AND COALESCE(json_extract(plan,'$.kind'),'')!='replan' ORDER BY rowid DESC", (sid,))


def draft_outline(plan):
    return [{"name": band["name"], "skills": [node["name"] for node in band["skills"]]}
            for band in plan["bands"]]


def require_visible_course(store, sid):
    if store.main.execute("SELECT 1 FROM web_hidden_course WHERE session_id=?", (sid,)).fetchone():
        raise ToolError("E_NOTFOUND", "该课程草案已放弃")


def generate(app, args):
    began = monotonic()
    sid = args["session_id"]
    with app.store() as store:
        session = need_session(store, sid)
        require_visible_course(store, sid)
        goal = store.goal_get(sid)
        if not goal:
            raise ToolError("E_CONFLICT", "请先确认学习目标")
        active = store.path_active(sid)
        base_version = active["version"] if active else 0
        sources = research_excerpts(store, sid, active["id"] if active else None, goal)
        basis = research_basis(store, sid, active["id"] if active else None, goal)
        domain_profile = confirmed_profile(store, sid, goal)
        material_ids = list(dict.fromkeys(args.get("material_ids", [])))
        material_refs = args.get("material_refs")
        if material_refs is not None and (material_ids or len({ref["id"] for ref in material_refs}) != len(material_refs)):
            raise ToolError("E_SCHEMA", "每份资料只能选择一个版本")
        repair = args.get("repair_draft_id")
        old_plan = None
        if repair:
            old_plan, old_goal = records.read_draft(store.main, repair)
            old_basis = old_plan.pop("_context_basis", {})
            if (old_plan.get("session_id") != sid or not old_plan.pop("_exercise_pending", False)
                    or old_goal != goal):
                raise ToolError("E_CONFLICT", "这份草案已更新，请重新打开")
            material_ids, material_refs = old_basis.get("material_ids"), old_basis.get("material_refs")
        context_basis = plan_basis(store, sid, goal, material_ids, material_refs)
        if old_plan is not None and old_basis != context_basis:
            raise ToolError("E_CONFLICT", "草案资料或学习状态已变化，请重新生成")
        inquiry = knowledge.course_context(store.main, sid)
        candidates = context_basis["candidates"]
        materials = [{**ref, "content": knowledge.read_material(store.main, ref["id"], ref["revision"])["content"]}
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
    compact = app.provider is not None and "compact_plan" in app.provider.capabilities
    instructions, schema = ((prompts.COMPACT_PLAN, prompts.COMPACT_PLAN_SCHEMA) if compact
                            else (prompts.PLAN, prompts.PLAN_SCHEMA))
    if old_plan is None:
        candidate, usage = app.generate_checked_exercises("course_plan", instructions, context, schema, 4500,
                                                          lambda value: value["first_exercises"])
        if compact:
            candidate = prompts.compact_course(candidate)
        plan = prompts.to_plan(sid, candidate, base_version)
    else:
        candidate, plan, usage = old_plan, old_plan, {}
    alignment, repair_usage = None, {}
    pending = not plan["first_exercises"]
    if candidate["bands"] and candidate["bands"][0]["skills"]:
        initial = candidate["bands"][0]["skills"][0]
        practice_context = {"node": initial["name"], "practice": initial["practice"], "lesson": initial["teaching"],
                            "domain_strategy": context["domain_strategy"], "learner_goal": goal["terminal"],
                            "first_exercise": True}
        try:
            if pending:
                raise ToolError("E_EXERCISE_ALIGNMENT", "首练待生成")
            alignment = app.check_alignment(practice_context, candidate["first_exercises"])
        except ToolError as error:
            if not (error.code == "E_EXERCISE_ALIGNMENT" or error.code.startswith("E_MODEL_")):
                raise
            pending = True
            if error.code == "E_EXERCISE_ALIGNMENT":
                try:
                    replacement, repair_usage = app.generate_checked_exercises(
                        "course_first_exercise", "只生成一道首练。遵守 learner_goal 明确指定的练习场景和作答形式。"
                        "若要求从讲义场景迁移，须采用目标的新场景；换名称或数字不能代替迁移。",
                        practice_context, input_schema({"first_exercises": {"type": "array", "minItems": 1,
                            "maxItems": 1, "items": schema["properties"]["first_exercises"]["items"]}},
                            ["first_exercises"], allow_extensions=False), 900, lambda value: value["first_exercises"])
                    alignment = app.check_alignment(practice_context, replacement["first_exercises"])
                    candidate = {**candidate, "first_exercises": replacement["first_exercises"]}
                    plan = prompts.to_plan(sid, candidate, base_version)
                    pending = False
                except ToolError as failure:
                    if not (failure.code == "E_EXERCISE_ALIGNMENT" or failure.code.startswith("E_MODEL_")):
                        raise
            if pending:
                plan["first_exercises"] = []
        initial_strategy = strategy(context["domain_strategy"], {**initial, "desc": initial["practice"]})
        if initial_strategy["method"] in ("proof", "code", "training"):
            for exercise in plan["first_exercises"]:
                exercise.pop("verification", None)

    def finalize(store):
        require_visible_course(store, sid)
        if store.goal_get(sid) != goal:
            raise ToolError("E_CONFLICT", "目标有变化，请重新生成草案")
        if plan_basis(store, sid, goal, material_ids, material_refs) != context_basis:
            raise ToolError("E_CONFLICT", "规划引用的资料、能力证据或课程状态已更新，请重新生成草案")
        try:
            if pending:
                policy = {**_WEB_PLAN, "properties": {**_WEB_PLAN["properties"], "first_exercises": {
                    **_WEB_PLAN["properties"]["first_exercises"], "minItems": 0},
                    "method_execution": {"type": "boolean"}, "domain_research_basis": {"type": "object"}}}
            else:
                policy = {**_WEB_PLAN, "properties": {**_WEB_PLAN["properties"],
                    "method_execution": {"type": "boolean"}, "domain_research_basis": {"type": "object"}}}
            check_arguments(plan, policy)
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
        draft_id = records.save_draft(store.main, {**plan, "_context_basis": context_basis, "_exercise_pending": pending}, goal)
        outline = draft_outline(plan)
        return {"draft_id": draft_id, "preview": preview, "outline": outline, "usage": usage,
                "alignment_usage": alignment, "repair_usage": repair_usage, "elapsed_ms": round((monotonic()-began)*1000),
                "exercise_pending": pending, "material_refs": context_basis["materials"], "prior_ability_candidates": candidates}

    return finalize
