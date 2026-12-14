// BeeHerd PWA glue, loaded after view.js (it uses view.js's $, T, data, setFilter): registers the service worker, offers
// "install", and turns new-post notifications on and off. See docs/pwa.md. Nothing here draws anything but two small buttons.
(() => {
  const standalone = navigator.standalone || matchMedia("(display-mode: standalone)").matches || new URLSearchParams(location.search).has("app");  // ?app: the desktop app's window on a board elsewhere
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const canNotify = "Notification" in window && "serviceWorker" in navigator;
  const ready = "serviceWorker" in navigator ? navigator.serviceWorker.ready : null;
  let offer = null, seen = null, pushed = false, written = "";  // seen: posts already looked at (null until the first draw)
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});

  // The worker cannot see sessionStorage, so the owner token (and the words for its notifications) go to IndexedDB while notifications are on.
  const kv = (mode, fn) => new Promise((ok, no) => {
    const o = indexedDB.open("beeherd", 1);
    o.onupgradeneeded = () => o.result.createObjectStore("kv");
    o.onerror = () => no(o.error);
    o.onsuccess = () => { const t = o.result.transaction("kv", mode), r = fn(t.objectStore("kv")); t.oncomplete = () => ok(r && r.result); t.onerror = () => no(t.error); };
  });
  const on = () => canNotify && localStorage.getItem("bh-notify") === "1" && Notification.permission === "granted";
  const token = () => sessionStorage.getItem("bh");
  const api = async (path, method = "GET", body, tk = token()) => {
    const r = await fetch(path, { method, headers: { authorization: `Bearer ${tk}`, ...(body ? { "content-type": "application/json" } : {}) }, body: body && JSON.stringify(body) });
    if (!r.ok) throw Object.assign(new Error((await r.json().catch(() => ({}))).error || r.statusText), { status: r.status });
    return r.json();
  };
  const bytes = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

  async function sync() {  // token + words for the worker (and for the installed app's next start); only when something changed
    const v = JSON.stringify([token(), T.push_one, T.push_many, T.push_generic]);
    if (!token() || v === written) return;
    written = v;
    await kv("readwrite", (s) => { s.put(token(), "token"); s.put({ push_one: T.push_one, push_many: T.push_many, push_generic: T.push_generic }, "text"); });
  }

  // Real push where the browser has it (it needs HTTPS or localhost and a push service); the page-only notifications below are the fallback.
  async function subscribe() {
    const reg = await ready;
    if (!reg.pushManager) return false;
    let s = await reg.pushManager.getSubscription();
    if (!s) {
      const key = bytes((await api("/v1/push/key")).key);
      s = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }).catch(async () => {  // an old key: start over
        await (await reg.pushManager.getSubscription())?.unsubscribe();
        return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
      });
    }
    await api("/v1/push/subscribe", "POST", s.toJSON());  // again on every load: a server that lost it, or a renewed subscription, hears it
    return true;
  }

  async function enable() {
    if (Notification.permission !== "granted" && await Notification.requestPermission() !== "granted") return paint();
    localStorage.setItem("bh-notify", "1");
    paint();  // the page-only notifications work from here; push follows if the browser can
    await sync();
    pushed = await subscribe().catch((e) => (fail(e.status || 0, e.message, $("toast")), false));
    paint();
  }

  async function disable(out) {  // out: signing out, which also forgets the installed app's token
    const tk = token();  // read now: on sign-out view.js forgets it a moment later
    localStorage.removeItem("bh-notify");
    written = "";
    pushed = false;
    const sub = ready && await (await ready).pushManager?.getSubscription();
    if (sub) { await api("/v1/push/subscribe", "DELETE", { endpoint: sub.endpoint }, tk).catch(() => {}); await sub.unsubscribe().catch(() => {}); }
    if (out || !standalone) await kv("readwrite", (s) => { s.delete("token"); s.delete("text"); }).catch(() => {});
    paint();
  }

  function paint() {
    const n = $("notify"), blocked = canNotify && Notification.permission === "denied";
    n.hidden = !canNotify;
    n.textContent = blocked ? T.notify_blocked : on() ? T.notify_on : T.notify_off;
    n.disabled = blocked;
    n.ariaPressed = String(on());
    $("install").hidden = !offer;
    $("pwa-hint").textContent = ios && !standalone && !canNotify ? T.ios_hint : "";
    $("device").hidden = [n, $("install"), $("pwa-hint")].every((x) => x.hidden || !x.textContent);
  }

  // Posts that need the owner: to the owner, needs-decision, urgent. A page that is out of sight says so (unless push already does).
  const needs = (e, d) => e.from !== d.owner && (e.to === d.owner || (e.mentions || []).includes(d.owner) || e.status === "needs-decision" || e.urgent);
  async function tell(fresh) {
    const reg = await ready;
    const one = (e) => reg.showNotification(`${e.from} · #${e.channel}`, { body: e.text.slice(0, 140), tag: `${e.channel}/${e.n}`, icon: "/icons/icon-192.png", data: { channel: e.channel } });
    if (fresh.length <= 3) return Promise.all(fresh.map(one));
    return reg.showNotification("BeeHerd", { body: T.push_many.replace("{n}", fresh.length), tag: "beeherd-new", icon: "/icons/icon-192.png", data: { channel: fresh[0].channel } });
  }

  const open = (ch) => { if (data && data.channels.some((c) => c.name === ch) && filter !== ch) setFilter(ch); };

  // Reading it here counts as reading it for /v1/check, so a later push says "1 new post", not everything since the beginning.
  const ack = () => pushed && !document.hidden && api("/v1/inbox?limit=1").catch(() => {});

  // view.js calls this after every draw (the draw only happens when the hive changed), so no extra polling.
  window.onhive = (d) => {
    const fresh = d.flow.filter((e) => needs(e, d) && !(seen || new Set()).has(`${e.channel}/${e.n}`));
    const first = seen === null;
    seen = new Set([...(seen || []), ...fresh.map((e) => `${e.channel}/${e.n}`)]);
    if (first) { const ch = new URLSearchParams(location.search).get("channel"); if (ch) open(ch); }
    if (standalone && !on()) sync();
    if (on()) {
      sync();
      if (first) subscribe().then((v) => { pushed = v; ack(); }).catch(() => {});
      else ack();
      if (!first && !pushed && document.hidden && fresh.length) tell(fresh).catch(() => {});
    }
    paint();
  };

  if ("serviceWorker" in navigator) navigator.serviceWorker.addEventListener("message", (e) => e.data && e.data.channel && open(e.data.channel));
  document.addEventListener("visibilitychange", ack);
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); offer = e; paint(); });
  window.addEventListener("appinstalled", () => { offer = null; paint(); });
  $("install").addEventListener("click", async () => { const o = offer; offer = null; paint(); if (o) { o.prompt(); await o.userChoice; } });
  $("notify").addEventListener("click", () => (on() ? disable() : enable()));
  // The installed app has no tab to keep a session in: it opens signed in with the token it kept, until the owner signs out.
  if (standalone && !token()) kv("readonly", (s) => s.get("token")).then((tk) => { if (tk && !token()) { sessionStorage.setItem("bh", tk); refresh(); } }).catch(() => {});
  $("signout").addEventListener("click", () => disable(true), true);  // capture: runs before view.js forgets the token it needs to unsubscribe
})();
