"use strict";

$("#knowledge-network").addEventListener("click", () => perform(() => knowledgeNetwork(), $("#knowledge-network")));
$("#ability-profile").addEventListener("click", () => perform(() => abilityProfile(), $("#ability-profile")));

const relationLabels = {followup: "追问", explanation: "解释", prerequisite: "先修", counterexample: "反例", application: "应用"};

let knowledgeRequest = 0;
async function knowledgeNetwork(parentId, beforeId, archived = false, query = "", scroll = 0, previous = [], parentBack) {
  const request = ++knowledgeRequest, view = state.view;
  const data = await api("network/list", {...(parentId && {parent_id: parentId}),
    ...(beforeId && {before_id: beforeId}), include_archived: archived, ...(query && {query})});
  if (request !== knowledgeRequest || view !== state.view) return;
  show(parentId ? "探索分支" : "知识网络");
  const search = input("搜索问题或回答", result, field => {field.value = query; field.maxLength = 200;});
  const runSearch = () => knowledgeNetwork(parentId, undefined, archived, search.value.trim(), 0, [], parentBack);
  actions(result, button("搜索", runSearch));
  search.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      perform(runSearch);
    }
  });
  if (!data.nodes.length) result.append(node("p", query ? "未找到匹配的知识记录。" : "还没有知识记录。", "line-note"));
  for (const entry of data.nodes) {
    actions(result, button((relationLabels[entry.relation] ? relationLabels[entry.relation] + " · " : "") + entry.question + (entry.archived ? " · 已归档" : ""), () => {
      const position = window.scrollY;
      return knowledgeDetail(entry.id, () => knowledgeNetwork(parentId, beforeId, archived, query, position, previous, parentBack));
    }));
  }
  if (previous.length) actions(result, button("上一页", () =>
    knowledgeNetwork(parentId, previous.at(-1), archived, query, 0, previous.slice(0, -1), parentBack)));
  if (data.next) actions(result, button("下一页", () =>
    knowledgeNetwork(parentId, data.next, archived, query, 0, [...previous, beforeId], parentBack)));
  if (parentId) actions(result, button("返回父知识", parentBack || (() => knowledgeDetail(parentId))));
  actions(result, button(archived ? "隐藏归档" : "含归档记录", () => knowledgeNetwork(parentId, undefined, !archived, query, 0, [], parentBack)));
  if (scroll) window.scrollTo(0, scroll);
}

async function knowledgeDetail(id, back = () => knowledgeNetwork()) {
  const data = await api("network/open", {id});
  const note = data.note;
  if (note.generation?.quiz_only && note.archived) {
    show(note.question);
    actions(result, button("恢复知识记录", async () => {
      await api("network/archive", {id, archive: false});
      await knowledgeDetail(id, back);
    }), button("返回知识网络", back));
    return;
  }
  if (note.generation?.quiz_only) return openQuiz(id, inquiryTitle(note.question), undefined, back);
  drawInquiry(note.question, data.localized_answer || note.answer, note.id, note.generation?.followups || [],
    {mode: note.generation?.mode || "answer", parent_id: note.parent_id, decorate: () => knowledgeLinks(data, back)},
    {...note.generation, archived_parent: Boolean(note.archived)});
}

function knowledgeLinks(data, back) {
  const note = data.note, id = note.id;
  const links = section("知识关联");
  if (note.parent_id) actions(links, button("来源 · " + (relationLabels[note.relation] || "追问"), () => knowledgeDetail(note.parent_id, () => knowledgeDetail(id, back))));
  if (note.memory_basis) {
    const basis = note.memory_basis;
    links.append(node("p", "参考卡片 v" + basis.revision + " · " + basis.front +
      (basis.current ? "" : " · 历史版本"), "line-note"));
  } else if (note.memory_id) {
    links.append(node("p", "旧记录未保存卡片版本", "line-note"));
  }
  if (note.generation?.model) links.append(node("p", "生成模型 · " + note.generation.model, "line-note"));
  actions(links, button("查看探索分支", () => knowledgeNetwork(note.id, undefined, false, "", 0, [], () => knowledgeDetail(id, back))),
    button("返回知识网络", back));
  for (const course of data.courses) actions(links, button("课程 · " + course.title, () => openCourse(course.id)));
  const memoryLinks = node("div");
  function appendMemory(page) {
    for (const card of page.memory) actions(memoryLinks,
      button("记忆 · " + card.front, () => memoryDesk("", {}, card.batch, card.id)));
    if (page.memory_next) {
      const more = button("加载更多关联卡片", async () => {
        const next = await api("network/detail", {id: note.id, memory_before_id: page.memory_next});
        more.parentElement.remove();
        appendMemory(next);
      });
      actions(memoryLinks, more);
    }
  }
  appendMemory(data);
  links.append(memoryLinks);
  actions(links, button(note.archived ? "恢复知识记录" : "归档知识记录", async () => {
    await api("network/archive", {id, archive: !note.archived});
    await back();
  }));
  result.append(links);
}

