"use strict";

$("#agenda").addEventListener("click", () => perform(todayDesk, $("#agenda")));
$("#memory-desk").addEventListener("click", () => perform(() => memoryDesk(), $("#memory-desk")));
$("#practice-desk").addEventListener("click", () => perform(() => practiceDesk(), $("#practice-desk")));

function offset(now = new Date()) {
  const timezone = state.profile?.timezone;
  if (timezone) {
    const timezoneName = new Intl.DateTimeFormat("en", {timeZone: timezone, timeZoneName: "longOffset"})
      .formatToParts(now).find(part => part.type === "timeZoneName")?.value;
    if (timezoneName === "GMT") return 0;
    const match = timezoneName?.match(/^GMT([+-])(\d{2}):(\d{2})$/);
    if (match) return (match[1] === "-" ? -1 : 1) * (Number(match[2]) * 60 + Number(match[3]));
  }
  return -now.getTimezoneOffset();
}

function wallCandidates(day, clock, dayShift = 0) {
  const scalar = Date.parse(day + "T" + clock + "Z") + dayShift * 86_400_000;
  const possibleOffsets = new Set([-86_400_000, 0, 86_400_000].map(delta => offset(new Date(scalar + delta))));
  const matches = [...possibleOffsets].map(minutes => new Date(scalar - minutes * 60_000))
    .filter(candidate => candidate.getTime() + offset(candidate) * 60_000 === scalar).sort((a, b) => a - b);
  return {matches, scalar, possibleOffsets};
}

function accountWallTime(day, clock, dayShift = 0, preferLater = false, rollForward = false) {
  const {matches, scalar, possibleOffsets} = wallCandidates(day, clock, dayShift);
  if (!matches.length) {
    if (rollForward) {
      // Move ahead by the size of the actual jump, preserving minutes and seconds.
      const options = [...possibleOffsets].map(n => new Date(scalar - n * 60_000))
        .filter(d => d.getTime() + offset(d) * 60_000 > scalar).sort((a, b) => a - b);
      if (options.length) return options[0];
    }
    throw new Error(translate("这个当地时间不存在，请换一个日期。"));
  }
  return matches[preferLater ? matches.length - 1 : 0];
}

function input(label, host, configure = () => {}, tag = "input") {
  const wrap = node("label", label);
  const field = node(tag);
  configure(field);
  wrap.append(field);
  host.append(wrap);
  return field;
}

function selection(label, host, options) {
  return input(label, host, field => {
    for (const [value, title] of options) {
      const option = node("option", title);
      option.value = value;
      field.append(option);
    }
  }, "select");
}

function cardLines(text, defaultKind = "front_back") {
  return text.split(/\r?\n/).flatMap((line, index) => {
    if (!line.trim()) return [];
    const columns = line.split("\t").map(value => value.trim());
    const [front, back, kind, tag = "", hint = ""] = columns;
    if (!front || !back || columns.length > 5) {
      throw new Error(translate("第 {N} 行需要用 Tab 分隔问题和答案。").replace("{N}", index + 1));
    }
    const names = {"常规": "front_back", "双向": "bidirectional", "开放回忆": "open", "填空": "cloze",
      "严格": "strict", front_back: "front_back", bidirectional: "bidirectional", open: "open", cloze: "cloze", strict: "strict"};
    if (kind && !Object.hasOwn(names, kind)) {
      throw new Error(translate("第 {N} 行的类型须为常规、填空、双向、开放回忆或严格。").replace("{N}", index + 1));
    }
    return [{front, back, kind: kind ? names[kind] : defaultKind, tag, hint}];
  });
}

