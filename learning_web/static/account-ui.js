"use strict";

async function loadPasswordMinimum() {
  try {
    const response = await fetch("/v1/auth/policy", {cache: "no-store"});
    if (!response.ok) return 8;
    const {minimum_length: minimum} = await response.json();
    return Number.isInteger(minimum) && minimum >= 8 && minimum <= 128 ? minimum : 8;
  } catch {
    return 8;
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
