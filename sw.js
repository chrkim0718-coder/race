const MODEL_CACHE = 'race-models-v1';
const TILE_CACHE = 'vworld-tiles-v1';
const MAX_TILE_ENTRIES = 6000;
const PRUNE_TARGET = 5100;

let sessionHits = 0;
let sessionMisses = 0;
let writeCount = 0;
let pruning = false;

self.addEventListener('install', () => {
    self.skipWaiting();
});

self.addEventListener('activate', (event) => {
    const keep = new Set([MODEL_CACHE, TILE_CACHE]);
    event.waitUntil(
        caches.keys()
            .then((keys) => Promise.all(keys.filter((k) => !keep.has(k)).map((k) => caches.delete(k))))
            .then(() => self.clients.claim())
    );
});

function isVWorldCacheable(url) {
    const host = url.hostname;
    if (!host.endsWith('.vworld.kr') && host !== 'vworld.kr') return false;
    const path = url.pathname.toLowerCase();
    // Always fetch bootstrap init script & JSONP search fresh
    if (path.includes('webglmapinit') || path.includes('/req/search')) return false;
    // Cache 3D tiles, DEM terrain, XDO buildings, textures, imagery tiles, and static assets
    if (host.startsWith('xdworld.') || host.startsWith('cdn.')) return true;
    if (host.startsWith('api.')) {
        return path.startsWith('/req/wmts') || path.startsWith('/req/wms') || path.startsWith('/req/image') || path.startsWith('/req/data');
    }
    if (host.startsWith('map.')) {
        return /\.(png|jpe?g|webp|dds|bin|b3dm|i3dm|cmpt|pnts|glb|gltf|xdo|dat|terrain|json|wasm|js|css|svg|ico)(\?|$)/i.test(path)
            || path.includes('/tile') || path.includes('/xd') || path.includes('/layer');
    }
    return false;
}

function isSameOriginModel(url) {
    return url.origin === self.location.origin && url.pathname.toLowerCase().endsWith('.glb');
}

async function pruneTileCache(targetCount = PRUNE_TARGET) {
    if (pruning) return;
    pruning = true;
    try {
        const cache = await caches.open(TILE_CACHE);
        const keys = await cache.keys();
        if (keys.length > targetCount) {
            const removeCount = keys.length - targetCount;
            for (let i = 0; i < removeCount; i++) {
                await cache.delete(keys[i]);
            }
        }
    } catch (_) {
    } finally {
        pruning = false;
    }
}

async function cacheFirst(request, cacheName, trackStats) {
    const cache = await caches.open(cacheName);
    const cached = await cache.match(request);
    if (cached) {
        if (trackStats) sessionHits++;
        return cached;
    }
    if (trackStats) sessionMisses++;
    const response = await fetch(request);
    if (response && response.status === 200 && (response.type === 'basic' || response.type === 'cors')) {
        const copy = response.clone();
        cache.put(request, copy).then(() => {
            if (cacheName === TILE_CACHE) {
                writeCount++;
                if (writeCount >= 80) {
                    writeCount = 0;
                    pruneTileCache(MAX_TILE_ENTRIES);
                }
            }
        }).catch(() => {
            if (cacheName === TILE_CACHE) {
                pruneTileCache(Math.floor(PRUNE_TARGET * 0.7));
            }
        });
    }
    return response;
}

self.addEventListener('fetch', (event) => {
    const req = event.request;
    if (req.method !== 'GET') return;

    let url;
    try {
        url = new URL(req.url);
    } catch (_) {
        return;
    }

    if (isSameOriginModel(url)) {
        event.respondWith(cacheFirst(req, MODEL_CACHE, false));
        return;
    }

    if (isVWorldCacheable(url)) {
        event.respondWith(cacheFirst(req, TILE_CACHE, true));
    }
});

self.addEventListener('message', (event) => {
    const data = event.data;
    if (!data || !data.type) return;
    const replyPort = event.ports && event.ports[0];

    if (data.type === 'GET_CACHE_STATS') {
        caches.open(TILE_CACHE)
            .then((cache) => cache.keys())
            .then((keys) => {
                const payload = {
                    entries: keys.length,
                    hits: sessionHits,
                    misses: sessionMisses,
                };
                if (replyPort) replyPort.postMessage(payload);
            })
            .catch(() => {
                if (replyPort) replyPort.postMessage({ entries: 0, hits: sessionHits, misses: sessionMisses });
            });
    } else if (data.type === 'CLEAR_TILE_CACHE') {
        caches.delete(TILE_CACHE)
            .then(() => {
                sessionHits = 0;
                sessionMisses = 0;
                if (replyPort) replyPort.postMessage({ ok: true });
            })
            .catch(() => {
                if (replyPort) replyPort.postMessage({ ok: false });
            });
    }
});