async function memoryDesk(seed = "", anchor = {}, batch, focusId) {
  let current = batch;
  const items = await api("memory/items", {});
  show("记忆工作台");
  const panel = section("导入记忆项");
  const title = input("记忆主题", panel, field => {field.value = anchor.title || (seed ? "资料记忆卡" : "主动回忆");});
  const material = input("粘贴资料或卡片", panel, field => {field.value = seed; field.rows = 6;}, "textarea");
  const count = input("候选数量", panel, field => {field.type = "number"; field.min = "1"; field.max = "50"; field.value = "20";});
  const confirmation = input("待确认的卡片", panel, field => {field.rows = 5;
    field.dataset.studyPlaceholder = "每行：问题 [Tab] 答案 [Tab] 类型 [Tab] 分组 [Tab] 提示";
    field.placeholder = translate(field.dataset.studyPlaceholder);}, "textarea");
  const matching = selection("默认答案匹配", panel, [["front_back", "常规"], ["strict", "区分大小写和符号（标识符、公式）"]]);
  if (anchor.material_id || anchor.session_id || anchor.knowledge_id) {
    panel.append(node("p", translate("本次导入将关联打开的来源。"), "line-note"));
  }
  const importError = node("p", "", "line-note");
  importError.setAttribute("role", "alert");
  panel.append(importError);
  const anchorId = [anchor.session_id, anchor.node_code, anchor.material_id, anchor.material_revision].filter(Boolean).join(":");
  const clearImport = !seed || anchorId
    ? practiceDraft("card-import:" + anchorId, {title, material, count, confirmation, matching})
    : () => {};
  panel.append(node("p", "录入草稿随当前标签页的隐私设置保留。", "line-note"));
  const candidates = node("section");
  let extractedFrom = null;
  material.addEventListener("input", () => candidates.replaceChildren());
  panel.append(candidates);
  actions(panel, button("从资料提取候选卡", async () => {
    const sourceText = material.value.trim();
    const reply = await api("memory/extract", {material: sourceText, count: Number(count.value)});
    if (material.value.trim() !== sourceText) return;
    const lines = reply.cards.map(card => [card.front, card.back, card.kind, card.tag, card.hint]
      .map(value => value.replace(/\s+/g, " ")).join("\t")).join("\n");
    candidates.replaceChildren(node("h3", "候选记忆卡"), inquiryText(lines));
    const apply = append => {
      if (material.value.trim() !== sourceText) return;
      extractedFrom = sourceText;
      confirmation.value = append ? [confirmation.value, lines].filter(Boolean).join("\n") : lines;
      confirmation.dispatchEvent(new Event("input", {bubbles: true}));
      candidates.replaceChildren();
    };
    actions(candidates, button("追加候选", () => apply(true)), button("替换现有编辑", () => {
      if (!confirmation.value.trim() || confirm(translate("用新候选替换已编辑的卡片？"))) apply(false);
    }));
  }), button("确认导入", async () => {
    importError.textContent = "";
    let cards;
    const sourceField = confirmation.value ? confirmation : material;
    try {
      cards = cardLines(sourceField.value, matching.value);
      if (!cards.length) throw new Error(translate("请至少填写一张卡片。"));
    } catch (error) {
      importError.textContent = error.message;
      importError.scrollIntoView({block: "nearest"});
      return;
    }
    if (confirmation.value && extractedFrom !== null && material.value.trim() !== extractedFrom &&
        !confirm(translate("资料已变更，仍要导入从上一份资料提取的卡片吗？"))) return;
    const preview = await api("memory/preview_import", {cards});
    if (preview.duplicates.length) {
      const links = preview.duplicates.map(({line, same_as}) => line + " → " + same_as).join(", ");
      if (!confirm(translate("重复卡只导入一次，是否继续？") + " · " + preview.effective + " / " + cards.length +
          "\n" + translate("等值卡片序号") + " · " + links)) return;
    }
    const {title: _sourceTitle, ...sourceIds} = anchor;
    const pack = await api("memory/import", {...sourceIds, material_label: title.value.trim(), title: title.value.trim(), cards});
    clearImport();
    await memoryDesk("", {}, pack.batch);
    labelText(status, translate("有效记忆卡") + " · " + pack.imported + "/" + cards.length);
  }, true));
  result.append(panel);
  const recall = section("主动回忆");
  if (savedRound()) actions(recall, button("继续本轮回忆", resumeRecall));
  const eligibleDecks = new Map(items.items.filter(card => card.state === "quick" || card.state === "active")
    .map(card => [card.batch, card.title + " · " + card.batch.slice(-6)]));
  if (current && !eligibleDecks.has(current)) current = undefined;
  const deck = selection("学习范围", recall, [["", "全部记忆项"], ...eligibleDecks]);
  deck.value = current || "";
  deck.addEventListener("change", () => {current = deck.value || undefined;});
  const maxCards = input("本轮项目上限", recall, field => {field.type = "number"; field.min = "1"; field.max = "200"; field.value = "50";});
  const start = (mode, label) => button(label, async () => {
    if (!maxCards.value || !maxCards.checkValidity()) {
      maxCards.focus();
      throw new Error(translate("回忆题量须为 1 到 200 的整数。"));
    }
    const query = {...(current && {batch: current}), mode};
    const reply = await api("memory/round", query);
    if (!reply.queue.length) throw new Error(translate("当前范围没有可开始此模式的记忆项。"));
    await recallCard(reply.queue.slice(0, Number(maxCards.value)), mode, current);
  });
  actions(recall, start("quick", "初学与主动回忆"), start("missed", "重练错项"),
    start("reinforce", "补练辅助及证据不足项"), start("test", "乱序测试"), start("long", "复习到期项"), button("查看回忆结果", () => memoryResults(current)));
  result.append(recall);
  const list = section("管理记忆项");
  let focusedSummary;
  for (const card of items.items) {
    const entry = node("details");
    const summary = node("summary", card.front + (card.tag ? " · " + card.tag : ""));
    entry.append(summary);
    if (card.id === focusId) {
      entry.open = true;
      focusedSummary = summary;
    }
    if (card.state === "archived") {
      entry.querySelector("summary").append(" · " + translate("已归档"));
      if (!card.merged_into) actions(entry, button("恢复记忆卡", async () => {
        await api("memory/change", {id: card.id, action: "restore"});
        await memoryDesk("", {}, current);
      }));
      list.append(entry);
      continue;
    }
    if (card.source.session_id) actions(entry, button("返回来源学习节点", () => card.source.node_code ? nodeActivity(card.source.session_id, card.source.node_code, card.source.path_id)
      : openCourse(card.source.session_id)));
    if (card.source.knowledge_id) actions(entry, button("查看原始知识", () => knowledgeDetail(card.source.knowledge_id)));
    if (card.source.material_id) actions(entry, button("查看原始资料", async () => materialEditor(
      await api("library/open", {id: card.source.material_id, revision: card.source.material_revision}))));
    actions(entry, button("深化理解", () => answer("请用一个新例子解释：" + card.front, {memory_id: card.id})));
    const cardAction = (action, label, data = {}) => button(label, async () => {
      if (action === "archive" && !confirm(translate("归档这张卡？可以从管理列表恢复。"))) return;
      await api("memory/change", {id: card.id, action, ...data});
      await memoryDesk("", {}, current);
    });
    const until = input("保持至（可选）", entry, field => {field.type = "date";});
    if (card.state === "quick") actions(entry, button("纳入长期复习", async () => {
      await api("memory/change", {id: card.id, action: "promote",
        ...(until.value && {until: accountWallTime(until.value, "23:59:59", 0, true).toISOString()})});
      await memoryDesk("", {}, current);
    }));
    if (card.state === "active") actions(entry, cardAction("pause", "暂停"));
    if (card.state === "paused") actions(entry, button("恢复", async () => {
      await api("memory/change", {id: card.id, action: "resume",
        ...(until.value && {until: accountWallTime(until.value, "23:59:59", 0, true).toISOString()})});
      await memoryDesk("", {}, current);
    }));
    const front = input("新问题", entry, field => {field.rows = 3; field.value = card.front;}, "textarea");
    const back = input("新答案（留空保留旧答案）", entry);
    const kind = selection("记忆类型", entry, [["front_back", "常规"], ["strict", "严格匹配"], ["cloze", "填空"],
      ["bidirectional", "双向"], ["open", "开放回忆"]]);
    kind.value = card.kind;
    const merge = node("details");
    merge.append(node("summary", "选择要合并的重复项"));
    const duplicate = selection("并入的重复项", merge, [["", "选择"]]);
    duplicate.disabled = true;
    const mergeStatus = node("p", "", "line-note");
    mergeStatus.setAttribute("role", "status");
    merge.append(mergeStatus);
    let loaded = false;
    merge.addEventListener("toggle", () => {
      if (!merge.open || loaded) return;
      perform(async () => {
        const candidates = await api("memory/merge_candidates", {id: card.id});
        if (loaded) return;
        loaded = true;
        for (const other of candidates.items) {
          const option = node("option", other.front + " · " + other.title + " · v" + other.revision + " · " + other.id.slice(-6));
          option.value = other.id;
          duplicate.append(option);
        }
        duplicate.disabled = !candidates.items.length;
        if (duplicate.disabled) mergeStatus.textContent = translate("没有找到内容一致的其他卡片。");
      });
    });
    actions(merge, button("合并重复项", async () => {
      if (!duplicate.value) {
        mergeStatus.textContent = translate("请先选择要并入的卡片。");
        return;
      }
      await api("memory/change", {id: card.id, action: "merge", other_id: duplicate.value});
      await memoryDesk("", {}, current);
    }));
    entry.append(merge);
    actions(entry, button("另存内容修订", async () => {
      await api("memory/change", {id: card.id, action: "edit", base_revision: card.revision, front: front.value,
        ...(back.value.trim() && {back: back.value}), kind: kind.value});
      await memoryDesk("", {}, current);
    }), cardAction("archive", "归档"));
    list.append(entry);
  }
  result.append(list);
  if (focusedSummary) {
    focusedSummary.focus({preventScroll: true});
    focusedSummary.scrollIntoView({block: "center"});
  }
}

