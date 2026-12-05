"use strict";

async function graduationSummary(course, summary) {
  const {sid} = course;
  summary ||= await api("learning/graduate", {session_id: sid, preview: true});
  courseFrame(course, "结课总结");
  const confirmed = summary.graduation_validity?.status === "valid";
  result.append(node("p", confirmed ? "课程已确认结课。" : "这是只读结课预览，课程状态还没有变更。", "line-note"));
  if (summary.stats) {
    const {attempts, ok, independent_correct: independent, covered} = summary.stats;
    const stats = node("ul");
    for (const [label, value] of [["练习次数", attempts], ["正确次数", ok],
                                  ["独立做对", independent], ["覆盖能力点", covered]]) {
      if (value != null) stats.append(node("li", translate(label) + " · " + value));
    }
    result.append(stats);
  }
  if (summary.review) {
    const review = node("p");
    review.textContent = summary.review;
    result.append(review);
  }
  if (!confirmed) actions(result, button("确认结课", async () => {
    await api("learning/week", {session_id: sid});
    await api("learning/gate", {session_id: sid});
    return graduationSummary(course, await api("learning/graduate", {session_id: sid}));
  }, true));
  actions(result, button("返回课程", () => openCourse(sid)));
  focusLearningResult();
}

function stageFeedback(check, criteria) {
  const panel = section("上次阶段检查");
  panel.dataset.checkpointFeedback = "";
  panel.tabIndex = -1;
  const labels = {pass: "通过", fail: "未通过", undecidable: "证据不足", needs_review: "需要重新核对"};
  panel.append(node("p", labels[check.status] || check.status, "line-note"));
  const list = node("ul");
  for (const [id, item] of Object.entries(check.results || {})) {
    const bullet = node("li");
    const criterion = criteria.find(entry => entry.id === id);
    bullet.textContent = (criterion?.criterion || criterion?.text || id) + " · " +
      translate(labels[item.status] || item.status) + (item.evidence ? "：" + item.evidence : "");
    list.append(bullet);
  }
  panel.append(list);
  return panel;
}

function stageMediaEvidence(block, gate, sid) {
  const kinds = Object.values(gate.checkpoint.sensory_evidence);
  block.append(node("p", "此阶段需由评审核对原始证据。文本模型不会读取原件，也不会自动判定通过。"));
  if (!kinds.includes("image")) {
    block.append(node("p", "请通过 MCP 登记原始音频，并提交逐项可核对的观察。", "line-note"));
    return;
  }
  const picker = input("原始图片", block, field => {
    field.type = "file";
    field.accept = "image/png,image/jpeg,image/gif,image/webp";
  });
  block.append(node("p", "PNG、JPEG、GIF 或 WebP，最大 1 MB。原件保存在当前工作区，供人工核对；不会发送给文本模型。", "line-note"));
  const receipt = node("div");
  receipt.setAttribute("role", "status");
  actions(block, button("登记原始图片", async () => {
    const file = picker.files[0];
    if (!file) throw new Error(translate("请先选择原始图片。"));
    if (!file.size || file.size > 1048576) throw new Error(translate("请选择不超过 1 MB 的 PNG、JPEG、GIF 或 WebP 原图。"));
    const data = await api("learning/checkpoint_image", {
      session_id: sid, band_code: gate.band.code, data: await readUpload(file)
    });
    receipt.replaceChildren(node("p", "原件已登记，尚未核对。把产物编号交给评审，通过 MCP 提交逐项观察。"));
    input("产物编号", receipt, field => {
      field.value = data.artifact_id;
      field.readOnly = true;
    });
  }, true));
  block.append(receipt);
  if (kinds.includes("audio")) block.append(node("p", "此阶段也需要音频，请另通过 MCP 登记。", "line-note"));
}

