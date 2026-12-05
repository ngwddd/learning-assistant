"use strict";

async function loadPasswordMinimum() {
  try {
    const response = await fetch("/v1/auth/policy", {cache: "no-store"});
    if (!response.ok) return null;
    const {minimum_length: minimum} = await response.json();
    return Number.isInteger(minimum) && minimum >= 8 && minimum <= 128 ? minimum : null;
  } catch {
    return null;
  }
}

function passwordPolicyMessage(minimum, english) {
  if (minimum == null) return english ? "Choose a longer, hard-to-guess password different from your current one." :
    "请使用不同于现有密码、较长且不易猜测的新密码。";
  return english ? "Choose a hard-to-guess new password of at least " + minimum + " characters, different from your current one." :
    "请使用与现有密码不同且不易猜测的新密码，至少 " + minimum + " 个字符。";
}

async function accountRequest(route, data, csrf, signal) {
  const headers = {"X-Study-Auth": "1", ...(csrf && {"X-CSRF-Token": csrf})};
  const options = {headers, signal, cache: "no-store"};
  if (data !== undefined) {
    headers["Content-Type"] = "application/json";
    options.method = "POST";
    options.body = JSON.stringify(data);
  }
  const response = await fetch("/v1/auth/" + route, options);
  const value = response.status === 204 ? {} : await response.json();
  if (!response.ok) {
    const error = new Error(value.code || "E_AUTH");
    error.status = response.status;
    error.retry = Number(response.headers.get("Retry-After") || 0);
    if (Number.isInteger(value.minimum_length) && value.minimum_length >= 8 && value.minimum_length <= 128) {
      error.minimum = value.minimum_length;
    }
    throw error;
  }
  return value;
}

const accountChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("study-account") : null;

function enforceDraftPolicy() {
  const known = state.draftPolicyKnown !== false;
  draftCache.sweep({all: known && !sensitiveDraftAllowed(), persistedOnly: true});
  $("#cache-excerpt").disabled = !sensitiveDraftAllowed();
  if (!sensitiveDraftAllowed()) $("#cache-excerpt").checked = false;
}

function formatAccountTime(value) {
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(value)) {
    return value.replace("T", " ") + " · " + translate("旧记录时区未知");
  }
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "—";
  return date.toLocaleString(studyLocale === "en" ? "en" : "zh", {
    ...(state.profile?.timezone && {timeZone: state.profile.timezone}), timeZoneName: "short"
  });
}

async function identityRequest(path, data) {
  const response = await fetch("/v1/" + path, {
    ...(data === undefined ? {} : {method: "POST", body: JSON.stringify(data), headers: {
      "Content-Type": "application/json", "X-Study-Auth": "1", "X-CSRF-Token": state.account.csrf_token
    }}), cache: "no-store", signal: state.workspace.signal
  });
  if (response.ok && path.startsWith("privacy/export")) {
    const raw = await response.text();
    return {raw, data: JSON.parse(raw)};
  }
  const value = await response.json();
  if (response.status === 401 && !path.startsWith("privacy/export") && !path.includes("delete") && !path.includes("revoke")) {
    leaveAccount(true);
    throw new DOMException("Session expired", "AbortError");
  }
  const messages = {E_AUTH: "当前密码不正确或登录已过期。",
    E_TIMEZONE: "请输入有效的时区，例如 Asia/Kuala_Lumpur。",
    E_EXPORT_LIMIT: "资料超过在线导出上限，请联系维护者。",
    E_EXPORT_ACTIVE_EXAM: "请先交卷或结束当前测评，再导出资料。",
    E_CONFLICT: "设置已更新，请重新打开", E_RATE_LIMIT: "操作频繁，请按提示稍后再试。",
    E_BUSY: "账号服务暂时繁忙，请稍后再试。"};
  if (!response.ok) {
    const retry = Number(response.headers.get("Retry-After") || 0);
    const message = translate(messages[value.code] || "无法完成账号操作");
    const error = new Error(retry > 0 ? message + " (" + retry + " s)" : message);
    if (Number.isFinite(retry) && retry > 0) error.retry = retry;
    throw error;
  }
  return value;
}

