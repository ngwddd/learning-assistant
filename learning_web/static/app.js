"use strict";

const $ = selector => document.querySelector(selector);
const accountMode = window.location.pathname === "/app";
const state = {mode: "auto", session: null, token: accountMode ? "" : tabStorage.getItem("study-access") || "", account: null,
  workspace: new AbortController(), view: new AbortController(), sessionKey: null};
const sensitiveDraftAllowed = () => !accountMode ||
  state.draftPolicyKnown !== false && state.profile?.draft_policy === "same_tab_explicit";
const draftCache = createDraftCache(tabStorage, sensitiveDraftAllowed, {
  legacyHome: !accountMode,
  confirmPersistence: accountMode ? refreshDraftPolicy : undefined,
  pausePersistence: () => accountMode && Boolean(state.account) && state.draftPolicyKnown === false
});
let draftPolicyRequest;
function refreshDraftPolicy() {
  const workspace = state.workspace;
  if (!state.account) return Promise.resolve(false);
  if (draftPolicyRequest?.workspace === workspace) return draftPolicyRequest.promise;
  const request = {workspace};
  request.promise = identityRequest("privacy/settings").then(profile => {
    if (workspace !== state.workspace) return false;
    const previous = state.profile;
    state.draftPolicyKnown = true;
    if (!previous || profile.revision >= previous.revision) state.profile = profile;
    enforceDraftPolicy();
    return sensitiveDraftAllowed();
  }).catch(() => {
    if (workspace === state.workspace) {
      state.draftPolicyKnown = false;
      enforceDraftPolicy();
    }
    return false;
  }).finally(() => { if (draftPolicyRequest === request) draftPolicyRequest = undefined; });
  draftPolicyRequest = request;
  return request.promise;
}
function sweepReadyDrafts() {
  if (!accountMode || state.profile) draftCache.sweep();
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) sweepReadyDrafts(); });
window.addEventListener("pageshow", sweepReadyDrafts);
setInterval(sweepReadyDrafts, 60_000);
const courseMaterials = new Map();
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

function resetView() {
  state.view.abort();
  state.view = new AbortController();
}

async function api(path, data = {}, signal, logicalId) {
  if (!state.token) {
    if (accountMode) throw new DOMException("Sign-in required", "AbortError");
    $("#access-dialog").showModal();
    throw new Error("请先连接工作区");
  }
  const {token, workspace, view} = state;
  const authorization = accountMode ? {"X-CSRF-Token": state.account.csrf_token} : token.startsWith("basic:")
    ? {"X-Study-Workspace": token.slice(6)}
    : {"Authorization": "Bearer " + token};
  const handle = await requestKey(path, data, token, logicalId);
  workspace.signal.throwIfAborted();
  view.signal.throwIfAborted();
  const request = new AbortController();
  const abort = () => request.abort();
  workspace.signal.addEventListener("abort", abort, {once: true});
  view.signal.addEventListener("abort", abort, {once: true});
  signal?.addEventListener("abort", abort, {once: true});
  if (signal?.aborted) abort();
  let response, payload;
  try {
    response = await fetch("/v1/" + path, {
      method: "POST", body: JSON.stringify(data), signal: request.signal,
      headers: {"Content-Type": "application/json", ...authorization,
        ...(handle.key ? {"Idempotency-Key": handle.key} : {})}
    });
    payload = await response.json().catch(error => {
      if (!response.ok) return {};
      throw error;
    });
    request.signal.throwIfAborted();
  } catch (error) {
    if (!request.signal.aborted && error instanceof TypeError) {
      throw new Error(translate("连接中断。请稍后重试同一操作。"));
    }
    throw error;
  } finally {
    workspace.signal.removeEventListener("abort", abort);
    view.signal.removeEventListener("abort", abort);
    signal?.removeEventListener("abort", abort);
  }
  if (response.status === 401) {
    if (accountMode) {
      leaveAccount(true);
      throw new DOMException("Session expired", "AbortError");
    }
    if (state.token !== token) throw new Error("工作区已切换，请重新操作");
    if (token.startsWith("basic:")) throw new Error("请重新打开网站并登录工作区");
    resetWorkspace("");
    $("#access-dialog").showModal();
    throw new Error("工作区令牌不可用");
  }
  if (accountMode && payload.code === "E_PASSWORD_CHANGE_REQUIRED") {
    leaveAccount(false);
    throw new DOMException("Password change required", "AbortError");
  }
  if (response.ok || !uncertainResponse(response.status, payload.code)) handle.completed();
  if (!response.ok) {
    const wait = Number(response.headers.get("Retry-After") || 0);
    if (wait > 0 && [429, 503].includes(response.status)) {
      const error = new Error(translate("服务繁忙，请稍后重试同一操作。") + " · " + wait + " s");
      error.retry = wait;
      error.code = payload.code;
      throw error;
    }
    const message = payload.message || payload.code || "请求失败";
    if (payload.code === "E_MODEL_BUSY") throw new Error(message + "。稍后点击相同操作会继续原请求。");
    const error = new Error(message);
    error.code = payload.code;
    throw error;
  }
  return payload;
}

async function perform(action, control) {
  const workspace = state.workspace;
  let backoff = 0;
  if (control) { control.disabled = true; control.setAttribute("aria-busy", "true"); }
  labelText(status, "处理中…");
  try {
    await action();
    if (workspace === state.workspace && status.dataset.studyLabel === "处理中…") labelText(status, "");
  } catch (error) {
    backoff = error.retry || 0;
    if (workspace === state.workspace && error.name !== "AbortError") labelText(status, error.message);
  } finally {
    if (control && workspace === state.workspace) {
      control.removeAttribute("aria-busy");
      if (backoff) setTimeout(() => { control.disabled = false; }, Math.min(300, backoff) * 1000);
      else control.disabled = false;
    }
  }
}

