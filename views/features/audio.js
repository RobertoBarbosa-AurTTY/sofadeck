// Plays the PC's audio on the phone: Opus when the PC has ffmpeg and the phone
// has WebCodecs (~15x less Wi-Fi than PCM, so fewer stutters), raw PCM
// otherwise. `player` fires "status" with { text, cls } (text in Portuguese,
// translated by the UI) and "change" when it starts or stops.
import { caps } from '../lib/caps.js';

const FRAMES = 1024;  // PCM frames per scheduled buffer

class AudioPlayer extends EventTarget {
  playing = false;
  target = 0.15;      // seconds of buffer ahead of the playhead
  #gen = 0;           // bumped on every start/stop: stale reconnects see it changed
  #ctx = null;
  #gain = null;
  #abort = null;
  #nextTime = 0;
  #opusBroken = false;

  async start() {
    if (this.playing) return;
    const gen = ++this.#gen;
    this.playing = true;
    this.#emit('change');
    this.#ctx ||= new AudioContext({ sampleRate: 48000, latencyHint: 'interactive' });
    await this.#ctx.resume();
    if (gen !== this.#gen) return;
    this.#gain ||= this.#ctx.createGain();
    this.#gain.connect(this.#ctx.destination);
    this.#connect(gen);
  }

  stop() {
    this.#gen++;
    this.playing = false;
    this.#abort?.abort();
    this.#gain?.disconnect();
    this.#status('Áudio desligado');
    this.#emit('change');
  }

  setLatency(seconds) {
    this.target = seconds;
    this.#nextTime = 0;
  }

  async #connect(gen) {
    this.#abort = new AbortController();
    this.#status('Conectando…', 'warn');
    try {
      const opus = await this.#opusUsable();
      const res = await fetch(`/stream?${opus ? 'codec=opus&' : ''}t=${Date.now()}`,
        { signal: this.#abort.signal, cache: 'no-store' });
      const rate = +res.headers.get('X-Sample-Rate') || 48000;
      const ch = +res.headers.get('X-Channels') || 2;
      this.#nextTime = 0;
      const reader = res.body.getReader();
      if (res.headers.get('X-Codec') === 'opus') await this.#playOpus(reader, rate, ch, gen);
      else await this.#playPCM(reader, rate, ch, gen);
      throw new Error('stream ended');
    } catch {
      if (gen !== this.#gen) return;
      this.#status('Reconectando…', 'err');
      setTimeout(() => { if (gen === this.#gen) this.#connect(gen); }, 1000);
    }
  }

  async #opusUsable() {
    const c = await caps;
    if (!c.opus || this.#opusBroken || !('AudioDecoder' in window)) return false;
    try {
      return (await AudioDecoder.isConfigSupported({ codec: 'opus', sampleRate: 48000, numberOfChannels: 2 })).supported;
    } catch { return false; }
  }

  // Interleaved 16-bit little-endian PCM.
  #playPCM(reader, rate, ch, gen) {
    this.#status('Tocando', 'ok');
    const chunk = FRAMES * ch * 2;
    return pump(reader, (buf) => {
      let off = 0;
      for (; buf.length - off >= chunk; off += chunk) {
        const view = new DataView(buf.buffer, buf.byteOffset + off, chunk);
        const out = this.#ctx.createBuffer(ch, FRAMES, rate);
        for (let c = 0; c < ch; c++) {
          const data = out.getChannelData(c);
          for (let i = 0; i < FRAMES; i++) data[i] = view.getInt16((i * ch + c) * 2, true) / 32768;
        }
        this.#schedule(out, gen);
      }
      return off;
    });
  }

  // Opus packets arrive as [2-byte length][packet], 10 ms each.
  async #playOpus(reader, rate, ch, gen) {
    const dec = new AudioDecoder({
      output: (ad) => {
        const out = this.#ctx.createBuffer(ad.numberOfChannels, ad.numberOfFrames, ad.sampleRate);
        for (let c = 0; c < ad.numberOfChannels; c++) ad.copyTo(out.getChannelData(c), { planeIndex: c, format: 'f32-planar' });
        ad.close();
        this.#schedule(out, gen);
      },
      error: () => { this.#opusBroken = true; this.#abort?.abort(); },
    });
    dec.configure({ codec: 'opus', sampleRate: rate, numberOfChannels: ch });
    this.#status('Tocando (Opus)', 'ok');
    let ts = 0;
    try {
      await pump(reader, (buf) => {
        let off = 0;
        while (buf.length - off >= 2) {
          const n = (buf[off] << 8) | buf[off + 1];
          if (buf.length - off - 2 < n) break;
          dec.decode(new EncodedAudioChunk({ type: 'key', timestamp: ts, data: buf.subarray(off + 2, off + 2 + n) }));
          ts += 10000;
          off += 2 + n;
        }
        return off;
      });
    } finally {
      if (dec.state !== 'closed') dec.close();
    }
  }

  // Keeps `target` seconds queued; drops audio that arrives too late or too early.
  #schedule(buf, gen) {
    if (gen !== this.#gen) return;
    const now = this.#ctx.currentTime;
    if (this.#nextTime < now + 0.005) this.#nextTime = now + this.target;
    else if (this.#nextTime - now > this.target + 0.2) return;
    const src = this.#ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.#gain);
    src.start(this.#nextTime);
    this.#nextTime += buf.duration;
  }

  #status(text, cls = '') { this.#emit('status', { text, cls }); }

  #emit(type, detail) { this.dispatchEvent(new CustomEvent(type, { detail })); }
}

/** Reads a stream to its end, handing `consume` the unread bytes each time;
 * `consume` returns how many it used and the rest waits for more data. */
async function pump(reader, consume) {
  let pending = new Uint8Array(0);
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    const buf = new Uint8Array(pending.length + value.length);
    buf.set(pending);
    buf.set(value, pending.length);
    pending = buf.slice(consume(buf));
  }
}

export const player = new AudioPlayer();
