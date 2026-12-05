"use strict";

let beforeLeavingExam;

async function leaveActiveExam(navigate) {
  if (!beforeLeavingExam || await beforeLeavingExam()) return navigate();
}

function renderExamResume(data) {
  const entry = $("#exam-resume");
  const paper = data?.paper;
  entry.replaceChildren();
  entry.hidden = document.body.dataset.studyPage !== "home" || !["prepared", "active"].includes(paper?.status);
  if (entry.hidden) return;
  actions(entry, button(paper.expired ? "核对已到期试卷" : "继续未交试卷", async () => {
    const current = await api("exam/state", {paper_id: paper.id});
    return examDesk(paper.session_id, paper.node_code, current);
  }, true));
  if (paper.deadline) entry.append(node("p", translate("试卷截止") + " · " + formatAccountTime(paper.deadline), "line-note"));
}

async function showExamResume() {
  const view = state.view;
  const data = await api("exam/state", {});
  if (view === state.view && !view.signal.aborted) renderExamResume(data);
}

function requestedExamInteger(text) {
  const digits = "零一二三四五六七八九";
  if (/^\d+$/.test(text)) return Number(text);
  if (text === "两") return 2;
  if (text.length === 1 && digits.includes(text)) return digits.indexOf(text);
  const tens = text.match(/^([一二三四五六七八九两]?)十([一二三四五六七八九]?)$/);
  if (!tens) return NaN;
  return (tens[1] === "两" ? 2 : tens[1] ? digits.indexOf(tens[1]) : 1) * 10 +
    (tens[2] ? digits.indexOf(tens[2]) : 0);
}

async function chooseTimedExam(request, cursor, previous = []) {
  const current = await api("exam/state");
  if (["active", "prepared"].includes(current.paper?.status)) {
    return examDesk(current.paper.session_id, current.paper.node_code, current);
  }
  const normalized = request.normalize("NFKC");
  const countText = normalized.match(/([0-9零一二三四五六七八九十百千万两]+)\s*(?:道?题|questions?)/i)?.[1];
  const timeText = normalized.match(/([0-9零一二三四五六七八九十百千万两]+)\s*(?:分钟|minutes?)/i)?.[1];
  const count = countText ? requestedExamInteger(countText) : 3;
  const duration = timeText ? requestedExamInteger(timeText) : 5;
  const history = await api("workspace/recent", cursor ? {before_id: cursor} : {});
  show("选择限时测评的课程");
  result.append(node("p", request, "line-note"));
  const choices = history.history.filter(item => item.kind === "course" && !item.pending);
  for (const item of choices) actions(result, button(item.title, async () => {
    const state = await api("learning/state", {session_id: item.id});
    show("选择测评知识点");
    for (const skill of state.path?.spec?.nodes || []) {
      actions(result, button(skill.name, () => examDesk(item.id, skill.code, undefined, {count, duration})));
    }
    actions(result, button("返回课程选择", () => chooseTimedExam(request, cursor, previous)));
  }));
  if (previous.length) actions(result, button("上一页", () => chooseTimedExam(request, previous.at(-1), previous.slice(0, -1))));
  if (history.next) actions(result, button("下一页", () => chooseTimedExam(request, history.next, [...previous, cursor])));
  if (!choices.length) result.append(node("p", history.next || cursor ? "本页没有可选课程。" : "先建立包含该主题的学习课程，再选择匹配的测评题库。"));
  actions(result, button("返回学习首页", () => showHome()));
  focusLearningResult();
}

