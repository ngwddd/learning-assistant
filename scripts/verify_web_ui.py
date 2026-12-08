"""Browser regression for layout, language, review and dictation lifecycle."""
import argparse
from math import isclose, radians, sin
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from contextlib import closing
from threading import Thread

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from errors import ToolError
from learning_ai.provider import Generation
from store import Store
from storage.common import transaction
from learning_web.http import make_server
from learning_web.auth_admin import migrate_legacy
from learning_web.auth_service import AuthService
from learning_web.auth_store import AuthStore, auth_path
from learning_web.workspace_registry import WorkspaceRegistry
from tests.test_accounts import OLD_PASSWORD, account_server, old_hash
from tests.test_review_ui import QuizModel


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
    page = browser.new_page(viewport={"width": width, "height": 860}, is_mobile=width < 600 and browser.browser_type.name != "firefox",
                            has_touch=width < 600)
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.route("https://study.test/**", serve_assets)
    page.clock.install()
    page.add_init_script("""
      sessionStorage.setItem("study-access", "a".repeat(40));
      window.SpeechRecognition = class {
        start() { window.capture = this; this.starts = (this.starts || 0) + 1; }
        stop() { this.onend(); }
        abort() { this.aborted = true; }
      };
    """)
    page.goto("https://study.test/")
    page.wait_for_function("state.sessionKey !== null && document.querySelector('#status').textContent === ''")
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
    formatting = page.evaluate("""() => {
      const rendered = inquiryText('3. Third\\n   - Child\\n4. Fourth\\nGrade A+\\n1. Check\\n~~~python\\nresult = 12345');
      const bilingual = inquiryLanguages('中文\\n~~~\\n<<EN>>\\n~~~\\n<<EN>>\\nEnglish answer');
      return {first: rendered.querySelector('ol').start, nested: rendered.querySelector('ol li ul li')?.textContent,
        codes: rendered.querySelector('code').textContent,
        finalList: rendered.querySelectorAll('ol').length,
        english: bilingual.querySelector('[lang=en]').textContent};
    }""")
    assert formatting == {"first": 3, "nested": "Child", "codes": "result = 12345",
                          "finalList": 2, "english": "English answer"}
    assert page.evaluate("""() => {
      const denied = safeBrowserStorage(() => {throw new Error('storage blocked');});
      const persisted = denied.setItem('test', 'broken-json');
      return !persisted && denied.getItem('test') === 'broken-json' &&
        denied.json('test') === null && denied.keys().length === 0;
    }""")

    page.evaluate("""courseExercise({sid:'test', code:'n01', title:'Database', data:{},
        unit:{name:'Tables', practice:'Read a row'}}, {id:'example', prompt:'1）定义 2）举例'})""")
    assert page.locator("#result ol li").count() == 2
    voice = page.locator("#result .dictation")
    page.on("dialog", lambda dialog: dialog.accept())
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
    first = {"en": "Choose", "zh": "选出", "options_en": ["A", "B", "C", "D"],
             "options_zh": ["甲", "乙", "丙", "丁"], "selected": 0, "correct": 0,
             "explanation_en": "Explanation", "explanation_zh": "解释"}
    retry = {key: first[key] for key in ("en", "zh", "options_en", "options_zh")}
    state = {"items": [first]}
    page.route("**/v1/quiz/retest", lambda route: route.fulfill(json={**state,
               "retest": {"id": "retry", "items": [retry]}}))
    page.route("**/v1/quiz/submit", lambda route: route.fulfill(json={**state,
               "retest": {"id": "retry", "items": [{**first, "selected": 1}]}}))
    page.evaluate("state => openQuiz('test', 'Database', state, () => {})", state)
    page.get_by_role("button", name="Try again").click()
    page.get_by_role("button", name="B", exact=True).click()
    page.get_by_role("button", name="See first attempt").click()
    assert page.get_by_text("Correct", exact=True).is_visible()
    assert not failures, failures
    page.close()
    print(f"Browser regression passed at {width}px", flush=True)


