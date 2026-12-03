"""Normalize and validate the teaching content authored by the model."""

from collections import Counter

from answer_verification import validate_key
from problem_identity import check_problem_context, same_problem
from assessment_policy import check_assessment_tags
from domain_graph import check_dependencies
from errors import ToolError
from learning_policy import PENDING_PER_NODE
from teaching_policy import lesson_prerequisites, validate_alignment_nodes, validate_lesson_text, validate_taught_content
from measurement import validate_rules
from validate import SchemaError


def estimate_skill_minutes(draft, lessons, starters):
    exercise_minutes = Counter()
    for starter in starters:
        exercise_minutes[starter["node_code"]] += starter["est_minutes"]
    bands = []
    for band in draft["bands"]:
        skills = []
        for skill in band["skills"]:
            code = skill["code"]
            taught = lessons.get(code, {}).get("minutes", 0)
            estimate = max(skill["minutes"], taught + max(1, exercise_minutes[code]))
            skills.append({**skill, "minutes": estimate})
        bands.append({**band, "skills": skills})
    return {**draft, "bands": bands}


def compile_bands(draft):
    nodes, bands, edges = [], [], []
    order = {}
    skill_minutes = sum(skill["minutes"] for band in draft["bands"] for skill in band["skills"])
    assessment_minutes = 0
    unscheduled_checks = []
    for index, band in enumerate(draft["bands"], 1):
        code = "B%d" % index
        checkpoint = band["checkpoint"]
        minutes = checkpoint.get("minutes")
        retest = checkpoint.get("retest_minutes")
        if (minutes is None) != (retest is None):
            raise ToolError("E_NOGATE", "%s 要同时估算检查和复测分钟" % code)
        if minutes is None:
            unscheduled_checks.append(code)
        cost = (minutes or 0) + (retest or 0)
        assessment_minutes += cost
        criteria = [item.strip() for item in checkpoint["criteria"]]
        if len(set(criteria)) != len(criteria):
            raise ToolError("E_NOGATE", "%s 的检查标准需要分别说明可以观察的结果" % code)
        numeric = checkpoint.get("numeric_rules", [])
        covers = checkpoint.get("covers", {})
        valid_ids = {"c%d" % i for i in range(1, len(criteria) + 1)}
        validate_rules(numeric, valid_ids)
        if not covers.keys() <= valid_ids:
            raise ToolError("E_NOGATE", "%s covers 的键必须是 %s，值必须是必查项原文。例如 "
                            '{"c1": "第一项必查项原文"}' % (code, "、".join(sorted(valid_ids))))
        skill_codes = []
        for skill in band["skills"]:
            skill_code = skill["code"]
            if skill_code in order:
                raise ToolError("E_SCHEMA", "能力点编号重复：%s" % skill_code)
            order[skill_code] = index
            skill_codes.append(skill_code)
            requires = list(dict.fromkeys(skill.get("requires", [])))
            nodes.append({
                "code": skill_code, "name": skill["name"].strip(), "desc": skill["practice"].strip(),
                "weight": skill["minutes"] / skill_minutes, "hours": skill["minutes"] / 60,
                "requires": requires, "evidence_type": checkpoint.get("type", "demo"), "band": code,
            })
            edges.extend([req, skill_code] for req in requires)
        numeric_ids = {rule["id"] for rule in numeric}
        sensory = checkpoint.get("sensory_evidence", {})
        if sensory.keys() - (valid_ids - numeric_ids):
            raise ToolError("E_NOGATE", "%s 的 sensory_evidence 只能引用人工判据" % code)
        checks = []
        alignment = checkpoint.get("criterion_alignment", {})
        for number, criterion in enumerate(criteria, 1):
            cid = "c%d" % number
            check = {"id": "%s_%s" % (code, cid), "criterion_id": cid, "detect": criterion,
                     "from_nodes": alignment.get(cid, {}).get("nodes", skill_codes)}
            if cid in numeric_ids:
                check.update(kind="numeric", rule=next(rule for rule in numeric if rule["id"] == cid))
            else:
                check["kind"] = "rubric"
            checks.append(check)
        bands.append({
            "code": code, "name": band["name"].strip(), "nodes": skill_codes,
            "hours": (sum(skill["minutes"] for skill in band["skills"]) + cost) / 60,
            "gate": {
                "type": checkpoint.get("type", "demo"), "note": checkpoint["task"].strip(), "rubric": criteria,
                "minutes": minutes, "retest_minutes": retest, "covers": dict(covers), "numeric_rules": numeric,
                **({"sensory_evidence": sensory} if sensory else {}),
                **({"criterion_alignment": checkpoint["criterion_alignment"]}
                   if checkpoint.get("criterion_alignment") else {}),
                "measure": {
                    "checks": checks,
                    "pass_if": "all(primary)", "resample": {"seed": "auto", "n": 1},
                },
            },
        })
    try:
        sorted_codes = check_dependencies(nodes, edges)
    except LookupError as exc:
        raise ToolError("E_EDGE", str(exc)) from exc
    for prereq, skill_code in edges:
        if order[prereq] > order[skill_code]:
            raise ToolError("E_EDGE", "%s 依赖后面的 %s，请调整阶段顺序" % (skill_code, prereq))

    position = {code: index for index, code in enumerate(sorted_codes)}
    for band in bands:
        band["nodes"].sort(key=position.get)
    nodes.sort(key=lambda node: (order[node["code"]], position[node["code"]]))
    return nodes, bands, edges, skill_minutes, assessment_minutes, unscheduled_checks


