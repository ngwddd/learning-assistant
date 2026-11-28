"""Independent learning-path fixture with simulated learner evidence and seven days.

Run from the project with python -X utf8 tests/fixtures/independent_learning_path.py.
Only the child fixture overrides the clock. All data goes to temporary directories.
"""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta
import json
import os
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))

if len(sys.argv) > 1 and sys.argv[1] == "--serve":
    import learning_clock
    import server

    clock_file = Path(sys.argv[3])
    learning_clock.current = lambda: datetime.fromisoformat(clock_file.read_text(encoding="utf-8"))
    server.serve(sys.argv[2])
    sys.exit(0)

from e2e_mcp import Client


class ClockClient(Client):
    def __init__(self, root):
        command = [sys.executable, str(Path(__file__).resolve()),
                   "--serve", str(root), str(root / "time.txt")]
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                     bufsize=1, env=env)
        self.seq = 0


@contextmanager
def client(root):
    c = ClockClient(root)
    try:
        setup = c.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "independent-path", "version": "1"}})
        assert setup["result"]["serverInfo"]["name"]
        yield c
    finally:
        c.close()
        c.proc.stdout.close()
        c.proc.stderr.close()


def show(tool, result, fields=()):
    print(json.dumps({"tool": tool, **{field: result.get(field) for field in fields}},
                     ensure_ascii=False))


