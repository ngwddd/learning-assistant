"""Optional provider smoke test using synthetic data in a temporary workspace."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_web.application import Application
from learning_web.provider import DeepSeekResponses


def main():
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise SystemExit("DEEPSEEK_API_KEY is required for the live test")
    with TemporaryDirectory(prefix="study-phase5-live-") as root:
        provider = DeepSeekResponses(key, os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"))
        app = Application(root, provider, call_limit=12)

        def call(route, **body):
            return app.execute(route, body, uuid4().hex)[1]

        question = "为什么用 0 个元素作为列表筛选的边界测试？"
        answer = call("knowledge/answer", question=question)
        note_id = answer["knowledge_id"]
        note = call("network/open", id=note_id)["note"]
        assert note["answer"].strip() and note["generation"]["provider"] == "deepseek"
        batch = call("memory/import", title="Python 边界", knowledge_id=note_id, cards=[
            {"front": "筛选空列表的结果", "back": "仍是空列表"}])["batch"]
        item, = call("memory/items", batch=batch)["items"]
        branch = call("knowledge/answer", question="用不同实例深化解释", memory_id=item["id"])
        pinned = call("network/open", id=branch["knowledge_id"])["note"]["memory_basis"]
        assert pinned["revision"] == 1 and pinned["back"] == "仍是空列表"
        goal = "学会为 Python 列表筛选设计普通输入和空列表测试"
        sid = call("network/course", id=branch["knowledge_id"], goal=goal)["session_id"]
        call("goals/confirm", session_id=sid, terminal=goal)
        draft = call("plans/generate", session_id=sid)
        path = call("plans/publish", draft_id=draft["draft_id"])
        assert path["first_session"]["tasks"]
        print("PASS provider workflow: inquiry, recorded memory, explanation, published course")
        print("Review independently before recording a semantic pass:")
        print(answer["answer"])
        print(branch["answer"])
        for band in draft["outline"]:
            print(band["name"], band["skills"])


if __name__ == "__main__":
    main()
