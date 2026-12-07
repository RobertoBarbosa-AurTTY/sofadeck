// A binary WebSocket that sends media to the PC (/mic, /cam). The PC answers
// "ok" when it is ready, or "busy" / "error". Resolves with the open socket.
import { wsURL } from '../lib/control.js';

export function openSink(path) {
  return new Promise((resolve, reject) => {
    const sock = new WebSocket(wsURL(path));
    sock.binaryType = 'arraybuffer';
    sock.onmessage = (e) => {
      sock.onmessage = null;
      if (e.data === 'ok') resolve(sock);
      else { sock.close(); reject(new Error(e.data)); }
    };
    sock.onclose = () => reject(new Error('closed'));
  });
}

/** Releases whatever a media session holds (any field may be missing). */
export function teardown(s) {
  s.stream?.getTracks().forEach((tr) => tr.stop());
  s.actx?.close().catch(() => {});
  clearInterval(s.timer);
  s.wakeLock?.release().catch(() => {});
  if (s.sock && s.sock.readyState <= WebSocket.OPEN) s.sock.close();
}

/** A start/stop media feature (mic, camera): `cur` is the live session, and
 * a start that is overtaken (stopped or restarted meanwhile) cleans up after
 * itself. Fires "change" when it turns on or off. */
export class MediaFeature extends EventTarget {
  cur = null;

  get on() { return this.cur !== null; }

  stop() {
    const s = this.cur;
    if (!s) return;
    this.cur = null;
    teardown(s);
    this.onStop?.(s);
    this.changed();
  }

  /** Runs `steps(session)`; afterwards the session is live, or cleaned up. */
  async run(session, steps) {
    this.cur = session;
    this.changed();
    try {
      await steps(session);
      if (this.cur !== session) throw new Error('cancelled');
      session.sock.onclose = () => { if (this.cur === session) this.stop(); };
      this.changed();  // now with its stream
    } catch (e) {
      teardown(session);
      if (this.cur === session) { this.cur = null; this.changed(); }
      throw e;
    }
  }

  changed() { this.dispatchEvent(new Event('change')); }
}