async function memoryResults(batch, round) {
  const data = await api("memory/stats", batch ? {batch} : {});
  show("回忆结果");
  if (round) {
    const scored = round.results.filter(verdict => ["correct", "miss"].includes(verdict));
    const pending = round.results.filter(verdict => verdict === "pending").length;
    result.append(node("h3", "本轮回忆"), node("p", scored.length ? scored.filter(verdict => verdict === "correct").length +
      " / " + scored.length : "暂未判分"),
      ...(pending ? [node("p", translate("等待复核") + " · " + pending, "line-note")] : []),
      node("p", translate("已处理") + " · " + round.results.length + " / " + round.total, "line-note"),
      ...(round.results.includes("unavailable") ? [node("p", translate("失效后跳过") + " · " +
        round.results.filter(verdict => verdict === "unavailable").length, "line-note")] : []),
      node("h3", "累计回忆统计"));
  }
  result.append(node("p", translate("已覆盖") + " " + data.covered + " / " + data.total + " · " +
    translate("未覆盖") + " " + data.uncovered));
  result.append(node("p", translate("独立测过") + " " + data.independent_coverage + " / " + data.total));
  result.append(node("p", "保持率基于本工作区已记录的知识接触。", "line-note"));
  for (const [key, label] of [["immediate", "即时独立回忆"], ["first_recall", "首次独立回忆"],
    ["24h", "24 小时至 7 天"], ["7d", "7 至 30 天"], ["30d", "30 至 90 天"], ["90d", "90 天以上"]]) {
    const item = data[key];
    result.append(node("p", translate(label) + " · " + (item.measured ? item.correct + " / " + item.measured : translate("暂无实测"))));
  }
  result.append(node("p", "预测保持率 · 暂无估计", "line-note"));
  if (data.merged_historical_events) result.append(node("p", "旧版本或合并来源的记录保留在历史，保持率按当前卡片计算。",
    "line-note"));
  if (data.legacy_timed_records) result.append(node("p", "有 " + data.legacy_timed_records +
    " 条历史记录保留原间隔口径，未纳入当前保持率。", "line-note"));
  if (data.archived_current_events) result.append(node("p", translate("已归档卡片的回忆记录") + " · " + data.archived_current_events, "line-note"));
  for (const [index, event] of data.pending_reviews.entries()) {
    const review = section(translate("待评阅的回忆") + " " + (index + 1));
    const details = node("div");
    const reviseRound = verdict => {
      const n = round?.eventIds?.indexOf(event.id) ?? -1;
      if (n >= 0 && verdict !== "pending") round.results[n] = verdict;
      return round;
    };
    actions(review, button("查看已提交的回忆和参考答案", async () => {
      const detail = await api("memory/review_details", {event_id: event.id});
      details.replaceChildren(node("p", detail.prompt), node("p", translate("你的答案") + " · " + detail.submitted),
        node("p", translate("参考答案") + " · " + detail.reference));
    }), button("请模型复核", async () => {
      const outcome = await api("memory/model_review", {event_id: event.id});
      await followReviewedRecall(outcome, batch, reviseRound(outcome.verdict));
    }), button("手动作答核对：正确", async () => {
      await api("memory/manual_review", {event_id: event.id, verdict: "correct"});
      await memoryResults(batch, reviseRound("correct"));
    }), button("手动作答核对：未通过", async () => {
      const outcome = await api("memory/manual_review", {event_id: event.id, verdict: "miss"});
      await followReviewedRecall(outcome, batch, reviseRound("miss"));
    }), button("证据不足，安排补练", async () => {
      await api("memory/manual_review", {event_id: event.id, verdict: "inconclusive"});
      await memoryResults(batch, reviseRound("inconclusive"));
    }));
    review.append(details);
    result.append(review);
  }
  const history = node("details");
  history.append(node("summary", "查看回忆历史"));
  const labels = {correct: "答对", miss: "未通过", assisted: "使用了帮助", skipped: "已跳过", pending: "等待复核",
    inconclusive: "证据不足", superseded: "已结束或替代"};
  const recorded = data.events.filter(event => event.verdict);
  history.append(node("p", "最多显示最近 300 条回忆记录，包括旧版本与合并来源。", "line-note"));
  if (!recorded.length) history.append(node("p", "暂无回忆记录。", "line-note"));
  const entries = node("ul");
  for (const event of recorded.toReversed()) {
    const card = data.event_labels?.[event.item_id];
    const flags = [card?.merged ? "已合并来源" : card?.archived ? "已归档" : "",
      event.revision !== card?.current_revision ? "旧版本" : ""].filter(Boolean).map(translate);
    entries.append(node("li", [card?.title, event.item_id.slice(-6), "v" + event.revision,
      translate(labels[event.verdict] || event.verdict),
      formatAccountTime(event.submitted_at || event.started_at), ...flags].filter(Boolean).join(" · ")));
  }
  history.append(entries);
  result.append(history);
  actions(result, button("返回记忆工作台", () => memoryDesk("", {}, batch)));
}

