const SHELL_CACHE = 'fala-thales-shell-v5';
const ASSETS_CACHE = 'fala-thales-assets-v1';
const SHELL_ASSETS = [
  '/',
  '/index.html',
  '/styles.css?v=3',
  '/app.js?v=3',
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
    caches
      .open(SHELL_CACHE)
      .then((cache) =>
        Promise.all(
          SHELL_ASSETS.map((url) => cache.add(new Request(url, { cache: 'no-cache' }))),
        ),
      )
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  const keep = new Set([SHELL_CACHE, ASSETS_CACHE]);
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => !keep.has(key)).map((key) => caches.delete(key))),
      )
      .then(() => self.clients.claim()),
  );
});

async function buildRangeResponse(cachedResponse, rangeHeader) {
  const data = await cachedResponse.arrayBuffer();
  const total = data.byteLength;
  const match = /^bytes=(\d*)-(\d*)$/i.exec(rangeHeader.trim());
  if (!match) return cachedResponse;

  let start;
  let end;
  if (match[1] === '' && match[2] !== '') {
    const suffix = Number(match[2]);
    start = Math.max(0, total - suffix);
    end = total - 1;
  } else {
    start = match[1] === '' ? 0 : Number(match[1]);
    end = match[2] === '' ? total - 1 : Math.min(total - 1, Number(match[2]));
  }

  if (Number.isNaN(start) || Number.isNaN(end) || start > end || start >= total) {
    return new Response(null, {
      status: 416,
      headers: { 'Content-Range': `bytes */${total}` },
    });
  }

  const chunk = data.slice(start, end + 1);
  return new Response(chunk, {
    status: 206,
    statusText: 'Partial Content',
    headers: {
      'Content-Type': cachedResponse.headers.get('Content-Type') || 'audio/mpeg',
      'Content-Range': `bytes ${start}-${end}/${total}`,
      'Content-Length': String(chunk.byteLength),
      'Accept-Ranges': 'bytes',
      'Cache-Control': 'public, max-age=31536000, immutable',
    },
  });
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Cache-first for immutable audio, emojis, and icons (with Range support for iOS Safari audio)
  if (
    url.pathname.startsWith('/audio/') ||
    url.pathname.startsWith('/emojis/') ||
    url.pathname.startsWith('/icons/')
  ) {
    event.respondWith(
      caches.open(ASSETS_CACHE).then(async (cache) => {
        const cacheKey = new Request(url.href, { method: 'GET' });
        const rangeHeader = url.pathname.startsWith('/audio/')
          ? request.headers.get('Range')
          : null;
        const reply = (res) => (rangeHeader ? buildRangeResponse(res, rangeHeader) : res);
        const cached = await cache.match(cacheKey);
        if (cached) return reply(cached);

        let resp;
        try {
          resp = await fetch(cacheKey);
        } catch (err) {
          // Offline logo após uma atualização: a versão antiga é melhor que silêncio
          const old = await cache.match(cacheKey, { ignoreSearch: true });
          if (old) return reply(old);
          throw err;
        }
        if (resp.status !== 200) return resp;

        try {
          await cache.put(cacheKey, resp.clone());
          // Remove as versões anteriores do mesmo arquivo
          for (const key of await cache.keys(cacheKey, { ignoreSearch: true })) {
            if (key.url !== cacheKey.url) await cache.delete(key);
          }
        } catch {
          // Sem espaço no aparelho: entrega o arquivo mesmo assim
        }
        return reply(resp);
      }),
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
