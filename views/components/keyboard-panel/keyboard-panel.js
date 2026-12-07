// Typing on the PC: a text field, common keys, clipboard both ways, sending
// files, and the user's own buttons (~/.config/sofadeck/buttons.json).
import { Component, define } from '../../lib/component.js';
import { send } from '../../lib/control.js';
import { esc, getJSON, icon, vibrate } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { toast } from '../../lib/toast.js';

const KEYS = [
  [['Return', 'Enter'], ['BackSpace', icon('backspace'), 'Apagar'], ['Escape', 'Esc'], ['Tab', 'Tab'], ['space', 'Espaço']],
  [['Left', icon('arrow', 'r270'), 'Esquerda'], ['Up', icon('arrow'), 'Cima'], ['Down', icon('arrow', 'r180'), 'Baixo'],
   ['Right', icon('arrow', 'r90'), 'Direita'], ['F11', 'Tela cheia']],
];

const keyButton = ([key, content, label]) => label
  ? `<button class="key" data-key="${key}" aria-label="${t(label)}">${content}</button>`
  : `<button class="key" data-key="${key}">${t(content)}</button>`;

class KeyboardPanel extends Component {
  render() {
    return `
      <div class="row">
        <input class="text-input" type="text" placeholder="${t('Digite e envie para o PC')}"
               autocomplete="off" autocorrect="off" autocapitalize="off" enterkeyhint="send">
        <button class="key send">${t('Enviar')}</button>
      </div>
      ${KEYS.map((row) => `<div class="row">${row.map(keyButton).join('')}</div>`).join('')}
      <div class="row">
        <button class="key wide" data-act="clipTo" aria-label="${t('Copiar do celular para o PC')}">${icon('clip-to')}<span>${t('Para o PC')}</span></button>
        <button class="key wide" data-act="clipFrom" aria-label="${t('Copiar do PC para o celular')}">${icon('clip-from')}<span>${t('Do PC')}</span></button>
        <button class="key wide" data-act="pickFiles" aria-label="${t('Enviar arquivo para o PC')}">${icon('upload')}<span>${t('Arquivo')}</span></button>
        <input type="file" multiple hidden>
      </div>
      <div class="row custom" hidden></div>`;
  }

  setup() {
    this.hidden = true;
    this.text = this.$('.text-input');
    this.files = this.$('input[type=file]');
    this.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.key) send(`k ${b.dataset.key}`);
      if (b.dataset.act) this[b.dataset.act]();
      if (b.dataset.custom) { send(`btn ${b.dataset.custom}`); vibrate(20); }
    });
    this.$('.send').onclick = () => this.sendText();
    this.text.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      if (this.text.value) this.sendText(); else send('k Return');
    });
    this.files.onchange = () => this.upload();
    this.loadCustom();
  }

  /** Shows or hides the panel; returns whether it is open. */
  toggle() {
    this.hidden = !this.hidden;
    return !this.hidden;
  }

  sendText() {
    if (!this.text.value) return;
    send(`t ${this.text.value}`);
    this.text.value = '';
  }

  async clipTo() {
    let text = this.text.value;
    if (!text) { try { text = await navigator.clipboard.readText(); } catch {} }
    if (!text) return toast(t('Escreva no campo ou copie algo no celular antes'));
    send(`clip ${text}`);
    this.text.value = '';
    toast(t('Copiado no PC: é só colar lá'));
  }

  async clipFrom() {
    let text;
    try { ({ text } = await getJSON('/clipboard')); } catch { return toast(t('Não consegui consultar o PC.')); }
    if (!text) return toast(t('A área de transferência do PC está vazia'));
    try {
      await navigator.clipboard.writeText(text);
      toast(t('Copiado no celular'));
    } catch {  // no clipboard access on plain HTTP
      this.text.value = text;
      toast(t('Coloquei no campo de texto'));
    }
  }

  pickFiles() { this.files.click(); }

  async upload() {
    const files = [...this.files.files];
    this.files.value = '';
    if (!files.length) return;
    const form = new FormData();
    for (const f of files) form.append('files', f, f.name);
    toast(t('Enviando {0} arquivo(s)…', files.length));
    try {
      const r = await fetch('/upload', { method: 'POST', body: form });
      if (!r.ok) throw new Error(r.status);
      toast(t('Salvo em Downloads/sofadeck: {0}', ((await r.json()).saved || []).join(', ')));
    } catch { toast(t('Não consegui enviar')); }
  }

  async loadCustom() {
    try {
      const items = await getJSON('/buttons');
      if (!items.length) return;
      const row = this.$('.custom');
      row.innerHTML = items.map((b, i) => `<button class="key" data-custom="${i}">${esc(b.label)}</button>`).join('');
      row.hidden = false;
    } catch {}
  }
}

define('sd-keyboard', KeyboardPanel, new URL('keyboard-panel.css', import.meta.url));