async function followReviewedRecall(outcome, batch, round) {
  await memoryResults(batch, round);
  const source = outcome.supplemental_learning;
  if (!source) return;
  const next = section("补充学习");
  if (source.knowledge_id) actions(next, button("复看原知识", () => knowledgeDetail(source.knowledge_id)));
  if (source.session_id) actions(next, button("回原课补练", () => openCourse(source.session_id)));
  result.prepend(next);
}

function recallStorageKey() { return state.sessionKey && state.sessionKey + ":recall"; }
function savedRound() {
  const key = recallStorageKey();
  if (!key) return null;
  const stored = tabStorage.json(key);
  if (!stored?.expires || stored.expires <= Date.now()) {
    tabStorage.removeItem(key);
    return null;
  }
  return {...stored, answer: draftCache.read(key + ":answer") || ""};
}
function persistRound(round) {
  const key = recallStorageKey();
  if (!key) return;
  const {id, queue, mode, batch, total, results, answer, eventIds, openEvent} = round;
  tabStorage.setItem(key, JSON.stringify({id, mode, batch, total, results, eventIds, openEvent, expires: Date.now() + draftLifetime,
    queue: queue.map(card => ({id: card.key || card.id, direction: card.direction, revision: card.revision}))}));
  draftCache.write(key + ":answer", answer || null);
}
function resumeRecall() {
  const round = savedRound();
  return round ? recallCard(round.queue, round.mode, round.batch, round) : memoryDesk();
}
async function recallCard(queue, mode, batch, saved) {
  const round = saved || {id: crypto.randomUUID(), queue, mode, batch, total: queue.length, results: [], answer: ""};
  const finish = async () => {
    if (round.openEvent) await api("memory/recall", {event_id: round.openEvent, action: "abandon"});
    const key = recallStorageKey();
    if (key) {
      tabStorage.removeItem(key);
      draftCache.write(key + ":answer", null);
    }
    rememberActivity({type: "home"});
    return memoryResults(batch, round);
  };
  if (!round.queue.length) return finish();
  persistRound(round);
  rememberActivity({type: "recall"});
  const [card, ...remaining] = round.queue;
  const key = "recall-" + round.id + "-" + round.results.length;
  const skipUnavailable = () => {
    round.queue = remaining;
    round.results.push("unavailable");
    round.answer = "";
    round.openEvent = undefined;
    persistRound(round);
    show("该记忆项已不可回忆");
    result.append(node("p", "已跳过此项，先前成绩保留。", "line-note"));
    actions(result, button("继续", () => recallCard(remaining, mode, batch, round), true),
      button("结束本轮", finish));
  };
  let started;
  try {
    started = round.openEvent
      ? await api("memory/current_recall", {event_id: round.openEvent})
      : await api("memory/start", {id: card.key || card.id, direction: card.direction, revision: card.revision,
        mode, timezone_offset: offset()}, undefined, key + "-start");
  } catch (error) {
    if (error.code === "E_RECALL_UNAVAILABLE") return skipUnavailable();
    throw error;
  }
  if (started.status === "pending_review") return skipUnavailable();
  round.openEvent = started.event_id;
  persistRound(round);
  show(translate("主动回忆") + " " + (round.total - remaining.length) + " / " + round.total);
  if (started.card_label) result.append(node("p", started.card_label, "line-note"));
  result.append(node("p", started.prompt));
  const answer = input("你的答案", result, field => {field.rows = 3; field.value = round.answer;}, "textarea");
  answer.addEventListener("input", () => { round.answer = answer.value; persistRound(round); });
  const help = {hint: "这次回忆已使用提示。", reveal: "这次回忆已查看答案。"};
  const feedback = node("p", help[started.assistance] || "", "line-note");
  result.append(feedback);
  const event = {event_id: started.event_id};
  const next = () => recallCard(round.queue, mode, batch, round);
  if (started.mode && started.mode !== mode) {
    result.append(node("p", "继续这项尚未提交的回忆。", "line-note"));
  }
  const explanation = {correct: "独立答对", miss: "本次未通过", assisted: "已记录使用提示或查看答案",
    skipped: "已跳过", pending: "等待复核"};
  async function submit(action) {
    if (action === "submit" && !answer.value.trim()) {
      answer.focus();
      throw new Error(translate("请填写回忆答案，或明确选择跳过"));
    }
    let data;
    try {
      data = await api("memory/recall", {...event, action, answer: answer.value}, undefined, key + "-" + action);
    } catch (error) {
      if (error.code === "E_RECALL_UNAVAILABLE") return skipUnavailable();
      throw error;
    }
    round.results.push(data.verdict);
    (round.eventIds ||= [])[round.results.length - 1] = event.event_id;
    round.queue = remaining;
    round.answer = "";
    round.openEvent = undefined;
    persistRound(round);
    answer.readOnly = true;
    feedback.textContent = translate(data.recent_answer_exposure && data.verdict === "assisted" ? "近期已查看答案，本次不计独立回忆" : explanation[data.verdict]) + (data.answer ? " · " + translate("参考答案") + " " + data.answer : "");
    toolbar.replaceChildren();
    actions(toolbar, button("继续", next, true), button("结束本轮", finish));
    const source = data.supplemental_learning;
    if (source?.knowledge_id) actions(toolbar, button("复看原知识", () => knowledgeDetail(source.knowledge_id)));
    if (source?.session_id) actions(toolbar, button("回原课补练", () => openCourse(source.session_id)));
  }
  const toolbar = node("div");
  result.append(toolbar);
  actions(toolbar, button("提交回忆", () => submit("submit"), true), button("显示提示", async () => {
    try {
      const data = await api("memory/recall", {...event, action: "hint"});
      feedback.textContent = data.hint ? translate(help.hint) + " " + data.hint : translate("此项暂未设置提示。");
    } catch (error) {
      if (error.code !== "E_RECALL_UNAVAILABLE") throw error;
      return skipUnavailable();
    }
  }), button("显示答案", async () => {
    try {
      const data = await api("memory/recall", {...event, action: "reveal"});
      feedback.textContent = translate(help.reveal) + " " + data.answer;
    } catch (error) {
      if (error.code !== "E_RECALL_UNAVAILABLE") throw error;
      return skipUnavailable();
    }
  }), button("跳过", () => submit("skip")), button("结束本轮", finish));
}

