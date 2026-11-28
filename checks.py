# -*- coding: utf-8 -*-
"""门校验：一条 check 能不能编译，全在这里判。

检查只使用领域词表和当前阶段的声明。
"""

from domain_constants import CHECK_FIELDS, CHECK_KINDS, TASK_KINDS
from errors import ToolError


def _check_measure(band, codes=None, *, source_nodes=None):
    """把一扇门当成合同来审：产物不可判、样本不可达，就不许编译。

    这里只做**形状与算术**校验：measure.checks 仍然是声明式规格，
    真正逐条跑 check 的是模型或人（见 docs/KNOWN-ISSUES.md「门只有规格，没有执行器」）。
    """
    code = band.get("code")
    gate = band.get("gate") or {}
    measure = gate.get("measure")
    if not isinstance(measure, dict) or not measure.get("checks"):
        raise ToolError(
            "E_NOGATE",
            "带 %s（%s）的门没有 measure.checks：过关条件必须能逐条判。"
            "写成散文的门等于没有停止规则 —— 请给出 checks[]（每项 id + kind）、"
            "pass_if 与 resample.seed" % (code, band.get("name")))
    pass_if = measure.get("pass_if")
    if not isinstance(pass_if, str) or not pass_if.strip():
        raise ToolError("E_SCHEMA", "带 %s 的 measure 缺 pass_if（通过条件，如 all(checks)）" % code)
    resample = measure.get("resample")
    if not isinstance(resample, dict) or not resample.get("seed") or not resample.get("n"):
        raise ToolError(
            "E_SCHEMA",
            "带 %s 的 measure 缺 resample（换一批题复采样的种子与次数）："
            "没有复采样，一次蒙对就等于过关" % code)
    try:
        n_resample = int(resample["n"])
    except (TypeError, ValueError):
        raise ToolError("E_SCHEMA", "带 %s 的 resample.n 要是整数" % code)
    if n_resample < 1:
        raise ToolError("E_SCHEMA", "带 %s 的 resample.n 至少 1" % code)

    n_tasks = band.get("n_tasks")
    if n_tasks is not None:
        if isinstance(n_tasks, bool) or not isinstance(n_tasks, int) or n_tasks < 1:
            raise ToolError("E_SCHEMA", "带 %s 的 n_tasks 要是 ≥1 的整数（这一带计划出几道题）" % code)
    samples = band.get("samples")
    if samples is not None:
        if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
            raise ToolError("E_SCHEMA", "带 %s 的 samples 要是 ≥1 的整数（这一带计划产多少份样本）"
                            % code)

    kinds = band.get("task_kinds")
    if kinds is not None:
        if not isinstance(kinds, list) or not kinds:
            raise ToolError("E_SCHEMA", "带 %s 的 task_kinds 要是非空数组" % code)
        bad = [k for k in kinds if k not in TASK_KINDS]
        if bad:
            raise ToolError("E_SCHEMA", "带 %s 的 task_kinds 含未知题型 %s（只认 %s）"
                            % (code, bad, "/".join(TASK_KINDS)))

    if not isinstance(measure["checks"], list):
        raise ToolError("E_SCHEMA", "measure.checks 必须是数组")
    seen = set()
    for c in measure["checks"]:
        if not isinstance(c, dict) or not c.get("id") or not c.get("kind"):
            raise ToolError("E_SCHEMA", "带 %s 的 measure.checks 每项要有 id 与 kind" % code)
        cid, kind = c["id"], c["kind"]
        if not isinstance(cid, str) or not isinstance(kind, str) or cid in seen:
            raise ToolError("E_SCHEMA", "每个检查都需要唯一的字符串 ID 和检查类型")
        seen.add(cid)
        where = "带 %s 的 check %s" % (code, cid)
        _validate_provenance_and_artifact(c, kind, where, codes)
        _validate_check_definition(c, kind, where)
        _validate_sample_source(c, band, kinds, where, source_nodes)
    return {"band": code, "checks": len(measure["checks"]), "pass_if": pass_if.strip(),
            "resample_n": n_resample, "n_tasks": n_tasks, "samples": samples}



