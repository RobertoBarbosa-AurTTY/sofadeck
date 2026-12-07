// A short message at the bottom of the screen (styled by .toast in base.css).
let el, timer;

export function toast(msg, ms = 1600) {
  el ||= document.body.appendChild(Object.assign(document.createElement('div'), { className: 'toast' }));
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => { el.hidden = true; }, ms);
}
