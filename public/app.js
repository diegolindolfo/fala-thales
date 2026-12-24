const THEME_COLORS = {
  falar: '#FBF6EC',
  quero: '#FBF6EC',
  sentir: '#FBF6EC',
  abc: '#FBF6EC',
  '123': '#FBF6EC',
  sons: '#FBF6EC',
  natal: '#EEF5EB',
};

let catalog = null;
let activeCategory = 'falar';
let playToken = 0;
let isSpeaking = false;
let lockTimer = null;
let activeItemId = null;
let activePadEl = null;

// Single-channel Web Audio engine with HTMLAudio fallback
const MAX_DECODED_BUFFERS = 32;
let audioCtx = null;
let currentSource = null;
const bufferCache = new Map();
const pendingBuffers = new Map();
const fallbackAudio = new Audio();
fallbackAudio.preload = 'auto';

function getCachedBuffer(url) {
  if (!bufferCache.has(url)) return null;
  const buf = bufferCache.get(url);
  bufferCache.delete(url);
  bufferCache.set(url, buf);
  return buf;
}

function setCachedBuffer(url, buf) {
  if (bufferCache.has(url)) {
    bufferCache.delete(url);
  } else if (bufferCache.size >= MAX_DECODED_BUFFERS) {
    const oldestKey = bufferCache.keys().next().value;
    bufferCache.delete(oldestKey);
  }
  bufferCache.set(url, buf);
}

const boardGrid = document.getElementById('board-grid');
const dockList = document.getElementById('dock-list');
const captionPill = document.getElementById('caption-pill');
const captionText = document.getElementById('caption-text');
const stopBtn = document.getElementById('stop-btn');
const installBtn = document.getElementById('install-btn');
const metaTheme = document.getElementById('meta-theme-color');

const STAR_SVG =
  '<svg class="letter-star" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.2l2.86 5.8 6.4.93-4.63 4.52 1.09 6.37L12 16.8l-5.72 3.02 1.09-6.37-4.63-4.52 6.4-.93L12 2.2z"/></svg>';

function ensureAudioContext() {
  try {
    if ('audioSession' in navigator) {
      navigator.audioSession.type = 'playback';
    }
  } catch {
    // ignore unsupported audioSession environments
  }
  if (!audioCtx) {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (Ctx) {
      audioCtx = new Ctx();
    }
  }
  if (audioCtx && (audioCtx.state === 'suspended' || audioCtx.state === 'interrupted')) {
    audioCtx.resume().catch(() => {});
  }
  return audioCtx;
}

function clearLockTimer() {
  if (lockTimer !== null) {
    clearTimeout(lockTimer);
    lockTimer = null;
  }
}

function setLockFailsafe(ms, token) {
  clearLockTimer();
  lockTimer = setTimeout(() => {
    finishPlayback(token);
  }, ms);
}

function syncBoardLock() {
  boardGrid.classList.toggle('is-busy', isSpeaking);
  for (const pad of boardGrid.querySelectorAll('.pad')) {
    if (isSpeaking && pad.dataset.itemId !== activeItemId) {
      pad.setAttribute('aria-disabled', 'true');
    } else {
      pad.removeAttribute('aria-disabled');
    }
  }
}

function finishPlayback(token) {
  if (token !== playToken) return;
  clearLockTimer();
  if (currentSource) {
    currentSource.onended = null;
    currentSource = null;
  }
  fallbackAudio.onended = null;
  fallbackAudio.onerror = null;
  fallbackAudio.onloadedmetadata = null;
  isSpeaking = false;
  clearActiveVisuals();
  syncBoardLock();
}

