// Base for the page's custom elements. A component renders its HTML from a
// template string (render) once it is in the page, then wires it up (setup).
// Components use the light DOM, so the theme in base.css applies to them.
const styles = [];

/** Registers a component and loads its stylesheet once. */
export function define(tag, cls, cssURL) {
  if (cssURL) {
    const link = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: cssURL });
    styles.push(new Promise((ok) => { link.onload = link.onerror = ok; }));
    document.head.append(link);
  }
  customElements.define(tag, cls);
}

/** Resolves once every component stylesheet has loaded (avoids a flash of
 * unstyled content: the page shows itself after this). */
export const stylesLoaded = () => Promise.all(styles);

export class Component extends HTMLElement {
  connectedCallback() {
    if (this.rendered) return;
    this.rendered = true;
    this.innerHTML = this.render();
    this.setup?.();
  }

  render() { return ''; }

  $(selector) { return this.querySelector(selector); }

  $$(selector) { return [...this.querySelectorAll(selector)]; }
}
