"use strict";

$("#knowledge-network").addEventListener("click", () => perform(() => knowledgeNetwork(), $("#knowledge-network")));
$("#ability-profile").addEventListener("click", () => perform(() => abilityProfile(), $("#ability-profile")));

const relationLabels = {followup: "追问", explanation: "解释", prerequisite: "先修", counterexample: "反例", application: "应用"};

async function knowledgeNetwork(parentId, beforeId, archived = false, query = "") {
  const data = await api("network/list", {...(parentId && {parent_id: parentId}),
    ...(beforeId && {before_id: beforeId}), include_archived: archived, ...(query && {query})});
  show(parentId ? "探索分支" : "知识网络");
  const search = input("搜索问题或回答", result, field => {field.value = query; field.maxLength = 200;});
  actions(result, button("搜索", () => knowledgeNetwork(parentId, undefined, archived, search.value.trim())));
  if (!data.nodes.length) result.append(node("p", query ? "未找到匹配的知识记录。" : "还没有知识记录。", "line-note"));
  for (const entry of data.nodes) {
    actions(result, button((relationLabels[entry.relation] ? relationLabels[entry.relation] + " · " : "") + entry.question + (entry.archived ? " · 已归档" : ""), () => knowledgeDetail(entry.id)));
  }
  if (data.next) actions(result, button("下一页", () => knowledgeNetwork(parentId, data.next, archived, query)));
  if (parentId) actions(result, button("返回父知识", () => knowledgeDetail(parentId)));
  actions(result, button(archived ? "隐藏归档" : "含归档记录", () => knowledgeNetwork(parentId, undefined, !archived, query)));
}

async function knowledgeDetail(id) {
  const data = await api("network/detail", {id});
  const note = data.note;
  drawInquiry(note.question, note.answer, note.id);
  const links = section("知识关联");
  if (note.parent_id) actions(links, button("来源 · " + (relationLabels[note.relation] || "追问"), () => knowledgeDetail(note.parent_id)));
  if (note.memory_basis) {
    const basis = note.memory_basis;
    links.append(node("p", "参考卡片 v" + basis.revision + " · " + basis.front +
      (basis.current ? "" : " · 历史版本"), "line-note"));
  } else if (note.memory_id) {
    links.append(node("p", "旧记录未保存卡片版本", "line-note"));
  }
  if (note.generation) links.append(node("p", "生成模型 · " + note.generation.model, "line-note"));
  actions(links, button("查看探索分支", () => knowledgeNetwork(note.id)),
    button("返回知识网络", () => knowledgeNetwork()));
  for (const course of data.courses) actions(links, button("课程 · " + course.title, () => openCourse(course.id)));
  for (const card of data.memory) actions(links, button("记忆 · " + card.front, () => memoryDesk("", {}, card.batch)));
  actions(links, button(note.archived ? "恢复知识记录" : "归档知识记录", async () => {
    await api("network/archive", {id, archive: !note.archived});
    await knowledgeNetwork();
  }));
  result.append(links);
}

async function abilityProfile(beforeId) {
  const data = await api("profile/abilities", beforeId ? {before_id: beforeId} : {});
  show("个人能力档案");
  const labels = {unassessed: "未评估", initial: "初步证据", independent: "可独立作答",
    delayed: "延迟复测通过", transfer: "新情境迁移通过"};
  for (const course of data.courses) {
    const group = section(course.title);
    if (course.self_report.subjects.length) group.append(node("p", "自述学习方向 · " + course.self_report.subjects.join("、")));
    group.append(node("p", "实践观察 " + course.observations + " 条", "line-note"));
    const list = node("ul");
    for (const ability of course.nodes) {
      const proof = ability.professional_evidence;
      const label = labels[ability.status] || ability.status;
      const evidence = proof ? " · 专业复核 " + new Date(proof.verified_at).toLocaleDateString() :
        ability.independent_tasks ? " · 独立作答 " + ability.independent_tasks + " 道" : "";
      list.append(node("li", ability.title + " · " + label + evidence));
    }
    group.append(list);
    actions(group, button("返回该课程", () => openCourse(course.session_id)));
    result.append(group);
  }
  if (!data.courses.length) result.append(node("p", "发布学习路径后可查看分节点的能力证据。"));
  if (data.next) actions(result, button("下一页", () => abilityProfile(data.next)));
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
    const lines = Object.entries(item.checks).map(([band, check]) =>
      band + " " + check.recorded_status + (check.recorded_status !== check.current_status ? " → " + check.current_status : ""));
    if (lines.length) panel.append(node("p", "版本 " + item.version + " 的阶段证据 · " + lines.join("、")));
  }
  return panel;
}