async function examDesk(sid, code, initial, request, historyBack, appealDrafts = new Map()) {
  const active = initial?.paper && ["prepared", "active"].includes(initial.paper.status);
  const data = active || historyBack ? initial :
    {...await api("exam/state", {session_id: sid, node_code: code, include_choices: true}),
      ...(initial ? {paper: initial.paper} : {})};
  const p = data.paper;
  show("独立专项测评");
  const change = async (action, args) => {
    const updated = await api("exam/" + action, args);
    if (action === "appeal") appealDrafts.delete(args.item_id);
    return examDesk(sid, code, updated, undefined, historyBack, appealDrafts);
  };
  const abort = async current => {
    await api("exam/abort", {paper_id: current.id, revision: current.revision});
    await openCourse(current.session_id);
  };
  if (!p || ["aborted", "scored"].includes(p.status)) {
    if (p?.status === "scored") {
      const score = p.score;
      result.append(node("h3", score.possible ? score.correct + " / " + score.possible : "本卷全部题目已作废 · 证据不足"),
        node("p", p.independent == null ? "未声明独立完成" : p.independent ? "自报独立完成" : "使用过帮助"));
      if (p.original_score) {
        result.append(node("p", "作废前按原判分规则计 " + p.original_score.correct + " / " + p.original_score.possible));
      }
      for (const [index, item] of score.items.entries()) {
        const box = section(item.prompt);
        const marks = {correct: "正确", partial: "部分正确", wrong: "错误", fail: "错误", ok: "正确",
          blank: "未答", unanswered: "未答", void: "已作废", pending: "等待复核", undecidable: "证据不足"};
        box.append(node("p", translate("你的答案") + "：" + (item.answer || translate("未答")) + " · " +
          translate("参考答案") + "：" + item.reference), node("p", translate(marks[item.mark] || "等待复核") + " · " + item.rubric));
        const reason = node("input");
        const question = studyLocale === "en" ? "Question " + (index + 1) : "第 " + (index + 1) + " 题";
        reason.placeholder = translate("题目或评分争议的具体原因");
        reason.value = appealDrafts.get(item.id) ?? "";
        reason.addEventListener("input", () => appealDrafts.set(item.id, reason.value));
        reason.setAttribute("aria-label", question + " · " + reason.placeholder);
        box.querySelector("h3").id = "exam-review-question-" + index;
        reason.setAttribute("aria-describedby", "exam-review-question-" + index);
        box.append(reason);
        const appeal = button("提交复核申请", () => change("appeal", {paper_id: p.id, item_id: item.id, reason: reason.value}));
        appeal.setAttribute("aria-label", question + " · " + translate("提交复核申请"));
        actions(box, appeal);
        result.append(box);
      }
      for (const review of p.reviews) {
        const source = review.policy_version ? " · 规则 " + review.policy_version + " · " + review.approved_by : "";
        const index = score.items.findIndex(item => item.id === review.item_id);
        const question = index < 0 ? "" : translate("第 {N} 题").replace("{N}", index + 1) + " · ";
        const action = {appeal: "申请复核", void: "已作废", uphold: "维持原判"}[review.action] || review.action;
        result.append(node("p", question + translate(action) + " · " + review.reason + source));
      }
    }
    if (historyBack) {
      actions(result, button("返回已交卷记录", historyBack));
      return;
    }
    examChoices(sid, code, data, change, request);
    actions(result, button("查看已交卷", () => examHistory(sid, code)),
      button("返回课程与讲解", () => openCourse(sid)));
    return;
  }
  result.append(node("p", translate(p.purpose === "node" ? "当前知识点" : "额外专项") + " · " +
    translate(data.tracks[p.track]) + " · " + p.objectives.join(" · ")));
  if (p.status === "prepared") {
    result.append(node("p", "开始后暂停工作区辅导。限时卷到期后只核对已保存答案。"));
    actions(result, button("开始作答", () => change("start", {paper_id: p.id}), true),
      button("中止此卷并返回课程", async () => {
        if (!window.confirm(translate("中止后这份试卷将关闭。继续吗？"))) return;
        const current = await api("exam/state", {paper_id: p.id});
        if (current.paper.status === "active") return examDesk(sid, code, current);
        if (current.paper.status === "prepared") return abort(current.paper);
        return examDesk(sid, code, current);
      }));
    return;
  }
  activeExam(sid, code, data, change, abort);
}

