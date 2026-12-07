// The main page. An unpaired phone only gets the PIN form; a paired one loads
// the components, connects and starts following the PC's state.
import { stylesLoaded } from './lib/component.js';
import { connect } from './lib/control.js';
import { iconsLoaded } from './lib/dom.js';
import { t } from './lib/i18n.js';
import { startPolling } from './lib/pc-state.js';
import { toast } from './lib/toast.js';

const COMPONENTS = [
  'top-bar', 'settings-panel', 'touchpad', 'mouse-buttons', 'game-pads', 'now-playing',
  'tool-bar', 'keyboard-panel', 'app-launcher', 'window-menu', 'power-menu',
];

const load = (names) => Promise.all(names.map((n) => import(`./components/${n}/${n}.js`)));

// What the share sheet sent (sw.js forwards it to the PC, then comes back here).
const SHARED = {
  opened: 'Abrindo no PC…', copied: 'Texto copiado no PC', ok: 'Enviado ao PC',
  fail: 'Não consegui enviar', unpaired: 'Pareie este celular primeiro',
};
function sharedResult() {
  const shared = new URLSearchParams(location.search).get('shared');
  if (!shared) return;
  history.replaceState(null, '', '/');
  toast(shared.startsWith('saved-')
    ? t('Salvo em Downloads/sofadeck: {0}', t('{0} arquivo(s)', shared.slice(6)))
    : t(SHARED[shared] || SHARED.ok));
}

async function main() {
  const paired = await fetch('/paired', { cache: 'no-store' }).then((r) => r.status !== 401, () => true);
  if (!paired) {
    // Only the components go: the icon sprite (lib/dom.js) lives in the body too.
    for (const el of [...document.body.children]) if (el.localName.startsWith('sd-')) el.remove();
    document.body.append(document.createElement('sd-pair-dialog'));
    await load(['pair-dialog']);
  } else {
    await load(COMPONENTS);
    connect();
    startPolling();
    if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('/sw.js').catch(() => {});
  }
  await Promise.all([stylesLoaded(), iconsLoaded]);
  document.body.hidden = false;
  sharedResult();
}

main();