function checkpointBlock(gate, sid) {
  const block = section(gate.band.name + " · 阶段检查");
  block.append(node("p", gate.checkpoint.task || ""));
  const criteria = node("ul");
  for (const check of gate.checkpoint.criteria) criteria.append(node("li", check.criterion || check.text || check.id));
  block.append(criteria);
  if (gate.checkpoint.latest) block.append(stageFeedback(gate.checkpoint.latest, gate.checkpoint.criteria));
  if (Object.keys(gate.checkpoint.sensory_evidence || {}).length) {
    stageMediaEvidence(block, gate, sid);
    return block;
  }
  const label = node("label", "能核对这些判据的成果或说明");
  const submission = node("textarea");
  submission.rows = 3;
  label.append(submission);
  block.append(label);
  const submit = button("提交阶段检查", async () => {
    if (!submission.value.trim()) throw new Error("请先填写成果说明");
    const saved = await api("learning/checkpoint", {session_id: sid, band_code: gate.band.code, submission: submission.value.trim()});
    if (saved.status === "pass") {
      await openCourse(sid);
      labelText(status, "阶段检查通过。");
      return;
    }
    block.querySelector("[data-checkpoint-feedback]")?.remove();
    const feedback = stageFeedback(saved, gate.checkpoint.criteria);
    block.append(feedback);
    if (saved.status === "fail") {
      submit.remove();
      actions(feedback, button("前往补练", () => openCourse(sid), true));
    }
    feedback.focus();
  }, true);
  actions(block, submit);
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
  const clearOwnDraft = () => {
    if (tabStorage.json(storage)?.draft?.draft_id === draft.draft_id) tabStorage.removeItem(storage);
  };
  actions(box, button("应用新版本", async () => {
    await api("plans/apply_replan", {draft_id: draft.draft_id});
    clearOwnDraft();
    await openCourse(sid);
  }, true), button("取消调节", async () => {
    await api("plans/cancel_replan", {draft_id: draft.draft_id});
    clearOwnDraft();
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
        tabStorage.setItem(storage, JSON.stringify({job}));
        const draft = await api("plans/replan", job, request.signal);
        tabStorage.setItem(storage, JSON.stringify({draft, job}));
        drawDiff(block, draft, sid, storage);
      } finally {
        cancel.remove();
      }
    }, true));
  }
  let previousHistory;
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
        tabStorage.setItem(storage, JSON.stringify({draft}));
        drawDiff(block, draft, sid, storage);
      }));
      list.append(item);
    }
    previousHistory?.remove();
    previousHistory = list;
    block.append(list);
  }));
  if (pending?.draft?.expires > Date.now() / 1000) drawDiff(block, pending.draft, sid, storage);
  else if (pending?.job && !pending.draft) {
    actions(block, button("继续上次调节", async () => {
      const draft = await api("plans/replan", pending.job);
      tabStorage.setItem(storage, JSON.stringify({...pending, draft}));
      await openCourse(sid);
    }), button("放弃调节", async () => {
      tabStorage.removeItem(storage);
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
  return () => {
    const value = input.value.trim();
    try {
      const outputs = value.includes("、") ? value.split("、").map(part => JSON.parse(part.trim())) : JSON.parse(value);
      if (!Array.isArray(outputs) || outputs.length !== 4 || !outputs.every(Array.isArray)) throw new Error();
      return {outputs};
    } catch {
      throw new Error(translate("请输入四组列表，例如 [72,90,60]、[]、[60,61]、[60,60]"));
    }
  };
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
  if (values.method === "example" && next.id === "apply") {
    block.append(node("p", "此方法步骤需要你提供一题独立变式。请写出题面、变更条件和独立作答。提交只记录过程，仍需核对。", "line-note"));
  }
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
    if (updated.feedback?.assurance === "structured_proof_steps" && updated.feedback.checks) {
      const labels = {odd_limit: "奇数子列极限", even_limit: "偶数子列极限",
        bounded: "数列有界", rule: "子列定理", conclusion: "最终结论"};
      const errors = Object.entries(updated.feedback.checks)
        .filter(([key, passed]) => !passed && labels[key]).map(([key]) => translate(labels[key]));
      feedback.textContent = errors.length ? translate("请核对以下步骤") + " · " + errors.join(" · ")
        : updated.feedback.detail;
      feedback.setAttribute("role", "status");
    } else if (updated.feedback) feedback.textContent = updated.feedback.detail;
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
      const changed = await api("domain/method", {session_id: sid, node_code: current, method: methods.value,
        ...(methods.value === strategy.method && strategy.case_id && {case_id: strategy.case_id})});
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
    subjects.placeholder = "最多 6 项，每项不超过 80 字";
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
      const tags = subjects.value.split(/[、,，]/).map(item => item.trim()).filter(Boolean);
      if (tags.length > 6 || tags.some(tag => [...tag].length > 80)) throw new Error(subjects.placeholder);
      await api("domain/confirm", {session_id: sid, node_code: current, level: levels.value, subjects: tags,
        source_ids: Array.from(sourceSet.querySelectorAll("input:checked"), item => item.value).slice(0,8)});
      await openCourse(sid);
    }));
    block.append(profile);
  }
  if (info.profile.safety) block.append(node("p", info.profile.safety, "line-note"));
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
