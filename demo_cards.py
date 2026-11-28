# -*- coding: utf-8 -*-
"""把八张卡按七段顺序渲染一遍，看看文案顺不顺、字段够不够。

python demo_cards.py
不改数据，只读 schema 做校验，然后把文本打出来。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

import cards  # noqa: E402

SPEC = {
    "version": "1.0", "session_id": "s_demo",
    "goal": {"terminal": "基础题正确率 85%", "deadline": "2027-01-20", "hours_week": 6},
    "nodes": [
        {"code": "n01", "name": "认清题型", "hours": 3, "band": "B1", "requires": []},
        {"code": "n02", "name": "基础公式", "hours": 4, "band": "B1", "requires": []},
        {"code": "n03", "name": "套路一：直接代", "hours": 5, "band": "B2", "requires": ["n02"]},
        {"code": "n04", "name": "套路二：先变形", "hours": 4, "band": "B2", "requires": ["n03"]},
        {"code": "n05", "name": "整卷限时", "hours": 4, "band": "B3", "requires": ["n04"]},
    ],
    "bands": [
        {"code": "B1", "name": "地基", "nodes": ["n01", "n02"], "hours": 7,
         "gate": {"type": "score", "threshold": None}},
        {"code": "B2", "name": "主干", "nodes": ["n03", "n04"], "hours": 9,
         "gate": {"type": "score", "threshold": None}},
        {"code": "B3", "name": "冲刺", "nodes": ["n05"], "hours": 4,
         "gate": {"type": "time", "threshold": None}},
    ],
    "resources": [],
    "schedule": {"weeks": 8, "hours_week": 6},
}

GATE = {"avg": 3.4,
        "risks": ["前两段偏紧：每周 6 小时要覆盖 7 个点",
                  "第三段需要安静环境",
                  "期末周基本做不了"]}

CARDS = [
    cards.goal_receipt(
        listened="两个月内，把基础题正确率从现在的大概六成提到 85%；每天不超过 90 分钟。",
        confirm=["终点怎么算：85% 指的是整卷基础题部分，还是某一类题？",
                 "期限：两个月是到 1 月 20 日，还是到期末考？",
                 "每周能投多少小时：默认按每天 90 分钟 × 5 天算，对吗？"],
        defaults=["每天最多 90 分钟", "周末可加到 2 小时", "先不考虑提前学新章节"]),
    cards.domain_brief(
        definition="能把基础题的「会做」变成「限时也对」，正确率稳定在 85% 以上，且错题能在当天讲清为什么错。",
        routes=["按章节推进：一章一章刷，基础稳但整卷感来得慢",
                "按题型推进：先扫题型再回补章节，整卷感来得快但容易夹生",
                "按错题推进：只补错的，快但可能漏掉没暴露的盲区"],
        pitfalls=["只做题不复盘，错的还是错",
                  "追求难题，基础题反而在考场上丢分",
                  "刷题不掐时间，正确率虚高"],
        route_pick="按题型推进，穿插章节回补。理由：八周时间短，先让整卷感起来，漏洞后面用错题回补。"),
    cards.path_plan(SPEC, GATE),
    cards.daily_task(
        tasks=[{"kind": "new", "node_code": "n02", "prompt": "默写求根公式并解释每个符号"},
               {"kind": "new", "node_code": "n02", "prompt": "两道给条件直接代的题"},
               {"kind": "review", "node_code": "n01", "prompt": "上次错的读图题，换一组数字"}],
        minutes=30, focus="基础公式（n02）：先默写，再应用",
        node_names={n["code"]: n["name"] for n in SPEC["nodes"]}),
    cards.wrap_up(
        learned="求根公式能默写出来了；条件直接代的三道题里对了两道，第三道漏了判别式。",
        gaps="漏判别式这一类错误出现了两次，明天先补这个。",
        tomorrow="明天第一题：给你一个不含判别式的式子，先判断根的情况再解。",
        hints=1),
    cards.weekly_review(
        done_rate="计划 5 次，完成 4 次（未完成那次是周三加班）。",
        hint_mix="8 道题里 5 道独立完成，2 道用到 H1，1 道用到 H3。",
        weak=["判别式漏判（出现 3 次）", "整卷前 10 题用时超标（平均 22 分钟，目标 15）"],
        advice="下周把「判别式」单独拉一个 20 分钟专题；整卷限时先练前 10 题，不练整套。"),
    cards.gate_run(
        band={"name": "地基", "nodes": ["n01", "n02"]},
        items=["5 道基础题，限时 25 分钟", "口头讲清一道错题为什么错"],
        rules=["不查资料", "一次机会", "做完等判分，不提前问答案"]),
    cards.graduation(
        result="整卷基础题正确率 87%，超过目标 85%；八周里完成 31 次练习。",
        evidence=["三次整卷：72% → 80% → 87%", "错题本：24 条，已消 21 条", "判别式专项：从 3 次错到 0 次"],
        review="最费劲的是第三段（限时）。真正起作用的不是刷题量，是每次错题讲清为什么错。"),
]


def main():
    print("== 八张卡渲染演示 ==")
    print()
    for i, card in enumerate(CARDS, 1):
        text = cards.render(card)
        print(text)
        if i < len(CARDS):
            print()
            print()

    print()
    print("─" * 60)
    print("共渲染 %d 张卡，全部通过 card.schema.json 校验。" % len(CARDS))

    # 再验一次 schema，防止构造器绕过 check
    for card in CARDS:
        cards.check(card)
    print("复检：8/8 合规。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