async function recent(before) {
  const data = await api("workspace/recent", before ? {before_id: before} : {});
  setPdfIntake(data.pdf_intake === true);
  const list = $("#recent");
  if (before) list.querySelector("[data-history-next]")?.remove();
  else list.replaceChildren();
  for (const entry of data.history) {
    const row = node("li", "", "history-row");
    const title = entry.title;
    const open = button(title, () => {
      resetView();
      return entry.kind === "course" ? openCourse(entry.id) :
        entry.mode === "memory" ? openQuiz(entry.id, title, undefined, showHistory) : openInquiry(entry.id, title);
    });
    const kind = entry.kind === "course" ? (entry.pending ? "课程草案" : "已开始课程") :
      ({memory: "自测", explore: "探索"}[entry.mode] || "单次回答");
    delete open.dataset.studyLabel;
    open.textContent = title;
    open.append(node("span", " · "), node("span", kind));
    const at = formatAccountTime(entry.created_at);
    const identity = [at === "—" ? "" : at, entry.question_preview !== title ? entry.question_preview : ""].filter(Boolean);
    if (identity.length) {
      const summary = node("span", "", "history-subtitle");
      summary.textContent = identity.join(" · ");
      open.append(summary);
    }
    const removeLabel = entry.kind === "course" && entry.pending ? "删除" : "从记录隐藏";
    const remove = button(removeLabel, async () => {
      if (entry.kind === "course" && entry.pending) {
        await discardCourse({sessionId: entry.id}, await workspaceKey("course"));
        return;
      }
      const prompt = entry.kind === "course" ? "只从学习记录隐藏此项。课程和能力证据仍会保留。继续？" :
        "只从学习记录隐藏此问答。仍可在知识网络查找。继续？";
      if (!confirm(translate(prompt))) return;
      await api("workspace/hide", {id: entry.id, kind: entry.kind});
      if (entry.kind === "course" && tabStorage.getItem(state.sessionKey) === entry.id) {
        tabStorage.removeItem(state.sessionKey);
      }
      const storage = await workspaceKey("course");
      clearCourseJob(storage, entry.id);
      await recent();
    });
    remove.dataset.studyAria = removeLabel;
    remove.dataset.ariaSubject = [title, ...identity, entry.id.slice(0, 8)].join(" · ");
    remove.setAttribute("aria-label", translate(removeLabel) + " " + remove.dataset.ariaSubject);
    row.append(open);
    if (entry.kind === "course" && !entry.pending) {
      row.append(button("查看上次反馈", () => savedFeedback(entry.id, undefined, showHistory)));
    }
    row.append(remove);
    list.append(row);
  }
  if (!before && !data.history.length) list.append(node("li", "还没有学习记录", "line-note"));
  if (data.next) {
    const row = node("li");
    row.dataset.historyNext = "";
    row.append(button("加载更早的记录", () => recent(data.next)));
    list.append(row);
  }
  return data;
}

async function answer(question, context = {}, materials = []) {
  if (!question) throw new Error("请输入想了解的问题");
  const parameters = {...context};
  delete parameters.returnTo;
  delete parameters.decorate;
  const request = {question, ...parameters, bilingual: true, with_practice: context.mode === "answer"};
  const sources = materials.filter(item => item.reference);
  if (sources.length) request.material_refs = sources.map(item => item.reference);
  const excerpts = materials.filter(item => !item.reference);
  if (excerpts.length) request.materials = materialPayload(excerpts);
  const data = await api("knowledge/answer", request);
  drawInquiry(question, data.answer, data.knowledge_id, data.followups, context, data, materials);
  await recent();
}