async function abilityProfile(beforeId, previous = []) {
  const data = await api("profile/abilities", beforeId ? {before_id: beforeId} : {});
  show("个人能力档案");
  actions(result, button("设置学习偏好", learningPreferences));
  const labels = {unassessed: "未评估", initial: "初步证据", independent: "可独立作答",
    delayed: "延迟复测通过", transfer: "新情境迁移通过"};
  const evidenceLabels = {verified: "有证据", counterevidence: "有反证", partial: "部分覆盖", stale: "证据已过期", unmeasured: "待验证"};
  for (const course of data.courses) {
    const group = section(course.title);
    if (course.self_report.subjects.length) group.append(node("p", "自述学习方向 · " + course.self_report.subjects.join("、")));
    group.append(node("p", "实践观察 " + course.observations + " 条", "line-note"));
    const list = node("ul");
    for (const ability of course.nodes) {
      const proof = ability.professional_evidence;
      const current = ability.current_mastery || ability.status;
      const label = translate(labels[current] || current);
      const historical = ability.revalidation_required ?
        " · 历史记录 " + (labels[ability.historical_mastery] || ability.historical_mastery) + "，需重新验证" : "";
      const evidence = proof ? " · 专业复核 " + formatAccountTime(proof.verified_at) :
        ability.independent_tasks ? " · 无提示作答 " + ability.independent_tasks + " 道" : "";
      const row = node("li", ability.title + " · " + label + evidence + historical);
      const dimensions = {R: "主动回忆", U: "概念理解", I: "独立应用", T: "迁移", D: "延迟保持"};
      row.append(node("p", Object.entries(dimensions).map(([key, name]) => {
        const detail = ability.evidence_details?.[key];
        const coverage = key === "R" && detail ? " " + detail.covered + "/" + detail.required : "";
        return translate(name) + " · " + translate(evidenceLabels[detail?.state] || "待验证") + coverage;
      }).join(" · "), "line-note"));
      const delayed = ability.evidence_details?.D;
      if (delayed?.interval_seconds !== null && delayed?.interval_seconds !== undefined) {
        row.append(node("p", "延迟作答间隔约 " + Math.floor(delayed.interval_seconds / 3600) +
          " 小时，按系统留存的接触记录计算。", "line-note"));
      }
      if (ability.assistance_observed) row.append(node("p", "有辅助作答记录。", "line-note"));
      const entries = Object.entries(ability.evidence_details || {}).filter(([, entry]) => entry?.attempt_id && entry.task_id);
      if (ability.next_steps?.length || entries.length) {
        const details = node("details");
        details.append(node("summary", "查看证据与补练建议"));
        const linked = new Set();
        for (const [dimension, entry] of entries) {
          if (linked.has(entry.attempt_id)) continue;
          linked.add(entry.attempt_id);
          const evidence = node("div");
          evidence.append(node("p", translate(dimensions[dimension]) + (entry.last_at ? " · " + formatAccountTime(entry.last_at) : ""), "line-note"));
          actions(evidence, button("查看作答证据",
            () => savedFeedback(course.session_id, entry.attempt_id, () => abilityProfile(beforeId))));
          details.append(evidence);
        }
        for (const item of ability.next_steps || []) {
          const summary = ability.evidence_details?.[item.dimension];
          details.append(node("p", translate(dimensions[item.dimension]) + " · " + translate(item.reason) +
            (summary?.last_at ? " 最近记录 " + formatAccountTime(summary.last_at) + "。" : "") +
            (item.available_at && new Date(item.available_at) > new Date() ?
              " 下次复测 " + formatAccountTime(item.available_at) + " 后可进行。" : "")));
          if (item.action === "recall") {
            actions(details, button("用课程术语卡回忆", async () => {
              const deck = await api("memory/from_lesson", {session_id: course.session_id, node_code: ability.code});
              const round = await api("memory/round", {batch: deck.batch, mode: "quick"});
              await recallCard(round.queue, "quick", deck.batch);
            }));
          } else if (item.action === "explain" || item.action === "independent") {
            actions(details, button(item.action === "explain" ? "打开节点讲解" : "打开节点练习",
              () => item.action === "explain" ? nodeActivity(course.session_id, ability.code)
                : openCourse(course.session_id, undefined, {code: ability.code, goPractice: true})));
          } else if (item.action === "transfer") {
            if (ability.evidence_vector?.D === true) {
              actions(details, button("开始新情境迁移", () =>
                openCourse(course.session_id, ability.code, {optionalTransfer: true})));
            } else details.append(node("p", "先完成延迟复测，再进行新情境迁移。", "line-note"));
          } else {
            actions(details, button("查看课程复测", () => openCourse(course.session_id, ability.code, {retest: true})));
          }
        }
        row.append(details);
      }
      if (ability.latest_node_exam) {
        const exam = ability.latest_node_exam;
        if (!exam.possible) row.append(node("p", "本卷全部题目已作废 · 证据不足", "line-note"));
        else row.append(node("p", "最近节点测评 " + exam.correct + "/" + exam.possible +
          " · " + translate(exam.self_reported_independent === true ? "自报独立" :
            exam.self_reported_independent === false ? "使用过帮助" : "未声明独立完成"), "line-note"));
      }
      list.append(row);
    }
    group.append(list);
    actions(group, button("返回该课程", () => openCourse(course.session_id)));
    result.append(group);
  }
  if (!data.courses.length) result.append(node("p", "发布学习路径后可查看分节点的能力证据。"));
  if (previous.length) actions(result, button("上一页", () =>
    abilityProfile(previous.at(-1), previous.slice(0, -1))));
  if (data.next) actions(result, button("下一页", () => abilityProfile(data.next, [...previous, beforeId])));
}

