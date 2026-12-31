// Cache the app shell for offline use. Market data stays on the API path.
const CACHE = 'nex-shell-v137';
const SHELL = [
  '/', '/common.js', '/style.css', '/pwa.js', '/icon.svg', '/manifest.webmanifest',
  '/app.js', '/market-flows.js', '/market.css', '/ipo.js', '/ipo.css', '/research.js', '/research.css',
  '/opportunities.js', '/opportunities.css', '/chart.js', '/chart.css', '/lightweight-charts.js',
  '/sector-news.js', '/sector-news.css', '/valuation.js', '/deep-research.js', '/deep-research.css',
  '/stock-show.js', '/stock-show.css',
  '/fonts/Geist.woff2', '/fonts/Geist-Italic.woff2'
];
// Cache compatibility icons only when a browser needs them.
const CACHEABLE = new Set([...SHELL, '/favicon.ico', '/icon-192.png', '/icon.png']);

self.addEventListener('install', event => {
  const freshShell = SHELL.map(url => new Request(url, {cache: 'reload'}));
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(freshShell)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key => key.startsWith('nex-shell-') && key !== CACHE).map(key => caches.delete(key)));
    // Let the browser start the document request while the worker wakes up.
    if (self.registration.navigationPreload) {
      await self.registration.navigationPreload.enable().catch(() => {});
    }
    await self.clients.claim();
  })());
});
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;
  if (!CACHEABLE.has(url.pathname)) return;
  const network = request.mode === 'navigate'
    ? event.preloadResponse.catch(() => undefined).then(response => response || fetch(request, {cache: 'no-cache'}))
    : fetch(request, {cache: 'no-cache'});
  event.respondWith(network.then(response => {
    if (response.ok) {
      const copy = response.clone();
      event.waitUntil(caches.open(CACHE).then(cache => cache.put(request, copy)));
    }
    return response;
  }).catch(() => caches.match(request)));
});
