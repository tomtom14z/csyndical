// Service worker : rend l'appli installable, affiche une page claire sans connexion,
// et reçoit les notifications sur l'appareil.
const CACHE = 'cs-v2';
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

self.addEventListener('push', (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { texte: e.data && e.data.text() }; }
  const travail = [self.registration.showNotification(d.titre || 'Conseil syndical', {
    body: d.texte || 'Il y a du nouveau.',
    icon: '/static/icones/icone-192.png',
    badge: '/static/icones/icone-192.png',
    data: { url: d.url || '/' },
    lang: 'fr',
  })];
  if (d.nb && self.navigator && navigator.setAppBadge) travail.push(navigator.setAppBadge(d.nb).catch(() => {}));
  e.waitUntil(Promise.all(travail));
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((fenetres) => {
    for (const f of fenetres) {
      if ('focus' in f) { f.navigate(url); return f.focus(); }
    }
    return self.clients.openWindow(url);
  }));
});
