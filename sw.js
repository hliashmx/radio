// Radio app shell cache.
// - The page: the cached copy at once, refreshed in the background (so a push shows up on the next open).
// - Logos and icons: from the cache; the grid logos are precached, the rest filled on first use
//   (their URLs carry ?v=N, bump it to replace one).
// - Streams, station APIs and the schedule JSON are never touched: they always go straight to the network.
// - The square artwork (logos/art/*.jpg) isn't touched either: the iPhone lock screen showed no cover when it came
//   from this cache. The browser's normal HTTP cache still keeps it.
const VERSION = "radio-v3";
// Same ?v= as logoUrl() in index.html, so the page's requests hit these entries.
const LOGOS = ["nts", "kiosk", "dublab", "lyl", "lot", "wwfm", "subtle", "cashmere", "doyou", "echobox", "rrfm", "operator"]
  .map(n => `logos/${n}.png?v=2`);
const SHELL = ["./", "manifest.webmanifest", "icons/icon-32.png", "icons/icon-180.png", "icons/icon-192.png", ...LOGOS];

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
  if (req.method !== "GET" || url.origin !== location.origin || url.pathname.endsWith(".json") || url.pathname.includes("/logos/art/") || req.headers.has("range")) return;

  if (req.mode === "navigate") {
    // Stale-while-revalidate: no waiting on a weak connection. no-cache makes the refresh revalidate
    // instead of trusting the HTTP cache (GitHub Pages sends max-age=600).
    e.respondWith((async () => {
      const cache = await caches.open(VERSION);
      const cached = await cache.match("./");
      const refresh = fetch(req, { cache: "no-cache" }).then(r => { if (r.ok) cache.put("./", r.clone()); return r; });
      if (cached) { e.waitUntil(refresh.catch(() => {})); return cached; }
      return refresh.catch(() => Response.error());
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