function drawInquiry(question, response, knowledgeId, followups = [], context = {}, reading = {}, materials = [], followupDraft) {
  const title = reading.title?.trim() || shortInquiryTitle(question);
  show(title);
  rememberActivity({type: "inquiry", id: knowledgeId});
  const original = node("details", "", "secondary-tools");
  original.append(node("summary", "原始提问"), node("p", question));
  result.append(original);
  const answerBlock = inquiryLanguages(response);
  answerBlock.dataset.inquiryOutline = "true";
  result.append(answerBlock, node("p", "模型回答 · 来源未核验", "line-note"));
  for (const source of reading.material_versions || []) {
    result.append(node("p", translate("使用的资料版本") + " · " + (source.title || source.id) +
      " · v" + source.revision, "line-note"));
  }
  renderInquiryPoints(answerBlock);
  let practicePanel;
  if (reading.inquiry_practice?.prompt_zh && reading.inquiry_practice?.prompt_en &&
      reading.inquiry_practice?.solution_zh && reading.inquiry_practice?.solution_en) {
    const practice = practicePanel = inquiryPractice(reading.inquiry_practice, followupDraft?.practice);
    practice.append(node("p", "正式自测会判分并保存结果。", "line-note"));
    actions(practice, button("开始正式自测", () => openQuiz(knowledgeId, title, undefined, undefined,
      {omitExplanation: Boolean(next.omit_parent_answer), materials})));
    result.append(practice);
  }
  const isExplore = context.mode === "explore";
  const notes = node("details", "", "secondary-tools");
  notes.append(node("summary", "继续追问"));
  const next = {parent_id: knowledgeId, mode: isExplore ? "explore" : "answer"};
  const requiresTemporary = reading.requires_temporary_materials ?? reading.used_materials;
  const currentOriginalMaterials = materials.filter(item => !item.reference);
  const viewState = () => ({value: follow.value, open: notes.open, practice: practicePanel?.readDraft()});
  const revisit = () => drawInquiry(question, response, knowledgeId, followups, context,
    {...reading, omit_parent_answer: next.omit_parent_answer}, materials, viewState());
  const omittedSource = reading.used_materials && !materials.length;
  if (omittedSource || reading.omit_parent_answer || reading.archived_parent) next.omit_parent_answer = true;
  const branches = isExplore && followups.length ? section("继续探索") : null;
  const sources = node("div");
  const refreshSources = () => {
    sources.replaceChildren(materialSelection(materials, index => {
      materials = materials.filter((_, i) => i !== index);
      next.omit_parent_answer = true;
      refreshSources();
    }));
    if (branches) branches.hidden = Boolean(next.omit_parent_answer);
    if (next.omit_parent_answer) sources.append(node("p", reading.archived_parent
      ? "此记录已归档。追问只沿用原问题；引用上一条回答前请先恢复知识记录。"
      : "追问将沿用原问题，略去上一条回答。", "line-note"));
    if (materials.length) actions(sources, button("带上资料开始新问题", () => showHome(materials)));
    const pinned = (reading.material_versions || []).filter(source => !materials.some(item =>
      item.reference?.id === source.id && item.reference?.revision === source.revision));
    for (const source of pinned) {
      const choose = button("带此版本追问", async () => {
        const item = await api("library/detail", {id: source.id, revision: source.revision});
        if (item.archived) throw new Error(translate("该资料版本当前不可用于追问。"));
        materials = [...materials, pinnedMaterial(item)];
        const allOriginalPins = reading.material_versions.every(ref => materials.some(entry => sameMaterialRef(entry.reference, ref)));
        const allOriginalTemporary = currentOriginalMaterials.length && currentOriginalMaterials.every(original => materials.includes(original));
        if (!reading.archived_parent && allOriginalPins && (!requiresTemporary || allOriginalTemporary)) {
          delete next.omit_parent_answer;
        }
        refreshSources();
        notes.open = true;
        follow.focus();
      });
      const sourceName = node("span");
      sourceName.textContent = " · " + (source.title || source.id) + " · v" + source.revision;
      choose.append(sourceName);
      actions(sources, choose);
    }
  };
  refreshSources();
  result.append(sources);
  const follow = input("你在哪一步卡住了？", notes, field => {field.rows = 2;}, "textarea");
  const draftKey = state.sessionKey && knowledgeId ? state.sessionKey + ":followup:" + knowledgeId : null;
  const savedFollowup = followupDraft || draftCache.read(draftKey);
  if (savedFollowup) {
    notes.open = Boolean(savedFollowup.open);
    follow.value = savedFollowup.value || "";
  }
  follow.addEventListener("input", () =>
    draftCache.write(draftKey, follow.value.trim() ? {value: follow.value, open: true} : null));
  actions(notes, button("提交追问", async () => {
    const submitted = follow.value;
    if (!submitted.trim()) return follow.focus();
    await answer(submitted.trim(), {...next, returnTo: revisit}, materials);
    if (follow.value === submitted) {
      draftCache.write(draftKey, null);
      follow.value = "";
    }
  }, true));
  if (context.returnTo || context.parent_id) actions(result, button("返回上一级问题",
    context.returnTo || (() => openInquiry(context.parent_id))));
  if (branches) {
    actions(branches, ...followups.slice(0, 3).map(item => button(item, () => answer(item, {...next, returnTo: revisit}, materials))));
    result.append(branches);
  }
  actions(result, button("生成学习路径", () =>
    courseFromInquiry(question, next.omit_parent_answer ? undefined : knowledgeId, materials, revisit), true));
  const more = node("details", "", "secondary-tools");
  more.append(node("summary", "复习与资料"));
  actions(more, button("开始 3 题自测", () => openQuiz(knowledgeId, inquiryTitle(question), undefined, undefined,
    {omitExplanation: Boolean(next.omit_parent_answer), materials})),
    button("相关视频", () => relatedVideos(revisit)));
  if (!reading.used_materials && !response.includes("<<EN>>")) actions(more, button("翻译已保存的讲解", async () => {
    const localized = await api("network/translate", {id: knowledgeId});
    drawInquiry(question, localized.answer, knowledgeId, followups, context,
      {...reading, omit_parent_answer: next.omit_parent_answer}, materials, viewState());
  }));
  result.append(notes, more);
  context.decorate?.();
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

function courseFromInquiry(question, knowledgeId, materials, back) {
  if (Array.from(question).length <= 3000) return newCourse(question, knowledgeId, materials);
  show("缩短课程目标");
  result.append(node("p", "这条提问可以继续阅读，但课程目标最多 3000 字符。请保留要学习的内容，删去不需要的背景。"));
  const goal = input("课程目标", result, field => {
    field.rows = 6;
    field.value = question;
  }, "textarea");
  const count = node("p", "", "line-note");
  count.setAttribute("role", "status");
  result.append(count);
  const generate = button("以修改后的目标生成课程", () => newCourse(goal.value.trim(), knowledgeId, materials), true);
  const update = () => {
    const size = Array.from(goal.value.trim()).length;
    count.textContent = size + " / 3000";
    generate.disabled = size === 0 || size > 3000;
  };
  goal.addEventListener("input", update);
  update();
  actions(result, generate, button("返回原讲解", back));
  focusLearningResult();
}

async function newCourse(goal, knowledgeId, materials = []) {
  if (!state.token) return api("goals/open", {raw_goal: goal});
  const storage = await workspaceKey("course");
  let job = readCourseJob(storage);
  const intentHash = await requestHash({goal, knowledgeId: knowledgeId || null});
  if (job && !job.goal && !job.sessionId && job.intentHash === intentHash) Object.assign(job, {goal, knowledgeId});
  if (job && !job.sessionId && !job.goal && job.intentHash !== intentHash) job = null;
  if (job && (job.goal !== goal || job.knowledgeId !== knowledgeId)) return showPendingJob(job, storage, goal);
  if (!job) {
    const {pending_course: existing} = await api("workspace/recent");
    if (existing) return showPendingJob({goal: existing.title, sessionId: existing.id}, storage, goal);
    job = {id: crypto.randomUUID(), goal, knowledgeId, intentHash, revision: 0};
  }
  if (materials.length) {
    const refs = materials.filter(item => item.reference).map(item => item.reference);
    if (refs.length) {
      if (new Set(refs.map(ref => ref.id)).size !== refs.length) {
        throw new Error(translate("同一份资料只能选择一个版本用于课程。"));
      }
      job.materialRefs = refs;
    }
    const temporary = materials.filter(item => !item.reference);
    if (temporary.length) {
      job.hadTemporary = true;
      courseMaterials.set(job.id, materialPayload(temporary));
    }
  }
  saveCourseJob(storage, job);
  await resumeJob(job, storage);
}

async function resumeJob(job, storage) {
  if (job.sessionId) return openCourse(job.sessionId, undefined, {workflow: {job, storage}});
  const suffix = path => job.id + "-" + path;
  const opened = job.knowledgeId
    ? await api("network/course", {id: job.knowledgeId, goal: job.goal}, undefined, suffix("open"))
    : await api("goals/open", {raw_goal: job.goal, title: inquiryTitle(job.goal)}, undefined, suffix("open"));
  const sid = opened.session_id;
  job.sessionId = sid;
  saveCourseJob(storage, job);
  state.session = sid;
  if (state.sessionKey) tabStorage.setItem(state.sessionKey, sid);
  return openCourse(sid, undefined, {workflow: {job, storage}, generate: true});
}

async function prepareCourse(sid, job, storage) {
  const data = await api("domain/profile", {session_id: sid});
  show("确认学习起点");
  const label = node("label", "已有基础（可选）");
  const baseline = node("textarea");
  baseline.rows = 2;
  baseline.value = job.baseline || "";
  baseline.addEventListener("input", () => { job.baseline = baseline.value; saveCourseJob(storage, job); });
  baseline.placeholder = "例如：懂数列定义，还不能独立证明";
  label.append(baseline);
  const summary = node("p", "建议调研 R" + data.profile.research_depth, "line-note");
  result.append(node("p", job.goal), label, summary);
  courseMaterialNote(job);
  const saved = section("引用学习资料（最多三份）");
  const picked = new Set(job.materialRefs?.map(ref => ref.id) || job.materialIds || []);
  const revisions = new Map((job.materialRefs || []).map(ref => [ref.id, ref.revision]));
  async function showMaterialOptions(beforeId) {
    const page = await api("library/list", beforeId ? {before_id: beforeId} : {});
    if (!page.items.length) return;
    more.replaceChildren();
    for (const item of page.items) {
      const chosenRevision = revisions.get(item.id);
      const box = input(item.title + " · v" + (chosenRevision || item.revision), options, field => {
        field.type = "checkbox"; field.checked = picked.has(item.id);
      });
      if (picked.has(item.id) && !revisions.has(item.id)) revisions.set(item.id, item.revision);
      const previous = revisions.get(item.id);
      if (picked.has(item.id) && previous !== item.revision) {
        const notice = node("div");
        notice.append(node("p", translate("保留原引用") + " · v" + previous + " → v" + item.revision));
        actions(notice, button("查看两个版本", async () => {
          const results = await Promise.all([previous, item.revision].map(revision => api("library/detail", {id: item.id, revision})));
          notice.append(...results.map(version => inquiryText("v" + version.revision + "\n" + version.content)));
        }), button("改用新版", () => {
          revisions.set(item.id, item.revision);
          box.parentElement.firstChild.nodeValue = item.title + " · v" + item.revision;
          notice.remove();
        }));
        options.append(notice);
      }
      box.addEventListener("change", () => {
        if (box.checked) {
          picked.add(item.id);
          revisions.set(item.id, item.revision);
          box.parentElement.firstChild.nodeValue = item.title + " · v" + item.revision;
        } else {
          picked.delete(item.id);
          revisions.delete(item.id);
        }
      });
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
      saveCourseJob(storage, job);
    }
  };
  actions(result, button("生成学习路径", async () => {
    if (picked.size > 3) throw new Error("请选择最多三份资料");
    job.materialIds = [...picked];
    job.materialRefs = job.materialIds.filter(id => revisions.has(id)).map(id => ({id, revision: revisions.get(id)}));
    await confirm();
    if (job.subjects?.length || job.confirmedLevel) {
      await api("domain/confirm", {session_id: sid, subjects: job.subjects || [], level: job.confirmedLevel || "unknown",
        ...(baseline.value.trim() ? {baseline_evidence: baseline.value.trim()} : {})});
    }
    job.started = true;
    saveCourseJob(storage, job);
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
      saveCourseJob(storage, job);
    }));
  }));
  result.append(researchForm(data.profile, data.research, sid, confirm));
}

