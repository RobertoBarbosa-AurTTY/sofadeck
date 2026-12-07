// Settings and lists kept on the phone (each phone has its own).
const PREFIX = 'sofadeck.';

export const store = {
  // Settings saved before the prefix existed are still read once.
  get(key, fallback) {
    try { return localStorage.getItem(PREFIX + key) ?? localStorage.getItem(key) ?? fallback; } catch { return fallback; }
  },
  set(key, value) {
    try { localStorage.setItem(PREFIX + key, value); } catch {}
  },
  getJSON(key, fallback) {
    try { return JSON.parse(this.get(key)) ?? fallback; } catch { return fallback; }
  },
  setJSON(key, value) { this.set(key, JSON.stringify(value)); },
};

const DEFAULTS = { lat: '0.15', sens: '1.6', showmedia: '1', showctx: '1', camface: 'user' };

/** User settings with defaults; `settings` fires "change" (detail = key). */
export const settings = new EventTarget();
export const setting = (key) => store.get(key, DEFAULTS[key]);
export function setSetting(key, value) {
  store.set(key, value);
  settings.dispatchEvent(new CustomEvent('change', { detail: key }));
}
