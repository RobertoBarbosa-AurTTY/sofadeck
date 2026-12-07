// Small DOM helpers shared by every page.

/** Escapes text for use inside HTML template strings (window titles, app
 * names and song titles come from the PC and must never become markup). */
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

/** An icon from the sprite in /icons/ui.svg. */
export const icon = (name, cls = '') =>
  `<svg class="i ${cls}" aria-hidden="true"><use href="/icons/ui.svg#${name}"/></svg>`;

export const vibrate = (ms) => navigator.vibrate?.(ms);

export async function getJSON(url) {
  const res = await fetch(url, { cache: 'no-store' });
  if (!res.ok) throw new Error(`${url}: ${res.status}`);
  return res.json();
}
