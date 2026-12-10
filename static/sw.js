// Service worker : rend l'appli installable et affiche une page claire sans connexion.
const CACHE = 'cs-v1';
const A_GARDER = ['/hors-ligne/', '/static/css/app.css', '/static/js/htmx.min.js',
  '/static/polices/atkinson-hyperlegible-latin-400-normal.woff2',
  '/static/polices/atkinson-hyperlegible-latin-700-normal.woff2'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(A_GARDER)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).catch(() => caches.match('/hors-ligne/')));
    return;
  }
  if (new URL(req.url).pathname.startsWith('/static/')) {
    e.respondWith(caches.match(req).then((r) => r || fetch(req)));
  }
});