async function privacyCenter(savedProfile) {
  const previousView = state.view;
  const profile = savedProfile || await identityRequest("profile/me");
  if (previousView !== state.view) return;
  state.profile = profile;
  $("#settings-menu").open = false;
  resetView();
  show("账号与隐私");
  const settings = section("个人资料");
  if (savedProfile) {
    const confirmation = node("p", studyLocale === "en" ? "Settings saved." : "设置已保存。", "line-note");
    confirmation.setAttribute("role", "status");
    settings.append(confirmation);
  }
  const name = input("昵称", settings, field => {field.value = profile.display_name; field.maxLength = 64;});
  const nameStatus = node("p", "", "line-note");
  nameStatus.id = "account-display-name-help";
  nameStatus.setAttribute("role", "status");
  name.setAttribute("aria-describedby", nameStatus.id);
  name.addEventListener("input", () => {
    name.removeAttribute("aria-invalid");
    labelText(nameStatus, "");
  });
  settings.append(nameStatus);
  const locale = selection("语言", settings, [["zh", "中文"], ["en", "English"]]);
  let localeChanged = false;
  locale.addEventListener("change", () => { localeChanged = true; });
  locale.value = profile.revision ? profile.locale : studyLocale;
  const timezoneHelp = node("p", "请输入有效的时区，例如 Asia/Kuala_Lumpur。", "line-note");
  timezoneHelp.id = "account-timezone-help";
  const timezone = input("时区（IANA）", settings, field => {
    field.value = profile.timezone;
    field.maxLength = 80;
    field.setAttribute("aria-describedby", timezoneHelp.id);
  });
  settings.append(timezoneHelp);
  const draft = selection("敏感草稿", settings,
    [["off", "仅在当前页面会话中使用"], ["same_tab_explicit", "允许同标签恢复，最长 30 分钟"]]);
  draft.value = profile.draft_policy;
  settings.append(node("p", "模型服务会收到当前问题及你选择使用的资料。昵称和登录信息不用于生成。", "line-note"));
  actions(settings, button("保存设置", async () => {
    if (/\p{C}/u.test(name.value)) {
      name.setAttribute("aria-invalid", "true");
      labelText(nameStatus, "昵称不能含隐藏控制字符。某些组合表情也含这些字符，请改用单个表情或文字。");
      name.focus();
      return;
    }
    const fields = [name, locale, timezone, draft];
    fields.forEach(field => { field.disabled = true; });
    let updated;
    try {
      updated = await identityRequest("profile/update", {display_name: name.value, locale: locale.value,
        timezone: timezone.value.trim(), draft_policy: draft.value, revision: profile.revision});
    } catch (error) {
      fields.forEach(field => { field.disabled = false; });
      if (error.message === timezoneHelp.textContent) timezone.focus();
      throw error;
    }
    state.profile = updated;
    state.draftPolicyKnown = true;
    if (updated.draft_policy !== profile.draft_policy) {
      enforceDraftPolicy();
      accountChannel?.postMessage("privacy");
    }
    if (updated.locale !== studyLocale && (localeChanged || updated.locale !== profile.locale || !profile.revision)) {
      studyLocale = updated.locale;
      deviceStorage.setItem("study-locale", studyLocale);
      applyStudyLanguage();
    }
    try { return await privacyCenter(updated); }
    finally { fields.forEach(field => { field.disabled = false; }); }
  }, true));
  result.append(settings);
  const security = section("登录会话");
  const sessionsPanel = node("div");
  const password = input("当前密码", security, field => {field.type = "password"; field.autocomplete = "current-password";});
  const withPassword = async (route, fields = {}) => {
    const current_password = password.value;
    password.value = "";
    if (!current_password) { password.focus(); throw new Error(translate("请输入当前密码")); }
    return identityRequest(route, {...fields, current_password});
  };
  async function loadSessions() {
    try {
      const {sessions} = await identityRequest("auth/sessions");
      sessionsPanel.replaceChildren();
      for (const session of sessions) {
        const target = (session.device || translate("会话")) + " " + session.id.slice(0, 8);
        sessionsPanel.append(node("p", target + " · " + formatAccountTime(session.last_seen_at * 1000) +
          (session.current ? " · " + translate("当前会话") : "")));
        if (!session.current) {
          const revoke = button("撤销这个会话", async () => {
            await withPassword("auth/session/revoke", {session_id: session.id});
            await loadSessions();
          });
          revoke.setAttribute("aria-label", translate("撤销这个会话") + " · " + target);
          actions(sessionsPanel, revoke);
        }
      }
    } catch (error) {
      if (error.name === "AbortError") throw error;
      const message = node("p", studyLocale === "en" ? "Could not load sign-in sessions." : "暂时无法加载登录会话。", "line-note");
      message.setAttribute("role", "status");
      sessionsPanel.replaceChildren(message);
      actions(sessionsPanel, button(studyLocale === "en" ? "Retry loading sessions" : "重新加载登录会话", loadSessions));
    }
  }
  security.append(sessionsPanel);
  security.append(node("p", "快速导出包含账号资料及有限的学习记录，每类最多 100 条。", "line-note"));
  security.append(node("p", "结构化导出包含课程、测评及资料库记录。登录凭据和原始附件除外。", "line-note"));
  const quickOutput = node("div"), fullOutput = node("div");
  const downloadUrls = new Map();
  const view = state.view;
  view.signal.addEventListener("abort", () => {
    for (const url of downloadUrls.values()) URL.revokeObjectURL(url);
    downloadUrls.clear();
  }, {once: true});
  async function downloadExport(route) {
    const {raw, data} = await withPassword(route);
    if (view.signal.aborted || state.view !== view) return;
    if (downloadUrls.has(route)) URL.revokeObjectURL(downloadUrls.get(route));
    const url = URL.createObjectURL(new Blob([raw], {type: "application/json"}));
    downloadUrls.set(route, url);
    const full = route === "privacy/export-full";
    const download = node("a", full ? "下载结构化学习记录" : "下载账号资料快照");
    download.href = url;
    download.download = full ? "learning-assistant-structured.json" : "learning-assistant-quick-snapshot.json";
    const output = full ? fullOutput : quickOutput;
    output.replaceChildren(download);
    if (!full) {
      const categoryLabels = {
        courses: ["课程", "Courses"], attempts: ["作答", "Attempts"], notes: ["学习记录", "Study notes"],
        materials: ["资料", "Materials"], recall: ["回忆", "Recall"], practice: ["实践", "Practice"],
        assessments: ["测评", "Assessments"]
      };
      const omitted = Object.entries(data.study || {}).filter(([, section]) => section.truncated === true)
        .map(([key, section]) => (categoryLabels[key]?.[studyLocale === "en" ? 1 : 0] || key) +
          " (" + section.records.length + ")");
      if (omitted.length) {
        const notice = studyLocale === "en" ? "Quick snapshot is incomplete. Records included: " + omitted.join(", ") +
          ". Use structured export for a fuller download." : "快速快照有省略，已包含条数：" + omitted.join("、") +
          "。如需更完整的记录，请使用结构化导出。";
        const warning = node("p", notice, "line-note");
        warning.setAttribute("role", "status");
        output.append(warning);
      }
    }
  }
  actions(security, button("查看账号数据导出", () => downloadExport("privacy/export")),
    button("导出结构化学习记录", () => downloadExport("privacy/export-full")),
    button(profile.deletion_request ? "撤回删除请求" : "提交账号删除请求", async () => {
    if (!profile.deletion_request && !confirm(translate("提交人工处理的账号删除请求？"))) return;
    await withPassword(profile.deletion_request ? "privacy/cancel-delete" : "privacy/delete-request",
      profile.deletion_request ? {} : {confirmation: "DELETE"});
    if (!profile.deletion_request) draftCache.sweep({all: true});
    await privacyCenter();
  }));
  if (profile.deletion_request) security.append(node("p", "删除请求待维护者处理，可以撤回。", "line-note"));
  security.append(quickOutput, fullOutput);
  result.append(security);
  focusLearningResult();
  await loadSessions();
}
