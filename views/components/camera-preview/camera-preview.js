// What the phone's camera is sending, with buttons to switch camera or stop.
import { Component, define } from '../../lib/component.js';
import { icon } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';
import { toast } from '../../lib/toast.js';
import { camera } from '../../features/camera.js';

class CameraPreview extends Component {
  render() {
    return `
      <video autoplay muted playsinline></video>
      <div class="buttons">
        <button class="flip" aria-label="${t('Trocar de câmera')}">${icon('flip')}</button>
        <button class="stop" aria-label="${t('Desligar a câmera')}">${icon('x')}</button>
      </div>`;
  }

  setup() {
    const video = this.$('video');
    const paint = () => {
      this.hidden = !camera.on;
      video.srcObject = camera.stream;
      video.classList.toggle('mirror', camera.facing === 'user');
    };
    camera.addEventListener('change', paint);
    paint();
    this.$('.flip').onclick = () => camera.flip().catch(() => toast(t('Sem permissão para a câmera')));
    this.$('.stop').onclick = () => camera.stop();
  }
}

define('sd-camera-preview', CameraPreview, new URL('camera-preview.css', import.meta.url));
