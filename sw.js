const MODEL_CACHE = 'race-models-v2';
const BUILDING_CACHE = 'vworld-buildings-v1';
const TILE_CACHE = 'vworld-tiles-v1';
const MAX_BUILDING_ENTRIES = 30000;
const PRUNE_BUILDING_TARGET = 27000;
const MAX_TILE_ENTRIES = 12000;
const PRUNE_TILE_TARGET = 10000;

let sessionHits = 0;
let sessionMisses = 0;
let buildingWriteCount = 0;
let tileWriteCount = 0;
const pruningMap = { [BUILDING_CACHE]: false, [TILE_CACHE]: false };

self.addEventListener('install', () => {
    self.skipWaiting();
});

self.addEventListener('activate', (event) => {
    const keep = new Set([MODEL_CACHE, BUILDING_CACHE, TILE_CACHE]);
    event.waitUntil(
        caches.keys()
            .then((keys) => Promise.all(keys.filter((k) => !keep.has(k)).map((k) => caches.delete(k))))
            .then(() => self.clients.claim())
    );
});

function isBuildingAsset(url) {
    const host = url.hostname.toLowerCase();
    const path = url.pathname.toLowerCase();
    const search = url.search.toLowerCase();
    if (!host.endsWith('.vworld.kr') && host !== 'vworld.kr') return false;
    // V-World 3D building endpoints: XDServer object/node, facility_build, b3dm/xdo/glb/gltf/textures
    if (path.includes('requestlayerobject') || path.includes('requestlayernode')) return true;
    if (search.includes('facility_build') || search.includes('build') || search.includes('.xdo') || search.includes('.b3dm')) return true;
    if (/\.(xdo|b3dm|i3dm|cmpt|pnts|glb|gltf|bin|dds)(\?|$)/i.test(path)) return true;
    if (host.startsWith('xdworld.') && (path.includes('xdserver') || path.includes('data'))) return true;
    return false;
}

function isVWorldCacheable(url) {
    const host = url.hostname.toLowerCase();
    if (!host.endsWith('.vworld.kr') && host !== 'vworld.kr') return false;
    const path = url.pathname.toLowerCase();
    // Always fetch bootstrap init script & JSONP search fresh
    if (path.includes('webglmapinit') || path.includes('/req/search')) return false;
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

function makeCacheKey(url) {
    const clean = new URL(url.href);
    // Strip pure cache-busting params if any, preserving all V-World spatial/object params
    ['_t', 'timestamp', 'rand', 'cachebuster'].forEach((p) => clean.searchParams.delete(p));
    return clean.href;
}

async function pruneCache(cacheName, maxEntries, targetCount) {
    if (pruningMap[cacheName]) return;
    pruningMap[cacheName] = true;
    try {
        const cache = await caches.open(cacheName);
        const keys = await cache.keys();
        if (keys.length > maxEntries) {
            const removeCount = keys.length - targetCount;
            for (let i = 0; i < removeCount; i++) {
                await cache.delete(keys[i]);
            }
        }
    } catch (_) {
    } finally {
        pruningMap[cacheName] = false;
    }
}

async function cacheFirst(request, url, cacheName, trackStats) {
    const cache = await caches.open(cacheName);
    const cacheKey = makeCacheKey(url);
    const cached = await cache.match(cacheKey, { ignoreVary: true });
    if (cached) {
        if (trackStats) sessionHits++;
        return cached;
    }
    if (trackStats) sessionMisses++;
    const response = await fetch(request);
    if (response && response.status === 200 && (response.type === 'basic' || response.type === 'cors')) {
        const copy = response.clone();
        cache.put(cacheKey, copy).then(() => {
            if (cacheName === BUILDING_CACHE) {
                buildingWriteCount++;
                if (buildingWriteCount >= 200) {
                    buildingWriteCount = 0;
                    pruneCache(BUILDING_CACHE, MAX_BUILDING_ENTRIES, PRUNE_BUILDING_TARGET);
                }
            } else if (cacheName === TILE_CACHE) {
                tileWriteCount++;
                if (tileWriteCount >= 120) {
                    tileWriteCount = 0;
                    pruneCache(TILE_CACHE, MAX_TILE_ENTRIES, PRUNE_TILE_TARGET);
                }
            }
        }).catch(() => {
            // Quota pressure: prune terrain/imagery tiles first so buildings stay intact
            if (cacheName === TILE_CACHE) {
                pruneCache(TILE_CACHE, 0, Math.floor(PRUNE_TILE_TARGET * 0.6));
            } else if (cacheName === BUILDING_CACHE) {
                pruneCache(TILE_CACHE, 0, Math.floor(PRUNE_TILE_TARGET * 0.5));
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
        event.respondWith(cacheFirst(req, url, MODEL_CACHE, false));
        return;
    }

    if (isBuildingAsset(url)) {
        event.respondWith(cacheFirst(req, url, BUILDING_CACHE, true));
        return;
    }

    if (isVWorldCacheable(url)) {
        event.respondWith((async () => {
            // Hallasan uses live imagery only. Keep the race cache behavior for other pages.
            if (url.hostname === 'api.vworld.kr' && url.pathname.startsWith('/req/wmts/')) {
                const client = event.clientId ? await self.clients.get(event.clientId) : null;
                if (client) {
                    const page = new URL(client.url);
                    if (page.origin === self.location.origin &&
                        (page.pathname === '/hallasan' || page.pathname.startsWith('/hallasan/'))) {
                        return fetch(req, { cache: 'no-store' });
                    }
                }
            }
            return cacheFirst(req, url, TILE_CACHE, true);
        })());
    }
});

self.addEventListener('message', (event) => {
    const data = event.data;
    if (!data || !data.type) return;
    const replyPort = event.ports && event.ports[0];

    if (data.type === 'GET_CACHE_STATS') {
        Promise.all([
            caches.open(BUILDING_CACHE).then((c) => c.keys()),
            caches.open(TILE_CACHE).then((c) => c.keys()),
        ])
            .then(([bKeys, tKeys]) => {
                const payload = {
                    buildings: bKeys.length,
                    tiles: tKeys.length,
                    entries: bKeys.length + tKeys.length,
                    hits: sessionHits,
                    misses: sessionMisses,
                };
                if (replyPort) replyPort.postMessage(payload);
            })
            .catch(() => {
                if (replyPort) replyPort.postMessage({ buildings: 0, tiles: 0, entries: 0, hits: sessionHits, misses: sessionMisses });
            });
    } else if (data.type === 'CLEAR_TILE_CACHE') {
        Promise.all([caches.delete(BUILDING_CACHE), caches.delete(TILE_CACHE)])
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