function planEditor(host, send, options = [], context, scopeId, initialFields = {}) {
  const goal = input("周期目标或调整说明", host);
  const firstDay = input("首个任务日期", host, field => {field.type = "date";});
  const lines = input("每天的实践任务（每行一项）", host, field => {field.rows = 4;}, "textarea");
  const minutes = input("每项预计分钟", host, field => {field.type = "number"; field.min = "1"; field.max = "1440"; field.value = "15";});
  const rest = input("休息与停止条件", host, field => {field.value = translate("根据实际状态安排休息，必要时取消");});
  const addedFrom = document.createElement("input");
  addedFrom.type = "hidden";
  const draftFields = {...initialFields, goal, firstDay, lines, minutes, rest, addedFrom};
  const preview = node("section");
  let basis;
  const signature = () => JSON.stringify([goal.value.trim(), context?.().domain.trim()]);
  const stale = () => {
    if (basis && basis !== signature()) {
      preview.replaceChildren(node("p", "目标或领域已变更，请重新生成候选。", "line-note"));
      return true;
    }
    return false;
  };
  host.closest("section")?.addEventListener("input", stale);
  goal.addEventListener("input", stale);
  if (context) actions(host, button("生成候选待办", async () => {
    if (!goal.value.trim()) { goal.focus(); throw new Error("请填写周期目标"); }
    const scope = context();
    if (!scope.domain.trim()) throw new Error("请填写实践领域");
    const requested = signature();
    const draft = await api("practice/suggest", {...scope, goal: goal.value.trim(), count: 5, language: studyLocale});
    basis = requested;
    if (stale()) return;
    preview.replaceChildren(node("h3", "候选待办"));
    const list = node("ol");
    for (const title of draft.tasks) list.append(node("li", translate(title)));
    preview.append(list);
    if (draft.origin === "observation_template") {
      preview.append(node("p", "这些是通用观察建议。采用前请核对是否符合你的目标。", "line-note"));
    }
    const apply = append => {
      if (stale()) return;
      const generated = draft.tasks.map(translate).join("\n");
      if (!append && lines.value.trim() && !confirm(translate("用候选待办替换当前手写内容？"))) return;
      lines.value = append ? [lines.value.trimEnd(), generated].filter(Boolean).join("\n") : generated;
      addedFrom.value = basis;
      lines.dispatchEvent(new Event("input", {bubbles:true}));
      preview.replaceChildren();
      lines.focus();
    };
    actions(preview, button("追加候选待办", () => apply(true)), button("采用候选待办", () => apply(false)),
      button("取消", () => preview.replaceChildren()));
  }));
  host.append(preview);
  const replacement = options.map(task => [task, input("替换「" + task.title + "」", host, field => {field.type = "checkbox";})]);
  for (const [task, field] of replacement) draftFields["replace:" + task.id] = field;
  const clear = practiceDraft(scopeId, draftFields);
  actions(host, button("保存计划", async () => {
    if (addedFrom.value && addedFrom.value !== signature() &&
        !confirm(translate("目标已变更。仍要保留之前采用的候选待办？"))) return;
    if (!goal.value.trim()) { goal.focus(); throw new Error("请填写周期目标"); }
    if (!minutes.value || !minutes.checkValidity()) {
      minutes.focus();
      throw new Error(translate("每项预计时间须为 1 到 1440 分钟的整数。"));
    }
    if (!lines.value.trim()) { lines.focus(); throw new Error("请填写至少一项实践任务"); }
    if (!firstDay.value) throw new Error("请选择首个任务日期");
    const tasks = lines.value.split("\n").map(line => line.trim()).filter(Boolean).map((line, index) => {
      const due = accountWallTime(firstDay.value, "09:00:00", index);
      return {title: line, due_at: due.toISOString(), minutes: Number(minutes.value), recovery: rest.value};
    });
    await send({goal: goal.value, tasks, ...(options.length && {replace: replacement.filter(([, box]) => box.checked)
      .map(([task]) => task.id)})});
    clear();
    await practiceDesk();
  }, true));
}

