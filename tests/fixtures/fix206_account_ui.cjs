const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const read = name => fs.readFileSync('learning_web/static/' + name, 'utf8');
const context = vm.createContext({console, AbortController, DOMException, Blob, URL,
  BroadcastChannel: undefined});
const run = vm.runInContext(`(async () => {
  ${read('account-ui.js')}
  function dom(tag = '', text = '') {
    return {tag, text, children: [], attrs: {}, value: '',
      append(...children) { this.children.push(...children); },
      replaceChildren(...children) { this.children = children; },
      setAttribute(key, value) { this.attrs[key] = value; }, addEventListener() {}, focus() {}};
  }
  const $ = () => dom(), section = text => dom('section', text), node = dom;
  const button = (text, click) => Object.assign(dom('button', text), {click});
  const actions = (area, ...children) => area.append(...children);
  const input = (name, area, setup) => { const control = dom('input', name); setup(control); area.append(control); return control; };
  const selection = name => dom('select', name);
  const result = dom('result');
  function show() { result.replaceChildren(); }
  function resetView() { state.view.abort(); state.view = new AbortController(); }
  function focusLearningResult() {}
  function translate(text) { return text; }
  const state = {view: new AbortController(), workspace: new AbortController(), account: {csrf_token: 'synthetic'}};
  let saved = {revision: 1, locale: 'zh', display_name: 'Demo', timezone: 'UTC', draft_policy: 'off', deletion_request: {}};
  let studyLocale = 'zh', failSessions = false, sweeps = 0;
  const draftCache = {sweep() { sweeps++; }};
  function sensitiveDraftAllowed() { return false; }
  const tracked = {};
  let sessions = [
    {id: '11111111-fixture', device: 'Windows', last_seen_at: 2},
    {id: '22222222-fixture', device: 'Windows', last_seen_at: 1}
  ];
  const reply = (code, body, retry = 0) => ({status: code, ok: code === 200, headers: {get: () => retry},
    json: async () => typeof body === 'string' ? JSON.parse(body) : body,
    text: async () => typeof body === 'string' ? body : JSON.stringify(body)});
  async function fetch(path, options) {
    if (path.endsWith('/auth/policy')) return reply(503, {code: 'E_BUSY'});
    if (path.endsWith('/profile/me')) return reply(200, saved);
    if (path.endsWith('/profile/update')) {
      const update = JSON.parse(options.body);
      return reply(200, saved = {...saved, ...update, revision: saved.revision + 1});
    }
    if (path.endsWith('/auth/sessions')) return failSessions ? reply(503, {code: 'E_BUSY'}) : reply(200, {sessions});
    if (path.endsWith('/privacy/cancel-delete')) return reply(200, saved = {...saved, deletion_request: null});
    if (path.endsWith('/auth/session/revoke')) {
      const {current_password: password} = JSON.parse(options.body);
      return password === 'wrong' ? reply(401, {code: 'E_AUTH'}) : reply(429, {code: 'E_RATE_LIMIT'}, 5);
    }
    if (path.endsWith('/auth/password/change')) return reply(400, {code: 'E_PASSWORD_POLICY', minimum_length: 20});
    return new Promise(resolve => tracked[path] = resolve);
  }
  const all = root => [root, ...root.children.flatMap(all)];
  const find = (tag, text) => all(result).find(n => n.tag === tag && n.text === text);
  const raw = '{"records":{"study":{"duration":4.0}},"section_sha256":{"study":"synthetic"}}';
  await privacyCenter();
  const names = all(result).filter(n => n.tag === 'button' && n.text === '撤销这个会话').map(n => n.attrs['aria-label']);
  const secret = find('input', '当前密码');
  secret.value = 'synthetic';
  const quick = find('button', '查看账号数据导出').click();
  secret.value = 'synthetic';
  const full = find('button', '导出结构化学习记录').click();
  tracked['/v1/privacy/export-full'](reply(200, raw));
  await full;
  tracked['/v1/privacy/export'](reply(200, {study: {notes: {records: Array(47).fill({}), truncated: true}}}));
  await quick;
  const downloads = all(result).filter(n => n.tag === 'a').map(n => ({href: n.href, file: n.download}));
  const warning = all(result).find(n => n.attrs.role === 'status' && n.text.includes('47'))?.text;

  let badCredential, wait, recoveredMinimum;
  try { await identityRequest('auth/session/revoke', {current_password: 'wrong'}); } catch (error) { badCredential = error.message; }
  try { await identityRequest('auth/session/revoke', {current_password: 'ordinary'}); } catch (error) { wait = error.retry; }
  try { await accountRequest('password/change', {}, 'synthetic'); } catch (error) { recoveredMinimum = error.minimum; }
  const fallbackMinimum = await loadPasswordMinimum();

  secret.value = 'synthetic';
  await find('button', '撤回删除请求').click();
  failSessions = true;
  await find('button', '保存设置').click();
  const savedAndRetry = Boolean(find('p', '设置已保存。') && find('button', '重新加载登录会话'));
  failSessions = false;
  await find('button', '重新加载登录会话').click();
  const sessionsRecovered = Boolean(find('button', '撤销这个会话'));
  return {names, downloads, warning, badCredential, wait, fallbackMinimum, recoveredMinimum, sweeps, savedAndRetry,
    sessionsRecovered, raw};
})()`, context);

(async () => {
  // Keep the captured Blob content even when the owning page revokes a URL.
  const original = URL.createObjectURL;
  const blobs = new Map();
  URL.createObjectURL = function (blob) { const url = original.call(URL, blob); blobs.set(url, blob); return url; };
  try {
    const out = await run;
    assert.equal(new Set(out.names).size, 2);
    assert.match(out.names[0], /11111111/);
    assert.equal(out.downloads.length, 2);
    const full = out.downloads.find(item => item.file === 'learning-assistant-structured.json');
    assert.equal(await blobs.get(full.href).text(), out.raw);
    assert.match(out.warning, /47/);
    assert.match(out.badCredential, /当前密码不正确或登录已过期/);
    assert.equal(out.wait, 5);
    assert.equal(out.fallbackMinimum, null);
    assert.equal(out.recoveredMinimum, 20);
    assert.equal(out.sweeps, 0);
    assert.equal(out.savedAndRetry, true);
    assert.equal(out.sessionsRecovered, true);
    console.log('account UI regression checks passed');
  } finally { URL.createObjectURL = original; }
})().catch(error => { console.error(error); process.exitCode = 1; });
