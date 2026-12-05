"use strict";

let stagedMaterials = [];
let missingAttachmentCount = 0;
let missingExcerpt = false;
let intakeRevision = 0;
let speechSession;
const DICTATION_MS = 60_000;
const MATERIAL_SUFFIXES = [".txt", ".md", ".csv", ".tsv", ".docx"];
let pdfIntakeAvailable = false;

function setPdfIntake(available) {
  pdfIntakeAvailable = available;
  $("#material-files").accept = [...MATERIAL_SUFFIXES, ...(available ? [".pdf"] : [])].join(",");
  labelText($("#material-limits"), available
    ? "最多 3 份，每份 1 MB。支持文本、表格文本、Word DOCX 和文字 PDF。可预览摘录并保存到资料库。"
    : "最多 3 份，每份 1 MB。支持文本、表格文本和 Word DOCX。可预览摘录并保存到资料库。");
}

function materialCharacterCount(value) {
  return Array.from(value).length;
}

function checkExcerptSize() {
  const input = $("#materials");
  const hint = $("#excerpt-size");
  const tooLong = materialCharacterCount(input.value.trim()) > 3000;
  hint.hidden = !tooLong;
  labelText(hint, tooLong ? "摘录超过 3000 字符，原文未裁剪。请缩短或分段后再提交。" : "");
  input.setAttribute("aria-invalid", String(tooLong));
  return !tooLong;
}

function currentMaterials() {
  const inline = $("#materials").value.trim();
  return [...(inline ? [{content: inline}] : []), ...stagedMaterials];
}

function materialPayload(materials) {
  return materials.map(item => {
    if (materialCharacterCount(item.content) > 3000) throw new Error(translate("每条摘录最多 3000 字符。较长资料可分段添加。"));
    return item.content;
  });
}

function materialLabel(item, materials) {
  if (!item.filename) return translate("粘贴摘录");
  return materials.some(other => other !== item && other.filename === item.filename)
    ? item.filename + " · " + (item.digest || item.id).slice(-8) : item.filename;
}

function materialSelection(materials, remove) {
  const panel = node("div", "", "current-materials");
  panel.hidden = !materials.length;
  if (!materials.length) return panel;
  panel.append(node("strong", "本次发送的资料"));
  const list = node("ul", "", "material-chips");
  materials.forEach((item, index) => {
    const row = node("li");
    row.append(node("span", materialLabel(item, materials)));
    const control = button("移除", () => remove(index));
    control.dataset.studyAria = "移除";
    if (item.filename) control.dataset.ariaSubject = materialLabel(item, materials);
    else control.dataset.ariaSubjectLabel = "粘贴摘录";
    control.setAttribute("aria-label", translate("移除") + " " + materialLabel(item, materials));
    row.append(control);
    list.append(row);
  });
  panel.append(list);
  return panel;
}

function showIntakeMaterials() {
  const current = currentMaterials();
  $("#intake-materials").replaceChildren(materialSelection(current, index => {
    const item = current[index];
    if (!item.filename) $("#materials").value = "";
    else stagedMaterials = stagedMaterials.filter(file => file.id !== item.id);
    setMaterialStatus();
    renderStagedMaterials();
    saveHomeDraft();
  }));
}

function showMissingAttachments() {
  const status = $("#missing-attachments");
  status.tabIndex = -1;
  status.replaceChildren();
  if (missingAttachmentCount) status.append(node("p", translate("刷新后需要重新选择附件") + " · " + missingAttachmentCount, "line-note"));
  if (missingExcerpt) status.append(node("p", "上次的摘录未缓存。请重新粘贴，或明确不再使用。", "line-note"));
  if (restoringMaterialRefs) status.append(node("p", "正在恢复已选资料版本，恢复后即可提交。", "line-note"));
  else if (pendingMaterialRefs.length) {
    status.append(node("p", "部分已选资料版本暂不可用。仍保留原引用，可重试或明确不使用。", "line-note"));
    actions(status, button("重试恢复资料版本", restorePinnedMaterials));
  }
  if (!restoringMaterialRefs && (missingAttachmentCount || missingExcerpt || pendingMaterialRefs.length)) actions(status, button("不使用缺少的资料", () => {
    missingAttachmentCount = 0;
    missingExcerpt = false;
    pendingMaterialRefs = [];
    showMissingAttachments();
    saveHomeDraft();
  }));
}

