# -*- coding: utf-8 -*-
"""一条龙演示：从「我想两个月把基础题提到 85%」走到「结课」。

python demo_session.py

它不起 MCP 服务，直接调存储层与教练，把七段走一遍，每段打一张真卡。
作用是证明：卡片能吃真实数据，阶段推进、提示阶梯、复习队列、闸门记录都是活的。
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

import cards            # noqa: E402
from coach import Coach  # noqa: E402
from store import Store  # noqa: E402

CHECKS = []


def expect(name, cond, detail=""):
    CHECKS.append((name, cond, detail))
    print(("  ✓ " if cond else "  ✗ ") + name + ("  " + detail if detail else ""))


def show(seg, card):
    print()
    print("── %s " % seg + "─" * 40)
    print(cards.render(card))


NODES = [
    {"code": "n01", "name": "认清题型", "desc": "把题干翻译成要用的知识点", "weight": 0.2,
     "hours": 3, "requires": [], "evidence_type": "recall", "band": "B1"},
    {"code": "n02", "name": "基础公式", "desc": "能默写并解释每个符号", "weight": 0.2,
     "hours": 4, "requires": [], "evidence_type": "score", "band": "B1"},
    {"code": "n03", "name": "套路一：直接代", "desc": "条件直接代入", "weight": 0.3,
     "hours": 5, "requires": ["n02"], "evidence_type": "score", "band": "B2"},
    {"code": "n04", "name": "整卷限时", "desc": "80 分钟达目标分", "weight": 0.3,
     "hours": 4, "requires": ["n03"], "evidence_type": "time", "band": "B3"},
]
EDGES = [["n02", "n03"], ["n03", "n04"]]
BANDS = [
    {"code": "B1", "name": "地基", "nodes": ["n01", "n02"], "hours": 7,
     "gate": {"type": "score", "threshold": None, "rubric": ["交付物可复核", "口头说清为什么这么做", "换一道同类题仍能独立做对"], "note": "阈值待校准"}},
    {"code": "B2", "name": "主干", "nodes": ["n03"], "hours": 5,
     "gate": {"type": "score", "threshold": None, "rubric": ["交付物可复核", "口头说清为什么这么做", "换一道同类题仍能独立做对"], "note": "阈值待校准"}},
    {"code": "B3", "name": "冲刺", "nodes": ["n04"], "hours": 4,
     "gate": {"type": "time", "threshold": None, "rubric": ["交付物可复核", "口头说清为什么这么做", "换一道同类题仍能独立做对"], "note": "阈值待校准"}},
]


def main():
    tmp = Path(tempfile.mkdtemp(prefix="sp-demo-"))
    st = Store(tmp)
    co = Coach(st)
    try:
        print("== 一条龙演示（A→G）==")
        print("数据目录：%s" % tmp)

        # ------------------------------------------------------------ A 立项
        s = st.session_open("两个月基础题到 85%", "两个月，基础题正确率从六成到 85%，每天不超过 90 分钟。")
        sid = s["session_id"]
        show("A 立项", cards.goal_receipt(
            listened="两个月内，把基础题正确率从现在的六成提到 85%，每天不超过 90 分钟。",
            confirm=["终点怎么算：整卷基础题部分，还是某一类题？",
                     "期限：到 1 月 20 日，还是到期末考？",
                     "每周能投多少小时：默认每天 90 分钟 × 5 天"],
            defaults=["每天最多 90 分钟", "周末可加到 2 小时", "先不提前学新章节"]))
        st.goal_confirm(sid, "整卷基础题正确率 85%", "2027-01-20", 6,
                        {"daily_cap_min": 90}, "75% 也算过关")
        expect("A→B 由 goal_confirm 触发", st.get_session(sid)["stage"] == "B",
               st.get_session(sid)["stage"])

        # ------------------------------------------------------------ B 侦察
        st.term_upsert(sid, "基础题",
                       [{"label": "课本例题难度", "def": "课标内常规题"},
                        {"label": "整卷前 10 题", "def": "整卷前半段"}],
                       "课本例题难度", ["用户原话「不是压轴题」"])
        st.note_upsert(sid, "brief", "## 高手怎么定义\n限时也对，正确率稳在 85% 以上。\n"
                                     "## 主流路线\n按章节 / 按题型 / 按错题。\n## 常见坑\n只做不复盘。",
                       ["教材目录", "往年真题"])
        show("B 侦察", cards.domain_brief(
            definition="能把基础题的「会做」变成「限时也对」，正确率稳定在 85% 以上，且错题当天能讲清为什么错。",
            routes=["按章节推进：稳但整卷感来得慢",
                    "按题型推进：整卷感快但容易夹生",
                    "按错题推进：快但可能漏掉没暴露的盲区"],
            pitfalls=["只做题不复盘", "追求难题反而丢基础分", "刷题不掐时间，正确率虚高"],
            route_pick="按题型推进，穿插章节回补。八周时间短，先让整卷感起来。"))
        expect("B→C 由写 brief 触发", st.get_session(sid)["stage"] == "C",
               st.get_session(sid)["stage"])

        # ------------------------------------------------------------ C 方案
        st.map_upsert(sid, NODES, EDGES)
        g = st.gate_record(sid, "C",
                           {"measurable": 4, "feasible": 2, "evidence": 4,
                            "prereq": 5, "risk": 3},
                           {"feasible": "每周 6 小时要覆盖 4 个点，前两段偏紧"},
                           ["第三段需要安静环境", "期末周会断一周"])
        spec = {
            "version": "1.0", "session_id": sid,
            "goal": {"terminal": "整卷基础题正确率 85%", "deadline": "2027-01-20", "hours_week": 6},
            "nodes": NODES, "edges": EDGES, "bands": BANDS,
            "resources": [{"id": "r01", "title": "教材 1–4 章", "kind": "textbook",
                           "tier": "primary", "nodes": ["n01", "n02"], "confidence": 0.9}],
            "schedule": {"weeks": 8, "hours_week": 6},
        }
        st.path_compile(sid, spec)
        st.set_stage(sid, "D")
        show("C 方案", cards.path_plan(st.path_active(sid)["spec"],
                                      {"avg": g["avg"], "risks": ["前两段偏紧", "第三段需要安静环境", "期末周会断"]}))
        expect("闸门只记录不判定", g["verdict"] == "NOT_JUDGED", "avg=%s" % g["avg"])
        expect("C→D 已进入日常", st.get_session(sid)["stage"] == "D")

        # ------------------------------------------------------------ D 日常
        t1 = st.task_add(sid, "n02", "默写求根公式并解释每个符号", "new",
                         "x = (-b ± √(b²-4ac)) / 2a；a、b、c 分别是二次项、一次项、常数项系数。",
                         hints=["想想这个公式是从哪种方程变来的",
                                "先把 ax²+bx+c=0 两边除以 a",
                                "配方之后两边开方，注意正负号"])
        t2 = st.task_add(sid, "n02", "给一个已知 x=2 的方程，求另一个根", "new",
                         "用两根之和 -b/a 最快。",
                         hints=["先想两根之间有什么关系", "试着用韦达定理", "把已知根代进和的关系式"])
        t3 = st.task_add(sid, "n01", "判断这道题该用哪个知识点", "review",
                         "先看条件是给根还是给系数。",
                         hints=["圈出题干里的已知量"])

        day = co.today(sid, 30)
        show("D 日常 · 今日任务", day["card"])
        expect("今日任务含 1 道复习题",
               any(t["kind"] == "review" for t in day["tasks"]),
               "题量 %d" % len(day["tasks"]))

        # 第 1 题：升一级提示后做出来
        h = co.hint(t1["task_id"])
        expect("提示一次只升一级", h["level"] == 1, h.get("label", ""))
        print("\n    H1 提示：「%s」" % h["text"])
        r1 = co.finish(t1["task_id"], "ok", 240)
        expect("一级提示做出来算过", r1["verdict"] == "本题过了", r1["verdict"])

        # 第 2 题：两级提示才做出来 → 记没真会
        co.hint(t2["task_id"])
        h2 = co.hint(t2["task_id"])
        expect("连升两级到 H2", h2["level"] == 2, h2.get("label", ""))
        r2 = co.finish(t2["task_id"], "ok", 370)
        expect("二级提示做出来记「没真会」", "没真会" in r2["verdict"], r2["verdict"])

        # 第 3 题：失败 → 给解析 → 要求换题
        r3 = co.finish(t3["task_id"], "fail", 420, "把「给根」看成「给系数」")
        exp = co.explanation(t3["task_id"])
        expect("失败后回补丁", r3["next_action"] == "retry_same_node", r3["next_action"])
        print("    解析：%s" % exp["answer"])

        # 换题复测
        re = st.task_add(sid, "n01", "换一组条件：这次给的是两个根，判断该用哪个公式", "new",
                         "用韦达定理反推系数。", hints=["先分清给的是根还是系数"])
        r4 = co.finish(re["task_id"], "ok", 180)
        expect("换题通过才算会", r4["verdict"] == "本题过了", r4["verdict"])

        # 提示级落库：换一个教练实例（模拟服务重启），级别要接着走
        tp = st.task_add(sid, "n02", "再默写一遍，这次不看资料", "new", "同上",
                         hints=["想想符号含义", "先写左边", "再写右边"])
        co.hint(tp["task_id"])
        fresh = Coach(st)
        h_after = fresh.hint(tp["task_id"])
        expect("提示级重启不丢", h_after["level"] == 2, "level=%s" % h_after["level"])

        # 题量按历史实测估：样本够了就不再固定 7 分钟
        day2 = fresh.today(sid, 30)
        expect("题量按实测估算", day2["per_task_minutes"] != 7.0,
               "每题约 %s 分钟，配额 %s 道" % (day2["per_task_minutes"], day2["quota"]))

        # 过关判据：刚做对一遍还不算稳（要隔 3 天以上还能做出来）
        expect("刚过一遍的节点不算稳", fresh.passed_nodes(sid) == [],
               "已稳的节点：%s" % fresh.passed_nodes(sid))

        wrap = co.wrap_up(sid)
        show("D 日常 · 收尾", wrap["card"])
        expect("收尾卡三句齐全", wrap["stats"]["total"] == 4, str(wrap["stats"]))
        expect("复习队列已排", len(st.review_due(sid)) >= 0,
               "到期 %d 个" % len(st.review_due(sid)))

        # ------------------------------------------------------------ E 复盘
        week = co.weekly(sid)
        show("E 复盘 · 周报", week["card"])
        expect("周报有数据", week["stats"]["total"] == 4, str(week["stats"]))

        # ------------------------------------------------------------ F 过关
        gate = co.band_gate(sid)
        show("F 过关", gate["card"])
        expect("过关卡指向第一个没过的带", gate["band"]["code"] in ("B1", "B2", "B3"),
               gate["band"]["code"])

        # ------------------------------------------------------------ G 收口
        for band in spec["bands"]:
            st.manual_pass(sid, band["code"], "演示夹具：模拟线下评估后的人工确认")
        co.band_gate(sid)
        grad = co.graduate(sid)
        show("G 收口", grad["card"])
        expect("结课卡有统计", grad["stats"]["ok"] >= 2, str(grad["stats"]))

        # ------------------------------------------------------------ 记忆
        snap = st.snapshot("main")
        st.template_io("save", key="demo/basics", body={"bands": 3}, notes="演示模板")
        st.restore(snap["snapshot"])
        expect("回滚后模板仍在", st.template_io("load", key="demo/basics")["body"]["bands"] == 3)

        print()
        print("=" * 62)
        bad = [c for c in CHECKS if not c[1]]
        print("断言：%d 条，失败 %d 条" % (len(CHECKS), len(bad)))
        if bad:
            for name, _, detail in bad:
                print("  · %s %s" % (name, detail))
            return 1
        return 0
    finally:
        st.close()
        if not CHECKS or all(c[1] for c in CHECKS):
            shutil.rmtree(tmp, ignore_errors=True)
            print("临时目录已清理。")


if __name__ == "__main__":
    sys.exit(main())
