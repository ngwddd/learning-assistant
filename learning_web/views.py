"""Learner-facing HTTP projections. Select public fields at each nested boundary."""


def _pick(value, fields):
    return {name: value[name] for name in fields.split() if name in value}


def lesson(value):
    result = _pick(value, "node_code path_id code name minutes explanation terms resource_ids completed")
    if value.get("example"):
        result["example"] = _pick(value["example"], "prompt walkthrough")
    return result


def _path(value):
    result = _pick(value, "path_id version")
    spec = value.get("spec")
    if spec:
        goal = _pick(spec.get("goal", {}), "terminal deadline hours_week")
        result["spec"] = {"goal": goal, "edges": spec["edges"],
                          "nodes": [_pick(row, "code name desc requires hours band") for row in spec["nodes"]],
                          "bands": [_pick(row, "code name nodes hours") for row in spec["bands"]],
                          "out_of_scope": spec.get("out_of_scope", [])}
    return result


def _day(value):
    return {**_pick(value, "ok minutes estimated_minutes remaining_daily_minutes quota next_action warnings"),
            "tasks": [_pick(t, "id node_code prompt task_kind verification_type due_at") for t in value.get("tasks", [])],
            "lessons": [lesson(row) for row in value.get("lessons", [])]}


def _state(value):
    result = _pick(value, "ok session_id title stage path_version next_action due_review_count total_nodes verified_nodes passed_nodes")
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
    if value.get("practice"):
        result["practice"] = _pick(value["practice"], "band_code ready_nodes review_nodes complete checkpoint_ready")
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
            item = _pick(row, "task_id attempt_id answer review_status reason")
            if item.get("attempt_id"):
                item["next"] = {"path": "learning/evaluate", "arguments": {
                    "session_id": value["session_id"], "task_id": item["task_id"], "attempt_id": item["attempt_id"]}}
            result["pending_judgments"].append(item)
    return result


def public_result(route, value):
    if route == "learning/state":
        return _state(value)
    if route == "learning/day":
        return _day(value)
    if route == "learning/lesson":
        result = _pick(value, "ok found node_code completed next_action lesson_minutes elapsed_s")
        if value.get("lesson"):
            result["lesson"] = lesson(value["lesson"])
        return result
    if route == "plans/publish":
        return {**_pick(value, "ok stage version path_id status reused"),
                "path": _path(value["path"]), "first_session": _day(value["first_session"])}
    if route == "plans/generate":
        return {**_pick(value, "draft_id usage"),
                "preview": _pick(value["preview"], "ok preview bands current_version warnings"),
                "outline": [_pick(row, "name skills") for row in value["outline"]]}
    if route == "goals/confirm":
        return {**_pick(value, "ok stage"), "goal": _pick(value["goal"], "session_id terminal hours_week stage")}
    if route == "goals/open":
        return _pick(value, "ok session_id stage note")
    return _pick(value, "ok attempt_id result verdict judge assurance evidence review_status next_action "
                        "review_interval_days reason revision_id checks_total usage")
