"use strict";

let studyLocale = localStorage.getItem("study-locale") === "en" ? "en" : "zh";
const labelsEN = {
  "修改密码":"Change password","退出登录":"Sign out","退出所有设备":"Sign out all devices",
  "当前密码":"Current password","新密码":"New password","确认":"Confirm",
  "密码已修改，其他设备已退出。":"Password changed. Other devices were signed out.",
  "当前密码不正确或登录已过期。":"The current password is incorrect or the session expired.",
  "请使用不同且不易猜测的 15 字符以上密码。":"Choose a different, hard-to-guess password of at least 15 characters.",
  "尝试过于频繁，请稍后再试。":"Too many attempts. Try again later.",
  "暂时无法完成，请稍后重试。":"This could not be completed. Try again later.",
  "连接中断。请稍后重试同一操作。":"Connection interrupted. Retry the same action later.",
  "服务繁忙，请稍后重试同一操作。":"The service is busy. Retry the same action later.",
  "未提交的作答可在本标签页刷新后继续。":"Unsubmitted answers can be resumed after a reload in this tab.",
  "本次发送的资料":"Materials sent with this question", "带上资料开始新问题":"Start a new question with these materials",
  "临时资料只用于本题。":"Temporary materials apply to this question.", "移除":"Remove",
  "查看参考解析":"View worked solution", "模型批改":"AI grading",
  "追问将沿用原问题，略去上一条回答。":"The follow-up uses the original question and omits the previous answer.",
  "主导航":"Main navigation","语音语言":"Dictation language","学习内容":"Learning content",
  "原始提问":"Original question","继续探索":"Explore a branch","先答一道题":"Try one question",
  "参考解析":"Worked solution","核对我的答案":"Check my answer","直接看解析":"Show solution",
  "请先填写答案":"Enter an answer first","查看结果":"See results","课程草案":"Course draft",
  "已开始课程":"Started course","单次回答":"Single answer","自测":"Self-test","继续草案":"Resume draft",
  "放弃草案":"Discard draft","开始第一节":"Start the first lesson",
  "放弃这份草案？未开始的课程和本次草案设置将从学习记录移除。":"Discard this draft? The unstarted course and its draft settings will be removed from your history.",
  "知识点":"Key concepts","学习提醒":"Study reminder","核心思路有了，再补充一下":"You have part of the idea. Here’s what to add.","这一点可以再试试":"Let’s revisit this point","查看首次作答":"See first attempt","再测一次":"Try again","不限":"Unlimited",
  "设置":"Settings","学习方式":"Mode","开始":"Start","解释与示例":"Explanation and example",
  "从一个问题开始。先读懂，再用一道题检验。":"Start with a question. Learn the basics, then try one exercise.",
  "例如，我想从零学会数据库":"For example, I want to learn databases from scratch",
  "例如，数据库和电子表格有什么区别？":"For example, how is a database different from a spreadsheet?",
  "例如，我想学会用电子表格记录开支":"For example, track expenses in a spreadsheet",
  "例如，我想记住数据库的基础概念":"For example, review basic database concepts",
  "解释这个问题":"Explain","开始复习":"Start review","开始听写":"Start dictation",
  "问题或学习目标":"Question or learning goal","课程目录":"Course outline","当前学习":"Current lesson",
  "课程设置":"Course settings","返回学习":"Return to lesson","复习选择题":"Review quiz",
  "学习方法与资料":"Learning method and materials","调整后续路径":"Adjust the remaining path",
  "下次复测":"Next review","基础概念":"The basics","完整示范":"Worked example","练习":"Practice",
  "复测":"Review","换个例子讲":"Explain with a new example","另一种解释":"Another explanation","阶段检查":"Milestone check","作答反馈":"Feedback","看完整例子":"See a worked example",
  "本节还没有讲解。先补上基础和完整例子，再开始练习。":"This lesson needs a foundation and worked example before practice.",
  "准备本节讲解":"Prepare the lesson","回看基础":"Review the basics","回看例子":"Revisit the example",
  "做一道练习":"Try one exercise","开始练习":"Start practice","给我提示":"Show a hint",
  "你的答案":"Your answer","提交作答":"Submit answer","你的答案已保存。":"Your answer has been saved.",
  "补充你的思路（可选）":"Add your reasoning (optional)","核对答案":"Check answer",
  "这题答对了":"Correct","答对了一部分":"Partly correct","这题还没答对":"This answer needs another look",
  "查看本题解析":"See the solution","返回这道题":"Return to this question","返回练习":"Return to practice",
  "做一道新题":"Try a new question","换一道题练":"Practise with a different question",
  "返回作答反馈":"Return to feedback","重试生成":"Try generating again","没有更多提示，可以回看完整例子。":"No further hints. Revisit the worked example.",
  "下一题试着不看提示，核对自己能否独立完成。":"Try the next question independently.",
  "继续追问":"Ask a follow-up","你在哪一步卡住了？":"Which step is unclear?","提交追问":"Ask",
  "复习与资料":"Review and resources","请按题目要求填写答案。":"Use the response format requested by the question.",
  "查看结课":"Check course completion","课程已确认结课。":"Course completion confirmed.",
  "请先完成复核。":"Please complete the remaining review first.",
  "今天的学习时间已用完。下次可以从这里继续。":"Your study time for today is up. You can resume here.",
  "当前没有待做内容，可以查看课程目录。":"There is nothing due. You can browse the course outline.",

  "学习助手":"Learning Assistant","学习记录":"History","连接工作区":"Connect workspace","取消":"Cancel","连接":"Connect",
  "工作区访问令牌":"Workspace access token","今天想学什么？":"What would you like to learn?",
  "自动":"Auto","识别需求":"Choose a mode","了解":"Understand","单题解答":"One question","探索":"Explore",
  "主题与分支":"Related topics","学会":"Learn","课程与练习":"Learning path","记住":"Review","选择题自测":"Multiple-choice quiz",
  "识别学习方式":"Choose a learning mode","回答问题":"Answer","展开探索":"Explore","规划课程":"Create path",
  "生成选择题":"Create quiz","专项复习":"Review quiz","学习资料":"Study materials","粘贴摘录":"Paste notes",
  "选择文件":"Select files","也可拖入文件":"Or drop files","更多工具":"More tools","今日学习":"Today",
  "旧记忆工具":"Flashcard tools","周期实践":"Recurring practice","知识网络":"Knowledge network","学习资料库":"Materials library","能力档案":"Progress",
  "最近学习":"Recent study","刷新":"Refresh","模型用量":"Model usage","查看":"View","深色":"Dark","浅色":"Light",
  "删除":"Delete","从学习记录删除这条记录？":"Remove this from study history?","还没有学习记录":"No study history yet",
  "翻译已保存的讲解":"Translate saved explanation","返回记录":"Back to record","返回学习首页":"Back to home","继续学习":"Continue learning","上一步":"Back","下一步":"Next",
  "生成学习路径":"Create learning path","相关视频":"Related videos","按当前主题查找视频":"Find videos for this topic",
  "打开 YouTube 搜索":"Search YouTube","打开 Bilibili 搜索":"Search Bilibili",
  "播放平台会按关键词显示最新结果。":"The video platform returns current results for your search.",
  "课程预览":"Path preview","开始学习":"Start learning","调整学习起点":"Adjust starting point","重新生成草案":"Regenerate draft",
  "可编辑识别文字，再提交。":"Edit the transcript before submitting.","键盘听写":"Keyboard dictation",
  "例如，数据库是什么？":"For example, what is a database?","获取答案":"Get answer",
  "查看探索方向":"Explore the topic","设置学习目标":"Create path",
  "根据问题生成选择题，答后查看解析。":"Generate a multiple-choice quiz and get explanations.",
  "输入一个问题、学习目标或想记住的内容":"Enter a question, goal, or topic",
  "例如，通货膨胀和价格上涨有什么区别？":"For example, what is inflation?",
  "例如，深入探索城市交通拥堵的原因":"For example, explore traffic congestion",
  "例如，我想学会用电子表格记录月度开支":"For example, learn to track expenses in a spreadsheet",
  "直接回答一个具体问题，给出简短解释。":"Get a short explanation of a specific question.",
  "先梳理主题和关联，再沿原理、应用或其他方向追问。":"Explore the topic, its principles, and practical uses.",
  "从已有基础出发，生成分阶段路径，安排练习和验收。":"Create a learning path with exercises and checkpoints.",
  "下一题":"Next question","重新查看解析":"Review answers","复习完成":"Review complete","正确":"Correct",
  "开始 3 题自测":"Start a 3-question self-check","首次作答":"First attempt",
  "本次复测 · 重复练习":"Current retry · repeat practice","继续复测":"Resume retry",
  "原题复习，不计入独立掌握度。":"Review of previously seen questions. It does not count as independent mastery.",
  "复测记录":"Retake history","较早记录，时间未知":"Earlier retake, date unavailable",
  "旧题已纠正，原作答保留，该题不计分。":"This question was corrected. Your original choice is retained and this item is unscored.",
  "原作答":"Original choice","答案单位":"Answer unit","填写最终数值":"Enter the final number",
  "必做":"Required","补充":"Optional","作答原文":"Quoted answer",
  "这道练习没能生成。可以重试，或回看例子。":"The exercise could not be generated. Try again or revisit the example.",
  "临时资料仅供本次草案生成，刷新后如需使用请重新选择。":"Temporary materials are used for this draft only. Select them again after reloading.",
  "临时资料已清除。重新生成前可从首页重选，或在学习起点选择资料库版本。":"Temporary materials were cleared. Select them again on the home page or select saved materials before regenerating.",
  "从草案清除临时资料":"Remove temporary draft materials",
  "临时资料已从后续生成中清除。":"Future drafts will omit these temporary materials.",
  "资料版本已变化，请调整学习起点并重新选择资料。":"A saved source changed. Reopen the course setup and select it again.",
  "随堂自查，不计入掌握度。":"This inline self-check does not affect mastery.",
  "再看看解析":"Read the explanation","语音输入":"Dictate","停止语音":"Stop dictation",
  "可点输入框并使用手机键盘上的麦克风。":"Tap the field and use the microphone on your phone keyboard.",
  "正在听，请说话。":"Listening…","处理中…":"Working…","已取消等待。":"Stopped waiting.","当前浏览器语音识别失败。":"Browser dictation failed.",
  "先允许麦克风权限，或改用键盘听写。":"Allow microphone access or use keyboard dictation.",
  "输入相关的知识、例题或笔记":"Add notes, examples, or background",
  "例如，二细和三细有什么区别？":"For example, what is a database?",
  "根据输入选择了解、探索、学会或记住。意图不明确时由你决定。":"We choose a mode from your question. You can choose when it is ambiguous.",
  "基于一个主题逐步探索。":"Explore one topic step by step.",
  "选择这次学习方式":"Choose a learning mode","探索 · 主题导览":"Explore · Topic guide","了解 · 单题解答":"Understand · One answer",
  "模型回答 · 来源未核验":"AI explanation · sources not independently checked",
  "探索相关方向":"Explore related topics","选择一个方向继续探索":"Choose a direction",
  "也可以提出自己的问题":"Or ask a follow-up question","沿此分支追问":"Ask a follow-up","关联类型":"Relationship",
  "继续课程草案":"Resume path draft","继续上次操作":"Resume","放弃本地草案":"Discard draft",
  "开始或继续节点训练":"Continue this lesson","生成本次新题":"Create an exercise","先看讲解":"Read the lesson",
  "独立尝试":"Try on your own","记录我的回忆":"Submit recall","核对最新作答":"Check latest answer",
  "看完整讲解":"Read full explanation","再给一点提示":"Show a hint","跳过讲解去练习":"Skip to practice",
  "独立专项测评":"Independent assessment","视频与主动回忆":"Video and recall","直接进入文字活动":"Continue with text"
};

