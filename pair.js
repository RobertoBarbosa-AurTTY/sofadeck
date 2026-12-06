// Asks for the PIN when this phone is not paired yet (the server answers 401).
// Scanning the QR code shown by the server pairs without typing anything.
(async () => {
  if (window !== window.top) return; // the gamepad page inside the main page
  const res = await fetch('/paired', { cache: 'no-store' }).catch(() => null);
  if (!res || res.status !== 401) return;

  const pt = (navigator.language || '').toLowerCase().startsWith('pt');
  const t = pt
    ? { title: 'Parear com o PC', hint: 'Digite o PIN que aparece no terminal do PC (ou escaneie o QR code).', ok: 'Parear', wrong: 'PIN errado.', locked: 'Muitas tentativas. Espere um minuto.' }
    : { title: 'Pair with the PC', hint: 'Type the PIN shown in the PC\'s terminal (or scan the QR code).', ok: 'Pair', wrong: 'Wrong PIN.', locked: 'Too many tries. Wait a minute.' };

  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;inset:0;z-index:99999;display:flex;align-items:center;justify-content:center;' +
    'background:rgba(10,10,16,.92);font-family:system-ui,sans-serif;color:#c0caf5';
  box.innerHTML = `
    <form style="background:#1a1b26;border:1px solid #7aa2f7;border-radius:14px;padding:24px;width:min(86vw,340px);text-align:center">
      <h2 style="margin:0 0 8px;font-size:20px">${t.title}</h2>
      <p style="margin:0 0 16px;font-size:14px;color:#a9b1d6">${t.hint}</p>
      <input inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}" required
        style="width:100%;box-sizing:border-box;font-size:28px;letter-spacing:8px;text-align:center;padding:10px;
               border-radius:10px;border:1px solid #414868;background:#16161e;color:#c0caf5">
      <p class="msg" style="min-height:20px;margin:10px 0;color:#f7768e;font-size:14px"></p>
      <button style="width:100%;padding:12px;font-size:16px;border:0;border-radius:10px;background:#7aa2f7;color:#1a1b26;font-weight:600">${t.ok}</button>
    </form>`;
  document.body.appendChild(box);
  const form = box.querySelector('form'), input = box.querySelector('input'), msg = box.querySelector('.msg');
  input.focus();
  form.onsubmit = async (e) => {
    e.preventDefault();
    const r = await fetch('/pair', { method: 'POST', body: input.value }).then((x) => x.json()).catch(() => ({}));
    if (r.ok) return location.reload();
    msg.textContent = r.reason === 'locked' ? t.locked : t.wrong;
    input.value = '';
    input.focus();
  };
})();