function stopCurrentPlayback() {
  playToken += 1;
  clearLockTimer();
  if (currentSource) {
    try {
      currentSource.onended = null;
      currentSource.stop(0);
      currentSource.disconnect();
    } catch {
      // ignore if already stopped
    }
    currentSource = null;
  }
  try {
    fallbackAudio.onended = null;
    fallbackAudio.onerror = null;
    fallbackAudio.onloadedmetadata = null;
    fallbackAudio.pause();
    fallbackAudio.currentTime = 0;
  } catch {
    // ignore
  }
  isSpeaking = false;
  clearActiveVisuals();
  syncBoardLock();
}

function clearActiveVisuals() {
  if (activePadEl) {
    activePadEl.classList.remove('is-playing');
    activePadEl.setAttribute('aria-pressed', 'false');
    activePadEl = null;
  }
  activeItemId = null;
  captionPill.classList.remove('is-speaking');
  stopBtn.hidden = true;
}

function setSpeakingVisuals(item, padEl) {
  if (activePadEl && activePadEl !== padEl) {
    activePadEl.classList.remove('is-playing');
    activePadEl.setAttribute('aria-pressed', 'false');
  }
  activeItemId = item.id;
  activePadEl = padEl;
  padEl.classList.add('is-playing');
  padEl.setAttribute('aria-pressed', 'true');
  captionText.textContent = item.phrase;
  captionPill.classList.add('is-speaking');
  stopBtn.hidden = false;
}

async function loadAudioBuffer(url) {
  const cached = getCachedBuffer(url);
  if (cached) {
    return cached;
  }
  if (pendingBuffers.has(url)) {
    return pendingBuffers.get(url);
  }
  const ctx = ensureAudioContext();
  if (!ctx) {
    return null;
  }
  const p = fetch(url)
    .then((res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.arrayBuffer();
    })
    .then((arr) => ctx.decodeAudioData(arr))
    .then((decoded) => {
      setCachedBuffer(url, decoded);
      pendingBuffers.delete(url);
      return decoded;
    })
    .catch(() => {
      pendingBuffers.delete(url);
      return null;
    });
  pendingBuffers.set(url, p);
  return p;
}

let prefetchToken = 0;

async function prefetchCategory(categoryId) {
  if (!catalog) return;
  const myPrefetch = ++prefetchToken;
  const items = catalog.items.filter((i) => i.category === categoryId);
  for (const item of items) {
    if (myPrefetch !== prefetchToken) return;
    if (bufferCache.has(item.audioUrl) || pendingBuffers.has(item.audioUrl)) {
      continue;
    }
    try {
      const res = await fetch(item.audioUrl);
      if (!res.ok || myPrefetch !== prefetchToken) continue;
      const arr = await res.arrayBuffer();
      if (myPrefetch !== prefetchToken || !audioCtx) continue;
      const buf = await audioCtx.decodeAudioData(arr);
      setCachedBuffer(item.audioUrl, buf);
    } catch {
      // ignore transient network errors; audio loads on demand
    }
  }
}

async function playItem(item, padEl) {
  if (isSpeaking) return;
  ensureAudioContext();

  const myToken = ++playToken;
  isSpeaking = true;
  setSpeakingVisuals(item, padEl);
  syncBoardLock();
  setLockFailsafe(10000, myToken);

  const ctx = audioCtx;
  if (ctx) {
    const buffer = await loadAudioBuffer(item.audioUrl);
    if (myToken !== playToken) {
      return;
    }
    if (buffer) {
      if (ctx.state === 'suspended' || ctx.state === 'interrupted') {
        await ctx.resume().catch(() => {});
      }
      if (myToken !== playToken) {
        return;
      }
      const src = ctx.createBufferSource();
      src.buffer = buffer;
      src.connect(ctx.destination);
      src.onended = () => {
        finishPlayback(myToken);
      };
      currentSource = src;
      setLockFailsafe(Math.ceil((buffer.duration + 0.8) * 1000), myToken);
      src.start(0);
      return;
    }
  }

  // Fallback to single shared HTMLAudioElement
  if (myToken !== playToken) return;
  fallbackAudio.src = item.audioUrl;
  fallbackAudio.onloadedmetadata = () => {
    if (myToken === playToken && Number.isFinite(fallbackAudio.duration)) {
      setLockFailsafe(Math.ceil((fallbackAudio.duration + 0.8) * 1000), myToken);
    }
  };
  fallbackAudio.onended = () => {
    finishPlayback(myToken);
  };
  fallbackAudio.onerror = () => {
    finishPlayback(myToken);
  };
  fallbackAudio.play().catch(() => {
    finishPlayback(myToken);
  });
}