function translate(text) {
  return studyLocale === "en" ? labelsEN[text] || text : text;
}

function labelText(element, text) {
  element.textContent = translate(text);
  delete element.dataset.studyLabel;
  if (Object.hasOwn(labelsEN, text)) element.dataset.studyLabel = text;
  return element;
}

function studyPage(page) {
  resetView();
  stopVoiceSession();
  $("#learning-points").hidden = true;
  document.body.dataset.studyPage = page;
  $("#composer").hidden = page !== "home";
  $(".sidebar").hidden = page !== "history";
  if (page !== "lesson") $("#result").hidden = true;
  window.scrollTo({top: 0, behavior: "instant"});
}

let localeRendered;
function applyStudyLanguage() {
  document.documentElement.lang = studyLocale === "en" ? "en" : "zh-Hans";
  document.title = translate("学习助手");
  $("#locale").textContent = studyLocale === "en" ? "中文" : "English";
  document.querySelectorAll("[data-study-label]").forEach(element => {
    if (element.childElementCount === 0) element.textContent = translate(element.dataset.studyLabel);
    else if (element.firstChild?.nodeType === Node.TEXT_NODE) {
      element.firstChild.nodeValue = translate(element.dataset.studyLabel);
    }
  });
  document.querySelectorAll("[data-study-aria]").forEach(element => {
    const label = translate(element.dataset.studyAria);
    const subject = element.dataset.ariaSubject || translate(element.dataset.ariaSubjectLabel || "");
    element.setAttribute("aria-label", subject ? label + " " + subject : label);
  });
  document.querySelectorAll("[data-study-placeholder]").forEach(element => {
    element.placeholder = translate(element.dataset.studyPlaceholder);
  });
  document.querySelectorAll("[data-content-language]").forEach(element => {
    element.hidden = element.dataset.contentLanguage !== studyLocale;
  });
  const inquiry = $("#result:not([hidden]) [data-inquiry-outline]");
  if (inquiry) renderInquiryPoints(inquiry);
  if (localeRendered && $("#result").contains(localeRendered.panel)) localeRendered.render();
}