function clearIntake(materials = []) {
  intakeRevision += 1;
  stagedMaterials = materials.filter(item => item.filename).map(item => ({...item}));
  missingAttachmentCount = 0;
  missingExcerpt = false;
  pendingMaterialRefs = [];
  restoringMaterialRefs = false;
  showMissingAttachments();
  $("#materials").value = materials.find(item => !item.filename)?.content || "";
  $("#material-files").value = "";
  $("#material-encoding").value = "";
  stopVoiceSession();
  $("#voice-status").textContent = "";
  setMaterialStatus();
  renderStagedMaterials();
}

function renderStagedMaterials() {
  checkExcerptSize();
  showIntakeMaterials();
  const list = $("#material-draft");
  list.replaceChildren();
  for (const item of stagedMaterials) {
    const row = node("li");
    const preview = node("details");
    const original = node("p", "", "answer");
    original.textContent = item.content;
    preview.append(node("summary", materialLabel(item, stagedMaterials)), original);
    if (item.truncated) preview.append(node("p", "已截取前 3000 字。", "line-note"));
    if (item.page_limit) preview.append(node("p", "只读取 PDF 的前 12 页。", "line-note"));
    row.append(preview);
    addExtractionNotices(row, item);
    const partial = item.truncated || item.page_limit || item.warnings?.length;
    if (partial) row.append(node("p", item.truncated ? "只保存前 3000 字的摘录。" :
      item.page_limit ? "只保存已读取的前 12 页以内内容。" : "提取内容不完整，原文件不会保存。", "line-note"));
    const save = button(item.saved ? "已保存" : item.saving ? "正在保存…" : partial ? "保存摘录到资料库" : "保存到资料库", async () => {
      if (item.saved || item.saving) return;
      item.saving = true;
      const title = partial ? Array.from(item.filename).slice(0, 90).join("") + (item.truncated ? " · 前 3000 字摘录" :
        item.page_limit ? " · PDF 前 12 页以内" : " · Word 摘录") : item.filename;
      const extraction = {truncated: Boolean(item.truncated), ...(item.page_limit && {page_limit: item.page_limit}),
        ...(item.warnings?.length && {warnings: item.warnings})};
      try {
        const saved = await api("library/save", {title, content: item.content, extraction}, undefined, item.id + "-save");
        item.saved = true;
        item.reference = {id: saved.id, revision: saved.revision};
        if (stagedMaterials.includes(item)) saveHomeDraft();
      } finally {
        item.saving = false;
        if (stagedMaterials.includes(item)) renderStagedMaterials();
      }
    });
    save.disabled = Boolean(item.saved || item.saving);
    if (item.saving) save.setAttribute("aria-busy", "true");
    actions(row, save);
    list.append(row);
  }
}

function addExtractionNotices(host, item) {
  const notices = {
      word_formula_partial: "部分 Word 公式无法完整提取，请对照原文件。",
      word_header_footer: "Word 页眉和页脚需对照原件。",
      word_notes_omitted: "Word 注释需对照原件。",
      word_comments_omitted: "Word 批注未导入，请对照原件。",
      word_numbering: "Word 自动编号需对照原件。",
      word_table_partial: "Word 深层表格需对照原件。",
      word_hidden_omitted: "已省略 Word 隐藏文字。",
      word_symbol_omitted: "部分字体符号请对照 Word 原件。",
      word_links_omitted: "Word 超链接地址请查原件。",
      word_style_partial: "部分 Word 条件样式需对照原件。",
      word_text_box: "Word 文本框按独立段落显示，请核对原件位置。",
      pdf_reading_order: "多栏 PDF 的摘录顺序可能不同，请对照原件。"
    };
  for (const warning of item.warnings || []) {
    if (notices[warning]) host.append(node("p", notices[warning], "line-note"));
  }
}

function readUpload(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",", 2)[1]);
    reader.onerror = () => reject(new Error("无法读取文件"));
    reader.readAsDataURL(file);
  });
}

function setMaterialStatus(messages = []) {
  const feedback = $("#material-status");
  feedback.replaceChildren();
  for (const [label, filename] of messages) {
    const message = node("span", label);
    if (filename) feedback.append(filename + " · ");
    feedback.append(message, " ");
  }
  if (!messages.length && stagedMaterials.length) {
    feedback.append(node("span", "文件已暂存，会用于本次学习。"));
  }
}

