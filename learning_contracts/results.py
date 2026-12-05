"""Learner-facing HTTP projections. Select public fields at each nested boundary."""


def _pick(value, fields):
    return {name: value[name] for name in fields.split() if name in value}


def lesson(value):
    result = _pick(value, "node_code path_id code name minutes explanation terms resource_ids completed content_digest")
    for key in ("terms", "resource_ids"):
        if key in result:
            result[key] = _strings(result[key])
    if value.get("example"):
        result["example"] = _pick(value["example"], "prompt walkthrough")
    return result


def _path(value):
    result = _pick(value, "path_id version")
    spec = value.get("spec")
    if spec:
        goal = _pick(spec.get("goal", {}), "terminal deadline hours_week")
        result["spec"] = {"goal": goal, "edges": [edge for edge in spec["edges"] if isinstance(edge, list)
                                                 and len(edge) == 2 and len(_strings(edge)) == 2],
                          "nodes": [{**_pick(row, "code name desc hours band"), "requires": _strings(row.get("requires", []))}
                                    for row in spec["nodes"]],
                          "bands": [{**_pick(row, "code name hours"), "nodes": _strings(row.get("nodes", []))}
                                    for row in spec["bands"]],
                          "out_of_scope": _strings(spec.get("out_of_scope", []))}
    return result


def _day(value):
    return {**_pick(value, "ok minutes estimated_minutes remaining_daily_minutes remaining_weekly_minutes "
                           "paused_until message quota next_action"),
            "warnings": _strings(value.get("warnings", [])),
            **({"next_task": _pick(value["next_task"], "node_code kind assessment_purpose practice_role minutes")}
               if value.get("next_task") else {}),
            "tasks": [_pick(t, "id node_code prompt task_kind verification_type answer_unit due_at") for t in value.get("tasks", [])],
            "lessons": [lesson(row) for row in value.get("lessons", [])],
            "term_reviews": [{**_pick(group, "node_code title"),
                              "cards": [_pick(card, "term due_date review_number") for card in group["cards"]]}
                             for group in value.get("term_reviews", [])]}


def _state(value):
    result = _pick(value, "ok session_id title stage path_version next_action due_review_count total_nodes verified_nodes passed_nodes")
    if "completed_lessons" in value:
        result["completed_lessons"] = _strings(value["completed_lessons"])
    if "goal" in value:
        g = value["goal"]
        result["goal"] = _pick(g, "session_id terminal deadline hours_week") if isinstance(g, dict) else g
    if value.get("session"):
        result["session"] = _pick(value["session"], "id title raw_goal stage")
    if value.get("sessions") is not None:
        result["sessions"] = [_pick(row, "session_id title stage path_version") for row in value["sessions"]]
    if "path" in value:
        result["path"] = _path(value["path"]) if value["path"] else None
    if value.get("graduation_validity"):
        result["graduation_validity"] = _pick(value["graduation_validity"], "status")
    if value.get("latest_stage_feedback"):
        feedback = value["latest_stage_feedback"]
        result["latest_stage_feedback"] = {**_checkpoint_feedback(feedback),
                                          "criteria": [_pick(item, "id criterion") for item in feedback["criteria"]]}
    if value.get("mastery"):
        result["professional_retests"] = {code: _pick(item["professional_evidence"], "type verified_at retest_at")
                                           for code, item in value["mastery"].items()
                                           if item.get("professional_evidence")}
    if value.get("mastery_gaps"):
        result["mastery_gaps"] = {code: _pick(item, "current required") for code, item in value["mastery_gaps"].items()}
    if value.get("practice"):
        practice = value["practice"]
        result["practice"] = {**_pick(practice, "band_code complete checkpoint_ready"),
                              "ready_nodes": _strings(practice.get("ready_nodes", [])),
                              "method_nodes": practice.get("method_nodes", {}),
                              "method_assurance": practice.get("method_assurance", {}),
                              "review_nodes": _strings(practice.get("review_nodes", [])),
                              "mastery_practice": {code: _pick(item, "current required available available_at purpose practice_role")
                                                   for code, item in practice.get("mastery_practice", {}).items()}}
    if value.get("draft"):
        draft = value["draft"]
        result["draft"] = {"draft_id": draft["draft_id"], "outline": [
            {"name": row["name"], "skills": _strings(row["skills"])} for row in draft["outline"]],
            "exercise_pending": draft.get("exercise_pending", False),
            "material_refs": [_pick(ref, "id revision digest") for ref in draft.get("material_refs", [])]}
    if value.get("current_stage"):
        result["current_stage"] = _pick(value["current_stage"], "code name")
    if value.get("ready_nodes"):
        result["ready_nodes"] = [_pick(row, "code name") for row in value["ready_nodes"]]
    if value.get("next_step"):
        step = value["next_step"]
        result["next_step"] = {"tool": step["tool"], "arguments": _pick(step["arguments"], "session_id task_id base_version")}
    if "pending_judgments" in value:
        result["pending_judgments"] = []
        for row in value["pending_judgments"]:
            item = _pick(row, "task_id attempt_id node_code answer prompt review_status reason")
            if item.get("attempt_id"):
                item["next"] = {"path": "learning/evaluate", "arguments": {
                    "session_id": value["session_id"], "task_id": item["task_id"], "attempt_id": item["attempt_id"]}}
            result["pending_judgments"].append(item)
    return result