function setupStudyUI() {
  document.querySelectorAll("header button, h1, h2, summary, summary span, button, .modes span, strong, .home-intro, label").forEach(element => {
    const text = element.firstChild?.nodeType === Node.TEXT_NODE ? element.firstChild.nodeValue.trim() : "";
    if (text && Object.hasOwn(labelsEN, text)) element.dataset.studyLabel = text;
  });
  document.querySelectorAll("[aria-label]").forEach(element => {
    const label = element.getAttribute("aria-label");
    if (Object.hasOwn(labelsEN, label)) element.dataset.studyAria = label;
  });
  document.querySelectorAll("[placeholder]").forEach(element => {
    element.dataset.studyPlaceholder = element.placeholder;
  });
  $("#locale").addEventListener("click", () => {
    studyLocale = studyLocale === "zh" ? "en" : "zh";
    localStorage.setItem("study-locale", studyLocale);
    applyStudyLanguage();
  });
  studyPage("home");
  applyStudyLanguage();
}

function inquiryTitle(question) {
  return question.trim().replace(/\s+/g," ").replace(/[?!？！。]+$/,"")
    .replace(/^(?:请问|我想(?:了解|学习)|what (?:is|are)\s+)/i,"")
    .replace(/(?:是什么|是什么意思|是做什么的)$/,"").trim().slice(0,56) || question.slice(0,56);
}