def setup(c, suffix=""):
    raw = "我从没拿过针线，想在一周内把掉下来的纽扣缝回衬衫。用旧布练习，每天最多12分钟，每周可用1小时。"
    sid = c.ok("session_open", {"title": "手缝四眼纽扣" + suffix, "raw_goal": raw})["session_id"]
    setup = c.ok("goal_confirm", {"session_id": sid, "terminal": "独立在衬衫上缝好一枚四眼平扣并通过自检",
                                  "baseline": "未使用过针线，有一块旧布、备用四眼纽扣和针线",
                                  "deadline": "一周内", "hours_week": 1, "constraints": {"daily_minutes": 12}})
    show("goal_confirm", setup, ("stage",))
    c.ok("research_log", {"session_id": sid, "question": "四眼扣能否先在旧布单点练习，再迁移到衬衫",
                            "findings": ["按扣位标记、缝制固定和扣眼试穿拆为三个可观察任务"],
                            "sources": [], "decision": "无外部材料。本案例以实际试扣作为验证手段。"})
    c.ok("note_upsert", {"session_id": sid, "kind": "brief",
                         "body_md": "受众：第一次缝补。术语：四眼平扣、扣位、线尾。判据：平整、可扣合、不松脱。"
                                    "周期：七天内先旧布再衬衫。投入：总计约一小时，每天不超过十二分钟。冲突：固定和扣合留量都要验证。"})
    gate = c.ok("gate_record", {"session_id": sid, "stage": "C",
                               "dims": {"measurable": 4, "feasible": 4, "evidence": 2, "prereq": 4, "risk": 4},
                               "reasons": {"evidence": "尚未看到样件，先在旧布核对效果"}})
    show("gate_record", gate, ("verdict",))
    teaching = {
        "n01": {"minutes": 2, "explanation": "扣位中心控制和扣眼的相对位置，先用可擦标记做定位。",
                "example": {"prompt": "旧布上两眼扣怎么复位？", "walkthrough": "标两眼中心位置，再用标点试放。"}},
        "n02": {"minutes": 2, "explanation": "把四孔分成两组进行固定，松紧可以靠布面是否褶皱和轻拉是否移位来检查。",
                "example": {"prompt": "示例：一组线迹很松，另一组平整。", "walkthrough": "先核对松动的一组，再复查平整度。"}},
        "n03": {"minutes": 2, "explanation": "迁移到衣服时，先比对原扣位与相邻扣子的排列，再进行扣合和布面检查。",
                "example": {"prompt": "示例：扣好了却比相邻扣位置高。", "walkthrough": "用相邻扣的排列取参照线，找出偏移再检查。"}},
    }
    launch = c.ok("plan_launch", {
        "session_id": sid, "weeks": 1, "first_session_minutes": 12,
        "out_of_scope": ["脚扣与装饰性针法", "复杂面料修补"],
        "bands": [
            {"name": "旧布上完成样件",
             "skills": [
                 {"code": "n01", "name": "标扣位与控制线尾", "practice": "把扣位中心和四个孔标到旧布，练一遍穿针与线尾固定", "minutes": 14, "teaching": teaching["n01"]},
                 {"code": "n02", "name": "用两组线迹固定四眼扣", "requires": ["n01"], "practice": "在旧布上缝出与样衣一致的两组线迹，逐步做松紧自检", "minutes": 18, "teaching": teaching["n02"]}],
             "checkpoint": {"minutes": 1, "retest_minutes": 1, "task": "口述旧布样件的自检结果并记录照片可观察点",
                            "criteria": ["两个孔组都固定", "布面无明显褶皱", "轻拉后没有移位"]}},
            {"name": "迁移到衬衫并验证",
             "skills": [{"code": "n03", "name": "在原扣位完成修补", "requires": ["n02"], "practice": "以相邻扣子作位置参考，闭合测试后检查线尾与布面", "minutes": 24, "teaching": teaching["n03"]}],
             "checkpoint": {"minutes": 1, "retest_minutes": 1, "task": "完工后扣合三次并记录扣合、布面和轻拉结果",
                            "criteria": ["扣位对齐", "能连续扣合三次", "轻拉无位移且表面没有拉皱"]}}]
        ,
        "first_exercises": [{"node_code": "n01", "prompt": "把备用四眼扣摆在旧布上。标出扣位中心和四个孔，并写下拿起纽扣后如何确认能放回原位。",
                             "reference": "四个孔按原间距定位，中心是对角线交点；用标点试放。",
                             "hints": ["先找四个孔的相对关系", "试着连接两条对角线", "拿走纽扣后保留布上的孔位标记"],
                             "minutes": 9}]
    })
    show("plan_launch", launch, ("stage", "version", "path_id"))
    assert launch["path"]["spec"]["launch"]["thin_evidence"]
    assert launch["first_session"]["minutes"] == 12 and launch["first_session"]["estimated_minutes"] == 11
    assert launch["first_session"]["lessons"][0]["node_code"] == "n01"
    c.ok("lesson_get", {"session_id": sid, "node_code": "n01", "completed": True, "elapsed_s": 120})
    task = launch["first_session"]["tasks"][0]
    assert "ref_answer" not in task and "hint1" not in task
    path = launch["path"]["spec"]
    print(json.dumps({"path": [{"band": b["name"], "nodes": b["nodes"], "hours": b["hours"]} for b in path["bands"]],
                      "first_task": task["prompt"]}, ensure_ascii=False))
    return sid, launch["path_id"], task["id"]


def settle(c, sid, task, answer, seconds):
    finished = c.ok("finish", {"task_id": task, "result": "ok", "elapsed_s": seconds,
                               "answer": answer, "note": "模拟学习者自述"})
    show("finish", finished, ("evidence", "verdict", "review_interval_days", "hint_level"))
    assert finished["evidence"] == "pending-judge"
    assert finished["verdict"] == "待复核" and finished["review_interval_days"] is None
    try:
        result = c.ok("judge_answer", {"session_id": sid, "task_id": task, "verdict": "ok", "reason": "模拟答案符合该题观察点",
                                       "checks": [{"id": "observable", "passed": True, "evidence": answer}]})
    except AssertionError as exc:
        print(f"judge_answer variant needs inspection: {exc}")
        raise
    show("judge_answer", result, ("judge", "checks_total", "checks_passed"))
    assert result["judge"] == "ok"
    return finished


