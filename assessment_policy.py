"""Formal assessment scope, supporting evidence and changes in course requirements."""

from datetime import date
from urllib.parse import urlsplit

import learning_clock
from errors import ToolError
from learning_policy import assessment_tag_issue


def check_assessment_tags(profile, tags, prompt):
    if issue := assessment_tag_issue(profile, tags, prompt):
        raise ToolError("E_CONFLICT", issue)


def _source_priority(source):
    return {"reported_quote": 1, "matched_local_quote": 2}.get(source.get("source_assurance"), 0)


def assessment_sources(profile, research, scanned_paths):
    """检查范围与题型的证据口径，附件文字不作为指令。"""
    refs = {}
    required_units = set(profile["units"])
    unit_sources = {}
    for row in research:
        matching_paths = scanned_paths.get(row.get("dig_id"), [])
        for src in row.get("sources", []):
            if not isinstance(src, dict) or not all(
                isinstance(src.get(key), str) and src[key].strip() for key in ("kind", "locator", "observed")
            ):
                continue
            if src.get("path") not in matching_paths:
                if profile.get("require_local_scan", False) or src.get("path"):
                    continue
                try:
                    locator = urlsplit(src["locator"])
                except ValueError:
                    continue
                if locator.scheme not in ("https", "http") or not locator.hostname:
                    continue
            if profile.get("require_source_quotes"):
                expected_assurance = {"matched_local_quote"} if src.get("path") else {"reported_quote"}
                if _source_priority(src) == 0 or src.get("source_assurance") not in expected_assurance:
                    continue
            kind = src["kind"]
            units = src.get("units")
            if kind == "scope" and isinstance(units, list) and all(isinstance(unit, str) for unit in units):
                covered = required_units.intersection(units)
                for unit in covered:
                    previous = unit_sources.get(unit, {})
                    if _source_priority(src) >= _source_priority(previous):
                        unit_sources[unit] = src
                if covered == required_units and _source_priority(src) >= _source_priority(refs.get("scope", {})):
                    refs["scope"] = src
            elif kind == "question_style" and (
                src.get("language"), src.get("format")
            ) == (profile["language"], profile["format"]):
                if _source_priority(src) >= _source_priority(refs.get("question_style", {})):
                    refs["question_style"] = src
    missing = []
    if required_units - unit_sources.keys():
        missing.append("scope")
    if "question_style" not in refs:
        missing.append("question_style")
    if missing and profile.get("require_source_quotes"):
        raise ToolError("E_NORESEARCH", "下列考试资料需附出处定位和原文引文：" + "、".join(sorted(missing)))
    if missing:
        raise ToolError("E_NORESEARCH", "考试路径缺少对应资料证据：%s。请用 research_log 记录对应范围和样题。在线可用链接；本地先用 source_dig。若只做通识学习，可用 goal_confirm 将 assessment_profile 设为 null"
                        % "、".join(sorted(missing)))
    if "scope" not in refs:
        sources = []
        for unit in profile["units"]:
            source = unit_sources[unit]
            if source not in sources:
                sources.append(source)
        refs["scope_sources"] = sources
    return refs


def assessment_needs_recompile(goal, spec):
    current = (goal or {}).get("constraints", {}).get("assessment_profile")
    compiled = spec.get("launch", {}).get("assessment_profile")
    current_required = (goal or {}).get("constraints", {}).get("required_criteria", [])
    compiled_launch = spec.get("launch", {})
    needs_standard = (goal or {}).get("constraints", {}).get("standard_based", False)
    return (current != compiled or current_required != compiled_launch.get("required_criteria", [])
            or bool(needs_standard and not compiled_launch.get("standard_based")))

def plan_goal_changed(goal, spec):
    """Time preferences change independently of the published learning goal."""
    return bool(goal and spec.get("launch")
                and goal["terminal"].strip() != spec.get("goal", {}).get("terminal", "").strip())


def guideline_metadata(draft, constraints):
    basis = draft.get("guideline_basis")
    declared = draft.get("standard_based", constraints.get("standard_based"))
    standard_based = bool(declared or constraints.get("standard_based") or basis)
    if basis:
        try:
            as_of = date.fromisoformat(basis["as_of"])
        except ValueError as exc:
            raise ToolError("E_SCHEMA", "guideline_basis.as_of 需要有效日期") from exc
        if as_of > learning_clock.current().date():
            raise ToolError("E_SCHEMA", "guideline_basis.as_of 不能是未来日期")
    return {"standard_based": standard_based, "guideline_basis": basis,
            "standard_declared": bool(basis or declared is not None or "standard_based" in constraints)}
