"""Domain profiles and node strategies used by both course and practice generation."""

import re

from errors import ToolError
from storage.common import _load
from storage.history import node_identity

# method_id: UI label, required work, evidence, exit condition
METHODS = {
    "concept": ("概念辨析", "比较实例和反例并解释区别", "有依据的分类和解释", "能独立区分未见过的例子"),
    "theory": ("定义与推导", "写出假设、定义和推导关系", "完整推导和适用条件", "能说明结论的依赖与局限"),
    "visual": ("图示与比较", "建立图或表并说明各变量", "有标签的图示与文字解释", "能从图示推出有依据的结论"),
    "example": ("例题与变式", "分析一个例题，再独立完成变式", "独立变式解答", "能在无提示时完成变式"),
    "drill": ("分类练习", "完成一个同类新题并核对结果", "独立正确率与用时", "能按适用口径独立作答"),
    "proof": ("证明与反例", "给出命题、假设、推理与结论，逐步核对量词", "完整证明或有效反例", "关键推理有效，覆盖所有要求的情况"),
    "case": ("案例决策", "比较方案并说明依据和局限", "具体案例、决策及证据", "能解释另一情境下何时要改选"),
    "literature": ("文献核对", "对照原文、适用条件与不同解释", "可定位来源、论证和局限", "能指出来源支持什么以及仍未知什么"),
    "error": ("错误分析", "定位错误、说明原因并修正一个变式", "原错误、修正及独立复测", "能避免同类错误并解释原因"),
    "recall": ("主动回忆", "合上材料复述关键点并核对", "无提示回忆和遗漏记录", "能独立回忆关键点"),
    "code": ("编程实践", "提交程序、普通输入、边界输入和实际输出", "代码与测试结果，标明执行者", "测试证据覆盖要求和边界情况"),
    "training": ("训练观察", "记录已执行活动、主观感受和恢复，比较前后条件", "实践日志或测量记录", "能说明观察结果和限制，问答不计身体提升"),
}

DOMAIN_PATTERNS = {
    "mathematics": r"数学|极限|数列|导数|积分|微分|定理|代数|几何|概率|statistics|calculus|\bmath\b",
    "programming": r"编程|程序|代码|调试|算法|\b(python|javascript|sql|coding|programming)\b",
    "running": r"跑步|跑者|马拉松|配速|耐力训练|\b(running|marathon|runner)\b",
}
NODE_PATTERNS = {
    "proof": r"证明|反例|proof|counterexample",
    "error": r"纠错|错题|调试|排错|debug|error analysis",
    "recall": r"背诵|回忆|记忆|recall|memor",
    "visual": r"图示|图像|可视化|diagram|visual",
    "literature": r"文献|论文|规范|标准|literature|research",
    "theory": r"推导|理论|定义|theorem|definition",
    "code": r"编码|编程|实现|运行|测试|implement|test",
    "training": r"训练|恢复|记录|周期|training|recovery",
    "drill": r"限时|刷题|计算|计算题|calculate|drill",
    "case": r"案例|权衡|case study",
}
DEFAULTS = {
    "mathematics": {"exam": "drill", "research": "proof", "foundations": "example"},
    "programming": {"exam": "error", "research": "literature", "foundations": "code"},
    "running": {"exam": "case", "research": "literature", "foundations": "training"},
    "general": {"exam": "example", "research": "literature", "foundations": "concept"},
}


