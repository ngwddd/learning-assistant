"use strict";

const field = id => document.getElementById(id);
const copy = {
  brand: ["学习助手", "Learning Assistant"], signIn: ["登录", "Sign in"],
  intro: ["继续你的学习路径、练习和复习。", "Continue your courses, practice, and review."],
  username: ["用户名", "Username"], password: ["密码", "Password"],
  show: ["显示", "Show"], hide: ["隐藏", "Hide"],
  newPassword: ["新密码", "New password"], currentPassword: ["当前密码", "Current password"],
  confirmPassword: ["再次输入新密码", "Confirm new password"],
  mismatch: ["两次输入的密码不一致。", "The new passwords do not match."],
  capsLock: ["大写锁定已开启。", "Caps Lock is on."],
  legacyNotice: ["旧账号首次登录时可能需要更新密码。", "Existing accounts may be asked to update their password on first sign-in."],
  activationLink: ["激活旧访问令牌或邀请码", "Activate with a previous access token or invite code"],
  back: ["返回登录", "Back to sign in"],
  inviteOnly: ["私有注册。开通账号或重置密码，请联系维护者。", "Access is by invitation. Contact the maintainer for an account or password reset."],
  activate: ["激活账号", "Activate account"], activationCode: ["访问令牌或激活码", "Access token or activation code"],
  activationIntro: ["用维护者提供的凭据开通账号，原有学习记录会随账号保留。", "Use the credential from your maintainer to activate access to your existing records."],
  change: ["设置新密码", "Set a new password"],
  changeIntro: ["验证当前密码后，设置新密码即可继续学习。", "Confirm your current password, then choose a new one to continue."],
  working: ["处理中…", "Working…"], missing: ["请填写表单中的必填项。", "Fill in the required fields."],
  denied: ["用户名或凭据不正确，或账号暂不可用。", "The username or credential is incorrect, or the account is unavailable."],
  passwordTooLong: ["新密码最多 128 个字符。", "New passwords can contain at most 128 characters."],
  busy: ["服务暂时繁忙，请稍后再试。", "The service is busy. Try again shortly."],
  limit: ["尝试过于频繁，请稍后再试。", "Too many attempts. Please wait before trying again."],
  network: ["暂时无法连接。请检查网络并重试。", "Could not connect. Check your network and try again."],
  expired: ["登录已过期，请重新登录。", "Your session expired. Sign in again."],
  cookies: ["登录需要允许本站 Cookie。请在浏览器设置中允许后重试。", "Sign-in requires cookies for this site. Allow them in your browser settings and try again."],
  light: ["浅色", "Light"], dark: ["深色", "Dark"], logout: ["退出登录", "Sign out"]
};

