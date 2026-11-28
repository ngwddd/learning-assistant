"use strict";

const $ = selector => document.querySelector(selector);
const state = {mode: "auto", session: null, token: sessionStorage.getItem("study-access") || ""};
const result = $("#result");
const status = $("#status");

function node(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

function button(text, action, primary = false) {
  const element = node("button", text, primary ? "" : "quiet");
  element.type = "button";
  element.addEventListener("click", () => perform(action, element));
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
  result.hidden = false;
  result.replaceChildren(node("h2", title));
}

async function api(path, data = {}, signal, logicalId) {
  if (!state.token) {
    $("#access-dialog").showModal();
    throw new Error("请先连接工作区");
  }
  const token = state.token;
  const handle = await requestKey(path, data, token, logicalId);
  if (state.token !== token) throw new Error("工作区已切换，请重新操作");
  const response = await fetch("/v1/" + path, {
    method: "POST", body: JSON.stringify(data), signal,
    headers: {"Content-Type": "application/json", "Authorization": "Bearer " + state.token,
      ...(handle.key ? {"Idempotency-Key": handle.key} : {})}
  });
  const payload = await response.json();
  if (response.status === 401) {
    if (state.token !== token) throw new Error("工作区已切换，请重新操作");
    state.token = "";
    sessionStorage.removeItem("study-access");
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
  if (control) control.disabled = true;
  status.textContent = "处理中…";
  try {
    await action();
    if (status.textContent === "处理中…") status.textContent = "";
  } catch (error) {
    status.textContent = error.name === "AbortError" ? "已取消等待。" : error.message;
  } finally {
    if (control) control.disabled = false;
  }
}

async function recent() {
  const data = await api("learning/state", {});
  const list = $("#recent");
  list.replaceChildren();
  for (const session of data.sessions) {
    const row = node("li");
    row.append(button(session.title, () => openCourse(session.session_id)));
    list.append(row);
  }
  if (!data.sessions.length) list.append(node("li", "还没有课程", "line-note"));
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

async function answer(question, parent = "") {
  const data = await api("knowledge/answer", {question, ...(parent ? {parent} : {})});
  show(question);
  result.append(node("p", data.answer, "answer"), node("p", "模型回答 · 来源未核验", "line-note"));
  const branch = section("继续探索");
  actions(branch, ...data.followups.map(item => button(item, () => answer(item, question))));
  result.append(branch);
  actions(result, button("保存为记忆卡", async () => {
    await api("memory/save", {front: question, back: data.answer});
    await memories();
    status.textContent = "卡片已保存。";
  }), button("创建学习路径", () => newCourse(question)));
}

async function courseJobKey() {
  return (await workspaceNamespace(state.token)) + ":course";
}

async function newCourse(goal) {
  if (!state.token) return api("goals/open", {raw_goal: goal});
  const storage = await courseJobKey();
  let job = JSON.parse(sessionStorage.getItem(storage) || "null");
  if (job && job.goal !== goal) throw new Error("请先继续或放弃尚未发布的课程草案");
  if (!job) {
    job = {id: crypto.randomUUID(), goal, materials: $("#materials").value.trim(), revision: 0};
    sessionStorage.setItem(storage, JSON.stringify(job));
  }
  await resumeJob(job, storage);
}

async function resumeJob(job, storage) {
  const suffix = path => job.id + "-" + path;
  const opened = await api("goals/open", {raw_goal: job.goal}, undefined, suffix("open"));
  const sid = opened.session_id;
  state.session = sid;
  sessionStorage.setItem("study-session", sid);
  await api("goals/confirm", {session_id: sid, terminal: job.goal}, undefined, suffix("confirm"));
  await recent();
  await draftCourse(sid, {job, storage});
}

function showPendingJob(job, storage) {
  show("继续课程草案");
  result.append(node("p", job.goal));
  actions(result, button("继续上次操作", () => resumeJob(job, storage), true), button("放弃本地草案", async () => {
    sessionStorage.removeItem(storage);
    result.hidden = true;
  }));
}

async function draftCourse(sid, workflow = null) {
  const {job, storage} = workflow || {};
  const materials = job ? job.materials : $("#materials").value.trim();
  const id = job ? job.id + "-generate-" + job.revision : undefined;
  const draft = await api("plans/generate", {session_id: sid, ...(materials ? {materials: [materials]} : {})}, undefined, id);
  show("课程预览");
  const list = node("ol", "", "path-bands");
  for (const band of draft.outline) list.append(node("li", band.name + " · " + band.skills.join("、")));
  result.append(list);
  actions(result, button("开始学习", async () => {
    await api("plans/publish", {draft_id: draft.draft_id}, undefined, job ? job.id + "-publish-" + job.revision : undefined);
    if (storage) sessionStorage.removeItem(storage);
    await openCourse(sid);
  }, true), button("重新生成草案", async () => {
    if (job) {
      job.revision += 1;
      sessionStorage.setItem(storage, JSON.stringify(job));
    }
    await draftCourse(sid, workflow);
  }));
}

function lessonBlock(lesson, sid) {
  const block = section(lesson.name || lesson.node_code);
  block.append(node("p", lesson.explanation, "answer"));
  if (lesson.example) block.append(node("p", lesson.example.prompt), node("p", lesson.example.walkthrough, "answer"));
  actions(block, button("读完了", async () => {
    await api("learning/lesson", {session_id: sid, node_code: lesson.node_code, completed: true});
    await openCourse(sid);
  }));
  return block;
}

function taskBlock(task, sid) {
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
      await openCourse(sid);
      status.textContent = data.verdict || data.result;
    }, true),
    button("获取提示", async () => {
      const data = await api("learning/hint", {session_id: sid, task_id: task.id});
      hint.textContent = data.text || "没有更多提示。";
    }));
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

function drawDiff(block, draft, sid) {
  const box = node("div");
  box.append(node("p", "保留：" + (draft.diff.kept_details.map(item => item.name).join("、") || "无")));
  box.append(node("p", "替换：" + (draft.diff.removed_details.map(item => item.name).join("、") || "无")));
  if (draft.diff.recovered_evidence.length) box.append(node("p", "可继承 " + draft.diff.recovered_evidence.length + " 段验收证据。"));
  if (draft.diff.recheck.length) box.append(node("p", "需要重新核对：" + draft.diff.recheck.join("、")));
  if (draft.diff.unbudgeted_checkpoints.length) box.append(node("p", "部分旧阶段未登记考核时长。", "line-note"));
  if (draft.diff.added.length) box.append(node("p", "新增：" + draft.diff.added.map(item => item.name).join("、")));
  const delta = draft.diff.remaining_minutes_delta;
  box.append(node("p", "剩余 " + draft.diff.before_remaining + " → " + draft.diff.after_remaining +
    " 分钟（" + (delta > 0 ? "+" : "") + delta + "）", "line-note"));
  actions(box, button("应用新版本", async () => {
    await api("plans/apply_replan", {draft_id: draft.draft_id});
    await openCourse(sid);
  }, true), button("取消调节", async () => {
    await api("plans/cancel_replan", {draft_id: draft.draft_id});
    box.remove();
  }));
  block.append(box);
}

function adjustment(bands, sid) {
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
        const draft = await api("plans/replan", {session_id: sid, after_band: anchor.value, band_codes: selected,
          instruction: text.value.trim()}, request.signal);
        drawDiff(block, draft, sid);
      } finally {
        cancel.remove();
      }
    }, true));
  }
  actions(block, button("查看路径历史", async () => {
    const data = await api("plans/history", {session_id: sid});
    const list = node("ul", "", "plain-list");
    for (const record of data.versions) {
      const item = node("li", "版本 " + record.version + (record.status === "active" ? " · 当前" : ""));
      if (record.status === "archived") item.append(button("预览恢复", async () => {
        const draft = await api("plans/restore_preview", {session_id: sid, version: record.version});
        drawDiff(block, draft, sid);
      }));
      list.append(item);
    }
    block.append(list);
  }));
  return block;
}

