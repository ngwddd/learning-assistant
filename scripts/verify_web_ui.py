"""Browser regression for layout, language, review and dictation lifecycle."""
import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright


ASSETS = Path(__file__).resolve().parents[1] / "learning_web" / "static"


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel")
    args = parser.parse_args()
    with sync_playwright() as playwright, playwright.chromium.launch(channel=args.channel) as browser:
        for width in (390, 1024, 1440):
            verify(browser, width)


if __name__ == "__main__":
    main()