async function examHistory(sid, code, before, previous = []) {
  const history = await api("exam/history", before ? {before_id: before} : {});
  show("已交卷记录");
  for (const item of history.papers) {
    const date = formatAccountTime(item.ended_at);
    const summary = item.possible ? item.correct + "/" + item.possible : translate("本卷全部题目已作废 · 证据不足");
    actions(result, button(translate(item.subject) + " · " + translate(item.purpose === "node" ? "当前知识点" : "专项") +
      " · " + summary + " · " + date,
    async () => examDesk(item.session_id, item.node_code, await api("exam/state", {paper_id: item.id}),
      undefined, () => examHistory(sid, code, before, previous))));
    result.append(node("p", item.title, "line-note"));
  }
  if (!history.papers.length) result.append(node("p", "还没有已交卷记录。"));
  if (previous.length) actions(result, button("上一页", () =>
    examHistory(sid, code, previous.at(-1), previous.slice(0, -1))));
  if (history.next) actions(result, button("下一页", () => examHistory(sid, code, history.next, [...previous, before])));
  actions(result, button("返回测评", () => examDesk(sid, code)));
}

function examChoices(sid, code, data, change, request) {
  const clock = node("select");
  for (const [label, value] of [["不限时", "0"], ["5 分钟", "5"], ["10 分钟", "10"], ["20 分钟", "20"]]) {
    clock.add(new Option(translate(label), value));
  }
  if (request && [5, 10, 20].includes(request.duration)) clock.value = String(request.duration);
  else if (request) {
    const placeholder = new Option(translate("请选择作答时限"), "");
    placeholder.disabled = true;
    clock.prepend(placeholder);
    clock.value = "";
    result.append(node("p", "该时限暂不可用，请选择 5、10 或 20 分钟。", "line-note"));
  }
  const matching = Object.values(data.choices).some(track => request ? track.node.includes(request.count) : track.node.length);
  if (!matching) {
    result.append(node("p", "当前知识点没有匹配题量的已审核试题，可以返回课程练习。", "line-note"));
    actions(result, button("回到该知识点", () => openCourse(sid, code, {code, goPractice: true})));
  }
  const clockLabel = node("label", "作答时限");
  clockLabel.append(clock);
  result.append(clockLabel);
  for (const [track, label] of Object.entries(data.tracks)) {
    const choices = data.choices[track];
    const options = [];
    for (const [purpose, title] of [["node", "当前知识点"], ["specialty", "专项"]]) {
      for (const size of choices[purpose]) {
        if (request && (purpose !== "node" || size !== request.count)) continue;
        options.push(button(translate(title) + " · " + translate(label) + " · " + size + (studyLocale === "en" ? " questions" : " 题"),
          () => {
            if (!clock.value) {
              clock.focus();
              throw new Error(translate("请选择作答时限"));
            }
            return change("prepare", {session_id: sid, node_code: code, track, purpose, size,
              duration_minutes: Number(clock.value)});
          }, purpose === "node"));
      }
    }
    if (options.length) actions(result, ...options);
    else result.append(node("p", label + " · 未曝光题目不足", "line-note"));
  }
}

