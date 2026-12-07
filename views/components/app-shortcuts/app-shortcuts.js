// A row of buttons for the focused app: browser and player keys, or a link to
// the right game pad for emulators.
import { Component, define } from '../../lib/component.js';
import { send } from '../../lib/control.js';
import { esc, vibrate } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { pcState } from '../../lib/pc-state.js';
import { setting, settings } from '../../lib/store.js';
import { openGame } from '../game-pads/game-pads.js';

const RULES = [
  { re: /firefox|librewolf|chrom|brave|vivaldi|opera|zen|epiphany|qutebrowser|floorp|waterfox/i, keys: [
    ['←', 'alt+Left'], ['→', 'alt+Right'], ['Recarregar', 'F5'], ['Nova aba', 'ctrl+t'], ['Fechar aba', 'ctrl+w'], ['Reabrir aba', 'ctrl+shift+t'], ['Tela cheia', 'F11']] },
  { re: /^(mpv|vlc|celluloid|totem|haruna|smplayer|io\.github\.celluloid_player\.celluloid)$/i, keys: [
    ['⏯', 'space'], ['−5s', 'Left'], ['+5s', 'Right'], ['Mudo', 'm'], ['Tela cheia', 'f']] },
  { re: /pcsx2/i, pads: [['Abrir controle PS2', '/ps2']] },
  { re: /snes9x|bsnes|zsnes/i, pads: [['Abrir controle SNES', '/snes']] },
  { re: /retroarch|steam|dolphin|ppsspp|duckstation|rpcs3|cemu|lutris|heroic|gzdoom|luanti|minetest/i, pads: [['Controle PS2', '/ps2'], ['Controle SNES', '/snes']] },
];

class AppShortcuts extends Component {
  setup() {
    this.hidden = true;
    this.app = '';
    this.shown = null;  // the app the buttons were drawn for
    this.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (b?.dataset.key) { send(`k ${b.dataset.key}`); vibrate(12); }
      if (b?.dataset.pad) openGame(b.dataset.pad);
    });
    pcState.addEventListener('state', (e) => { this.app = e.detail.window?.app || ''; this.paint(); });
    settings.addEventListener('change', (e) => { if (e.detail === 'showctx') this.paint(); });
  }

  paint() {
    const rule = setting('showctx') === '1' && this.app ? RULES.find((r) => r.re.test(this.app)) : null;
    const key = rule ? this.app : '';
    if (key === this.shown) return;
    this.shown = key;
    this.hidden = !rule;
    if (!rule) return;
    const name = this.app[0].toUpperCase() + this.app.slice(1);
    this.innerHTML = `<span class="label">${esc(name)}:</span>`
      + (rule.keys || []).map(([label, k]) => `<button data-key="${k}">${t(label)}</button>`).join('')
      + (rule.pads || []).map(([label, href]) => `<button class="pad" data-pad="${href}">${t(label)}</button>`).join('');
  }
}

define('sd-app-shortcuts', AppShortcuts, new URL('app-shortcuts.css', import.meta.url));