function versionComparison(data) {
  const panel = section("版本 " + data.older.version + " → " + data.newer.version);
  const names = new Map([...data.older.nodes, ...data.newer.nodes].map(ability => [ability.code, ability.name]));
  for (const [key, label] of [["added", "新增"], ["removed", "移除"], ["changed", "调整"], ["kept", "保留"]]) {
    if (data[key].length) panel.append(node("p", label + " · " + data[key].map(code => names.get(code) || code).join("、")));
  }
  for (const code of data.changed) {
    const older = data.older.nodes.find(item => item.code === code);
    const newer = data.newer.nodes.find(item => item.code === code);
    if (JSON.stringify(older.method_override) !== JSON.stringify(newer.method_override)) {
      panel.append(node("p", names.get(code) + " · 方法 " + (older.method_override?.name || "原计划") +
        " → " + (newer.method_override?.name || "原计划"), "line-note"));
    }
    if (older.lesson_digest !== newer.lesson_digest) {
      panel.append(node("p", names.get(code) + " · 讲解内容有变化", "line-note"));
    }
  }
  for (const item of [data.older, data.newer]) {
    if (item.materials?.length) panel.append(node("p", "版本 " + item.version + " 的引用资料 · " +
      item.materials.map(ref => ref.id + " v" + ref.revision).join("、"), "line-note"));
    const lines = Object.entries(item.checks).map(([band, check]) =>
      band + " " + check.recorded_status + (check.recorded_status !== check.current_status ? " → " + check.current_status : ""));
    if (lines.length) panel.append(node("p", "版本 " + item.version + " 的阶段证据 · " + lines.join("、")));
  }
  return panel;
}


$("#material-library").addEventListener("click", () => perform(() => materialLibrary(), $("#material-library")));

async function materialLibrary(archived = false, beforeId, previous = [], parentBack) {
  const data = await api("library/list", {include_archived: archived, ...(beforeId && {before_id: beforeId})});
  show("学习资料库");
  const returnTo = () => materialLibrary(archived, beforeId, previous);
  actions(result, button("新增资料", () => materialEditor(undefined, returnTo)), button(archived ? "隐藏归档" : "含归档资料",
    () => materialLibrary(!archived)));
  for (const item of data.items) {
    actions(result, button(item.title + " · v" + item.revision + " · " + item.id.slice(-6) + (item.archived ? " · 已归档" : ""),
      async () => materialEditor(await api("library/open", {id: item.id}), returnTo)));
  }
  if (previous.length) actions(result, button("上一页", () =>
    materialLibrary(archived, previous.at(-1), previous.slice(0, -1), parentBack)));
  if (data.next) actions(result, button("下一页", () => materialLibrary(archived, data.next, [...previous, beforeId], parentBack)));
}

function pinnedMaterial(item) {
  return {id: item.id + "-v" + item.revision, filename: (item.title || translate("学习资料")) + " · v" + item.revision,
    content: item.content, ...item.extraction, saved: true, reference: {id: item.id, revision: item.revision}};
}

