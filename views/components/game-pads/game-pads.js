// Links to the PS2 and SNES pads, and the overlay that opens them over this
// page (so the audio keeps playing). openGame() is used by other components.
import { Component, define } from '../../lib/component.js';
import { icon } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { enterLandscape, exitFullscreen, toggleLandscape } from '../../lib/fullscreen.js';
import { pausePolling } from '../../lib/pc-state.js';

const PADS = [['/ps2', 'ps2', 'Controle PS2'], ['/snes', 'snes', 'Controle SNES']];

let frame = null;  // the <iframe> of the open pad

export function openGame(href) {
  frame.src = href;
  frame.hidden = false;
  pausePolling(true);
  enterLandscape();
}

function closeGame() {
  frame.hidden = true;
  frame.src = 'about:blank';  // closes its connection and releases held keys
  pausePolling(false);
  exitFullscreen();
}

// The pad page asks its parent to close it or toggle full screen.
addEventListener('message', (e) => {
  if (e.origin !== location.origin) return;
  if (e.data === 'close-game') closeGame();
  if (e.data === 'toggle-fullscreen') toggleLandscape();
});

class GamePads extends Component {
  render() {
    return PADS.map(([href, name, label]) =>
      `<a class="card" href="${href}">${icon(name, 'logo')}${t(label)}</a>`).join('')
      + '<iframe class="game" hidden allow="fullscreen; vibrate"></iframe>';
  }

  setup() {
    frame = this.$('.game');
    for (const a of this.$$('a')) a.onclick = (e) => { e.preventDefault(); openGame(a.getAttribute('href')); };
  }
}

define('sd-game-pads', GamePads, new URL('game-pads.css', import.meta.url));