async function stageFiles(files) {
  if (!files.length) return;
  if (!state.token) throw new Error(translate("请先连接工作区再添加文件"));
  const {workspace} = state;
  const revision = intakeRevision;
  const encoding = $("#material-encoding").value;
  const isCurrent = () => revision === intakeRevision && !workspace.signal.aborted;
  const messages = [];
  for (const file of files) {
    if (!isCurrent()) return;
    if (stagedMaterials.length + pendingMaterialRefs.length >= 3) {
      messages.push(["暂存区最多保留 3 份资料。"]);
      break;
    }
    try {
      const suffix = file.name.toLowerCase().match(/\.[^.]+$/)?.[0];
      if (suffix === ".pdf" && !pdfIntakeAvailable) throw new Error("此工作区未启用 PDF 文本提取。");
      if (!MATERIAL_SUFFIXES.includes(suffix) && suffix !== ".pdf") throw new Error("不支持此文件类型。");
      if (!file.size || file.size > 1048576) throw new Error("文件应为 1 字节至 1 MB");
      if (materialCharacterCount(file.name) > 120) throw new Error("文件名最多 120 个字符");
      setMaterialStatus([["正在读取", file.name]]);
      const data = await readUpload(file);
      if (!isCurrent()) return;
      const digest = await requestHash(data);
      if (stagedMaterials.some(item => item.digest === digest)) {
        messages.push(["此附件已暂存。", file.name]);
        continue;
      }
      const useEncoding = encoding && [".txt", ".csv", ".tsv"].includes(suffix);
      const excerpt = await api("library/extract", {filename: file.name, data, ...(useEncoding && {encoding})});
      if (!isCurrent()) return;
      if (stagedMaterials.some(item => item.digest === digest)) {
        messages.push(["此附件已暂存。", file.name]);
        continue;
      }
      if (stagedMaterials.length + pendingMaterialRefs.length >= 3) throw new Error("暂存区已满");
      stagedMaterials.push({id: crypto.randomUUID(), filename: file.name, digest, ...excerpt});
      if (missingAttachmentCount) missingAttachmentCount -= 1;
      showMissingAttachments();
      renderStagedMaterials();
      saveHomeDraft();
    } catch (error) {
      if (!isCurrent()) return;
      messages.push([error.message, file.name]);
    }
  }
  setMaterialStatus(messages);
}

function updateVoiceLanguage() {
  const language = $("#voice-language");
  if (language && !language.dataset.explicit) language.value = studyLocale === "en" ? "en-US" : "zh-CN";
}

function setupVoice() {
  const control = $("#voice-input"), feedback = $("#voice-status"), language = $("#voice-language");
  const field = $("#question");
  $("#keyboard-voice").addEventListener("click", () => { field.focus(); labelText(feedback, "可点输入框并使用手机键盘上的麦克风。"); });
  language.hidden = !(window.SpeechRecognition || window.webkitSpeechRecognition) || !window.isSecureContext;
  language.addEventListener("change", () => { language.dataset.explicit = "true"; });
  updateVoiceLanguage();
  bindVoice(field, control, feedback, language);
  function attach() {
    for (const target of document.querySelectorAll("textarea:not([data-voice]), #result input:not([type]):not([data-voice]), #result input[type=text]:not([data-voice])")) {
      if (target.readOnly) continue;
      target.dataset.voice = "true";
      if (target === field) continue;
      const button = node("button", "语音输入", "quiet dictation");
      button.type = "button";
      const note = node("span", "", "line-note");
      note.setAttribute("role","status");
      const anchor = target.closest("label") || target;
      anchor.after(button, note);
      bindVoice(target, button, note, language);
    }
  }
  attach();
  new MutationObserver(() => {
    if (speechSession && (!usableVoiceField(speechSession.field) || !usableVoiceField(speechSession.control))) stopVoiceSession();
    attach();
  }).observe(document.body, {childList: true, subtree: true, attributes: true,
    attributeFilter: ["hidden", "disabled", "readonly", "open"]});
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopVoiceSession();
  });
}

function usableVoiceField(field) {
  return field.isConnected && !field.closest("details:not([open])") &&
    field.getClientRects().length > 0 && !field.disabled && !field.readOnly;
}

function stopVoiceSession(message = "") {
  const session = speechSession;
  if (!session) return;
  speechSession = undefined;
  clearTimeout(session.timer);
  clearTimeout(session.stopTimer);
  try { session.recognition.abort(); } catch { /* recognition has already ended */ }
  labelText(session.control, session.startLabel);
  labelText(session.feedback, message);
}