def _validate_provenance_and_artifact(c, kind, where, codes):
    # cell_value 必须能追溯：数值从哪来、怎么复算 —— 否则手填 0.8 就能过
    if kind == "cell_value":
        prov = c.get("provenance")
        if not isinstance(prov, dict) or not prov.get("source"):
            raise ToolError(
                "E_SCHEMA",
                "%s：cell_value 要写 provenance（source=artifact/manual + method），"
                "否则填一个数就能过关，没人知道它从哪来" % where)
        if prov["source"] not in ("artifact", "manual"):
            raise ToolError("E_SCHEMA", "%s：provenance.source 只认 artifact / manual" % where)
        if prov["source"] == "artifact" and not prov.get("artifact"):
            raise ToolError(
                "E_SCHEMA",
                "%s：provenance.source=artifact 时必须写 artifact（哪个文件里算出来的）" % where)
    if c.get("advisory") not in (None, True, False):
        raise ToolError("E_SCHEMA", "%s：advisory 只能是 true/false" % where)
    art = c.get("artifact")
    if art is not None and (not isinstance(art, dict) or not art.get("name")):
        raise ToolError("E_SCHEMA",
                        "%s：artifact 要写 name（产物文件名，如 shots.csv）" % where)
    cols = c.get("record_schema") or []
    rtype = c.get("record_type") or "trial"
    if rtype not in ("trial", "checklist"):
        raise ToolError("E_SCHEMA", "%s：record_type 只认 trial / checklist" % where)
    if cols and rtype == "trial":
        lack = [x for x in ("prediction", "observation") if x not in cols]
        if lack:
            raise ToolError(
                "E_SCHEMA",
                "%s：record_schema 缺 %s —— 记录表必须同时有预测列与观察列，"
                "否则「先想再做」只是口头要求" % (where, "/".join(lack)))
        CHANGED = ("changed", "param_changed", "changed_fields")
        if not any(k in cols for k in CHANGED):
            raise ToolError(
                "E_SCHEMA",
                "%s：有 prediction 就必须有 changed 列（本次只改了哪个参数）——"
                "汽修与 3D 打印两轮评判都说：数据一开录就补不回来，闸以后能收紧，坏记录不能"
                % where)
    af = c.get("artifact_from")
    if af is not None:
        if af not in (codes or set()):
            raise ToolError("E_SCHEMA", "%s：artifact_from 指不到节点 %s" % (where, af))
    tri = c.get("triage")
    if tri is not None:
        if not isinstance(tri, list) or len(tri) < 2 or "stop" not in tri:
            raise ToolError(
                "E_SCHEMA",
                "%s：triage 至少两级且必须含 stop（例 continue/limit/stop）——"
                "安全类判据要能收口到「立即停」" % where)
    pred = c.get("predict")
    if pred is not None:
        if not isinstance(pred, dict) or not pred.get("expected"):
            raise ToolError(
                "E_SCHEMA",
                "%s：predict 要写 expected（预测往哪个方向走，如 increase/decrease），"
                "配一个 metric —— 判据可以是「预测与实测一致」，不只是「做对多少」" % where)
    inst = c.get("instrument")
    if inst is not None and (not isinstance(inst, dict)
                             or not inst.get("tool") or not inst.get("resolution")):
        raise ToolError(
            "E_SCHEMA",
            "%s：instrument 要写 tool 与 resolution（例：塞尺 / 0.05mm）——"
            "没有量具的判据等于把「多准」留给感觉" % where)