function materialDraftCopy(draft) {
  const view = section("可复制的未保存修改");
  input("你的未保存标题", view, field => { field.readOnly = true; field.value = draft.title; });
  input("你的未保存草稿", view, field => {
    field.readOnly = true;
    field.rows = 5;
    field.value = draft.content;
  }, "textarea");
  if (draft.base != null) view.append(node("p", translate("版本") + " " + draft.base, "line-note"));
  return view;
}

function watchUnsavedMaterial(field, changed) {
  function warn(event) {
    if (!field.isConnected || !changed()) return;
    event.preventDefault();
    event.returnValue = true;
  }
  function update() {
    if (field.isConnected && changed()) {
      addEventListener("beforeunload", warn);
      observer.observe(result, {childList: true, subtree: true});
    } else {
      removeEventListener("beforeunload", warn);
      observer.disconnect();
    }
  }
  const observer = new MutationObserver(() => {
    if (!field.isConnected) update();
  });
  return update;
}

function materialEditor(item, returnTo = materialLibrary) {
  show(item ? (item.title || "未保存历史标题") + " · v" + item.revision : "新增资料");
  if (item?.extraction?.truncated) result.append(node("p", "此版本保存的是前 3000 字摘录。", "line-note"));
  if (item?.extraction?.page_limit) result.append(node("p", "此版本资料仅来自 PDF 前 12 页以内。", "line-note"));
  addExtractionNotices(result, item?.extraction || {});
  if (!item?.extraction?.warnings?.includes("word_formula_partial") && item?.content.includes("〔Word 公式未完整提取〕")) {
    result.append(node("p", "部分 Word 公式无法完整提取，请对照原文件。", "line-note"));
  }
  const historical = item && item.revision !== item.current_revision;
  const draftId = item?.id || "new";
  const key = state.sessionKey && state.sessionKey + ":material-edit:" + draftId;
  const draft = draftCache.read(key);
  if (item?.archived || historical) {
    result.append(node("p", item.content, "answer"));
    if (item.archived && !historical && draft) {
      result.append(materialDraftCopy(draft));
      actions(result, button("放弃此冲突草稿", () => {
        if (confirm(translate("放弃未保存的资料草稿？"))) {
          draftCache.write(key, null);
          materialEditor(item, returnTo);
        }
      }));
    }
  } else {
    const title = input("资料名称", result, field => {field.value = item?.title || ""; field.maxLength = 120;});
    const content = input("资料正文", result, field => {
      field.value = item?.content || "";
      field.maxLength = 3000;
      field.classList.add("material-edit");
    }, "textarea");
    const contentChanged = () => content.value !== (item?.content || "").replace(/\r\n?/g, "\n");
    const changed = () => title.value !== (item?.title || "") || contentChanged();
    const updateLeaveGuard = watchUnsavedMaterial(content, changed);
    const extraction = item?.extraction;
    let replaceAll;
    if (extraction?.truncated || extraction?.page_limit || extraction?.warnings?.length) {
      replaceAll = input("正文已完整替换，不再沿用原文件的提取提示", result, field => {
        field.type = "checkbox";
        field.disabled = !contentChanged();
      });
    }
    let unresolved = Boolean(draft && draft.base !== item?.revision);
    const storeDraft = () => {
      updateLeaveGuard();
      return draftCache.write(key, changed()
        ? {title: title.value, content: content.value, base: item?.revision} : null, {urgent: true});
    };
    const conflict = node("div");
    const count = node("p", "", "line-note");
    const updateCount = () => { count.textContent = content.value.length + " / 3000"; };
    const updateReplacement = () => {
      if (!replaceAll) return;
      replaceAll.disabled = !contentChanged();
      if (replaceAll.disabled) replaceAll.checked = false;
    };
    const showConflict = copy => {
      conflict.replaceChildren(node("p", "资料已有新版本。当前版本和你的草稿分别保留。"));
      conflict.append(materialDraftCopy(copy));
      title.readOnly = content.readOnly = true;
      actions(conflict, button("把草稿载入编辑器", () => {
        if (changed() && !confirm(translate("用先前的草稿替换编辑器中的文字？"))) return;
        title.value = copy.title;
        content.value = copy.content;
        title.readOnly = content.readOnly = false;
        unresolved = false;
        conflict.replaceChildren();
        storeDraft();
        updateCount();
        updateReplacement();
      }), button("放弃此冲突草稿", () => {
        if (!confirm(translate("放弃未保存的资料草稿？"))) return;
        draftCache.write(key, null);
        title.readOnly = content.readOnly = false;
        unresolved = false;
        conflict.replaceChildren();
      }));
    };
    if (unresolved) showConflict(draft);
    else if (draft) {
      title.value = draft.title;
      content.value = draft.content;
      result.append(node("p", "已恢复未保存的资料草稿。", "line-note"));
    }
    updateCount();
    updateReplacement();
    updateLeaveGuard();
    result.append(count, conflict);
    title.addEventListener("input", () => { if (!unresolved) storeDraft(); });
    content.addEventListener("input", () => {
      if (!unresolved) storeDraft();
      updateCount();
      updateReplacement();
    });
    actions(result, button("保存资料", async () => {
      if (unresolved) throw new Error(translate("请先处理与新版本冲突的草稿。"));
      if (item && !changed()) return returnTo();
      title.readOnly = content.readOnly = true;
      try {
        await api("library/save", {title: title.value.trim(), content: content.value,
          ...(item && {id: item.id, base_revision: item.revision}),
          ...(replaceAll?.checked && {full_replacement: true})});
        draftCache.write(key, null);
        await returnTo();
      } catch (error) {
        if (item && error.code === "E_CONFLICT") {
          await storeDraft();
          return materialEditor(await api("library/open", {id: item.id}), returnTo);
        }
        throw error;
      } finally {
        title.readOnly = content.readOnly = false;
      }
    }), button("放弃未保存的修改", () => {
      if (!changed() || !confirm(translate("放弃未保存的资料草稿？"))) return;
      draftCache.write(key, null);
      materialEditor(item, returnTo);
    }));
  }
  if (item) actions(result, button("从此版本制卡", () => memoryDesk(item.content,
    {material_id: item.id, material_revision: item.revision, title: item.title})),
    button("查看资料版本", () => materialVersions(item.id, returnTo)));
  if (item && !item.archived) actions(result, button("用此版本提问", () =>
    showHome([pinnedMaterial(item)], {append: true})));
  let comparison;
  if (historical && !item.archived) actions(result, button("与当前版本比较", async () => {
    const current = await api("library/open", {id: item.id});
    comparison?.remove();
    comparison = section("比较资料版本");
    result.append(comparison);
    for (const version of [current, item]) {
      const view = section(translate("版本") + " " + version.revision + " · " + (version.title || ""));
      view.append(inquiryText(version.content, "answer", undefined, {compactSteps: false}));
      comparison.append(view);
    }
    actions(comparison, button("恢复为新版本", async () => {
      if (!confirm(translate("将此历史版本设为当前版本？其他版本仍会保留。"))) return;
      await api("library/save", {id: item.id, base_revision: current.revision, title: item.title || current.title,
        content: item.content, ...(item.extraction && {extraction: item.extraction})});
      await materialEditor(await api("library/detail", {id: item.id}), returnTo);
    }, true));
    comparison.scrollIntoView({block: "nearest"});
  }));
  if (item && !historical) actions(result, button(item.archived ? "恢复资料" : "归档资料", async () => {
    if (!item.archived && !confirm(translate("归档这份资料？可以从归档列表恢复。"))) return;
    await api("library/archive", {id: item.id, archive: !item.archived});
    await returnTo();
  }));
  actions(result, button("返回资料库", returnTo));
}

async function materialVersions(id, returnTo = materialLibrary) {
  const data = await api("library/versions", {id});
  show("资料历史版本");
  for (const entry of data.versions) {
    actions(result, button("v" + entry.revision + " · " + (entry.title || "未保存历史标题"),
      async () => materialEditor(await api("library/open", {id, revision: entry.revision}), returnTo)));
  }
  actions(result, button("返回资料库", returnTo));
}

async function learningPreferences() {
  const current = await api("profile/preferences");
  show("课程学习偏好");
  const style = selection("学习方式", result, [["balanced", "均衡"], ["examples", "多举例"],
    ["practice", "多实践"], ["theory", "多推导"]]);
  style.value = current.style;
  const minutes = input("单次学习分钟（可选）", result, field => {
    field.type = "number"; field.min = "5"; field.max = "240"; field.value = current.minutes ?? "";
  });
  actions(result, button("保存偏好", async () => {
    if (!minutes.checkValidity()) {
      minutes.focus();
      throw new Error(translate("单次学习时长须为 5 到 240 分钟的整数。"));
    }
    await api("profile/preference_save", {style: style.value, ...(minutes.value && {minutes: Number(minutes.value)})});
    await abilityProfile();
  }), button("返回能力档案", () => abilityProfile()));
}
