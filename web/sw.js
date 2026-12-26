// Lets Magni open without signal. Always asks the network first, and falls back to the last copy after 5 seconds.
const KEEP = ['/', '/mountains.jpg', '/mountains-phone.jpg', '/api/state'], open = () => caches.open('magni');

addEventListener('install', e => { skipWaiting(); e.waitUntil(open().then(c => c.addAll(KEEP))); });
addEventListener('activate', e => e.waitUntil(clients.claim()));

const get = async (request, path) => {
  const r = await fetch(request);
  if (r.status >= 500) throw new Error(r.status); // the tunnel answers this when the Pi is off
  if (r.ok && !r.redirected) await (await open()).put(path, r.clone()); // a login page must never replace Magni
  return r;
};

addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin || !KEEP.includes(url.pathname)) return;
  const fresh = get(e.request, url.pathname);
  e.waitUntil(fresh.catch(() => {}));
  e.respondWith(Promise.race([fresh, new Promise((_, no) => setTimeout(no, 5000))]).catch(async () => {
    const old = await (await open()).match(url.pathname);
    if (!old) return fresh;
    return url.pathname === '/api/state' ? new Response(old.body, { headers: { 'Content-Type': 'application/json', 'X-Saved': '1' } }) : old;
  }));
});
