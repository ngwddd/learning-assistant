# -*- coding: utf-8 -*-
"""卡片测试：八张卡都能过 schema、渲染顺序固定、坏卡会被拦住。"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cards  # noqa: E402
from validate import SchemaError  # noqa: E402

SPEC = {
    "nodes": [
        {"code": "n01", "name": "认清题型", "hours": 3, "band": "B1"},
        {"code": "n02", "name": "基础公式", "hours": 4, "band": "B2"},
    ],
    "bands": [
        {"code": "B1", "name": "地基", "nodes": ["n01"], "hours": 3,
         "gate": {"type": "score"}},
        {"code": "B2", "name": "主干", "nodes": ["n02"], "hours": 4,
         "gate": {"type": "time"}},
        {"code": "B3", "name": "冲刺", "nodes": ["n01", "n02"], "hours": 2,
         "gate": {"type": "demo"}},
    ],
    "schedule": {"weeks": 8, "hours_week": 6},
}


def build_all():
    return [
        cards.goal_receipt("两个月把基础题提到 85%", ["终点口径", "期限"], ["每天 90 分钟"]),
        cards.domain_brief("限时也对", ["按章节", "按题型"], ["只做不复盘"], "按题型"),
        cards.path_plan(SPEC, {"avg": 3.6, "risks": ["前两段偏紧"]}),
        cards.daily_task([{"kind": "new", "node_code": "n01", "prompt": "判断题型"}],
                         30, "认清题型", node_names={"n01": "认清题型"}),
        cards.wrap_up("做了 3 道，对 2 道", "漏判别式", "补判别式", hints=1),
        cards.weekly_review("4 次完成 3 次", "独立 5 / H1 2", ["判别式"], "加一个专题"),
        cards.gate_run({"name": "地基", "nodes": ["n01"]}, ["5 道题"], ["不查资料"]),
        cards.graduation("87%", ["三次整卷"], "最费劲的是限时"),
    ]


class CardTest(unittest.TestCase):
    def test_eight_cards_pass_schema(self):
        all_cards = build_all()
        self.assertEqual(len(all_cards), 8)
        for card in all_cards:
            with self.subTest(card=card["card"]):
                cards.check(card)          # 不合规会抛 SchemaError

    def test_render_starts_with_title_and_ends_with_next(self):
        for card in build_all():
            text = cards.render(card)
            self.assertTrue(text.startswith("【"), text[:20])
            self.assertIn("你可以：", text)
            self.assertIn("下一步：", text)

    def test_bad_card_is_rejected(self):
        with self.assertRaises(SchemaError):
            cards.check({"version": "1.0", "card": "goal_receipt", "title": "x"})
        with self.assertRaises(SchemaError):
            cards.check({"version": "1.0", "card": "not_a_card", "title": "x",
                         "fields": [{"label": "a", "value": "b"}]})

    def test_list_field_renders_as_bullets(self):
        card = cards.weekly_review("完成 3/4", "独立 5", ["判别式", "限时"], "加专题")
        text = cards.render(card)
        self.assertIn("· 判别式", text)


if __name__ == "__main__":
    unittest.main()
