// Audio worklet for the phone's microphone: float samples -> 16-bit PCM in
// 20 ms packets (960 samples at 48 kHz), posted to the page.
class PCM extends AudioWorkletProcessor {
  buf = new Int16Array(960);
  n = 0;

  process(inputs) {
    const ch = inputs[0][0];
    if (ch) {
      for (let i = 0; i < ch.length; i++) {
        const v = Math.max(-1, Math.min(1, ch[i]));
        this.buf[this.n++] = v < 0 ? v * 32768 : v * 32767;
        if (this.n === this.buf.length) {
          this.port.postMessage(this.buf.buffer, [this.buf.buffer]);
          this.buf = new Int16Array(960);
          this.n = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor('pcm', PCM);
