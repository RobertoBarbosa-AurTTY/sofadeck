// What the PC is playing (MPRIS: YouTube in a browser, VLC, Spotify, mpv...).
// A floating bubble with the player's icon, which the finger can drag around
// (it sticks to the nearest side); tapping it opens a popup with the cover,
// the seek bar and previous / play-pause / next. Hidden when nothing plays.
// With several players open (VLC and a YouTube tab...) the bubble shows how
// many and the popup lets the phone pick which one it shows and controls.
// "Continue on phone" pauses a local file (VLC, mpv...) on the PC and plays
// it here, in a player on this page.
import { define } from '../../lib/component.js';
import { send } from '../../lib/control.js';
import { esc, icon, vibrate } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { pcState, refresh } from '../../lib/pc-state.js';
import { Sheet } from '../../lib/sheet.js';
import { setting, settings, store } from '../../lib/store.js';
import { toast } from '../../lib/toast.js';

const SEEK_GRACE = 2500;  // ms the bar ignores the PC after the user moved it
const TAP_SLOP = 8;       // px a finger may move and still count as a tap
const MARGIN = 8;         // px between the bubble and the screen's edge

const clock = (s) => {
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, sec = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
};

class NowPlaying extends Sheet {
  render() {
    return `
      <button class="bubble" aria-label="${t('O que está tocando')}">
        <img class="app" alt="">
        ${icon('play', 'fallback')}
        <span class="state">${icon('pause')}</span>
        <span class="count" hidden></span>
      </button>
      ${this.sheet(`<span class="player"></span>`, `
        <div class="players" hidden></div>
        <div class="cover"><img class="art" alt=""></div>
        <div class="title"></div>
        <div class="artist"></div>
        <div class="seek">
          <input class="pos" type="range" min="0" max="1" step="1" value="0" aria-label="${t('Posição')}">
          <div class="times"><span class="now"></span><span class="total"></span></div>
        </div>
        <div class="controls">
          <button class="icon-btn" data-media="previous" aria-label="${t('Anterior')}">${icon('prev')}</button>
          <button class="icon-btn play" data-media="play-pause" aria-label="${t('Tocar/pausar')}">${icon('play', 'when-paused')}${icon('pause', 'when-playing')}</button>
          <button class="icon-btn" data-media="next" aria-label="${t('Próxima')}">${icon('next')}</button>
        </div>
        <button class="handoff" hidden>${icon('to-phone')}<span>${t('Continuar no celular')}</span></button>`)}
      <dialog class="phone-player">
        <div class="bar">
          <span class="name"></span>
          <button class="icon-btn to-pc" aria-label="${t('Continuar no PC')}">${icon('to-pc')}</button>
          <button class="icon-btn close" aria-label="${t('Fechar')}">${icon('x')}</button>
        </div>
        <video controls playsinline></video>
      </dialog>`;
  }

  setup() {
    super.setup();
    this.dialog.classList.add('now-playing');
    this.bubble = this.$('.bubble');
    this.bubble.hidden = true;
    this.seeking = 0;

    const app = this.$('.app');
    app.onerror = () => { app.hidden = true; };
    const art = this.$('.art');
    art.onerror = () => { art.dataset.bad = ''; art.hidden = true; };  // stays hidden until the track changes

    const pos = this.$('.pos');
    pos.oninput = () => { this.seeking = Date.now(); this.$('.now').textContent = clock(pos.value); };
    pos.onchange = () => { this.seeking = Date.now(); this.media_(`seek ${pos.value}`); };
    for (const b of this.$$('[data-media]')) {
      b.onclick = () => { this.media_(b.dataset.media); vibrate(15); setTimeout(refresh, 300); };
    }
    this.$('.players').onclick = (e) => {
      const b = e.target.closest('[data-player]');
      if (!b) return;
      this.selected = b.dataset.player;
      this.seeking = 0;
      vibrate(10);
      this.paint();
    };

    this.$('.handoff').onclick = () => this.handoff();
    this.player = this.$('dialog.phone-player');
    this.video = this.$('video');
    this.video.onerror = () => { if (this.player.open) toast(t('Este celular não consegue tocar esse arquivo.'), 3000); };
    this.$('.phone-player .close').onclick = () => this.player.close();
    this.$('.phone-player .to-pc').onclick = () => this.backToPC();
    this.player.addEventListener('close', () => { this.video.pause(); this.video.removeAttribute('src'); this.video.load(); });

    this.drag();
    addEventListener('resize', () => this.place());
    pcState.addEventListener('state', (e) => {
      this.players = e.detail.players || [];
      this.fallback = e.detail.media || {};
      this.paint();
    });
    settings.addEventListener('change', (e) => { if (e.detail === 'showmedia') this.paint(); });
  }

