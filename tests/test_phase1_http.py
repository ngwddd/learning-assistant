"""Loopback HTTP/stdio and trusted model-provider acceptance."""

from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from socket import create_connection
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
import unittest

from errors import ToolError
from learning_web.http import make_server
from learning_web.provider import Generation
from tests.test_golden_baseline import client


def review_fixture(context, verdict="ok", reason="逐项核对了本题目标与学习者的作答"):
    status = {"ok": "correct", "partial": "partial", "fail": "incorrect", "undecidable": "missing"}[verdict]
    criteria = context.get("frozen_criteria", [{"id": "符合本题要求"}])
    return {"verdict": verdict, "reason": reason, "checks": [{
        "criterion": item["id"], "required": True, "status": status,
        "evidence": context.get("answer", "")[:40], "feedback": reason,
    } for item in criteria]}


class FixtureModel:
    name = "fixture"
    model = "fixed"
    capabilities = frozenset({"structured_output"})

    def __init__(self):
        self.calls = []
        self.open_answer = False
        self.failure = None
        self.verdict = 'ok'

    def generate(self, task, instructions, context, schema, *, max_output_tokens, on_request=None):
        if on_request:
            on_request()
        self.calls.append((task, context))
        if self.failure:
            raise ToolError(self.failure, "模拟模型请求失败")
        if task == "practice_alignment":
            return Generation({"aligned": True, "reason": "练习考查讲解的记账规则"}, "fixture", 40, 20)
        if task == "answer_review":
            return Generation(review_fixture(context, self.verdict), "fixture", 40, 20)
        if task == "reasoning_check":
            return Generation({"supported": [item["id"] for item in context["checks"]]}, "fixture", 25, 5)
        candidate = {
            "bands": [{"name": "登记固定支出", "skills": [{
                "code": "n01", "name": "记录两笔支出", "practice": "分别登记公交和午餐费用", "minutes": 25,
                "requires": [], "teaching": {"minutes": 4, "explanation": "同一天的不同消费单独登记，每行写金额和类别。",
                "example": {"prompt": "咖啡八元和书本十元如何记录？", "walkthrough": "分两行写咖啡八元和书本十元。"}}}],
                "checkpoint": {"task": "交一张支出明细", "criteria": ["可查证每笔记录"]}}],
            "first_exercises": [{"prompt": "公交四元和午餐十一元一共多少钱？",
                "reference": "独立答案键 15", "hints": ["先找两笔金额", "把两个金额相加", "验证总和"],
                "minutes": 7, "answer_type": "open" if self.open_answer else "numeric", "expected": "15",
                "unit": "", "criteria": [{"text": "合计金额正确", "kind": "result"}]}],
            "out_of_scope": ["贷款和信用对账"], "first_session_minutes": 15,
        }
        return Generation(candidate, "fixture", 100, 300)


@contextmanager
def running(root, model, **options):
    credentials = {"alpha": "a" * 40, "beta": "b" * 40}
    with make_server(("127.0.0.1", 0), root, credentials, provider=model,
                     origins=("https://allowed.example",), **options) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            def call(route, args, *, key=None, token="alpha", origin=None):
                headers = {"Content-Type": "application/json", "Idempotency-Key": key or uuid4().hex}
                if token:
                    headers["Authorization"] = "Bearer " + credentials[token]
                if origin:
                    headers["Origin"] = origin
                url = f"http://127.0.0.1:{server.server_port}/v1/{route}"
                try:
                    response = urlopen(Request(url, data=json.dumps(args).encode(), headers=headers), timeout=30)
                except HTTPError as error:
                    response = error
                with response:
                    return response.status, json.load(response)
            yield call
        finally:
            server.shutdown()
            thread.join(10)
            assert not thread.is_alive(), "HTTP accept thread did not stop"


