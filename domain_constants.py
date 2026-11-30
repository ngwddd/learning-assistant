"""Shared vocabulary for plans, tasks and checks."""

TASK_KINDS = ("solve", "build", "debug", "judge", "explain")

CHECK_KINDS = {
    "numeric": "从登记产物按数字规则复算",
    "recompute": "按同一套规则重算一遍，逐字段比对",
    "decision_table": "逐行给结论表，三元组全中才算这一行对",
    "cell_value": "按单元格取值比对",
    "cell_equal": "两张表逐格相等",
    "all_zero": "所有差异项都必须是 0",
    "rate": "比例类阈值（分子/分母要写清）",
    "regex_vs_db": "检索式命中集合与标准答案集合比对",
    "schema_fields": "产物字段是否齐全",
    "manual_replay": "换人按记录重跑，结果可复现",
    "hard_fail": "零容忍项，出现一次就判不过",
    "fields": "把答案拆成多个字段分别比（值 / 单位 / 修约）",
    "rubric": "按给定评分点逐条打勾",
    "timed": "限时完成且达到阈值",
}

# fields 里能拆开比的字段。value=数值本身，unit=单位，round=修约位数，
# verdict=结论，row=定位到哪一行，term=条款/术语，cite=出处，sign=正负号。
CHECK_FIELDS = ("value", "unit", "round", "verdict", "row", "term", "cite", "sign")

RESEARCH_DEPTH = {"R0": 0, "R1": 1, "R2": 2, "R3": 3}
