"""Browser regression for layout, language, review and dictation lifecycle."""
import argparse
from math import isclose, radians, sin
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from errors import ToolError
from learning_ai.provider import Generation
from learning_web.http import make_server
from tests.test_phase2 import WebModel


ASSETS = ROOT / "learning_web" / "static"


def serve_assets(route):
    name = route.request.url.split("/", 3)[-1]
    if name == "v1/auth/workspace":
        route.fulfill(status=204)
    elif name.startswith("v1/"):
        route.fulfill(json={"history": []})
    else:
        route.fulfill(path=ASSETS / (name or "index.html"))


def verify(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 860}, is_mobile=width < 600,
                            has_touch=width < 600)
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.route("https://study.test/**", serve_assets)
    page.clock.install()
    page.add_init_script("""
      window.SpeechRecognition = class {
        start() { window.capture = this; this.starts = (this.starts || 0) + 1; }
        stop() { this.onend(); }
        abort() { this.aborted = true; }
      };
    """)
    page.goto("https://study.test/")
    page.evaluate(r"""drawInquiry('Database', '# 表和字段\n解释\n<<EN>>\n# Tables and columns\nExplanation', 'test')""")
    result = page.locator("#result").bounding_box()
    rail = page.locator("#learning-points").bounding_box()
    assert abs(result["x"] + result["width"] / 2 - width / 2) <= 1
    if width >= 1024:
        assert rail["x"] + rail["width"] < result["x"]
    else:
        assert rail["y"] + rail["height"] <= result["y"]
    page.locator("#settings-menu summary").click()
    page.locator("#locale").click()
    assert "Tables and columns" in page.locator("#learning-points").inner_text()
    assert "表和字段" not in page.locator("#learning-points").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator("nav").get_attribute("aria-label") == "Main navigation"
    angles = (90, 0, 30)
    values = (0.4, 0, 0.2)
    assert all(isclose(.4 * 2 * .5 * sin(radians(angle)), value, abs_tol=1e-9)
               for angle, value in zip(angles, values))
    formula = "At 90°, sinθ = 1. For 0°, sinθ =\n0. At 30°, sinθ = 0.5 and F = 0.2 N."
    page.evaluate("(formula) => drawInquiry('Force on a wire with a very long original question', formula, 'force')", formula)
    assert page.locator("#result ol").count() == 0
    assert "sinθ = 0." in page.locator("#result .answer").inner_text()
    assert page.locator("#learning-points").is_hidden()

    page.evaluate("""courseExercise({sid:'test', code:'n01', title:'Database', data:{},
        unit:{name:'Tables', practice:'Read a row'}}, {id:'example', prompt:'1）定义 2）举例'})""")
    assert page.locator("#result ol li").count() == 2
    voice = page.locator("#result .dictation")
    voice.click()
    assert page.evaluate("capture.continuous === true")
    page.evaluate("capture.onend()")
    assert page.evaluate("capture.starts === 2")
    page.clock.fast_forward(58_000)
    assert voice.inner_text() == "Stop dictation"
    page.evaluate("""capture.onresult({resultIndex:0,results:[{isFinal:true,0:{transcript:'a table'}}]})""")
    assert page.locator("#result textarea").input_value() == "a table"
    page.clock.fast_forward(2_100)
    assert voice.inner_text() == "Dictate"
    voice.click()
    page.evaluate("studyPage('home')")
    assert page.evaluate("capture.aborted && speechSession === undefined")
    page.evaluate("""openQuiz('test', 'Database', {items:[{en:'Choose', zh:'选出',
      options_en:['A','B','C','D'], options_zh:['甲','乙','丙','丁'], selected:0, correct:0,
      explanation_en:'Explanation', explanation_zh:'解释'}]}, () => {})""")
    page.get_by_role("button", name="Try again").click()
    page.get_by_role("button", name="B", exact=True).click()
    page.get_by_role("button", name="See first attempt").click()
    assert page.get_by_text("Correct", exact=True).is_visible()
    assert not failures, failures
    page.close()
    print(f"Browser regression passed at {width}px", flush=True)


class AuditModel(WebModel):
    generations = 0

    def generate(self, task, instructions, context, schema, **kwargs):
        if task == "knowledge_answer":
            kwargs["on_request"]()
            return Generation({
                "title": "导线的磁力", "followups": [],
                "answer": "# 夹角\nF = BIL sinθ。方向只在力非零时讨论。\n<<EN>>\n# Angle\nF = BIL sinθ.",
                "inquiry_practice": {
                    "prompt_zh": "磁场与导线夹角改为 30°，计算力。", "prompt_en": "Change the wire-field angle to 30°.",
                    "solution_zh": "参考值 0.2 N。", "solution_en": "The worked value is 0.2 N.",
                },
            }, "audit", 30, 20)
        if task == "course_plan":
            self.generations += 1
            if self.generations == 1:
                raise ToolError("E_MODEL_UPSTREAM", "模拟一次生成失败")
        return super().generate(task, instructions, context, schema, **kwargs)


def verify_draft_flow(browser):
    model = AuditModel()
    with TemporaryDirectory() as root, make_server(("127.0.0.1", 0), root,
                                                   {"alpha": "a" * 40}, provider=model) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
        thread.start()
        page = browser.new_page()
        try:
            page.add_init_script("sessionStorage.setItem('study-access', 'a'.repeat(40))")
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.get_by_text("学习方式", exact=True).click()
            page.locator("[data-mode=answer]").click()
            page.locator("#question").fill("请解释磁场中的导线")
            page.locator("#go").click()
            page.get_by_role("heading", name="导线的磁力").wait_for()
            solution = page.get_by_text("参考值 0.2 N。", exact=True)
            assert solution.is_hidden()
            page.locator("#result textarea").first.fill("0.2 N")
            page.get_by_role("button", name="核对我的答案").click()
            solution.wait_for()
            page.get_by_role("button", name="生成学习路径").click()
            page.get_by_text("模拟一次生成失败", exact=True).wait_for()
            page.get_by_role("button", name="生成学习路径").click()
            page.get_by_role("heading", name="课程预览").wait_for()
            page.reload()
            page.get_by_role("heading", name="课程预览").wait_for()
            assert model.generations == 2
            page.locator("#home").click()
            page.get_by_text("学习方式", exact=True).click()
            page.locator("[data-mode=learn]").click()
            page.locator("#question").fill("另一个目标")
            page.locator("#go").click()
            resume = page.get_by_role("button", name="继续草案", exact=True)
            resume.wait_for()
            page.once("dialog", lambda dialog: dialog.dismiss())
            page.get_by_role("button", name="放弃草案", exact=True).click()
            assert resume.is_visible()
            resume.click()
            page.get_by_role("button", name="开始第一节").click()
            page.get_by_text("基础概念", exact=True).wait_for()
            assert model.generations == 2
            page.locator("#history-page").click()
            page.locator("#recent").get_by_text("已开始课程", exact=True).wait_for()
            assert page.locator("#recent").get_by_text("已开始课程", exact=True).count() == 1
            assert page.locator("#recent").get_by_text("课程草案", exact=True).count() == 0
        finally:
            page.close()
            server.shutdown()
            thread.join()
    print("Browser draft retry, resume, cancel and publication passed.", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel")
    args = parser.parse_args()
    with sync_playwright() as playwright, playwright.chromium.launch(channel=args.channel) as browser:
        for width in (390, 1024, 1440):
            verify(browser, width)
        verify_draft_flow(browser)


if __name__ == "__main__":
    main()
