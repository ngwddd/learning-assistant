"use strict";

const draftLifetime = 30 * 60_000;

function createDraftCache(storage, canPersist, {clock = Date.now, legacyHome = false, confirmPersistence,
  pausePersistence = () => false} = {}) {
  const tabDrafts = new Map();
  const sensitiveKey = key => key.startsWith("study-web:") &&
    /:(?:answer:|practice:|material-edit:|followup:|exam-draft:|recall:answer$|course:content$|home$)/.test(key);

  function remove(key) {
    try { storage.removeItem(key); } catch { /* Storage can be disabled for this tab. */ }
  }

  function load(key) {
    let entry;
    try { entry = JSON.parse(storage.getItem(key) || "null"); }
    catch { remove(key); }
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
    if (!pausePersistence()) remove(key);
    return null;
  }

  function write(key, value, {persistentValue = value, urgent = false} = {}) {
    if (!key) return false;
    tabDrafts.delete(key);
    if (value == null || persistentValue == null || !canPersist() && !pausePersistence()) remove(key);
    if (value == null) return false;
    const entry = {value, expires: confirmPersistence && !canPersist() ? Infinity : clock() + draftLifetime};
    tabDrafts.set(key, entry);
    if (persistentValue != null && canPersist()) {
      const save = () => {
        if (tabDrafts.get(key) === entry && entry.expires > clock() && canPersist()) {
          try {
            return storage.setItem(key, JSON.stringify({value: persistentValue, expires: entry.expires})) !== false;
          } catch { return false; }
        }
        return false;
      };
      if (confirmPersistence) {
        const ready = urgent ? Promise.resolve() : new Promise(resolve => setTimeout(resolve, 450));
        return ready.then(async () =>
          tabDrafts.get(key) === entry && canPersist() && await confirmPersistence() && save()).catch(() => false);
      }
      return save();
    }
    return false;
  }

  function sweep({all = false, persistedOnly = false} = {}) {
    const now = clock();
    for (const [key, entry] of tabDrafts) {
      if (!persistedOnly && (all || entry.expires <= now)) tabDrafts.delete(key);
    }
    let keys;
    try { keys = storage.keys ? storage.keys() : Object.keys(storage); } catch { return; }
    for (const key of keys) {
      const recallPosition = key.startsWith("study-web:") && key.endsWith(":recall");
      if (!sensitiveKey(key) && !recallPosition) continue;
      if (recallPosition && persistedOnly) continue;
      if (!all && pausePersistence() && !recallPosition) continue;
      const entry = load(key);
      if (all || !(entry?.expires > now) || !recallPosition &&
          ((!canPersist() && !pausePersistence()) || !Object.hasOwn(entry, "value"))) {
        remove(key);
      }
    }
  }
  return {read, write, sweep, clearMemory: () => tabDrafts.clear()};
}