function renderDock() {
  dockList.innerHTML = '';
  for (const cat of catalog.categories) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dock-tab';
    btn.dataset.cat = cat.id;
    btn.setAttribute('aria-current', cat.id === activeCategory ? 'page' : 'false');

    if (cat.iconType === 'emoji') {
      const img = document.createElement('img');
      img.src = cat.iconUrl;
      img.alt = '';
      img.width = 32;
      img.height = 32;
      img.className = 'dock-icon-img';
      img.decoding = 'async';
      img.draggable = false;
      btn.appendChild(img);
    } else {
      const badge = document.createElement('span');
      badge.className = 'dock-icon-text';
      badge.textContent = cat.iconText;
      badge.setAttribute('aria-hidden', 'true');
      btn.appendChild(badge);
    }

    const label = document.createElement('span');
    label.className = 'dock-label';
    label.textContent = cat.label;
    btn.appendChild(label);

    btn.addEventListener('click', () => {
      ensureAudioContext();
      selectCategory(cat.id, true);
    });
    dockList.appendChild(btn);
  }
}

function createPadElement(item, index) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = item.featured ? 'pad is-featured' : 'pad';
  btn.dataset.itemId = item.id;
  btn.setAttribute('aria-pressed', activeItemId === item.id ? 'true' : 'false');
  btn.setAttribute('aria-label', item.phrase);

  if (item.letter) {
    const tile = document.createElement('span');
    tile.className = `letter-tile letter-tone-${index % 6}`;

    const glyph = document.createElement('span');
    glyph.className = 'letter-glyph';
    glyph.textContent = item.letter;
    tile.appendChild(glyph);

    const mini = document.createElement('img');
    mini.src = item.emojiUrl;
    mini.alt = '';
    mini.width = 42;
    mini.height = 42;
    mini.className = 'letter-mini-emoji';
    mini.decoding = 'async';
    mini.draggable = false;
    tile.appendChild(mini);

    if (item.featured) {
      tile.insertAdjacentHTML('beforeend', STAR_SVG);
    }
    btn.appendChild(tile);
  } else {
    const visual = document.createElement('span');
    visual.className = 'pad-visual';

    const img = document.createElement('img');
    img.src = item.emojiUrl;
    img.alt = '';
    img.width = 108;
    img.height = 108;
    img.className = 'pad-emoji';
    img.decoding = 'async';
    img.draggable = false;
    if (index < 6) {
      img.fetchPriority = 'high';
    }
    visual.appendChild(img);
    btn.appendChild(visual);
  }

  const label = document.createElement('span');
  label.className = 'pad-label';
  label.textContent = item.label;
  btn.appendChild(label);

  btn.addEventListener('click', () => {
    playItem(item, btn);
  });

  if (activeItemId === item.id) {
    btn.classList.add('is-playing');
    activePadEl = btn;
  }
  return btn;
}

function renderBoard(categoryId) {
  const items = catalog.items.filter((i) => i.category === categoryId);
  boardGrid.dataset.view = categoryId;
  const frag = document.createDocumentFragment();
  items.forEach((item, idx) => {
    frag.appendChild(createPadElement(item, idx));
  });
  boardGrid.innerHTML = '';
  boardGrid.appendChild(frag);
  syncBoardLock();
}

