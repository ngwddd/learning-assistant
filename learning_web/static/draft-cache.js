"use strict";

const draftLifetime = 30 * 60_000;

function createDraftCache(storage, canPersist, {clock = Date.now, legacyHome = false, confirmPersistence} = {}) {
  const tabDrafts = new Map();
  const sensitiveKey = key => key.startsWith("study-web:") &&
    /:(?:answer:|practice:|material-edit:|followup:|recall:answer$|course:content$|home$)/.test(key);

  function load(key) {
    let entry;
    try { entry = JSON.parse(storage.getItem(key) || "null"); }
    catch { storage.removeItem(key); }
    if (legacyHome && entry && key.endsWith(":home") && typeof entry.question === "string" &&
        (!entry.expires || entry.expires > clock())) {
      const {expires, materials, cacheExcerpt, ...fields} = entry;
      write(key, {...fields, cacheExcerpt: cacheExcerpt === true,
        materials: cacheExcerpt === true ? materials : "",
        needsExcerpt: Boolean(fields.needsExcerpt || materials && cacheExcerpt !== true)});
      return tabDrafts.get(key);
    }
    return entry;
  }

  function read(key) {
    if (!key) return null;
    let entry = tabDrafts.get(key);
    if (!entry && canPersist()) {
      entry = load(key);
    }
    if (entry?.expires > clock()) {
      tabDrafts.set(key, entry);
      return entry.value;
    }
    tabDrafts.delete(key);
    storage.removeItem(key);
    return null;
  }

  function write(key, value, {persistentValue = value} = {}) {
    if (!key) return false;
    tabDrafts.delete(key);
    storage.removeItem(key);
    if (value == null) return false;
    const entry = {value, expires: confirmPersistence && !canPersist() ? Infinity : clock() + draftLifetime};
    tabDrafts.set(key, entry);
    if (persistentValue != null && canPersist()) {
      const save = () => {
        if (tabDrafts.get(key) === entry && entry.expires > clock() && canPersist()) {
          storage.setItem(key, JSON.stringify({value: persistentValue, expires: entry.expires}));
          return true;
        }
        return false;
      };
      if (confirmPersistence) return confirmPersistence().then(allowed => allowed && save()).catch(() => false);
      return save();
    }
    return false;
  }

  function sweep({all = false, persistedOnly = false} = {}) {
    const now = clock();
    for (const [key, entry] of tabDrafts) {
      if (!persistedOnly && (all || entry.expires <= now)) tabDrafts.delete(key);
    }
    for (const key of Object.keys(storage)) {
      const recallPosition = key.startsWith("study-web:") && key.endsWith(":recall");
      if (!sensitiveKey(key) && !recallPosition) continue;
      if (recallPosition && persistedOnly) continue;
      const entry = load(key);
      if (all || !(entry?.expires > now) || !recallPosition && (!canPersist() || !Object.hasOwn(entry, "value"))) {
        storage.removeItem(key);
      }
    }
  }
  return {read, write, sweep, clearMemory: () => tabDrafts.clear()};
}
