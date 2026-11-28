# -*- coding: utf-8 -*-
"""运行固定的 SQL 学习示例并生成记录。
使用 --root 与 --out 可隔离演示数据库和记录路径。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

import cards  # noqa: E402

NODES = [
    {"code": "n01", "name": "查清单表", "desc": "能写出带条件、排序、分页的单表查询",
     "weight": 0.2, "hours": 3, "requires": [], "evidence_type": "score", "band": "B1"},
    {"code": "n02", "name": "聚合与分组", "desc": "group by / having 用得对",
     "weight": 0.25, "hours": 4, "requires": ["n01"], "evidence_type": "score", "band": "B1"},
    {"code": "n03", "name": "两表连接", "desc": "能判断用 inner 还是 left",
     "weight": 0.3, "hours": 5, "requires": ["n02"], "evidence_type": "score", "band": "B2"},
    {"code": "n04", "name": "子查询与 CTE", "desc": "能把复杂条件拆成两步",
     "weight": 0.25, "hours": 4, "requires": ["n03"], "evidence_type": "demo", "band": "B3"},
]
EDGES = [["n01", "n02"], ["n02", "n03"], ["n03", "n04"]]


def gate_measure(tag):
    return {
        "checks": [
            {"id": tag, "kind": "fields", "fields": ["row", "verdict"], "n_min": 4},
            {"id": "no_fatal", "kind": "hard_fail", "metric": "fatal_errors",
             "op": "==", "value": 0, "detect": "查询里有会改数据的语句（delete/update/insert）就判不过"},
        ],
        "pass_if": "all(primary)",
        "resample": {"seed": "auto", "n": 2},
    }


BANDS = [
    {"code": "B1", "name": "地基", "nodes": ["n01", "n02"], "hours": 7, "n_tasks": 4, "samples": 4,
     "gate": {"type": "score", "threshold": 80, "measure": gate_measure("filter_sort")}},
    {"code": "B2", "name": "主干", "nodes": ["n03"], "hours": 5, "n_tasks": 4, "samples": 4,
     "gate": {"type": "score", "threshold": 80, "measure": gate_measure("join_result")}},
    {"code": "B3", "name": "冲刺", "nodes": ["n04"], "hours": 4, "n_tasks": 4, "samples": 4,
     "gate": {"type": "demo", "threshold": 80, "measure": gate_measure("cte_result")}},
]


class Client:
    def __init__(self, root):
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py"), "--root", str(root)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1, env=env)
        self.seq = 0
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                                         "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                                                    "clientInfo": {"name": "example", "version": "1"}}}) + "\n")
        self.proc.stdin.flush()
        if "result" not in json.loads(self.proc.stdout.readline()):
            raise RuntimeError("MCP 初始化失败")
        self.proc.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.proc.stdin.flush()

    def call(self, name, args):
        self.seq += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.seq, "method": "tools/call",
                                          "params": {"name": name, "arguments": args}},
                                         ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("服务无响应：\n" + self.proc.stderr.read())
        res = json.loads(line)["result"]
        data = json.loads(res["content"][0]["text"])
        if res.get("isError"):
            raise RuntimeError("%s 出错：%s" % (name, data))
        return data

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="两周练熟 SQL 多表查询")
    ap.add_argument("--goal", default="两周内，能独立写出多表连接的查询，正确率 80%")
    ap.add_argument("--minutes", type=int, default=30)
    ap.add_argument("--out", default="")
    ap.add_argument("--root", type=Path, default=ROOT, help="演示的数据根目录")
    args = ap.parse_args()

    buf = []

    def say(text=""):
        buf.append(text)
        print(text)

    cli = Client(args.root)
    try:
        say("# 实际运行记录 · %s" % datetime.now().strftime("%Y-%m-%d %H:%M"))
        say()
        say("目标：%s" % args.goal)
        say()
        sid = cli.call("session_open", {"title": args.title, "raw_goal": args.goal})["session_id"]
        g = cli.call("goal_confirm", {"session_id": sid, "terminal": "多表查询正确率 80%",
                                      "deadline": "两周后", "hours_week": 8,
                                      "baseline": "演示假设：会 SELECT 和 WHERE，尚未独立写 JOIN",
                                      "success_backup": "能独立写出来、不查答案"})
        say("## A 立项（阶段 %s）" % g["stage"])
        say()
        say(cards.render(cards.goal_receipt(
            listened=args.goal,
            confirm=["终点是正确率还是能独立写出来", "两周是自然日还是工作日", "每周 8 小时够不够"],
            defaults=["每次 30 分钟", "题库优先用你手上的", "不追窗口函数"])))
        say()

        cli.call("term_upsert", {"session_id": sid, "term": "多表连接",
                                 "senses": [{"label": "JOIN 语法", "def": "两张表按条件拼起来"},
                                            {"label": "业务上的关联查询", "def": "跨表取字段出报表"}],
                                 "chosen": "JOIN 语法", "basis": ["目标里说的是「写查询」"]})
        n = cli.call("note_upsert", {"session_id": sid, "kind": "brief",
                                     "body_md": "## 高手怎么定义\n能独立判断该用哪种连接，不看答案写对。\n"
                                                "## 主流路线\n按语法练 / 按业务题练。\n## 常见坑\ninner 和 left 混用。",
                                     "sources": ["教程目录", "练习题集"]})
        say("## B 侦察（阶段 %s）" % n["stage"])
        say()
        say(cards.render(cards.domain_brief(
            definition="不看答案能独立写出连接查询，且能说清为什么用这种连接。",
            routes=["按语法点逐个练", "按业务题倒推语法"],
            pitfalls=["inner / left 混用", "连接条件写进 where", "不看执行计划瞎优化"],
            route_pick="按业务题倒推：先写出来，再回补语法点。")))
        say()

        cli.call("research_log", {"session_id": sid, "question": "SQL 示例里先练哪些能力",
                                  "findings": ["先做筛选与聚合，再做连接和子查询"],
                                  "sources": ["随脚本提供的 SQL 演示题与参考答案"],
                                  "decision": "按固定演示数据运行，未做外部调研"})
        cli.call("map_upsert", {"session_id": sid, "nodes": NODES, "edges": EDGES})
        gate = cli.call("gate_record", {"session_id": sid, "stage": "C",
                                        "dims": {"measurable": 4, "feasible": 3,
                                                 "evidence": 3, "prereq": 4, "risk": 4},
                                        "reasons": {"feasible": "每周 8 小时要覆盖 4 个点，偏紧",
                                                    "evidence": "练习题集没确认有答案"},
                                        "risks": ["练习题可能没有标准答案", "第二周会出差"]})
        spec = {
            "version": "1.0", "session_id": sid,
            "goal": {"terminal": "多表查询正确率 80%", "deadline": "两周后", "hours_week": 8},
            "nodes": NODES, "edges": EDGES, "bands": BANDS,
            "resources": [{"id": "r01", "title": "SQL 基础教程（连接章节）", "kind": "course",
                           "tier": "secondary", "nodes": ["n01", "n02", "n03"], "confidence": 0.7}],
            "schedule": {"weeks": 2, "hours_week": 8},
        }
        p = cli.call("path_compile", {"session_id": sid, "spec": spec})
        say("## C 方案（阶段 %s，闸门均分 %s，不判定）" % (p["stage"], gate["avg"]))
        say()
        say(cards.render(cards.path_plan(spec, {"avg": gate["avg"],
                                                "risks": ["练习题可能没有标准答案", "第二周会出差"]})))
        say()

        t1 = cli.call("task_add", {"session_id": sid, "node_code": "n01",
                              "prompt": "查 2024 年之后入职、按部门倒序的员工",
                              "ref_answer": "SELECT * FROM emp WHERE hired>'2024-01-01' ORDER BY dept DESC;",
                              "hints": ["先想过滤条件放哪个子句", "再看排序写在哪"]})
        t2 = cli.call("task_add", {"session_id": sid, "node_code": "n03",
                                   "prompt": "每个部门的人数，没有人的部门也要出现",
                                   "ref_answer": "SELECT d.name, COUNT(e.id) FROM dept d LEFT JOIN emp e ON e.dept_id=d.id GROUP BY d.name;",
                                   "hints": ["想清楚「没人也要出现」对应哪种连接", "count 该数哪个字段"]})
        day = cli.call("day_start", {"session_id": sid, "minutes": args.minutes})
        say("## D 日常 · 今日任务（每题约 %s 分钟）" % day.get("per_task_minutes"))
        say()
        say(cards.render(day["card"]))
        say()

        f1 = cli.call("finish", {"task_id": t1["task_id"], "result": "ok", "elapsed_s": 260})
        say("第一题自己写出来了：%s。" % f1["verdict"])
        say()
        h = cli.call("hint_next", {"task_id": t2["task_id"]})
        say("用户：这个「没人也要出现」不太确定。")
        say()
        say("系统（%s）：%s" % (h["label"], h["text"]))
        say()
        f2 = cli.call("finish", {"task_id": t2["task_id"], "result": "ok", "elapsed_s": 420})
        say("结算：%s（提示级 %s）" % (f2["verdict"], f2["hint_level"]))
        say()
        exp = cli.call("explain", {"task_id": t2["task_id"]})
        say("解析：%s" % exp["answer"])
        say()

        week = cli.call("week_report", {"session_id": sid})
        say("## E 复盘")
        say()
        say(cards.render(week["card"]))
        say()

        bg = cli.call("band_gate", {"session_id": sid})
        say("## F 过关（当前带 %s，待过节点：%s）" % (bg["band"]["name"], bg["remaining_names"]))
        say()
        say(cards.render(bg["card"]))
        say()

        grad = cli.call("graduation", {"session_id": sid, "preview": not bg["complete"]})
        say("## " + ("结课预览" if grad["preview"] else "G 收口"))
        say()
        say(cards.render(grad["card"]))
        say()

        say("---")
        say("会话 %s，数据库路径 %s。" % (sid, args.root / "data" / "study.db"))
    finally:
        cli.close()

    out = Path(args.out) if args.out else ROOT / "docs" / ("RUN-%s.md" % datetime.now().strftime("%Y%m%d-%H%M"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(buf) + "\n", encoding="utf-8")
    print("\n记录已写入：%s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
