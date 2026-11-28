# -*- coding: utf-8 -*-
"""一条命令跑完全部自检：python selftest.py

检查四件事：
1. 五个 schema 能解析、能拦住坏数据；
2. 两张库能建起来，表齐全；
3. 七段要用到的写读接口都能跑通（会话 → 目标 → 术语 → 简报 → 导图 → 闸门 → 路径 → 题 → 作答 → 复习 → 评估）；
4. 模板隔离、快照与回滚真的生效。

自检用临时目录，不碰 data/ 里的真实数据。
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from store import Store                      # noqa: E402
from validate import SchemaError, validate    # noqa: E402

SCHEMA_DIR = ROOT / "schema"

PASSED = 0
FAILED = []


def check(name, fn):
    global PASSED
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        FAILED.append((name, str(exc)))
        print("FAIL  %-52s %s" % (name, exc))
        if "-v" in sys.argv:
            traceback.print_exc()
    else:
        PASSED += 1
        print("PASS  %s" % name)


def expect_error(name, fn, exc_types=(Exception,)):
    global PASSED
    try:
        fn()
    except exc_types as exc:
        PASSED += 1
        print("PASS  %-52s （按预期被拦住：%s）" % (name, type(exc).__name__))
    except Exception as exc:  # noqa: BLE001
        FAILED.append((name, "抛了意外的异常：%r" % exc))
        print("FAIL  %-52s 抛了意外的异常：%r" % (name, exc))
    else:
        FAILED.append((name, "本该报错，但没有"))
        print("FAIL  %-52s 本该报错，但没有" % name)


# --------------------------------------------------------------------------
# 样本数据
# --------------------------------------------------------------------------
NODES = [
    {"code": "n01", "name": "认清题型", "desc": "能把题干翻译成要用的知识点",
     "weight": 0.15, "hours": 3, "requires": [], "evidence_type": "recall", "band": "B1"},
    {"code": "n02", "name": "基础公式", "desc": "能默写并解释每个符号",
     "weight": 0.20, "hours": 4, "requires": [], "evidence_type": "score", "band": "B1"},
    {"code": "n03", "name": "套路一：直接代", "desc": "识别条件直接代入",
     "weight": 0.25, "hours": 5, "requires": ["n02"], "evidence_type": "score", "band": "B2"},
    {"code": "n04", "name": "套路二：先变形", "desc": "能判断什么时候该先化简",
     "weight": 0.20, "hours": 4, "requires": ["n03"], "evidence_type": "score", "band": "B2"},
    {"code": "n05", "name": "整卷限时", "desc": "80 分钟整卷达到目标分",
     "weight": 0.20, "hours": 4, "requires": ["n04"], "evidence_type": "time", "band": "B3"},
]
EDGES = [["n02", "n03"], ["n03", "n04"], ["n04", "n05"]]

GOAL = {"terminal": "两个月内把基础题正确率提到 85%", "deadline": "2027-01-20",
        "hours_week": 6, "success_backup": "正确率 75% 也算过关"}


def make_pathspec(sid):
    return {
        "version": "1.0",
        "session_id": sid,
        "goal": {"terminal": GOAL["terminal"], "deadline": GOAL["deadline"],
                 "hours_week": GOAL["hours_week"]},
        "nodes": NODES,
        "edges": EDGES,
        "bands": [
            {"code": "B1", "name": "地基", "nodes": ["n01", "n02"], "hours": 7,
             "gate": {"type": "score", "threshold": None, "note": "阈值待校准"}},
            {"code": "B2", "name": "主干", "nodes": ["n03", "n04"], "hours": 9,
             "gate": {"type": "score", "threshold": None, "note": "阈值待校准"}},
            {"code": "B3", "name": "冲刺", "nodes": ["n05"], "hours": 4,
             "gate": {"type": "time", "threshold": None, "note": "阈值待校准"}},
        ],
        "resources": [
            {"id": "r01", "title": "课内教材（章节 1–4）", "kind": "textbook",
             "tier": "primary", "nodes": ["n01", "n02"], "confidence": 0.9},
        ],
        "schedule": {"weeks": 8, "hours_week": 6,
                     "quota": {"main": 0.6, "second": 0.25, "buffer": 0.15}},
    }


GATE_OK = {
    "version": "1.0", "session_id": "s_demo", "stage": "C",
    "dims": {"measurable": 4, "feasible": 3, "evidence": 4, "prereq": 5, "risk": 3},
    "reasons": {"feasible": "每周 6 小时，前两带偏紧但能压缩", "risk": "第 3 带需要安静环境"},
    "risks": ["期末周会断一周"], "verdict": "NOT_JUDGED",
}


def main():
    print("== 学习路径引擎 · 自检 ==")
    print("根目录：%s" % ROOT)
    print()

    # ---------------------------------------------------------------- A 定义
    schemas = {}
    for name in ("pathspec", "domainmap", "gatereport", "termcard", "card"):
        def _load(name=name):
            path = SCHEMA_DIR / ("%s.schema.json" % name)
            assert path.exists(), "缺少 schema 文件：%s" % path.name
            data = json.loads(path.read_text(encoding="utf-8"))
            assert data.get("title"), "schema 缺 title：%s" % path.name
            schemas[name] = data
        check("A 定义：%s.schema.json 可解析" % name, _load)

    # ---------------------------------------------------------------- B 校验
    SPEC = make_pathspec("s_demo")

    check("B 校验：合法 PathSpec 通过",
          lambda: (validate(SPEC, schemas["pathspec"]) == []) or (_ for _ in ()).throw(
              SchemaError(validate(SPEC, schemas["pathspec"]))))

    def bad_missing_bands():
        bad = json.loads(json.dumps(SPEC))
        bad.pop("bands")
        errs = validate(bad, schemas["pathspec"])
        assert errs, "缺 bands 居然通过了"
        assert any("bands" in msg for _, msg in errs), errs
    check("B 校验：缺 bands 被拦住", bad_missing_bands)

    def bad_no_bands():
        bad = json.loads(json.dumps(SPEC))
        bad["bands"] = []
        assert validate(bad, schemas["pathspec"]), "空阶段列表居然通过了"
    check("B 校验：缺少阶段被拦住", bad_no_bands)

    def bad_node_code():
        bad = json.loads(json.dumps(SPEC))
        bad["nodes"][0]["code"] = "invalid id"
        assert validate(bad, schemas["pathspec"]), "坏 code 居然通过了"
    check("B 校验：节点 code 不合格式被拦住", bad_node_code)

    check("B 校验：合法 GateReport 通过（verdict=NOT_JUDGED）",
          lambda: None if not validate(GATE_OK, schemas["gatereport"])
          else (_ for _ in ()).throw(SchemaError(validate(GATE_OK, schemas["gatereport"]))))

    def bad_gate_verdict():
        bad = json.loads(json.dumps(GATE_OK))
        bad["verdict"] = "PASS"
        assert validate(bad, schemas["gatereport"]), "非 NOT_JUDGED 居然通过了"
    check("B 校验：闸门写 PASS 被拦住", bad_gate_verdict)

    # ---------------------------------------------------------------- C 建库
    tmp = Path(tempfile.mkdtemp(prefix="sp-selftest-"))
    st = Store(tmp)

    def tables_ok():
        main_tables = st.table_names("main")
        need = {"session", "goal", "term", "note", "node", "edge", "path",
                "gate", "task", "attempt", "review", "eval"}
        miss = need - set(main_tables)
        assert not miss, "主库缺表：%s" % sorted(miss)
        tpl_tables = st.table_names("tpl")
        assert "template" in tpl_tables, "模板库缺 template 表"
        print("      主库表：%s" % ", ".join(main_tables))
        print("      模板库表：%s" % ", ".join(tpl_tables))
    check("C 建库：两张库 + 12 张表齐全", tables_ok)

    # ---------------------------------------------------------------- D 会话
    state = {}

    def session_ok():
        res = st.session_open("自检：基础题正确率", "两个月把基础题正确率提到 85%")
        state["sid"] = res["session_id"]
        assert st.get_session(res["session_id"])["stage"] == "A"
    check("D 会话：开一个项目", session_ok)

    check("D 会话：目标确认（含备选判据）",
          lambda: st.goal_confirm(state["sid"], GOAL["terminal"], GOAL["deadline"],
                                  GOAL["hours_week"],
                                  {"constraints": "每天不超过 90 分钟"},
                                  GOAL["success_backup"]))

    def stage_ok():
        st.set_stage(state["sid"], "B")
        assert st.get_session(state["sid"])["stage"] == "B"
    check("D 会话：阶段可推进 A→B", stage_ok)

    # ---------------------------------------------------------------- E 术语/简报
    check("E 术语：写一张消歧卡",
          lambda: st.term_upsert(state["sid"], "基础题",
                                 [{"label": "课本例题难度", "def": "课标内常规题"},
                                  {"label": "考试前 10 题", "def": "整卷前半段"}],
                                 "课本例题难度", ["访谈：用户原话「不是压轴题」"]))

    check("E 简报：写 Domain Brief（供进 C 用）",
          lambda: st.note_upsert(state["sid"], "brief",
                                 "## 这是什么水平\n基础题 = 课标内常规题。\n## 常见坑\n审题漏条件。",
                                 ["教材目录", "往年真题"]))

    def brief_required():
        assert st.note_get(state["sid"], "brief"), "简报没写进去"
    check("E 简报：读得回来（B→C 的前置条件）", brief_required)

    # ---------------------------------------------------------------- F 导图
    def map_ok():
        res = st.map_upsert(state["sid"], NODES, EDGES)
        state["map_version"] = res["map_version"]
        got = st.map_get(state["sid"])
        assert len(got["nodes"]) == 5 and len(got["edges"]) == 3, got
        assert res["map_version"] == 1
    check("F 导图：5 节点 3 边，版本 1", map_ok)

    def map_bad_edge():
        bad = [dict(n) for n in NODES]
        bad[0] = dict(bad[0], requires=["n99"])
        st.map_upsert(state["sid"], bad, EDGES)
    expect_error("F 导图：前置节点不存在被拦住（E_EDGE）", map_bad_edge, LookupError)

    # ---------------------------------------------------------------- G 闸门
    def gate_ok():
        res = st.gate_record(state["sid"], "C",
                             {"measurable": 4, "feasible": 2, "evidence": 4,
                              "prereq": 5, "risk": 2},
                             {"feasible": "每周 6 小时，前两带偏紧",
                              "risk": "第 3 带需要安静环境"},
                             ["期末周会断一周"])
        assert res["avg"] == 3.4, res
        assert res["verdict"] == "NOT_JUDGED", res
        assert set(res["low_dims"]) == {"feasible", "risk"}, res
    check("G 闸门：记录五维，avg=3.4，不做判定", gate_ok)

    def gate_low_no_reason():
        st.gate_record(state["sid"], "C",
                       {"measurable": 2, "feasible": 3, "evidence": 3,
                        "prereq": 3, "risk": 3}, {}, [])
    expect_error("G 闸门：低分不写理由被拦住", gate_low_no_reason, ValueError)

    # ---------------------------------------------------------------- H 路径
    def path_ok():
        spec = make_pathspec(state["sid"])
        r1 = st.path_compile(state["sid"], spec)
        assert r1["version"] == 1, r1
        r2 = st.path_compile(state["sid"], spec)
        assert r2["version"] == 2, r2
        act = st.path_active(state["sid"])
        assert act["version"] == 2, "active 不是最新版本"
        rows = st.main.execute(
            "SELECT status FROM path WHERE session_id=? ORDER BY version",
            (state["sid"],)).fetchall()
        assert [r["status"] for r in rows] == ["archived", "active"], rows
    check("H 路径：编译两版，旧版自动归档", path_ok)

    # ---------------------------------------------------------------- I 题与作答
    def task_ok():
        t = st.task_add(state["sid"], "n02", "默写勾股定理并解释每个符号", "new",
                        "a²+b²=c²，a/b 直角边，c 斜边")
        state["task_id"] = t["task_id"]
        nxt = st.task_next(state["sid"], 30)
        assert nxt["tasks"], "拿不到待做题"
    check("I 题目：建题并取到今日任务", task_ok)

    def attempt_ok():
        res = st.attempt_log(state["task_id"], 0, 240, "ok")
        assert res["next_action"] == "new_task", res
        assert res["review_interval_days"] == 1, res
        due = st.review_due(state["sid"])
        assert due == [], "刚做完不该马上到期"
    check("I 作答：记一次通过，进 1 天复习队列", attempt_ok)

    def attempt_fail():
        t = st.task_add(state["sid"], "n03", "这题先化简再代入", "new")
        res = st.attempt_log(t["task_id"], 2, 600, "fail")
        assert res["next_action"] == "retry_same_node", res
    check("I 作答：失败 → 回补丁（retry_same_node）", attempt_fail)

    # ---------------------------------------------------------------- J 模板隔离
    def tpl_ok():
        st.template_io("save", key="demo/generic", body={"bands": 3},
                       notes="自检用模板")
        lst = st.template_io("list")
        assert lst["templates"], "模板列表是空的"
        got = st.template_io("load", key="demo/generic")
        assert got["body"]["bands"] == 3, got
    check("J 模板：隔离区可存可读", tpl_ok)

    # ---------------------------------------------------------------- K 备份
    def backup_ok():
        snap = st.snapshot("main")
        state["snap"] = snap["snapshot"]
        assert snap["bytes"] > 0
        st.session_open("快照之后才建的会话", "应当被回滚掉")
        assert len(st.main.execute("SELECT id FROM session").fetchall()) == 2
        st.restore(state["snap"])
        left = st.main.execute("SELECT id FROM session").fetchall()
        assert len(left) == 1, "回滚没生效，还剩 %d 个会话" % len(left)
        assert st.get_session(state["sid"]) is not None, "回滚把主会话弄丢了"
        got = st.template_io("load", key="demo/generic")
        assert got["body"]["bands"] == 3, "回滚主库时把模板区也动了"
        assert len(st.backups()["backups"]) >= 1
    check("K 备份：快照 → 写脏 → 回滚 → 主库复原且模板不受影响", backup_ok)

    st.close()

    # ---------------------------------------------------------------- 汇总
    print()
    print("=" * 68)
    print("结果：%d 通过，%d 失败" % (PASSED, len(FAILED)))
    if FAILED:
        for name, msg in FAILED:
            print("  · %s → %s" % (name, msg))
        print("  临时目录保留在：%s" % tmp)
        return 1
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    print("临时目录已清理：%s" % tmp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
