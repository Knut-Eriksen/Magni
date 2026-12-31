// Lets Magni open without signal. Always asks the network first, and falls back to the last copy after 5 seconds.
// Exercise pictures and animations are kept once you've seen them, for gyms without signal. A changed one needs a new file name.
// Background photos never change, so those come from the copy first. Only the newest two are kept: one for the day, one for the evening.
const KEEP = ['/', '/api/state'], open = () => caches.open('magni'), isPhoto = path => path.startsWith('/photos/'), isMove = path => path.startsWith('/moves/');
const photos = async c => (await c.keys()).filter(r => isPhoto(new URL(r.url).pathname));

addEventListener('install', e => { skipWaiting(); e.waitUntil(open().then(c => c.addAll(KEEP))); });
addEventListener('activate', e => e.waitUntil(Promise.all([clients.claim(), open().then(c => Promise.all(['/mountains.jpg', '/mountains-phone.jpg'].map(old => c.delete(old))))])));

const get = async (request, path) => {
  const r = await fetch(request);
  if (r.status >= 500) throw new Error(r.status); // the tunnel answers this when the Pi is off
  if (r.ok && !r.redirected) await (await open()).put(path, r.clone()); // a login page must never replace Magni
  return r;
};

const photo = async (request, path) => {
  const c = await open(), kept = await c.match(path);
  if (kept) return kept;
  try {
    const r = await get(request, path);
    await Promise.all((await photos(c)).slice(0, -2).map(old => c.delete(old)));
    return r;
  } catch (err) { // no signal: any kept photo is better than none
    const last = (await photos(c)).at(-1);
    if (last) return c.match(last);
    throw err;
  }
};

addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  if (isPhoto(url.pathname)) return e.respondWith(photo(e.request, url.pathname));
  if (isMove(url.pathname)) return e.respondWith(open().then(c => c.match(url.pathname)).then(kept => kept || get(e.request, url.pathname)));
  if (!KEEP.includes(url.pathname)) return;
  const fresh = get(e.request, url.pathname);
  e.waitUntil(fresh.catch(() => {}));
  e.respondWith(Promise.race([fresh, new Promise((_, no) => setTimeout(no, 5000))]).catch(async () => {
    const old = await (await open()).match(url.pathname);
    if (!old) return fresh;
    return url.pathname === '/api/state' ? new Response(old.body, { headers: { 'Content-Type': 'application/json', 'X-Saved': '1' } }) : old;
  }));
});
