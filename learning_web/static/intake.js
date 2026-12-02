"use strict";

let stagedMaterials = [];
let speechSession;

function currentMaterials() {
  const inline = $("#materials").value.trim();
  return [inline, ...stagedMaterials.map(item => item.content)].filter(Boolean);
}

function clearIntake() {
  stagedMaterials = [];
  speechSession?.abort();
  speechSession = undefined;
  labelText($("#voice-input"), "开始听写");
  if (!$("#voice-input").hidden) $("#voice-status").textContent = "";
  $("#material-status").textContent = "";
  renderStagedMaterials();
}

async function stashMaterials() {
  const key = await workspaceKey("material-intake");
  sessionStorage.setItem(key, JSON.stringify(stagedMaterials));
}

async function restoreMaterials() {
  const key = await workspaceKey("material-intake");
  stagedMaterials = JSON.parse(sessionStorage.getItem(key) || "[]");
  renderStagedMaterials();
}

function renderStagedMaterials() {
  const list = $("#material-draft");
  list.replaceChildren();
  for (const item of stagedMaterials) {
    const row = node("li");
    const preview = node("details");
    preview.append(node("summary", item.filename), node("p", item.content, "answer"));
    if (item.truncated) preview.append(node("p", "已截取前 3000 字。", "line-note"));
    if (item.page_limit) preview.append(node("p", "只读取 PDF 的前 12 页。", "line-note"));
    row.append(preview);
    const save = button(item.saved ? "已保存" : "保存到资料库", async () => {
      await api("library/save", {title: item.filename, content: item.content}, undefined, item.id + "-save");
      item.saved = true;
      await stashMaterials();
      renderStagedMaterials();
    });
    save.disabled = Boolean(item.saved);
    actions(row, save, button("移除", async () => {
      stagedMaterials = stagedMaterials.filter(file => file.id !== item.id);
      await stashMaterials();
      renderStagedMaterials();
    }));
    list.append(row);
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

async function stageFiles(files) {
  if (!files.length) return;
  if (!state.token) throw new Error("请先连接工作区再添加文件");
  const {workspace} = state;
  const feedback = $("#material-status"), messages = [];
  for (const file of files) {
    if (stagedMaterials.length >= 3) {
      messages.push("暂存区最多保留 3 份资料。");
      break;
    }
    feedback.textContent = "正在读取 " + file.name;
    try {
      if (!file.size || file.size > 1048576) throw new Error("文件应为 1 字节至 1 MB");
      if (Array.from(file.name).length > 120) throw new Error("文件名最多 120 个字符");
      const data = await readUpload(file);
      workspace.signal.throwIfAborted();
      const excerpt = await api("library/extract", {filename: file.name, data});
      if (stagedMaterials.length >= 3) throw new Error("暂存区已满");
      stagedMaterials.push({id: crypto.randomUUID(), filename: file.name, ...excerpt});
      await stashMaterials();
      renderStagedMaterials();
    } catch (error) {
      workspace.signal.throwIfAborted();
      messages.push(file.name + " · " + error.message);
    }
  }
  feedback.textContent = messages.join(" ") || "文件已暂存，会用于本次学习。";
}

function setupVoice() {
  const control = $("#voice-input"), feedback = $("#voice-status"), language = $("#voice-language");
  const field = $("#question");
  $("#keyboard-voice").addEventListener("click", () => { field.focus(); labelText(feedback, "可点输入框并使用手机键盘上的麦克风。"); });
  language.hidden = !(window.SpeechRecognition || window.webkitSpeechRecognition) || !window.isSecureContext;
  bindVoice(field, control, feedback, language);
  function attach() {
    for (const target of document.querySelectorAll("textarea:not([data-voice]), #result input:not([type]):not([data-voice]), #result input[type=text]:not([data-voice])")) {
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
  new MutationObserver(attach).observe(document.body, {childList:true, subtree:true});
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && speechSession) speechSession.abort();
  });
}

function bindVoice(field, control, feedback, language) {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const keyboard = () => { field.focus(); labelText(feedback, "可点输入框并使用手机键盘上的麦克风。"); };
  control.addEventListener("click", () => {
    if (!Recognition || !window.isSecureContext) return keyboard();
    if (speechSession) {
      try { speechSession.stop(); } catch { speechSession.abort(); }
      return;
    }
    let capture;
    try {
      capture = new Recognition();
      capture.lang = language.value;
      capture.continuous = false;
      capture.interimResults = false;
      speechSession = capture;
      let received = false, failed = false, next = 0;
      capture.onresult = event => {
        if (capture !== speechSession || !field.isConnected || !field.getClientRects().length || field.disabled || field.readOnly) return;
        for (let index = Math.max(next, event.resultIndex || 0); index < event.results.length; index++) {
          if (!event.results[index].isFinal) break;
          const words = event.results[index][0].transcript.trim();
          if (words) {
            field.value = (field.value + (field.value ? " " : "") + words).slice(0, field.maxLength < 0 ? undefined : field.maxLength);
            field.dispatchEvent(new Event("input", {bubbles:true}));
            received = true;
          }
          next = index + 1;
        }
      };
      capture.onerror = event => {
        if (capture !== speechSession) return;
        failed = true;
        labelText(feedback, ["not-allowed", "service-not-allowed"].includes(event.error)
          ? "先允许麦克风权限，或改用键盘听写。" : "当前浏览器语音识别失败。");
        speechSession = undefined;
        labelText(control, "开始听写");
      };
      capture.onend = () => {
        if (capture !== speechSession) return;
        speechSession = undefined;
        labelText(control, "开始听写");
        if (!failed) labelText(feedback, received ? "可编辑识别文字，再提交。" : "可点输入框并使用手机键盘上的麦克风。");
      };
      labelText(control, "停止语音");
      labelText(feedback, "正在听，请说话。");
      capture.start();
    } catch {
      speechSession = undefined;
      labelText(control, "开始听写");
      keyboard();
    }
  });

}

document.addEventListener("DOMContentLoaded", () => {
  setupVoice();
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
