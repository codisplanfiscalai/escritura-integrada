/* Deliberately cache only the public offline message, never the app or its data. */
const PREFIX = 'escriture-public-offline-';
const CACHE = PREFIX + 'v2';
const PAGE = '/offline.html';

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const response = await fetch(PAGE, { cache: 'reload', credentials: 'omit', redirect: 'error' });
    if (!response.ok || !response.headers.get('Content-Type')?.startsWith('text/html')) {
      throw new Error('Offline page unavailable');
    }
    const cache = await caches.open(CACHE);
    await cache.put(PAGE, response);
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    await Promise.all((await caches.keys()).filter(k => k.startsWith(PREFIX) && k !== CACHE).map(k => caches.delete(k)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  // The SPA is at the origin root. Tools, download links, files and all APIs pass through.
  if (request.method !== 'GET' || request.mode !== 'navigate' || url.origin !== self.location.origin || url.pathname !== '/') return;
  event.respondWith(fetch(request).catch(async () => {
    const offline = await (await caches.open(CACHE)).match(PAGE);
    if (offline) return offline;
    return new Response('Sem conexão. Tente novamente quando estiver online.', {
      status: 503, headers: {'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store'},
    });
  }));
});
