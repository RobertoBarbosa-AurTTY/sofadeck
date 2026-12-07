// Top bar: play the PC's audio on the phone, the PC's volume, and the mic,
// camera and settings buttons.
import { caps, secure } from '../../lib/caps.js';
import { Component, define } from '../../lib/component.js';
import { send } from '../../lib/control.js';
import { icon } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { pcState } from '../../lib/pc-state.js';
import { toast } from '../../lib/toast.js';
import { player } from '../../features/audio.js';
import { camera } from '../../features/camera.js';
import { mic } from '../../features/mic.js';

// Messages for the mic and camera buttons (full strings, so they translate).
const MESSAGES = {
  mic: {
    extras: 'O microfone precisa dos recursos extras (Ajustes → Ativar recursos extras)',
    denied: 'Sem permissão para o microfone',
    busy: 'Outro celular já está usando o microfone',
    failed: 'O PC não conseguiu criar o microfone',
  },
  cam: {
    extras: 'A câmera precisa dos recursos extras (Ajustes → Ativar recursos extras)',
    denied: 'Sem permissão para a câmera',
    busy: 'Outro celular já está usando a câmera',
    failed: 'O PC não tem a câmera virtual (veja o README)',
  },
};

// Why a mic/camera start failed: the browser refused, or the PC answered.
const failure = (e, m) => t(e.name === 'NotAllowedError' ? m.denied : e.message === 'busy' ? m.busy : m.failed);

class TopBar extends Component {
  render() {
    return `
      <div class="bar card">
        <button class="play" aria-label="${t('Tocar áudio')}">${icon('play', 'when-off')}${icon('stop', 'when-on')}</button>
        <div class="info">
          <div class="row"><span class="status">${t('Áudio desligado')}</span><span class="volume-label">PC –</span></div>
          <input class="volume" type="range" min="0" max="100" value="50" aria-label="${t('Volume do PC')}">
        </div>
        <button class="icon-btn mic" aria-label="${t('Microfone do celular no PC')}" hidden>${icon('mic')}</button>
        <button class="icon-btn cam" aria-label="${t('Câmera do celular como webcam do PC')}" hidden>${icon('cam')}</button>
        <button class="icon-btn gear" aria-label="${t('Ajustes')}">${icon('gear')}</button>
      </div>`;
  }

  setup() {
    this.setupAudio();
    this.setupVolume();
    this.setupMedia();
    this.$('.gear').onclick = () => {
      const panel = document.querySelector('sd-settings');
      panel.hidden = !panel.hidden;
      this.$('.gear').classList.toggle('sel', !panel.hidden);
    };
  }

  setupAudio() {
    const play = this.$('.play');
    play.onclick = () => (player.playing ? player.stop() : player.start());
    player.addEventListener('change', () => play.classList.toggle('playing', player.playing));
    player.addEventListener('status', (e) => {
      const el = this.$('.status');
      el.textContent = t(e.detail.text);
      el.className = 'status ' + e.detail.cls;
    });
  }

  // The slider is the PC's volume (default output), not the phone's.
  setupVolume() {
    const slider = this.$('.volume'), label = this.$('.volume-label');
    let lastSent = 0, lastTouch = 0;
    const paint = (v, muted) => { label.textContent = muted ? t('PC mudo') : `PC ${v}%`; };
    slider.oninput = () => {
      lastTouch = Date.now();
      paint(slider.value);
      if (Date.now() - lastSent > 80) { lastSent = Date.now(); send('vol ' + slider.value); }
    };
    slider.onchange = () => send('vol ' + slider.value);  // the final value, always
    pcState.addEventListener('state', ({ detail: st }) => {
      if (st.volume === undefined || Date.now() - lastTouch < 1500) return;  // don't jump under the finger
      slider.value = st.volume;
      paint(st.volume, st.muted);
    });
  }

  // Mic and camera need HTTPS; on plain HTTP the buttons explain how to turn it on.
  async setupMedia() {
    const c = await caps;
    const offerable = c.https || secure;
    const toggles = [
      { btn: this.$('.mic'), feature: mic, can: c.mic, msgs: MESSAGES.mic,
        onOk: () => toast(t(player.playing ? 'Microfone ligado. Dica: pare o áudio do celular para não dar eco' : 'Microfone ligado: escolha "Microfone do celular" no app')) },
      { btn: this.$('.cam'), feature: camera, can: c.cam, msgs: MESSAGES.cam,
        onOk: () => toast(t('Webcam ligada: escolha a câmera "sofadeck" no app do PC'), 3000) },
    ];
    for (const { btn, feature, can, msgs, onOk } of toggles) {
      btn.hidden = !(can && offerable);
      feature.addEventListener('change', () => btn.classList.toggle('recording', feature.on));
      btn.onclick = async () => {
        if (!secure) return toast(t(msgs.extras), 3000);
        if (feature.on) return feature.stop();
        try { await feature.start(); onOk(); } catch (e) { if (e.message !== 'cancelled') toast(failure(e, msgs), 3000); }
      };
    }
  }
}

define('sd-top-bar', TopBar, new URL('top-bar.css', import.meta.url));