  /** Drag the bubble anywhere; on release it sticks to the nearer side. A
   * touch that barely moves is a tap and opens the popup. */
  drag() {
    const b = this.bubble;
    let start = null;
    b.onpointerdown = (e) => {
      b.setPointerCapture(e.pointerId);
      const r = b.getBoundingClientRect();
      start = { x: e.clientX, y: e.clientY, dx: e.clientX - r.left, dy: e.clientY - r.top, moved: false };
    };
    b.onpointermove = (e) => {
      if (!start) return;
      if (!start.moved && Math.hypot(e.clientX - start.x, e.clientY - start.y) < TAP_SLOP) return;
      start.moved = true;
      b.classList.add('dragging');
      b.style.left = `${e.clientX - start.dx}px`;
      b.style.top = `${e.clientY - start.dy}px`;
    };
    b.onpointerup = (e) => {
      if (!start) return;
      const { moved } = start;
      start = null;
      b.classList.remove('dragging');
      this.dragged = moved;
      if (!moved) return;
      const r = b.getBoundingClientRect();
      store.setJSON('bubble', {
        side: r.left + r.width / 2 < innerWidth / 2 ? 'l' : 'r',
        y: (r.top + r.height / 2) / innerHeight,
      });
      this.place();
      vibrate(10);
    };
    // Opened on click, not pointerup: the click that follows would land on
    // the popup's backdrop and close it again.
    b.onclick = () => { if (!this.dragged) this.open(); this.dragged = false; };
    b.onpointercancel = () => { start = null; b.classList.remove('dragging'); this.place(); };
  }

  place() {
    const b = this.bubble;
    const { side = 'r', y = 0.62 } = store.getJSON('bubble', {});
    const size = b.offsetWidth || 56;
    const top = Math.min(Math.max(y * innerHeight - size / 2, MARGIN), innerHeight - size - MARGIN);
    b.style.top = `${top}px`;
    b.style.left = side === 'l' ? `${MARGIN}px` : `${innerWidth - size - MARGIN}px`;
  }

  /** A media command for the player on show. */
  media_(cmd, id = this.media?.id) {
    send(id ? `media @${id} ${cmd}` : `media ${cmd}`);
  }

  paint() {
    // The player the phone picked, while it is still open; else the PC's choice.
    const players = this.players || [];
    const m = this.media = players.find((p) => p.id === this.selected) || this.fallback || {};
    const count = this.$('.count');
    count.hidden = players.length < 2;
    count.textContent = players.length;
    const show = setting('showmedia') === '1' && !!m.status;
    if (this.bubble.hidden === show) {
      this.bubble.hidden = !show;
      if (show) this.place();
    }
    if (!show) {
      if (this.dialog.open) this.close();
      return;
    }
    const playing = m.status === 'playing';
    this.bubble.classList.toggle('playing', playing);
    this.$('.play').classList.toggle('playing', playing);

    const app = this.$('.app');
    const appSrc = m.icon ? `/media-icon?n=${encodeURIComponent(m.icon)}` : '';
    if (app.dataset.src !== appSrc) {
      app.dataset.src = appSrc;
      app.hidden = !appSrc;
      if (appSrc) app.src = appSrc;
    }

    if (!this.dialog.open) return;
    const list = this.$('.players');
    list.hidden = players.length < 2;
    list.innerHTML = list.hidden ? '' : players.map((p) => `
      <button class="${p.id === m.id ? 'chosen' : ''}" data-player="${esc(p.id)}">
        ${p.icon ? `<img src="/media-icon?n=${encodeURIComponent(p.icon)}" alt="">` : ''}
        <span class="name"><b>${esc(p.source || p.player)}</b><small>${esc(p.title || '')}</small></span>${p.status === 'playing' ? icon('play', 'live') : ''}
      </button>`).join('');
    this.$('.player').innerHTML = `${appSrc && !app.hidden ? `<img src="${esc(appSrc)}" alt="">` : ''}${esc(m.source || m.player || '')}`;
    this.$('.title').textContent = m.title || m.player;
    this.$('.artist').textContent = m.artist || '';

    const art = this.$('.art');
    const src = m.art === '/art' ? `/art?p=${encodeURIComponent(m.id)}&t=${encodeURIComponent(m.title)}` : m.art || '';
    if (art.dataset.src !== src) {
      art.dataset.src = src;
      delete art.dataset.bad;
      if (src) art.src = src;
    }
    art.hidden = !src || 'bad' in art.dataset;
    this.$('.cover').hidden = art.hidden;

    const pos = this.$('.pos');
    this.$('.seek').hidden = !m.length;
    if (m.length && Date.now() - this.seeking > SEEK_GRACE) {
      pos.max = Math.round(m.length);
      pos.value = Math.round(m.position);
      this.$('.now').textContent = clock(m.position);
    }
    this.$('.total').textContent = clock(m.length);
    this.$('.handoff').hidden = !m.file;
  }

  /** Pause the PC and carry on here, from the same second. */
  handoff() {
    const m = this.media || {};
    if (!m.file) return;
    const at = Math.floor(m.position || 0);
    this.handedOff = m.id;
    this.media_('pause');
    this.close();
    this.$('.phone-player .name').textContent = m.title || '';
    this.video.src = `/media-file?p=${encodeURIComponent(m.id)}&t=${encodeURIComponent(m.title || '')}`;
    this.video.addEventListener('loadedmetadata', () => { this.video.currentTime = at; }, { once: true });
    this.player.showModal();
    this.video.play().catch(() => {});
    vibrate(20);
    setTimeout(refresh, 400);
  }

  /** Back to the PC, from where the phone stopped. */
  backToPC() {
    const at = Math.floor(this.video.currentTime || 0);
    this.player.close();
    this.media_(`seek ${at}`, this.handedOff);
    this.media_('play', this.handedOff);
    vibrate(20);
    setTimeout(refresh, 400);
  }

  open() {
    super.open();
    this.paint();
    refresh();
  }
}

define('sd-now-playing', NowPlaying, new URL('now-playing.css', import.meta.url));
