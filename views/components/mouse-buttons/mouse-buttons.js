// Left and right mouse buttons: hold to drag.
import { Component, define } from '../../lib/component.js';
import { send } from '../../lib/control.js';
import { t } from '../../lib/i18n.js';

class MouseButtons extends Component {
  render() {
    return `
      <button class="card" data-btn="1">${t('Esquerdo')}</button>
      <button class="card" data-btn="3">${t('Direito')}</button>`;
  }

  setup() {
    for (const b of this.$$('[data-btn]')) {
      const id = b.dataset.btn;
      b.onpointerdown = (e) => {
        e.preventDefault();
        b.setPointerCapture(e.pointerId);
        b.classList.add('down');
        send(`d ${id}`);
      };
      b.onpointerup = b.onpointercancel = () => {
        if (!b.classList.contains('down')) return;
        b.classList.remove('down');
        send(`u ${id}`);
      };
    }
  }
}

define('sd-mouse-buttons', MouseButtons, new URL('mouse-buttons.css', import.meta.url));
