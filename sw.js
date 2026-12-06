// sofadeck service worker: makes the page installable and receives what the
// phone's share sheet sends to "sofadeck" (links, text, files), forwarding it
// to the PC. Nothing is cached: the app needs the PC anyway.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'POST' || url.pathname !== '/share') return;
  e.respondWith((async () => {
    let result = 'fail';
    try {
      const form = await e.request.formData();
      const out = new FormData();
      for (const k of ['title', 'text', 'url']) if (form.get(k)) out.append(k, form.get(k));
      for (const f of form.getAll('files')) if (f instanceof File) out.append('files', f, f.name);
      const res = await fetch('/upload', { method: 'POST', body: out, credentials: 'same-origin' });
      if (res.ok) {
        const r = await res.json();
        result = r.opened ? 'opened' : r.copied ? 'copied' : r.saved?.length ? 'saved-' + r.saved.length : 'ok';
      } else if (res.status === 401) result = 'unpaired';
    } catch {}
    return Response.redirect('/?shared=' + result, 303);
  })());
});
