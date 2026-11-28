"""Validate real model generation and a fixed answer over authenticated HTTPS."""

import argparse
from contextlib import closing, contextmanager
from getpass import getpass
import json
import os
from pathlib import Path
import secrets
import ssl
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from learning_web.http import make_server
from learning_web.provider import DeepSeekResponses
from store import Store


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, target):
        return None


GOAL = "我想学会用电子表格把不同消费逐笔记账，并找到分类列与金额列。请设计一个约二十分钟的简短课程。"
FIXED_QUESTION = "已知周一买书20元、买早餐8元。请写出两笔消费的类别和金额，并解释为何不能合并为一行。"
FIXED_REFERENCE = "应有书籍20元和餐饮（早餐）8元，分别一行。理由是保持每笔交易的类别和金额独立并可核对。"
FIXED_ANSWER = "第一行书籍20元，第二行餐饮（早餐）8元。分开登记后，可以按类别汇总，也能按金额核对每一笔。"


def client(base_url, token, trust):
    opener = build_opener(NoRedirect(), HTTPSHandler(context=trust))

    def post(route, data, *, key=None, status=200):
        headers = {"Content-Type": "application/json", "Idempotency-Key": key or uuid4().hex,
                   "Authorization": "Bearer " + token}
        request = Request(base_url.rstrip("/") + "/v1/" + route, data=json.dumps(data).encode(), headers=headers)
        try:
            response = opener.open(request, timeout=125)
        except HTTPError as error:
            response = error
        with response:
            body = json.load(response)
            if response.status != status:
                raise RuntimeError(f"{route}: expected {status}, got {response.status} {body.get('code', '')} {body.get('message', '')}")
            return body

    return post


def generate(post):
    sid = post("goals/open", {"raw_goal": GOAL})["session_id"]
    data = {"session_id": sid}
    post("goals/confirm", {**data, "terminal": "按交易逐笔登记，能说明类别列与金额列的不同用途", "hours_week": 1})
    draft = post("plans/generate", {**data, "materials": ["每行包含日期、类别、金额，一行仅放一笔交易。"]})
    plan = post("plans/publish", {"draft_id": draft["draft_id"]})
    state = post("learning/state", data)
    assert state["path"]["path_id"] == plan["path_id"] and plan["first_session"]["tasks"]
    return sid, plan, draft["usage"]


def review(post, sid, task_id):
    state = post("learning/state", {"session_id": sid})
    pending = next(row for row in state["pending_judgments"] if row["task_id"] == task_id)
    result = post(pending["next"]["path"], pending["next"]["arguments"])
    if result.get("judge") != "ok" or result.get("assurance") != "model_review":
        raise RuntimeError("真实模型的判分未达到固定正确答案的预期")
    return result


@contextmanager
def running(root, credentials, provider, tls):
    with make_server(("127.0.0.1", 0), root, credentials, provider=provider, tls_context=tls) as http:
        thread = Thread(target=http.serve_forever, kwargs={"poll_interval": 0.03})
        thread.start()
        try:
            yield f"https://127.0.0.1:{http.server_port}"
        finally:
            http.shutdown()
            thread.join()


def local(args, trust):
    key = os.environ.get("DEEPSEEK_API_KEY") or getpass("DeepSeek test credential: ")
    model = DeepSeekResponses(key, os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(args.cert, args.key)
    users = {name: secrets.token_urlsafe(32) for name in ("alpha", "beta")}
    with TemporaryDirectory(prefix="study-path-live-") as root:
        workspace = Path(root) / "alpha"
        with running(root, users, model, tls) as endpoint:
            post = client(endpoint, users["alpha"], trust)
            second = client(endpoint, users["beta"], trust)
            sid, plan, usage = generate(post)
            data = {"session_id": sid}
            second("learning/state", data, status=404)
            tenant = second("goals/open", {"raw_goal": "Tenant isolation check"})
            post("learning/state", {"session_id": tenant["session_id"]}, status=404)
            node = plan["first_session"]["tasks"][0]["node_code"]
            post("learning/lesson", {**data, "node_code": node, "completed": True})
            # Seed a known, separately graded item in the isolated test workspace.
            with closing(Store(workspace)) as store, store.operation():
                item = store.task_add(sid, node, FIXED_QUESTION, ref_answer=FIXED_REFERENCE,
                                      task_kind="explain", est_minutes=2)
            task_id = item["task_id"]
            submission = {**data, "task_id": task_id, "answer": FIXED_ANSWER}
            result = post("learning/submit", submission, key="fixed-answer")
            assert result["evidence"] == "pending-judge"
        with running(root, users, model, tls) as endpoint:
            post = client(endpoint, users["alpha"], trust)
            judged = review(post, sid, task_id)
        with closing(Store(workspace)) as store, store.operation():
            snapshots = {scope: store.snapshot(scope)["snapshot"] for scope in ("main", "tpl")}
            for snapshot in snapshots.values():
                store.restore(snapshot)
            actual = [dict(row) for row in store.main.execute(
                "SELECT task,status,elapsed_ms,requests,input_tokens,output_tokens FROM web_model_run ORDER BY rowid")]
        with running(root, users, None, tls) as endpoint:
            post = client(endpoint, users["alpha"], trust)
            assert post("learning/submit", submission, key="fixed-answer") == result
            state = post("learning/state", data)
            assert state["path"]["path_id"] == plan["path_id"] and not state["pending_judgments"]
        print(json.dumps({"provider": model.name, "model": model.model, "planning": usage,
                          "grade": judged["judge"], "runs": actual, "https": "verified",
                          "two_workspaces": "verified", "restart_restore_receipt": "verified"}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", nargs="?")
    parser.add_argument("--local", action="store_true", help="启动临时 HTTPS 后端并运行完整实测")
    parser.add_argument("--ca", help="用于验收的证书颁发者 PEM")
    parser.add_argument("--cert")
    parser.add_argument("--key")
    parser.add_argument("--fixed-task", nargs=2, metavar=("SESSION_ID", "TASK_ID"),
                        help="远端预先用 MCP 创建的固定题会话和题目编号")
    args = parser.parse_args()
    trust = ssl.create_default_context(cafile=args.ca)
    if args.local:
        if not (args.cert and args.key):
            parser.error("本机测试需提供 --cert 和 --key")
        return local(args, trust)
    endpoint = urlsplit(args.base_url or "")
    if endpoint.scheme != "https" or not endpoint.hostname or any(
            (endpoint.username, endpoint.password, endpoint.query, endpoint.fragment)):
        parser.error("提供私有 HTTPS 后端的 URL，凭据通过环境变量传入")
    token = os.environ.get("STUDY_WEB_SMOKE_TOKEN")
    if not token:
        parser.error("请设置 STUDY_WEB_SMOKE_TOKEN")
    post = client(args.base_url, token, trust)
    _, _, usage = generate(post)
    print(json.dumps({"planning": usage}, ensure_ascii=False))
    if args.fixed_task:
        sid, task = args.fixed_task
        post("learning/submit", {"session_id": sid, "task_id": task, "answer": FIXED_ANSWER})
        print(json.dumps({"evaluation": review(post, sid, task)["usage"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
