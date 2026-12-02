"""Workspace-local references connecting inquiry, courses and memory."""

import re
import unicodedata

from learning_core.coach import Coach
from storage.knowledge import (
    archive_material, course_context, detail, get, library, list_notes, material_versions,
    memory_basis, pinned_materials, planning_inputs, preferences, read_material, record,
    save_material, set_preferences,
)
from learning_contracts.vocabulary import RELATIONS
from errors import ToolError
from storage import knowledge as records
from storage.common import _load, content_digest
from .goals import open_goal
from .requirements import need_session, require_current_plan
from .retention import course_recall, record_contact, record_source_contact
from . import domain




def open_note(db, ident):
    result = detail(db, ident)
    basis = result["note"]["memory_basis"]
    if basis:
        record_contact(db, basis["memory_id"], basis["revision"], "knowledge")
    record_source_contact(db, "knowledge", knowledge_id=ident)
    return result


def open_material(db, ident, revision=None):
    entry = read_material(db, ident, revision)
    record_source_contact(db, "material", material_id=ident, material_revision=entry["revision"])
    return entry


def to_course(store, args):
    note = get(store.main, args["id"])
    sid = args.get("session_id")
    if sid:
        if not store.get_session(sid):
            raise ToolError("E_NOTFOUND", "该学习会话不存在")
        opened = {"session_id": sid}
    else:
        from problem_identity import topic_label
        raw_goal = args.get("goal", note["question"])
        opened = open_goal(store, {"raw_goal": raw_goal, "title": topic_label(raw_goal)})
        sid = opened["session_id"]
    records.link_course(store.main, note["id"], sid)
    return opened


def profile(store, limit, before=None):
    coach = Coach(store)
    db = store.main
    rows = records.profile_courses(db, limit, before)
    result = []
    for row in rows[:limit]:
        sid = row["id"]
        path, goal = store.path_active(sid), store.goal_get(sid)
        if not goal:
            continue
        confirmed = domain.confirmed_profile(store, sid, goal)
        strategies = domain.strategies(store, sid, goal, path["spec"]["nodes"])
        competency = coach.mastery(sid, path["spec"])
        nodes = [{ "code": node["code"], "title": node["name"], "domains": strategies[node["code"]]["domains"],
                   "status": competency.get(node["code"], {}).get("status", "unassessed"),
                   "assurance": competency.get(node["code"], {}).get("assurance", []),
                   "independent_tasks": competency.get(node["code"], {}).get("independent_tasks", 0),
                   "professional_evidence": competency.get(node["code"], {}).get("professional_evidence")}
                 for node in path["spec"]["nodes"]]
        recalls = course_recall(store, path)
        for item in nodes:
            evidence = competency.get(item["code"], {})
            recall = recalls.get(item["code"])
            memory = {"verified": True, "counterevidence": False}.get((recall or {}).get("state"))
            item["evidence_vector"] = {**dict.fromkeys("RUITD"), **evidence.get("evidence_vector", {}), "R": memory}
            item["evidence_details"] = {**evidence.get("evidence_details", {}), "R": recall}
            for key in ("current_mastery", "historical_mastery", "evidence_freshness", "revalidation_required"):
                item[key] = evidence.get(key)
            item["assistance_observed"] = evidence.get("assistance_observed", False)
            item["next_steps"] = evidence_next_steps(item["evidence_vector"], item["evidence_details"],
                                                    evidence.get("delay_due_at"))
        observations = records.observation_count(db, sid)
        result.append({"session_id": sid, "title": row["title"], "domains": confirmed["domains"],
                       "self_report": {"level": confirmed["level"], "subjects": confirmed.get("subjects", []),
                                       "source": "learner_statement" if confirmed.get("profile_id") else "goal_inference"},
                       "observations": observations, "nodes": nodes})
    return {"courses": result, "next": rows[limit-1]["id"] if len(rows) > limit else None}


NEXT_STEPS = {
    "R": ("recall", "闭卷回忆本课术语，先补尚未覆盖或答错的术语。"),
    "U": ("explain", "用自己的话解释原理、适用条件和反例，再核对依据。"),
    "I": ("independent", "选不同题型的未见题，在没有提示的情况下独立完成。"),
    "T": ("transfer", "在不同情境中应用同一方法，并说明哪些条件改变了。"),
    "D": ("delayed", "间隔一段时间后复测，记录最近一次复看或练习的时间。"),
}


def evidence_next_steps(vector, details, due_at):
    return [{"dimension": key, "action": action, "reason": reason,
             "available_at": due_at if key == "D" else None,
             "evidence_state": (details.get(key) or {}).get("state", "unmeasured")}
            for key, (action, reason) in NEXT_STEPS.items() if vector.get(key) is not True
            and (key != "R" or details.get("R"))]


def _terms(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    words = set(re.findall(r"[a-z][a-z0-9+]{2,}", text))
    words.difference_update({"the", "and", "for", "learn", "with", "using", "how", "practice", "from"})
    for segment in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(a+b for a,b in zip(segment, segment[1:]))
    words.difference_update({"学习", "掌握", "基础", "如何", "练习", "使用", "理解", "应用", "方法"})
    return words


def reuse_candidates(store, sid, goal, target_nodes=()):
    """Find prior assessed skills as hints for fresh assessment."""
    targets = [_terms(value) for value in (goal, *target_nodes)]
    ranked = []
    rows = records.prior_paths(store.main, sid)
    coach = Coach(store)
    for row in rows:
        spec = _load(row["spec"], {})
        matches = []
        for node in spec["nodes"]:
            terms = _terms(node["name"])
            shared = max((terms & target for target in targets), key=len, default=set())
            if shared and len(shared) / len(terms) >= 0.34:
                matches.append((len(shared), sorted(shared), node))
        if not matches:
            continue
        try:
            require_current_plan(store, row["session_id"], spec)
        except ToolError as error:
            if error.code != "E_CONFLICT":
                raise
            continue
        evidence = coach.mastery(row["session_id"], spec)
        evidence_fingerprints = {}
        for attempt in store.attempts(row["session_id"]):
            evidence_fingerprints.setdefault(attempt["node_code"], []).append(
                [attempt.get(key) for key in ("id", "result", "evidence", "judge", "hint_level")])
        for score, shared, node in matches:
            state = evidence.get(node["code"], {})
            level = state.get("status")
            if level not in ("independent", "delayed", "transfer") and not state.get("professional_evidence"):
                continue
            ranked.append((score, {"course_id": row["session_id"], "path_version": row["version"],
                                   "source_path": row["id"],
                                   "node_code": node["code"], "ability": node["name"][:120],
                                   "source_status": level, "matched_terms": shared[:8],
                                   "evidence_digest": content_digest([state, evidence_fingerprints.get(node["code"], [])]),
                                   "professional_evidence": bool(state.get("professional_evidence")),
                                   "assessment_required": True}))
    return [item for _, item in sorted(ranked, key=lambda pair: -pair[0])[:6]]


def diagnostic_history(store, sid):
    need_session(store, sid)
    return records.diagnostic_attempts(store.main, sid)