async function openCourse(sid) {
  state.session = sid;
  sessionStorage.setItem("study-session", sid);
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
  const course = data.path.spec;
  result.append(node("p", course.goal.terminal));
  const list = node("ol", "", "path-bands");
  for (const band of course.bands) {
    const label = band.code === data.practice?.band_code ? "当前 · " : "";
    list.append(node("li", label + band.name));
  }
  result.append(list);
  for (const pending of data.pending_judgments || []) result.append(pendingBlock(pending, sid));
  const gaps = data.mastery_gaps || {};
  const needsMastery = Object.keys(gaps).length > 0;
  if ((data.practice?.complete || data.stage === "G" || data.session?.stage === "G") && !needsMastery) {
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
      result.append(lessonBlock({...lesson, name}, sid));
    }
    for (const task of today.tasks) result.append(taskBlock(task, sid));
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
    if (!today.tasks.length && !today.lessons.length && code) {
      actions(result, button(review ? "生成复习题" : "生成下一道练习", async () => {
        await api("learning/next_exercise", {session_id: sid, node_code: code, review: Boolean(review)});
        await openCourse(sid);
      }, true));
    }
  }
  result.append(adjustment(course.bands, sid));
}

const modes = {
  auto: ["输入一个问题，或说说你想学会什么", "继续"],
  answer: ["例如，二细和三细有什么区别？", "获取答案"],
  explore: ["想深入了解什么问题？", "开始探索"],
  learn: ["例如，我想学会用电子表格记录月度开支", "生成学习路径"],
  memory: ["输入卡片问题，换一行填写答案", "保存卡片"]
};
document.querySelectorAll("[data-mode]").forEach(control => control.addEventListener("click", () => {
  state.mode = control.dataset.mode;
  document.querySelectorAll("[data-mode]").forEach(item => item.setAttribute("aria-pressed", String(item === control)));
  $("#question").placeholder = modes[state.mode][0];
  $("#go").textContent = modes[state.mode][1];
  $("#material-row").hidden = !["learn", "auto"].includes(state.mode);
}));
$("#entry").addEventListener("submit", event => {
  event.preventDefault();
  const content = $("#question").value.trim();
  if (!content) return;
  perform(async () => {
    const mode = state.mode === "auto" ? (await api("knowledge/intent", {question: content})).mode : state.mode;
    if (mode === "learn") return newCourse(content);
    if (mode === "memory") {
      const newline = content.indexOf("\n");
      if (newline < 1 || !content.slice(newline).trim()) {
        if (state.mode === "auto") return answer(content);
        throw new Error("请在第一行填问题，再换一行填写答案");
      }
      await api("memory/save", {front: content.slice(0, newline), back: content.slice(newline).trim()});
      await memories();
      status.textContent = "卡片已保存。";
      return;
    }
    return answer(content);
  }, $("#go"));
});
$("#connect").addEventListener("click", () => $("#access-dialog").showModal());
$("#cancel-access").addEventListener("click", () => $("#access-dialog").close());
$("#access-form").addEventListener("submit", event => {
  event.preventDefault();
  state.token = $("#token").value.trim();
  sessionStorage.setItem("study-access", state.token);
  $("#token").value = "";
  $("#access-dialog").close();
  perform(async () => { await recent(); await memories(); });
});
$("#refresh").addEventListener("click", () => perform(recent, $("#refresh")));
$("#cards").addEventListener("click", () => perform(memories, $("#cards")));
$("#usage").addEventListener("click", () => perform(async () => {
  const info = await api("model/status");
  $("#usage-info").textContent = info.requests + " / " + info.call_limit + " 次请求 · " +
    info.metered_tokens + " / " + info.token_limit + " 令牌" +
    (info.estimated_cost_usd == null ? "" : " · 估算 $" + info.estimated_cost_usd.toFixed(4)) +
    (info.past_deadline ? " · 有已超时的连接仍在结束中" : "");
}, $("#usage")));
if (state.token) perform(async () => {
  await recent();
  await memories();
  const storage = await courseJobKey();
  const job = JSON.parse(sessionStorage.getItem(storage) || "null");
  if (job) return showPendingJob(job, storage);
  const sid = sessionStorage.getItem("study-session");
  if (sid) await openCourse(sid);
});

function theme(value) {
  document.documentElement.dataset.theme = value;
  $("#theme").textContent = value === "dark" ? "浅色" : "深色";
}
theme(localStorage.getItem("study-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("#theme").addEventListener("click", () => {
  const mode = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("study-theme", mode);
  theme(mode);
});
