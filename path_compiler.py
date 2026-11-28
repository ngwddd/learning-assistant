"""Plan compilation without any MCP transport dependency."""

import json

from briefing import brief_status, unresolved_research_conflicts
from checks import _check_measure
from domain_graph import check_dependencies
from errors import ToolError
from schema_catalog import SCHEMAS
from validate import validate


def compile_path(st, sid, spec, options, *, starters=None, base_version=0, expected_goal=None,
                 advisory_gate=None, keep_pending=None, inherit_bands=(), historical=False):
    session = st.get_session(sid)
    guided = starters is not None
    stages = ("B", "C", "D", "E", "F", "G") if guided else ("C", "D", "E", "F", "G")
    if session["stage"] not in stages:
        raise ToolError("E_CONFLICT", "先确认目标并写入领域简报，进入 C 段后才能编译")
    if starters is None:
        active = st.path_active(sid)
        constraints = (st.goal_get(sid) or {}).get("constraints", {})
        if ("launch" in spec or constraints.get("assessment_profile") or constraints.get("required_criteria")
                or (active and active["spec"].get("launch"))):
            raise ToolError("E_SCHEMA", "带首练或考试资料口径的路径请通过 plan_launch 编译")
    codes, membership = _validate_graph(sid, spec)
    if starters is None:
        _require_baseline(st, sid, options)
    measure_summary = _validate_band_checks(spec, codes, membership)
    gate = advisory_gate
    if not guided:
        spec, research_rows, gate = _compile_evidence(st, sid, spec, options)
    _validate_measure_policies(spec)
    deps, sched, warn_budget, warn_for_sched = _validate_budget(spec)
    if guided:
        warn = list(spec["launch"]["time_plan"]["warnings"])
        if warn_budget:
            warn.append(warn_budget)
        if deps:
            warn.append("以下准备由学习者在课程外完成：" + "、".join(item["desc"] for item in deps))
    else:
        warn = _warnings(st, sid, spec, research_rows, deps, sched, warn_budget, warn_for_sched)
    brief, issues = brief_status(st, sid, options.get("brief_audience") or None)
    details = {"warnings": warn, "gate_avg": gate["avg"] if gate else None, "bands": len(spec["bands"]),
               "measure": measure_summary, "brief_ok": not issues, "brief_missing": issues,
               "brief_note_id": (brief or {}).get("id")}
    if guided and options.get("preview"):
        active = st.path_active(sid)
        current = active["version"] if active else 0
        digest = (active or {}).get("spec", {}).get("launch", {}).get("digest")
        if current != base_version and digest != spec["launch"]["digest"]:
            raise ToolError("E_CONFLICT", "当前路径是 v%d，请核对 base_version" % current)
        return {"ok": True, "preview": True, "current_version": current, **details}
    try:
        limit = 3 if starters is None and not options.get("force") else None
        res = st.path_compile(sid, spec, version_limit=limit,
                              starters=starters, base_version=base_version, expected_goal=expected_goal,
                              keep_pending=keep_pending, inherit_bands=inherit_bands, historical=historical)
    except ValueError as exc:
        raise ToolError("E_CONFLICT", str(exc)) from exc
    return {"ok": True, **res, **details}


def _validate_graph(sid, spec):
    errs = validate(spec, SCHEMAS["pathspec"])
    if errs:
        raise ToolError("E_SCHEMA", "PathSpec 不合规：%s" % errs[:3])

    if spec["session_id"] != sid:
        raise ToolError("E_SCHEMA", "spec.session_id 必须与 session_id 一致")
    codes = {n["code"] for n in spec["nodes"]}
    if len(codes) != len(spec["nodes"]):
        raise ToolError("E_SCHEMA", "PathSpec 节点 code 重复")
    try:
        check_dependencies(spec["nodes"], spec["edges"])
    except LookupError as exc:
        raise ToolError("E_EDGE", str(exc)) from exc

    if not spec.get("launch") and len(spec["bands"]) < 2:
        raise ToolError("E_SCHEMA", "该路径至少需要两个阶段")
    band_codes = {b["code"] for b in spec["bands"]}
    if len(band_codes) != len(spec["bands"]):
        raise ToolError("E_NOGATE", "阶段带 code 重复")
    covered = [code for band in spec["bands"] for code in band["nodes"]]
    membership = {code: band["code"] for band in spec["bands"] for code in band["nodes"]}
    if len(covered) != len(membership):
        raise ToolError("E_NOGATE", "有节点被放进多个阶段带，门会重复计算")
    if membership.keys() != codes:
        raise ToolError("E_NOGATE", "阶段带和节点清单不一致，缺：%s，多：%s"
                        % (sorted(codes - membership.keys()), sorted(membership.keys() - codes)))
    for node in spec["nodes"]:
        if node["band"] != membership[node["code"]]:
            raise ToolError("E_NOGATE", "节点 %s 声明在 %s，阶段带清单把它放在 %s"
                            % (node["code"], node["band"], membership[node["code"]]))
    return codes, membership


