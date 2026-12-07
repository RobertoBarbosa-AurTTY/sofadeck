// What the PC is playing (MPRIS: Spotify, mpv, browser tabs...), with
// previous / play-pause / next and a seek bar. Hidden when nothing plays.
import { Component, define } from '../../lib/component.js';
import { send } from '../../lib/control.js';
import { icon, vibrate } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { pcState, refresh } from '../../lib/pc-state.js';
import { setting, settings } from '../../lib/store.js';

const SEEK_GRACE = 2500;  // ms the bar ignores the PC after the user moved it

class NowPlaying extends Component {
  render() {
    return `
      <img class="art" alt="" hidden>
      <div class="info">
        <div class="title"></div>
        <div class="artist"></div>
        <input class="pos" type="range" min="0" max="1" step="1" value="0" aria-label="${t('Posição')}">
      </div>
      <button class="icon-btn" data-media="previous" aria-label="${t('Anterior')}">${icon('prev')}</button>
      <button class="icon-btn play" data-media="play-pause" aria-label="${t('Tocar/pausar')}">${icon('play', 'when-paused')}${icon('pause', 'when-playing')}</button>
      <button class="icon-btn" data-media="next" aria-label="${t('Próxima')}">${icon('next')}</button>`;
  }

  setup() {
    this.hidden = true;
    this.classList.add('card');
    this.seeking = 0;
    const art = this.$('.art'), pos = this.$('.pos');
    art.onerror = () => { art.dataset.bad = ''; art.hidden = true; };  // stays hidden until the track changes
    pos.oninput = () => { this.seeking = Date.now(); };
    pos.onchange = () => { this.seeking = Date.now(); send(`media seek ${pos.value}`); };
    for (const b of this.$$('[data-media]')) {
      b.onclick = () => { send(`media ${b.dataset.media}`); vibrate(15); setTimeout(refresh, 300); };
    }
    pcState.addEventListener('state', (e) => { this.media = e.detail.media || {}; this.paint(); });
    settings.addEventListener('change', (e) => { if (e.detail === 'showmedia') this.paint(); });
  }

  paint() {
    const m = this.media || {};
    this.hidden = setting('showmedia') !== '1' || !m.status;
    if (this.hidden) return;
    this.$('.title').textContent = m.title || m.player;
    this.$('.artist').textContent = m.artist || m.player;
    this.$('.play').classList.toggle('playing', m.status === 'playing');

    const art = this.$('.art');
    const src = m.art === '/art' ? `/art?t=${encodeURIComponent(m.title)}` : m.art || '';
    if (art.dataset.src !== src) {
      art.dataset.src = src;
      delete art.dataset.bad;
      if (src) art.src = src;
    }
    art.hidden = !src || 'bad' in art.dataset;

    const pos = this.$('.pos');
    pos.hidden = !m.length;
    if (m.length && Date.now() - this.seeking > SEEK_GRACE) {
      pos.max = Math.round(m.length);
      pos.value = Math.round(m.position);
    }
  }
}

define('sd-now-playing', NowPlaying, new URL('now-playing.css', import.meta.url));
