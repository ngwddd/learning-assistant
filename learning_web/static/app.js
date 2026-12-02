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

function learningPoints(title, terms, reminder) {
  const rail = $("#learning-points");
  rail.replaceChildren(node("h2", "知识点"), node("strong", title));
  if (terms.length) {
    const list = node("ul");
    for (const term of terms) list.append(node("li", term));
    rail.append(list);
  }
  if (reminder) rail.append(node("h3", "学习提醒"), inquiryText(reminder, "line-note"));
  rail.hidden = false;
}

function show(title) {
  studyPage("lesson");
  result.hidden = false;
  delete result.dataset.flow;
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
  if (control) { control.disabled = true; control.setAttribute("aria-busy", "true"); }
  labelText(status, "处理中…");
  try {
    await action();
    if (workspace === state.workspace && status.dataset.studyLabel === "处理中…") labelText(status, "");
  } catch (error) {
    if (workspace === state.workspace) labelText(status, error.name === "AbortError" ? "已取消等待。" : error.message);
  } finally {
    if (control && workspace === state.workspace) { control.disabled = false; control.removeAttribute("aria-busy"); }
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

async function answer(question, context = {}) {
  if (!question) throw new Error("请输入想了解的问题");
  const data = await api("knowledge/answer", {question, ...context, bilingual: true});
  await recent();
  drawInquiry(question, data.answer, data.knowledge_id, data.followups, context);
}

function drawInquiry(question, response, knowledgeId, followups = [], context = {}) {
  show(inquiryTitle(question));
  if (context.mode) result.append(node("p", context.mode === "explore" ? "探索 · 主题导览" : "了解 · 单题解答", "line-note"));
  const answerBlock = inquiryLanguages(response);
  const headings = [...(answerBlock.querySelector("[data-content-language]:not([hidden])") || answerBlock).querySelectorAll("h3,strong")].slice(0,4).map(el => el.textContent);
  learningPoints(inquiryTitle(question), headings, "");
  result.append(answerBlock, node("p", "模型回答 · 来源未核验", "line-note"));
  const isExplore = context.mode === "explore";
  const notes = node("details", "", "secondary-tools");
  notes.append(node("summary", "继续追问"));
  const next = {parent_id: knowledgeId, mode: isExplore ? "explore" : "answer",
    ...(context.materials && {materials: context.materials})};
  const follow = input("你在哪一步卡住了？", notes, field => {field.rows = 2;}, "textarea");
  actions(notes, button("提交追问", () => answer(follow.value.trim(), next), true));
  if (isExplore) {
    for (const item of followups) actions(notes, button(item, () => answer(item, next)));
  }
  actions(result, button("生成学习路径", () => newCourse(question, knowledgeId), true));
  const more = node("details", "", "secondary-tools");
  more.append(node("summary", "复习与资料"));
  actions(more, button("专项复习", () => openQuiz(knowledgeId, inquiryTitle(question))),
    button("相关视频", () => relatedVideos(inquiryTitle(question), () => openInquiry(knowledgeId))));
  if (!response.includes("<<EN>>")) actions(more, button("翻译已保存的讲解", async () => {
    const localized = await api("network/translate", {id: knowledgeId});
    drawInquiry(question, localized.answer, knowledgeId, followups, context);
  }));
  result.append(notes, more);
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

const modes = {
  auto: ["自动", "例如，我想从零学会数据库", "开始"],
  answer: ["了解", "例如，数据库和电子表格有什么区别？", "解释这个问题"],
  explore: ["探索", "例如，深入探索城市交通拥堵的原因", "展开探索"],
  learn: ["学会", "例如，我想学会用电子表格记录开支", "生成学习路径"],
  memory: ["记住", "例如，我想记住数据库的基础概念", "开始复习"]
};
document.querySelectorAll("[data-mode]").forEach(control => control.addEventListener("click", () => {
  state.mode = control.dataset.mode;
  document.querySelectorAll("[data-mode]").forEach(item => item.setAttribute("aria-pressed", String(item === control)));
  const [label, placeholder, action] = modes[state.mode];
  $("#question").dataset.studyPlaceholder = placeholder;
  $("#question").placeholder = translate(placeholder);
  labelText($("#go"), action);
  labelText($("#selected-mode"), label);
  $("#mode-choice").open = false;
}));

async function runEntry(mode, content) {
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
  $("#learning-points").replaceChildren();
  studyPage("home");
  for (const id of ["#recent", "#usage-info", "#status"]) $(id).replaceChildren();
  for (const id of ["#question", "#materials"]) $(id).value = "";
  clearIntake();
  for (const id of ["#go", "#refresh", "#usage"]) { $(id).disabled = false; $(id).removeAttribute("aria-busy"); }
}

$("#access-form").addEventListener("submit", event => {
  event.preventDefault();
  resetWorkspace($("#token").value.trim());
  $("#token").value = "";
  $("#access-dialog").close();
  perform(restoreWorkspace);
});
$("#home").addEventListener("click", () => {
  $("#settings-menu").open = false;
  studyPage("home");
});
$("#history-page").addEventListener("click", () => perform(async () => { await recent(); studyPage("history"); }));
$("#refresh").addEventListener("click", () => perform(recent, $("#refresh")));
$("#usage").addEventListener("click", () => perform(async () => {
  const info = await api("model/status");
  $("#usage-info").textContent = info.requests + " / " + (info.call_limit ?? translate("不限")) + " 次请求 · " +
    info.metered_tokens + " / " + (info.token_limit ?? translate("不限")) + " 令牌" +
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
