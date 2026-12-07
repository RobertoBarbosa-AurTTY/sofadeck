// The PC's state (volume, focused window, what is playing), polled every 2 s
// while the page is visible. `pcState` fires "state" with the JSON.
import { getJSON } from './dom.js';

export const pcState = new EventTarget();
let paused = false;

export async function refresh() {
  try {
    const detail = await getJSON('/state');
    pcState.dispatchEvent(new CustomEvent('state', { detail }));
  } catch {}
}

export function startPolling() {
  refresh();
  setInterval(() => { if (!document.hidden && !paused) refresh(); }, 2000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
}

/** Stops polling while something covers the page (the game pad). */
export const pausePolling = (on) => { paused = on; };
