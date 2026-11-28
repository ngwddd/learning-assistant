# -*- coding: utf-8 -*-
"""端到端联调：起一个真的 MCP 服务，走 JSON-RPC 把每个工具都调一遍。

python test_tools.py
成功路径 15 条 + 故意失败 5 条，全部符合预期才算过。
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

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

PASSED = 0
FAILED = []


def ok(name, cond, detail=""):
    global PASSED
    if cond:
        PASSED += 1
        print("PASS  %-46s %s" % (name, detail))
    else:
        FAILED.append((name, detail))
        print("FAIL  %-46s %s" % (name, detail))


class Client:
    def __init__(self, root):
        # 子进程显式 UTF-8：控制台是 cp936 时中文会被 surrogateescape 解坏，
        # 变成跟代码无关的 E_SCHEMA（Windows 上默认就踩）
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py"), "--root", str(root)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1, env=env,
        )
        self.seq = 0

    def rpc(self, method, params=None):
        self.seq += 1
        msg = {"jsonrpc": "2.0", "id": self.seq, "method": method}
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read()
            raise RuntimeError("服务没有响应，已退出。stderr：\n%s" % err)
        return json.loads(line)

    def call(self, name, args):
        res = self.rpc("tools/call", {"name": name, "arguments": args})["result"]
        return res["isError"], json.loads(res["content"][0]["text"])

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def gate_measure(n_tasks=4, tag="x"):
    """一扇合法的门：一项按字段重算 + 一项零容忍；样本量不超过这一带的题量。

    tag 让每带的 check id 不同 —— 各带共用同一套 measure 会被引擎直接拒。
    """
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


def build_spec(sid):
    nodes = [
        {"code": "n01", "name": "认清题型", "desc": "把题干翻译成知识点", "weight": 0.2,
         "hours": 3, "requires": [], "evidence_type": "recall", "band": "B1"},
        {"code": "n02", "name": "基础公式", "desc": "能默写并解释符号", "weight": 0.2,
         "hours": 4, "requires": [], "evidence_type": "score", "band": "B1"},
        {"code": "n03", "name": "套路一", "desc": "条件直接代入", "weight": 0.3,
         "hours": 5, "requires": ["n02"], "evidence_type": "score", "band": "B2"},
        {"code": "n04", "name": "整卷限时", "desc": "80 分钟达目标分", "weight": 0.3,
         "hours": 4, "requires": ["n03"], "evidence_type": "time", "band": "B3"},
    ]
    return {
        "version": "1.0", "session_id": sid,
        "goal": {"terminal": "基础题正确率 85%", "deadline": "2027-01-20", "hours_week": 6},
        "nodes": nodes,
        "edges": [["n02", "n03"], ["n03", "n04"]],
        "bands": [
            {"code": "B1", "name": "地基", "nodes": ["n01", "n02"], "hours": 7, "n_tasks": 4, "samples": 4,
             "gate": {"type": "score", "threshold": None, "measure": gate_measure(4, "B1"), "note": "待校准",
                      "rubric": ["交付物可复核", "口头说清为什么这么做", "换一道同类题仍能独立做对"]}},
            {"code": "B2", "name": "主干", "nodes": ["n03"], "hours": 5, "n_tasks": 4, "samples": 4,
             "gate": {"type": "score", "threshold": None, "measure": gate_measure(4, "B2"), "note": "待校准",
                      "rubric": ["交付物可复核", "口头说清为什么这么做", "换一道同类题仍能独立做对"]}},
            {"code": "B3", "name": "冲刺", "nodes": ["n04"], "hours": 4, "n_tasks": 4, "samples": 4,
             "gate": {"type": "time", "threshold": None, "measure": gate_measure(4, "B3"), "note": "待校准",
                      "rubric": ["交付物可复核", "口头说清为什么这么做", "换一道同类题仍能独立做对"]}},
        ],
        "resources": [{"id": "r01", "title": "教材 1–4 章", "kind": "textbook",
                       "tier": "primary", "nodes": ["n01", "n02"], "confidence": 0.9}],
        "schedule": {"weeks": 8, "hours_week": 6},
    }


def main():
    tmp = Path(tempfile.mkdtemp(prefix="sp-rpc-"))
    cli = Client(tmp)
    try:
        print("== 联调：%s ==" % ROOT)
        # 1 握手
        init = cli.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "test", "version": "0"}})
        ok("initialize 返回 serverInfo", init["result"]["serverInfo"]["name"] == "study-path-engine",
           init["result"]["serverInfo"]["version"])

        # 2 工具清单
        tools = cli.rpc("tools/list")["result"]["tools"]
        names = sorted(t["name"] for t in tools)
        ok("tools/list 共 42 个工具", len(names) == 42, ", ".join(names))
        ok("必有 session_open / path_compile / backup_io / hint_next",
           {"session_open", "path_compile", "backup_io", "hint_next"} <= set(names))

        # 3 A 段
        _, r = cli.call("session_open", {"title": "联调", "raw_goal": "两个月基础题到 85%"})
        sid = r.get("session_id")
        ok("session_open → 阶段 A", r.get("ok") and r.get("stage") == "A", sid)

        _, r = cli.call("goal_confirm", {"session_id": sid, "terminal": "正确率 85%",
                                         "deadline": "2027-01-20", "hours_week": 6, "baseline": "测试假设值",
                                         "success_backup": "75% 也算"})
        ok("goal_confirm → 自动 A→B", r.get("stage") == "B", r.get("stage"))

        # 4 B 段
        _, r = cli.call("term_upsert", {"session_id": sid, "term": "基础题",
                                        "senses": [{"label": "课本例题", "def": "课标内常规题"}],
                                        "chosen": "课本例题", "basis": ["用户原话"]})
        ok("term_upsert 写消歧卡", r.get("ok") and r.get("term_id"), r.get("chosen"))

        _, r = cli.call("note_upsert", {"session_id": sid, "kind": "brief",
                                        "body_md": "## 这是什么\n课标内常规题。",
                                        "sources": ["教材", "真题"]})
        ok("note_upsert(brief) → 自动 B→C", r.get("stage") == "C", r.get("stage_note", ""))

        _, r = cli.call("brief_check", {"session_id": sid})
        ok("简报缺段 → 列出缺失项", r.get("pass") is False and len(r.get("missing") or []) >= 3,
           str(r.get("missing")))

        cli.call("note_upsert", {"session_id": sid, "kind": "brief",
                                 "body_md": "## 受众\n给谁\n## 术语\nST=短冲\n## 判据\n四项全过\n"
                                            "## 强度\n低88中10高2\n"
                                            "## 周期\n8周\n## 跑量\n60到80\n## 冲突\n600是月量",
                                 "sources": ["测试"]})
        _, r = cli.call("brief_check", {"session_id": sid})
        ok("六段齐全 → 简报合规", r.get("pass") is True, str(r.get("missing")))

        _, r = cli.call("goal_feasibility", {"current": "20:00", "target": "15:00", "weeks": 17})
        ok("17 周跑到 15:00 → 不现实", r.get("verdict") == "不现实",
           "%s / 需要 %.1f%% 允许 %.1f%%" % (r.get("verdict"), r.get("required_pct", 0),
                                            r.get("expected_pct", 0)))

        _, r = cli.call("goal_feasibility", {"current": "20:00", "target": "19:10", "weeks": 17})
        ok("17 周跑到 19:10 → 可行", r.get("verdict") == "可行", str(r.get("verdict")))

        _, r = cli.call("goal_feasibility", {"current": "20:00", "target": "16:00", "weeks": 104})
        ok("两年到 16:00 → 可行", r.get("verdict") == "可行", "合理期限 %s 周" % r.get("weeks_needed"))

        # 5 导图
        spec = build_spec(sid)
        _, r = cli.call("map_upsert", {"session_id": sid, "nodes": spec["nodes"],
                                       "edges": spec["edges"]})
        ok("map_upsert 4 节点 2 边 → v1", r.get("ok") and r.get("map_version") == 1,
           "nodes=%s edges=%s" % (r.get("nodes"), r.get("edges")))

        bad_nodes = [dict(n) for n in spec["nodes"]]
        bad_nodes[0] = dict(bad_nodes[0], requires=["n99"])
        err, r = cli.call("map_upsert", {"session_id": sid, "nodes": bad_nodes,
                                         "edges": spec["edges"]})
        ok("坏前置边 → isError E_EDGE", err and r.get("code") == "E_EDGE", r.get("message"))

        _, r = cli.call("map_get", {"session_id": sid})
        ok("map_get 读回导图", r.get("found") and len(r.get("nodes", [])) == 4)

        # 6 闸门与编译
        err, r = cli.call("gate_record", {"session_id": sid, "stage": "C",
                                          "dims": {"measurable": 2, "feasible": 3,
                                                   "evidence": 3, "prereq": 3, "risk": 3},
                                          "reasons": {}, "risks": []})
        ok("低分不写理由 → E_SCHEMA", err and r.get("code") == "E_SCHEMA", r.get("message"))

        err, r = cli.call("path_compile", {"session_id": sid, "spec": spec})
        ok("没做调研就编译 → E_NORESEARCH", err and r.get("code") == "E_NORESEARCH",
           (r.get("message") or "")[:30])

        _, r = cli.call("research_log", {"session_id": sid,
                                         "question": "这个域的「高手」怎么定义",
                                         "findings": ["限时也对才算会"],
                                         "sources": ["考纲", "真题"],
                                         "conflicts": ["有人按分数定义，有人按稳定度"]})
        ok("research_log 记一条调研", r.get("ok") and r.get("research_id"), "sources=%s" % r.get("sources"))

        _, r = cli.call("research_list", {"session_id": sid})
        ok("research_list 读得回", r.get("count") == 1, str(r.get("count")))

        err, r = cli.call("path_compile", {"session_id": sid, "spec": spec})
        ok("有调研但没记闸门 → E_NOGATE", err and r.get("code") == "E_NOGATE", (r.get("message") or "")[:24])

        _, r = cli.call("gate_record", {"session_id": sid, "stage": "C",
                                        "dims": {"measurable": 4, "feasible": 2,
                                                 "evidence": 4, "prereq": 5, "risk": 3},
                                        "reasons": {"feasible": "每周 6 小时偏紧"},
                                        "risks": ["期末周会断"]})
        ok("gate_record avg=3.6 且不做判定",
           r.get("avg") == 3.6 and r.get("verdict") == "NOT_JUDGED", "avg=%s" % r.get("avg"))

        bad = json.loads(json.dumps(spec))
        bad["bands"][0]["nodes"] = ["n01"]
        err, r = cli.call("path_compile", {"session_id": sid, "spec": bad})
        ok("带覆盖不全 → E_NOGATE", err and r.get("code") == "E_NOGATE", r.get("message"))

        # 6b 门必须是「产物 + 可执行检查 + 通过条件 + 复采样种子」，不然编译就退回
        no_measure = json.loads(json.dumps(spec))
        no_measure["bands"][0]["gate"].pop("measure")
        err, r = cli.call("path_compile", {"session_id": sid, "spec": no_measure})
        ok("门没有 measure → E_NOGATE（不再是警告）",
           err and r.get("code") == "E_NOGATE" and "measure" in (r.get("message") or ""),
           (r.get("message") or "")[:30])

        over = json.loads(json.dumps(spec))
        over["bands"][0]["samples"] = 2      # 门要 4 份样本，这一带只声明 2 份
        err, r = cli.call("path_compile", {"session_id": sid, "spec": over})
        ok("n_min 超过声明样本量 → E_NOGATE", err and r.get("code") == "E_NOGATE"
           and "算术上过不了" in (r.get("message") or ""), (r.get("message") or "")[:32])

        no_triples = json.loads(json.dumps(spec))
        no_triples["bands"][1]["gate"]["measure"]["checks"].append(
            {"id": "verdicts", "kind": "decision_table", "metric": "verdict",
             "op": "==", "n_min": 4})
        err, r = cli.call("path_compile", {"session_id": sid, "spec": no_triples})
        ok("decision_table 没写 triples → E_SCHEMA", err and r.get("code") == "E_SCHEMA"
           and "triples" in (r.get("message") or ""), (r.get("message") or "")[:30])

        exact = json.loads(json.dumps(spec))
        exact["bands"][0]["gate"]["measure"]["checks"][0]["op"] = "exact_match"
        err, r = cli.call("path_compile", {"session_id": sid, "spec": exact})
        ok("exact_match → E_SCHEMA（格式与内容不混判）", err and r.get("code") == "E_SCHEMA"
           and "exact_match" in (r.get("message") or ""), (r.get("message") or "")[:30])

        bad_budget = json.loads(json.dumps(spec))
        bad_budget["schedule"] = {"weeks": 1, "hours_week": 1}
        err, r = cli.call("path_compile", {"session_id": sid, "spec": bad_budget})
        ok("超预算被拒绝", err and r.get("code") == "E_NOGATE", r.get("message", ""))
        cycle = json.loads(json.dumps(spec))
        cycle["edges"].append(["n04", "n02"])
        err, r = cli.call("path_compile", {"session_id": sid, "spec": cycle})
        ok("前置成环被拒绝", err and r.get("code") == "E_EDGE", r.get("message", ""))

        _, r = cli.call("path_compile", {"session_id": sid, "spec": spec})
        ok("失败的编译不消耗版本，首次成功 v1 且自动 C→D",
           r.get("version") == 1 and r.get("stage") == "D", "bands=%s" % r.get("bands"))
        ok("编译返回每扇门的 measure 摘要",
           isinstance(r.get("measure"), list) and len(r["measure"]) == 3
           and all(m.get("checks") for m in r["measure"]),
           str([(m.get("band"), m.get("checks")) for m in (r.get("measure") or [])]))

        # 7 D 段
        _, r = cli.call("task_add", {"session_id": sid, "node_code": "n02",
                                     "prompt": "默写勾股定理并解释符号", "ref_answer": "a²+b²=c²"})
        tid = r.get("task_id")
        ok("task_add 出题", bool(tid), r.get("node_code"))

        _, r = cli.call("task_next", {"session_id": sid, "minutes": 30})
        ok("task_next 取到 1 题", len(r.get("tasks", [])) == 1, "quota=%s" % r.get("quota"))

        _, r = cli.call("attempt_log", {"task_id": tid, "hint_level": 0,
                                        "elapsed_s": 200, "result": "ok"})
        ok("attempt_log → next_action=new_task, 复习 1 天",
           r.get("next_action") == "new_task" and r.get("review_interval_days") == 1,
           str(r))

        err, r = cli.call("attempt_log", {"task_id": "k_not_exist", "result": "ok"})
        ok("不存在的题 → E_NOTFOUND", err and r.get("code") == "E_NOTFOUND", r.get("message"))

        # 7b 教练四件：题目里不许带提示与答案，提示一次只放一级
        _, r = cli.call("task_add", {"session_id": sid, "node_code": "n03",
                                     "prompt": "这题先化简再代入", "ref_answer": "标准答案",
                                     "hints": ["先想方向", "给第一步", "给中间步"]})
        tid2 = r.get("task_id")
        ok("task_add 收下三级提示", r.get("hints") == 3, str(r.get("hints")))
        _, r = cli.call("task_add", {"session_id": sid, "node_code": "n03",
                                    "prompt": "工时题", "ref_answer": "x",
                                    "est_minutes": 30})
        ok("task_add 通 est_minutes（工具层，不只 store 层）",
           r.get("est_minutes") == 30, str(r.get("est_minutes")))


        _, r = cli.call("task_add", {"session_id": sid, "node_code": "n04",
                                     "prompt": "下面这份解法错在哪一步：……", "task_kind": "debug"})
        ok("task_add 支持题型（build/debug/judge/explain）",
           r.get("task_kind") == "debug", str(r.get("task_kind")))
        err, r = cli.call("task_add", {"session_id": sid, "node_code": "n04",
                                       "prompt": "题型写错的一道题", "task_kind": "draw"})
        ok("未知题型 → E_SCHEMA", err and r.get("code") == "E_SCHEMA",
           (r.get("message") or "")[:20])

        _, r = cli.call("finish", {"task_id": tid, "result": "ok", "elapsed_s": 60})
        err, r2 = cli.call("judge_answer", {"session_id": sid, "task_id": tid, "verdict": "ok", "reason": "x"})
        ok("没交答案就判卷 → E_CONFLICT", err and r2.get("code") == "E_CONFLICT",
           (r2.get("message") or "")[:24])

        err, r = cli.call("task_add", {"session_id": sid, "node_code": "n03",
                                      "prompt": "这题先化简再代入", "ref_answer": "x"})
        ok("重复出同一道题 → E_CONFLICT", err and r.get("code") == "E_CONFLICT",
           (r.get("message") or "")[:20])

        _, r = cli.call("day_start", {"session_id": sid, "minutes": 30})
        tasks = r.get("tasks", [])
        ok("day_start 每题带 in_band 标注",
           all("in_band" in x for x in r.get("tasks", [])), str([x.get("in_band") for x in r.get("tasks", [])]))
        ok("day_start 出卡且不泄露提示",
           bool(r.get("card")) and all("hint1" not in t and "ref_answer" not in t for t in tasks),
           "题量 %d" % len(tasks))

        _, r = cli.call("hint_next", {"task_id": tid2})
        ok("第一级提示只给方向", r.get("level") == 1 and bool(r.get("text")), r.get("label", ""))
        _, r = cli.call("hint_next", {"task_id": tid2})
        ok("第二级提示升到 H2", r.get("level") == 2, r.get("label", ""))
        _, r = cli.call("explain", {"task_id": tid2})
        ok("explain 给完整解析且要求同考点复测",
           r.get("answer") == "标准答案" and "同考点" in r.get("rule", ""), r.get("rule", ""))

        _, r = cli.call("finish", {"task_id": tid2, "result": "ok", "elapsed_s": 90})
        ok("看过解析按三级辅助记账 → 没真会",
           r.get("hint_level") == 3 and "没真会" in r.get("verdict", ""), r.get("verdict", ""))

        _, r = cli.call("week_report", {"session_id": sid})
        ok("week_report 出卡且有统计",
           bool(r.get("card")) and "total" in r.get("stats", {}), str(r.get("stats")))

        _, r = cli.call("band_gate", {"session_id": sid})
        ok("band_gate 指向某个阶段带", r.get("band", {}).get("code") in ("B1", "B2", "B3"),
           str(r.get("band", {}).get("code")))

        err, r = cli.call("graduation", {"session_id": sid})
        ok("过关前不能正式结课", err and r.get("code") == "E_CONFLICT")
        _, r = cli.call("graduation", {"session_id": sid, "preview": True})
        ok("预览有结课卡且不改阶段", bool(r.get("card")) and r.get("stage") == "E")

        _, added = cli.call("task_add", {"session_id": sid, "node_code": "n01",
                                          "prompt": "待复核短题", "est_minutes": 5})
        answer_task = added["task_id"]
        _, added = cli.call("task_add", {"session_id": sid, "node_code": "n01",
                                          "prompt": "超预算长题", "est_minutes": 60})
        long_task = added["task_id"]
        _, day = cli.call("day_start", {"session_id": sid, "minutes": 5})
        ok("按单题时长选题和显示工时",
           [task["id"] for task in day["tasks"]] == [answer_task] and day["estimated_minutes"] == 5)
        err, pending = cli.call("finish", {"task_id": answer_task, "result": "ok",
                                            "answer": "待验证的答案"})
        ok("MCP 提交答案进入待复核", not err and pending["evidence"] == "pending-judge")
        err, repeat = cli.call("finish", {"task_id": answer_task, "result": "ok"})
        ok("已结算题重试被拒绝", err and repeat["code"] == "E_CONFLICT")
        err, judged = cli.call("judge_answer", {"session_id": sid, "task_id": answer_task, "verdict": "fail",
                                                 "reason": "遗漏关键步骤",
                                                 "checks": [{"id": "step", "passed": False}]})
        ok("MCP 复核同一条作答", not err and judged["attempt_id"] == pending["attempt_id"])
        err, coached = cli.call("finish", {"task_id": long_task, "result": "undecidable",
                                            "judged_by": "coach", "judge_reason": "原记录缺失，证据不足"})
        ok("MCP 现场判分和证据不足入账", not err and coached["evidence"] == "coach_judged")
        unchanged = cli.call("path_compile", {"session_id": sid, "spec": bad_budget})
        ok("活跃路径遇到超预算重编译仍被拒绝", unchanged[0] and unchanged[1]["code"] == "E_NOGATE")
        _, active = cli.call("graduation", {"session_id": sid, "preview": True})
        evidence = next(field["value"] for field in active["card"]["fields"] if field["label"] == "证据")
        ok("失败的重编译保留 v1", "路径版本 v1" in evidence)
        _, report = cli.call("week_report", {"session_id": sid})
        ok("周报区分复核、现场判分与待复核", report["stats"]["verified"] == 2
           and report["stats"]["pending_judge"] == 0 and report["stats"]["undecidable"] == 1)

        cli.proc.stdin.write("[]\n")
        cli.proc.stdin.flush()
        invalid = json.loads(cli.proc.stdout.readline())
        ok("非法请求收到错误后服务继续响应",
           invalid.get("error", {}).get("code") == -32600 and cli.rpc("ping").get("result") == {})

        # 8 证据
        _, r = cli.call("evidence_read", {"session_id": sid,
                                          "kinds": ["brief", "performance", "coros"]})
        items = {i["source"]: i for i in r.get("items", [])}
        ok("evidence_read：brief 有、coros 标记不可用",
           items.get("brief", {}).get("available") is True
           and items.get("coros", {}).get("available") is False)

        # 9 模板与备份
        _, r = cli.call("template_io", {"action": "save", "key": "demo/generic",
                                        "body": {"bands": 3}, "notes": "联调"})
        ok("template_io save", r.get("version") == 1 and r.get("key") == "demo/generic")
        _, r = cli.call("template_io", {"action": "load", "key": "demo/generic"})
        ok("template_io load 读回 body", r.get("body", {}).get("bands") == 3)

        _, r = cli.call("backup_io", {"action": "snapshot", "scope": "main"})
        snap = r.get("snapshot")
        ok("backup_io snapshot", bool(snap), snap)
        _, r = cli.call("session_open", {"title": "快照后新建", "raw_goal": "应被回滚"})
        _, r = cli.call("backup_io", {"action": "restore", "snapshot": snap, "confirm": True})
        ok("backup_io restore", r.get("ok") is True, r.get("restored"))
        _, r = cli.call("note_get", {"session_id": sid, "kind": "brief"})
        ok("回滚后主会话仍在（brief 读得回）", r.get("found") is True)

        (Path(tmp) / "data" / "backups" / "main-corrupt.db").write_text("invalid", encoding="utf-8")
        err, r = cli.call("backup_io", {"action": "restore", "snapshot": "main-corrupt.db", "confirm": True})
        _, existing = cli.call("note_get", {"session_id": sid, "kind": "brief"})
        ok("损坏快照拒绝回滚，现用库仍可读", err and r.get("code") == "E_SCHEMA"
           and existing["found"])

        # 10 未知工具
        err, r = cli.call("no_such_tool", {})
        ok("未知工具 → isError E_NOTFOUND", err and r.get("code") == "E_NOTFOUND")

        # 11 未知方法
        reply = cli.rpc("no/such/method", {})
        ok("未知方法 → JSON-RPC -32601", reply.get("error", {}).get("code") == -32601)
    finally:
        cli.close()

    print()
    print("=" * 66)
    print("结果：%d 通过，%d 失败" % (PASSED, len(FAILED)))
    if FAILED:
        for name, detail in FAILED:
            print("  · %s → %s" % (name, detail))
        print("  临时目录保留：%s" % tmp)
        return 1
    shutil.rmtree(tmp, ignore_errors=True)
    print("临时目录已清理：%s" % tmp)
    return 0


if __name__ == "__main__":
    sys.exit(main())


# ---------------------------------------------------------------------------
# 让 unittest 也能收走这个文件（它本体是联调脚本，不是单元测试）。
# 只做一件事：确认真服务模块能导入、工具数与文档对得上。
# ---------------------------------------------------------------------------
import unittest  # noqa: E402


class ServerContractTest(unittest.TestCase):
    def test_tool_count_matches_docs(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import server
        self.assertEqual(len(server.TOOL_MAP), 42)

    def test_transport_and_gate_validation_are_independent(self):
        command = [sys.executable, "-c",
                   "import sys; from checks import _check_measure; "
                   "_check_measure({'code':'B1','nodes':['n01'],'gate':{'measure':{"
                   "'checks':[{'id':'check','kind':'rubric','detect':'核对记录'}],"
                   "'pass_if':'all(primary)','resample':{'seed':'auto','n':1}}}}); "
                   "assert 'server' not in sys.modules"]
        subprocess.run(command, cwd=ROOT, check=True)
        import server
        self.assertTrue(all(tool["fn"].__module__.startswith("mcp_tools.")
                            for tool in server.TOOL_MAP.values()))

    def test_every_tool_has_input_schema(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import server
        for name, spec in server.TOOL_MAP.items():
            with self.subTest(tool=name):
                self.assertEqual(spec["inputSchema"]["type"], "object")
                self.assertIn("properties", spec["inputSchema"])