function saveCourseJob(storage, job) {
  draftCache.write(storage + ":content", job);
  const {id, sessionId, revision, materialRefs, hadTemporary, configure, started, knowledgeId} = job;
  tabStorage.setItem(storage, JSON.stringify({id, intentHash: job.intentHash, sessionId, revision, materialRefs, hadTemporary,
    configure, started, knowledgeId, expires: Date.now() + draftLifetime}));
}

function readCourseJob(storage) {
  const full = draftCache.read(storage + ":content");
  if (full) return full;
  const job = tabStorage.json(storage);
  if (!job) return null;
  if (!job.expires || job.expires <= Date.now() || (!job.sessionId && !job.intentHash)) {
    tabStorage.removeItem(storage);
    return null;
  }
  return job;
}

function courseMaterialNote(job) {
  if (!job?.hadTemporary) return;
  const active = courseMaterials.has(job.id);
  const notice = node("p", active ? "临时资料仅供本次草案生成，刷新后如需使用请重新选择。"
    : "临时资料已清除。重新生成前可从首页重选，或在学习起点选择资料库版本。", "line-note");
  result.append(notice);
  const clear = button("从草案清除临时资料", () => {
    courseMaterials.delete(job.id);
    labelText(notice, "临时资料已从后续生成中清除。");
    clear.closest(".button-row").remove();
  });
  if (active) actions(result, clear);
}

function clearCourseJob(storage, sid) {
  const current = readCourseJob(storage);
  if (current && current.sessionId === sid) {
    courseMaterials.delete(current.id);
    draftCache.write(storage + ":content", null);
    tabStorage.removeItem(storage);
  }
}

async function discardCourse(job, storage, nextGoal) {
  if (!confirm(translate("放弃这份草案？未开始的课程和本次草案设置将从学习记录移除。"))) return;
  if (job.sessionId) {
    await api("workspace/discard_draft", {id: job.sessionId});
    if (state.sessionKey && tabStorage.getItem(state.sessionKey) === job.sessionId) {
      tabStorage.removeItem(state.sessionKey);
    }
  }
  clearCourseJob(storage, job.sessionId);
  if (state.session === job.sessionId) state.session = null;
  studyPage("home");
  if (nextGoal && nextGoal !== job.goal) {
    $("#question").value = nextGoal;
    saveHomeDraft();
    $("#question").focus();
  }
  await recent();
}

function showPendingJob(job, storage, nextGoal) {
  show("继续课程草案");
  result.append(node("p", job.goal));
  actions(result, button("继续草案", () => resumeJob(job, storage), true),
    button("放弃草案", () => discardCourse(job, storage, nextGoal)));
  focusLearningResult();
}

async function draftCourse(sid, workflow = null) {
  const {job, storage} = workflow || {};
  const materials = courseMaterials.get(job?.id) || [];
  for (const ref of job?.materialRefs || []) {
    const current = await api("library/detail", {id: ref.id, revision: ref.revision});
    if (current.archived) {
      throw new Error(translate("资料版本已变化，请调整学习起点并重新选择资料。"));
    }
  }
  const request = {session_id: sid, method_execution: true, ...(materials.length ? {materials} : {}),
    ...(job?.subjects?.length ? {subjects: job.subjects} : {}),
    ...(job?.materialRefs?.length ? {material_refs: job.materialRefs} : {})};
  const id = job ? "draft-" + await requestHash([job.id, job.revision, request]) : undefined;
  let draft;
  try {
    draft = await api("plans/generate", request, undefined, id);
  } catch (error) {
    if (!job || !["E_MODEL_OUTPUT", "E_EXERCISE_ALIGNMENT"].includes(error.code)) throw error;
    show("继续课程草案");
    result.append(node("p", job.goal), node("p", "这次未生成可用的首练。学习目标已保留，可以调整或重试。", "line-note"));
    courseMaterialNote(job);
    actions(result, button("重新生成草案", () => {
      job.revision += 1;
      saveCourseJob(storage, job);
      return draftCourse(sid, workflow);
    }, true), button("调整学习起点", () => prepareCourse(sid, job, storage)),
    button("放弃草案", () => discardCourse(job, storage)));
    focusLearningResult();
    return;
  }
  showCourseDraft(sid, draft, workflow);
}

