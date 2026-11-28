"""Exercise RC2's real DeepSeek API through an isolated, authenticated loopback HTTPS server."""

import argparse
from contextlib import closing
from getpass import getpass
import json
import os
from pathlib import Path
import secrets
import ssl
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_core.assessment import record_checkpoint
from learning_core.plans import publish_plan
from learning_web.provider import DeepSeekResponses
from scripts.verify_live_http import client, running
from store import Store

MATH = (
    "理解数列极限并判断收敛",
    ("用具体数列识别极限", "比较收敛和发散的例子", "检验收敛结论"),
    "后续改成反例练习。用振荡数列说明为什么有界不一定收敛，并给一个新的判断任务。",
)
CODE = (
    "用 Python 理解列表、循环和条件",
    ("列出一组数据", "用循环遍历数据", "用条件筛选结果"),
    "减少理论。改成一个实际编程练习：遍历成绩列表，只保留及格成绩，并用空列表做测试。",
)
RUBRIC = ("固定题：给出 20 和 8 两笔交易的独立记录，再说明为何要分开。"
          "四种判据：信息明确却完全错误为 fail；只正确完成一部分为 partial；"
          "给出两笔独立记录且说明可逐项查账为 ok；只称有一个未上传的附件而无可核对内容为 undecidable。")


def seed_course(store, tag, profile):
    goal, names, _ = profile
    session = store.session_open(goal, goal)
    sid = session["session_id"]
    store.goal_confirm(sid, goal, hours_week=3)
    bands = []
    for index, name in enumerate(names, 1):
        code = f"n0{index}"
        skill = {"code": code, "name": name, "minutes": 10, "practice": f"用独立例子说明如何{name}",
                 "requires": [f"n0{index - 1}"] if index > 1 else [],
                 "teaching": {"minutes": 3, "explanation": f"先做一个完整的独立例子来{name}，然后说明每一步的理由。",
                              "example": {"prompt": "如何从给定的小型示例做一个独立检查？",
                                          "walkthrough": f"选两个不同的输入，分别执行{name}，然后核对结论。"}}}
        bands.append({"name": name, "skills": [skill],
                      "checkpoint": {"task": f"提交用于{name}的完整例子", "criteria": ["能分别核对两份记录"],
                                     "minutes": 2, "retest_minutes": 1}})
    plan = {"session_id": sid, "bands": bands, "first_session_minutes": 15, "out_of_scope": [],
            "first_exercises": [{"node_code": "n01", "prompt": "输入四和五，提供两个独立的测试记录。",
                                 "reference": "分别登记输入四和五", "minutes": 2, "hints": [],
                                 "verification": {"type": "exact", "expected": "独立记录"}}]}
    active = publish_plan(store, plan)
    for index in (1, 2):
        node = f"n0{index}"
        store.lesson_complete(sid, active["path_id"], node, 90, False)
        for topic in ("施工", "图书"):
            task = store.task_add(sid, node, f"{tag} {index} {topic} 使用两份对照资料说明过程",
                                  verification={"type": "exact", "expected": "独立记录"})["task_id"]
            store.attempt_log(task, None, 60, "ok", answer="独立记录")
        record_checkpoint(store, {"session_id": sid, "band_code": f"B{index}",
                                  "submission": "合成学员交了两份可核对记录和检查说明",
                                  "results": [{"id": "c1", "status": "pass", "evidence": "固定验收证据，两份记录逐项可查"}]})
    return sid, active["path_id"]


