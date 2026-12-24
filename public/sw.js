const SHELL_CACHE = 'fala-thales-shell-v3';
const ASSETS_CACHE = 'fala-thales-assets-v1';
const SHELL_ASSETS = [
  '/',
  '/index.html',
  '/styles.css?v=2',
  '/app.js?v=2',
  '/catalog.json',
  '/manifest.webmanifest',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/icon-maskable-512.png',
  '/icons/apple-touch-icon.png',
  '/icons/favicon-64.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) =>
      Promise.all(
        SHELL_ASSETS.map((url) => cache.add(new Request(url, { cache: 'no-cache' }))),
      ),
    ).then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  const keep = new Set([SHELL_CACHE, ASSETS_CACHE]);
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.filter((key) => !keep.has(key)).map((key) => caches.delete(key)),
      ),
    ).then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Cache-first for immutable audio, emojis, and icons
  if (
    url.pathname.startsWith('/audio/') ||
    url.pathname.startsWith('/emojis/') ||
    url.pathname.startsWith('/icons/')
  ) {
    event.respondWith(
      caches.open(ASSETS_CACHE).then((cache) =>
        cache.match(request).then((cached) => {
          if (cached) return cached;
          return fetch(request).then((resp) => {
            if (resp && resp.status === 200) {
              cache.put(request, resp.clone());
            }
            return resp;
          });
        }),
      ),
    );
    return;
  }

  // Network-first bypassing stale HTTP cache for shell / catalog
  event.respondWith(
    fetch(request, { cache: 'no-cache' })
      .then((resp) => {
        if (resp && resp.status === 200) {
          const clone = resp.clone();
          caches.open(SHELL_CACHE).then((cache) => cache.put(request, clone));
        }
        return resp;
      })
      .catch(() => caches.match(request).then((cached) => cached || caches.match('/index.html'))),
  );
});