function showCourseDraft(sid, draft, workflow) {
  const {job, storage} = workflow || {};
  show("课程预览");
  const list = node("ol", "", "path-bands");
  for (const band of draft.outline) list.append(node("li", band.name + " · " + band.skills.join("、")));
  result.append(list);
  if (draft.material_refs?.length) result.append(node("p", translate("本草案引用版本") + " · " +
    draft.material_refs.map(ref => ref.id + " v" + ref.revision).join("、"), "line-note"));
  courseMaterialNote(job);
  if (draft.prior_ability_candidates?.length) {
    const prior = section("可用于诊断的既有能力");
    for (const item of draft.prior_ability_candidates) {
      actions(prior, button(item.ability + " · 查看原课程", () => openCourse(item.course_id)));
    }
    result.append(prior);
  }
  if (draft.exercise_pending) result.append(node("p", "课程结构已保存，首练待核验。可只重试首练。", "line-note"));
  actions(result, draft.exercise_pending ? button("只重试首练", async () => {
    const repaired = await api("plans/generate", {session_id: sid, repair_draft_id: draft.draft_id});
    showCourseDraft(sid, repaired, workflow);
  }, true) : button("开始第一节", async () => {
    await api("plans/publish", {draft_id: draft.draft_id});
    if (storage) clearCourseJob(storage, sid);
    await openCourse(sid);
  }, true), ...(job ? [button("调整学习起点", () => prepareCourse(sid, job, storage))] : []), button("重新生成草案", async () => {
    if (job) {
      job.revision += 1;
      saveCourseJob(storage, job);
    }
    await draftCourse(sid, workflow);
  }));
  if (storage) actions(result, button("放弃草案", () => discardCourse({sessionId: sid}, storage)));
  focusLearningResult();
}

const modes = {
  auto: ["自动", "例如，我想从零学会数据库", "开始"],
  answer: ["了解", "例如，数据库和电子表格有什么区别？", "解释这个问题"],
  explore: ["探索", "例如，深入探索城市交通拥堵的原因", "展开探索"],
  learn: ["学会", "例如，我想学会用电子表格记录开支", "生成学习路径"],
  memory: ["记住", "例如，我想记住数据库的基础概念", "选择题量并开始"]
};
function setEntryMode(mode) {
  state.mode = Object.hasOwn(modes, mode) ? mode : "auto";
  document.querySelectorAll("[data-mode]").forEach(item => item.setAttribute("aria-pressed", String(item.dataset.mode === state.mode)));
  const [label, placeholder, action] = modes[state.mode];
  $("#question").dataset.studyPlaceholder = placeholder;
  $("#question").placeholder = translate(placeholder);
  labelText($("#go"), action);
  labelText($("#selected-mode"), label);
  $("#mode-choice").open = false;
}
document.querySelectorAll("[data-mode]").forEach(control => control.addEventListener("click", () => {
  setEntryMode(control.dataset.mode);
  saveHomeDraft();
}));

function homeDraftKey() { return state.sessionKey && state.sessionKey + ":home"; }

function rememberActivity(activity) {
  if (state.sessionKey) tabStorage.setItem(state.sessionKey + ":activity", JSON.stringify(activity));
}

let homeDraftRevision = 0;
let pendingMaterialRefs = [];
let restoringMaterialRefs = false;

function sameMaterialRef(left, right) {
  return !!left && !!right && left.id === right.id && left.revision === right.revision;
}

function saveHomeDraft() {
  const key = homeDraftKey();
  if (!key) return;
  const revision = ++homeDraftRevision;
  const notice = $("#draft-status");
  notice.hidden = true;
  const question = $("#question").value, materials = $("#materials").value;
  const cacheExcerpt = $("#cache-excerpt").checked && sensitiveDraftAllowed();
  const references = [...stagedMaterials.filter(item => item.reference).map(item => item.reference), ...pendingMaterialRefs];
  const attachmentCount = stagedMaterials.filter(item => !item.reference).length + missingAttachmentCount;
  if (question.trim() || materials.trim() || state.mode !== "auto" || attachmentCount || missingExcerpt || references.length) {
    const attachments = stagedMaterials.filter(item => !item.reference);
    const draft = {question, materials, cacheExcerpt, needsExcerpt: missingExcerpt, attachments,
      attachmentCount, references, mode: state.mode};
    const {attachments: _inMemoryOnly, ...stored} = {...draft, materials: cacheExcerpt ? materials : "",
      needsExcerpt: missingExcerpt || !cacheExcerpt && Boolean(materials.trim())};
    const write = draftCache.write(key, draft, {persistentValue: stored});
    if (write instanceof Promise) {
      notice.hidden = false;
      labelText(notice, "正在确认草稿可在本标签页恢复…");
      void write.then(saved => {
        if (revision !== homeDraftRevision || key !== homeDraftKey()) return;
        labelText(notice, saved ? "可在本标签页恢复草稿。" : "草稿仅保留在当前页面，刷新前请复制需要的内容。");
        if (saved && (stored.needsExcerpt || attachmentCount)) {
          notice.append(" " + translate("未授权缓存的摘录和临时附件需重新选择。"));
        }
      });
    }
  } else draftCache.write(key, null);
}

function readHomeDraft() {
  return draftCache.read(homeDraftKey());
}

async function restoreHomeDraft() {
  const draft = readHomeDraft();
  if (!draft) return false;
  const {question, materials, cacheExcerpt, needsExcerpt, attachmentCount, mode, references = [], attachments = []} = draft;
  $("#cache-excerpt").checked = cacheExcerpt === true && sensitiveDraftAllowed();
  $("#question").value = question || "";
  clearIntake([...(materials ? [{content: materials}] : []), ...attachments]);
  missingAttachmentCount = Math.max(0, (attachmentCount || 0) - attachments.length);
  missingExcerpt = Boolean(needsExcerpt);
  showMissingAttachments();
  $("#material-row").open = Boolean(materials || missingExcerpt || missingAttachmentCount || references.length);
  setEntryMode(mode || "auto");
  pendingMaterialRefs = references.slice(0, 3);
  await restorePinnedMaterials();
  return true;
}