function practiceDraft(scope, fields) {
  const key = state.sessionKey && state.sessionKey + ":practice:" + scope;
  if (!key) return () => {};
  const stored = draftCache.read(key) || {};
  for (const [name, field] of Object.entries(fields)) {
    if (field.type === "checkbox") field.checked = stored[name] === true;
    else field.value = stored[name] ?? field.value;
    field.addEventListener("input", () => {
      const values = Object.fromEntries(Object.entries(fields).map(([name, field]) => [name, field.type === "checkbox" ? field.checked : field.value]));
      draftCache.write(key, Object.values(values).some(Boolean) ? values : null);
    });
  }
  return () => draftCache.write(key, null);
}

async function practiceDesk(anchor = {}, focus = "") {
  const data = await api("practice/list");
  show("周期实践");
  const create = section("新建候选计划");
  const title = input("计划名称", create);
  const domain = input("实践领域", create, field => {field.placeholder = "例如跑步、乐器、编程项目";});
  planEditor(create, body => api("practice/create", {...anchor, title: title.value, domain: domain.value, ...body}),
    [], () => ({domain: domain.value}), "new", {title, domain});
  result.append(create);
  let focusedTask;
  for (const plan of data.plans) {
    const panel = section(plan.title);
    const planLabel = plan.state === "active" && plan.cycles.at(-1)?.state === "candidate" ?
      "等待确认" : ({active: "进行中", paused: "已暂停", stopped: "已停止"})[plan.state];
    panel.append(node("p", plan.domain + " · " + translate(planLabel)));
    const stateButton = (action, label) => button(label, async () => {
      if (action === "stop" && !confirm(translate("停止后无法继续该计划。如需稍后恢复，请选择暂停。确认停止？"))) return;
      await api("practice/state", {plan_id: plan.id, action});
      await practiceDesk();
    });
    if (plan.state === "active") actions(panel, stateButton("pause", "暂停计划"), stateButton("stop", "停止计划"));
    if (plan.state === "paused") actions(panel, stateButton("resume", "恢复计划"), stateButton("stop", "停止计划"));
    for (const cycle of plan.cycles) {
      const block = node("details");
      block.open = cycle === plan.cycles.at(-1) || cycle.tasks.some(task => task.id === focus);
      block.append(node("summary", "周期 " + cycle.ordinal + " · " + cycle.goal));
      if (cycle.feedback) block.append(node("p", "复盘：" + cycle.feedback));
      if (cycle.changes?.length) {
        const history = node("details");
        history.append(node("summary", "调整记录"));
        for (const change of cycle.changes) history.append(node("p", change.previous_goal + " → " + change.next_goal +
          " · 替换 " + change.replaced.length + " 项，新增 " + change.added.length + " 项"));
        block.append(history);
      }
      if (cycle.state === "candidate" && plan.state === "active") actions(block, button("确认后开始周期", async () => {
        await api("practice/confirm", {cycle_id: cycle.id});
        await practiceDesk();
      }, true));
      for (const task of cycle.tasks) {
        const detail = node("details");
        detail.open = task.id === focus;
        detail.append(node("summary", task.title + " · " + formatAccountTime(task.due_at)));
        if (focus === task.id) focusedTask = detail.querySelector("summary");
        detail.append(node("p", "计划 " + task.minutes + " 分钟。 " + task.recovery));
        if (task.observation) {
          const log = task.observation;
          if (task.occurred_at) detail.append(node("p", translate("实际时间") + " · " + formatAccountTime(task.occurred_at)));
          detail.append(node("p", (log.outcome === "completed" ? "已完成" : "未完成") + " · " +
            (log.origin === "external_observation" ? "外部资料" : "用户自报") +
            (log.actual_minutes == null ? "" : " · " + log.actual_minutes + " 分钟")));
          if (task.state === "missed" && Date.parse(task.occurred_at) < Date.parse(task.due_at)) {
            const correction = cycle.changes.find(change => change.replaced.includes(task.id));
            const active = cycle.state === "active" && plan.state === "active";
            if (correction) detail.append(node("p", correction.added.length ? "已重新安排，保留原记录。" : "误结记录已标注，原周期已结束。"));
            else if (active || plan.state === "stopped" || cycle.state === "reviewed") actions(detail, button(active ? "重新安排误结任务" : "标注历史误结", async () => {
              await api("practice/correct_missed", {task_id: task.id});
              await practiceDesk();
            }));
          }
          if (log.fatigue != null) detail.append(node("p", translate("主观疲劳") + " · " + log.fatigue + "/10"));
          for (const value of [log.activity, log.recovery, log.performance || "实际表现未知", log.conditions, log.reference]) {
            if (value) detail.append(node("p", value));
          }
        } else if (cycle.state === "active" && plan.state === "active" && task.state === "planned") {
          const activity = input("实际活动", detail);
          const time = input("实际分钟", detail, field => {field.type = "number";});
          const recovery = input("恢复观察", detail);
          const conditions = input("当天条件", detail);
          const output = input("实际表现（没有量测可留空）", detail);
          const fatigue = input("主观疲劳 0–10", detail, field => {field.type = "number"; field.min = "0"; field.max = "10";});
          const day = input("实际日期（留空则记录现在）", detail, field => {field.type = "date";});
          const clock = input("实际时间", detail, field => {field.type = "time"; field.value = "12:00";});
          const occurrence = selection("重复时刻", detail, [["first","第一次"],["second","第二次"]]);
          occurrence.setAttribute("aria-label", translate("重复时刻"));
          const syncClock = () => {
            clock.disabled = !day.value;
            const ambiguous = day.value && clock.value && wallCandidates(day.value, clock.value).matches.length > 1;
            occurrence.parentElement.hidden = !ambiguous;
          };
          const clearDraft = practiceDraft(task.id, {activity, time, recovery, conditions, output, fatigue, day, clock, occurrence});
          day.addEventListener("input", syncClock);
          clock.addEventListener("input", syncClock);
          syncClock();
          for (const [outcome, label] of [["completed", "记录实际完成"], ["missed", "记录未完成"]]) {
            actions(detail, button(label, async () => {
              if (outcome === "missed" && Date.parse(task.due_at) > Date.now()) {
                throw new Error(translate("计划时间未到，不能记为未完成。"));
              }
              if (outcome === "missed" && !confirm(translate("将这项实践记为未完成？"))) return;
              const entry = {task_id: task.id, outcome};
              if (day.value) entry.occurred_at = accountWallTime(day.value, clock.value || "12:00", 0, occurrence.value === "second").toISOString();
              for (const [key, field] of [["activity", activity], ["recovery", recovery], ["performance", output], ["conditions", conditions]]) {
                if (field.value.trim()) entry[key] = field.value.trim();
              }
              if (time.value) entry.actual_minutes = Number(time.value);
              if (fatigue.value) entry.fatigue = Number(fatigue.value);
              await api("practice/record", entry);
              clearDraft();
              await practiceDesk();
            }));
          }
        } else if (task.state === "superseded") {
          detail.append(node("p", "已由调整替换"));
        }
        block.append(detail);
      }
      if (cycle.state === "active" && plan.state === "active") {
        const feedback = input("周期复盘", block, () => {}, "textarea");
        const clearDraft = practiceDraft(cycle.id, {feedback});
        actions(block, button("提交周期复盘", async () => {
          await api("practice/review", {cycle_id: cycle.id, feedback: feedback.value});
          clearDraft();
          await practiceDesk();
        }));
      }
      const open = cycle.tasks.filter(task => task.state === "planned");
      if (cycle === plan.cycles.at(-1) && plan.state === "active" && ["active", "candidate", "reviewed"].includes(cycle.state)) {
        const editor = node("details");
        editor.append(node("summary", cycle.state === "reviewed" ? "规划下一周期" : "调整未来任务"));
        planEditor(editor, body => api("practice/adjust", {cycle_id: cycle.id, ...body}), cycle.state === "reviewed" ? [] : open,
          () => ({domain: plan.domain, cycle_id: cycle.id}), "editor:" + cycle.id);
        block.append(editor);
      }
      panel.append(block);
    }
    result.append(panel);
  }
  if (focusedTask) {
    focusedTask.focus({preventScroll: true});
    focusedTask.scrollIntoView({block:"center", behavior:"instant"});
  }
}

