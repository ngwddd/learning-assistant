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
  $("#voice-input").textContent = "语音输入";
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
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) {
    control.hidden = language.hidden = true;
    feedback.textContent = "当前浏览器可使用键盘自带的听写功能。";
    return;
  }
  control.title = "使用浏览器语音识别。识别服务可能由浏览器供应商提供。";
  control.addEventListener("click", () => {
    if (speechSession) {
      speechSession.stop();
      return;
    }
    const capture = new Recognition(), field = $("#question");
    capture.lang = language.value;
    speechSession = capture;
    let failed = false;
    capture.onresult = event => {
      if (capture !== speechSession) return;
      const text = Array.from(event.results).filter(item => item.isFinal).map(item => item[0].transcript).join(" ");
      if (text) field.value = (field.value + (field.value ? " " : "") + text).slice(0, field.maxLength);
    };
    capture.onerror = () => {
      if (capture !== speechSession) return;
      failed = true;
      feedback.textContent = "未能识别语音。请检查麦克风权限，或使用键盘听写。";
    };
    capture.onend = () => {
      if (capture !== speechSession) return;
      speechSession = undefined;
      control.textContent = "语音输入";
      if (!failed) feedback.textContent = "可编辑识别文字，再提交。";
    };
    try {
      capture.start();
      control.textContent = "停止听写";
      feedback.textContent = "正在听写，浏览器可能使用在线识别。";
    } catch {
      speechSession = undefined;
      feedback.textContent = "无法开始听写，请重试或使用键盘输入。";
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
