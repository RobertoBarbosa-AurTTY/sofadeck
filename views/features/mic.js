// The phone's microphone as a PC microphone ("Microfone do celular").
import { MediaFeature, openSink } from './sink.js';

class Mic extends MediaFeature {
  start() {
    if (this.on) return Promise.resolve();
    return this.run({}, async (s) => {
      s.stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
      s.actx = new AudioContext({ sampleRate: 48000 });
      await s.actx.audioWorklet.addModule('/features/pcm-worklet.js');
      const node = new AudioWorkletNode(s.actx, 'pcm');
      const mute = s.actx.createGain();
      mute.gain.value = 0;  // the worklet must reach the output to run, silently
      s.actx.createMediaStreamSource(s.stream).connect(node);
      node.connect(mute).connect(s.actx.destination);
      s.sock = await openSink('/mic');
      node.port.onmessage = (e) => {
        if (s.sock.readyState === WebSocket.OPEN && s.sock.bufferedAmount < 48000) s.sock.send(e.data);
      };
    });
  }
}

export const mic = new Mic();
