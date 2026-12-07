// The game pad page (/ps2 and /snes). Opened alone or inside the main page.
import { caps, secure } from '../lib/caps.js';
import { connect, control, send } from '../lib/control.js';
import { t } from '../lib/i18n.js';
import { toggleLandscape } from '../lib/fullscreen.js';
import { render } from './layout.js';
import { mode } from './mode.js';
import { setTilt, tilt } from './tilt.js';
import { bindTouch, forget, releaseAll } from './touch.js';

const sys = location.pathname.includes('snes') ? 'snes' : 'ps2';
const embedded = window.parent !== window;
document.body.classList.add(sys);
document.title = t(sys === 'snes' ? 'Controle SNES' : 'Controle PS2');
document.body.innerHTML = render(sys);
const $ = (sel) => document.querySelector(sel);

let msgTimer;
function say(text, ms = 2200) {
  const el = $('.msg');
  el.textContent = text;
  el.hidden = false;
  clearTimeout(msgTimer);
  msgTimer = setTimeout(() => { el.hidden = true; }, ms);
}

function paintMode() {
  $('.mode span').textContent = mode.pad ? (mode.player ? t('J{0}', mode.player) : t('Controle')) : t('Teclas');
  $('.mode').classList.toggle('sel', mode.pad);
  $('.tilt').hidden = !mode.pad;
  if (!mode.pad && tilt.x !== null) setTilt(false).then(paintTilt);
}
const paintTilt = (on) => $('.tilt').classList.toggle('sel', on);

$('.mode').onclick = () => {
  releaseAll();
  mode.set(!mode.pad);
  send(mode.pad ? 'pad on' : 'pad off');
  say(t(mode.pad ? 'Modo controle: o PC vê um controle de Xbox' : 'Modo teclas: aperta as teclas do teclado (para emuladores)'));
  paintMode();
};

$('.tilt').onclick = async () => {
  if (tilt.x === null && !secure) return say(t('O volante precisa dos recursos extras (Ajustes → Ativar recursos extras)'));
  const on = await setTilt(tilt.x === null);
  paintTilt(on);
  if (on) say(t('Volante ligado: segure reto e incline para virar'));
};

// Inside the main page, "back" and full screen are the parent's job.
$('.back').onclick = (e) => {
  if (!embedded) return;
  e.preventDefault();
  parent.postMessage('close-game', location.origin);
};
$('.fullscreen').onclick = () => (embedded ? parent.postMessage('toggle-fullscreen', location.origin) : toggleLandscape());

control.addEventListener('status', (e) => {
  $('.dot').classList.toggle('ok', e.detail);
  if (!e.detail) return;
  forget();  // a new connection starts with nothing held
  if (mode.pad) send('pad on');
});
control.addEventListener('message', (e) => {
  const [what, n] = e.detail.split(' ');
  if (what === 'player') { mode.player = +n; paintMode(); say(t('Você é o jogador {0}', n)); }
  if (what === 'pad-error') { mode.set(false); paintMode(); say(t('O PC não deixou criar o controle virtual (veja o README)'), 4000); }
});

// Let go of everything if the page is hidden mid-press.
document.addEventListener('visibilitychange', () => { if (document.hidden) releaseAll(); });

bindTouch($('.pad'));
const c = await caps;
$('.mode').hidden = !c.uinput;
if (!c.uinput) mode.pad = false;
paintMode();
connect();
