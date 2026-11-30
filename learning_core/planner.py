"""Convert a model-authored course draft into the existing PathSpec."""

from hashlib import sha256
import json

from assessment_policy import assessment_sources, guideline_metadata
from briefing import unresolved_research_conflicts
from course_content import (
    check_required_coverage, compile_bands, compile_lessons, compile_starters,
    estimate_skill_minutes, validate_checkpoint_alignment,
)
from errors import ToolError
from teaching_policy import validate_term_pacing
from plan_contracts import PLAN_CONTRACT_VERSION
from study_schedule import course_timing, planned_minutes


def build_plan(sid, goal, draft, research, scanned_paths=None):
    """Compile model-authored teaching with optional learner time constraints."""
    weekly = goal["hours_week"]
    research_exception = (draft.get("skip_research") or "").strip()
    unresolved = unresolved_research_conflicts(research)
    if unresolved:
        raise ToolError("E_NORESEARCH", "先记录会影响路径的调研冲突如何处理：%s" % "；".join(unresolved[:3]))
    profile = goal["constraints"].get("assessment_profile")
    refs = assessment_sources(profile, research, scanned_paths or {}) if profile else None
    resources = draft.get("resources", [])
    lessons = compile_lessons(draft, resources)
    starters, first_work = compile_starters(draft, profile, lessons)
    draft = estimate_skill_minutes(draft, lessons, starters)
    nodes, bands, edges, _skill_minutes, assessment_minutes, unscheduled_checks = compile_bands(draft)
    validate_term_pacing(nodes, lessons)
    required = goal["constraints"].get("required_criteria", [])
    check_required_coverage(required, bands)
    validate_checkpoint_alignment(bands, lessons, {node["code"]: node["name"] for node in nodes})
    guidelines = guideline_metadata(draft, goal["constraints"])
    time_plan = course_timing(goal, draft, planned_minutes(bands), first_work)
    source_backed = bool(refs) or bool(resources and any(row["sources"] and row["findings"] for row in research))
    spec = {
        "version": "1.0", "session_id": sid,
        "goal": {"terminal": goal["terminal"], "deadline": goal.get("deadline") or "", "hours_week": weekly},
        "nodes": nodes, "edges": edges, "bands": bands, "resources": resources,
        "schedule": {key: time_plan[key] for key in ("weeks", "hours_week", "sessions_per_week", "session_minutes")},
        "out_of_scope": draft.get("out_of_scope", []),
        **{key: draft[key] for key in ("external_deps", "budget") if key in draft},
        "lessons": lessons,
        "launch": {"contract_version": PLAN_CONTRACT_VERSION,
                   "first_session_minutes": time_plan["first_session_minutes"],
                   "baseline_assumption": not str(goal["constraints"].get("baseline") or "").strip(),
                   "thin_evidence": not source_backed,
                   **({"research_exception": research_exception} if research_exception else {}),
                   "assessment_minutes": assessment_minutes, "unbudgeted_checkpoints": unscheduled_checks,
                   "teaching_mode": draft.get("teaching_mode", "guided"), "time_plan": time_plan,
                   "required_criteria": required, **guidelines},
    }
    if draft.get("domain_research_basis"):
        spec["launch"]["domain_research_basis"] = draft["domain_research_basis"]
    if draft.get("method_execution") and not profile:
        spec["launch"]["method_execution"] = True
    if refs:
        spec["launch"]["assessment_profile"] = profile
        spec["launch"]["assessment_sources"] = refs
    display_keys = ("warnings", "session_minutes_explicit", "first_session_minutes_explicit")
    display_timing = {key: time_plan.pop(key) for key in display_keys}
    digest = json.dumps([spec, starters, goal["constraints"]], ensure_ascii=False, sort_keys=True, allow_nan=False)
    spec["launch"]["digest"] = sha256(digest.encode("utf-8")).hexdigest()
    time_plan.update(display_timing)
    return spec, starters