def _require_baseline(st, sid, options):
    cons = (st.goal_get(sid) or {}).get("constraints", {})
    if not str(cons.get("baseline") or "").strip() and not options.get("skip_baseline"):
        raise ToolError(
            "E_NOBASELINE",
            "还没有摸底：先在 goal_confirm 里写 baseline（现在什么水平），"
            "否则整条路径的难度是猜的；确实没有就传 skip_baseline=true 并说明理由")


def _validate_band_checks(spec, codes, membership):
    measure_summary = []
    band_order = {band["code"]: index for index, band in enumerate(spec["bands"])}
    available = set()
    for band in spec.get("bands") or []:
        available.update(band["nodes"])
        gate = band.get("gate") or {}
        rubric = gate.get("rubric") or []
        minimum_criteria = 1 if spec.get("launch") else 3
        if gate.get("threshold") is None and len(rubric) < minimum_criteria:
            raise ToolError("E_NOGATE", "带 %s（%s）请提供 threshold 或至少 %d 条可观察的 rubric"
                            % (band["code"], band["name"], minimum_criteria))
        measure_summary.append(_check_measure(band, codes, source_nodes=available if spec.get("launch") else None))
        for check in (gate.get("measure") or {}).get("checks", []):
            if check.get("kind") == "numeric" and (
                    not spec.get("launch") or not any(check.get("rule") == rule
                    and check.get("criterion_id") == rule["id"] for rule in gate.get("numeric_rules", []))):
                raise ToolError("E_NOGATE", "数值检查须由 plan_launch 的 numeric_rules 编译")
            source = check.get("artifact_from")
            if source and band_order[membership[source]] > band_order[band["code"]]:
                raise ToolError("E_EDGE", "%s 的检查 %s 依赖后续阶段 %s 的产物"
                                % (band["code"], check["id"], membership[source]))
    return measure_summary


def _compile_evidence(st, sid, spec, options):
    research_rows = st.research_list(sid)
    if not research_rows:
        exception_reason = options.get("skip_research", "").strip()
        if not exception_reason:
            raise ToolError(
                "E_NORESEARCH",
                "还没有任何调研记录：先用 research_log 记一条（问什么 / 查到什么 / 来源），"
                "或者传 skip_research 写明理由")
        spec = {**spec, "research_exception": exception_reason}

    gates = [g for g in st.gates(sid) if g["stage"] == "C"]
    if not gates:
        raise ToolError("E_NOGATE", "还没记录方案闸门（⑥），不能直接编译")
    return spec, research_rows, gates[-1]


def _validate_measure_policies(spec):
    # 各带共用同一套 measure = 测的是全局合规，不是该带能力（两轮评判都点了这条）
    sigs = []
    for b in (spec.get("bands") or []):
        meas = ((b.get("gate") or {}).get("measure") or {})
        if meas:
            sigs.append((b.get("code"), json.dumps(meas, sort_keys=True, ensure_ascii=False)))
    dup = {}
    for code, sig in sigs:
        dup.setdefault(sig, []).append(code)
    shared = [codes for codes in dup.values() if len(codes) >= 2]

    # 基线带 = 体检，不是考试：只准「测出来」，不准设达标阈值
    MEASURE_ONLY = ("fields", "schema_fields", "manual_replay", "rubric")
    for b in (spec.get("bands") or []):
        if (b.get("role") or "") != "baseline":
            continue
        for c in (((b.get("gate") or {}).get("measure") or {}).get("checks") or []):
            if c.get("kind") not in MEASURE_ONLY:
                raise ToolError(
                    "E_NOGATE",
                    "带 %s 是基线带（role=baseline），只该测不该考；"
                    "check %s 的 kind=%s 会带达标判定。基线带请用 fields / schema_fields /"
                    " manual_replay / rubric" % (b.get("code"), c.get("id"), c.get("kind")))

    # pass_if: all(checks) 连判会毁诊断 —— 定中心好但壁薄的坯也判 fail，看不出哪项在进步
    for b in (spec.get("bands") or []):
        meas = ((b.get("gate") or {}).get("measure") or {})
        pi = meas.get("pass_if")
        if pi and pi not in ("all(checks)", "all(primary)"):
            raise ToolError("E_NOGATE",
                            "带 %s：pass_if 只认 all(checks) 或 all(primary)" % b.get("code"))
        if pi == "all(primary)":
            checks = meas.get("checks") or []
            if not any(not c.get("advisory") for c in checks):
                raise ToolError("E_NOGATE",
                                "带 %s：pass_if=all(primary) 但所有 check 都标了 advisory"
                                % b.get("code"))


    if shared:
        raise ToolError("E_NOGATE", "这些带共用同一套 measure（%s）：请为每带提供独立检查"
                        % " / ".join("+".join(codes) for codes in shared))