def compile_starters(draft, profile, lessons):
    names = {skill["code"]: skill["name"] for band in draft["bands"] for skill in band["skills"]}
    ready = {skill["code"] for skill in draft["bands"][0]["skills"] if not skill.get("requires")}
    starters = []
    first = draft["first_exercises"]
    extra = draft.get("practice_exercises", [])
    skills = [skill for band in draft["bands"] for skill in band["skills"]]
    counts = Counter(exercise["node_code"] for exercise in [*first, *extra])
    if excess := [code for code, count in counts.items() if count > PENDING_PER_NODE]:
        raise ToolError("E_SCHEMA", "每个能力点合计最多 %d 题：%s"
                        % (PENDING_PER_NODE, "、".join(excess)))
    seen = {}
    for index, exercise in enumerate([*first, *extra]):
        code = exercise["node_code"]
        if code not in names:
            raise ToolError("E_EDGE", "练习引用了不存在的能力点：%s" % code)
        prior = seen.setdefault(code, [])
        if any(same_problem(prompt, exercise["prompt"]) for prompt in prior):
            raise ToolError("E_SCHEMA", "%s 的练习与另一道题重复或过于相似" % code)
        prior.append(exercise["prompt"])
        check_assessment_tags(profile, exercise.get("assessment"), exercise["prompt"])
        validate_key(exercise.get("verification"))
        check_problem_context(exercise.get("practice_role", "practice"), exercise.get("problem_family"),
                              exercise.get("transfer_context"), exercise.get("transfer_criterion"))
        if index < len(first) and code not in ready:
            raise ToolError("E_EDGE", "首练只能从第一阶段无需前置的能力点出题：%s" % sorted(ready))
        allowed = lesson_prerequisites(skills, code)
        validate_taught_content("练习 " + code, exercise["prompt"] + "\n" + exercise["reference"],
                               exercise.get("terms", []), allowed, lessons, names)
        starters.append({
            "node_code": code, "prompt": exercise["prompt"].strip(),
            "ref_answer": exercise["reference"].strip(), "hints": [h.strip() for h in exercise["hints"]],
            "est_minutes": exercise["minutes"], "task_kind": exercise.get("task_kind", "solve"),
            "assessment": exercise.get("assessment"), "verification": exercise.get("verification"),
            "practice_role": exercise.get("practice_role", "practice"),
            "problem_family": exercise.get("problem_family"), "transfer_context": exercise.get("transfer_context"),
            "transfer_criterion": exercise.get("transfer_criterion"),
            "criteria": exercise.get("criteria"),
        })
    first_nodes = {exercise["node_code"] for exercise in first}
    lesson_minutes = sum(lessons.get(code, {}).get("minutes", 0) for code in first_nodes)
    return starters, sum(task["est_minutes"] for task in starters[:len(first)]) + lesson_minutes


