"""Exercise ordinary research, query and history flows against a loopback fixture."""

import json
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from learning_ai.provider import Generation
from learning_services.course import infer_intent
from learning_web.backup import backup, restore
from learning_web.http import make_server
from scripts.verify_web_ux_fix206 import launch
from store import Store
from tests.test_phase2 import create
from tests.test_review_ui import QuizModel

TOKEN = "a" * 40


class StudyModel(QuizModel):
    def generate(self, task, instructions, context, schema, **kwargs):
        if task == "interpret_goal":
            kwargs["on_request"]()
            return Generation({"mode": "answer"}, "fixture", 20, 20)
        if task == "knowledge_answer":
            kwargs["on_request"]()
            response = {
                "title": "同主题学习记录",
                "answer": "电压除以电流。\n<<EN>>\nDivide voltage by current.",
                "followups": ["如何校对另一组？"],
                "inquiry_practice": {
                    "prompt_zh": "求电阻。", "prompt_en": "Find the resistance.",
                    "solution_zh": "参考值为 4 Ω。", "solution_en": "The reference value is 4 ohms.",
                },
            }
            return Generation({k: response[k] for k in schema["properties"]}, "fixture", 20, 20)
        return super().generate(task, instructions, context, schema, **kwargs)


def opening(browser, url):
    context = browser.new_context(viewport={"width": 390, "height": 750})
    context.add_init_script(f"sessionStorage.setItem('study-access', '{TOKEN}')")
    page = context.new_page()
    page.goto(url)
    expect(page.locator("#question")).to_be_visible()
    return page


def button(page, title):
    return page.get_by_role("button", name=title, exact=True)


def check_entry(page):
    field = page.locator("#question")
    field.fill("    ")
    page.locator("#go").click()
    assert field.evaluate("el=>el.validationMessage") == "请先输入实际内容，不能只有空格。"
    assert [infer_intent(x) for x in ("What is a flashcard?", "Quiz me on equivalent fractions.",
            "What’s a timed exam?", "Give me a timed exam")] == ["answer", "memory", "answer", "exam"]
    page.locator("#settings-menu summary").click()
    page.locator("#locale").click()
    page.locator("#settings-menu summary").click()
    pending = []
    def hold(route):
        pending.append(route)
    page.route("**/v1/knowledge/intent", hold)
    field.fill("My goal is to understand algebra.")
    with page.expect_request("**/v1/knowledge/intent"):
        page.locator("#go").click()
    field.fill("My goal is to understand electric circuits.")
    pending[0].continue_()
    expect(page.locator("#status")).to_have_text("Your input changed. Start again to use the updated text.")
    expect(field).to_have_value("My goal is to understand electric circuits.")
    page.unroute("**/v1/knowledge/intent", hold)
    page.locator("#go").click()
    expect(page.get_by_role("heading", name="Choose a learning mode", exact=True)).to_be_visible()
    for title in ("Understand · Explain", "Explore · Explore", "Learn · Create learning path", "Review · Choose a quiz length"):
        expect(button(page, title)).to_be_visible()


def check_inquiry(page):
    page.locator("#mode-choice summary").click()
    page.locator('[data-mode="answer"]').click()
    page.locator("#question").fill("怎样求电阻？")
    page.locator("#go").click()
    answer = page.locator(".practice-block textarea")
    answer.fill("4 Ω")
    reveal = button(page, "查看参考解析")
    reveal.press("Enter")
    solution = page.locator(".practice-solution")
    expect(solution).to_be_focused()
    expect(reveal).to_have_attribute("aria-expanded", "true")
    page.locator("#result summary").filter(has_text="复习与资料").click()
    button(page, "相关视频").click()
    button(page, "返回讲解").click()
    expect(answer).to_have_value("4 Ω")
    expect(solution).to_be_visible()
    page.locator("#result summary").filter(has_text="继续追问").click()
    field = page.get_by_role("textbox", name="你在哪一步卡住了？", exact=True)
    field.fill("怎样更精确地计算第一组？")
    pending = []
    page.route("**/v1/knowledge/answer", lambda route: pending.append(route))
    with page.expect_request("**/v1/knowledge/answer"):
        button(page, "提交追问").click()
    field.fill("我另外想问第二组怎么核对。")
    pending[0].continue_()
    button(page, "返回上一级问题").click()
    expect(field).to_have_value("我另外想问第二组怎么核对。")


def open_network(page):
    page.locator("#history-page").click()
    expect(page.locator(".sidebar")).to_be_visible()
    more = page.locator(".workspace-tools")
    if more.get_attribute("open") is None:
        more.locator("summary").click()
    page.locator("#knowledge-network").click()
    expect(page.get_by_role("heading", name="知识网络", exact=True)).to_be_visible()


