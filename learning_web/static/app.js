"use strict";

const $ = selector => document.querySelector(selector);
const state = {mode: "auto", session: null, token: sessionStorage.getItem("study-access") || "",
  workspace: new AbortController(), sessionKey: null};
const result = $("#result");
const status = $("#status");

function node(tag, text = "", className = "") {
  const element = document.createElement(tag);
  labelText(element, text);
  if (className) element.className = className;
  return element;
}

function button(text, action, primary = false) {
  const element = node("button", text, primary ? "" : "quiet");
  element.type = "button";
  const workspace = state.workspace;
  element.addEventListener("click", () => {
    if (workspace === state.workspace) perform(action, element);
  });
  return element;
}

function section(title) {
  const element = node("section");
  element.append(node("h3", title));
  return element;
}

function actions(container, ...buttons) {
  const row = node("div", "", "button-row");
  row.append(...buttons);
  container.append(row);
}

function show(title) {
  studyPage("lesson");
  result.hidden = false;
  result.replaceChildren(node("h2", title));
}

async function api(path, data = {}, signal, logicalId) {
  if (!state.token) {
    $("#access-dialog").showModal();
    throw new Error("请先连接工作区");
  }
  const {token, workspace} = state;
  const authorization = token.startsWith("basic:")
    ? {"X-Study-Workspace": token.slice(6)}
    : {"Authorization": "Bearer " + token};
  const handle = await requestKey(path, data, token, logicalId);
  workspace.signal.throwIfAborted();
  const request = new AbortController();
  const abort = () => request.abort();
  workspace.signal.addEventListener("abort", abort, {once: true});
  signal?.addEventListener("abort", abort, {once: true});
  if (signal?.aborted) abort();
  let response, payload;
  try {
    response = await fetch("/v1/" + path, {
      method: "POST", body: JSON.stringify(data), signal: request.signal,
      headers: {"Content-Type": "application/json", ...authorization,
        ...(handle.key ? {"Idempotency-Key": handle.key} : {})}
    });
    payload = await response.json();
    request.signal.throwIfAborted();
  } finally {
    workspace.signal.removeEventListener("abort", abort);
    signal?.removeEventListener("abort", abort);
  }
  if (response.status === 401) {
    if (state.token !== token) throw new Error("工作区已切换，请重新操作");
    if (token.startsWith("basic:")) throw new Error("请重新打开网站并登录工作区");
    resetWorkspace("");
    $("#access-dialog").showModal();
    throw new Error("工作区令牌不可用");
  }
  if (response.ok || !uncertainResponse(response.status, payload.code)) handle.completed();
  if (!response.ok) {
    const message = payload.message || payload.code || "请求失败";
    if (payload.code === "E_MODEL_BUSY") throw new Error(message + "。稍后点击相同操作会继续原请求。");
    throw new Error(message);
  }
  return payload;
}

async function perform(action, control) {
  const workspace = state.workspace;
  if (control) control.disabled = true;
  labelText(status, "处理中…");
  try {
    await action();
    if (workspace === state.workspace && status.dataset.studyLabel === "处理中…") labelText(status, "");
  } catch (error) {
    if (workspace === state.workspace) labelText(status, error.name === "AbortError" ? "已取消等待。" : error.message);
  } finally {
    if (control && workspace === state.workspace) control.disabled = false;
  }
}

async function recent() {
  const data = await api("workspace/recent");
  const list = $("#recent");
  list.replaceChildren();
  for (const entry of data.history) {
    const row = node("li", "", "history-row");
    const title = entry.title;
    const open = button(title, () => entry.kind === "course" ? openCourse(entry.id) : openInquiry(entry.id, title));
    if (entry.kind === "inquiry") {
      delete open.dataset.studyLabel;
      open.textContent = title;
      open.append(node("span", " · "), node("span", entry.mode === "explore" ? "探索" : "了解"));
    }
    const remove = button("删除", async () => {
      if (!confirm(translate("从学习记录删除这条记录？"))) return;
      await api("workspace/hide", {id: entry.id, kind: entry.kind});
      if (entry.kind === "course" && sessionStorage.getItem(state.sessionKey) === entry.id) {
        sessionStorage.removeItem(state.sessionKey);
      }
      const storage = await workspaceKey("course");
      const job = JSON.parse(sessionStorage.getItem(storage) || "null");
      if (job?.sessionId === entry.id) sessionStorage.removeItem(storage);
      await recent();
    });
    remove.setAttribute("aria-label", translate("删除") + " " + title);
    row.append(open, remove);
    list.append(row);
  }
  if (!data.history.length) list.append(node("li", "还没有学习记录", "line-note"));
}

async function memories() {
  const data = await api("memory/list");
  const list = $("#memory-list");
  list.replaceChildren();
  for (const card of data.cards) {
    const row = node("li");
    const detail = node("details");
    detail.append(node("summary", card.front), node("p", card.back, "answer"));
    row.append(detail);
    list.append(row);
  }
  if (!data.cards.length) list.append(node("li", "还没有卡片", "line-note"));
}

async function answer(question, context = {}) {
  if (!question) throw new Error("请输入想了解的问题");
  const data = await api("knowledge/answer", {question, ...context, bilingual: true});
  await recent();
  drawInquiry(question, data.answer, data.knowledge_id, data.followups, context);
}