class AuditModel(QuizModel):
    generations = 0

    def __init__(self):
        super().__init__()
        self.inquiries = []

    def generate(self, task, instructions, context, schema, **kwargs):
        if task == "knowledge_answer":
            self.inquiries.append(context)
            kwargs["on_request"]()
            response = {
                "title": "导线的磁力", "followups": context.get("learner_materials", [])[-1:],
                "answer": "# 夹角\nF = BIL sinθ。方向只在力非零时讨论。"
                          + " ".join(context.get("learner_materials", []))
                          + "\n<<EN>>\n# Angle\nF = BIL sinθ.",
                "inquiry_practice": {
                    "prompt_zh": "磁场与导线夹角改为 30°，计算力。", "prompt_en": "Change the wire-field angle to 30°.",
                    "solution_zh": "参考值 0.2 N。", "solution_en": "The worked value is 0.2 N.",
                },
            }
            return Generation({key: response[key] for key in schema["properties"]}, "audit", 30, 20)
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
        context = browser.new_context()
        page = context.new_page()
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
            page.get_by_role("button", name="查看参考解析").click()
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
            page.get_by_role("button", name="看完整例子").click()
            page.get_by_role("button", name="做一道练习").click()
            field = page.get_by_role("textbox", name="你的答案")
            field.fill("保留我正在编辑的作答")
            page.get_by_role("button", name="回看例子").click()
            page.get_by_role("button", name="返回这道题").click()
            assert field.input_value() == "保留我正在编辑的作答"
            field.fill("刷新前最后一次修改")
            page.reload()
            field.wait_for()
            assert field.input_value() == "刷新前最后一次修改"
            field.fill("15")
            page.get_by_role("button", name="提交作答").click()
            page.get_by_text("这题答对了", exact=True).wait_for()
            assert not page.evaluate("Object.keys(sessionStorage).some(key => key.includes(':answer:'))")
            page.locator("#history-page").click()
            page.locator("#recent").get_by_text("已开始课程", exact=True).wait_for()
            assert page.locator("#recent").get_by_text("已开始课程", exact=True).count() == 1
            assert page.locator("#recent").get_by_text("课程草案", exact=True).count() == 0
            page.locator("#recent .history-row").filter(has_text="导线的磁力").locator("button").first.click()
            page.get_by_text("复习与资料", exact=True).click()
            page.get_by_role("button", name="开始 3 题自测").click()
            expect(page.locator(".quiz-options button")).to_have_count(4)
            first = page.context.new_page()
            try:
                first.add_init_script("sessionStorage.setItem('study-access', 'a'.repeat(40))")
                first.goto(f"http://127.0.0.1:{server.server_port}/")
                first.locator("#recent .history-row").first.wait_for(state="attached")
                ident = page.evaluate("tabStorage.getItem(state.sessionKey + ':quiz')")
                first.evaluate("(id) => api('quiz/submit', {id, index: 0, option: 0})", ident)
                other_choice = page.locator(".quiz-options button").nth(1).inner_text()
                page.locator(".quiz-options button").nth(1).press("Enter")
                expect(page.get_by_text("其他页面已提交。你的这次选择未记录 · " + other_choice, exact=True)).to_be_visible()
                expect(page.get_by_text("服务器已记录的选项", exact=False)).to_be_visible()
                page.get_by_role("button", name="下一题", exact=True).click()
            finally:
                first.close()
            for i in range(1, 3):
                page.locator(".quiz-options button").first.press("Enter")
                expect(page.locator(".quiz-page h3")).to_be_focused()
                page.get_by_role("button", name="下一题" if i < 2 else "查看结果").click()
            page.get_by_role("button", name="再测一次").click()
            page.locator(".quiz-options button").first.click()
            page.get_by_role("button", name="下一题").click()
            page.reload()
            page.get_by_text("本次复测 · 重复练习", exact=True).wait_for()
            assert page.locator(".quiz-page").get_by_text("2 / 3", exact=True).is_visible()
            page.get_by_role("button", name="查看首次作答").click()
            assert page.get_by_text("首次作答", exact=True).is_visible()
            page.evaluate("""async () => {
              const history = await api('workspace/recent');
              const sid = history.history.find(entry => entry.kind === 'course').id;
              const prepared = await api('exam/prepare', {session_id: sid, node_code: 'n01', track: 'math', duration_minutes: 10});
              const active = await api('exam/start', {paper_id: prepared.paper.id});
              await examDesk(sid, 'n01', active);
            }""")
            page.locator("#exam-answer-0").fill("Saved when leaving for home")
            with page.expect_response(lambda response: response.url.endswith("/exam/save") and response.ok):
                page.locator("#home").click()
            page.locator("#exam-resume").get_by_role("button", name="继续未交试卷", exact=True).click()
            expect(page.locator("#exam-answer-0")).to_have_value("Saved when leaving for home")
            page.route("**/v1/exam/save", lambda route: route.abort())
            page.locator("#exam-answer-0").fill("Unconfirmed local edit")
            page.get_by_text("尚未确认保存", exact=False).wait_for()
            # Shorten the test clock without changing the stored answer or the production deadline rules.
            with closing(Store(Path(root) / "alpha")) as store, store.operation(), transaction(store.main, immediate=True):
                store.main.execute("UPDATE exam_paper SET started_at=? WHERE status='active'",
                                   ("2020-01-01T00:00:00+00:00",))
            page.get_by_role("button", name="核对服务器草稿", exact=True).click()
            page.get_by_text("服务器保存 · Saved when leaving for home", exact=True).wait_for()
            expect(page.get_by_text("未同步，不会提交 · Unconfirmed local edit", exact=True)).to_be_visible()
            page.get_by_role("button", name="确认提交此服务器版本", exact=True).click()
            expect(page.get_by_text("你的答案：Saved when leaving for home", exact=False)).to_be_visible()
            page.evaluate("""async () => {
              const {id} = await api('library/save', {title:'Conflict example', content:'Original'});
              const stale = await api('library/open', {id});
              await api('library/save', {id, base_revision:stale.revision, title:stale.title, content:'Newer version'});
              materialEditor(stale);
            }""")
            page.get_by_label("资料正文").fill("My unsaved edit")
            page.get_by_role("button", name="保存资料", exact=True).click()
            expect(page.get_by_label("资料正文")).to_have_value("Newer version")
            expect(page.get_by_label("你的未保存草稿")).to_have_value("My unsaved edit")
            page.get_by_role("button", name="把草稿载入编辑器", exact=True).click()
            expect(page.get_by_label("资料正文")).to_have_value("My unsaved edit")
            page.evaluate("""async () => {
              const pack = await api('memory/import', {title:'Recall queue', material_label:'Recall queue',
                cards: ['First', 'Middle', 'Last'].map(front => ({front, back:front+' answer', kind:'front_back'}))});
              const {queue} = await api('memory/round', {batch:pack.batch, mode:'quick'});
              const {items} = await api('memory/items', {batch:pack.batch});
              queue.sort((a, b) => ['First','Middle','Last'].indexOf(items.find(x => x.id === a.id).front) -
                ['First','Middle','Last'].indexOf(items.find(x => x.id === b.id).front));
              await recallCard(queue, 'quick', pack.batch);
              await api('memory/change', {id:queue[1].id, action:'archive'});
            }""")
            page.get_by_label("你的答案").fill("First answer")
            page.get_by_role("button", name="提交回忆", exact=True).click()
            page.get_by_role("button", name="继续", exact=True).click()
            expect(page.get_by_role("heading", name="该记忆项已不可回忆")).to_be_visible()
            page.get_by_role("button", name="继续", exact=True).click()
            expect(page.get_by_text("Last", exact=True)).to_be_visible()
            page.get_by_label("你的答案").fill("Last answer")
            page.get_by_role("button", name="提交回忆", exact=True).click()
            page.get_by_role("button", name="继续", exact=True).click()
            expect(page.get_by_text("2 / 2", exact=True).first).to_be_visible()


        finally:
            context.close()
            server.shutdown()
            thread.join()
    print("Browser draft retry, resume, cancel and publication passed.", flush=True)


