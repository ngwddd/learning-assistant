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

const tabDrafts = new Map();
const draftLifetime = 30 * 60_000;

function sensitiveDraftAllowed() {
  return !accountMode || state.profile?.draft_policy === "same_tab_explicit";
}

function readSensitiveDraft(key) {
  if (!key) return null;
  let entry = tabDrafts.get(key);
  if (!entry) {
    try { entry = JSON.parse(sessionStorage.getItem(key) || "null"); }
    catch { sessionStorage.removeItem(key); }
  }
  if (entry?.expires > Date.now()) return entry.value;
  tabDrafts.delete(key);
  sessionStorage.removeItem(key);
  return null;
}

function writeSensitiveDraft(key, value) {
  if (!key) return;
  tabDrafts.delete(key);
  sessionStorage.removeItem(key);
  if (value == null) return;
  const entry = {value, expires: Date.now() + draftLifetime};
  tabDrafts.set(key, entry);
  if (sensitiveDraftAllowed()) sessionStorage.setItem(key, JSON.stringify(entry));
}

function clearSensitiveDrafts() {
  tabDrafts.clear();
  for (const key of Object.keys(sessionStorage)) {
    if (key.startsWith("study-web:") && /:(?:answer:|practice:|recall(?::answer)?$|course(?::content)?$|home$)/.test(key)) sessionStorage.removeItem(key);
  }
}

async function identityRequest(path, data) {
  const response = await fetch("/v1/" + path, {
    ...(data === undefined ? {} : {method: "POST", body: JSON.stringify(data), headers: {
      "Content-Type": "application/json", "X-Study-Auth": "1", "X-CSRF-Token": state.account.csrf_token
    }}), cache: "no-store", signal: state.workspace.signal
  });
  const value = await response.json();
  if (response.status === 401 && path !== "privacy/export" && !path.includes("delete") && !path.includes("revoke")) {
    leaveAccount(true);
    throw new DOMException("Session expired", "AbortError");
  }
  if (!response.ok) throw new Error(translate(response.status === 409 ? "设置已更新，请重新打开" : "无法完成账号操作"));
  return value;
}

async function privacyCenter() {
  const profile = await identityRequest("profile/me");
  state.profile = profile;
  $("#settings-menu").open = false;
  show("账号与隐私");
  const settings = section("个人资料");
  const name = input("昵称", settings, field => {field.value = profile.display_name; field.maxLength = 64;});
  const locale = selection("语言", settings, [["zh", "中文"], ["en", "English"]]);
  locale.value = profile.revision ? profile.locale : studyLocale;
  const timezone = input("时区（IANA）", settings, field => {field.value = profile.timezone; field.maxLength = 80;});
  const draft = selection("敏感草稿", settings,
    [["off", "仅在当前页面会话中使用"], ["same_tab_explicit", "允许同标签恢复，最长 30 分钟"]]);
  draft.value = profile.draft_policy;
  settings.append(node("p", "模型服务会收到当前问题及你选择使用的资料。昵称和登录信息不用于生成。", "line-note"));
  actions(settings, button("保存设置", async () => {
    const updated = await identityRequest("profile/update", {display_name: name.value, locale: locale.value,
      timezone: timezone.value, draft_policy: draft.value, revision: profile.revision});
    if (updated.draft_policy === "off") {
      clearSensitiveDrafts();
      $("#cache-excerpt").checked = false;
    }
    state.profile = updated;
    accountChannel?.postMessage("privacy");
    studyLocale = updated.locale;
    localStorage.setItem("study-locale", studyLocale);
    applyStudyLanguage();
    return privacyCenter();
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
    security.append(node("p", new Date(session.last_seen_at * 1000).toLocaleString(studyLocale === "en" ? "en" : "zh", {
      timeZone: profile.timezone
    }) + (session.current ? " · " + translate("当前会话") : "")));
    if (!session.current) actions(security, button("撤销这个会话", async () => {
      await withPassword("auth/session/revoke", {session_id: session.id});
      await privacyCenter();
    }));
  }
  const output = node("pre");
  actions(security, button("查看账号数据导出", async () => {
    const data = await withPassword("privacy/export");
    const text = JSON.stringify(data, null, 2);
    const url = URL.createObjectURL(new Blob([text], {type: "application/json"}));
    const download = node("a", "下载账号资料");
    download.href = url;
    download.download = "learning-assistant-data.json";
    download.addEventListener("click", () => setTimeout(() => URL.revokeObjectURL(url), 1000), {once: true});
    state.view.signal.addEventListener("abort", () => URL.revokeObjectURL(url), {once: true});
    output.replaceChildren(download);
  }), button(profile.deletion_request ? "撤回删除请求" : "提交账号删除请求", async () => {
    if (!profile.deletion_request && !confirm(translate("提交人工处理的账号删除请求？"))) return;
    await withPassword(profile.deletion_request ? "privacy/cancel-delete" : "privacy/delete-request",
      profile.deletion_request ? {} : {confirmation: "DELETE"});
    clearSensitiveDrafts();
    await privacyCenter();
  }));
  if (profile.deletion_request) security.append(node("p", "删除请求待维护者处理，可以撤回。", "line-note"));
  security.append(output);
  result.append(security);
  focusLearningResult();
}
