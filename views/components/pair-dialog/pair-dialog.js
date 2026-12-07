// Asks for the PIN shown in the PC's terminal. Pairing sets a cookie, then
// the page reloads.
import { Component, define } from '../../lib/component.js';
import { t } from '../../lib/i18n.js';

class PairDialog extends Component {
  render() {
    return `
      <form class="card">
        <h2>${t('Parear com o PC')}</h2>
        <p>${t('Digite o PIN que aparece no terminal do PC (ou escaneie o QR code).')}</p>
        <input class="text-input" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]*" required>
        <button class="pair">${t('Parear')}</button>
        <p class="error"></p>
      </form>`;
  }

  setup() {
    const form = this.$('form'), pin = this.$('input'), error = this.$('.error');
    form.onsubmit = async (e) => {
      e.preventDefault();
      error.textContent = '';
      try {
        const r = await (await fetch('/pair', { method: 'POST', body: pin.value.trim() })).json();
        if (r.ok) return location.reload();
        error.textContent = t(r.reason === 'locked' ? 'Muitas tentativas. Espere um minuto.' : 'PIN errado.');
      } catch {
        error.textContent = t('Não consegui consultar o PC.');
      }
      pin.select();
    };
    pin.focus();
  }
}

define('sd-pair-dialog', PairDialog, new URL('pair-dialog.css', import.meta.url));
