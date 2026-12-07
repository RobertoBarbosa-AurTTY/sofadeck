// Small DOM helpers shared by every page.

/** Escapes text for use inside HTML template strings (window titles, app
 * names and song titles come from the PC and must never become markup). */
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

/** The icons in /icons/ui.svg, put into the page once (fetched fresh: a
 * sprite referenced as a file can stay cached without newly added icons). */
export const iconsLoaded = fetch('/icons/ui.svg', { cache: 'no-cache' })
  .then((r) => (r.ok ? r.text() : ''))
  .then((svg) => {
    const box = document.createElement('div');
    box.hidden = true;
    box.innerHTML = svg;
    document.body.prepend(box);
  }, () => {});

/** An icon from the sprite. */
export const icon = (name, cls = '') =>
  `<svg class="i ${cls}" aria-hidden="true"><use href="#${name}"/></svg>`;

export const vibrate = (ms) => navigator.vibrate?.(ms);

export async function getJSON(url) {
  const res = await fetch(url, { cache: 'no-store' });
  if (!res.ok) throw new Error(`${url}: ${res.status}`);
  return res.json();
}
