// The phone's camera as a PC webcam ("sofadeck", via v4l2loopback): JPEG
// frames over a WebSocket. Turns the phone's mic on too, for calls.
import { caps } from '../lib/caps.js';
import { setSetting, setting } from '../lib/store.js';
import { mic } from './mic.js';
import { MediaFeature, openSink } from './sink.js';

const FPS = 25;
const MAX_SIDE = 1280;

const getCamera = (facing) => navigator.mediaDevices.getUserMedia({
  video: { facingMode: facing, width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } },
});

class Camera extends MediaFeature {
  video = Object.assign(document.createElement('video'), { muted: true, playsInline: true });
  canvas = document.createElement('canvas');

  get stream() { return this.cur?.stream ?? null; }

  get facing() { return this.cur?.facing ?? setting('camface'); }

  start() {
    if (this.on) return Promise.resolve();
    return this.run({ facing: setting('camface') }, async (s) => {
      s.stream = await getCamera(s.facing);
      s.sock = await openSink('/cam');
      this.#show(s.stream);
      s.timer = setInterval(() => this.#capture(s), 1000 / FPS);
      s.wakeLock = await navigator.wakeLock?.request('screen').catch(() => null);
      if (this.cur !== s) return;  // stopped while starting: run() cleans up
      if (!mic.on && (await caps).mic) {
        s.ownMic = true;  // turned on by the camera, so it goes off with it
        mic.start().catch(() => { s.ownMic = false; });
      }
    });
  }

  onStop(s) {
    if (s.ownMic) mic.stop();
    this.video.srcObject = null;
  }

  /** Front <-> back camera. The socket stays open: it only carries JPEGs. */
  async flip() {
    const s = this.cur;
    if (!s) return;
    const facing = s.facing === 'user' ? 'environment' : 'user';
    s.stream.getTracks().forEach((tr) => tr.stop());  // some phones can't open both at once
    try {
      s.stream = await getCamera(facing);
    } catch (e) {
      this.stop();
      throw e;
    }
    if (this.cur !== s) { s.stream.getTracks().forEach((tr) => tr.stop()); return; }
    s.facing = facing;
    setSetting('camface', facing);
    this.#show(s.stream);
    this.changed();
  }

  #show(stream) {
    this.video.srcObject = stream;
    this.video.play().catch(() => {});
  }

  // Skips a frame while the last ones are still on the network: late frames
  // would only add delay.
  #capture(s) {
    const { video, canvas } = this;
    const w = video.videoWidth, h = video.videoHeight;
    if (!w || s.sending || s.sock.readyState !== WebSocket.OPEN || s.sock.bufferedAmount > 400000) return;
    const k = Math.min(1, MAX_SIDE / Math.max(w, h));
    canvas.width = Math.round(w * k);
    canvas.height = Math.round(h * k);
    canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
    s.sending = true;
    canvas.toBlob(async (blob) => {
      if (blob && this.cur === s && s.sock.readyState === WebSocket.OPEN) s.sock.send(await blob.arrayBuffer());
      s.sending = false;
    }, 'image/jpeg', 0.7);
  }
}

export const camera = new Camera();
