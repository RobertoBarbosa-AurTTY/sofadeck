// Lock, suspend, hibernate, restart or power off the PC. The last three ask twice.
import { send } from '../../lib/control.js';
import { define } from '../../lib/component.js';
import { getJSON, icon, vibrate } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { Sheet } from '../../lib/sheet.js';
import { toast } from '../../lib/toast.js';

const ACTIONS = [
  ['lock', 'Bloquear', 'Bloqueando o PC…'],
  ['suspend', 'Suspender', 'Suspendendo o PC…'],
  ['hibernate', 'Hibernar', 'Hibernando o PC…', true],
  ['reboot', 'Reiniciar', 'Reiniciando o PC…', true],
  ['poweroff', 'Desligar', 'Desligando o PC…', true],
];

class PowerMenu extends Sheet {
  render() {
    return this.sheet(t('Energia do PC'), `
      <div class="sheet-grid">
        ${ACTIONS.map(([a, text, , confirm]) => `
          <button class="sheet-btn${a === 'poweroff' ? ' danger' : ''}" data-p="${a}"${confirm ? ' data-confirm' : ''}>
            ${icon(a === 'poweroff' ? 'power' : a)}${t(text)}
          </button>`).join('')}
      </div>`);
  }

  setup() {
    super.setup();
    this.addEventListener('click', (e) => {
      const b = e.target.closest('[data-p]');
      if (!b || !this.confirmed(b)) return;
      send(`power ${b.dataset.p}`);
      vibrate(40);
      this.close();
      toast(t(ACTIONS.find((a) => a[0] === b.dataset.p)[2]));
    });
  }

  async open() {
    super.open();
    try {
      const can = await getJSON('/power');
      for (const b of this.$$('[data-p]')) b.disabled = !can[b.dataset.p];
      this.baseNote = can.hibernate ? '' : t('Hibernar não está configurado neste PC (falta a retomada pela swap).');
    } catch {
      this.baseNote = t('Não consegui consultar o PC.');
    }
    this.note(this.baseNote);
  }
}

define('sd-power-menu', PowerMenu);
