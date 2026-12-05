"use strict";

async function loadPasswordMinimum() {
  try {
    const response = await fetch("/v1/auth/policy", {cache: "no-store"});
    if (!response.ok) return 15;
    const {minimum_length: minimum} = await response.json();
    return Number.isInteger(minimum) && minimum >= 8 && minimum <= 128 ? minimum : 15;
  } catch {
    return 15;
  }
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
  const value = await response.json();
  if (response.status === 401 && !path.startsWith("privacy/export") && !path.includes("delete") && !path.includes("revoke")) {
    leaveAccount(true);
    throw new DOMException("Session expired", "AbortError");
  }
  const messages = {E_TIMEZONE: "请输入有效的时区，例如 Asia/Kuala_Lumpur。",
    E_EXPORT_LIMIT: "资料超过在线导出上限，请联系维护者。",
    E_EXPORT_ACTIVE_EXAM: "请先交卷或结束当前测评，再导出资料。",
    E_CONFLICT: "设置已更新，请重新打开", E_RATE_LIMIT: "操作频繁，请按提示稍后再试。",
    E_BUSY: "账号服务暂时繁忙，请稍后再试。"};
  if (!response.ok) {
    const retry = Number(response.headers.get("Retry-After") || 0);
    const message = translate(messages[value.code] || "无法完成账号操作");
    throw new Error(retry > 0 ? message + " (" + retry + " s)" : message);
  }
  return value;
}

async function privacyCenter() {
  const profile = await identityRequest("profile/me");
  state.profile = profile;
  $("#settings-menu").open = false;
  show("账号与隐私");
  const settings = section("个人资料");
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
    try { return await privacyCenter(); }
    finally { fields.forEach(field => { field.disabled = false; }); }
  }, true));
  result.append(settings);
  const security = section("登录会话");
  const {sessions} = await identityRequest("auth/sessions");
  const password = input("当前密码", security, field => {field.type = "password"; field.autocomplete = "current-password";});
  const withPassword = async (route, fields = {}) => {
    const current_password = password.value;
    password.value = "";
    if (!current_password) { password.focus(); throw new Error(translate("请输入当前密码")); }
    return identityRequest(route, {...fields, current_password});
  };
  for (const session of sessions) {
    security.append(node("p", (session.device || translate("会话")) + " " + session.id.slice(0, 8) + " · " + formatAccountTime(session.last_seen_at * 1000) +
      (session.current ? " · " + translate("当前会话") : "")));
    if (!session.current) actions(security, button("撤销这个会话", async () => {
      await withPassword("auth/session/revoke", {session_id: session.id});
      await privacyCenter();
    }));
  }
  security.append(node("p", "快速导出包含账号资料及有限的学习记录，每类最多 100 条。", "line-note"));
  security.append(node("p", "结构化导出包含课程、测评及资料库记录。登录凭据和原始附件除外。", "line-note"));
  const output = node("pre");
  let downloadUrl;
  async function downloadExport(route) {
    const data = await withPassword(route);
    const text = JSON.stringify(data, null, 2);
    if (downloadUrl) URL.revokeObjectURL(downloadUrl);
    const url = downloadUrl = URL.createObjectURL(new Blob([text], {type: "application/json"}));
    const full = route === "privacy/export-full";
    const download = node("a", full ? "下载结构化学习记录" : "下载账号资料快照");
    download.href = url;
    download.download = full ? "learning-assistant-structured.json" : "learning-assistant-quick-snapshot.json";
    state.view.signal.addEventListener("abort", () => URL.revokeObjectURL(url), {once: true});
    output.replaceChildren(download);
  }
  actions(security, button("查看账号数据导出", () => downloadExport("privacy/export")),
    button("导出结构化学习记录", () => downloadExport("privacy/export-full")),
    button(profile.deletion_request ? "撤回删除请求" : "提交账号删除请求", async () => {
    if (!profile.deletion_request && !confirm(translate("提交人工处理的账号删除请求？"))) return;
    await withPassword(profile.deletion_request ? "privacy/cancel-delete" : "privacy/delete-request",
      profile.deletion_request ? {} : {confirmation: "DELETE"});
    draftCache.sweep({all: true});
    await privacyCenter();
  }));
  if (profile.deletion_request) security.append(node("p", "删除请求待维护者处理，可以撤回。", "line-note"));
  security.append(output);
  result.append(security);
  focusLearningResult();
}