async function restorePinnedMaterials() {
  if (restoringMaterialRefs || !pendingMaterialRefs.length) return;
  const view = state.view;
  const revision = intakeRevision;
  restoringMaterialRefs = true;
  showMissingAttachments();
  try {
    for (const reference of pendingMaterialRefs) {
      try {
        const item = await api("library/detail", reference);
        view.signal.throwIfAborted();
        if (revision !== intakeRevision) return;
        if (item.archived) continue;
        if (!stagedMaterials.some(entry => sameMaterialRef(entry.reference, reference))) {
          stagedMaterials.push(pinnedMaterial(item));
        }
        pendingMaterialRefs = pendingMaterialRefs.filter(entry => !sameMaterialRef(entry, reference));
      } catch (error) {
        if (error.name === "AbortError") throw error;
        // Keep the exact reference on temporary failure (rather than replacing it with an unknown file).
      }
    }
  } finally {
    if (revision === intakeRevision) {
      restoringMaterialRefs = false;
      renderStagedMaterials();
      showMissingAttachments();
      saveHomeDraft();
    }
  }
}

$("#question").addEventListener("input", () => $("#question").setCustomValidity(""));
$("#entry").addEventListener("input", saveHomeDraft);
$("#materials").addEventListener("input", checkExcerptSize);
$("#cache-excerpt").addEventListener("change", saveHomeDraft);

async function runEntry(mode, content, materials = currentMaterials(), count = 3, scenario) {
  const key = homeDraftKey();
  const original = readHomeDraft();
  if (mode === "learn") {
    await newCourse(content, undefined, materials);
  } else if (mode === "memory") {
    await createDirectQuiz(content, materials, count, scenario);
  } else {
    await answer(content, {mode}, materials);
  }
  if (key && original === readHomeDraft()) {
    draftCache.write(key, null);
    if (document.body.dataset.studyPage !== "home") {
      $("#question").value = "";
      clearIntake();
    }
  }
  focusLearningResult();
}

async function createDirectQuiz(question, materials, count, scenario) {
  show("正在准备自测");
  result.append(node("p", "作答后才会显示答案。", "line-note"));
  try {
    const quiz = await api("quiz/prepare", {question, count, ...(scenario && {scenario}),
      material_refs: materials.filter(item => item.reference).map(item => item.reference),
      materials: materialPayload(materials.filter(item => !item.reference))});
    await openQuiz(quiz.id, inquiryTitle(question), quiz);
    await recent();
  } catch (error) {
    if (error.name === "AbortError") throw error;
    actions(result, button("用原设置重试", () => runEntry("memory", question, materials, count, scenario), true),
      button("返回学习首页", () => showHome(materials)));
    throw error;
  }
}

function chooseEntry(mode, content, materials) {
  if (mode === "exam") return chooseTimedExam(content);
  if (mode !== "memory") return runEntry(mode, content, materials);
  show("选择自测题量");
  actions(result, button("按原题核对 · 1 题", () => runEntry(mode, content, materials, 1, "original")),
    button("快速 · 1 题", () => runEntry(mode, content, materials, 1)),
    button("标准 · 3 题", () => runEntry(mode, content, materials), true),
    button("返回学习首页", () => showHome()));
  focusLearningResult();
}

$("#entry").addEventListener("submit", event => {
  event.preventDefault();
  const content = $("#question").value.trim();
  if (!content) {
    const field = $("#question");
    field.setCustomValidity(translate("请先输入实际内容，不能只有空格。"));
    field.reportValidity();
    field.focus();
    return;
  }
  if (!checkExcerptSize()) {
    $("#material-row").open = true;
    $("#materials").focus();
    return;
  }
  if (missingAttachmentCount || missingExcerpt || pendingMaterialRefs.length || restoringMaterialRefs) {
    $("#material-row").open = true;
    $("#missing-attachments").focus();
    return;
  }
  const materials = currentMaterials();
  const submittedRevision = homeDraftRevision;
  const stillCurrent = () => {
    if (submittedRevision === homeDraftRevision) return true;
    labelText(status, "输入已更新，请再次开始。");
    $("#question").focus();
    return false;
  };
  perform(async () => {
    const mode = state.mode === "auto" ? (await api("knowledge/intent", {question: content})).mode : state.mode;
    if (!stillCurrent()) return;
    if (mode === "ambiguous") {
      let suggestion = "answer";
      try {
        suggestion = (await api("knowledge/interpret", {question: content})).mode;
      } catch (error) {
        if (error.name === "AbortError") throw error;
      }
      if (!stillCurrent()) return;
      show("选择这次学习方式");
      const recommendation = node("p");
      recommendation.append(node("span", "建议方式"), " · ", node("span", modes[suggestion][0]));
      result.append(recommendation);
      actions(result, ...["answer", "explore", "learn", "memory"].map(option => {
        const choice = button("", () => chooseEntry(option, content, materials), option === suggestion);
        choice.append(node("span", modes[option][0]), " · ", node("span", modes[option][2]));
        return choice;
      }));
      focusLearningResult();
      return;
    }
    await chooseEntry(mode, content, materials);
  }, $("#go"));
});
$("#connect").addEventListener("click", () => $("#access-dialog").showModal());
$("#cancel-access").addEventListener("click", () => $("#access-dialog").close());
function resetWorkspace(token) {
  draftCache.clearMemory();
  state.workspace.abort();
  state.workspace = new AbortController();
  state.token = token;
  state.session = null;
  state.sessionKey = null;
  state.profile = null;
  setPdfIntake(false);
  state.draftPolicyKnown = false;
  courseMaterials.clear();
  if (token && !token.startsWith("basic:") && !accountMode) tabStorage.setItem("study-access", token);
  else tabStorage.removeItem("study-access");
  tabStorage.removeItem("study-session");
  result.replaceChildren();
  $("#learning-points").replaceChildren();
  studyPage("home");
  for (const id of ["#recent", "#usage-info", "#status"]) $(id).replaceChildren();
  for (const id of ["#question", "#materials"]) $(id).value = "";
  $("#cache-excerpt").checked = false;
  setEntryMode("auto");
  clearIntake();
  for (const id of ["#go", "#refresh", "#usage"]) { $(id).disabled = false; $(id).removeAttribute("aria-busy"); }
}

