"use strict";

function stableBody(value) {
  if (Array.isArray(value)) return value.map(stableBody);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort().map(key => [key, stableBody(value[key])]));
  }
  return value;
}

async function requestHash(value) {
  const bytes = new TextEncoder().encode(JSON.stringify(stableBody(value)));
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
}

const readOnlyRoutes = new Set(["workspace/recent", "quiz/state", "exam/state", "media/list", "learning/state", "memory/list", "plans/history", "learning/sources",
  "knowledge/intent", "learning/review_tasks", "plans/compare", "network/list", "network/detail", "profile/abilities", "library/list", "library/detail", "library/versions", "profile/preferences", "learning/diagnostics", "model/status", "domain/strategy", "domain/execution", "memory/items", "memory/merge_candidates", "memory/current_recall", "memory/stats", "memory/round", "practice/list", "agenda/today"]);
readOnlyRoutes.add("library/extract");
readOnlyRoutes.add("learning/feedback");
readOnlyRoutes.add("exam/history");
readOnlyRoutes.add("quiz/history");
readOnlyRoutes.add("quiz/rounds");
readOnlyRoutes.add("memory/preview_import");

async function workspaceNamespace(token) {
  if (token.startsWith("account:")) return "study-web:" + token;
  return "study-web:" + await requestHash(token);
}

async function requestKey(path, data, token, logicalId) {
  if (readOnlyRoutes.has(path) || (path === "learning/lesson" && data.activity?.action === "view")
      || (path === "learning/graduate" && data.preview === true)) return {key: "", completed() {}};
  if (logicalId) return {key: logicalId, completed() {}};
  const scope = await workspaceNamespace(token);
  const fingerprint = await requestHash([path, data]);
  const cacheKey = scope + ":request:" + fingerprint;
  const storage = typeof tabStorage === "undefined" ? globalThis.sessionStorage : tabStorage;
  let key = storage.getItem(cacheKey);
  if (!key) {
    key = crypto.randomUUID();
    storage.setItem(cacheKey, key);
  }
  return {key, completed() { storage.removeItem(cacheKey); }};
}

function uncertainResponse(status, code) {
  return [408, 429, 500, 502, 503, 504].includes(status) || code === "E_MODEL_BUSY";
}

if (typeof module !== "undefined") module.exports = {stableBody, requestKey, uncertainResponse, workspaceNamespace};