function shortInquiryTitle(question) {
  const topic = inquiryTitle(question).split(/[？?。；;、]/, 1)[0];
  const limit = /[\p{Script=Han}]/u.test(topic) ? 24 : 52;
  return topic.length > limit ? topic.slice(0, limit).trimEnd() + "…" : topic;
}

function inquiryText(response, className = "answer") {
  const content = node("div", "", className);
  function inline(el, text) {
    for (const piece of text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/)) {
      if (piece.startsWith("**") && piece.endsWith("**")) el.append(node("strong", piece.slice(2,-2)));
      else if (piece.startsWith("`") && piece.endsWith("`")) el.append(node("code", piece.slice(1,-1)));
      else el.append(piece);
    }
  }
  for (const part of response.split(/(`{3}[\s\S]*?`{3})/g)) {
    if (part.startsWith("```")) {
      const block = node("pre");
      block.append(node("code", part.slice(3,-3).replace(/^[\w+-]*\r?\n/, "")));
      content.append(block);
      continue;
    }
    let list;
    const continuousMath = part.replace(/([=+×÷−])[^\S\r\n]*\r?\n[^\S\r\n]*(?=[\d(（])/gu, "$1 ");
    const lines = continuousMath.replace(/([ \t]+|(?<=[。；：！？]))(?=(?:\d{1,2}[）、]|[①-⑳]))/gu,"\n");
    for (const raw of lines.split(/\r?\n/)) {
      const line = raw.trim();
      if (!line) { list = null; continue; }
      const item = line.match(/^(?:(\d{1,2})[）)、]|\d{1,2}\.\s+|[①-⑳]|([-*•])\s+)\s*(.+)$/u);
      if (item) {
        const tag = item[2] ? "ul" : "ol";
        if (list?.localName !== tag) { list = node(tag); content.append(list); }
        const li = node("li"); inline(li,item[3]); list.append(li);
        continue;
      }
      list = null;
      const mark = className === "grading" && line.match(/^([✓✔?？✗✘])\s*(.+)$/u);
      const el = node(/^#{1,6}\s/.test(line) ? "h3" : "p");
      if (mark) el.className = /[✓✔]/.test(mark[1]) ? "grade-good" : /[?？]/.test(mark[1]) ? "grade-check" : "grade-fix";
      inline(el,line.replace(/^#{1,6}\s+/, ""));
      content.append(el);
    }
  }
  return content;
}

function renderInquiryPoints(answerBlock) {
  const visibleAnswer = answerBlock.querySelector("[data-content-language]:not([hidden])") || answerBlock;
  const headings = [...visibleAnswer.querySelectorAll("h3")].filter(heading =>
    /[\p{L}]{2}/u.test(heading.textContent) && !/^\s*[=+−\d]/.test(heading.textContent));
  const rail = $("#learning-points");
  rail.hidden = !headings.length;
  rail.replaceChildren();
  if (!headings.length) return;
  const list = node("ul");
  headings.forEach((heading, index) => {
    heading.id = "inquiry-section-" + (visibleAnswer.dataset.contentLanguage || "single") + "-" + index;
    const link = node("a", heading.textContent);
    link.href = "#" + heading.id;
    const item = node("li");
    item.append(link);
    list.append(item);
  });
  rail.append(node("h2", "知识点"), list);
}

function inquiryLanguages(response) {
  const parts = response.split(/\s*<<EN>>\s*/, 2);
  if (parts.length < 2 || !parts[0] || !parts[1]) return inquiryText(response);
  const container = node("div");
  for (const [index, language] of ["zh", "en"].entries()) {
    const block = inquiryText(parts[index]);
    block.dataset.contentLanguage = language;
    block.lang = language === "en" ? "en" : "zh-Hans";
    block.hidden = studyLocale !== language;
    container.append(block);
  }
  return container;
}

function inquiryPractice(practice) {
  const panel = section("先答一道题");
  panel.classList.add("practice-block");
  panel.append(node("p", "随堂自查，不计入掌握度。", "line-note"));
  panel.append(inquiryLanguages(practice.prompt_zh + "\n<<EN>>\n" + practice.prompt_en));
  const field = input("你的答案", panel, control => { control.rows = 2; }, "textarea");
  const solution = node("div", "", "practice-solution");
  solution.hidden = true;
  solution.append(node("h3", "参考解析"), inquiryLanguages(practice.solution_zh + "\n<<EN>>\n" + practice.solution_en));
  const reveal = () => { solution.hidden = false; };
  actions(panel, button("查看参考解析", () => {
    if (!field.value.trim()) throw new Error(translate("请先填写答案"));
    reveal();
  }, true), button("直接看解析", reveal));
  panel.append(solution);
  return panel;
}

async function openInquiry(id, title) {
  const data = await api("network/open", {id});
  const generation = data.note.generation || {};
  const mode = generation.mode === "explore" ? "explore" : "answer";
  drawInquiry(data.note.question || title, data.localized_answer || data.note.answer, id, generation.followups || [], {mode}, generation);
  focusLearningResult();
}

async function openLessonQuiz(sid, nodeCode, title) {
  const prepared = await api("quiz/lesson", {session_id: sid, node_code: nodeCode});
  await recent();
  await openQuiz(prepared.id, title, prepared, () => openCourse(sid));
}

async function openQuiz(id, title, initial, back = () => openInquiry(id), {omitExplanation = false} = {}) {
  let data = initial || await api("quiz/state", {id});
  if (!data.items.length) data = await api("quiz/prepare", {id, ...(omitExplanation && {omit_explanation: true})});
  if (state.sessionKey) sessionStorage.setItem(state.sessionKey + ":quiz", id);
  let retest = Boolean(data.retest);
  const activeItems = () => retest ? data.retest.items : data.items;
  function position() {
    const items = activeItems();
    const next = items.findIndex(item => !item.retired && item.selected == null);
    return next < 0 ? items.length : next;
  }
  let index = position();
  show(title);
  const panel = node("div", "", "quiz-page");
  result.append(panel);
  function render() {
    panel.replaceChildren();
    const items = activeItems();
    panel.append(node("p", retest ? "本次复测 · 重复练习" : "首次作答", "line-note"));
    if (retest) panel.append(node("p", "原题复习，不计入独立掌握度。", "line-note"));
    if (index >= items.length) {
      const graded = items.filter(item => !item.retired);
      const right = graded.filter(item => item.selected === item.correct).length;
      panel.append(node("h3", "复习完成"), node("p", right + " / " + graded.length));
      if (items.some(item => item.retired)) panel.append(node("p", "旧题已纠正，原作答保留，该题不计分。", "line-note"));
      actions(panel, button(!retest && data.retest && data.retest.items.some(item => item.selected == null)
        ? "继续复测" : "再测一次", async () => {
        data = await api("quiz/retest", {id});
        retest = true;
        index = position();
        render();
      }, true),
        button("重新查看解析", () => { index = 0; render(); }));
    } else {
      const item = items[index];
      const {selected} = item;
      panel.append(node("p", (index + 1) + " / " + items.length, "line-note"), inquiryText(item[studyLocale], "exercise-prompt"));
      const list = node("div", "", "quiz-options");
      item["options_" + studyLocale].forEach((option, choice) => {
        const optionButton = button(option, async () => {
          list.querySelectorAll("button").forEach(control => { control.disabled = true; });
          try {
            data = await api("quiz/submit", {id, index, option: choice, ...(retest && {retest_id: data.retest.id})});
          } finally {
            if (panel.isConnected) render();
          }
        });
        optionButton.disabled = selected != null || Boolean(item.retired);
        if (selected != null && item.correct === choice) optionButton.classList.add("correct-option");
        list.append(optionButton);
      });
      panel.append(list);
      if (selected != null || item.retired) {
        const label = item.retired ? "旧题已纠正，原作答保留，该题不计分。" :
          selected === item.correct ? "正确" : "这题还没答对";
        panel.append(node("h3", label), inquiryText(item["explanation_" + studyLocale], "lesson-copy"));
        if (item.retired && selected != null) panel.append(node("p", translate("原作答") + " · " + item["options_" + studyLocale][selected]));
        actions(panel, button(index === items.length - 1 ? "查看结果" : "下一题",
          () => { index += 1; render(); }, true));
      }
      if (index > 0) actions(panel, button("上一步", () => { index -= 1; render(); }));
    }
    if (retest) actions(panel, button("查看首次作答", () => {
      retest = false;
      index = 0;
      render();
    }));
    if (data.retest_history?.length) {
      const records = node("details", "", "secondary-tools");
      const list = node("ul", "", "plain-list");
      records.append(node("summary", "复测记录"), list);
      for (const old of data.retest_history) {
        const label = old.created_at ? new Date(old.created_at).toLocaleString()
          : translate("较早记录，时间未知");
        list.append(node("li", label + " · " + old.correct + " / " + old.total, "line-note"));
      }
      panel.append(records);
    }
    actions(panel, button("返回记录", () => {
      if (state.sessionKey) sessionStorage.removeItem(state.sessionKey + ":quiz");
      return back();
    }));
  }
  localeRendered = {panel, render};
  render();
  focusLearningResult();
}

function videoSearch(topic) {
  const section = node("section");
  section.append(node("h3", "按当前主题查找视频"), node("p", topic),
    node("p", "播放平台会按关键词显示最新结果。", "line-note"));
  const query = encodeURIComponent(topic.slice(0, 100));
  for (const [text, url] of [["打开 YouTube 搜索", "https://www.youtube.com/results?search_query="],
                             ["打开 Bilibili 搜索", "https://search.bilibili.com/all?keyword="]]) {
    const link = node("a", text, "video-source");
    link.href = url + query;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    section.append(link);
  }
  return section;
}

function relatedVideos(topic, back) {
  show("相关视频");
  result.append(videoSearch(topic));
  actions(result, button("返回记录", back));
  focusLearningResult();
}