def public_result(route, value):
    if route.startswith(("workspace/", "quiz/")):
        return value
    if route in ("plans/compare", "learning/diagnostics") or route.startswith(("network/", "profile/", "library/", "exam/", "media/")):
        return value
    if route == "learning/review_tasks":
        return {"tasks": [_pick(task, "id node_code prompt task_kind verification_type answer_unit due_at") for task in value["tasks"]]}
    if route == "learning/feedback":
        feedback = value["feedback"]
        if not feedback:
            return {"feedback": None}
        return {"feedback": {**_pick(feedback, "attempt_id task_id node_code prompt answer judge reason created_at"),
                             "checks": [_pick(check, "id criterion required status evidence feedback")
                                        for check in feedback["checks"]]}}
    if route == "learning/checkpoint_image":
        return _pick(value, "artifact_id confirmed")
    if route.startswith(("practice/", "agenda/")) or (route.startswith("memory/") and route not in ("memory/save", "memory/list")):
        return value
    if route.startswith("domain/"):
        # Domain responses are built from the method registry and the public research adapters.
        return value
    if route.startswith(("knowledge/", "memory/", "model/")) or route in {
        "learning/next_exercise", "learning/hint", "learning/explain", "learning/lesson_help", "learning/gate", "learning/sources",
        "learning/week", "learning/checkpoint", "learning/graduate", "plans/history",
        "plans/replan", "plans/restore_preview", "plans/apply_replan", "plans/cancel_replan",
    }:
        return _phase2(route, value)
    if route == "learning/state":
        return _state(value)
    if route == "learning/day":
        return _day(value)
    if route == "learning/lesson":
        if "activity" in value:
            return {"ok": True, "activity": value["activity"]}
        result = _pick(value, "ok found node_code completed next_action lesson_minutes elapsed_s")
        if value.get("lesson"):
            result["lesson"] = lesson(value["lesson"])
        for key in ("reviewed_terms", "terms_not_due"):
            if key in value:
                result[key] = _strings(value[key])
        return result
    if route == "plans/publish":
        return {**_pick(value, "ok stage version path_id status reused"),
                "path": _path(value["path"]), "first_session": _day(value["first_session"])}
    if route == "plans/generate":
        return {**_pick(value, "draft_id exercise_pending elapsed_ms"), "usage": _usage(value.get("usage", {})),
                "material_refs": [_pick(ref, "id revision digest") for ref in value.get("material_refs", [])],
                "repair_usage": _usage(value.get("repair_usage", {})),
                "preview": {**_pick(value["preview"], "ok preview bands current_version"),
                            "warnings": _strings(value["preview"].get("warnings", []))},
                "prior_ability_candidates": [_pick(row, "course_id path_version source_path node_code ability source_status "
                                                  "matched_terms professional_evidence assessment_required evidence_digest")
                                             for row in value.get("prior_ability_candidates", [])],
                "outline": [{"name": row["name"], "skills": _strings(row["skills"])} for row in value["outline"]],
                **({"alignment_usage": _usage(value["alignment_usage"])} if value.get("alignment_usage") else {})}
    if route == "goals/confirm":
        return {**_pick(value, "ok stage"), "goal": _pick(value["goal"], "session_id terminal hours_week stage")}
    if route == "goals/open":
        return _pick(value, "ok session_id stage note")
    result = _pick(value, "ok attempt_id result verdict judge assurance evidence review_status next_action "
                          "review_interval_days reason revision_id checks_total verification_note hint_level node_passed")
    if route == "learning/evaluate" and "checks" in value:
        result["checks"] = [_pick(check, "id criterion required status evidence feedback") for check in value["checks"]
                            if "criterion" in check]
    if "usage" in value:
        result["usage"] = _usage(value["usage"])
    return result


