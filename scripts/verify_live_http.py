"""Private, explicit real-service smoke test. Uses one synthetic course and logs no answers or keys."""

import argparse
import json
import os
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, target):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    args = parser.parse_args()
    endpoint = urlsplit(args.base_url)
    if endpoint.scheme != "https" and (endpoint.scheme != "http" or endpoint.hostname not in ("127.0.0.1", "localhost")):
        parser.error("局域网以外的验收请使用 HTTPS")
    if endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
        parser.error("服务 URL 不应包含凭据、参数或片段")
    token = os.environ.get("STUDY_WEB_SMOKE_TOKEN")
    if not token:
        parser.error("请在环境变量设置测试工作区访问令牌 STUDY_WEB_SMOKE_TOKEN")

    opener = build_opener(NoRedirect())

    def post(path, data):
        request = Request(args.base_url.rstrip("/") + "/v1/" + path, data=json.dumps(data).encode(),
                          headers={"Content-Type": "application/json", "Idempotency-Key": uuid4().hex,
                                   "Authorization": "Bearer " + token})
        with opener.open(request, timeout=125) as response:
            return json.load(response)

    goal = ("我想练习把一周里买书和早餐的支出记到电子表格，每笔一行。"
            "本次请生成一个用文字解释为何两笔支出要分行的首练，使用开放式判分。")
    sid = post("goals/open", {"raw_goal": goal})["session_id"]
    lesson_args = {"session_id": sid}
    post("goals/confirm", {**lesson_args, "terminal": "能按每笔一行记录两笔消费", "hours_week": 1})
    draft = post("plans/generate", {**lesson_args, "materials": ["每行填写日期、类别和金额。"]})
    plan = post("plans/publish", {"draft_id": draft["draft_id"]})
    first = plan["first_session"]["tasks"][0]
    post("learning/lesson", {**lesson_args, "node_code": first["node_code"], "completed": True})
    answer = post("learning/submit", {**lesson_args, "task_id": first["id"],
                  "answer": "两笔消费分别记一行。第一行写书籍和二十元，第二行写早餐和八元，这样每笔金额和类别可追溯。"})
    if answer["evidence"] != "pending-judge":
        raise SystemExit("需要开放式题目以验证真实模型判分")
    result = post("learning/evaluate", {**lesson_args, "task_id": first["id"], "attempt_id": answer["attempt_id"]})
    state = post("learning/state", lesson_args)
    assert result["assurance"] == "model_review" and state["path"]["path_id"] == plan["path_id"]
    print(json.dumps({"session_id": sid, "path_id": plan["path_id"], "result": result["judge"],
                      "planning_usage": draft["usage"], "evaluation_usage": result["usage"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
