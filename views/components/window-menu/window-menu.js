// The focused window: minimize, maximize, close, force close (asks twice), and
// the minimized windows to bring back. Closing goes through this menu so a
// stray tap can't close anything.
import { send } from '../../lib/control.js';
import { define } from '../../lib/component.js';
import { esc, getJSON, icon, vibrate } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { Sheet } from '../../lib/sheet.js';
import { toast } from '../../lib/toast.js';

const ACTIONS = [
  ['min', 'minimize', 'Minimizar', 'Minimizando…'],
  ['max', 'maximize', 'Maximizar', 'Pronto'],
  ['close', 'close-window', 'Fechar', 'Fechando a janela…', 'danger'],
  ['kill', 'kill', 'Forçar fechar', 'Forçando o fechamento…', 'danger', true],
];

const label = (w) => `<b>${esc(w.app || '')}</b>${w.app && w.title ? ' — ' : ''}${esc(w.title || '')}`;

class WindowMenu extends Sheet {
  render() {
    return this.sheet(t('Janela'), `
      <p class="win-title"></p>
      <div class="sheet-grid">
        ${ACTIONS.map(([a, ic, text, , cls = '', confirm]) => `
          <button class="sheet-btn ${cls}" data-w="${a}"${confirm ? ' data-confirm' : ''}>${icon(ic)}<span>${t(text)}</span></button>`).join('')}
      </div>
      <div class="hidden-wins" hidden>
        <h4>${t('Minimizadas — toque para trazer de volta')}</h4>
        <div class="list"></div>
      </div>`);
  }

  setup() {
    super.setup();
    this.baseNote = t('Forçar fechar encerra o programa na hora, sem salvar.');
    this.dialog.classList.add('window-menu');
    this.addEventListener('click', (e) => {
      const b = e.target.closest('[data-w], [data-restore]');
      if (!b) return;
      if (b.dataset.restore) {
        send(`w restore ${b.dataset.restore}`);
        vibrate(30);
        this.close();
        return toast(t('Trazendo a janela de volta…'));
      }
      if (!this.confirmed(b)) return;
      send(`w ${b.dataset.w}`);
      vibrate(40);
      this.close();
      toast(t(ACTIONS.find((a) => a[0] === b.dataset.w)[3]));
    });
  }

  async open() {
    super.open();
    const title = this.$('.win-title'), hidden = this.$('.hidden-wins');
    title.textContent = '…';
    hidden.hidden = true;
    let w;
    try { w = await getJSON('/window'); } catch { title.textContent = t('Não consegui consultar o PC.'); return; }
    this.$('[data-w=max] span').textContent = t(w.full ? 'Restaurar' : 'Maximizar');
    this.$('.hidden-wins .list').innerHTML = (w.hidden || [])
      .map((h) => `<button class="hidden-win" data-restore="${esc(h.id)}">${label(h)}</button>`).join('');
    hidden.hidden = !w.hidden?.length;
    if (w.title || w.app) title.innerHTML = label(w);
    else title.textContent = t('Nenhuma janela em foco');
  }
}

define('sd-window-menu', WindowMenu, new URL('window-menu.css', import.meta.url));