def compile_lessons(draft, resources):
    resource_ids = {resource.get("id") for resource in resources if isinstance(resource.get("id"), str)}
    guided = draft.get("teaching_mode", "guided") == "guided"
    lessons, issues = {}, []
    for band_index, band in enumerate(draft["bands"]):
        for skill_index, skill in enumerate(band["skills"]):
            code, lesson = skill["code"], skill.get("teaching")
            location = "$.bands[%d].skills[%d].teaching" % (band_index, skill_index)
            if guided and lesson is None:
                issues.append((location, "%s 缺 teaching，需提供基础讲解和独立例题" % code))
            if lesson:
                try:
                    validate_lesson_text(lesson)
                except ToolError as exc:
                    issues.append((location, "%s：%s" % (code, exc.message)))
                if set(lesson.get("resource_ids", [])) - resource_ids:
                    issues.append((location + ".resource_ids", "%s 的讲解引用未知的 resource_ids" % code))
                lessons[code] = lesson
    if issues:
        raise SchemaError(issues)
    for exercise in [*draft["first_exercises"], *draft.get("practice_exercises", [])]:
        lesson = lessons.get(exercise["node_code"])
        if lesson and " ".join(lesson["example"]["prompt"].split()).casefold() == (
            " ".join(exercise["prompt"].split()).casefold()
        ):
            raise ToolError("E_SCHEMA", "讲解的例题与练习重复，请换一道迁移题")
    return lessons


def validate_checkpoint_alignment(bands, lessons, names):
    available = set()
    for band in bands:
        available.update(band["nodes"])
        gate = band["gate"]
        ids = {"c%d" % index: text for index, text in enumerate(gate["rubric"], 1)}
        links = gate.get("criterion_alignment", {})
        if links.keys() - ids.keys():
            raise ToolError("E_NOGATE", "%s criterion_alignment 的合法键为 %s"
                            % (band["code"], "、".join(ids)))
        for cid, text in ids.items():
            link = links.get(cid)
            nodes = set(link["nodes"]) if link else available
            if nodes - available:
                raise ToolError("E_NOGATE", "%s %s 引用了后续或未知能力点 %s"
                                % (band["code"], cid, "、".join(sorted(nodes - available))))
            label = band["code"] + " " + cid
            validate_taught_content(label, text, link["terms"] if link else [], nodes, lessons, names)
            if link:
                validate_alignment_nodes(label, link["terms"], nodes, lessons)


def check_required_coverage(required, bands):
    mapped = {name for band in bands for name in band["gate"]["covers"].values()}
    for band in bands:
        gate = band["gate"]
        for index, text in enumerate(gate["rubric"], 1):
            cid = "c%d" % index
            if text in required and text not in mapped and cid not in gate["covers"]:
                gate["covers"][cid] = text
                mapped.add(text)
    supplied = [key for band in bands for key in band["gate"]["covers"].values()]
    if len(set(supplied)) != len(supplied) or set(supplied) - set(required):
        raise ToolError("E_NOGATE", 'covers 的值必须是唯一的必查项原文，例如 {"c1": "第一项必查项原文"}')
    missing = set(required) - set(supplied)
    if missing:
        raise ToolError("E_NOGATE", "路径漏了已确认的必查项：" + "、".join(sorted(missing)))
