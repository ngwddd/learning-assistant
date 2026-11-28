# -*- coding: utf-8 -*-
"""八张卡：先 JSON，再渲染成文本。

原则：
1. 内容层只产出 JSON（可以给界面用，也可以给文本用）；
2. 文本渲染是其中一种实现，换界面时只换渲染层；
3. 渲染顺序固定：标题 → 字段 → 你可以 → 下一步，不许临时加戏。
"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RULE_WIDTH = 34
WRAP = 60


def _char_cells(ch: str) -> int:
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def _cells(text: str) -> int:
    return sum(_char_cells(ch) for ch in text)


NO_START = "。，、；：！？）」』】〉》”’%…—～"


def _wrap(text: str, width: int = WRAP, first: str = "", cont: str = "") -> list:
    """按显示宽度折行：CJK 算 2，其他算 1。续行用 cont 缩进，不重复项目符号。
    收尾标点不允许出现在行首（宁可这一行多出一个字）。"""
    out, cur = [], first
    cur_w = _cells(first)
    for ch in text:
        w = _char_cells(ch)
        if cur_w + w > width and ch not in NO_START:
            out.append(cur)
            cur, cur_w = cont, _cells(cont)
        cur += ch
        cur_w += w
    out.append(cur)
    return out


def render(card: dict) -> str:
    """把一张卡渲染成给人读的文本。"""
    title = card.get("title") or CARD_TITLES.get(card.get("card", ""), "卡片")
    meta = card.get("meta", "")
    head = "【%s】" % title + ("  " + meta if meta else "")

    lines = [head, "─" * RULE_WIDTH]
    for field in card.get("fields", []):
        label = field.get("label", "")
        value = field.get("value", "")
        kind = field.get("kind", "text")
        if kind == "list":
            items = value if isinstance(value, list) else str(value).splitlines()
            lines.append("%s：" % label)
            for item in items:
                lines.extend(_wrap(str(item), WRAP, "  · ", "    "))
        elif kind == "badge":
            lines.append("%s：%s" % (label, value))
        else:
            lines.extend(_wrap("%s：%s" % (label, value), WRAP, "", "  "))
    lines.append("─" * RULE_WIDTH)

    actions = card.get("actions") or ["看完就行"]
    lines.extend(_wrap("你可以：" + "，或者".join(actions), WRAP, "", "  "))
    if card.get("next_hint"):
        lines.extend(_wrap("下一步：" + card["next_hint"], WRAP, "", "  "))
    return "\n".join(lines)

CARD_TITLES = {
    "goal_receipt": "目标回执卡",
    "domain_brief": "领域简报卡",
    "path_plan": "路径方案卡",
    "daily_task": "今日任务卡",
    "wrap_up": "收尾卡",
    "weekly_review": "周报卡",
    "gate_run": "过关卡",
    "graduation": "结课卡",
}


# ---------------------------------------------------------------------------
def check(card: dict) -> dict:
    """用 card.schema.json 校验，失败直接抛 SchemaError。"""
    from validate import check as vcheck
    schema = json.loads((ROOT / "schema" / "card.schema.json").read_text(encoding="utf-8"))
    vcheck(card, schema)
    return card


# ---------------------------------------------------------------------------
# 八张卡的构造器
# ---------------------------------------------------------------------------
def goal_receipt(listened: str, confirm: list, defaults: list, next_hint: str = "") -> dict:
    return check({
        "version": "1.0", "card": "goal_receipt",
        "title": "目标回执卡", "meta": "一次 · 5 分钟",
        "fields": [
            {"label": "我听到的是", "value": listened},
            {"label": "要你确认", "value": confirm, "kind": "list"},
            {"label": "其余我按默认", "value": defaults, "kind": "list"},
        ],
        "actions": ["哪句不对就改哪句", "回一个「对」也行"],
        "next_hint": next_hint or "你确认后我就去查这行的门道，大约两三分钟。",
    })


def domain_brief(definition: str, routes: list, pitfalls: list, route_pick: str,
                 next_hint: str = "") -> dict:
    return check({
        "version": "1.0", "card": "domain_brief",
        "title": "领域简报卡", "meta": "你等着就行",
        "fields": [
            {"label": "这行的高手怎么定义", "value": definition},
            {"label": "现在主流几条路", "value": routes, "kind": "list"},
            {"label": "常见的坑", "value": pitfalls, "kind": "list"},
            {"label": "我打算走这条", "value": route_pick},
        ],
        "actions": ["有不对的直接说", "没问题就回「继续」"],
        "next_hint": next_hint or "确认后我开始拆能力点、排阶段，大概十分钟。",
    })


def path_plan(spec: dict, gate: dict, next_hint: str = "") -> dict:
    nodes = spec.get("nodes", [])
    bands = spec.get("bands", [])
    names = {n.get("code"): n.get("name", n.get("code")) for n in nodes}
    total_hours = round(sum(float(b.get("hours", 0)) for b in bands), 2)
    band_lines = []
    for b in bands:
        band_lines.append("%s（%d 个点，约 %s 小时）：%s"
                          % (b.get("name", b.get("code")),
                             len(b.get("nodes", [])),
                             _trim(b.get("hours", 0)),
                             "、".join(names.get(c, c) for c in b.get("nodes", []))))
    launch = spec.get("launch")
    if launch:
        band_lines = ["%s。阶段检查：%s" % (line, band["gate"]["note"])
                      for line, band in zip(band_lines, bands)]
    risks = gate.get("risks") or []
    time_plan = (launch or {}).get("time_plan")
    guideline = (launch or {}).get("guideline_basis")
    details = []
    if time_plan and "estimated_sessions" in time_plan:
        count = time_plan["estimated_sessions"]
        pace = time_plan["sessions_per_week"]
        minutes = time_plan.get("estimated_sitting_minutes", time_plan["session_minutes"])
        rhythm = "每 %s 周约 1 次" % _trim(round(1 / pace, 1)) if pace < 1 else "每周约 %s 次" % _trim(pace)
        details.append({"label": "学习节奏", "value": "大约 %d 次课。可以按%s安排，每次约 %d 分钟。"
                         % (count, rhythm, minutes)})
        details.append({"label": "第一课", "value": "讲解和首练共约 %d 分钟，可分开完成。"
                         % time_plan["first_work_minutes"]})
    sources = [item["title"] for item in spec.get("resources", [])]
    if sources:
        details.append({"label": "学习资料", "value": sources, "kind": "list"})
    if guideline:
        details.append({"label": "依据版本", "value": "%s %s（%s 核对）"
                         % (guideline["title"], guideline["edition"], guideline["as_of"])})
    schedule = spec.get("schedule") or {}
    total = "净学习约 %s 小时" % _trim(total_hours)
    if schedule.get("hours_week"):
        total += "。每周可用 %s 小时，按计划节奏约 %s 周" % (
            _trim(schedule["hours_week"]), _trim(schedule["weeks"]))
    return check({
        "version": "1.0", "card": "path_plan",
        "title": "路径方案卡", "meta": "一次 · 10–20 分钟",
        "fields": [
            {"label": "能力点", "value": "%d 个，按先后关系排成 %d 段" % (len(nodes), len(bands))},
            {"label": "阶段", "value": band_lines, "kind": "list"},
            {"label": "总量", "value": total},
            *details,
            {"label": "我看到的风险", "value": risks or ["暂时没有识别出明显风险"], "kind": "list"},
        ],
        "actions": ["开始第一课", "调整时间或路径"] if launch else ["接受，排第一周", "改约束（时间或终点）", "换一条路"],
        "next_hint": next_hint or "你说走，我就把第一周排出来；今天先做两道摸底题。",
    })



def _task_line(tasks, minutes, per_task=7.0):
    """汇总实际安排的题量、预计用时和复习数量。"""
    total = len(tasks)
    review = sum(1 for t in tasks if t.get("kind") == "review")
    if total == 0:
        return "今天没有安排题目"
    minutes = round(sum(t.get("est_minutes") or per_task or 7.0 for t in tasks), 1)
    head = "%d 道题，约 %g 分钟" % (total, minutes)
    if review:
        return head + "，其中 %d 道是复习题" % review
    return head + "，全是新题"


def _lesson_fields(lesson):
    new_terms = lesson.get("new_terms", [])
    fields = []
    if new_terms:
        fields.append({"label": "本课新词（%d 个）" % len(new_terms), "value": " · ".join(new_terms)})
    for card in lesson.get("cards", []):
        details = [card["oneline"], "对比：" + card["contrast"]]
        if card.get("alias"):
            details.append("别名：" + card["alias"])
        fields.append({"label": card["term"], "value": details, "kind": "list"})
    fields.append({"label": "先学 · %s（%g 分钟）" % (lesson["title"], lesson["minutes"]),
                   "value": [lesson["explanation"],
                             "示例：%s" % lesson["example"]["prompt"],
                             "解法：%s" % lesson["example"]["walkthrough"]], "kind": "list"})
    return fields


def daily_task(tasks: list, minutes: int, focus: str, node_names: dict = None, per_task: float = 7.0,
               next_hint: str = "", progress: str = "", lessons=None, time_options=None) -> dict:
    names = node_names or {}
    lessons = lessons or []
    time_options = time_options or []
    lesson_fields = [field for lesson in lessons for field in _lesson_fields(lesson)]
    lines = []
    for t in tasks:
        kind = "复习" if t.get("kind") == "review" else "新题"
        code = t.get("node_code", "")
        lines.append("%s｜%s｜%s" % (kind, names.get(code, code or "-"), t.get("prompt", "")))
    return check({
        "version": "1.0", "card": "daily_task",
        "title": "今日任务卡", "meta": "每天",
        "fields": (
            ([{"label": "进度", "value": progress}] if progress else [])
            + [
            {"label": "今天", "value": _task_line(tasks, minutes, per_task)},
            {"label": "聚焦", "value": focus},
            *lesson_fields,
            {"label": "题目", "value": lines, "kind": "list"},
        ] + ([{"label": "可选安排", "value": [item["label"] for item in time_options],
               "kind": "list"}] if time_options else [])),
        "next_tool": "lesson_get" if lessons else "hint_next" if tasks else "learning_state",
        "actions": (["阅读讲解"] if lessons else ["开始第一题"] if tasks else ["查看当前进度"])
                   + (["调整本次时间"] if time_options else []),
        "next_hint": next_hint or "你先自己做，卡住了跟我说一声，我再给方向。",
    })


def wrap_up(learned: str, gaps: str, tomorrow: str, hints: int = 0) -> dict:
    return check({
        "version": "1.0", "card": "wrap_up",
        "title": "收尾卡", "meta": "今天结束",
        "fields": [
            {"label": "今天会了什么", "value": learned},
            {"label": "还差什么", "value": gaps},
            {"label": "提示用了", "value": "%d 级（2 级及以上不算真会，已排进重测）" % hints},
            {"label": "明天做什么", "value": tomorrow},
        ],
        "actions": ["有补充就写一句", "直接结束今天"],
        "next_hint": tomorrow,
    })


def weekly_review(done_rate: str, hint_mix: str, weak: list, advice: str,
                  next_hint: str = "") -> dict:
    return check({
        "version": "1.0", "card": "weekly_review",
        "title": "周报卡", "meta": "每周一次",
        "fields": [
            {"label": "完成率", "value": done_rate},
            {"label": "提示用得怎么样", "value": hint_mix},
            {"label": "最薄弱的两处", "value": weak, "kind": "list"},
            {"label": "下周怎么办", "value": advice},
        ],
        "actions": ["同意，照这个来", "要改就只说改哪里"],
        "next_hint": next_hint or "你确认后我按新配比排下周，总量不变。",
    })


def gate_run(band: dict, items: list, rules: list, next_hint: str = "", *, complete=False,
             ready=None, review_required=False) -> dict:
    if review_required:
        actions, next_tool = ["先看学习复盘"], "week_report"
        default_hint = "先完成学习复盘，再查看结课总结。"
    elif complete:
        actions, next_tool = ["查看结课总结"], "graduation"
        default_hint = "查看结课总结。"
    elif ready is False:
        actions, next_tool = ["继续当前阶段练习"], "day_start"
        default_hint = "先完成当前能力点的练习，再做阶段检查。"
    elif ready:
        actions, next_tool = ["提交阶段检查"], "checkpoint_record"
        default_hint = "完成检查任务后，提交产物供逐项核对。"
    else:
        actions, next_tool = ["开始测评", "我想再练两天"], "band_gate"
        default_hint = "完成检查任务后，提交产物供核对。"
    return check({
        "version": "1.0", "card": "gate_run",
        "title": "过关卡", "meta": "每段结束",
        "fields": [
            {"label": "这一段", "value": "%s（%d 个能力点）" % (band.get("name"), len(band.get("nodes", [])))},
            {"label": "检查结果", "value": "所有阶段已完成检查"} if complete else
            {"label": "要过的东西", "value": items, "kind": "list"},
        ] + ([] if complete else [{"label": "规则", "value": rules, "kind": "list"}]),
        "actions": actions,
        "next_tool": next_tool,
        "next_hint": next_hint or default_hint,
    })


def graduation(result: str, evidence: list, review: str, next_hint: str = "",
               preview: bool = False) -> dict:
    return check({
        "version": "1.0", "card": "graduation",
        "title": "结课预览" if preview else "结课卡", "meta": "当前进度" if preview else "终点",
        "fields": [
            {"label": "结果", "value": result},
            {"label": "证据", "value": evidence, "kind": "list"},
            {"label": "复盘", "value": review},
            {"label": "可以往哪走", "value": "继续加难度 / 换方向 / 停一段，三个方向我都能接"},
        ],
        "actions": ["继续当前路径"] if preview else ["认这个结果", "存成模板，下次同类目标直接用"],
        "next_hint": next_hint or ("继续完成当前阶段带。" if preview else
                                  "你说存，我就去标识后写进模板库，下次同一类目标能省掉一半调研。"),
    })


def _trim(value) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    return ("%g" % num)


# ---------------------------------------------------------------------------

# 每张卡说清「下一步用哪个工具」，卡片上的按钮不再是死按钮
_CARD_TOOL = {
    "goal_receipt": "goal_confirm",
    "domain_brief": "note_upsert",
    "path_plan": "path_compile",
    "daily_task": "hint_next",
    "wrap_up": "finish",
    "weekly_review": "week_report",
    "gate_run": "band_gate",
    "graduation": "graduation",
}
for _builder, _tool in list(_CARD_TOOL.items()):
    if _builder in globals():
        _f = globals()[_builder]

        def _decorate(fn, tool):
            def inner(*a, **k):
                card = fn(*a, **k)
                if isinstance(card, dict):
                    card.setdefault("next_tool", tool)
                return card
            return inner

        globals()[_builder] = _decorate(_f, _tool)
