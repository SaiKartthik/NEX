// Cache the app shell for offline use. Market data stays on the API path.
const CACHE = 'nex-shell-v61';
const SHELL = [
  '/', '/common.js', '/style.css', '/pwa.js', '/icon.png', '/manifest.webmanifest',
  '/app.js', '/market.css', '/ipo.js', '/ipo.css', '/research.js', '/research.css',
  '/opportunities.js', '/opportunities.css', '/chart.js', '/chart.css', '/lightweight-charts.js',
  '/sector-news.js', '/sector-news.css', '/deep-research.js', '/deep-research.css',
  '/stock-show.js', '/stock-show.css'
];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith('nex-shell-') && key !== CACHE).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;
  if (!SHELL.includes(url.pathname)) return;
  event.respondWith(fetch(request).then(response => {
    if (response.ok) {
      const copy = response.clone();
      event.waitUntil(caches.open(CACHE).then(cache => cache.put(request, copy)));
    }
    return response;
  }).catch(() => caches.match(request)));
});