let language = deviceStorage.getItem("study-locale") === "en" ? 1 : 0;
let theme = deviceStorage.getItem("study-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
let mode = "signIn", session, message, retryUntil = 0, cooldown;
let passwordMinimum = null;
const form = field("login-form");
const submitLogin = form.querySelector("[type=submit]");
const username = field("login-name"), secret = field("login-secret"), replacement = field("new-secret");
const confirmation = field("confirm-secret"), capsNotice = field("caps-notice");
const t = key => ["passwordHelp", "policy"].includes(key)
  ? passwordPolicyMessage(passwordMinimum, language === 1) : copy[key][language];
loadPasswordMinimum().then(minimum => { if (minimum != null) passwordMinimum = minimum; paint(); });

function paint() {
  document.documentElement.lang = language ? "en" : "zh-Hans";
  document.documentElement.dataset.theme = theme;
  document.title = t(mode) + " · " + t("brand");
  for (const label of document.querySelectorAll("[data-copy]")) label.textContent = t(label.dataset.copy);
  field("login-locale").textContent = language ? "中文" : "English";
  field("login-theme").textContent = t(theme === "dark" ? "light" : "dark");
  const feedback = field("login-feedback");
  feedback.hidden = !message;
  const seconds = Math.ceil((retryUntil - Date.now()) / 1000);
  feedback.textContent = message ? t(message) + (seconds > 0 ? " · " + seconds + " s" : "") : "";
  submitLogin.disabled = form.dataset.busy === "1" || seconds > 0;
}

function setMode(next) {
  mode = next;
  field("login-name-group").hidden = mode === "change";
  secret.value = "";
  secret.type = "password";
  secret.autocomplete = mode === "activate" ? "off" : "current-password";
  // A valid Unicode character can occupy two UTF-16 code units in the browser.
  secret.maxLength = 256;
  field("show-secret").dataset.copy = "show";
  field("show-secret").setAttribute("aria-pressed", "false");
  replacement.value = confirmation.value = "";
  capsNotice.hidden = true;
  field("legacy-notice").hidden = mode !== "signIn";
  field("new-secret-group").hidden = mode === "signIn";
  field("login-title").dataset.copy = mode;
  field("login-intro").dataset.copy = {activate: "activationIntro", change: "changeIntro", signIn: "intro"}[mode];
  field("login-secret-label").dataset.copy = {activate: "activationCode", change: "currentPassword", signIn: "password"}[mode];
  field("activation-toggle").dataset.copy = {activate: "back", change: "logout", signIn: "activationLink"}[mode];
  submitLogin.dataset.copy = mode;
  message = null;
  paint();
  requestAnimationFrame(() => {
    const first = mode === "change" ? secret : username;
    if (mode === next && !first.disabled) first.focus();
  });
}

function lock(value) {
  form.dataset.busy = value ? "1" : "";
  form.setAttribute("aria-busy", String(value));
  for (const element of [username, secret, replacement, confirmation, field("show-secret"), field("activation-toggle")]) {
    element.disabled = value;
  }
  if (value) message = "working";
  paint();
}

field("login-locale").onclick = () => {
  language = 1 - language;
  deviceStorage.setItem("study-locale", language ? "en" : "zh");
  paint();
};
field("login-theme").onclick = () => {
  theme = theme === "dark" ? "light" : "dark";
  deviceStorage.setItem("study-theme", theme);
  paint();
};
field("show-secret").onclick = event => {
  const showing = secret.type === "password";
  secret.type = showing ? "text" : "password";
  event.target.dataset.copy = showing ? "hide" : "show";
  event.target.setAttribute("aria-pressed", String(showing));
  paint();
};
field("activation-toggle").onclick = async () => {
  if (mode !== "change") return setMode(mode === "activate" ? "signIn" : "activate");
  lock(true);
  try {
    await accountRequest("logout", {}, session.csrf_token);
    accountChannel?.postMessage("changed");
    session = null;
    setMode("signIn");
  } catch {
    message = "network";
  } finally {
    lock(false);
  }
};

for (const input of [secret, replacement, confirmation]) {
  for (const event of ["keydown", "keyup"]) input.addEventListener(event, e => { capsNotice.hidden = !e.getModifierState("CapsLock"); });
  input.addEventListener("blur", () => { capsNotice.hidden = true; });
}

form.onsubmit = async event => {
  event.preventDefault();
  if (submitLogin.disabled) return;
  if (!navigator.cookieEnabled) { message = "cookies"; paint(); return; }
  if ((mode !== "change" && !username.value) || !secret.value || (mode !== "signIn" && !replacement.value)) {
    message = "missing";
    paint();
    return;
  }
  const length = [...replacement.value].length;
  if (mode !== "signIn" && (replacement.value !== confirmation.value || length > 128 ||
      passwordMinimum != null && length < passwordMinimum)) {
    message = replacement.value !== confirmation.value ? "mismatch" : length > 128 ? "passwordTooLong" : "policy";
    paint();
    (message === "mismatch" ? confirmation : replacement).focus();
    return;
  }
  lock(true);
  try {
    session = mode === "activate" ? await accountRequest("activate", {
      username: username.value, activation_code: secret.value, new_password: replacement.value
    }) : mode === "change" ? await accountRequest("password/change", {
      current_password: secret.value, new_password: replacement.value
    }, session.csrf_token) : await accountRequest("login", {username: username.value, password: secret.value});
    try {
      session = await accountRequest("session");
    } catch (error) {
      if (error.status === 401) { message = "cookies"; return; }
      throw error;
    }
    accountChannel?.postMessage("changed");
    if (session.must_change_password) return setMode("change");
    secret.value = replacement.value = confirmation.value = "";
    window.location.replace("/app");
  } catch (error) {
    if (error.message === "E_PASSWORD_POLICY" && error.minimum != null) passwordMinimum = error.minimum;
    message = ({E_AUTH: "denied", E_PASSWORD_POLICY: "policy", E_RATE_LIMIT: "limit", E_BUSY: "busy"})[error.message]
      || (error.status >= 500 ? "busy" : "network");
    if (error.retry > 0) {
      retryUntil = Date.now() + error.retry * 1000;
      clearInterval(cooldown);
      cooldown = setInterval(() => {
        paint();
        if (Date.now() >= retryUntil) clearInterval(cooldown);
      }, 1000);
    }
  } finally {
    lock(false);
  }
};

tabStorage.removeItem("study-access");
tabStorage.removeItem("study-session");
message = new URLSearchParams(window.location.search).has("expired") ? "expired" : null;
paint();
accountRequest("session").then(active => {
  session = active;
  if (active.must_change_password) setMode("change");
  else window.location.replace("/app");
}).catch(error => { if (error.status !== 401 && !message) { message = "busy"; paint(); } });