async function todayDesk() {
  const zone = () => ({timezone_offset: offset(), ...(state.profile?.timezone && {timezone: state.profile.timezone})});
  const data = await api("agenda/today", zone());
  show("今日学习");
  focusLearningResult();
  const controls = node("details");
  controls.append(node("summary", "调整今日预算"));
  result.append(node("p", translate("当前生效预算") + " · " + data.minutes + " min", "line-note"));
  const minutes = input("今日时间预算（分钟）", controls, field => {
    field.type = "number"; field.min = "1"; field.max = "1440"; field.value = String(data.minutes);
  });
  const cards = input("今日推荐的新回忆方向上限", controls, field => {
    field.type = "number"; field.min = "0"; field.max = "200"; field.value = String(data.new_cards);
  });
  controls.append(node("p", "今日已开始 " + data.new_memory_introduced + " 项新回忆，待复核计入首次开始当天。", "line-note"));
  actions(controls, button("保存预算", async () => {
    if (!minutes.value || !cards.value || !minutes.checkValidity() || !cards.checkValidity()) {
      throw new Error(translate("请在标示范围内填写整数预算。"));
    }
    await api("agenda/preferences", {minutes: Number(minutes.value), new_cards: Number(cards.value), today_only: true, ...zone()});
    await todayDesk();
  }));
  controls.append(node("p", "已用约 " + data.spent_minutes + " 分钟 · 未来 7 天预计到期记忆项 " + data.memory_due_within_7_days,
    "line-note"));
  if (data.pending_memory_reviews) actions(controls, button("复核 " + data.pending_memory_reviews + " 项待判回忆", () => memoryResults()));
  result.append(controls);
  for (const [label, tasks] of [["预算内待办", data.scheduled], ["预算外待办", data.remaining], ["已暂停或延后", data.deferred]]) {
    const panel = section(label);
    for (const item of tasks) {
      const row = node("div", "", "line-note");
      const subject = item.kind === "memory" ? item.title + " · " + item.key.slice(-6) +
        " · " + translate(item.direction === "reverse" ? "反向回忆" : "正向回忆") : item.title;
      row.append(node("p", subject + " · " + item.minutes + " 分钟"));
      const disposition = (action, options = {}) => api("agenda/change", {task: item.id, action, ...zone(), ...options});
      if (item.disposition) {
        actions(row, button("恢复", async () => {await disposition("resume"); await todayDesk();}));
      } else {
        const start = button("开始", () => item.kind === "memory" ? recallCard([item], "long", item.batch) :
          item.kind === "practice" ? practiceDesk({}, item.key) : openCourse(item.session_id, item.node_code, {retest:true}), true);
        start.dataset.studyAria = "开始";
        start.dataset.ariaSubject = subject;
        start.setAttribute("aria-label", translate("开始") + " " + subject);
        actions(row, start);
        const extra = node("details");
        extra.append(node("summary", "更多操作"));
        actions(extra,
          button("提高优先级", async () => {await disposition("resume", {priority: 9}); await todayDesk();}),
          button("今日跳过", async () => {await disposition("skip"); await todayDesk();}),
          button("暂停", async () => {await disposition("pause"); await todayDesk();}),
          button("延后一天", async () => {
            const now = new Date();
            const local = new Date(now.getTime() + offset(now) * 60_000).toISOString();
            const later = accountWallTime(local.slice(0, 10), local.slice(11, 19), 1, false, true);
            await disposition("defer", {until: later.toISOString()});
            await todayDesk();
          }));
        row.append(extra);
      }
      panel.append(row);
    }
    if (!tasks.length) panel.append(node("p", "暂无任务。", "line-note"));
    result.append(panel);
  }
}
