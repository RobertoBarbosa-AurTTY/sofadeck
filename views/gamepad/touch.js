// Touches to button presses. Buttons: on every touch event we look at what is
// under each finger, so sliding from one button to another (or across two)
// works like a real pad. Sticks: a finger that starts on a stick stays bound
// to it until lifted.
import { vibrate } from '../lib/dom.js';
import { mode } from './mode.js';
import { tilt } from './tilt.js';

const DEAD = 0.35;          // keys mode: how far a stick moves before it presses
const held = new Set();     // keys down now
const sticks = new Map();   // touch id -> {el, cx, cy, side, keys}
let root;

/** Presses exactly the keys in `want`, releasing the others. */
export function setKeys(want) {
  for (const k of held) if (!want.has(k)) { held.delete(k); mode.press(k, false); }
  for (const k of want) if (!held.has(k)) { held.add(k); mode.press(k, true); vibrate(12); }
  for (const el of root.querySelectorAll('[data-k]')) {
    el.classList.toggle('pressed', el.dataset.k.split(' ').every((k) => want.has(k)));
  }
}

/** Lets go of everything (page hidden, mode switched, reconnected). */
export function releaseAll() {
  setKeys(new Set());
  mode.centerAxes();
}

export const forget = () => { held.clear(); mode.axes.clear(); };

// The left stick's x belongs to the wheel while steering is on.
const steering = (s) => s.side === 'l' && tilt.x !== null;

/** Moves a stick's knob; returns the keys it presses (keys mode). */
function moveStick(s, x, y) {
  const r = s.el.offsetWidth / 2;
  let dx = (x - s.cx) / r, dy = (y - s.cy) / r;
  const len = Math.hypot(dx, dy);
  if (len > 1) { dx /= len; dy /= len; }
  s.el.querySelector('.knob').style.transform = `translate(calc(-50% + ${dx * r * 0.6}px), calc(-50% + ${dy * r * 0.6}px))`;
  if (mode.pad) {  // real analog values, with a small dead zone in the middle
    const k = len < 0.08 ? 0 : 1;
    if (!steering(s)) mode.axis(`${s.side}x`, dx * k);
    mode.axis(`${s.side}y`, dy * k);
    return [];
  }
  if (len < DEAD) return [];
  const [up, left, down, right] = s.keys;
  const a = Math.atan2(dy, dx) * 180 / Math.PI;  // 0 = right, 90 = down
  const out = [];
  if (a > -67.5 && a < 67.5) out.push(right);
  if (a > 112.5 || a < -112.5) out.push(left);
  if (a > 22.5 && a < 157.5) out.push(down);
  if (a < -22.5 && a > -157.5) out.push(up);
  return out;
}

function grabSticks(e) {
  for (const tc of e.changedTouches) {
    const el = document.elementFromPoint(tc.clientX, tc.clientY)?.closest('.stick');
    if (!el) continue;
    const b = el.getBoundingClientRect();
    sticks.set(tc.identifier, { el, cx: b.left + b.width / 2, cy: b.top + b.height / 2, side: el.dataset.side, keys: el.dataset.keys.split(' ') });
    el.classList.add('pressed');
  }
}

function dropSticks(alive) {
  for (const [id, s] of sticks) {
    if (alive.has(id)) continue;
    s.el.classList.remove('pressed');
    s.el.querySelector('.knob').style.transform = '';
    if (mode.pad) {
      if (!steering(s)) mode.axis(`${s.side}x`, 0);
      mode.axis(`${s.side}y`, 0);
    }
    sticks.delete(id);
  }
}

function update(e) {
  e.preventDefault();
  if (e.type === 'touchstart') grabSticks(e);
  const want = new Set(), alive = new Set();
  for (const tc of e.touches) {
    alive.add(tc.identifier);
    const s = sticks.get(tc.identifier);
    const keys = s
      ? moveStick(s, tc.clientX, tc.clientY)
      : document.elementFromPoint(tc.clientX, tc.clientY)?.closest('[data-k]')?.dataset.k.split(' ') || [];
    for (const k of keys) want.add(k);
  }
  dropSticks(alive);
  setKeys(want);
}

export function bindTouch(el) {
  root = el;
  for (const ev of ['touchstart', 'touchmove', 'touchend', 'touchcancel']) {
    el.addEventListener(ev, (e) => {
      if (!e.target.closest('a, button')) update(e);  // the top bar's links still work
    }, { passive: false });
  }
}