function bindVoice(field, control, feedback, language) {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const startLabel = control.id === "voice-input" ? "开始听写" : "语音输入";
  const keyboardMessage = "可点输入框并使用手机键盘上的麦克风。";
  control.addEventListener("click", () => {
    if (speechSession?.control === control) {
      speechSession.finish();
      return;
    }
    stopVoiceSession();
    if (!usableVoiceField(field)) return;
    if (!Recognition || !window.isSecureContext) {
      field.focus();
      labelText(feedback, keyboardMessage);
      return;
    }
    if (!confirm(translate("听写由浏览器的语音服务处理。请勿口述敏感资料。"))) return;
    const recognition = new Recognition();
    recognition.lang = language.value;
    recognition.continuous = true;
    recognition.interimResults = false;
    let received = false;
    let next = 0;
    let restarted = false;
    let stopping = false;
    const transcriptMessage = () => received ? "可编辑识别文字，再提交。" : keyboardMessage;
    const session = {field, control, feedback, recognition, startLabel, timer: null};
    speechSession = session;
    session.finish = () => {
      if (stopping) return;
      stopping = true;
      session.stopTimer = setTimeout(() => stopVoiceSession(transcriptMessage()), 1500);
      try { recognition.stop(); } catch { stopVoiceSession(transcriptMessage()); }
    };
    recognition.onresult = event => {
      if (session !== speechSession || !usableVoiceField(field)) return;
      for (let index = Math.max(next, event.resultIndex || 0); index < event.results.length; index++) {
        if (!event.results[index].isFinal) break;
        next = index + 1;
        const words = event.results[index][0].transcript.trim();
        if (!words) continue;
        const start = field.selectionStart ?? field.value.length, end = field.selectionEnd ?? start;
        const before = field.value.slice(0, start), after = field.value.slice(end);
        const lead = before && !/\s$/.test(before) ? " " : "";
        const tail = after && !/^\s/.test(after) ? " " : "";
        const insert = lead + words + tail;
        const room = field.maxLength < 0 ? insert.length : Math.max(0, field.maxLength - before.length - after.length);
        const limited = insert.slice(0, room).replace(/[\uD800-\uDBFF]$/, "");
        if (!limited.trim()) continue;
        field.setRangeText(limited, start, end, "end");
        field.dispatchEvent(new Event("input", {bubbles: true}));
        received = true;
      }
    };
    recognition.onerror = event => {
      if (session !== speechSession) return;
      if (event.error === "no-speech" && !stopping && !restarted) return;
      stopVoiceSession(["not-allowed", "service-not-allowed"].includes(event.error)
        ? "先允许麦克风权限，或改用键盘听写。" : received ? transcriptMessage() : "当前浏览器语音识别失败。");
    };
    recognition.onend = () => {
      if (session !== speechSession) return;
      if (!stopping && !restarted && usableVoiceField(field)) {
        // Some engines close a continuous stream at the first pause.
        restarted = true;
        next = 0;
        try { recognition.start(); return; } catch { /* the keyboard remains available */ }
      }
      stopVoiceSession(transcriptMessage());
    };
    labelText(control, "停止语音");
    labelText(feedback, "正在听，请说话。");
    session.timer = setTimeout(session.finish, DICTATION_MS);
    try { recognition.start(); } catch { stopVoiceSession(keyboardMessage); field.focus(); }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  setupVoice();
  const excerpt = $("#materials");
  excerpt.addEventListener("input", () => {
    if (excerpt.value.trim()) missingExcerpt = false;
    showMissingAttachments();
    showIntakeMaterials();
  });
  const drop = $("#material-drop"), picker = $("#material-files"), choose = $("#choose-material");
  choose.addEventListener("click", () => picker.click());
  picker.addEventListener("change", () => {
    const files = Array.from(picker.files);
    picker.value = "";
    perform(() => stageFiles(files), choose);
  });
  drop.addEventListener("dragover", event => {
    event.preventDefault();
    drop.dataset.active = "";
  });
  drop.addEventListener("dragleave", event => {
    if (!drop.contains(event.relatedTarget)) delete drop.dataset.active;
  });
  drop.addEventListener("drop", event => {
    event.preventDefault();
    delete drop.dataset.active;
    perform(() => stageFiles(Array.from(event.dataTransfer.files)), choose);
  });
});