def check_network(page, post):
    for q in ("Metal calibration reference", "Liquid calibration reference"):
        post("knowledge/answer", {"question": q, "mode": "explore"})
    open_network(page)
    query = page.get_by_role("textbox", name="搜索问题或回答", exact=True)
    pending = []
    def hold(route):
        pending.append(route)
    page.route("**/v1/network/list", hold)
    for label in ("Metal", "Liquid"):
        query.fill(label)
        with page.expect_request("**/v1/network/list"):
            query.press("Enter")
    pending[0].continue_()
    expect(query).to_have_value("Liquid")
    pending[1].continue_()
    expect(button(page, "Liquid calibration reference")).to_be_visible()
    expect(button(page, "Metal calibration reference")).to_have_count(0)
    page.unroute("**/v1/network/list", hold)
    button(page, "Liquid calibration reference").click()
    button(page, "如何校对另一组？").click()
    button(page, "返回上一级问题").click()
    expect(button(page, "查看探索分支")).to_be_visible()
    button(page, "返回知识网络").click()
    expect(query).to_have_value("Liquid")
    button(page, "Liquid calibration reference").click()
    button(page, "归档知识记录").click()
    expect(query).to_have_value("Liquid")
    button(page, "含归档记录").click()
    button(page, "Liquid calibration reference · 已归档").click()
    expect(page.get_by_text("此记录已归档。追问只沿用原问题；引用上一条回答前请先恢复知识记录。", exact=True)).to_be_visible()
    expect(button(page, "恢复知识记录")).to_be_visible()


def check_history(page, post, root):
    for n in range(28):
        post("knowledge/answer", {"question": f"同题名实际题面 {n:02}", "mode": "explore"})
    page.locator("#history-page").click()
    first = post("workspace/recent", {})
    cursor = first["next"]
    expected = post("workspace/recent", {"before_id": cursor})["history"]
    hidden = next(item for item in first["history"] if item["id"] == cursor)
    expect(page.locator("#recent .history-subtitle").first).to_be_visible()
    names = page.locator("#recent .history-row button[data-study-aria]").evaluate_all(
        "xs=>xs.map(n=>n.getAttribute('aria-label'))")
    assert len(names) == len(set(names))
    assert {name.rsplit(" · ", 1)[-1] for name in names} == {item["id"][:8] for item in first["history"]}
    post("workspace/hide", {"id": cursor, "kind": "inquiry"})
    assert [n["id"] for n in post("workspace/recent", {"before_id": cursor})["history"]] == [n["id"] for n in expected]
    expect(button(page, "加载更早的记录")).to_be_visible()
    button(page, "加载更早的记录").click()
    expect(page.locator("#recent .history-row")).to_have_count(25 + len(expected))
    assert not post("network/open", {"id": cursor})["note"]["archived"]
    ordinary = post("network/list", {"query": hidden["question_preview"]})["nodes"]
    assert [item["id"] for item in ordinary] == [cursor]
    dest = restore(backup(root / "alpha", root / "archives"), root / "restore")
    with closing(Store(dest)) as restored:
        row = restored.main.execute("SELECT archived,generation FROM knowledge_note WHERE id=?", (cursor,)).fetchone()
        assert row["archived"] == 0 and json.loads(row["generation"])["history_hidden"] == 1


def check_ability(page, call):
    for _ in range(13):
        create(call)
    page.locator("#history-page").click()
    page.locator("#ability-profile").click()
    expect(button(page, "下一页")).to_be_visible()
    button(page, "下一页").click()
    expect(button(page, "上一页")).to_be_visible()
    button(page, "上一页").click()
    expect(button(page, "下一页")).to_be_visible()


def verify():
    with TemporaryDirectory() as tmp, make_server(("127.0.0.1", 0), tmp, {"alpha": TOKEN},
            provider=StudyModel(), call_limit=180, requests_per_minute=999) as server, sync_playwright() as runtime:
        root = Path(tmp)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{server.server_port}/"

        def call(route, params, **kwargs):
            del kwargs
            req = Request(url + "v1/" + route, data=json.dumps(params).encode(), headers={
                "Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json",
                "Idempotency-Key": uuid4().hex,
            })
            try:
                res = urlopen(req, timeout=8)
            except HTTPError as error:
                res = error
            with res:
                return res.status, json.load(res)

        def post(route, params):
            status, response = call(route, params)
            assert status == 200, (route, status, response)
            return response

        browser = launch(runtime.chromium)
        try:
            for fn, args in ((check_entry, ()), (check_inquiry, ()), (check_network, (post,)),
                             (check_ability, (call,)), (check_history, (post, root))):
                page = opening(browser, url)
                fn(page, *args)
                page.context.close()
                print(fn.__name__ + " passed", flush=True)
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    verify()
