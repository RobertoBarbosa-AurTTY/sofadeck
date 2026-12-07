// The pad's HTML for each system. Face buttons sit in the same physical spots
// on both pads, so one set of emulator bindings fits both:
// top = j, left = l, right = k, bottom = h.
import { icon } from '../lib/dom.js';
import { t } from '../lib/i18n.js';

const FACE = {
  snes: { n: ['j', 'X', 'bX'], w: ['l', 'Y', 'bY'], e: ['k', 'A', 'bA'], s: ['h', 'B', 'bB'] },
  ps2: { n: ['j', '△', 'tri'], w: ['l', '□', 'sqr'], e: ['k', '○', 'cir'], s: ['h', '✕', 'crs'] },
};

const button = (keys, label = '', cls = '') => `<div class="b ${cls}" data-k="${keys}">${label}</div>`;
const arrow = (key, cls) => button(key, icon('triangle', cls));
const diag = (keys) => button(keys, '', 'diag');

function dpad() {
  return `
    <div class="cross dpad">
      ${diag('Up Left')}${arrow('Up', '')}${diag('Up Right')}
      ${arrow('Left', 'r270')}<div class="hub"></div>${arrow('Right', 'r90')}
      ${diag('Down Left')}${arrow('Down', 'r180')}${diag('Down Right')}
    </div>`;
}

function face(sys) {
  const f = FACE[sys];
  const cell = (pos) => button(f[pos][0], f[pos][1], f[pos][2]);
  const corner = (a, b) => diag(`${f[a][0]} ${f[b][0]}`);
  return `
    <div class="cross face">
      ${corner('n', 'w')}${cell('n')}${corner('n', 'e')}
      ${cell('w')}<div></div>${cell('e')}
      ${corner('s', 'w')}${cell('s')}${corner('s', 'e')}
    </div>`;
}

// data-side: which analog stick it is in pad mode; data-keys: up left down right in keys mode.
const stick = (side, keys) => `<div class="stick" data-side="${side}" data-keys="${keys}"><div class="knob"></div></div>`;

export function render(sys) {
  const ps2 = sys === 'ps2';
  return `
    <div class="rotate">${t('Gire o celular para a horizontal 📱↻')}</div>
    <div class="msg" hidden></div>
    <div class="pad">
      <div class="shoulders">${ps2 ? button('u', 'L2') : ''}${button('i', ps2 ? 'L1' : 'L')}</div>
      <div class="top">
        <span class="dot"></span>
        <a href="/" class="back" aria-label="${t('Voltar ao PC')}">${icon('arrow', 'r270')}</a>
        <button class="mode" aria-label="${t('Modo do controle')}" hidden>${icon('padmode')}<span></span></button>
        <button class="tilt" aria-label="${t('Volante: incline o celular')}" hidden>${icon('wheel')}</button>
        <button class="fullscreen" aria-label="${t('Tela cheia')}">${icon('maximize')}</button>
      </div>
      <div class="shoulders right">${button('o', ps2 ? 'R1' : 'R')}${ps2 ? button('p', 'R2') : ''}</div>

      <div class="side">${dpad()}${ps2 ? stick('l', 'w a s d') : ''}</div>
      <div class="mid">
        <div class="row">${button('BackSpace', 'SELECT')}${button('Return', 'START')}</div>
        ${ps2 ? `<div class="row">${button('n', 'L3')}${button('m', 'R3')}</div>` : ''}
      </div>
      <div class="side right">${face(sys)}${ps2 ? stick('r', '8 4 2 6') : ''}</div>
    </div>`;
}
