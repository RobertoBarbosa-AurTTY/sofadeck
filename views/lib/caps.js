// What the PC can do (asked once): { https, uinput, opus, mic, cam }.
import { getJSON } from './dom.js';

export const caps = getJSON('/caps').catch(() => ({}));

/** Mic, camera, air mouse and tilt need a secure page (HTTPS or localhost). */
export const secure = window.isSecureContext;
