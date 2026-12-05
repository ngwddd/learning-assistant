"""Shared task eligibility, submission and evaluator feedback."""

from learning_core.coach import Coach, hint_ladder_issue
from domain_constants import TASK_KINDS
from learning_core.lessons import lesson_inventory
from teaching_policy import lesson_prerequisites, validate_taught_content
from assessment_policy import check_assessment_tags
from errors import ToolError
from .requirements import need, need_session, require_current_plan


def require_current_task_plan(st, task_id):
    task = st.get_task(task_id)
    if task and task["state"] == "pending":
        sid = task["session_id"]
        active = st.path_active(sid)
        if active:
            spec = active["spec"]
            require_current_plan(st, sid, spec)
            scope = Coach(st).practice_scope(sid, spec)
            if scope:
                eligible = scope["review_nodes"] if task["kind"] == "review" else scope["ready_nodes"]
                transfer_ready = (task["kind"] == "review" and task["practice_role"] == "transfer"
                                  and task["node_code"] in scope.get("optional_transfer_nodes", ()) and not st.is_paused(sid))
                if task["node_code"] not in eligible and not transfer_ready:
                    raise ToolError("E_CONFLICT", "这道题的前置能力或阶段尚未就绪，请先继续今日学习")


def check_task_session(st, tid, sid):
    task = st.get_task(tid)
    if not task or task["session_id"] != sid:
        raise ToolError("E_NOTFOUND", "该学习会话没有这道题")


def log_attempt(st, args):
    task_id = need(args, "task_id")
    require_current_task_plan(st, task_id)
    try:
        res = st.attempt_log(task_id, int(args.get("hint_level", 0) or 0),
                             int(args.get("elapsed_s", 0) or 0),
                             need(args, "result"), args.get("note", ""),
                             judged_by=args.get("judged_by", ""), answer=args.get("answer", ""),
                             judge_reason=args.get("judge_reason", ""))
    except LookupError as exc:
        raise ToolError("E_NOTFOUND", str(exc)) from exc
    except ValueError as exc:
        raise ToolError("E_SCHEMA", str(exc))
    res["ok"] = True
    return res


def start_day(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    active = st.path_active(sid)
    if active:
        require_current_plan(st, sid, active["spec"])
    return Coach(st).daily_study(sid, args.get("minutes"), extension_minutes=args.get("extension_minutes"),
                                 lesson_only=args.get("lesson_only", False))


def submit_attempt(st, args):
    task_id = need(args, "task_id")
    require_current_task_plan(st, task_id)
    coach = Coach(st)
    try:
        res = coach.finish(task_id, args.get("result", "undecidable"),
                           int(args.get("elapsed_s", 0) or 0), args.get("note", ""),
                           answer=args.get("answer", ""),
                           judged_by=args.get("judged_by", "coach" if args.get("judge_reason", "").strip() else ""),
                           judge_reason=args.get("judge_reason", ""))
    except LookupError as exc:
        raise ToolError("E_NOTFOUND", str(exc))
    except ValueError as exc:
        raise ToolError("E_SCHEMA", str(exc))
    task = st.get_task(task_id)
    sid, code = task["session_id"], task["node_code"]
    res["node_passed"] = code in coach.passed_nodes(sid)
    active = st.path_active(sid)
    if active and active["spec"].get("launch"):
        res["mastery"] = coach.mastery(sid, active["spec"]).get(code)
    if res["verdict"] == "本题过了" and not res["node_passed"]:
        res["next"] = "本题达标。继续做同一能力点的另一道题，确认是否达到本阶段的练习要求。"
    if args.get("wrap_up"):
        res["wrap_up"] = coach.wrap_up(sid)
    res["ok"] = True
    return res


def record_feedback(st, args, *, supporting_evidence=None):
    tid = need(args, "task_id")
    check_task_session(st, tid, need(args, "session_id"))
    try:
        res = st.judge_answer(tid, need(args, "verdict"),
                              args.get("reason", ""), args.get("checks") or [],
                              supporting_evidence=supporting_evidence)
    except KeyError as exc:
        raise ToolError("E_NOTFOUND", str(exc).strip("'\""))
    except ValueError as exc:
        raise ToolError("E_CONFLICT", str(exc))
    return {"ok": True, **res}


def add_task(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    node_code = need(args, "node_code")
    active = st.path_active(sid)
    spec = (active or {}).get("spec", {})
    require_current_plan(st, sid, spec)
    scope = Coach(st).practice_scope(sid, spec)
    if scope:
        allowed = scope["review_nodes"] if args.get("kind") == "review" else scope["ready_nodes"]
        transfer_ready = (args.get("kind") == "review" and args.get("practice_role") == "transfer"
                          and node_code in scope.get("optional_transfer_nodes", ()))
        if node_code not in allowed and not transfer_ready:
            raise ToolError("E_CONFLICT", "当前可练的能力点：%s，请先读 learning_state" % allowed)
    profile = spec.get("launch", {}).get("assessment_profile")
    prompt = need(args, "prompt")
    check_assessment_tags(profile, args.get("assessment"), prompt)
    if scope:
        lessons, _ = lesson_inventory(st, active)
        validate_taught_content("练习 " + node_code, prompt + "\n" + args.get("ref_answer", ""), args.get("terms", []),
                               lesson_prerequisites(spec["nodes"], node_code), lessons,
                               {node["code"]: node["name"] for node in spec["nodes"]})
    hint_warning = hint_ladder_issue(args.get("hints") or [])
    task_kind = args.get("task_kind") or "solve"
    if task_kind not in TASK_KINDS:
        raise ToolError("E_SCHEMA", "task_kind 只认 %s" % "/".join(TASK_KINDS))
    samples = args.get("samples", 1)
    try:
        res = st.task_add(sid, node_code, need(args, "prompt"),
                          args.get("kind", "new"), args.get("ref_answer", ""),
                          args.get("due_at", ""), hints=args.get("hints") or [],
                          task_kind=task_kind, samples=samples,
                          est_minutes=float(args.get("est_minutes") or 0), assessment=args.get("assessment"),
                          verification=args.get("verification"), practice_role=args.get("practice_role", "practice"),
                          problem_family=args.get("problem_family"), transfer_context=args.get("transfer_context"),
                          transfer_criterion=args.get("transfer_criterion"), criteria=args.get("criteria"))
    except ValueError as exc:
        raise ToolError("E_CONFLICT", str(exc))
    out = {"ok": True, **res}
    if hint_warning:
        out["hint_warning"] = hint_warning
    return out



def next_hint(st, args):
    task_id = need(args, "task_id")
    try:
        res = Coach(st).hint(task_id)
    except LookupError as exc:
        raise ToolError("E_NOTFOUND", str(exc))
    res["ok"] = True
    return res



def week_report(st, args):
    sid = need(args, "session_id")
    need_session(st, sid)
    res = Coach(st).weekly(sid)
    return {"ok": True, **res}
