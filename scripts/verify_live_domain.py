"""Real DeepSeek Phase 3 verification through the authenticated loopback workbench."""

from argparse import ArgumentParser
from getpass import getpass
import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_web.http import make_server
from learning_web.provider import DeepSeekResponses
from scripts.verify_live_http import client

CASES = {
    "math_beginner": ("数学：理解并证明交替数列有界但不收敛", "尚未掌握子列，不能独立证明", "proof"),
    "math_expert": ("数学：理解并证明交替数列有界但不收敛", "资深数学研究者，已能独立证明子列定理", "proof"),
    "programming": ("Python 编程：实现筛选成绩，独立测试空输入和边界", "已掌握 Python 基本循环", "code"),
    "running": ("跑步专家：学习耐力训练的记录、恢复及周期复盘", "多年跑步经验", "training"),
}
EXPECTED_STEPS = {"proof": ["theory", "derive", "proof", "counterexample"],
                  "code": ["design", "implementation", "tests", "debug"],
                  "training": ["assess", "practice", "recovery", "reflect"]}


def exercise(post, name):
    goal, baseline, method = CASES[name]
    scope = {"session_id": post("goals/open", {"raw_goal": goal})["session_id"]}
    post("goals/confirm", {**scope, "terminal": goal, "constraints": {"baseline": baseline}})
    if name == "running":
        post("domain/research", {**scope, "topic": "running endurance training recovery", "depth": "R2"})
    draft = post("plans/generate", scope)
    path = post("plans/publish", {"draft_id": draft["draft_id"]})
    strategy = post("domain/strategy", scope)
    course = post("learning/state", scope)["path"]["spec"]
    eligible = [item for item in course["nodes"] if strategy["nodes"][item["code"]]["method"] == method]
    if not eligible:
        raise AssertionError(f"Model plan did not produce a node for {method}: {draft['outline']}")
    chain = post("domain/execution", {**scope, "node_code": eligible[0]["code"]})
    assert [item["id"] for item in chain["steps"]] == EXPECTED_STEPS[method]
    print(json.dumps({"case": name, "support": strategy["profile"]["support"], "steps": EXPECTED_STEPS[method],
                      "outline": draft["outline"], "target": eligible[0]["name"],
                      "first_task": path["first_session"]["tasks"][0]["prompt"],
                      "usage": draft["usage"]}, ensure_ascii=False), flush=True)
    return draft["outline"], strategy["profile"]["support"]


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", choices=CASES)
    args = parser.parse_args()
    key = os.environ.get("DEEPSEEK_API_KEY") or getpass("DeepSeek test credential: ")
    model = DeepSeekResponses(key, os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"))
    token = secrets.token_urlsafe(32)
    outputs = {}
    failures = []
    with TemporaryDirectory(prefix="study-domain-live-") as root, make_server(
        ("127.0.0.1", 0), root, {"live": token}, provider=model, call_limit=30
    ) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.03})
        thread.start()
        try:
            post = client(f"http://127.0.0.1:{server.server_port}", token, None)
            for name in args.case or CASES:
                try:
                    outputs[name] = exercise(post, name)
                except (RuntimeError, AssertionError, IndexError) as error:
                    failures.append(name)
                    print(json.dumps({"case": name, "failure": str(error)}, ensure_ascii=False), flush=True)
            if "math_beginner" in outputs and "math_expert" in outputs:
                beginner, expert = outputs["math_beginner"], outputs["math_expert"]
                if beginner[0] == expert[0] or (beginner[1], expert[1]) != ("guided", "independent"):
                    failures.append("math_adaptation")
        finally:
            server.shutdown()
            thread.join()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
