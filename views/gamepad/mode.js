// How the pad reaches the PC: "keys" presses keyboard keys (map them in the
// emulator); "pad" makes this phone a virtual Xbox pad (one player per phone,
// real analog sticks). Needs /dev/uinput on the PC.
import { send } from '../lib/control.js';
import { store } from '../lib/store.js';

const PAD_NAME = {
  Up: 'up', Down: 'down', Left: 'left', Right: 'right', h: 'a', k: 'b', l: 'x', j: 'y',
  i: 'l1', o: 'r1', u: 'l2', p: 'r2', n: 'l3', m: 'r3', BackSpace: 'select', Return: 'start',
};

export const mode = {
  pad: store.get('padmode') === 'pad',
  player: 0,
  axes: new Map(),  // axis name -> last value sent

  set(pad) {
    this.pad = pad;
    if (!pad) this.player = 0;
    store.set('padmode', pad ? 'pad' : 'keys');
  },

  press(key, down) {
    if (!this.pad) send(`${down ? 'gd' : 'gu'} ${key}`);
    else if (PAD_NAME[key]) send(`pb ${PAD_NAME[key]} ${down ? 1 : 0}`);
  },

  /** Moves an analog axis (-1..1, sent as -1000..1000 in steps of 20). */
  axis(name, v) {
    const q = Math.round(Math.max(-1, Math.min(1, v)) * 50) * 20;
    if (this.axes.get(name) !== q) { this.axes.set(name, q); send(`pa ${name} ${q}`); }
  },

  centerAxes() { for (const name of this.axes.keys()) this.axis(name, 0); },
};
