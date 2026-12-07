// Settings: audio delay, mouse speed, what to show, install as an app, and
// the switch to HTTPS ("extras") on a plain HTTP page.
import { caps } from '../../lib/caps.js';
import { Component, define } from '../../lib/component.js';
import { t } from '../../lib/i18n.js';
import { setSetting, setting } from '../../lib/store.js';
import { player } from '../../features/audio.js';

const DELAYS = [['0.06', 'Mínimo'], ['0.15', 'Normal'], ['0.35', 'Estável']];
const CHECKS = [['showmedia', 'Mostrar o que está tocando'], ['showctx', 'Botões do app em foco']];

class SettingsPanel extends Component {
  render() {
    return `
      <div class="card panel">
        <label>${t('Atraso do áudio')} <span class="delay-value"></span></label>
        <div class="seg">${DELAYS.map(([v, name]) => `<button data-delay="${v}">${t(name)}</button>`).join('')}</div>
        <label>${t('Velocidade do mouse')} <span class="speed-value"></span></label>
        <input class="speed" type="range" min="0.5" max="4" step="0.1">
        ${CHECKS.map(([key, name]) => `<label class="check"><input type="checkbox" data-key="${key}"> ${t(name)}</label>`).join('')}
        <button class="wide install" hidden>${t('Instalar como app')}</button>
        <div class="extras" hidden>
          <p class="tip">${t('Recursos extras (instalar como app, compartilhar com o PC, microfone, webcam, mouse no ar e áudio mais leve) precisam do modo seguro. Na primeira vez o navegador mostra um aviso: toque em "Avançado" e depois em "Continuar".')}</p>
          <button class="wide go-https">${t('Ativar recursos extras')}</button>
        </div>
      </div>`;
  }

  setup() {
    this.hidden = true;
    this.setupDelay();
    this.setupSpeed();
    for (const box of this.$$('[data-key]')) {
      box.checked = setting(box.dataset.key) === '1';
      box.onchange = () => setSetting(box.dataset.key, box.checked ? '1' : '0');
    }
    this.setupInstall();
  }

  setupDelay() {
    const paint = () => {
      const v = setting('lat');
      for (const b of this.$$('[data-delay]')) b.classList.toggle('sel', b.dataset.delay === v);
      this.$('.delay-value').textContent = Math.round(v * 1000) + ' ms';
    };
    for (const b of this.$$('[data-delay]')) {
      b.onclick = () => { setSetting('lat', b.dataset.delay); player.setLatency(+b.dataset.delay); paint(); };
    }
    player.setLatency(+setting('lat'));
    paint();
  }

  setupSpeed() {
    const slider = this.$('.speed');
    const paint = () => { this.$('.speed-value').textContent = (+slider.value).toFixed(1) + '×'; };
    slider.value = setting('sens');
    slider.oninput = () => { setSetting('sens', slider.value); paint(); };
    paint();
  }

  async setupInstall() {
    const install = this.$('.install');
    addEventListener('beforeinstallprompt', (e) => {
      e.preventDefault();
      install.hidden = false;
      install.onclick = () => { e.prompt(); install.hidden = true; };
    });
    if (location.protocol === 'http:' && (await caps).https) this.$('.extras').hidden = false;
    this.$('.go-https').onclick = () => { location.href = `https://${location.host}/`; };
  }
}

define('sd-settings', SettingsPanel, new URL('settings-panel.css', import.meta.url));