def _validate_budget(spec):
    warn_budget = warn_for_sched = ""
    deps = spec.get("external_deps") or []
    for d in deps:
        if not isinstance(d, dict) or not d.get("kind") or not d.get("desc"):
            raise ToolError("E_SCHEMA",
                            "external_deps 每项要有 kind 与 desc（如 kind=legal_hours，"
                            "desc=法定初次培训 80 学时须由有资质机构完成）")

    budget = spec.get("budget") or {}
    if budget:
        cog = float(budget.get("cognitive_hours") or 0)
        prac = float(budget.get("practice_hours") or 0)
        band_h = sum(float(b.get("hours") or 0) for b in (spec.get("bands") or []))
        if cog and band_h > cog * 1.05:
            warn_budget = ("各带合计 %.1f h 超过认知预算 %.1f h："
                           "练习时间（%s h）要单独算，别把练习当成学习时间"
                           % (band_h, cog, prac or "未填"))
        else:
            warn_budget = ""

    sched = spec.get("schedule") or {}
    if not sched:
        warn_for_sched = ("没排期：只给了顺序与判据，日程由学习者自己定"
                          "（有的领域要求系统排期，有的明确要求别排）")
    elif not (sched.get("weeks") or sched.get("hours_week")):
        raise ToolError("E_SCHEMA", "给了 schedule 就要写 weeks 或 hours_week，否则等于没排期")

    return deps, sched, warn_budget, warn_for_sched


def _warnings(st, sid, spec, research_rows, deps, sched, warn_budget, warn_for_sched):
    undecided = unresolved_research_conflicts(research_rows)
    no_basis = [c.get("id")
                for b in (spec.get("bands") or [])
                for c in (((b.get("gate") or {}).get("measure") or {}).get("checks") or [])
                if c.get("kind") == "rate" and not (c.get("denominator") or c.get("window"))]

    no_source = [c.get("id")
                 for b in (spec.get("bands") or [])
                 for c in (((b.get("gate") or {}).get("measure") or {}).get("checks") or [])
                 if not c.get("from_task_kind") and not c.get("from_nodes")]

    # 侦察段是否真的扫过材料：没扫过就建路径，等于凭印象
    digs = st.digs(sid)
    used_dig = any((r.get("dig_id") or "") for r in research_rows)
    no_dig = not digs and not used_dig

    warn = []
    if no_dig:
        warn.append("没有本地材料扫描记录（source_dig）。若使用了本地材料，"
                    "可扫描后把 dig_id 记进 research_log")
    if warn_budget:
        warn.append(warn_budget)
    if no_basis:
        warn.append("%d 条 rate 型 check 没写分母（denominator 或 window）："
                    "没有分母就不可证伪：%s" % (len(no_basis), "、".join(no_basis[:4])))
    if no_source:
        warn.append("%d 条 check 没声明来源（from_task_kind / from_nodes）："
                    "分母说不清，判分时会被跨节点污染：%s"
                    % (len(no_source), "、".join(no_source[:4])))
    if not sched:
        warn.append(warn_for_sched)
    else:
        weeks = float(sched.get("weeks") or 0)
        hpw = float(sched.get("hours_week") or 0)
        band_h = sum(float(b.get("hours") or 0) for b in (spec.get("bands") or []))
        cap = weeks * hpw
        if weeks and hpw and band_h > cap + 1e-9:
            raise ToolError(
                "E_NOGATE",
                "配时超预算：各带合计 %.1f h，超过 %d 周 × %.1f h = %.1f h（多出 %.1f h）。"
                "这条路径按现在的日程跑不完 —— 砍内容，或调高 hours_week，或拉长周数"
                % (band_h, weeks, hpw, cap, band_h - cap))
        elif weeks >= 2 and hpw and band_h >= cap * 0.98:
            warn.append("配时零缓冲：各带合计 %.1f h，已用满 %d 周 × %.1f h。"
                        "没有余量，一次生病或停课就会整条平移" % (band_h, weeks, hpw))
    if deps:
        kinds = sorted({d.get("kind") for d in deps})
        warn.append("路径外还有 %d 项先决条件（%s）：路径走完不等于能考试/能下水"
                    % (len(deps), "、".join(kinds)))
    if not (spec.get("out_of_scope") or []):
        warn.append("路径没写「不覆盖范围」（out_of_scope）：不说明边界，学习者会以为学完能解更广的问题")
    hours = [(b.get("hours") or 0) for b in (spec.get("bands") or [])]
    if len(hours) >= 3 and len(set(hours)) == 1:
        # 按节点数与证据形态给一版成本建议（交付类比理解类贵）
        weight = {"demo": 1.4, "time": 1.2, "score": 1.0, "recall": 0.8}
        nodes_by_code = {n["code"]: n for n in (spec.get("nodes") or [])}
        costs = []
        for b in spec.get("bands") or []:
            c = sum(weight.get((nodes_by_code.get(x) or {}).get("evidence_type"), 1.0)
                    for x in (b.get("nodes") or []))
            costs.append(c or 1.0)
        total = sum(hours) or 1.0
        share = sum(costs) or 1.0
        suggested = [round(total * c / share, 1) for c in costs]
        warn.append("各带配时完全相同（%s 小时），像是均分；按节点数与证据形态估算了"
                    "一版：%s" % (hours[0], suggested))
    if undecided:
        warn.append("有 %d 条调研冲突还没裁决：%s" % (len(undecided), "；".join(undecided[:2])))
    return warn
