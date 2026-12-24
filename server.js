import compression from 'compression';
import express from 'express';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const publicDir = path.join(__dirname, 'public');

const app = express();
const port = Number(process.env.PORT) || 8080;
const host = process.env.K_SERVICE ? '0.0.0.0' : '127.0.0.1';

app.disable('x-powered-by');
app.use((_req, res, next) => {
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Referrer-Policy', 'strict-origin-when-cross-origin');
  res.setHeader('X-Frame-Options', 'SAMEORIGIN');
  next();
});
app.use(compression());

app.get('/healthz', (_req, res) => {
  res.status(200).send('ok');
});

app.use(
  '/audio',
  express.static(path.join(publicDir, 'audio'), {
    maxAge: '365d',
    immutable: true,
  }),
);

app.use(
  '/emojis',
  express.static(path.join(publicDir, 'emojis'), {
    maxAge: '365d',
    immutable: true,
  }),
);

app.use(
  '/icons',
  express.static(path.join(publicDir, 'icons'), {
    maxAge: '365d',
    immutable: true,
  }),
);

app.use(
  express.static(publicDir, {
    maxAge: 0,
    setHeaders: (res, filePath) => {
      if (
        filePath.endsWith('sw.js') ||
        filePath.endsWith('manifest.webmanifest') ||
        filePath.endsWith('index.html') ||
        filePath.endsWith('catalog.json') ||
        filePath.endsWith('app.js') ||
        filePath.endsWith('styles.css')
      ) {
        res.setHeader('Cache-Control', 'no-cache');
      } else {
        res.setHeader('Cache-Control', 'public, max-age=3600');
      }
    },
  }),
);

app.get('*', (_req, res) => {
  res.setHeader('Cache-Control', 'no-cache');
  res.sendFile(path.join(publicDir, 'index.html'));
});

app.listen(port, host, () => {
  console.log(`Fala Thales! rodando em http://localhost:${port}`);
});
