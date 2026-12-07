// Base for the menus that slide up from the bottom (window, power). Uses the
// native <dialog>: the backdrop, Esc and the back gesture come for free.
// Buttons marked data-confirm need a second tap within 3 s.
import { Component } from './component.js';
import { icon, vibrate } from './dom.js';
import { t } from './i18n.js';

export class Sheet extends Component {
  /** The dialog around `body`, with a title and a close button. */
  sheet(title, body) {
    return `
      <dialog class="sheet">
        <div class="sheet-body">
          <h3>${title}<button class="icon-btn" data-close aria-label="${t('Fechar')}">${icon('x')}</button></h3>
          ${body}
          <p class="note"></p>
        </div>
      </dialog>`;
  }

  setup() {
    this.dialog = this.$('dialog');
    this.baseNote = '';
    this.dialog.addEventListener('click', (e) => { if (e.target === this.dialog) this.close(); });
    this.dialog.addEventListener('close', () => this.disarm());
    this.$('[data-close]').onclick = () => this.close();
  }

  open() {
    this.disarm();
    this.dialog.showModal();
    vibrate(15);
  }

  close() { this.dialog.close(); }

  note(text) { this.$('.note').textContent = text; }

  /** True when `btn` may run now; otherwise arms it and asks for a second tap. */
  confirmed(btn) {
    if (!('confirm' in btn.dataset) || this.armed === btn) {
      this.disarm();
      return true;
    }
    this.disarm();
    this.armed = btn;
    btn.classList.add('armed');
    this.note(t('Toque de novo em "{0}" para confirmar.', btn.textContent.trim()));
    vibrate(30);
    this.armTimer = setTimeout(() => this.disarm(), 3000);
    return false;
  }

  disarm() {
    clearTimeout(this.armTimer);
    this.armed?.classList.remove('armed');
    this.armed = null;
    this.note(this.baseNote);
  }
}
