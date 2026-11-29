"""Check a real model's rejection and acceptance of submitted proofs in the RC3 course gate."""

from contextlib import closing
from getpass import getpass
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_core.plans import publish_plan
from learning_web.application import Application
from learning_web.provider import DeepSeekResponses
from store import Store

PROOF = {
    "statement": "证明当 n 趋于无穷时，数列 1/n 的极限为 0，且 n 从 1 开始。",
    "basis": "对于任意 epsilon 大于零，存在正整数 N，使所有 n 大于等于 N 时都有 |1/n-0| 小于 epsilon。",
    "argument": "任取 epsilon 大于零，选择整数 N 严格大于 1/epsilon。于是对所有 n 大于等于 N，有 0 < 1/n <= 1/N < epsilon。",
    "scope": "对每一个正 epsilon 都存在对应的 N，选定后不依赖具体的 n。",
    "proof": "任取 epsilon > 0，令 N = floor(1/epsilon) + 1。若 n >= N，则 n >= N > 1/epsilon，因此 |1/n - 0| = 1/n <= 1/N < epsilon。根据极限定义，1/n 趋于 0。",
    "check": "复核严格不等式 N > 1/epsilon，因而 1/N 严格小于 epsilon。量词是任意 epsilon，随后存在 N，随后所有 n >= N。",
    "example": "仅有界并不推出数列收敛，例如数列 (-1)^n 的偶数项恒为 1 而奇数项恒为 -1。",
    "explanation": "这个反例说明必须使用尾部对每个 epsilon 的统一约束，不能只从全局有界推出极限存在。",
}


def seed(root, terminal):
    with closing(Store(root)) as store, store.operation():
        sid = store.session_open(terminal, terminal)["session_id"]
        store.goal_confirm(sid, terminal)
        publish_plan(store, {"session_id": sid, "teaching_mode": "practice_only", "method_execution": True,
                            "bands": [{"name": "数列极限", "skills": [{"code": "n01", "name": "证明 1/n 的极限",
                                "minutes": 15, "practice": "用定义写一份证明与边界分析"}],
                                "checkpoint": {"task": "核对证明", "criteria": ["证明覆盖所有正 epsilon"]}}],
                            "first_exercises": [{"node_code": "n01", "prompt": "写出定义中的量词。",
                                "reference": "任意 epsilon，存在 N，所有 n 不小于 N。", "minutes": 3, "hints": []}]})
        return sid


def measure(app, sid, remove_argument):
    scope = {"session_id": sid}
    node = {**scope, "node_code": "n01"}

    def call(route, body, key=None):
        return app.execute(route, body, (sid + "-" + key) if key else None)[1]

    values = call("domain/execution", node)
    evidence = dict(PROOF)
    if remove_argument:
        evidence["argument"] = "尝试 epsilon 等于 1、0.5 和 0.1 时都可找到 N，所以不必考虑其他 epsilon。"
        evidence["proof"] = "把 epsilon 取成三个候选值逐一检查，各自存在整数 N，故所有实数 epsilon 都满足定义。"
    while values["next_step"]:
        step = values["next_step"]
        values = call("domain/step", {**node, "path_id": values["path_id"], "revision_id": values["revision_id"],
                      "step": step["id"], "evidence": {item["id"]: evidence[item["id"]] for item in step["fields"]}},
                      "submit-" + step["id"])
    assert not call("learning/state", scope)["practice"]["checkpoint_ready"]
    verdict = call("domain/review", node, "review")
    passed_gate = call("learning/state", scope)["practice"]["checkpoint_ready"]
    print(json.dumps({"case": "finite_examples" if remove_argument else "quantified_proof",
                      "model_status": verdict["status"], "checkpoint_ready": passed_gate,
                      "feedback": (verdict.get("review") or {}).get("feedback")}, ensure_ascii=False), flush=True)
    return passed_gate and verdict["status"] == "evidence_passed" if not remove_argument else not passed_gate


def main():
    key = os.environ.get("DEEPSEEK_API_KEY") or getpass("DeepSeek test credential: ")
    with TemporaryDirectory(prefix="study-method-live-") as root:
        app = Application(root, DeepSeekResponses(key, os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")))
        results = [measure(app, seed(root, "数学：严格证明数列 1/n 的极限"), remove) for remove in (True, False)]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
