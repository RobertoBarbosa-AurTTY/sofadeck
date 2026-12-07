// The touchpad: drag to move, tap to click, two fingers to scroll, two-finger
// tap = right click, double-tap and drag = hold. Also the air mouse (point the
// phone; a finger resting on the pad is the clutch).
import { secure } from '../../lib/caps.js';
import { Component, define } from '../../lib/component.js';
import { control, send } from '../../lib/control.js';
import { icon } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { setting, settings } from '../../lib/store.js';
import { toast } from '../../lib/toast.js';
import '../camera-preview/camera-preview.js';

const TAP_MS = 220, TAP_MOVE = 12, DRAG_GAP = 280, SCROLL_STEP = 22;

class Touchpad extends Component {
  render() {
    return `
      <div class="pad">
        <button class="air" aria-label="${t('Mouse no ar (giroscópio)')}" hidden>${icon('air')}<span>${t('Mouse no ar')}</span></button>
        <span class="dot"></span>
        <sd-camera-preview></sd-camera-preview>
        <p class="hint">${t('Arraste para mover · Toque = clique · 2 dedos = rolar')}<br>${t('2 dedos tocando = botão direito · Toque duplo e arraste = segurar')}</p>
      </div>`;
  }

  setup() {
    this.pad = this.$('.pad');
    this.touches = new Map();  // touch id -> {x, y}
    this.gesture = { fingers: 0, start: 0, moved: 0, scrollX: 0, scrollY: 0 };
    this.lastTapEnd = 0;
    this.dragging = false;
    this.acc = { x: 0, y: 0, queued: false };
    this.sens = +setting('sens');
    settings.addEventListener('change', (e) => { if (e.detail === 'sens') this.sens = +setting('sens'); });
    control.addEventListener('status', (e) => this.$('.dot').classList.toggle('ok', e.detail));

    const opts = { passive: false };
    this.pad.addEventListener('touchstart', (e) => this.onStart(e), opts);
    this.pad.addEventListener('touchmove', (e) => this.onMove(e), opts);
    this.pad.addEventListener('touchend', (e) => this.onEnd(e, true), opts);
    this.pad.addEventListener('touchcancel', (e) => this.onEnd(e, false), opts);  // a system gesture: no click
    this.setupAir();
  }

  // Touches on the pad's own buttons and on the camera preview aren't gestures.
  ignored(e) { return e.target.closest('button, sd-camera-preview'); }

  // Mouse motion is summed and sent once per animation frame.
  move(dx, dy) {
    const a = this.acc;
    a.x += dx; a.y += dy;
    if (a.queued) return;
    a.queued = true;
    requestAnimationFrame(() => {
      a.queued = false;
      const x = Math.trunc(a.x), y = Math.trunc(a.y);
      if (x || y) { send(`m ${x} ${y}`); a.x -= x; a.y -= y; }
    });
  }

  accel(d) { return d * this.sens * (1 + Math.min(Math.abs(d), 30) / 12); }

  onStart(e) {
    if (this.ignored(e)) return;
    e.preventDefault();
    const g = this.gesture;
    if (this.touches.size === 0) {
      Object.assign(g, { fingers: 0, start: performance.now(), moved: 0, scrollX: 0, scrollY: 0 });
      if (e.touches.length === 1 && g.start - this.lastTapEnd < DRAG_GAP) { this.dragging = true; send('d 1'); }
    }
    for (const tc of e.changedTouches) this.touches.set(tc.identifier, { x: tc.clientX, y: tc.clientY });
    g.fingers = Math.max(g.fingers, this.touches.size);
    this.pad.classList.add('active');
  }

  onMove(e) {
    e.preventDefault();
    const g = this.gesture;
    let sx = 0, sy = 0, n = 0;
    for (const tc of e.changedTouches) {
      const p = this.touches.get(tc.identifier);
      if (!p) continue;
      const dx = tc.clientX - p.x, dy = tc.clientY - p.y;
      p.x = tc.clientX; p.y = tc.clientY;
      sx += dx; sy += dy; n++;
      g.moved += Math.abs(dx) + Math.abs(dy);
    }
    if (!n) return;
    if (this.touches.size === 1) {
      if (!this.airOn) this.move(this.accel(sx), this.accel(sy));  // in air mode the finger is only the clutch
    } else if (this.touches.size === 2) {
      // natural scrolling: fingers up => content goes down
      g.scrollY -= sy / n; g.scrollX -= sx / n;
      const vy = Math.trunc(g.scrollY / SCROLL_STEP), vx = Math.trunc(g.scrollX / SCROLL_STEP);
      if (vy || vx) { send(`s ${vy} ${vx}`); g.scrollY -= vy * SCROLL_STEP; g.scrollX -= vx * SCROLL_STEP; }
    }
  }

  onEnd(e, canClick) {
    if (this.ignored(e)) return;
    e.preventDefault();
    for (const tc of e.changedTouches) this.touches.delete(tc.identifier);
    if (this.touches.size) return;
    this.pad.classList.remove('active');
    const g = this.gesture, now = performance.now();
    if (this.dragging) {
      send('u 1');
      this.dragging = false;
      this.lastTapEnd = 0;  // a quick second tap becomes a double-click
    } else if (canClick && now - g.start < TAP_MS && g.moved < TAP_MOVE) {
      send(`c ${g.fingers === 1 ? 1 : g.fingers === 2 ? 3 : 2}`);
      this.lastTapEnd = g.fingers === 1 ? now : 0;
    }
  }

  setupAir() {
    const btn = this.$('.air');
    btn.hidden = !(secure && 'DeviceMotionEvent' in window);
    const onGyro = (e) => {
      const r = e.rotationRate;
      if (!r || this.touches.size !== 1) return;
      const dz = (v) => (Math.abs(v || 0) < 3 ? 0 : v);
      const k = this.sens * 0.25 * ((e.interval || 16) / 16);
      this.move(-dz(r.alpha) * k, -dz(r.beta) * k);
    };
    btn.onclick = async () => {
      if (!this.airOn && typeof DeviceMotionEvent.requestPermission === 'function') {
        try { if (await DeviceMotionEvent.requestPermission() !== 'granted') return; } catch { return; }
      }
      this.airOn = !this.airOn;
      btn.classList.toggle('sel', this.airOn);
      if (this.airOn) {
        addEventListener('devicemotion', onGyro);
        toast(t('Encoste o dedo no touchpad e aponte o celular'));
      } else {
        removeEventListener('devicemotion', onGyro);
      }
    };
  }
}

define('sd-touchpad', Touchpad, new URL('touchpad.css', import.meta.url));
