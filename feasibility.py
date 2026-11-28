# -*- coding: utf-8 -*-
"""目标可行性：需要多少提升 vs 文献允许多少。

从 server.py 拆出来的第一个模块（第 34 轮解耦）。
它 **不依赖** 存储、会话、MCP 框架 —— 纯输入输出，可以单独测。

拆出去的理由：这三个函数原本长在 1461 行的 server.py 里，
但它们和「工具注册 / JSON-RPC / 会话」没有任何关系。
"""

# 年提升上限（%）：按当前成绩分档，只代表「还有多少头寸」
RATE_TABLE = [
    (1500, 20.0),   # 25:00 以上：还有很大头寸
    (1200, 12.0),   # 20:00–25:00
    (1080, 8.0),    # 18:00–20:00
    (960, 5.0),     # 16:00–18:00
    (0, 3.0),       # 16:00 以内：靠近天花板
]


class BadInput(ValueError):
    """参数不合法（调用方转成 E_SCHEMA）。"""


def to_seconds(text):
    """'19:30' / '19:30.5' / 1170 → 秒。"""
    if isinstance(text, (int, float)):
        return float(text)
    text = str(text).strip()
    if ":" in text:
        parts = text.split(":")
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    try:
        return float(text)
    except ValueError:
        raise BadInput("看不懂的时间格式：%s" % text)


def annual_rate(current_sec, age=None, sex=None, training_years=None):
    """年提升上限（%）。

    成绩分档只是上限的一部分：一个 18 岁刚开练的男生，第一年能涨的幅度
    远大于练了五年的人。只看当前成绩会把这两种人算成同一类。
    """
    level = 3.0
    for floor, rate in RATE_TABLE:
        if current_sec >= floor:
            level = rate
            break
    if training_years is None:
        exp = 1.0
    elif training_years < 1:
        exp = 2.2
    elif training_years < 2:
        exp = 1.6
    elif training_years < 4:
        exp = 1.2
    else:
        exp = 0.8
    if age is None:
        age_f = 1.0
    elif age <= 25:
        age_f = 1.15
    elif age <= 35:
        age_f = 1.0
    elif age <= 50:
        age_f = 0.85
    else:
        age_f = 0.7
    # 性别系数保持 1.0：没有可靠依据的差异不写死
    sex_f = 1.0
    return round(level * exp * age_f * sex_f, 1)


def feasibility(current, target, weeks, age=None, sex=None, training_years=None):
    """返回判定字典；参数不合法抛 BadInput。"""
    cur = to_seconds(current)
    tgt = to_seconds(target)
    weeks = float(weeks)
    age = float(age) if age is not None else None
    tyears = float(training_years) if training_years is not None else None
    if cur <= 0 or tgt <= 0 or weeks <= 0:
        raise BadInput("current / target / weeks 都必须大于 0")
    if tgt >= cur:
        return {"ok": True, "verdict": "无需提升", "required_pct": 0.0,
                "expected_pct": 0.0, "weeks_needed": 0,
                "note": "目标不高于当前成绩"}

    required = (cur - tgt) / cur * 100.0
    rate = annual_rate(cur, age, sex, tyears)
    expected = rate * (weeks / 52.0)
    if weeks <= 12:
        expected = max(expected, min(10.0, required))
    ratio = required / expected if expected else 99.0

    if ratio > 2.0:
        verdict = "不现实"
    elif ratio > 1.3:
        verdict = "偏紧"
    else:
        verdict = "可行"

    weeks_needed = (required / rate) * 52 if rate else 0
    return {"ok": True, "verdict": verdict,
            "required_pct": round(required, 1),
            "expected_pct": round(expected, 1),
            "ratio": round(ratio, 2),
            "annual_rate_pct": rate,
            "weeks_given": weeks,
            "weeks_needed": int(round(weeks_needed)),
            "suggested_deadline_weeks": int(round(min(weeks_needed, 520))),
            "note": ("需要 %.1f%% 的速度提升，按每年 %.1f%% 算，%d 周只能到 %.1f%%；"
                     "目标的合理期限约 %d 周" % (required, rate, weeks, expected,
                                             round(weeks_needed))),
            "sources": ["Daniels: VDOT +1% / 4–6 周",
                        "青少年 5K 实测年 40–60 秒（20 分档）",
                        "The Running Algorithm: 前 12 周 5–10%"]}
