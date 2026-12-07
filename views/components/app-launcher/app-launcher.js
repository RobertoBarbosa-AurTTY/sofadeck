// Opens a PC app: search, categories, favourites (hold an app to pin it) and
// recently opened apps. Favourites and recents live on the phone.
import { Component, define } from '../../lib/component.js';
import { send } from '../../lib/control.js';
import { esc, getJSON, icon, vibrate } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { store } from '../../lib/store.js';
import { toast } from '../../lib/toast.js';

const CATEGORIES = {
  all: 'Todos', games: 'Jogos', internet: 'Internet', media: 'Multimídia', graphics: 'Gráficos',
  office: 'Escritório', dev: 'Desenvolvimento', system: 'Sistema', utils: 'Utilitários', other: 'Outros',
};
const HOLD_MS = 550;

const message = (text) => `<p class="msg">${t(text)}</p>`;
const section = (text) => `<p class="section">${t(text)}</p>`;

class AppLauncher extends Component {
  render() {
    return `
      <div class="head">
        <input class="text-input" type="search" placeholder="${t('Buscar aplicativo')}" autocomplete="off" autocorrect="off" autocapitalize="off">
        <button class="icon-btn" data-close aria-label="${t('Voltar')}">${icon('x')}</button>
      </div>
      <div class="tabs"></div>
      <div class="list">${message('Carregando…')}</div>`;
  }

  setup() {
    this.hidden = true;
    this.apps = null;
    this.cat = 'all';
    this.query = this.$('input');
    this.list = this.$('.list');
    this.query.oninput = () => this.paintList();
    this.$('[data-close]').onclick = () => { this.hidden = true; };
    this.$('.tabs').addEventListener('click', (e) => {
      const b = e.target.closest('[data-cat]');
      if (!b) return;
      this.cat = b.dataset.cat;
      this.paint();
      this.list.scrollTop = 0;
    });

    // Tap opens an app; holding it pins or unpins it.
    let timer, held = false;
    const app = (e) => e.target.closest('.app');
    this.list.addEventListener('pointerdown', (e) => {
      const b = app(e);
      if (!b) return;
      held = false;
      timer = setTimeout(() => { held = true; this.toggleFav(b.dataset.id); }, HOLD_MS);
    });
    for (const ev of ['pointerup', 'pointerleave', 'pointercancel']) this.list.addEventListener(ev, () => clearTimeout(timer));
    this.list.addEventListener('contextmenu', (e) => e.preventDefault());
    this.list.addEventListener('click', (e) => { const b = app(e); if (b && !held) this.launch(b.dataset.id); });
    // A broken icon becomes the app's first letter.
    this.list.addEventListener('error', (e) => {
      if (e.target.tagName !== 'IMG') return;
      e.target.outerHTML = `<div class="ph">${esc(e.target.dataset.letter)}</div>`;
    }, true);
  }

  async open() {
    this.hidden = false;
    this.query.value = '';
    if (!this.apps) {
      try { this.apps = await getJSON('/apps'); } catch { this.list.innerHTML = message('Não consegui carregar os aplicativos'); return; }
      this.byId = new Map(this.apps.map((a) => [a.id, a]));
    }
    this.paint();
  }

  launch(id) {
    const a = this.byId.get(id);
    send(`a ${id}`);
    store.setJSON('recent', [id, ...store.getJSON('recent', []).filter((x) => x !== id)].slice(0, 8));
    this.hidden = true;
    toast(t('Abrindo {0}…', a.name));
  }

  toggleFav(id) {
    const favs = store.getJSON('favs', []);
    const on = !favs.includes(id);
    store.setJSON('favs', on ? [...favs, id] : favs.filter((x) => x !== id));
    vibrate(30);
    toast(t(on ? 'Fixado: {0}' : 'Desafixado: {0}', this.byId.get(id).name));
    this.paintList();
  }

  paint() {
    const present = new Set(this.apps.map((a) => a.cat));
    this.$('.tabs').innerHTML = Object.keys(CATEGORIES)
      .filter((c) => c === 'all' || present.has(c))
      .map((c) => `<button data-cat="${c}" class="${c === this.cat ? 'sel' : ''}">${t(CATEGORIES[c])}</button>`).join('');
    this.paintList();
  }

  paintList() {
    const q = this.query.value.trim().toLowerCase();
    const favs = store.getJSON('favs', []);
    const button = (a) => `
      <button class="app${favs.includes(a.id) ? ' fav' : ''}" data-id="${esc(a.id)}">
        <img loading="lazy" alt="" src="/icon?id=${encodeURIComponent(a.id)}" data-letter="${esc(a.name[0]?.toUpperCase() || '?')}">
        <span>${esc(a.name)}</span>
      </button>`;
    let html = '';
    if (q) {
      html = this.apps.filter((a) => a.name.toLowerCase().includes(q)).map(button).join('');
    } else {
      if (this.cat === 'all') {
        const pinned = favs.map((id) => this.byId.get(id)).filter(Boolean);
        const recent = store.getJSON('recent', []).map((id) => this.byId.get(id))
          .filter((a) => a && !favs.includes(a.id)).slice(0, 4);
        if (pinned.length) html += section('Favoritos') + pinned.map(button).join('');
        if (recent.length) html += section('Recentes') + recent.map(button).join('');
        html += section(pinned.length || recent.length ? 'Todos os apps' : 'Segure um app para fixá-lo aqui');
      }
      const apps = this.cat === 'all' ? this.apps : this.apps.filter((a) => a.cat === this.cat);
      html += apps.map(button).join('');
    }
    this.list.innerHTML = html.includes('class="app') ? html : message('Nenhum aplicativo encontrado');
  }
}

define('sd-app-launcher', AppLauncher, new URL('app-launcher.css', import.meta.url));