$("#access-form").addEventListener("submit", async event => {
  event.preventDefault();
  const input = $("#token");
  const token = input.value.trim();
  if (!token) {
    input.value = "";
    input.focus();
    input.reportValidity();
    return;
  }
  const dialog = $("#access-dialog");
  const feedback = $("#access-status");
  const control = event.currentTarget.querySelector('[type="submit"]');
  if (control.disabled) return;
  const request = new AbortController();
  const abort = () => request.abort();
  dialog.addEventListener("close", abort, {once: true});
  control.disabled = true;
  labelText(feedback, "处理中…");
  try {
    const response = await fetch("/v1/workspace/recent", {
      method: "POST", body: "{}", signal: request.signal,
      headers: {"Content-Type": "application/json", Authorization: "Bearer " + token}
    });
    if (request.signal.aborted || !dialog.open || input.value.trim() !== token) return;
    if (!response.ok) {
      labelText(feedback, response.status === 401 ? "工作区令牌不可用" : "连接中断。请稍后重试同一操作。");
      return;
    }
    resetWorkspace(token);
    input.value = "";
    dialog.close();
    perform(restoreWorkspace);
  } catch (error) {
    if (!request.signal.aborted) labelText(feedback, "连接中断。请稍后重试同一操作。");
  } finally {
    dialog.removeEventListener("close", abort);
    control.disabled = false;
    if (!dialog.open || feedback.dataset.studyLabel === "处理中…") labelText(feedback, "");
  }
});
function showHome(materials = [], {append = false} = {}) {
  $("#settings-menu").open = false;
  result.replaceChildren();
  $("#learning-points").replaceChildren();
  $("#question").value = "";
  $("#material-row").open = false;
  if (state.sessionKey) tabStorage.removeItem(state.sessionKey + ":quiz");
  courseMaterials.clear();
  clearIntake(materials);
  studyPage("home");
  rememberActivity({type: "home"});
  return perform(async () => {
    if (append) {
      await restoreHomeDraft();
      for (const material of materials) {
        if (stagedMaterials.some(entry => sameMaterialRef(entry.reference, material.reference))) continue;
        const remaining = pendingMaterialRefs.filter(ref => !sameMaterialRef(ref, material.reference));
        if (stagedMaterials.length + remaining.length >= 3) {
          $("#material-row").open = true;
          throw new Error(translate("暂存区最多保留 3 份资料。"));
        }
        stagedMaterials.push(material);
        pendingMaterialRefs = remaining;
      }
      $("#material-row").open = true;
      renderStagedMaterials();
      showMissingAttachments();
      saveHomeDraft();
      $("#question").focus();
    } else if (!materials.length) await restoreHomeDraft();
    else saveHomeDraft();
    if (state.sessionKey) await showExamResume();
  });
}
$("#home").addEventListener("click", () => perform(() => leaveActiveExam(showHome)));
$("#history-page").addEventListener("click", () => {
  perform(() => leaveActiveExam(showHistory));
});
async function showHistory() {
  resetView();
  await recent();
  if (state.sessionKey) tabStorage.removeItem(state.sessionKey + ":quiz");
  studyPage("history");
  rememberActivity({type: "history"});
}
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
  readHomeDraft();
  const storage = await workspaceKey("course");
  const job = readCourseJob(storage);
  tabStorage.removeItem(await workspaceKey("material-intake"));
  const assessment = await api("exam/state", {});
  renderExamResume(assessment);
  if (assessment.paper?.status === "active") {
    state.session = assessment.paper.session_id;
    tabStorage.setItem(state.sessionKey, state.session);
    return examDesk(state.session, assessment.paper.node_code, assessment);
  }
  const history = await recent();
  const activity = tabStorage.json(state.sessionKey + ":activity");
  if (activity?.type === "home") return restoreHomeDraft();
  if (activity?.type === "history") return studyPage("history");
  const resume = async action => {
    try { await action(); return true; }
    catch (error) { if (error.code !== "E_NOTFOUND") throw error; return false; }
  };
  if (activity?.type === "course" && await resume(() => openCourse(activity.id))) return;
  if (activity?.type === "quiz" && await resume(() => openQuiz(activity.id, activity.title))) return;
  if (activity?.type === "inquiry" && await resume(() => openInquiry(activity.id))) return;
  if (activity?.type === "recall" && await resume(resumeRecall)) return;
  if (!activity && await restoreHomeDraft()) return;
  const quiz = tabStorage.getItem(state.sessionKey + ":quiz");
  const previousQuiz = history.history.find(entry => entry.kind === "inquiry" && entry.id === quiz);
  if (previousQuiz) return openQuiz(quiz, previousQuiz.title);
  if (job?.sessionId) {
    if (history.history.some(entry => entry.kind === "course" && entry.id === job.sessionId)) {
      return openCourse(job.sessionId, undefined, {workflow: {job, storage}});
    }
    try {
      return await openCourse(job.sessionId, undefined, {workflow: {job, storage}});
    } catch (error) {
      if (error.code !== "E_NOTFOUND") throw error;
      clearCourseJob(storage, job.sessionId);
    }
  }
  if (job && !job.sessionId) {
    if (job.goal) return showPendingJob(job, storage);
    // Only a retry identity survives the private draft policy. Let the learner re-enter their goal.
    return restoreHomeDraft();
  }
  if (history.pending_course) return openCourse(history.pending_course.id);
  const sid = tabStorage.getItem(state.sessionKey);
  if (sid && await resume(() => openCourse(sid))) return;
  restoreHomeDraft();
}
async function connectOnLoad() {
  if (accountMode) {
    document.body.hidden = true;
    const active = await readAccount();
    if (!active) return;
    resetWorkspace("account:" + active.workspace_namespace);
    state.account = active;
    state.profile = await identityRequest("profile/me");
    if (!deviceStorage.getItem("study-locale") && state.profile.revision && ["zh", "en"].includes(state.profile.locale)) {
      studyLocale = state.profile.locale;
      applyStudyLanguage();
    }
    state.draftPolicyKnown = true;
    clearOldBrowserState("study-web:" + state.token);
    enforceDraftPolicy();
    draftCache.sweep();
    $("#account-name").textContent = active.user.username;
    for (const id of ["#account-name", "#logout", "#logout-all", "#change-password", "#privacy-center"]) $(id).hidden = false;
    $("#connect").hidden = true;
    $(".site-header").hidden = false;
    document.body.hidden = false;
    return perform(restoreWorkspace);
  }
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
function startWorkspace() {
  return connectOnLoad().catch(error => {
    if (!accountMode) return labelText(status, error.message);
    if (error.name === "AbortError") return;
    $(".site-header").hidden = true;
    show("未能载入账号工作区");
    document.body.hidden = false;
    labelText(status, "");
    result.append(node("p", "账号服务暂时不可用。登录状态没有被清除，可以重试。", "line-note"));
    actions(result, button("重试连接工作区", startWorkspace, true));
    focusLearningResult();
  });
}
setupStudyUI();
startWorkspace();

function clearOldBrowserState(keep = "") {
  for (const key of tabStorage.keys()) {
    if ((key.startsWith("study-web:") && (!keep || !key.startsWith(keep + ":"))) ||
        key === "study-access" || key === "study-session") tabStorage.removeItem(key);
  }
}

function leaveAccount(expired) {
  document.body.hidden = true;
  draftCache.sweep({all: true});
  if (!expired) clearOldBrowserState();
  resetWorkspace("");
  state.account = null;
  $("#account-form").reset();
  window.location.replace(expired ? "/login?expired=1" : "/login");
}

async function readAccount() {
  try {
    const active = await accountRequest("session", undefined, undefined, state.workspace.signal);
    if (active.must_change_password) return leaveAccount(false);
    return active;
  } catch (error) {
    if (error.status === 401) return leaveAccount(true);
    throw error;
  }
}

async function checkAccount() {
  if (!accountMode || !state.account || !state.profile) return;
  const before = state.workspace;
  try {
    const active = await readAccount();
    if (before !== state.workspace || !active) return;
    if (active.workspace_namespace !== state.account.workspace_namespace) {
      leaveAccount(false);
      return;
    }
    state.account = active;
    await refreshDraftPolicy();
    if (before === state.workspace) document.body.hidden = false;
  } catch (error) {
    if (before === state.workspace && error.name !== "AbortError" && document.body.hidden) leaveAccount(false);
  }
}
if (accountMode) {
  accountChannel?.addEventListener("message", event => {
    if (event.data === "logout") clearOldBrowserState();
    checkAccount();
  });
  window.addEventListener("focus", checkAccount);
  window.addEventListener("pagehide", () => { document.body.hidden = true; resetView(); });
  window.addEventListener("pageshow", event => { if (event.persisted) checkAccount(); });
}

$("#logout").addEventListener("click", () => perform(async () => {
  await accountRequest("logout", {}, state.account.csrf_token);
  accountChannel?.postMessage("logout");
  leaveAccount(false);
}, $("#logout")));
let accountOperation;
$("#privacy-center").addEventListener("click", () => perform(() => leaveActiveExam(privacyCenter), $("#privacy-center")));
let accountPasswordMinimum = null;
if (accountMode) loadPasswordMinimum().then(minimum => {
  if (minimum != null) accountPasswordMinimum = minimum;
});
function showAccountDialog(operation, title) {
  accountOperation = operation;
  $("#settings-menu").open = false;
  $("#account-form").reset();
  labelText($("#account-dialog-title"), title);
  labelText($("#account-message"), "");
  $("#account-new-group").hidden = operation !== "password/change";
  $("#account-new").disabled = operation !== "password/change";
  $("#account-new").required = operation === "password/change";
  $("#account-confirm").disabled = operation !== "password/change";
  $("#account-confirm").required = operation === "password/change";
  $("#account-dialog").showModal();
}
$("#change-password").addEventListener("click", () => showAccountDialog("password/change", "修改密码"));
$("#logout-all").addEventListener("click", () => showAccountDialog("logout-all", "退出所有设备"));
$("#account-cancel").addEventListener("click", () => $("#account-dialog").close());
$("#account-dialog").addEventListener("close", () => {
  $("#account-form").reset();
  if (!document.body.hidden) $("#settings-menu summary").focus();
});
$("#account-form").addEventListener("submit", async event => {
  event.preventDefault();
  const current = $("#account-current"), replacement = $("#account-new"), confirmation = $("#account-confirm");
  const changing = accountOperation === "password/change";
  if (changing && replacement.value !== confirmation.value) {
    labelText($("#account-message"), "两次输入的密码不一致。");
    confirmation.focus();
    return;
  }
  if (changing) {
    const length = [...replacement.value].length;
    if (length > 128 || accountPasswordMinimum != null && length < accountPasswordMinimum) {
      $("#account-message").textContent = length > 128 ?
        (studyLocale === "en" ? "New passwords can contain at most 128 characters." : "新密码最多 128 个字符。") :
        passwordPolicyMessage(accountPasswordMinimum, studyLocale === "en");
      replacement.focus();
      return;
    }
  }
  const data = {current_password: current.value, ...(changing && {new_password: replacement.value})};
  const controls = [...$("#account-form").querySelectorAll("input,button")].filter(control => !control.disabled);
  controls.forEach(control => { control.disabled = true; });
  labelText($("#account-message"), "处理中…");
  try {
    const active = await accountRequest(accountOperation, data, state.account.csrf_token);
    accountChannel?.postMessage(changing ? "changed" : "logout");
    if (!changing) return leaveAccount(false);
    state.account = active;
    $("#account-dialog").close();
    labelText(status, "密码已修改，其他设备已退出。");
  } catch (error) {
    const message = ({E_AUTH: "当前密码不正确或登录已过期。",
      E_RATE_LIMIT: "尝试过于频繁，请稍后再试。"})[error.message] || "暂时无法完成，请稍后重试。";
    if (error.message === "E_PASSWORD_POLICY") {
      if (error.minimum != null) accountPasswordMinimum = error.minimum;
      $("#account-message").textContent = passwordPolicyMessage(accountPasswordMinimum, studyLocale === "en");
    }
    else labelText($("#account-message"), message);
  } finally {
    controls.forEach(control => { control.disabled = false; });
    current.value = replacement.value = confirmation.value = "";
  }
});

function theme(value) {
  document.documentElement.dataset.theme = value;
  labelText($("#theme"), value === "dark" ? "浅色" : "深色");
}
theme(deviceStorage.getItem("study-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("#theme").addEventListener("click", () => {
  const mode = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  deviceStorage.setItem("study-theme", mode);
  theme(mode);
});