def verify_material_scope(browser):
    model = AuditModel()
    with TemporaryDirectory() as root, make_server(("127.0.0.1", 0), root,
                                                   {"alpha": "a" * 40}, provider=model) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
        thread.start()
        context = browser.new_context(viewport={"width": 390, "height": 840},
                                      is_mobile=browser.browser_type.name != "firefox", has_touch=True)
        context.add_init_script("sessionStorage.setItem('study-access', 'a'.repeat(40))")
        page = context.new_page()
        url = f"http://127.0.0.1:{server.server_port}/"
        marker = "MATERIAL_SCOPE_A_5394"
        filename = "observation.txt"

        def stage():
            page.locator("#material-row").evaluate("(details) => {details.open = true;}")
            page.locator("#materials").fill("Pasted excerpt 8453")
            page.locator("#material-files").set_input_files(
                {"name": filename, "mimeType": "text/plain", "buffer": marker.encode()})
            page.locator("#intake-materials").get_by_text(filename).wait_for()

        def submit(question, title="导线的磁力"):
            page.locator("#question").fill(question)
            page.locator("#go").click()
            page.get_by_role("heading", name=title).wait_for()

        def follow(question):
            page.locator("#result summary").get_by_text("继续追问").click()
            page.get_by_role("textbox", name="你在哪一步卡住了？").fill(question)
            with page.expect_response(lambda response: response.url.endswith("/knowledge/answer")) as response:
                page.get_by_role("button", name="提交追问").click()
            assert response.value.ok
            page.locator("#result details > p").filter(has_text=question).wait_for(state="attached")

        try:
            page.goto(url)
            page.locator("#recent li").first.wait_for(state="attached")
            page.get_by_text("学习方式", exact=True).click()
            page.locator("[data-mode=answer]").click()
            stage()
            page.locator("#question").fill("Keep this pending question")
            page.evaluate("document.querySelector('#access-dialog').showModal()")
            page.locator("#token").fill("invalid-workspace-token")
            page.locator("#access-form button[type=submit]").click()
            expect(page.locator("#access-status")).to_have_text("工作区令牌不可用")
            page.locator("#cancel-access").click()
            expect(page.locator("#question")).to_have_value("Keep this pending question")
            expect(page.locator("#intake-materials").get_by_text(filename)).to_be_visible()
            page.get_by_role("button", name="保存到资料库", exact=True).click()
            page.get_by_role("button", name="已保存", exact=True).wait_for()
            submit("问题一")
            assert model.inquiries[-1]["learner_materials"] == ["Pasted excerpt 8453", marker]
            page.locator("#result .current-materials").get_by_text(filename).wait_for()
            page.locator("#result summary").get_by_text("复习与资料", exact=True).click()
            page.get_by_role("button", name="相关视频").click()
            page.get_by_role("button", name="返回讲解", exact=True).click()
            page.locator("#result .current-materials").get_by_text(filename).wait_for()
            follow("原题追问")
            assert marker in model.inquiries[-1]["learner_materials"]
            page.get_by_role("button", name="带上资料开始新问题").click()
            page.locator("#intake-materials").get_by_text(filename).wait_for()
            page.get_by_text("学习方式", exact=True).click()
            page.locator("[data-mode=explore]").click()
            submit("显式沿用", "显式沿用")
            assert marker in model.inquiries[-1]["learner_materials"]
            branch = page.get_by_role("button", name=marker, exact=True)
            branch.wait_for()
            page.get_by_role("button", name="移除 " + filename).click()
            assert branch.is_hidden()
            follow("移除后追问")
            assert marker not in str(model.inquiries[-1])
            page.locator("#home").click()
            assert page.locator("#intake-materials .current-materials").is_hidden()
            page.get_by_text("学习方式", exact=True).click()
            page.locator("[data-mode=answer]").click()
            submit("无关新题")
            assert "learner_materials" not in model.inquiries[-1] and "parent" not in model.inquiries[-1]
            page.locator("#history-page").click()
            page.locator("#recent .history-row").filter(has_text="导线的磁力").last.locator("button").first.click()
            page.get_by_role("heading", name="导线的磁力").wait_for()
            assert page.locator("#result .current-materials").is_hidden()
            page.locator("#home").click()
            stage()
            page.reload()
            expect(page.locator("#missing-attachments")).to_contain_text("刷新后需要重新选择附件")
            expect(page.locator("#materials")).to_have_value("")
            assert not page.evaluate("Object.values(sessionStorage).some(value => value.includes('Pasted excerpt 8453'))")
            assert page.locator("#intake-materials").get_by_text(filename).count() == 0
            page.evaluate("""sessionStorage.setItem(homeDraftKey(), JSON.stringify({
              question: '旧版草稿', materials: 'Legacy excerpt content', mode: 'answer'
            }))""")
            page.reload()
            expect(page.locator("#question")).to_have_value("旧版草稿")
            assert not page.evaluate("Object.values(sessionStorage).some(value => value.includes('Legacy excerpt content'))")
            other = context.new_page()
            other.goto(url)
            assert other.locator("#intake-materials .current-materials").is_hidden()
            materials = page.evaluate("api('library/list')")
            assert [item["title"] for item in materials["items"]] == [filename]
        finally:
            context.close()
            server.shutdown()
            thread.join()
    print("Browser verified attachment scope in the actual model payload, history, reload and new tab.", flush=True)