function selectCategory(categoryId, updateHash = false) {
  if (!catalog.categories.some((c) => c.id === categoryId)) {
    categoryId = catalog.categories[0].id;
  }
  activeCategory = categoryId;
  document.body.dataset.category = categoryId;
  if (metaTheme) {
    metaTheme.setAttribute('content', THEME_COLORS[categoryId] || '#FBF6EC');
  }
  for (const tab of dockList.querySelectorAll('.dock-tab')) {
    tab.setAttribute('aria-current', tab.dataset.cat === categoryId ? 'page' : 'false');
  }
  if (updateHash && location.hash !== `#${categoryId}`) {
    history.replaceState(null, '', `#${categoryId}`);
  }
  if (!isSpeaking) {
    captionText.textContent = 'Toque em uma figura';
  }
  renderBoard(categoryId);
  window.scrollTo({ top: 0, behavior: 'auto' });
  prefetchCategory(categoryId);
}

stopBtn.addEventListener('click', () => {
  stopCurrentPlayback();
  captionText.textContent = 'Toque em uma figura';
});

document.addEventListener('visibilitychange', () => {
  if (document.hidden && isSpeaking) {
    stopCurrentPlayback();
    captionText.textContent = 'Toque em uma figura';
  }
});

window.addEventListener('hashchange', () => {
  if (!catalog) return;
  const hashCat = location.hash.replace('#', '').trim();
  if (hashCat && hashCat !== activeCategory) {
    selectCategory(hashCat, false);
  }
});

// PWA install prompt support
let deferredInstallPrompt = null;
window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredInstallPrompt = e;
  installBtn.hidden = false;
});

installBtn.addEventListener('click', async () => {
  if (!deferredInstallPrompt) return;
  deferredInstallPrompt.prompt();
  await deferredInstallPrompt.userChoice.catch(() => {});
  deferredInstallPrompt = null;
  installBtn.hidden = true;
});

window.addEventListener('appinstalled', () => {
  installBtn.hidden = true;
  deferredInstallPrompt = null;
});

// Block accidental long-press native image/context menus on touch devices
document.addEventListener('contextmenu', (e) => {
  if (e.target instanceof Element && e.target.closest('.pad, .dock-tab, .topbar')) {
    e.preventDefault();
  }
});

let warmupStarted = false;

function scheduleOfflineWarmup() {
  if (warmupStarted || !catalog) return;
  if (navigator.connection && navigator.connection.saveData) return;
  warmupStarted = true;

  setTimeout(async () => {
    // Espera o SW assumir a página, senão os arquivos não vão para o Cache Storage
    const sw = navigator.serviceWorker;
    if (sw && !sw.controller) {
      await new Promise((r) => sw.addEventListener('controllerchange', r, { once: true }));
    }
    const urls = new Set();
    for (const cat of catalog.categories) {
      if (cat.iconUrl) urls.add(cat.iconUrl);
    }
    for (const item of catalog.items) {
      if (item.emojiUrl) urls.add(item.emojiUrl);
      if (item.audioUrl) urls.add(item.audioUrl);
    }
    for (const url of urls) {
      while (isSpeaking) {
        await new Promise((r) => setTimeout(r, 350));
      }
      try {
        await fetch(url, { priority: 'low' });
      } catch {
        // ignore offline/transient errors; retries on demand
      }
    }
  }, 3500);
}

// First-touch AudioContext unlock for iOS Safari
document.addEventListener('pointerdown', () => ensureAudioContext(), { once: true, passive: true });

async function boot() {
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).catch(() => {});
  }

  try {
    const res = await fetch('/catalog.json');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    catalog = await res.json();
    renderDock();
    const initial = location.hash.replace('#', '').trim() || catalog.categories[0].id;
    selectCategory(initial, false);
    scheduleOfflineWarmup();
  } catch (err) {
    console.error('Erro ao carregar catálogo:', err);
    boardGrid.innerHTML = '<p class="loading-note">Não foi possível carregar as figuras. Recarregue a página.</p>';
  }
}

boot();