def measure_replan(post, workspace, tag, profile):
    with closing(Store(workspace)) as store, store.operation():
        sid, old_path = seed_course(store, tag, profile)
        before_attempts = [row["id"] for row in store.attempts(sid)]
        before = store.checkpoint_results(sid, old_path)
    draft = post("plans/replan", {"session_id": sid, "after_band": "B2", "instruction": profile[2]})
    diff = draft["diff"]
    assert diff["kept"] == ["B1", "B2"] and diff["removed"] == ["B3"] and diff["added"]
    applied = post("plans/apply_replan", {"draft_id": draft["draft_id"]})
    with closing(Store(workspace)) as store:
        assert [row["id"] for row in store.attempts(sid)] == before_attempts
        fresh = store.checkpoint_results(sid, applied["path_id"])
        assert all(fresh[band]["inherited_from"] == before[band]["eval_id"] for band in ("B1", "B2"))
        path = store.path_active(sid)["spec"]
        names = [band["name"] for band in path["bands"][2:]]
        outcomes = [node["desc"] for node in path["nodes"] if node["code"].startswith("r2_")]
        relevant = json.dumps([names, outcomes, {k: v for k, v in path["lessons"].items() if k.startswith("r2_")},
                               path["bands"][2:]], ensure_ascii=False)
        requirements = (("有界", "不收敛|发散", "振荡|交替|(-1)"),
                        ("成绩", "及格|60", "空列表|[]"))[tag == "programming"]
        assert all(any(word in relevant for word in group.split("|")) for group in requirements), relevant
    print(json.dumps({"case": tag, "added": names, "new_practice": outcomes,
                      "retained_checkpoints": 2, "usage": draft["usage"]}, ensure_ascii=False), flush=True)


def measure_grading(post, workspace):
    with closing(Store(workspace)) as store, store.operation():
        sid = store.session_open("固定判分题", "只验证开放式费用登记题")["session_id"]
        store.goal_confirm(sid, "登记消费记录")
        plan = {"session_id": sid, "first_session_minutes": 12, "teaching_mode": "practice_only",
                "bands": [{"name": "登记", "skills": [{"code": "n01", "name": "逐笔登记", "minutes": 10, "practice": "写出费用和理由"}],
                           "checkpoint": {"task": "核对两笔消费", "criteria": ["逐笔可核对"]}}],
                "first_exercises": [{"node_code": "n01", "prompt": "初始示例题", "reference": "示例解答",
                                     "minutes": 1, "hints": []}]}
        publish_plan(store, plan)
    samples = [
        ("ok", "第一行书籍20元，第二行早餐8元。分开列出是为了按类汇总并逐笔核对。"),
        ("fail", "不用登记类别或金额，把它写成一笔收入一百元就行。"),
        ("partial", "书籍20元和早餐8元各占一行。我不知道为什么要分开登记。"),
        ("undecidable", "我把答案放进一张没有上传的照片，文字里没有提供订单、金额或理由。"),
    ]
    output = {}
    for index, (expected, answer) in enumerate(samples):
        with closing(Store(workspace)) as store, store.operation():
            task = store.task_add(sid, "n01", f"试题样本 {index + 1}。{RUBRIC}", ref_answer=RUBRIC)["task_id"]
        args = {"session_id": sid, "task_id": task}
        attempt = post("learning/submit", {**args, "answer": answer})
        result = post("learning/evaluate", {**args, "attempt_id": attempt["attempt_id"]})
        output[expected] = {"observed": result["judge"], "usage": result["usage"]}
    print(json.dumps({"case": "grading", "outcomes": output}, ensure_ascii=False), flush=True)
    return all(expected == observed["observed"] for expected, observed in output.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ca", "cert", "key"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    trust = ssl.create_default_context(cafile=args.ca)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(args.cert, args.key)
    key = os.environ.get("DEEPSEEK_API_KEY") or getpass("DeepSeek test credential: ")
    model = DeepSeekResponses(key, os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"))
    token = secrets.token_urlsafe(32)
    with TemporaryDirectory(prefix="study-rc2-live-") as root, running(root, {"alpha": token}, model, tls) as endpoint:
        post = client(endpoint, token, trust)
        workspace = Path(root) / "alpha"
        data = {"question": "兰州牛肉面里的二细和三细，在通常叫法里有什么区别？"}
        assert post("knowledge/intent", data)["mode"] == "answer"
        answer = post("knowledge/answer", data)
        assert answer["answer"].strip() and not post("learning/state", {})["sessions"]
        print(json.dumps({"case": "knowledge", "course_created": False, "usage": answer["usage"]}, ensure_ascii=False), flush=True)
        measure_replan(post, workspace, "math", MATH)
        measure_replan(post, workspace, "programming", CODE)
        if not measure_grading(post, workspace):
            raise SystemExit("实际判分存在分歧，请核对输出类别")


if __name__ == "__main__":
    main()
