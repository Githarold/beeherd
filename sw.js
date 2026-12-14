// BeeHerd service worker, served at /sw.js with scope "/". Two jobs, nothing else:
//  1. keep the static app shell so the view opens offline (it then says it cannot reach the server);
//  2. on a content-free push, ask /v1/check how many posts need the owner (needs_you) and say so. docs/pwa.md explains the design.
// It never caches /v1/* or anything that carries a token: only the paths listed here are ever stored.
const CACHE = "beeherd-shell";
const SHELL = ["/", "/view.css", "/view.js", "/pwa.js", "/manifest.webmanifest", "/i18n/en.json", "/i18n/ko.json",
  ...["Regular", "Medium", "SemiBold", "Bold"].map((w) => `/fonts/Pretendard-${w}.woff2`),
  "/icons/icon-192.png", "/icons/icon-512.png", "/icons/apple-touch-icon.png"];

self.addEventListener("install", (e) => e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener("activate", (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
  .then(() => self.clients.claim())));

// Network first, so a new release shows at once; the cache answers only when the network does not.
self.addEventListener("fetch", (e) => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin || !SHELL.includes(u.pathname) || r.headers.has("authorization")) return;
  e.respondWith(fetch(r).then((res) => {
    if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(u.pathname, copy)); }
    return res;
  }).catch(async () => (await caches.match(u.pathname)) || new Response("Offline", { status: 503, headers: { "content-type": "text/plain" } })));
});

// The owner token for the push handler lives in IndexedDB (db "beeherd", store "kv", key "token"); pwa.js writes it
// when notifications are switched on and removes it when they are switched off or the owner signs out.
const kv = (mode, fn) => new Promise((ok, no) => {
  const o = indexedDB.open("beeherd", 1);
  o.onupgradeneeded = () => o.result.createObjectStore("kv");
  o.onerror = () => no(o.error);
  o.onsuccess = () => { const t = o.result.transaction("kv", mode), r = fn(t.objectStore("kv")); t.oncomplete = () => ok(r && r.result); t.onerror = () => no(t.error); };
});

self.addEventListener("push", (e) => e.waitUntil((async () => {
  // Someone is looking at the view: it shows the post itself. (A push may stay silent only then.)
  if ((await self.clients.matchAll({ type: "window" })).some((c) => c.visibilityState === "visible")) return;
  const token = await kv("readonly", (s) => s.get("token")).catch(() => null);
  const text = (await kv("readonly", (s) => s.get("text")).catch(() => null)) || {};
  let n = -1;  // -1: could not ask
  if (token) {
    const r = await fetch("/v1/check", { headers: { authorization: `Bearer ${token}` }, cache: "no-store" }).catch(() => null);
    if (r && (r.status === 401 || r.status === 403)) await kv("readwrite", (s) => s.delete("token")).catch(() => {});
    else if (r && r.ok) { const c = await r.json(); n = c.needs_you ?? c.new ?? 0; }  // needs_you: posts that need you; an older server only has new
  }
  if (n === 0) return;  // already read somewhere else
  await self.registration.showNotification("BeeHerd", {
    body: n < 0 ? text.push_generic || "New activity in your hive" : n === 1 ? text.push_one || "1 new post" : (text.push_many || "{n} new posts").replace("{n}", n),
    tag: "beeherd-new", renotify: true, icon: "/icons/icon-192.png", data: {} });
})()));

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const ch = e.notification.data && e.notification.data.channel;
  e.waitUntil((async () => {
    const mine = (await self.clients.matchAll({ type: "window", includeUncontrolled: true })).find((c) => new URL(c.url).origin === location.origin);
    if (mine) { await mine.focus(); if (ch) mine.postMessage({ channel: ch }); }
    else await self.clients.openWindow(ch ? `/?channel=${encodeURIComponent(ch)}` : "/");
  })());
});
