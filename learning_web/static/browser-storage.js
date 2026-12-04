"use strict";

function safeBrowserStorage(access) {
  const transient = new Map();
  const removed = new Set();
  return {
    keys() {
      let persisted = [];
      try { persisted = Object.keys(access()); } catch {}
      return [...new Set([...persisted, ...transient.keys()])].filter(key => !removed.has(key));
    },
    getItem(key) {
      if (removed.has(key)) return null;
      if (transient.has(key)) return transient.get(key);
      try { return access().getItem(key); } catch { return null; }
    },
    setItem(key, value) {
      removed.delete(key);
      try {
        access().setItem(key, value);
        transient.delete(key);
        return true;
      } catch {
        transient.set(key, String(value));
        return false;
      }
    },
    removeItem(key) {
      transient.delete(key);
      try {
        access().removeItem(key);
        removed.delete(key);
      } catch { removed.add(key); }
    },
    json(key) {
      try { return JSON.parse(this.getItem(key) || "null"); }
      catch { this.removeItem(key); return null; }
    }
  };
}

const tabStorage = safeBrowserStorage(() => window.sessionStorage);
const deviceStorage = safeBrowserStorage(() => window.localStorage);