def _strings(items):
    return [item for item in items if isinstance(item, str)]


def _usage(value):
    return _pick(value, "run_id input_tokens output_tokens requests estimated_unobserved_tokens generation_attempts returned_run_ids "
                        "cost_usd_estimate final_response_cost_usd_estimate")


def _checkpoint_feedback(value):
    return {**_pick(value, "status"),
            "results": {key: _pick(item, "status evidence") for key, item in value.get("results", {}).items()}}


def _phase2(route, value):
    info = _pick(value, "ok stage path_id version status complete draft_id base_version expires cancelled "
                        "task_id hint text label exhausted level answer source_status revision_id assessment_origin mode "
                        "model_configured requests metered_tokens estimated_cost_usd active past_deadline capacity call_limit token_limit knowledge_id")
    if route == "knowledge/answer":
        info.update(_pick(value, "title used_materials requires_temporary_materials"))
        info["material_versions"] = [_pick(item, "id revision digest title") for item in value.get("material_versions", [])]
        if "inquiry_practice" in value:
            info["inquiry_practice"] = _pick(value["inquiry_practice"],
                                              "prompt_zh prompt_en solution_zh solution_en")
    for key in ("usage", "alignment_usage"):
        if key in value:
            info[key] = _usage(value[key])
    if "versions" in value:
        info["versions"] = [{**_pick(row, "path_id version status created_at"),
                             "change": _pick(row.get("change", {}), "from_path_id reason instruction")}
                            for row in value["versions"]]
    if "followups" in value:
        info["followups"] = _strings(value["followups"])[:3]
    if "sources" in value:
        info["sources"] = [_pick(row, "title locator url verified_at status") for row in value["sources"]]
    if "cards" in value:
        info["cards"] = [_pick(row, "id front back") for row in value["cards"]]
    if route == "memory/save":
        info.update(_pick(value, "id front back"))
    if "diff" in value:
        diff = value["diff"]
        info["diff"] = {"kept": _strings(diff["kept"]), "removed": _strings(diff["removed"]),
                        "added": [_pick(row, "code name") for row in diff["added"]],
                        "remaining_minutes_delta": diff["remaining_minutes_delta"],
                        **_pick(diff, "before_remaining after_remaining")}
        for field in ("recovered_evidence", "recheck", "completed_kept", "unbudgeted_checkpoints"):
            info["diff"][field] = _strings(diff.get(field, []))
        info["diff"]["recheck_details"] = [
            {**_pick(row, "code checkpoint_id reason"), "attempt_ids": _strings(row.get("attempt_ids", []))}
            for row in diff.get("recheck_details", [])]
        for field in ("kept_details", "removed_details"):
            info["diff"][field] = [_pick(row, "code name") for row in diff.get(field, [])]
    if value.get("band"):
        info["band"] = _pick(value["band"], "code name")
    if value.get("checkpoint"):
        check = value["checkpoint"]
        info["checkpoint"] = {**_pick(check, "task minutes retest_minutes"),
                              "criteria": [_pick(row, "id text detect criterion kind") for row in check.get("criteria", [])]}
        info["checkpoint"]["sensory_evidence"] = check.get("sensory_evidence", {})
        if check.get("latest"):
            info["checkpoint"]["latest"] = _checkpoint_feedback(check["latest"])
    if route == "learning/checkpoint":
        info.update(_checkpoint_feedback(value))
    if "checkpoint_results" in value:
        info["checkpoint_results"] = {key: _pick(row, "status original_status recorded_at assessment_origin")
                                      for key, row in value["checkpoint_results"].items()}
    if "stats" in value:
        info["stats"] = _pick(value["stats"], "attempts ok total clean verified pending_judge independent_correct covered")
    if route == "learning/graduate":
        info.update(_pick(value, "preview review"))
    if "graduation_validity" in value:
        info["graduation_validity"] = _pick(value["graduation_validity"], "status")
    return info