def verify_account_ui(browser):
    with TemporaryDirectory() as folder:
        registry = WorkspaceRegistry(Path(folder).resolve() / "workspaces")
        registry.provision("Student")
        db = AuthStore(auth_path(registry.root))
        db.initialize()
        migrate_legacy(db, registry, {"Student": old_hash(OLD_PASSWORD)}, {}, frozenset(), apply=True)
        with account_server(registry, AuthService(db)) as url:
            context = browser.new_context(viewport={"width": 320, "height": 740})
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            assert page.locator("#login-form").is_visible()
            for width in (320, 390, 768, 1440):
                page.set_viewport_size({"width": width, "height": 820})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator("#login-locale").click()
            page.get_by_role("heading", name="Sign in").wait_for()
            page.locator("#login-theme").click()
            assert page.evaluate("document.documentElement.dataset.theme") in ("light", "dark")
            page.get_by_label("Username").fill("Student")
            page.get_by_label("Password", exact=True).fill("incorrect example password")
            page.get_by_role("button", name="Show", exact=True).click()
            assert page.locator("#login-secret").get_attribute("type") == "text"
            page.get_by_role("button", name="Hide", exact=True).click()
            page.get_by_role("button", name="Sign in", exact=True).click()
            page.locator("#login-feedback").get_by_text("The username or credential", exact=False).wait_for()
            assert page.get_by_label("Username").input_value() == "Student"
            page.get_by_label("Password", exact=True).fill(OLD_PASSWORD)
            page.get_by_label("Password", exact=True).press("Enter")
            page.wait_for_url("**/app")
            page.locator("#question").wait_for()
            page.locator("#recent li").first.wait_for(state="attached")
            content = page.evaluate("""() => {
              const answer = inquiryText('修订版 3），请计算：16、24。\\n1. 正常条目\\n| Name | Value |\\n| --- | --- |\\n| A \\\\| B | literal |\\n| bad | too | many |\\n| C | valid |');
              return [answer.textContent, [...answer.querySelectorAll('td')].map(cell => cell.textContent)];
            }""")
            assert "修订版 3），请计算：16、24。" in content[0]
            assert content[1][:2] == ["A | B", "literal"]
            assert "bad | too | many" in content[1][2]
            assert content[1][3:] == ["C", "valid"]
            timetables = page.evaluate("""() => {
              const profile = state.profile;
              try {
                state.profile = {...profile, timezone: 'America/New_York'};
                const dates = [accountWallTime('2026-03-07', '09:00:00').toISOString(),
                  accountWallTime('2026-03-07', '09:00:00', 1).toISOString(),
                  accountWallTime('2026-11-01', '01:30:00').toISOString(),
                  accountWallTime('2026-11-01', '01:30:00', 0, true).toISOString()];
                state.profile = {...profile, timezone: 'Asia/Kuala_Lumpur'};
                dates.push(accountWallTime('2026-12-05', '00:00:00').toISOString());
                return dates;
              } finally {state.profile = profile;}
            }""")
            assert timetables == ["2026-03-07T14:00:00.000Z", "2026-03-08T13:00:00.000Z",
                                  "2026-11-01T05:30:00.000Z", "2026-11-01T06:30:00.000Z",
                                  "2026-12-04T16:00:00.000Z"]
            page.locator("#question").fill("Private draft in page memory")
            assert page.evaluate("!Object.values(sessionStorage).some(value => value.includes('Private draft in page memory'))")
            assert page.locator("#cache-excerpt").is_disabled()
            page.locator("#settings-menu summary").click()
            page.locator("#privacy-center").click()
            page.get_by_label("Sensitive drafts").select_option("same_tab_explicit")
            with page.expect_response(lambda response: response.url.endswith("/profile/update") and response.ok):
                page.get_by_role("button", name="Save settings", exact=True).click()
            page.locator("#home").click()
            expect(page.locator("#question")).to_have_value("Private draft in page memory")
            page.locator("#question").fill("Synthetic home draft")
            page.locator("#material-row").evaluate("(details) => {details.open = true;}")
            page.locator("#cache-excerpt").check()
            page.locator("#materials").fill("A synthetic source excerpt")
            page.locator("#mode-choice").evaluate("(details) => {details.open = true;}")
            page.locator("[data-mode=learn]").click()
            page.get_by_text("This draft can be restored in this tab.", exact=True).wait_for()
            page.reload()
            page.locator("#recent li").first.wait_for(state="attached")
            expect(page.locator("#question")).to_have_value("Synthetic home draft")
            assert page.locator("#materials").input_value() == "A synthetic source excerpt"
            assert page.locator("[data-mode=learn]").get_attribute("aria-pressed") == "true"
            second = context.new_page()
            second.goto(url + "/app")
            second.locator("#question").wait_for()
            second.evaluate("""async () => {
              const {display_name, locale, timezone, revision} = await identityRequest("profile/me");
              return identityRequest("profile/update", {display_name, locale, timezone, revision, draft_policy: "off"});
            }""")
            page.locator("#question").fill("Memory-only draft after remote policy change")
            page.get_by_text("This draft stays on this page.", exact=False).wait_for()
            assert page.evaluate("""!Object.values(sessionStorage).some(value =>
              value.includes('Memory-only draft after remote policy change') || value.includes('A synthetic source excerpt'))""")
            expect(page.locator("#question")).to_have_value("Memory-only draft after remote policy change")
            page.locator("#settings-menu summary").click()
            page.get_by_role("button", name="Sign out", exact=True).click()
            page.wait_for_url("**/login")
            second.wait_for_url("**/login*")
            assert page.get_by_role("heading", name="Sign in").is_visible()
            assert page.evaluate("!Object.values(sessionStorage).some(value => value.includes('Synthetic home draft'))")
            assert not errors, errors
            context.close()
    print("Browser verified actual account login, both themes, 320–1440 px and cross-tab logout.", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel")
    parser.add_argument("--browser", choices=("chromium", "firefox", "webkit"), default="chromium")
    args = parser.parse_args()
    with sync_playwright() as playwright, getattr(playwright, args.browser).launch(channel=args.channel) as browser:
        for width in (390, 1024, 1440):
            verify(browser, width)
        verify_draft_flow(browser)
        verify_material_scope(browser)
        verify_account_ui(browser)


if __name__ == "__main__":
    main()