class PhaseOneHTTPTest(unittest.TestCase):
    def test_hosted_connection_limit_returns_retryable_response(self):
        with TemporaryDirectory() as root, make_server(
                ("127.0.0.1", 0), root, {"alpha": "a" * 40}, max_connections=96) as server:
            worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            worker.start()
            try:
                with ExitStack() as connections:
                    for _ in range(96):
                        socket = connections.enter_context(create_connection(server.server_address, timeout=5))
                        socket.sendall(b"GET /healthz HTTP/1.1\r\nHost: localhost\r\n")
                    deadline = monotonic() + 5
                    while server.slots._value and monotonic() < deadline:
                        sleep(0.01)
                    self.assertEqual(server.slots._value, 0)
                    with self.assertRaises(HTTPError) as response:
                        urlopen(f"http://127.0.0.1:{server.server_port}/readyz", timeout=5)
                    with response.exception as overloaded:
                        self.assertEqual((overloaded.code, overloaded.headers["Retry-After"]), (503, "1"))
                        self.assertEqual(json.load(overloaded)["code"], "E_BUSY")
                    with urlopen(f"http://127.0.0.1:{server.server_port}/healthz", timeout=5) as health:
                        self.assertTrue(json.load(health)["ok"])
            finally:
                server.shutdown()
                worker.join(5)

    def test_unlimited_workspace_bypasses_budget_without_skipping_accounting(self):
        with TemporaryDirectory() as root, running(root, FixtureModel(), call_limit=1,
                                                   unlimited_workspaces=("alpha",)) as call:
            for name in ("alpha", "beta"):
                sid = call("goals/open", {"raw_goal": "学习记账"}, token=name)[1]["session_id"]
                scope = {"session_id": sid}
                self.assertEqual(call("goals/confirm", {**scope, "terminal": "学习记账"}, token=name)[0], 200)
                status = call("plans/generate", scope, token=name)
                if name == "alpha":
                    self.assertEqual(status[0], 200, status)
                    usage = call("model/status", {}, token=name)[1]
                    self.assertIsNone(usage["call_limit"])
                    self.assertIsNone(usage["token_limit"])
                    self.assertEqual(usage["requests"], 2)
                    self.assertGreater(usage["metered_tokens"], 0)
                else:
                    self.assertEqual(status[0], 200, status)
                    self.assertTrue(status[1]["exercise_pending"])
                    retried = call("plans/generate", {**scope, "repair_draft_id": status[1]["draft_id"]}, token=name)
                    self.assertTrue(retried[1]["exercise_pending"])
                    self.assertEqual(call("model/status", {}, token=name)[1]["call_limit"], 1)
                    self.assertEqual(call("model/status", {}, token=name)[1]["requests"], 1)

    def open(self, call):
        goal = "我想用电子表格记录每月开支"
        response = call("goals/open", {"raw_goal": goal}, key="new-course:" + uuid4().hex)
        self.assertEqual(response[0], 200, response)
        sid = response[1]["session_id"]
        result = call("goals/confirm", {"session_id": sid, "terminal": goal, "hours_week": 1})
        self.assertEqual(result[0], 200, result)
        return sid

    def publish(self, call, sid):
        first = call("plans/generate", {"session_id": sid, "materials": ["两笔账须分开列出"]})
        self.assertEqual(first[0], 200, first)
        self.assertNotIn("独立答案键", str(first))
        second = call("plans/publish", {"draft_id": first[1]["draft_id"]})
        self.assertEqual(second[0], 200, second)
        self.assertNotIn("独立答案键", str(second))
        self.assertNotIn("expected", str(second))
        return second[1]

    def test_deterministic_path_restarts_and_matches_mcp(self):
        with TemporaryDirectory() as root:
            model = FixtureModel()
            with running(root, model) as call:
                sid = self.open(call)
                args = {"session_id": sid}
                self.assertEqual(call("learning/state", args, token=None)[0], 401)
                self.assertEqual(call("learning/state", args, origin="https://other.example")[0], 403)
                self.assertEqual(call("learning/state", args, token="beta")[0], 404)
                plan = self.publish(call, sid)
                draft_state = call("learning/state", args)[1]
                with client(Path(root) / "alpha") as mcp:
                    actual = mcp.ok("learning_state", args)
                    self.assertEqual(draft_state["path"]["path_id"], actual["path"]["path_id"])
                    self.assertEqual(draft_state["next_action"], actual["next_action"])
                task = plan["first_session"]["tasks"][0]["id"]
                answer = {**args, "task_id": task, "answer": "15"}
                self.assertEqual(call("learning/submit", {**answer, "result": "ok"})[0], 400)
                self.assertEqual(call("learning/submit", answer, token="beta")[0], 404)
                self.assertEqual(call("learning/lesson", {**args, "node_code": "n01", "completed": True})[0], 200)
                submitted = call("learning/submit", answer, key="task-one")
                self.assertEqual((submitted[0], submitted[1].get("assurance")), (200, "deterministic"), submitted)
                self.assertEqual(call("learning/submit", answer, key="task-one"), submitted)
                self.assertEqual(call("learning/submit", {**answer, "answer": "14"}, key="task-one")[0], 409)
            with running(root, None) as call:
                restarted = call("learning/state", args)
                self.assertEqual(restarted[0], 200)
                self.assertEqual(restarted[1]["path"]["path_id"], plan["path_id"])
                self.assertEqual(call("learning/submit", answer, key="task-one"), submitted)
                self.assertEqual(call("plans/generate", args)[1]["code"], "E_MODEL_CONFIG")

            with running(root, model) as call:
                stale = call("plans/generate", args)[1]["draft_id"]
                self.assertEqual(call("goals/confirm", {**args, "terminal": "改为登记公司月度报销"})[0], 200)
                self.assertEqual(call("plans/publish", {"draft_id": stale})[0], 409)
                self.assertEqual(call("learning/day", args)[1]["code"], "E_CONFLICT")
                with client(Path(root) / "alpha") as mcp:
                    self.assertEqual(mcp.call("day_start", args)[1]["code"], "E_CONFLICT")

    def test_model_failure_preserves_active_path_and_pending_answer(self):
        with TemporaryDirectory() as root:
            model = FixtureModel()
            model.open_answer = True
            with running(root, model, call_limit=4) as call:
                sid = self.open(call)
                args = {"session_id": sid}
                plan = self.publish(call, sid)
                task = plan["first_session"]["tasks"][0]["id"]
                self.assertEqual(call("learning/lesson", {**args, "node_code": "n01", "completed": True})[0], 200)
                _, submission = call("learning/submit", {**args, "task_id": task, "answer": "合计十五元"})
                self.assertEqual(submission["evidence"], "pending-judge")
                evaluation = {**args, "task_id": task, "attempt_id": submission["attempt_id"]}
                self.assertEqual(call("learning/evaluate", evaluation, token="beta")[0], 404)
                model.failure = "E_MODEL_TIMEOUT"
                self.assertEqual(call("learning/evaluate", evaluation)[0], 504)
                self.assertEqual(call("learning/state", args)[1]["pending_judgments"][0]["task_id"], task)
                model.failure = None
                status, result = call("learning/evaluate", evaluation)
                self.assertEqual((status, result.get("assurance")), (200, "model_review"), result)
                self.assertEqual(call("plans/generate", args)[1]["code"], "E_MODEL_BUDGET")
                self.assertEqual(call("learning/state", args)[1]["path"]["path_id"], plan["path_id"])
                self.assertEqual(len(model.calls), 4)