function inquiryText(response) {
  const paragraph = node("p", "", "answer");
  const text = response.replace(/^#{1,6}\s+(.+)$/gm, "**$1**");
  for (const part of text.split(/(\*\*[^*\n]+\*\*)/)) {
    paragraph.append(part.startsWith("**") && part.endsWith("**") ? node("strong", part.slice(2, -2)) : part);
  }
  return paragraph;
}

function drawInquiry(question, response, knowledgeId, followups = [], context = {}) {
  show(inquiryTitle(question));
  if (context.mode) result.append(node("p", context.mode === "explore" ? "探索 · 主题导览" : "了解 · 单题解答", "line-note"));
  result.append(inquiryLanguages(response), node("p", "模型回答 · 来源未核验", "line-note"));
  if (context.mode !== "answer") {
    const branch = section("选择一个方向继续探索");
    const next = {parent_id: knowledgeId, mode: "explore", ...(context.materials && {materials: context.materials})};
    const follow = input("也可以提出自己的问题", branch);
    const relation = selection("关联类型", branch, Object.entries(relationLabels));
    actions(branch, ...followups.map(item => button(item, () => answer(item, next))),
      button("沿此分支追问", () => answer(follow.value.trim(), {...next, relation: relation.value})));
    result.append(branch);
  } else {
    actions(result, button("探索相关方向", () => answer(question, {parent_id: knowledgeId, mode: "explore",
      ...(context.materials && {materials: context.materials})})));
  }
  if (!response.includes("<<EN>>")) actions(result, button("翻译已保存的讲解", async () => {
    const localized = await api("network/translate", {id: knowledgeId});
    drawInquiry(question, localized.answer, knowledgeId, followups, context);
  }));
  actions(result, button("生成学习路径", () => newCourse(question, knowledgeId), true),
    button("专项复习", () => openQuiz(knowledgeId, inquiryTitle(question))),
    button("相关视频", () => relatedVideos(inquiryTitle(question), () => openInquiry(knowledgeId))));
}

function focusLearningResult() {
  result.focus({preventScroll: true});
  result.scrollIntoView({block: "start"});
}

async function workspaceKey(key) {
  const {workspace, token} = state;
  const namespace = await workspaceNamespace(token);
  workspace.signal.throwIfAborted();
  return namespace + ":" + key;
}

async function newCourse(goal, knowledgeId) {
  if (!state.token) return api("goals/open", {raw_goal: goal});
  const storage = await workspaceKey("course");
  let job = JSON.parse(sessionStorage.getItem(storage) || "null");
  if (job && (job.goal !== goal || job.knowledgeId !== knowledgeId)) throw new Error("请先继续或放弃尚未发布的课程草案");
  if (!job) {
    job = {id: crypto.randomUUID(), goal, knowledgeId, materials: currentMaterials(), revision: 0};
    sessionStorage.setItem(storage, JSON.stringify(job));
  }
  await resumeJob(job, storage);
}

async function resumeJob(job, storage) {
  const suffix = path => job.id + "-" + path;
  const opened = job.knowledgeId
    ? await api("network/course", {id: job.knowledgeId, goal: job.goal}, undefined, suffix("open"))
    : await api("goals/open", {raw_goal: job.goal, title: inquiryTitle(job.goal)}, undefined, suffix("open"));
  const sid = opened.session_id;
  job.sessionId = sid;
  sessionStorage.setItem(storage, JSON.stringify(job));
  state.session = sid;
  if (state.sessionKey) sessionStorage.setItem(state.sessionKey, sid);
  await api("goals/confirm", {session_id: sid, terminal: job.goal}, undefined, suffix("confirm"));
  await recent();
  if (job.configure) return prepareCourse(sid, job, storage);
  await draftCourse(sid, {job, storage});
}

async function prepareCourse(sid, job, storage) {
  const data = await api("domain/profile", {session_id: sid});
  show("确认学习起点");
  const label = node("label", "已有基础（可选）");
  const baseline = node("textarea");
  baseline.rows = 2;
  baseline.value = job.baseline || "";
  baseline.placeholder = "例如：懂数列定义，还不能独立证明";
  label.append(baseline);
  const summary = node("p", "建议调研 R" + data.profile.research_depth, "line-note");
  result.append(node("p", job.goal), label, summary);
  const saved = section("引用学习资料（最多三份）");
  const picked = new Set(job.materialIds || []);
  async function showMaterialOptions(beforeId) {
    const page = await api("library/list", beforeId ? {before_id: beforeId} : {});
    if (!page.items.length) return;
    more.replaceChildren();
    for (const item of page.items) {
      const box = input(item.title + " · v" + item.revision, options, field => {
        field.type = "checkbox"; field.checked = picked.has(item.id);
      });
      box.addEventListener("change", () => box.checked ? picked.add(item.id) : picked.delete(item.id));
    }
    if (page.next) actions(more, button("加载更多资料", () => showMaterialOptions(page.next)));
    if (!saved.isConnected) result.append(saved);
  }
  const options = node("div"), more = node("div");
  saved.append(options, more);
  await showMaterialOptions();
  const confirm = async () => {
    const value = baseline.value.trim();
    if (value !== (job.baseline || "")) {
      await api("goals/confirm", {session_id: sid, terminal: job.goal, constraints: {baseline: value}});
      job.baseline = value;
      sessionStorage.setItem(storage, JSON.stringify(job));
    }
  };
  actions(result, button("生成学习路径", async () => {
    if (picked.size > 3) throw new Error("请选择最多三份资料");
    job.materialIds = [...picked];
    await confirm();
    if (job.subjects?.length || job.confirmedLevel) {
      await api("domain/confirm", {session_id: sid, subjects: job.subjects || [], level: job.confirmedLevel || "unknown",
        ...(baseline.value.trim() ? {baseline_evidence: baseline.value.trim()} : {})});
    }
    job.started = true;
    sessionStorage.setItem(storage, JSON.stringify(job));
    await draftCourse(sid, {job, storage});
  }, true), button("分析学习起点", async () => {
    await confirm();
    const analysed = await api("domain/profile", {session_id: sid, assist: true});
    const suggested = analysed.suggestion;
    summary.textContent = suggested.subjects.join("、") + " · " + suggested.evidence;
    if (suggested.baseline_suggestion || suggested.subjects.length) actions(summary, button("采用此建议", () => {
      if (suggested.baseline_suggestion) baseline.value = suggested.baseline_suggestion;
      job.subjects = suggested.subjects.map(item => item.slice(0, 80).trim()).filter(Boolean).slice(0, 6);
      job.confirmedLevel = suggested.level;
      sessionStorage.setItem(storage, JSON.stringify(job));
    }));
  }));
  result.append(researchForm(data.profile, data.research, sid, confirm));
}

function showPendingJob(job, storage) {
  show("继续课程草案");
  result.append(node("p", job.goal));
  actions(result, button("继续上次操作", () => resumeJob(job, storage), true), button("放弃本地草案", async () => {
    sessionStorage.removeItem(storage);
    studyPage("home");
  }));
}

async function draftCourse(sid, workflow = null) {
  const {job, storage} = workflow || {};
  const prepared = job ? job.materials : currentMaterials();
  const materials = Array.isArray(prepared) ? prepared : (prepared ? [prepared] : []);
  const id = job ? job.id + "-generate-" + job.revision : undefined;
  const draft = await api("plans/generate", {session_id: sid, method_execution: true, ...(materials.length ? {materials} : {}),
    ...(job?.subjects?.length ? {subjects: job.subjects} : {}),
    ...(job?.materialIds?.length ? {material_ids: job.materialIds} : {})}, undefined, id);
  show("课程预览");
  const list = node("ol", "", "path-bands");
  for (const band of draft.outline) list.append(node("li", band.name + " · " + band.skills.join("、")));
  result.append(list);
  if (draft.prior_ability_candidates?.length) {
    const prior = section("可用于诊断的既有能力");
    for (const item of draft.prior_ability_candidates) {
      actions(prior, button(item.ability + " · 查看原课程", () => openCourse(item.course_id)));
    }
    result.append(prior);
  }
  actions(result, button("开始学习", async () => {
    await api("plans/publish", {draft_id: draft.draft_id}, undefined, job ? job.id + "-publish-" + job.revision : undefined);
    if (storage) sessionStorage.removeItem(storage);
    await openCourse(sid);
  }, true), ...(job ? [button("调整学习起点", () => prepareCourse(sid, job, storage))] : []), button("重新生成草案", async () => {
    if (job) {
      job.revision += 1;
      sessionStorage.setItem(storage, JSON.stringify(job));
    }
    await draftCourse(sid, workflow);
  }));
}

async function nodeActivity(sid, code, command = {action: "view"}) {
  const scope = {session_id: sid, node_code: code};
  const response = await api("learning/lesson", {...scope, activity: command});
  if (!response.activity) throw new Error("此节点还没有讲解，请先在课程中补充。");
  const step = response.activity;
  show(step.objective);
  if (step.guidance_source === "local") result.append(node("p", "本地引导 · 已保留这次回忆", "line-note"));
  result.append(node("p", step.instruction, "answer"),
    node("p", "约 " + step.estimated_minutes + " 分钟 · 辅助 L" + step.assistance, "line-note"));
  if (step.kind === "text_lesson") {
    const media = await api("media/list", scope);
    if (media.resources.some(item => item.matches && item.url)) {
      actions(result, button("视频示例与回忆", () => mediaDesk(sid, code, media, step.revision)));
    }
  }
  if (step.kind === "independent_test" && step.assessment_tracks?.length) {
    actions(result, button("当前知识点专项测评", () => examDesk(sid, code)));
  }
  const input = node("textarea");
  if (step.allowed_actions.includes("recall")) {
    const label = node("label", "合上资料后，你能想起什么？");
    label.append(input);
    result.append(label);
  }
  const difficulty = node("select");
  if (step.kind === "remediation") {
    const options = {method: "方法", concept: "概念", prerequisite: "前置知识", calculation: "计算",
      condition: "题目条件", expression: "表达", insufficient_evidence: "过程不完整", item_defect: "题目有问题"};
    for (const [key, text] of Object.entries(options)) difficulty.add(new Option(text, key));
    difficulty.value = step.error || "method";
    const label = node("label", "你想优先补哪一项？");
    label.append(difficulty);
    result.append(label);
  }
  const labels = {teach: "先看讲解", try: "独立尝试", recall: "记录我的回忆",
    skip: "跳过讲解去练习", hint: "再给一点提示", explain: "看完整讲解", check: "核对最新作答"};
  for (const action of step.allowed_actions) {
    actions(result, button(labels[action], () => nodeActivity(sid, code, {
      action, revision: step.revision, ...(action === "recall" && {answer: input.value.trim()}),
      ...(action === "teach" && step.kind === "remediation" && {difficulty: difficulty.value})
    })));
  }
  if (step.kind === "independent_test") {
    for (const task of step.tasks || []) {
      result.append(taskBlock(task, sid, () => nodeActivity(sid, code), false));
    }
    if (!step.tasks?.length) actions(result, button("生成本次新题", async () => {
      await api("learning/next_exercise", {...scope, activity_revision: step.revision}, undefined, "activity-exercise:" + step.revision);
      await nodeActivity(sid, code);
    }));
  }
  actions(result, button("返回课程", () => openCourse(sid)));
}

function lessonBlock(lesson, sid) {
  const block = section(lesson.name || lesson.node_code);
  block.append(node("p", lesson.explanation, "answer"));
  if (lesson.example) block.append(node("p", lesson.example.prompt), node("p", lesson.example.walkthrough, "answer"));
  actions(block, button("读完了", async () => {
    await api("learning/lesson", {session_id: sid, node_code: lesson.node_code, completed: true,
      ...(lesson.content_digest && {content_digest: lesson.content_digest})});
    await openCourse(sid);
  }));
  return block;
}

function taskBlock(task, sid, resume = () => openCourse(sid), allowHints = true) {
  const block = section("练习");
  block.append(node("p", task.prompt, "answer"));
  const label = node("label", "你的答案");
  const input = node("textarea");
  input.rows = 3;
  label.append(input);
  block.append(label);
  const hint = node("p", "", "line-note");
  block.append(hint);
  actions(block,
    button("提交作答", async () => {
      const content = input.value.trim();
      if (!content) throw new Error("请先填写答案");
      const data = await api("learning/submit", {session_id: sid, task_id: task.id, answer: content});
      await resume();
      status.textContent = data.verdict || data.result;
    }, true),
    ...(allowHints ? [button("获取提示", async () => {
      const data = await api("learning/hint", {session_id: sid, task_id: task.id});
      hint.textContent = data.text || "没有更多提示。";
    })] : []));
  return block;
}

function pendingBlock(pending, sid) {
  const block = section(pending.review_status === "needs_evidence" ? "复核需要补充证据" : "待复核");
  block.append(node("p", pending.answer, "answer"));
  if (pending.reason) block.append(node("p", pending.reason));
  const label = node("label", "补充说明");
  const evidence = node("textarea");
  evidence.rows = 2;
  label.append(evidence);
  block.append(label);
  actions(block, button("提交复核", async () => {
    const extra = evidence.value.trim();
    const data = await api(pending.next.path, {...pending.next.arguments, ...(extra ? {supporting_evidence: extra} : {})});
    await openCourse(sid);
    status.textContent = data.reason || data.judge;
  }, true));
  return block;
}

function checkpointBlock(gate, sid) {
  const block = section(gate.band.name + " · 阶段检查");
  block.append(node("p", gate.checkpoint.task || ""));
  const criteria = node("ul");
  for (const check of gate.checkpoint.criteria) criteria.append(node("li", check.criterion || check.text || check.id));
  block.append(criteria);
  const label = node("label", "能核对这些判据的成果或说明");
  const submission = node("textarea");
  submission.rows = 3;
  label.append(submission);
  block.append(label);
  actions(block, button("提交阶段检查", async () => {
    if (!submission.value.trim()) throw new Error("请先填写成果说明");
    const saved = await api("learning/checkpoint", {session_id: sid, band_code: gate.band.code, submission: submission.value.trim()});
    await openCourse(sid);
    status.textContent = {pass: "阶段检查通过。", fail: "阶段检查仍有不足。", undecidable: "需要补充阶段证据。"}[saved.status] || "";
  }, true));
  return block;
}

function drawDiff(block, draft, sid, storage) {
  const box = node("div");
  box.append(node("p", "保留：" + (draft.diff.kept_details.map(item => item.name).join("、") || "无")));
  box.append(node("p", "替换：" + (draft.diff.removed_details.map(item => item.name).join("、") || "无")));
  if (draft.diff.recovered_evidence.length) box.append(node("p", "可继承 " + draft.diff.recovered_evidence.length + " 段验收证据。"));
  if (draft.diff.recheck.length) box.append(node("p", "需要重新核对：" + draft.diff.recheck.join("、")));
  for (const item of draft.diff.recheck_details || []) {
    box.append(node("p", item.code + " · " + item.reason + " · 原记录 " + item.checkpoint_id, "line-note"));
  }
  if (draft.diff.unbudgeted_checkpoints.length) box.append(node("p", "部分旧阶段未登记考核时长。", "line-note"));
  if (draft.diff.added.length) box.append(node("p", "新增：" + draft.diff.added.map(item => item.name).join("、")));
  const delta = draft.diff.remaining_minutes_delta;
  box.append(node("p", "剩余 " + draft.diff.before_remaining + " → " + draft.diff.after_remaining +
    " 分钟（" + (delta > 0 ? "+" : "") + delta + "）", "line-note"));
  actions(box, button("应用新版本", async () => {
    await api("plans/apply_replan", {draft_id: draft.draft_id});
    sessionStorage.removeItem(storage);
    await openCourse(sid);
  }, true), button("取消调节", async () => {
    await api("plans/cancel_replan", {draft_id: draft.draft_id});
    sessionStorage.removeItem(storage);
    box.remove();
  }));
  block.append(box);
}

function adjustment(bands, sid, pending, storage) {
  const block = section("调节学习路径");
  const label = node("label", "从哪个阶段之后调整？");
  const anchor = node("select");
  for (const band of bands.slice(0, -1)) {
    const option = node("option", band.name);
    option.value = band.code;
    anchor.append(option);
  }
  label.append(anchor);
  const scope = node("fieldset");
  scope.append(node("legend", "选择要替换的阶段"));
  const drawScope = () => {
    scope.replaceChildren(node("legend", "选择要替换的阶段"));
    const index = bands.findIndex(item => item.code === anchor.value);
    for (const band of bands.slice(index + 1)) {
      const item = node("label", band.name);
      const tick = node("input");
      tick.type = "checkbox";
      tick.value = band.code;
      tick.checked = true;
      item.prepend(tick);
      scope.append(item);
    }
  };
  anchor.addEventListener("change", drawScope);
  drawScope();
  const request = node("label", "想怎么调整？");
  const text = node("textarea");
  text.rows = 2;
  text.placeholder = "例如，后面减少重复讲解，多做变式练习。";
  request.append(text);
  if (anchor.options.length) {
    block.append(label, scope, request);
    actions(block, button("预览调节", async () => {
      if (!text.value.trim()) throw new Error("请先填写调节要求");
      const selected = Array.from(scope.querySelectorAll("input:checked"), item => item.value);
      if (!selected.length) throw new Error("请至少选择一个阶段");
      const request = new AbortController();
      const cancel = button("取消等待", () => request.abort());
      block.append(cancel);
      try {
        const job = {session_id: sid, after_band: anchor.value, band_codes: selected, instruction: text.value.trim()};
        sessionStorage.setItem(storage, JSON.stringify({job}));
        const draft = await api("plans/replan", job, request.signal);
        sessionStorage.setItem(storage, JSON.stringify({draft, job}));
        drawDiff(block, draft, sid, storage);
      } finally {
        cancel.remove();
      }
    }, true));
  }
  actions(block, button("查看路径历史", async () => {
    const data = await api("plans/history", {session_id: sid});
    const list = node("ul", "", "plain-list");
    const version = data.versions.find(item => item.status === "active")?.version;
    for (const record of data.versions) {
      const item = node("li", "版本 " + record.version + (record.status === "active" ? " · 当前" : ""));
      if (record.change?.instruction) item.append(node("p", record.change.instruction));
      if (version) item.append(button(record.version === version ? "查看当前版本" : "与当前版本比较", async () => {
        const difference = await api("plans/compare", {session_id: sid, older: record.version, newer: version});
        const details = versionComparison(difference);
        const previous = item.querySelector("section");
        if (previous) previous.replaceWith(details);
        else item.append(details);
      }));
      if (record.status === "archived") item.append(button("预览恢复", async () => {
        const draft = await api("plans/restore_preview", {session_id: sid, version: record.version});
        sessionStorage.setItem(storage, JSON.stringify({draft}));
        drawDiff(block, draft, sid, storage);
      }));
      list.append(item);
    }
    block.append(list);
  }));
  if (pending?.draft?.expires > Date.now() / 1000) drawDiff(block, pending.draft, sid, storage);
  else if (pending?.job && !pending.draft) {
    actions(block, button("继续上次调节", async () => {
      const draft = await api("plans/replan", pending.job);
      sessionStorage.setItem(storage, JSON.stringify({...pending, draft}));
      await openCourse(sid);
    }), button("放弃调节", async () => {
      sessionStorage.removeItem(storage);
      await openCourse(sid);
    }));
  }
  return block;
}

function researchResults(record) {
  const block = node("div");
  if (record.historical) block.append(node("p", "此调研来自旧路径，请按当前章节核对。", "line-note"));
  if (record.limitation) block.append(node("p", record.limitation, "line-note"));
  const names = {content: "知识内容", method: "学习方法", assessment: "评价方法"};
  const statuses = {direct_read: "已读取并定位", metadata_only: "仅索引", abstract_read: "已读摘要", unavailable: "读取失败"};
  for (const [track, entry] of Object.entries(record.tracks)) {
    const group = section(names[track]);
    group.append(node("p", entry.question, "line-note"));
    for (const source of entry.sources) {
      const row = node("p");
      const link = node("a", source.title);
      const url = new URL(source.url);
      if (url.protocol === "https:") {
        link.href = url.href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        row.append(link, document.createTextNode(" · " + statuses[source.status] + (source.id ? " · " + source.id : "")));
      }
      group.append(row);
    }
    if (!entry.sources.length) group.append(node("p", "暂无外部来源", "line-note"));
    block.append(group);
  }
  if (record.state === "conflict_review") block.append(node("p", "原文出现冲突，暂不采用单一结论。"));
  for (const finding of record.comparison || []) {
    block.append(node("p", finding.claim + " · " + finding.limits + " · " + finding.source_ids.join("、")));
  }
  return block;
}

function outputsReader(input) {
  return () => ({outputs: JSON.parse(input.value)});
}

function proofForm() {
  const form = node("div");
  const fields = {};
  for (const [key, title] of [["odd_limit", "奇数子列极限"], ["even_limit", "偶数子列极限"]]) {
    const label = node("label", title);
    const input = node("input");
    input.type = "number";
    label.append(input);
    form.append(label);
    fields[key] = input;
  }
  const premise = node("label", "数列被 1 界定");
  const bounded = node("input");
  bounded.type = "checkbox";
  premise.prepend(bounded);
  form.append(premise);
  const conclusion = node("select");
  for (const [value, text] of [["", "选择论证"], ["subsequence", "收敛数列的所有子列同极限，此处发散"],
    ["finite", "检查几个候选值就可证明发散"], ["converges", "有界数列都收敛"]]) {
    const option = node("option", text);
    option.value = value;
    conclusion.append(option);
  }
  const label = node("label", "子列判据与结论");
  label.append(conclusion);
  form.append(label);
  return {form, read: () => Object.fromEntries([
    ...Object.entries(fields).filter(([, item]) => item.value).map(([key, item]) => [key, Number(item.value)]),
    ["bounded_by_one", bounded.checked],
    ["rule", conclusion.value === "subsequence" ? "same_limit_for_all_subsequences_if_convergent" : "other"],
    ["conclusion", conclusion.value === "converges" ? "converges" : "diverges"]
  ])};
}

function domainLab(kind, sid) {
  const block = section(kind === "mathematics" ? "检验交替数列的证明" : "测试 Python 筛选结果");
  let read, example;
  if (kind === "mathematics") {
    example = proofForm();
    block.append(node("p", "对 aₙ = (−1)ⁿ，写出两条子列的极限，再选择能覆盖一般情形的结论。"), example.form);
    read = example.read;
  } else {
    block.append(node("p", "用自己的程序保留 ≥60 的成绩，顺序不变。依次使用 [58,72,45,90,60]、[]、[59,60,61]、[60,60]。"));
    const input = node("textarea");
    input.rows = 3;
    const label = node("label", "把四组输出作为一个 JSON 数组提交");
    label.append(input);
    block.append(label);
    read = outputsReader(input);
  }
  const feedback = node("p", "", "line-note");
  actions(block, button("独立核对", async () => {
    const checked = await api("domain/lab", {session_id: sid,
      case: kind === "mathematics" ? "alternating" : "passing_scores", answer: read()});
    feedback.textContent = (checked.status === "pass" ? "通过。" : "仍需修改。") + checked.detail;
  }));
  block.append(feedback);
  return block;
}

function methodSteps(values, sid) {
  const block = section("方法任务");
  if (values.guidance) block.append(node("p", values.guidance.task), node("p",
    "验收依据 · " + values.guidance.criterion, "line-note"));
  const list = node("ol");
  for (const item of values.steps) {
    const done = item.assurance === "recorded" ? " · 已记录" : item.assurance ? " · 已独立核对" : "";
    list.append(node("li", item.label + done));
  }
  block.append(list);
  const next = values.next_step;
  if (values.review?.feedback) block.append(node("p", values.review.feedback, "line-note"));
  if (!next) {
    if (values.status === "needs_review") {
      actions(block, button("提交专业复核", async () => {
        const verified = await api("domain/review", {session_id: sid, node_code: values.node_code});
        if (verified.execution_passed) await openCourse(sid);
        else block.replaceWith(methodSteps(verified, sid));
      }, true));
    } else if (values.execution_passed) {
      block.append(node("p", values.verified ? "证据核对通过。" : "观察记录已完成。"));
    }
    return block;
  }
  block.append(node("h4", next.label));
  let read;
  if (next.case === "alternating") {
    const proof = proofForm();
    block.append(node("p", "对 aₙ=(−1)ⁿ 检查奇偶子列和一般论证。"), proof.form);
    read = proof.read;
  } else if (next.case === "passing_scores") {
    const label = node("label", "四组输出：对应 [58,72,45,90,60]、[]、[59,60,61]、[60,60]");
    const input = node("textarea");
    label.append(input);
    block.append(label);
    read = outputsReader(input);
  } else {
    const fields = next.fields.map(field => {
      const label = node("label", field.label);
      const input = node(field.id === "minutes" ? "input" : "textarea");
      if (field.id === "minutes") input.type = "number";
      label.append(input);
      block.append(label);
      return [field.id, input];
    });
    read = () => Object.fromEntries(fields.map(([id, input]) => [id, id === "minutes" ? Number(input.value) : input.value.trim()]));
  }
  const feedback = node("p", "", "line-note");
  actions(block, button("提交此步骤", async () => {
    const updated = await api("domain/step", {session_id: sid, node_code: values.node_code,
      path_id: values.path_id, revision_id: values.revision_id, step: next.id, evidence: read()});
    if (updated.feedback) feedback.textContent = updated.feedback.detail;
    else if (updated.required && updated.execution_passed) await openCourse(sid);
    else block.replaceWith(methodSteps(updated, sid));
  }));
  block.append(feedback);
  return block;
}

function domainWorkbench(info, current, sid) {
  const block = section("领域学习");
  const strategy = info.nodes[current];
  if (strategy) {
    block.append(node("h4", strategy.label));
    const list = node("ol");
    for (const step of strategy.steps) list.append(node("li", step));
    block.append(list, node("p", "所需证据 · " + strategy.evidence),
      node("p", "完成条件 · " + strategy.exit_criterion, "line-note"));
    const methods = node("select");
    for (const [key, name] of Object.entries(info.methods)) {
      const option = node("option", name);
      option.value = key;
      option.selected = key === strategy.method;
      methods.append(option);
    }
    const label = node("label", "调整当前节点的方法");
    label.append(methods);
    block.append(label);
    actions(block, button("开始或继续方法任务", async () => {
      const chain = await api("domain/execution", {session_id: sid, node_code: current});
      path.replaceChildren(methodSteps(chain, sid));
    }, true), button("应用学习方法", async () => {
      const changed = await api("domain/method", {session_id: sid, node_code: current, method: methods.value});
      await openCourse(sid);
      if (changed.archived_tasks) status.textContent = "旧待办已归档，下次练习按新方法生成。";
    }));
    const path = node("div");
    block.append(path);
    actions(block, button("按当前方法生成讲解", async () => {
      const lesson = await api("domain/lesson", {session_id: sid, node_code: current});
      const guidance = section("当前方法讲解");
      guidance.append(node("p", lesson.explanation), node("p", lesson.example.prompt),
        node("p", lesson.example.walkthrough));
      path.replaceChildren(guidance);
    }));
    const caseId = strategy.method === "proof" ? "alternating" : strategy.method === "code" ? "passing_scores" : null;
    if (caseId) actions(block, button("绑定匹配的独立案例", async () => {
      await api("domain/method", {session_id: sid, node_code: current, method: strategy.method, case_id: caseId});
      await openCourse(sid);
    }));
    const profile = node("details");
    profile.append(node("summary", "节点领域与资料"));
    const subjects = node("input");
    subjects.value = strategy.subjects?.join("、") || "";
    const heading = node("label", "节点子领域");
    heading.append(subjects);
    const levels = node("select");
    for (const [key, name] of Object.entries({unknown:"待确认", beginner:"初学", intermediate:"进阶", expert:"熟练"})) {
      const option = node("option", name);
      option.value = key;
      option.selected = strategy.level === key;
      levels.append(option);
    }
    const labelLevel = node("label", "该节点已有基础");
    labelLevel.append(levels);
    profile.append(heading, labelLevel);
    const sourceSet = node("fieldset");
    sourceSet.append(node("legend", "关联资料"));
    for (const source of info.source_basis?.sources || []) {
      if (!source.id) continue;
      const label = node("label", source.title + " · " + source.id);
      const checkbox = node("input");
      checkbox.type = "checkbox";
      checkbox.value = source.id;
      checkbox.checked = strategy.source_ids?.includes(source.id) || false;
      label.prepend(checkbox);
      sourceSet.append(label);
    }
    if (sourceSet.childElementCount > 1) profile.append(sourceSet);
    actions(profile, button("保存节点档案", async () => {
      await api("domain/confirm", {session_id: sid, node_code: current, level: levels.value,
        subjects: subjects.value.split(/[、,]/).map(item => item.trim().slice(0,80)).filter(Boolean).slice(0,6),
        source_ids: Array.from(sourceSet.querySelectorAll("input:checked"), item => item.value).slice(0,8)});
      await openCourse(sid);
    }));
    block.append(profile);
  }
  if (info.profile.safety) block.append(node("p", info.profile.safety, "line-note"));
  if (["mathematics", "programming"].includes(info.profile.domain)) {
    const lab = node("details");
    lab.append(node("summary", "独立核对示例"), domainLab(info.profile.domain, sid));
    block.append(lab);
  }
  block.append(researchForm(info.profile, info.research, sid));
  return block;
}

function researchForm(profile, saved, sid, before = async () => {}) {
  const research = node("details");
  research.append(node("summary", "资料与调研"));
  const query = node("input");
  query.maxLength = 120;
  const label = node("label", "可公开检索的主题");
  label.append(query);
  const depth = node("select");
  for (const value of ["R0", "R1", "R2", "R3"]) {
    const option = node("option", value);
    option.value = value;
    option.selected = value === "R" + profile.research_depth;
    depth.append(option);
  }
  const depthLabel = node("label", "调研深度");
  depthLabel.append(depth);
  const results = node("div");
  if (saved) results.append(researchResults(saved));
  research.append(label, depthLabel);
  actions(research, button("调研", async () => {
    if (query.value.trim().length < 2) throw new Error("请填写可发送至公开索引的主题");
    await before();
    const record = await api("domain/research", {session_id: sid, topic: query.value.trim(), depth: depth.value});
    results.replaceChildren(researchResults(record));
  }));
  research.append(results);
  return research;
}

async function openCourse(sid, focusReview) {
  state.session = sid;
  if (state.sessionKey) sessionStorage.setItem(state.sessionKey, sid);
  const data = await api("learning/state", {session_id: sid});
  show(data.session?.title || "学习路径");
  if (!data.path) {
    const raw = data.session?.raw_goal || "";
    actions(result, button("生成路径", async () => {
      if (data.session.stage === "A") await api("goals/confirm", {session_id: sid, terminal: raw});
      await draftCourse(sid);
    }, true));
    return;
  }
  const exam = await api("exam/state", {session_id: sid});
  if (exam.paper?.status === "active" || exam.paper?.status === "prepared") return examDesk(exam.paper.session_id, exam.paper.node_code, exam);
  const course = data.path.spec;
  if (focusReview && data.practice?.review_nodes?.includes(focusReview)) {
    const pending = (data.pending_judgments || []).filter(record => record.node_code === focusReview);
    if (pending.length) {
      pending.forEach(record => result.append(pendingBlock(record, sid)));
      actions(result, button("查看完整课程", () => openCourse(sid)));
      return;
    }
    const tasks = await api("learning/review_tasks", {session_id: sid, node_code: focusReview});
    const task = tasks.tasks[0];
    if (task) {
      result.append(taskBlock(task, sid));
      actions(result, button("查看完整课程", () => openCourse(sid)));
      return;
    }
    actions(result, button("生成此节点的复测", async () => {
      await api("learning/next_exercise", {session_id: sid, node_code: focusReview, review: true});
      await openCourse(sid, focusReview);
    }, true), button("查看完整课程", () => openCourse(sid)));
    return;
  }
  const domain = await api("domain/strategy", {session_id: sid});
  const current = course.bands.find(band => band.code === data.practice?.band_code)?.nodes
    .find(code => data.practice?.ready_nodes?.includes(code)) ||
    course.bands.find(band => band.code === data.practice?.band_code)?.nodes[0] ||
    Object.keys(data.mastery_gaps || {})[0];
  result.append(node("p", course.goal.terminal));
  const list = node("ol", "", "path-bands");
  for (const band of course.bands) {
    const label = band.code === data.practice?.band_code ? "当前 · " : "";
    list.append(node("li", label + band.name));
  }
  result.append(list);
  if (current) {
    actions(result, button("独立专项测评", () => examDesk(sid, current, exam)),
      button("视频与主动回忆", () => mediaDesk(sid, current)));
    const unit = course.nodes.find(item => item.code === current);
    actions(result, button("开始或继续节点训练", () => nodeActivity(sid, current)),
      button("专项复习", () => openLessonQuiz(sid, current, unit?.name || "")));
  }
  actions(result, button("跨课程诊断", () => diagnosticDesk(sid,
    data.practice?.ready_nodes?.includes(current) ? current : undefined)));
  for (const [code, evidence] of Object.entries(data.professional_retests || {})) {
    const unit = course.nodes.find(item => item.code === code);
    if (data.practice?.review_nodes?.includes(code)) {
      actions(result, button("复测 " + (unit?.name || code), () => openCourse(sid, code)));
    } else if (new Date(evidence.retest_at) > new Date()) {
      result.append(node("p", (unit?.name || code) + "的专业复测从 " + new Date(evidence.retest_at).toLocaleString() + " 开始", "line-note"));
    }
  }
  for (const pending of data.pending_judgments || []) result.append(pendingBlock(pending, sid));
  const gaps = data.mastery_gaps || {};
  const needsMastery = Object.keys(gaps).length > 0;
  const hasDueReviews = Boolean(data.practice?.review_nodes?.length);
  if ((data.practice ? data.practice.complete : data.stage === "G" || data.session?.stage === "G") && !needsMastery && !hasDueReviews) {
    actions(result, button("查看结课", async () => {
      await api("learning/week", {session_id: sid});
      await api("learning/gate", {session_id: sid});
      const summary = await api("learning/graduate", {session_id: sid});
      status.textContent = summary.graduation_validity?.status === "valid" ? "课程已确认结课。" : "请先完成复核。";
    }, true));
  } else if (data.practice?.checkpoint_ready) {
    const gate = await api("learning/gate", {session_id: sid});
    if (gate.band && gate.checkpoint) result.append(checkpointBlock(gate, sid));
  } else {
    const today = await api("learning/day", {session_id: sid});
    for (const lesson of today.lessons) {
      const name = course.nodes.find(item => item.code === lesson.node_code)?.name;
      const original = lessonBlock({...lesson, name}, sid);
      if (data.practice?.method_nodes?.[lesson.node_code]) {
        const background = node("details");
        background.append(node("summary", "查看原讲解"), original);
        result.append(background);
      } else {
        result.append(original);
      }
    }
    for (const task of today.tasks) {
      if (!data.practice?.method_nodes?.[task.node_code]) result.append(taskBlock(task, sid));
    }
    const mastery = data.practice?.mastery_practice || {};
    if (needsMastery) {
      const block = section("结课前专项复习");
      const labels = {transfer: "迁移练习", delayed: "延迟复测", independent: "独立练习"};
      for (const [code, item] of Object.entries(mastery)) {
        const name = course.nodes.find(entry => entry.code === code)?.name || code;
        block.append(node("p", name + " · " + (labels[item.purpose] || "补练") +
          (item.available ? " · 现在可练" : " · " + item.available_at.replace("T", " ") + " 后可练")));
      }
      result.append(block);
    }
    const target = today.next_task;
    const reviewNode = data.practice?.review_nodes?.[0];
    const review = target ? target.kind === "review" : Boolean(reviewNode);
    const code = target?.node_code || reviewNode || data.practice?.ready_nodes?.[0];
    if (!today.tasks.length && !today.lessons.length && code && !data.practice?.method_nodes?.[code]) {
      actions(result, button(review ? "生成复习题" : "生成下一道练习", async () => {
        await api("learning/next_exercise", {session_id: sid, node_code: code, review: Boolean(review)});
        await openCourse(sid);
      }, true));
    }
  }
  if (current && data.practice?.ready_nodes?.includes(current) && data.practice?.method_nodes?.[current]) {
    const chain = await api("domain/execution", {session_id: sid, node_code: current});
    result.append(methodSteps(chain, sid));
  }
  result.append(domainWorkbench(domain, current, sid));
  const storage = await workspaceKey("replan:" + sid);
  result.append(adjustment(course.bands, sid, JSON.parse(sessionStorage.getItem(storage) || "null"), storage));
}

const modes = {
  auto: ["自动", "输入一个问题、学习目标或想记住的内容", "识别学习方式",
    "根据输入选择了解、探索、学会或记住。意图不明确时由你决定。"],
  answer: ["了解", "例如，通货膨胀和价格上涨有什么区别？", "获取答案",
    "直接回答一个具体问题，给出简短解释。"],
  explore: ["探索", "例如，深入探索城市交通拥堵的原因", "查看探索方向",
    "先梳理主题和关联，再沿原理、应用或其他方向追问。"],
  learn: ["学会", "例如，我想学会用电子表格记录月度开支", "设置学习目标",
    "从已有基础出发，生成分阶段路径，安排练习和验收。"],
  memory: ["记住", "例如，数据库是什么？", "生成选择题",
    "根据问题生成选择题，答后查看解析。"]
};
document.querySelectorAll("[data-mode]").forEach(control => control.addEventListener("click", () => {
  state.mode = control.dataset.mode;
  document.querySelectorAll("[data-mode]").forEach(item => item.setAttribute("aria-pressed", String(item === control)));
  const [, placeholder, action, help] = modes[state.mode];
  $("#question").dataset.studyPlaceholder = placeholder;
  $("#question").placeholder = translate(placeholder);
  labelText($("#go"), action);
  labelText($("#mode-help"), help);
  $("#route-note").textContent = "";
}));

async function runEntry(mode, content) {
  $("#route-note").textContent = "本次方式 · " + modes[mode][0];
  const materials = currentMaterials();
  if (mode === "learn") {
    await newCourse(content);
  } else if (mode === "memory") {
    const data = await api("knowledge/answer", {question: content, mode: "answer", bilingual: true,
      ...(materials.length ? {materials} : {})});
    drawInquiry(content, data.answer, data.knowledge_id, [], {mode: "answer"});
    await recent();
    await openQuiz(data.knowledge_id, inquiryTitle(content));
  } else {
    await answer(content, {mode, ...(materials.length ? {materials} : {})});
  }
  focusLearningResult();
}

$("#entry").addEventListener("submit", event => {
  event.preventDefault();
  const content = $("#question").value.trim();
  if (!content) return;
  perform(async () => {
    const mode = state.mode === "auto" ? (await api("knowledge/intent", {question: content})).mode : state.mode;
    if (mode === "ambiguous") {
      let suggestion = "answer";
      try {
        suggestion = (await api("knowledge/interpret", {question: content})).mode;
      } catch (error) {
        if (error.name === "AbortError") throw error;
      }
      show("选择这次学习方式");
      result.append(node("p", "建议方式 · " + modes[suggestion][0]));
      actions(result, ...["answer", "explore", "learn", "memory"].map(option =>
        button(modes[option][0] + " · " + modes[option][2], () => runEntry(option, content), option === suggestion)));
      focusLearningResult();
      return;
    }
    await runEntry(mode, content);
  }, $("#go"));
});
$("#connect").addEventListener("click", () => $("#access-dialog").showModal());
$("#cancel-access").addEventListener("click", () => $("#access-dialog").close());
function resetWorkspace(token) {
  state.workspace.abort();
  state.workspace = new AbortController();
  state.token = token;
  state.session = null;
  state.sessionKey = null;
  if (token && !token.startsWith("basic:")) sessionStorage.setItem("study-access", token);
  else sessionStorage.removeItem("study-access");
  sessionStorage.removeItem("study-session");
  result.replaceChildren();
  studyPage("home");
  for (const id of ["#recent", "#memory-list", "#usage-info", "#status"]) $(id).replaceChildren();
  for (const id of ["#question", "#materials"]) $(id).value = "";
  $("#route-note").textContent = "";
  clearIntake();
  for (const id of ["#go", "#refresh", "#cards", "#usage"]) $(id).disabled = false;
}

$("#access-form").addEventListener("submit", event => {
  event.preventDefault();
  resetWorkspace($("#token").value.trim());
  $("#token").value = "";
  $("#access-dialog").close();
  perform(restoreWorkspace);
});
$("#home").addEventListener("click", () => studyPage("home"));
$("#history-page").addEventListener("click", () => perform(async () => { await recent(); studyPage("history"); }));
$("#refresh").addEventListener("click", () => perform(recent, $("#refresh")));
$("#cards").addEventListener("click", () => perform(memories, $("#cards")));
$("#usage").addEventListener("click", () => perform(async () => {
  const info = await api("model/status");
  $("#usage-info").textContent = info.requests + " / " + info.call_limit + " 次请求 · " +
    info.metered_tokens + " / " + info.token_limit + " 令牌" +
    (info.estimated_cost_usd == null ? "" : " · 估算 $" + info.estimated_cost_usd.toFixed(4)) +
    (info.past_deadline ? " · 有已超时的连接仍在结束中" : "");
}, $("#usage")));
async function restoreWorkspace() {
  state.sessionKey = await workspaceKey("session");
  const assessment = await api("exam/state", {});
  if (["prepared", "active"].includes(assessment.paper?.status)) {
    state.session = assessment.paper.session_id;
    sessionStorage.setItem(state.sessionKey, state.session);
    return examDesk(state.session, assessment.paper.node_code, assessment);
  }
  await restoreMaterials();
  await recent();
  const storage = await workspaceKey("course");
  const job = JSON.parse(sessionStorage.getItem(storage) || "null");
  if (job) return showPendingJob(job, storage);
  const sid = sessionStorage.getItem(state.sessionKey);
  if (sid) await openCourse(sid);
}
async function connectOnLoad() {
  const response = await fetch("/v1/auth/workspace", {headers: {"X-Study-Bootstrap": "1"}});
  if (response.status === 200) {
    const {workspace} = await response.json();
    resetWorkspace("basic:" + workspace);
    $("#connect").hidden = true;
  } else if (response.status !== 204) {
    resetWorkspace("");
    throw new Error("工作区连接失败，请刷新后重试");
  }
  if (state.token) await perform(restoreWorkspace);
}
setupStudyUI();
connectOnLoad().catch(error => { status.textContent = error.message; });

function theme(value) {
  document.documentElement.dataset.theme = value;
  labelText($("#theme"), value === "dark" ? "浅色" : "深色");
}
theme(localStorage.getItem("study-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("#theme").addEventListener("click", () => {
  const mode = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("study-theme", mode);
  theme(mode);
});
