// Tilt steering (pad mode): hold the phone like a wheel and turning it moves
// the left stick sideways. The angle when it is switched on counts as straight.
import { mode } from './mode.js';

let rest = null;
export const tilt = { x: null };  // steering -1..1, or null when off

function onMotion(e) {
  const g = e.accelerationIncludingGravity;
  if (!g || g.x == null) return;
  const angle = Math.atan2(g.y, g.x) * 180 / Math.PI;
  rest ??= angle;
  let d = angle - rest;
  if (d > 180) d -= 360; else if (d < -180) d += 360;
  const flip = (screen.orientation?.angle ?? 90) === 270 ? -1 : 1;
  tilt.x = Math.max(-1, Math.min(1, (flip * d) / 40));
  mode.axis('lx', Math.abs(tilt.x) < 0.05 ? 0 : tilt.x);
}

/** Turns steering on or off; resolves to whether it is on. */
export async function setTilt(on) {
  if (on && typeof DeviceMotionEvent?.requestPermission === 'function') {
    try { on = await DeviceMotionEvent.requestPermission() === 'granted'; } catch { on = false; }
  }
  if (on) {
    rest = null;
    tilt.x = 0;
    addEventListener('devicemotion', onMotion);
  } else if (tilt.x !== null) {
    removeEventListener('devicemotion', onMotion);
    tilt.x = null;
    mode.axis('lx', 0);
  }
  return on;
}
