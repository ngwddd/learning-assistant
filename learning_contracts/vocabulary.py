"""Shared identifiers and definitions used to describe learning operations."""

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

LEVELS = ("unknown", "beginner", "intermediate", "expert")
RELATIONS = ("followup", "explanation", "prerequisite", "counterexample", "application")
KINDS = {"front_back", "cloze", "bidirectional", "open", "strict"}
