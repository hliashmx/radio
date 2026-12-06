// Radio app shell cache.
// - The page: network first (so a push shows up on the next open), the cached copy if the network is slow or gone.
// - Logos and icons: from the cache, filled on first use (their URLs carry ?v=N, bump it to replace one).
// - Streams, station APIs, fonts and the schedule JSON are never touched: they always go straight to the network.
const VERSION = "radio-v1";
const SHELL = ["./", "manifest.webmanifest", "icons/icon-32.png", "icons/icon-180.png", "icons/icon-192.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(VERSION).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin || url.pathname.endsWith(".json") || req.headers.has("range")) return;

  if (req.mode === "navigate") {
    e.respondWith((async () => {
      const cache = await caches.open(VERSION);
      const net = fetch(req).then(r => { if (r.ok) cache.put("./", r.clone()); return r; });
      net.catch(() => {}); // a late failure after the cached copy was served is fine
      // Give the network 4 s, then fall back to the last good copy (and still let the fetch refresh it).
      const slow = new Promise(res => setTimeout(res, 4000)).then(() => cache.match("./"));
      try { return (await Promise.race([net, slow])) || await net; }
      catch { return (await cache.match("./")) || Response.error(); }
    })());
    return;
  }

  if (/\.(png|jpg|svg|webmanifest)$/.test(url.pathname)) {
    e.respondWith(caches.open(VERSION).then(async cache => {
      const hit = await cache.match(req);
      if (hit) return hit;
      const r = await fetch(req);
      if (r.ok) cache.put(req, r.clone());
      return r;
    }));
  }
});
