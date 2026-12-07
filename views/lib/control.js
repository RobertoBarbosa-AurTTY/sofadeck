// The control WebSocket (/ws): mouse, keys and commands to the PC. One per
// page, reconnecting every second. `control` fires "status" (detail: true when
// connected) and "message" (detail: the text the PC sent).
export const wsURL = (path) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`;

export const control = new EventTarget();
let ws = null;

export function send(msg) {
  if (ws?.readyState === WebSocket.OPEN) ws.send(msg);
}

export function connect() {
  if (ws) return;
  const emit = (type, detail) => control.dispatchEvent(new CustomEvent(type, { detail }));
  const open = () => {
    ws = new WebSocket(wsURL('/ws'));
    ws.onopen = () => emit('status', true);
    ws.onmessage = (e) => emit('message', String(e.data));
    ws.onclose = () => { emit('status', false); setTimeout(open, 1000); };
  };
  open();
}
