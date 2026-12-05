"""Synthetic Playwright checks for the v0.4.5 web accessibility repairs."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from tests.test_accounts import AccountTests, Client, NEW_PASSWORD, OLD_PASSWORD, account_server


def chrome_executable():
    override = os.environ.get("STUDY_TEST_CHROME")
    if override:
        return override
    system_chrome = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
    return str(system_chrome) if system_chrome.is_file() else None


def launch(browser_type, **options):
    executable = chrome_executable()
    return browser_type.launch(**({"executable_path": executable} if executable else {}), **options)


def login(page, origin, username="Original", password=OLD_PASSWORD):
    page.goto(origin + "/login")
    page.locator("#login-name").fill(username)
    page.locator("#login-secret").fill(password)
    page.locator('#login-form [type="submit"]').click()
    page.wait_for_url("**/app")
    expect(page.locator("#question")).to_be_visible()


def contrast(page):
    return page.locator("#login-name").evaluate(
        r"""el => {
          const rel = s => {
            const rgb = s.match(/\d+/g).map(Number).slice(0, 3).map(v => v / 255);
            return rgb.map(v => v < .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
              .reduce((total, x, i) => total + x * [.2126, .7152, .0722][i], 0);
          };
          const [a,b] = [rel(getComputedStyle(el).borderColor),
            rel(getComputedStyle(el.closest(".login-card")).backgroundColor)].sort((a,b) => b-a);
          return (a + .05) / (b + .05);
        }"""
    )


def check_forms(browser, origin):
    page = browser.new_page(viewport={"width": 320, "height": 568})
    page.goto(origin + "/login")
    for _ in range(2):
        assert contrast(page) >= 3
        page.locator("#login-theme").click()
    page.locator("#activation-toggle").press("Enter")
    expect(page.locator("#login-name")).to_be_focused()
    page.close()
    page = browser.new_page(viewport={"width": 320, "height": 568})
    login(page, origin)
    settings = page.locator("#settings-menu summary")
    settings.press("Enter")
    page.locator("#logout").focus()
    page.keyboard.press("Tab")
    expect(page.locator("#question")).to_be_focused()
    expect(page.locator("#settings-menu")).not_to_have_attribute("open", "")
    settings.press("Enter")
    page.locator("#theme").focus()
    page.keyboard.press("Escape")
    expect(settings).to_be_focused()
    expect(page.locator("#settings-menu")).not_to_have_attribute("open", "")
    settings.press("Enter")
    page.locator("#change-password").press("Enter")
    expect(page.locator("#account-current")).to_be_focused()
    page.keyboard.press("Escape")
    expect(settings).to_be_focused()
    page.locator("#material-row summary").click()
    label = page.locator(".excerpt-cache")
    assert label.evaluate(
        """el => {const a=el.querySelector('input').getBoundingClientRect();
        const b=el.querySelector('span').getBoundingClientRect();
        return a.width < 26 && b.left > a.right && Math.abs(a.top-b.top)<12;}"""
    )
    page.locator("#history-page").click()
    expect(page.locator(".sidebar")).to_be_visible()
    expect(page.locator(".hero")).not_to_have_attribute("aria-labelledby", "main-title")
    page.locator("#home").click()
    expect(page.locator(".hero")).to_have_attribute("aria-labelledby", "main-title")
    page.emulate_media(forced_colors="active")
    page.locator("#mode-choice summary").click()
    expect(page.locator('[aria-pressed="true"] .mode-selected-mark')).to_be_visible()
    expect(page.locator('[aria-pressed="false"] .mode-selected-mark').first).to_be_hidden()
    page.locator("#mode-choice summary").click()
    page.emulate_media(forced_colors="none", reduced_motion="reduce")
    held = []
    page.route("**/v1/knowledge/intent", lambda route: held.append(route))
    page.locator("#question").fill("解释我手头这组实验数据。")
    page.locator("#go").click()
    expect(page.locator("#go")).to_have_attribute("aria-busy", "true")
    assert page.evaluate("""() => ['#go', '#status'].map((s,i) =>
      getComputedStyle(document.querySelector(s), i ? '::before' : '::after').animationName)""") == ["none", "none"]
    if held:
        held[0].abort()
    page.close()



def check_long_username(browser, origin, username):
    client = Client(origin)
    password = "synthetic meadow river crossing"
    assert client.login(username, NEW_PASSWORD)[0] == 200
    assert client.call("/v1/auth/password/change", {
        "current_password": NEW_PASSWORD, "new_password": password
    })[0] == 200
    page = browser.new_page(viewport={"width": 320, "height": 760})
    login(page, origin, username, password)
    page.locator("#settings-menu summary").click()
    for width in (320, 390, 1440):
        page.set_viewport_size({"width": width, "height": 760})
        panel = page.locator(".settings-items").bounding_box()
        assert panel["x"] >= 0 and panel["x"] + panel["width"] <= width
        assert page.evaluate("document.documentElement.scrollWidth") == width
    page.close()

def check_font_scale(browser_type, origin):
    with TemporaryDirectory() as profile:
        path = Path(profile, "Default", "Preferences")
        path.parent.mkdir()
        path.write_text(json.dumps({"webkit": {"webprefs": {"default_font_size": 32}}}), encoding="utf-8")
        executable = chrome_executable()
        if not executable:
            print("Skipping native Chrome font-preference case: set STUDY_TEST_CHROME to test a system Chrome.")
            return
        context = browser_type.launch_persistent_context(
            profile, **({"executable_path": executable} if executable else {}),
            viewport={"width": 320, "height": 568}
        )
        try:
            context.add_init_script("localStorage.setItem('study-locale','en')")
            page = context.pages[0]
            login(page, origin)
            assert page.evaluate("getComputedStyle(document.documentElement).fontSize") == "32px"
            expect(page.locator("#settings-menu summary")).to_have_text("Settings")
            assert page.evaluate("document.documentElement.scrollWidth") == 320
        finally:
            context.close()



def open_profile(page):
    page.locator("#settings-menu summary").click()
    page.locator("#privacy-center").click()
    expect(page.locator("#result select").last).to_be_visible()


def save_profile(page):
    with page.expect_response("**/v1/profile/update") as response:
        page.get_by_role("button", name="Save settings" if page.locator("html").get_attribute("lang") == "en"
                         else "保存设置", exact=True).click()
    assert response.value.ok


def check_recovery_and_privacy(browser, origin):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    login(page, origin)
    def unavailable(route):
        route.fulfill(status=503, json={"code": "E_BUSY"})
    page.route("**/v1/profile/me", unavailable, times=1)
    page.reload()
    expect(page.get_by_role("heading", name="未能载入账号工作区")).to_be_visible()
    assert page.url.endswith("/app")
    page.get_by_role("button", name="重试连接工作区").click()
    expect(page.locator("#question")).to_be_visible()
    open_profile(page)
    name = page.get_by_role("textbox", name="昵称", exact=True)
    name.fill("课代表 👩‍🔬")
    page.get_by_role("button", name="保存设置", exact=True).click()
    expect(name).to_be_focused()
    expect(name).to_have_attribute("aria-invalid", "true")
    expect(page.locator("#account-display-name-help")).to_contain_text("隐藏控制字符")
    name.fill("课代表 👩")
    roles = page.locator("#result select")
    roles.last.select_option("same_tab_explicit")
    held = []
    def hold(route):
        held.append(route)
    page.route("**/v1/profile/update", hold)
    page.get_by_role("button", name="保存设置", exact=True).click()
    expect(name).to_be_disabled()
    expect(roles.first).to_be_disabled()
    assert len(held) == 1
    with page.expect_response("**/v1/profile/update") as updated:
        held[0].continue_()
    assert updated.value.ok
    page.unroute("**/v1/profile/update", hold)
    expect(name).to_be_enabled()
    page.locator("#home").click()
    expect(page.locator("#question")).to_be_visible()
    page.locator("#question").fill("合成问题")
    page.locator("#material-row summary").click()
    page.locator("#cache-excerpt").check()
    page.locator("#materials").fill("合成摘录：2V")
    expect(page.locator("#draft-status")).to_contain_text("可在本标签页恢复草稿")
    page.route("**/v1/privacy/settings", unavailable, times=1)
    with page.expect_response(lambda r: r.url.endswith("/v1/privacy/settings") and r.status == 503):
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("#cache-excerpt")).to_be_disabled()
    page.reload()
    expect(page.locator("#question")).to_have_value("合成问题")
    expect(page.locator("#materials")).to_have_value("合成摘录：2V")
    page.close()


def check_language_settings(browser, origin):
    a = browser.new_page()
    login(a, origin)
    open_profile(a)
    a.locator("#result select").first.select_option("en")
    save_profile(a)
    expect(a.locator("html")).to_have_attribute("lang", "en")
    b = browser.new_page()
    b.add_init_script("localStorage.setItem('study-locale','zh')")
    login(b, origin)
    open_profile(b)
    expect(b.locator("html")).to_have_attribute("lang", "zh-Hans")
    options = b.locator("#result select").first
    expect(options).to_have_value("en")
    options.select_option("zh")
    options.select_option("en")
    save_profile(b)
    expect(b.locator("html")).to_have_attribute("lang", "en")
    a.close()
    b.close()


def check_dictation(browser, origin):
    page = browser.new_page()
    page.add_init_script("""window.SpeechRecognition = class {
      start() { window.recognition = this; }
      abort() { this.aborted = true; }
      stop() { this.onend?.(); }
    }""")
    login(page, origin)
    page.on("dialog", lambda d: d.accept())
    page.locator("#settings-menu summary").click()
    page.locator("#locale").click()
    page.locator("#settings-menu summary").click()
    field = page.locator("#question")
    field.fill("Velocity equals divided by time.")
    field.evaluate("e=>e.setSelectionRange(16,16)")
    page.locator(".voice-tools summary").click()
    page.locator("#voice-input").click()
    assert page.evaluate("window.recognition.lang") == "en-US"
    page.evaluate("""window.recognition.onresult({
      resultIndex:0, results:[{isFinal:true,0:{transcript:"displacement"}}]
    })""")
    expect(field).to_have_value("Velocity equals displacement divided by time.")
    page.locator(".voice-tools summary").click()
    expect(page.locator("#voice-input")).to_have_text("Start dictation")
    assert page.evaluate("window.recognition.aborted")
    page.locator("#history-page").click()
    page.locator("#material-library").click()
    page.get_by_role("button", name="Add material", exact=True).click()
    page.locator("#result textarea").fill("")
    page.locator("#result .dictation").last.click()
    assert page.evaluate("window.recognition.lang") == "en-US"
    page.close()

def check_cookie_feedback(browser_type, origin):
    browser = browser_type.launch(firefox_user_prefs={"network.cookie.cookieBehavior": 2})
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(origin + "/login")
    page.locator("#login-name").fill("Original")
    page.locator("#login-secret").fill(OLD_PASSWORD)
    page.locator('#login-form [type="submit"]').click()
    expect(page.locator("#login-feedback")).to_contain_text("允许本站 Cookie")
    browser.close()


if __name__ == "__main__":
    fixture = AccountTests()
    fixture.setUp()
    try:
        username = "W" * 32
        fixture.admin.add(username, NEW_PASSWORD)
        with account_server(fixture.registry, fixture.auth) as origin, sync_playwright() as runtime:
            browser = launch(runtime.chromium)
            check_forms(browser, origin)
            check_long_username(browser, origin, username)
            check_recovery_and_privacy(browser, origin)
            check_dictation(browser, origin)
            check_language_settings(browser, origin)
            browser.close()
            check_font_scale(runtime.chromium, origin)
            check_cookie_feedback(runtime.firefox, origin)
        print("Browser UX regression checks passed (Chrome + Firefox).")
    finally:
        fixture.doCleanups()
