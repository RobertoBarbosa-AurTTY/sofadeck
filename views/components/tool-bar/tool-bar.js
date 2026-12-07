// The row of tools: keyboard, window, apps, power. Each opens its own component.
import { Component, define } from '../../lib/component.js';
import { icon } from '../../lib/dom.js';
import { t } from '../../lib/i18n.js';

const TOOLS = [
  ['keyboard', 'Teclado', 'sd-keyboard'],
  ['window', 'Janela', 'sd-window-menu'],
  ['apps', 'Apps', 'sd-app-launcher'],
  ['power', 'Energia', 'sd-power-menu'],
];

class ToolBar extends Component {
  render() {
    return TOOLS.map(([name, label, target]) =>
      `<button class="tool ${name}" data-open="${target}">${icon(name)}<span>${t(label)}</span></button>`).join('');
  }

  setup() {
    this.addEventListener('click', (e) => {
      const b = e.target.closest('[data-open]');
      if (!b) return;
      const target = document.querySelector(b.dataset.open);
      if (target.toggle) b.classList.toggle('sel', target.toggle());  // the keyboard stays open
      else target.open();
    });
  }
}

define('sd-tool-bar', ToolBar, new URL('tool-bar.css', import.meta.url));