def _validate_check_definition(c, kind, where):
    if kind not in CHECK_KINDS:
        raise ToolError("E_SCHEMA", "%s：未知 kind %r（只认 %s）"
                        % (where, kind, " / ".join(sorted(CHECK_KINDS))))
    if c.get("op") == "exact_match":
        raise ToolError(
            "E_SCHEMA",
            "%s：exact_match 把格式和内容混在一起 —— 格式对但算法错会判过，"
            "格式差一个空格又会判错。改用 kind=recompute + op=fields + "
            "fields=[value, unit, round]" % where)

    fields = c.get("fields")
    if fields is not None:
        if not isinstance(fields, list) or len(fields) < 2:
            raise ToolError("E_SCHEMA", "%s：fields 至少两项（如 value, unit）" % where)
        unknown = [f for f in fields if f not in CHECK_FIELDS]
        if unknown:
            raise ToolError("E_SCHEMA", "%s：fields 含未知字段 %s（只认 %s）"
                            % (where, unknown, "/".join(CHECK_FIELDS)))
        if len(set(fields)) != len(fields):
            raise ToolError("E_SCHEMA", "%s：fields 有重复项" % where)
        if c.get("op") not in (None, "fields"):
            raise ToolError("E_SCHEMA", "%s：给了 fields 就得用 op=fields，现在写的是 %r"
                            % (where, c.get("op")))
        if "round" in fields:
            rt = c.get("round_to")
            if isinstance(rt, bool) or not isinstance(rt, int) or rt < 0:
                raise ToolError("E_SCHEMA", "%s：fields 里有 round，就要给 round_to（保留几位，≥0）"
                                % where)

    if kind == "decision_table":
        triples = c.get("triples")
        if not isinstance(triples, list) or len(triples) < 2 or len(set(triples)) < 2:
            raise ToolError(
                "E_SCHEMA",
                "%s：decision_table 必须声明 triples（结论之外的伴随字段，至少两项且不重复），"
                "否则只数结论 —— 蒙对结论就过门" % where)
        if c.get("credit") not in (None, "all_or_nothing"):
            raise ToolError(
                "E_SCHEMA",
                "%s：decision_table 的 credit 只表示「单独一行怎么算对」，只能是 all_or_nothing"
                % where)
        if not c.get("n_min"):
            raise ToolError("E_SCHEMA", "%s：decision_table 要给 n_min（判几张/几行）" % where)
        mp = c.get("min_pass")
        if mp is not None:
            if isinstance(mp, bool) or not isinstance(mp, int) or not (1 <= mp <= int(c["n_min"])):
                raise ToolError("E_SCHEMA", "%s：min_pass 要是 1..n_min 的整数（总共要过几行）"
                                % where)

    if kind == "hard_fail":
        if c.get("op") != "==" or c.get("value") != 0:
            raise ToolError("E_SCHEMA", "%s：hard_fail 只表示零容忍，必须写成 op='==' 且 value=0"
                            % where)
        if not (c.get("detect") or "").strip():
            raise ToolError(
                "E_SCHEMA",
                "%s：hard_fail 要给 detect（怎么检出这次零容忍项，如「逐行扫描报告是否出现"
                "『无需…』句式」）—— 只写 metric 名，判卷者还是得靠猜" % where)

    if kind == "rubric" and not (c.get("detect") or "").strip():
        raise ToolError("E_SCHEMA", "%s：rubric 要给 detect（按哪几条打勾）" % where)

    if kind == "cell_equal":
        for key in ("left", "right"):
            if not (c.get(key) or "").strip():
                raise ToolError("E_SCHEMA", "%s：cell_equal 要写 %s（比哪两处）" % (where, key))

    tol = c.get("tolerance")
    if tol is not None:
        if isinstance(tol, bool) or not isinstance(tol, (int, float)) or tol < 0:
            raise ToolError("E_SCHEMA", "%s：tolerance 要 ≥0 的数（0 表示必须完全一致）" % where)
        if c.get("tolerance_kind") not in ("abs", "rel"):
            raise ToolError("E_SCHEMA",
                            "%s：给了 tolerance 就要写 tolerance_kind=abs 或 rel" % where)


def _validate_sample_source(c, band, kinds, where, source_nodes=None):
    fk = c.get("from_task_kind")
    if fk is not None:
        if fk not in TASK_KINDS:
            raise ToolError("E_SCHEMA", "%s：from_task_kind 只认 %s"
                            % (where, "/".join(TASK_KINDS)))
        if kinds is not None and fk not in kinds:
            raise ToolError("E_SCHEMA", "%s：from_task_kind=%s，但这一带的 task_kinds 没声明它"
                            % (where, fk))

    frm = c.get("from_nodes")
    if frm is not None:
        if not isinstance(frm, list) or not frm:
            raise ToolError("E_SCHEMA", "%s：from_nodes 要是非空数组（这份样本由哪些节点的题产出）"
                            % where)
        band_nodes = source_nodes if source_nodes is not None else band.get("nodes", [])
        bad = [x for x in frm if x not in band_nodes]
        if bad:
            raise ToolError("E_SCHEMA", "%s：from_nodes 包含超出本阶段可用范围的节点 %s" % (where, bad))

    n_min = c.get("n_min")
    if n_min is None:
        return
    if isinstance(n_min, bool) or not isinstance(n_min, int) or n_min < 1:
        raise ToolError("E_SCHEMA", "%s：n_min 要是 ≥1 的整数" % where)
    if c.get("samples_per_task") is not None:
        raise ToolError(
            "E_SCHEMA",
            "%s：samples_per_task 已废弃 —— 那个系数是凭空乘出来的，题面根本不产那么多。"
            "样本量写在题上：task_add(samples=N)，本带用 bands[].samples 声明总量" % where)
    samples = band.get("samples")
    if samples is None:
        raise ToolError(
            "E_SCHEMA",
            "%s：门要 %d 份样本，但这一带没声明 samples（这一带计划产出多少份可判定样本）"
            % (where, n_min))
    if n_min > samples:
        raise ToolError(
            "E_NOGATE",
            "%s：门要 %d 份样本，这一带只声明 %d 份 —— 算术上过不了。"
            "要么加题（题上写 samples）、要么抬高 band.samples、要么降要求（n_min）"
            % (where, n_min, samples))
