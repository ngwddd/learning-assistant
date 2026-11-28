# -*- coding: utf-8 -*-
"""端到端验收：起真的 MCP 服务，全程只走 JSON-RPC，把七段走完。

python e2e_mcp.py

和 demo_session.py 的区别：那个直接调存储层，这个一步都不绕过服务。
它证明的是「模型只靠工具，也能从一句话走到结课」。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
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

import cards  # noqa: E402

CHECKS = []


def restore_locally(root, snapshot):
    from contextlib import closing
    from store import Store
    with closing(Store(root)) as store, store.operation():
        return store.restore(snapshot)


def expect(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(("  ✓ " if cond else "  ✗ ") + name + ("  " + detail if detail else ""))


def show(seg, card):
    print()
    print("── %s " % seg + "─" * 38)
    print(cards.render(card))


class Client:
    def __init__(self, root):
        # 子进程显式跑 UTF-8：Windows 控制台默认 cp936 时，中文请求会被
        # surrogateescape 解成孤立代理字符，工具直接报 E_SCHEMA（与本项目无关的错误）
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py"), "--root", str(root)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1, env=env)
        self.seq = 0

    ready = False

    def rpc(self, method, params=None):
        if not self.ready and method not in ("initialize", "ping"):
            self.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                    "clientInfo": {"name": "test-client", "version": "1"}})
        self.seq += 1
        msg = {"jsonrpc": "2.0", "id": self.seq, "method": method}
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("服务无响应：\n" + self.proc.stderr.read())
        reply = json.loads(line)
        if method == "initialize" and "result" in reply:
            self.notify("notifications/initialized")
            self.ready = True
        return reply

    def notify(self, method):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.proc.stdin.flush()

    def call(self, name, args):
        reply = self.rpc("tools/call", {"name": name, "arguments": args})
        res = reply["result"]
        return res["isError"], json.loads(res["content"][0]["text"])

    def ok(self, name, args):
        err, data = self.call(name, args)
        if err:
            raise AssertionError("%s 出错：%s" % (name, data))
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


NODES = [
    {"code": "n01", "name": "认清题型", "desc": "把题干翻译成知识点", "weight": 0.2,
     "hours": 3, "requires": [], "evidence_type": "recall", "band": "B1"},
    {"code": "n02", "name": "基础公式", "desc": "能默写并解释符号", "weight": 0.2,
     "hours": 4, "requires": [], "evidence_type": "score", "band": "B1"},
    {"code": "n03", "name": "套路一", "desc": "条件直接代入", "weight": 0.3,
     "hours": 5, "requires": ["n02"], "evidence_type": "score", "band": "B2"},
    {"code": "n04", "name": "整卷限时", "desc": "80 分钟达目标分", "weight": 0.3,
     "hours": 4, "requires": ["n03"], "evidence_type": "time", "band": "B3"},
]


def gate_measure(n_tasks=4, tag="x"):
    """一扇合法的门。tag 让每带的 check id 不同：共用同一套 measure 会被引擎拒。"""
    return {
        "checks": [
            {"id": "%s_recompute" % tag, "kind": "recompute", "metric": "answer",
             "op": "fields", "fields": ["value", "unit"], "round_to": 1, "n_min": n_tasks},
            {"id": "%s_fatal" % tag, "kind": "hard_fail", "metric": "fatal_errors",
             "op": "==", "value": 0, "detect": "答案里 fatal_errors > 0 就判不过"},
        ],
        "pass_if": "all(checks)",
        "resample": {"seed": "auto", "n": 2},
    }


def main():
    tmp = Path(tempfile.mkdtemp(prefix="sp-e2e-"))
    cli = Client(tmp)
    try:
        print("== 端到端验收：全程走 MCP ==")
        print("数据目录：%s" % tmp)

        cli.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                               "clientInfo": {"name": "e2e", "version": "0"}})
        names = [t["name"] for t in cli.rpc("tools/list")["result"]["tools"]]
        print("工具：%d 个" % len(names))
        expect("工具数 42", len(names) == 42, ", ".join(sorted(names)[:6]) + " …")

        # ---------------------------------------------------------------- A
        s = cli.ok("session_open", {"title": "端到端验收", "raw_goal": "两个月基础题到 85%"})
        sid = s["session_id"]
        g = cli.ok("goal_confirm", {"session_id": sid, "terminal": "整卷基础题 85%",
                                    "deadline": "2027-01-20", "hours_week": 6, "baseline": "测试假设值",
                                    "success_backup": "75% 也算"})
        show("A 立项", cards.goal_receipt(
            listened="两个月内把基础题正确率从六成提到 85%，每天不超过 90 分钟。",
            confirm=["终点口径", "期限", "每周小时数"], defaults=["每天 90 分钟", "周末 2 小时"]))
        expect("A→B", g["stage"] == "B", g["stage"])

        # ---------------------------------------------------------------- B
        cli.ok("term_upsert", {"session_id": sid, "term": "基础题",
                               "senses": [{"label": "课本例题", "def": "课标内常规题"}],
                               "chosen": "课本例题", "basis": ["用户原话"]})
        n = cli.ok("note_upsert", {"session_id": sid, "kind": "brief",
                                   "body_md": "## 高手\n限时也对。\n## 坑\n只做不复盘。",
                                   "sources": ["教材", "真题"]})
        show("B 侦察", cards.domain_brief(
            definition="限时也对，正确率稳定在 85% 以上。",
            routes=["按章节", "按题型", "按错题"], pitfalls=["只做不复盘", "追难题丢基础"],
            route_pick="按题型推进，穿插回补。"))
        expect("B→C", n["stage"] == "C", n["stage"])

        # ---------------------------------------------------------------- C
        cli.ok("map_upsert", {"session_id": sid, "nodes": NODES,
                              "edges": [["n02", "n03"], ["n03", "n04"]]})
        cli.ok("research_log", {"session_id": sid,
                                "question": "这行的高手怎么定义",
                                "findings": ["限时也对"], "sources": ["考纲"]})
        gate = cli.ok("gate_record", {"session_id": sid, "stage": "C",
                                      "dims": {"measurable": 4, "feasible": 2, "evidence": 4,
                                               "prereq": 5, "risk": 3},
                                      "reasons": {"feasible": "每周 6 小时偏紧"},
                                      "risks": ["第三段要安静环境", "期末周会断"]})
        spec = {
            "version": "1.0", "session_id": sid,
            "goal": {"terminal": "整卷基础题 85%", "deadline": "2027-01-20", "hours_week": 6},
            "nodes": NODES,
            "edges": [["n02", "n03"], ["n03", "n04"]],
            "bands": [
                {"code": "B1", "name": "地基", "nodes": ["n01", "n02"], "hours": 7, "n_tasks": 4, "samples": 4,
                 "gate": {"type": "score", "threshold": None, "measure": gate_measure(4, "B1"),
                          "rubric": ["交付物可复核", "口头说清为什么这么做", "换一道同类题仍能独立做对"]}},
                {"code": "B2", "name": "主干", "nodes": ["n03"], "hours": 5, "n_tasks": 4, "samples": 4,
                 "gate": {"type": "score", "threshold": None, "measure": gate_measure(4, "B2"),
                          "rubric": ["交付物可复核", "口头说清为什么这么做", "换一道同类题仍能独立做对"]}},
                {"code": "B3", "name": "冲刺", "nodes": ["n04"], "hours": 4, "n_tasks": 4, "samples": 4,
                 "gate": {"type": "time", "threshold": None, "measure": gate_measure(4, "B3"),
                          "rubric": ["交付物可复核", "口头说清为什么这么做", "换一道同类题仍能独立做对"]}},
            ],
            "resources": [{"id": "r01", "title": "教材 1–4 章", "kind": "textbook",
                           "tier": "primary", "nodes": ["n01", "n02"], "confidence": 0.9}],
            "schedule": {"weeks": 8, "hours_week": 6},
        }
        p = cli.ok("path_compile", {"session_id": sid, "spec": spec})
        show("C 方案", cards.path_plan(spec, {"avg": gate["avg"],
                                              "risks": ["前两段偏紧", "第三段要安静环境"]}))
        expect("C→D", p["stage"] == "D", p["stage"])
        expect("闸门不判定", gate["verdict"] == "NOT_JUDGED", "avg=%s" % gate["avg"])

        # ---------------------------------------------------------------- D
        t1 = cli.ok("task_add", {"session_id": sid, "node_code": "n02",
                                 "prompt": "默写求根公式并解释每个符号",
                                 "ref_answer": "x=(-b±√(b²-4ac))/2a",
                                 "hints": ["想想它从哪种方程来", "两边除以 a", "配方后开方"]})
        roots = cli.ok("task_add", {"session_id": sid, "node_code": "n02",
                            "prompt": "已知一根求另一根", "ref_answer": "用两根之和",
                            "hints": ["先想两根关系", "用韦达定理"]})
        review = cli.ok("task_add", {"session_id": sid, "node_code": "n01",
                            "prompt": "判断该用哪个知识点", "kind": "review",
                            "ref_answer": "看给的是根还是系数"})

        day = cli.ok("day_start", {"session_id": sid, "minutes": 30})
        show("D 日常 · 今日任务", day["card"])
        expect("今日题不含提示/答案",
               all("hint1" not in t and "ref_answer" not in t for t in day["tasks"]),
               "题量 %d" % len(day["tasks"]))

        h = cli.ok("hint_next", {"task_id": t1["task_id"]})
        expect("第一级提示", h["level"] == 1 and bool(h["text"]), h.get("label", ""))
        h2 = cli.ok("hint_next", {"task_id": t1["task_id"]})
        expect("第二级提示", h2["level"] == 2, h2.get("label", ""))
        f1 = cli.ok("finish", {"task_id": t1["task_id"], "result": "ok", "elapsed_s": 300})
        expect("二级提示记没真会", "没真会" in f1["verdict"], f1["verdict"])

        exp = cli.ok("explain", {"task_id": t1["task_id"]})
        expect("解析要求同考点复测", "同考点" in exp["rule"], exp["rule"])

        t2 = cli.ok("task_add", {"session_id": sid, "node_code": "n02",
                                 "prompt": "换一组数字，再求一次", "ref_answer": "同上",
                                 "hints": ["照旧"]})
        f2 = cli.ok("finish", {"task_id": t2["task_id"], "result": "ok", "elapsed_s": 200})
        expect("复测通过", "过了" in f2["verdict"], f2["verdict"])

        for task in (roots, review):
            cli.ok("finish", {"task_id": task["task_id"], "result": "ok", "elapsed_s": 90})
        final_task = cli.ok("task_add", {"session_id": sid, "node_code": "n01",
                                        "prompt": "说明判别式为零时的根和理由"})
        closing = cli.ok("finish", {"task_id": final_task["task_id"], "result": "partial",
                                    "elapsed_s": 100, "wrap_up": True})["wrap_up"]
        show("D 日常 · 收尾", closing["card"])
        expect("做满五题，收尾卡包含收获、缺口和下一步", closing["stats"]["total"] == 5
               and {"今天会了什么", "还差什么", "明天做什么"}
               <= {field["label"] for field in closing["card"]["fields"]})

        # ---------------------------------------------------------------- E/F/G
        week = cli.ok("week_report", {"session_id": sid})
        show("E 复盘 · 周报", week["card"])
        expect("周报有数据", week["stats"]["total"] == 5, str(week["stats"]))

        bg = cli.ok("band_gate", {"session_id": sid})
        show("F 过关", bg["card"])
        expect("过关卡指向具体带", bg["band"]["code"] in ("B1", "B2", "B3"), bg["band"]["code"])

        for band in spec["bands"]:
            cli.ok("pass_band_manual", {"session_id": sid, "band_code": band["code"],
                                        "confirm_external": True,
                                        "note": "验收夹具：模拟外部测评后用户确认放行"})
        final_gate = cli.ok("band_gate", {"session_id": sid})
        expect("全部带放行后进 F", final_gate["complete"] and final_gate["stage"] == "F")
        grad = cli.ok("graduation", {"session_id": sid})
        show("G 收口", grad["card"])
        expect("结课卡有统计", grad["stage"] == "G" and grad["stats"]["attempts"] == 5, str(grad["stats"]))

        # ---------------------------------------------------------------- 记忆
        snap = cli.ok("backup_io", {"action": "snapshot", "scope": "main"})
        cli.ok("template_io", {"action": "save", "key": "e2e/basics",
                               "body": {"bands": 3}, "notes": "验收"})
        restore_locally(tmp, snap["snapshot"])
        tpl = cli.ok("template_io", {"action": "load", "key": "e2e/basics"})
        expect("回滚主库不影响模板区", tpl["body"]["bands"] == 3)
        second = cli.ok("path_compile", {"session_id": sid, "spec": spec})
        gate_after_compile = cli.ok("band_gate", {"session_id": sid})
        expect("新路径回到 D，旧版人工放行不继承",
               second["stage"] == "D" and second["version"] == 2
               and not gate_after_compile["manual_passes"] and not gate_after_compile["complete"])

        print()
        print("=" * 62)
        bad = [c for c in CHECKS if not c[1]]
        print("验收断言：%d 条，失败 %d 条" % (len(CHECKS), len(bad)))
        return 1 if bad else 0
    finally:
        cli.close()
        if all(c[1] for c in CHECKS):
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print("失败现场保留：%s" % tmp)


if __name__ == "__main__":
    sys.exit(main())