function activeExam(sid, code, data, change, abort) {
  const p = data.paper;
  const workspace = state.workspace;
  rememberActivity({type: "exam", id: p.id});
  const clock = node("p");
  const announcement = node("p", "", "line-note");
  announcement.setAttribute("role", "status");
  const feedback = node("p", "已加载服务器草稿", "line-note");
  feedback.setAttribute("role", "status");
  result.append(clock, announcement);
  const inputs = p.items.map((item, index) => {
    const prompt = inquiryText(item.prompt, "exercise-prompt");
    prompt.id = "exam-question-" + index;
    const input = node("input");
    input.id = "exam-answer-" + index;
    input.setAttribute("aria-describedby", prompt.id);
    input.value = item.answer;
    input.maxLength = 500;
    const label = node("label", translate("你的答案") + " " + (index + 1));
    label.htmlFor = input.id;
    result.append(prompt, label, input);
    return [item.id, input];
  });
  const independent = node("input");
  independent.type = "checkbox";
  const declaration = state.sessionKey && state.sessionKey + ":exam-declaration:" + p.id;
  independent.checked = Boolean(declaration && tabStorage.getItem(declaration) === "true");
  independent.addEventListener("change", () => {
    if (declaration && independent.checked) tabStorage.setItem(declaration, "true");
    else if (declaration) tabStorage.removeItem(declaration);
  });
  const selfReport = () => independent.checked ? {independent: true} : {};
  const statement = node("label", "我独立完成了本卷（自报）");
  statement.prepend(independent);
  const confirmation = section("核对到期交卷内容");
  confirmation.hidden = true;
  result.append(statement, node("p", "独立声明只在本标签页恢复。", "line-note"), feedback, confirmation);

  let revision = p.revision;
  let saved = p.items.map(({id, answer}) => ({id, answer}));
  let lastServerTime = 0;
  let sampledAt = 0;
  let expired = false;
  let reviewRequired = false;
  let finalizing = false;
  let dirtyTimer;
  let queue = Promise.resolve();

  const current = () => feedback.isConnected && state.workspace === workspace;
  const draft = () => inputs.map(([id, input]) => ({id, answer: input.value}));
  const sameAnswers = (left, right) =>
    left.length === right.length && left.every((answer, i) => answer.id === right[i].id && answer.answer === right[i].answer);
  const draftKey = state.sessionKey && state.sessionKey + ":exam-draft:" + p.id;
  const previousDraft = draftCache.read(draftKey);
  const validAnswers = answers => Array.isArray(answers) && answers.length === inputs.length && answers.every(
    (answer, index) => answer.id === inputs[index][0] && typeof answer.answer === "string");
  // Keep the version of the server answers this local edit was based on. Without
  // that ancestor (old cache versions), let the learner resolve any difference.
  let draftBase = saved;
  function writeLocalDraft() {
    return draftCache.write(draftKey, {revision, answers: draft(), base: draftBase, reviewRequired}, {urgent: true});
  }
  if (validAnswers(previousDraft?.answers)) {
    const sameRevision = previousDraft.revision === revision && !previousDraft.reviewRequired;
    draftBase = validAnswers(previousDraft.base) ? previousDraft.base
      : sameRevision ? saved : null;
    reviewRequired = !sameRevision && previousDraft.answers.some((item, index) => {
      if (item.answer === saved[index].answer) return false;
      return !draftBase || (item.answer !== draftBase[index].answer && saved[index].answer !== draftBase[index].answer);
    });
    inputs.forEach(([, input], index) => {
      const local = previousDraft.answers[index].answer;
      input.value = draftBase && local === draftBase[index].answer ? saved[index].answer : local;
    });
    if (reviewRequired) labelText(feedback, "本标签页和服务器的草稿有冲突。请先核对服务器草稿。");
    else if (!sameAnswers(draft(), saved)) {
      draftBase = saved;
      labelText(feedback, "已恢复本标签页的答案，尚未同步到服务器。");
    } else {
      draftBase = saved;
      draftCache.write(draftKey, null);
    }
  } else if (previousDraft) {
    draftCache.write(draftKey, null);
    labelText(feedback, "服务器已更新或时间已到。请核对显示的服务器答案。");
  }
  const warnOnReload = event => {
    if (current() && !sameAnswers(draft(), saved)) {
      event.preventDefault();
      event.returnValue = "";
    }
  };
  const updateReloadWarning = () => {
    if (sameAnswers(draft(), saved)) window.removeEventListener("beforeunload", warnOnReload);
    else window.addEventListener("beforeunload", warnOnReload);
  };
  const observer = new MutationObserver(() => {
    if (current()) return;
    if (beforeLeavingExam === guardNavigation) beforeLeavingExam = undefined;
    window.removeEventListener("beforeunload", warnOnReload);
    window.removeEventListener("pagehide", sendOnExit);
    clearTimeout(dirtyTimer);
    observer.disconnect();
  });
  observer.observe(result, {childList: true});
  const syncClock = snapshot => {
    if (!p.deadline) return;
    lastServerTime = Date.parse(snapshot.server_time);
    sampledAt = performance.now();
    expired = Boolean(snapshot.expired);
  };
  const remaining = () => {
    if (!p.deadline) return Infinity;
    const elapsed = performance.now() - sampledAt;
    return Date.parse(p.deadline) - lastServerTime - elapsed;
  };
  syncClock(p);
  const lockFields = () => {
    for (const [, input] of inputs) input.readOnly = finalizing || expired;
    independent.disabled = finalizing;
  };
  const tick = () => {
    if (!current()) return;
    const seconds = Math.ceil(remaining() / 1000);
    if (seconds <= 0 || expired) {
      expired = true;
      labelText(clock, "时间已到。请检查服务器保存的答案后交卷。");
      labelText(announcement, "时间已到。请检查服务器保存的答案后交卷。");
      lockFields();
    } else {
      clock.textContent = Number.isFinite(seconds) ?
        translate("剩余时间") + " " + Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0") :
        translate("开始时间") + " " + formatAccountTime(p.started_at);
      const threshold = seconds <= 60 ? "剩余一分钟。" : seconds <= 300 ? "剩余五分钟。" : "";
      if (threshold && announcement.dataset.studyLabel !== threshold) labelText(announcement, threshold);
      if (!threshold && announcement.textContent) labelText(announcement, "");
    }
    if (p.deadline) setTimeout(tick, 250);
  };
  function failed(error) {
    if (current()) feedback.textContent = "尚未确认保存 · " + error.message + "。可重试或核对服务器草稿。";
  }
  function flush() {
    clearTimeout(dirtyTimer);
    const operation = queue.catch(() => {}).then(async () => {
      if (!current()) return;
      if (expired || remaining() <= 0) throw new Error(translate("已到作答截止时间"));
      if (reviewRequired) throw new Error(translate("本标签页和服务器的草稿有冲突。请先核对服务器草稿。"));
      const answers = draft();
      if (sameAnswers(answers, saved)) return;
      labelText(feedback, "正在保存…");
      const {paper} = await api("exam/save", {paper_id: p.id, revision, answers});
      if (paper.status !== "active" || !sameAnswers(answers, paper.items)) {
        throw new Error("服务器草稿已变更，请先核对");
      }
      revision = paper.revision;
      saved = answers;
      draftBase = answers;
      if (sameAnswers(draft(), saved)) draftCache.write(draftKey, null);
      else writeLocalDraft();
      updateReloadWarning();
      syncClock(paper);
      labelText(feedback, sameAnswers(draft(), saved) ? "草稿已保存" : "有新修改尚未保存");
    });
    queue = operation;
    return operation;
  }
  function sendOnExit() {
    if (!current() || finalizing || expired || reviewRequired || remaining() <= 0 || sameAnswers(draft(), saved)) return;
    clearTimeout(dirtyTimer);
    const headers = {"Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID()};
    if (accountMode) headers["X-CSRF-Token"] = state.account.csrf_token;
    else if (state.token.startsWith("basic:")) headers["X-Study-Workspace"] = state.token.slice(6);
    else headers.Authorization = "Bearer " + state.token;
    void fetch("/v1/exam/save", {method: "POST", headers, keepalive: true,
      body: JSON.stringify({paper_id: p.id, revision, answers: draft()})}).catch(() => {});
  }
  window.addEventListener("pagehide", sendOnExit);
  updateReloadWarning();
  async function guardNavigation() {
    if (!current()) return true;
    if (finalizing) return false;
    if (sameAnswers(draft(), saved)) return true;
    finalizing = true;
    lockFields();
    try {
      await flush();
      return sameAnswers(draft(), saved);
    } catch (error) {
      failed(error);
      return confirm(translate("有些答案还未保存到服务器。仍要离开并放弃这些修改？"));
    } finally {
      finalizing = false;
      if (current()) lockFields();
    }
  }
  beforeLeavingExam = guardNavigation;
  for (const [, input] of inputs) input.addEventListener("input", () => {
    if (finalizing || expired) return;
    clearTimeout(dirtyTimer);
    labelText(feedback, reviewRequired ? "本标签页和服务器的草稿有冲突。请先核对服务器草稿。" : "有新修改尚未保存");
    writeLocalDraft();
    updateReloadWarning();
    // Near the deadline avoid waiting for another full debounce interval.
    dirtyTimer = setTimeout(() => flush().catch(failed), remaining() <= 1000 ? 0 : 250);
  });
  const readServer = () => api("exam/state", {paper_id: p.id});
  const reconcile = async () => {
    const local = draft();
    const {paper} = await readServer();
    if (paper.status !== "active") return examDesk(sid, code, {...data, paper});
    if (paper.expired) return showSubmission(paper);
    const server = paper.items.map(({id, answer}) => ({id, answer}));
    const base = reviewRequired ? draftBase : saved;
    const conflicts = local.flatMap((item, i) => item.answer !== server[i].answer &&
      (!base || (item.answer !== base[i].answer && server[i].answer !== base[i].answer)) ? [i + 1] : []);
    if (conflicts.length && !window.confirm(translate("第 {N} 题在两处同时修改。保留这些题的本地答案，其余自动合并？取消可继续核对现有草稿。")
      .replace("{N}", conflicts.join(", ")))) return;
    inputs.forEach(([, input], i) => { input.value = base && local[i].answer === base[i].answer ? server[i].answer : local[i].answer; });
    revision = paper.revision;
    saved = server;
    draftBase = server;
    reviewRequired = false;
    if (sameAnswers(draft(), saved)) draftCache.write(draftKey, null);
    else writeLocalDraft();
    updateReloadWarning();
    syncClock(paper);
    if (!expired) confirmation.hidden = true;
    labelText(feedback, sameAnswers(draft(), saved) ? "草稿已与服务器同步" : "草稿已合并，尚未保存");
  };
  function showSubmission(paper) {
    syncClock(paper);
    lockFields();
    const local = new Map(draft().map(({id, answer}) => [id, answer]));
    confirmation.replaceChildren(node("h3", "将提交的服务器答案"));
    paper.items.forEach((item, index) => {
      const box = section(translate("题目") + " " + (index + 1));
      box.append(inquiryText(item.prompt), node("p", translate("服务器保存") + " · " + (item.answer || translate("未答"))));
      if (local.get(item.id) !== item.answer) {
        box.append(node("p", translate("未同步，不会提交") + " · " + (local.get(item.id) || translate("未答")), "line-note"));
      }
      confirmation.append(box);
    });
    actions(confirmation, button("确认提交此服务器版本", async () => {
      if (!current() || finalizing) return;
      finalizing = true;
      lockFields();
      try {
        const receipt = await api("exam/submit", {paper_id: p.id, revision: paper.revision, answers: [],
          use_saved: true, ...selfReport()});
        draftCache.write(draftKey, null);
        return examDesk(sid, code, receipt);
      } catch (error) {
        confirmation.hidden = true;
        failed(error);
      } finally {
        finalizing = false;
        if (current()) lockFields();
      }
    }, true));
    confirmation.hidden = false;
    confirmation.querySelector("button").focus();
  }
  const finish = async submit => {
    if (finalizing) return;
    if (!submit && !window.confirm(translate("中止后这份试卷将关闭。继续吗？"))) return;
    const unanswered = submit && !expired && remaining() > 0 ? draft().filter(item => !item.answer.trim()).length : 0;
    if (unanswered && !window.confirm(translate("还有 {N} 道未答题。确认交卷？").replace("{N}", unanswered))) return;
    finalizing = true;
    lockFields();
    clearTimeout(dirtyTimer);
    try {
      if (submit && !expired && remaining() > 0) {
        // Flush a final edit and propagate any error before attempting submission.
        await flush();
      } else {
        try {
          await queue;
        } catch (error) {
          failed(error);
          // A rejected save cannot prevent an explicitly confirmed abort.
        }
      }
      if (!current()) return;
      if (!submit) {
        const {paper} = await readServer();
        if (paper.status !== "active") return examDesk(sid, code, {...data, paper});
        await abort(paper);
        draftCache.write(draftKey, null);
      } else if (expired || remaining() <= 0) {
        const {paper} = await readServer();
        if (paper.status !== "active") return examDesk(sid, code, {...data, paper});
        showSubmission(paper);
      } else {
        const receipt = await api("exam/submit", {paper_id: p.id, revision, answers: draft(),
          use_saved: false, ...selfReport(), confirm_blank: unanswered === inputs.length});
        draftCache.write(draftKey, null);
        await examDesk(sid, code, receipt);
      }
    } catch (error) {
      failed(error);
      // A request can cross the deadline or commit before losing the connection.
      // Keep local inputs visible and let the learner inspect the server copy.
      try {
        const {paper} = await readServer();
        if (paper.status !== "active") return examDesk(sid, code, {...data, paper});
        if (paper.expired) showSubmission(paper);
        else syncClock(paper);
      } catch (recoveryError) {
        failed(recoveryError);
      }
    } finally {
      finalizing = false;
      if (current()) lockFields();
    }
  };
  actions(result,
    button("保存草稿", async () => { if (!finalizing) await flush().catch(failed); }),
    button("核对服务器草稿", async () => {
      if (finalizing) return;
      finalizing = true;
      lockFields();
      clearTimeout(dirtyTimer);
      try {
        await queue.catch(failed);
        await reconcile();
      } finally {
        finalizing = false;
        if (current()) lockFields();
      }
    }),
    button("交卷并查看复盘", () => finish(true), true),
    button("中止此卷并返回课程", () => finish(false)));
  tick();
}

async function mediaDesk(sid, code, loaded, activityRevision) {
  const target = {session_id: sid, node_code: code};
  const data = loaded || await api("media/list", target);
  show("视频与主动回忆");
  result.append(videoSearch());
  const resources = data.resources.filter(item => item.matches);
  result.append(node("p", "当前学习目标：" + data.objective));
  result.append(node("p", resources.length ?
    "可跳过视频直接看讲解。打开外链会连接发布方网站。建议为回忆留出两分钟。" :
    "本节点目前没有匹配的视频，可以继续文字学习。", "line-note"));
  actions(result, button("直接进入文字活动", () => nodeActivity(sid, code)));
  for (const e of resources) {
    const box = section(e.title);
    box.append(node("p", [e.publisher, e.language, e.objective, e.matches ? "匹配本节点" : "资源目录"].join(" · ")));
    const draftKey = state.sessionKey && state.sessionKey + ":answer:media:" + data.path_id + ":" + code + ":" + e.id;
    const record = async (action, answer) => {
      const linked = activityRevision && e.matches && action === "recall";
      const saved = await api("media/record", {...target, path_id: data.path_id, resource_id: e.id, action,
        ...(answer ? {answer} : {}), ...(linked ? {activity_revision: activityRevision} : {})});
      if (action === "recall" || action === "skip") draftCache.write(draftKey, null);
      return linked ? nodeActivity(sid, code) : mediaDesk(sid, code, saved, activityRevision);
    };
    if (e.url) {
      box.append(node("p", e.content_level === "content_verified" ? "片段字幕已核对" : "资源链接已核对", "line-note"));
      const link = node("a", "在发布方网站观看");
      link.href = e.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.addEventListener("click", () => {
        api("media/record", {...target, path_id: data.path_id, resource_id: e.id, action: "opened"})
          .catch(error => { status.textContent = error.message; });
      });
      box.append(link);
      actions(box, button("记录我已观看", () => record("watched")));
    } else {
      actions(box, button("重新核验链接", async () => mediaDesk(sid, code, await api("media/check", {...target, resource_id: e.id}), activityRevision)));
    }
    const recall = node("textarea");
    recall.value = draftCache.read(draftKey) ?? "";
    recall.addEventListener("input", () => draftCache.write(draftKey, recall.value || null, {urgent: true}));
    if (e.segment) {
      const citation = node("a", "查看发布方字幕");
      citation.href = e.segment.source;
      citation.target = "_blank";
      citation.rel = "noopener noreferrer";
      box.append(node("p", "字幕核对片段 " + e.segment.start + "–" + e.segment.end + " 秒"), citation);
    }
    const question = node("label", e.segment?.question || e.recall_prompt);
    question.append(recall);
    box.append(question);
    actions(box, button("保存目标回忆", () => record("recall", recall.value)),
      button("跳过并继续文字活动", async () => {
        await api("media/record", {...target, path_id: data.path_id, resource_id: e.id, action: "skip"});
        await nodeActivity(sid, code);
      }));
    for (const a of data.activities.filter(a => a.resource_id === e.id)) {
      box.append(node("p", a.action === "recall" ? "我的回忆：" + a.answer : a.action === "watched" ? "已自报观看" : a.action === "opened" ? "已打开链接" : "已跳过"));
    }
    result.append(box);
  }
}