def profile(goal):
    terminal = goal["terminal"]
    text = terminal.casefold()
    baseline = str(goal.get("constraints", {}).get("baseline") or "")
    matches = [name for name, pattern in DOMAIN_PATTERNS.items() if re.search(pattern, text)]
    domain = matches[0] if matches else "general"
    if "programming" in matches and re.search(r"使用\s*(python|javascript|sql)|\busing\s+(python|javascript|sql)", text):
        domain = "programming"
    goal_kind = ("exam" if re.search(r"考试|限时|备考|\bexam\b", text) else
                 "research" if re.search(r"研究|综述|证明|周期化|research|proof", text) else "foundations")
    facts = baseline or terminal
    negative = re.search(r"尚未|还没|没有|未掌握|不会|不能独立|不熟悉|not yet|cannot|beginner", facts, re.I)
    expert = re.search(r"专家|资深|多年|expert|experienced", facts, re.I)
    independent = re.search(r"熟练|已掌握|能独立|advanced|already (know|can)", facts, re.I)
    level = "beginner" if negative else "expert" if expert else "intermediate" if independent else "unknown"
    evidence_depth = 3 if goal_kind == "research" else 2 if matches or goal_kind == "exam" else 1
    default = "training" if domain == "running" and level == "expert" else DEFAULTS[domain][goal_kind]
    return {"domain": domain, "domains": matches or ["general"], "goal_type": goal_kind, "level": level,
            "confidence": "rule_match" if matches else "needs_confirmation",
            "support": "independent" if level in ("expert", "intermediate") else "guided",
            "research_depth": evidence_depth, "default_method": default,
            "safety": "只使用一般训练原则与已进行的活动观察，严禁将测验成绩当成身体表现。"
                      if "running" in matches else ""}


def strategy(goal_profile, node, override=None):
    text = (node["name"] + " " + node.get("desc", "")).casefold()
    inferred = next((item for item, pattern in NODE_PATTERNS.items() if re.search(pattern, text)), None)
    method = override or inferred or goal_profile["default_method"]
    if method == "training" and "running" not in goal_profile.get("domains", [goal_profile["domain"]]):
        method = "example"
    label, action, evidence, exit_criterion = METHODS[method]
    scaffold = "先读例子并尝试一次，再独立提交。" if goal_profile["support"] == "guided" else "先独立完成，按反馈补查前置。"
    return {"node_code": node["code"], "method": method, "label": label, "prerequisites": node.get("requires", []),
            "support": goal_profile["support"], "reason": "根据此能力点的任务特征选择。" if inferred else "根据学习目标选择。",
            "steps": [scaffold, action, "读取反馈并自行决定是否再试。"], "evidence": evidence,
            "exit_criterion": exit_criterion, "suggested_attempts": 2,
            "execution": "manual_record" if method in ("training", "code") else "guided_submission"}


def strategies(store, sid, goal, nodes):
    goal_profile = profile(goal)
    overrides = {}
    for row in store.main.execute("SELECT body FROM eval WHERE session_id=? AND kind='node_method' ORDER BY rowid", (sid,)):
        value = _load(row[0], {})
        overrides[value["node_code"]] = value
    result = {}
    for node in nodes:
        saved = overrides.get(node["code"], {})
        method = saved.get("method") if saved.get("identity") == _identity(node) else None
        result[node["code"]] = strategy(goal_profile, node, method)
    return result


def _identity(node):
    return [*node_identity(node)[:3], sorted(node.get("requires", []))]


def change_method(store, sid, node, method, goal, path_id=None):
    if method not in METHODS or (method == "training" and "running" not in profile(goal)["domains"]):
        raise ToolError("E_SCHEMA", "此学习方法不适用于当前领域")
    before = strategies(store, sid, goal, [node])[node["code"]]["method"]
    if before == method:
        return {**strategy(profile(goal), node, method), "archived_tasks": 0}
    event = store._insert_eval(sid, "node_method", {"path_id": path_id, "node_code": node["code"],
                              "identity": _identity(node), "method": method})
    archived = store.main.execute("UPDATE task SET state='archived' WHERE session_id=? AND node_code=? AND state='pending'",
                                  (sid, node["code"])).rowcount
    return {**strategy(profile(goal), node, method), "revision_id": event["eval_id"], "archived_tasks": archived}


def latest_research(store, sid, path_id):
    row = store.main.execute(
        "SELECT body FROM eval WHERE session_id=? AND kind='domain_research' ORDER BY rowid DESC LIMIT 1", (sid,)
    ).fetchone()
    if not row:
        return None
    result = _load(row[0], {})
    return {**result, "historical": True} if result.get("path_id") not in (None, path_id) else result


def research_excerpts(store, sid, path_id, goal=None):
    result = latest_research(store, sid, path_id)
    if not result or result.get("historical") or (goal is not None and result.get("goal") != goal["terminal"]):
        return {}
    return {key: [{field: source[field] for field in ("title", "locator", "excerpt", "checked_at") if field in source}
                  for source in track["sources"] if source["status"] == "direct_read"]
            for key, track in result["tracks"].items()}