def add(c, sid, node, prompt, estimate):
    return c.ok("task_add", {"session_id": sid, "node_code": node, "prompt": prompt,
                             "ref_answer": "指出观察标准并报告可复查的结果。", "est_minutes": estimate,
                             "hints": ["先看定位", "分项做自检", "记录一条可观察的现象"]})["task_id"]



def clock(root, day):
    instant = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    (root / "time.txt").write_text((instant + timedelta(days=day - 6)).isoformat(), encoding="utf-8")


def checkpoint(c, sid, band, results):
    return c.call("checkpoint_record", {"session_id": sid, "band_code": band,
                                        "submission": "模拟学习者提供作业与自检说明",
                                        "results": results})


with TemporaryDirectory(prefix="study-operation-independent-fixed-") as tmp:
    root = Path(tmp)
    clock(root, 0)
    with client(root) as c:
        sid, path_id, first = setup(c)
        bare = c.call("pass_band_manual", {"session_id": sid, "band_code": "B1"})
        assert bare[0] and bare[1]["code"] == "E_CONFLICT", bare
        zero = c.ok("band_gate", {"session_id": sid})
        assert zero["stage"] == "D" and not zero["complete"]
        show("initial_zero_attempt_gate_blocked", zero, ("stage", "complete", "checkpoint"))

        pending_answer = "标记中心与四孔，取走纽扣再试放时孔位重合。"
        pending = c.ok("finish", {"task_id": first, "result": "ok", "elapsed_s": 540, "answer": pending_answer})
        assert pending["verdict"] == "待复核" and pending["review_interval_days"] is None
        show("initial_pending", pending, ("verdict", "review_interval_days"))
        follow = add(c, sid, "n01", "换一枚备用扣，在另一块旧布复做四孔定位并试放。", 7)
        remaining = c.ok("day_start", {"session_id": sid})
        assert remaining["remaining_daily_minutes"] == 1 and not remaining["tasks"], remaining
        show("budget_12_minus_2_teaching_minus_9_practice", remaining, ("remaining_daily_minutes", "estimated_minutes", "tasks"))

    clock(root, 1)
    with client(root) as c:
        old = c.ok("learning_state", {"query": "手缝四眼纽扣"})["sessions"]
        assert old[0]["session_id"] == sid
        loaded = c.ok("learning_state", {"session_id": sid})
        assert loaded["path"]["path_id"] == path_id
        assert c.ok("day_start", {"session_id": sid})["tasks"][0]["id"] == follow
        show("restart_resumed", loaded, ("practice", "next_action"))
        one_verified = c.ok("finish", {"task_id": follow, "result": "ok", "elapsed_s": 420,
                                        "answer": "第二块旧布试放重合。", "judged_by": "coach",
                                        "judge_reason": "对照原扣位与四孔标记，第二块旧布试放位置重合"})
        assert one_verified["review_interval_days"] == 1
        still_locked = c.ok("learning_state", {"session_id": sid})["practice"]
        assert still_locked["ready_nodes"] == ["n01"]
        print(json.dumps({"case": "pending_does_not_advance", "ready_nodes": still_locked["ready_nodes"],
                          "verified_review_interval_days": one_verified["review_interval_days"]}, ensure_ascii=False))
        c.ok("judge_answer", {"session_id": sid, "task_id": first, "verdict": "ok", "reason": "模拟答案与观察点一致",
                              "checks": [{"id": "position", "passed": True, "evidence": pending_answer}]})
        assert c.ok("learning_state", {"session_id": sid})["practice"]["ready_nodes"] == ["n02"]

        tried_too_early = checkpoint(c, sid, "B1", [
            {"id": "c1", "status": "pass", "evidence": "模拟两组线迹已固定"},
            {"id": "c2", "status": "pass", "evidence": "模拟旧布表面平整"},
            {"id": "c3", "status": "pass", "evidence": "模拟轻拉后扣位未移动"},
        ])
        assert tried_too_early[0] and tried_too_early[1]["code"] == "E_CONFLICT"

        for day in (2, 3):
            clock(root, day)
            task = add(c, sid, "n02", f"在旧布样件 {day} 固定两组孔，做轻拉复查。", 6)
            day_plan = c.ok("day_start", {"session_id": sid})
            assert task in {t["id"] for t in day_plan["tasks"]}
            for lesson in day_plan["lessons"]:
                c.ok("lesson_get", {"session_id": sid, "node_code": lesson["node_code"], "completed": True})
            settle(c, sid, task, "两组孔都有线迹，布面平整，轻拉后没有位移。", 360)

        b1 = c.ok("band_gate", {"session_id": sid})
        assert b1["band"]["code"] == "B1"
        assert [item["id"] for item in b1["checkpoint"]["criteria"]] == ["c1", "c2", "c3"]
        outcomes = [
            {"id": "c1", "status": "pass", "evidence": "模拟两组线迹已固定"},
            {"id": "c2", "status": "pass", "evidence": "模拟旧布表面平整"},
            {"id": "c3", "status": "pass", "evidence": "模拟轻拉后扣位未移动"},
        ]
        missing = checkpoint(c, sid, "B1", outcomes[:2])
        assert missing[0] and missing[1]["code"] == "E_SCHEMA"
        ambiguous = checkpoint(c, sid, "B1", outcomes[:2] + [
            {"id": "c3", "status": "undecidable", "evidence": "模拟照片不能显示轻拉是否使纽扣移位"}
        ])
        assert not ambiguous[0] and ambiguous[1]["status"] == "undecidable"
        assert c.ok("learning_state", {"session_id": sid})["practice"]["band_code"] == "B1"
        print(json.dumps({"case": "checkpoint_held", "missing": missing[1]["code"],
                          "inconclusive": ambiguous[1]["status"], "next_band_locked": True}))
        passed = checkpoint(c, sid, "B1", outcomes)
        assert not passed[0] and passed[1]["status"] == "pass"
        assert c.ok("learning_state", {"session_id": sid})["practice"]["ready_nodes"] == ["n03"]

        for day in (4, 5):
            clock(root, day)
            task = add(c, sid, "n03", f"完成修补自检样次 {day}，记录扣合数、布面和牢度。", 8)
            day_plan = c.ok("day_start", {"session_id": sid})
            assert task in {t["id"] for t in day_plan["tasks"]}
            for lesson in day_plan["lessons"]:
                c.ok("lesson_get", {"session_id": sid, "node_code": lesson["node_code"], "completed": True})
            settle(c, sid, task, "扣位和相邻扣对齐，连续扣合三次，轻拉后无位移，布面没有褶皱。", 480)
        clock(root, 6)
        passed = checkpoint(c, sid, "B2", [
            {"id": "c1", "status": "pass", "evidence": "模拟对比相邻纽扣，扣位位置契合"},
            {"id": "c2", "status": "pass", "evidence": "模拟完成三次扣合"},
            {"id": "c3", "status": "pass", "evidence": "模拟轻拉和检查布面，没有位移和褶皱"},
        ])
        assert not passed[0] and passed[1]["status"] == "pass"
        gate_before_review = c.ok("band_gate", {"session_id": sid})
        assert gate_before_review["stage"] == "D" and gate_before_review["card"]["next_tool"] == "week_report"
        assert c.ok("week_report", {"session_id": sid})["stage"] == "E"
        accepted = c.ok("band_gate", {"session_id": sid})
        assert accepted["complete"] and accepted["stage"] == "F"
        assert accepted["card"]["actions"] == ["查看结课总结"]
        assert accepted["card"]["next_tool"] == "graduation"
        show("all_checkpoints_complete", accepted, ("stage", "complete", "card"))
        final = c.ok("graduation", {"session_id": sid})
        assert final["stage"] == "G" and final["stats"]["attempts"] == 6
        show("graduation", final, ("stage", "stats"))
