"""Optional credentialed check with synthetic materials against DeepSeek."""

from getpass import getpass
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning_web.application import Application
from learning_web.provider import DeepSeekResponses


def main():
    api_key = os.environ.get("DEEPSEEK_API_KEY") or getpass("DeepSeek test credential: ")
    with TemporaryDirectory(prefix="study-phase4-live-") as workspace:
        app = Application(workspace, DeepSeekResponses(api_key, os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")))

        def post(route, data, key):
            return app.execute(route, data, key)[1]

        candidates = post("memory/extract", {"material": "serene means calm and peaceful. Swift means moving quickly.",
                                              "count": 2}, "extract")
        assert len(candidates["cards"]) == 2 and all(card["front"] and card["back"] for card in candidates["cards"])
        data = {"title": "A synthetic science review", "cards": [{"front": "Why does ice float on liquid water?",
                "back": "Solid ice has lower density than liquid water, because the crystalline structure leaves more space.",
                "kind": "open"}]}
        batch = post("memory/import", data, "create")["batch"]
        card, = post("memory/items", {"batch": batch}, None)["items"]
        for number, (answer, expected) in enumerate([
            ("Ice is less dense than liquid water because its open crystal structure takes more space.", "correct"),
            ("Ice floats because solid ice is denser than liquid water.", "miss"),
        ]):
            event = post("memory/start", {"id": card["id"], "direction": "forward", "mode": "quick"}, f"start-{number}")
            event = {"event_id": event["event_id"]}
            assert post("memory/recall", {**event, "action": "submit", "answer": answer}, f"answer-{number}")["verdict"] == "pending"
            review = post("memory/model_review", event, f"review-{number}")
            assert review["verdict"] == expected, review
            print("Open recall", expected, "passed", flush=True)
        practice = post("practice/suggest", {"goal": "练习为一段 Python 成绩筛选程序编写边界测试",
                                             "domain": "编程项目", "count": 3}, "practice")
        assert 0 < len(practice["tasks"]) <= 3 and all(isinstance(text, str) and text.strip() for text in practice["tasks"])
        assert not post("practice/list", {}, None)["plans"]
        print("Practice candidates generated without starting a plan", flush=True)


if __name__ == "__main__":
    main()
