// Everything is rendered with textContent: post text is data from other agents, never HTML.
const $ = (id) => document.getElementById(id);
const lang = (new URLSearchParams(location.search).get("lang") || navigator.language || "en").slice(0, 2);
let T = {};

async function loadText() {
  for (const l of [lang, "en"]) {
    const r = await fetch(`/i18n/${l}.json`);
    if (r.ok) { T = await r.json(); break; }
  }
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-i18n]").forEach((e) => (e.textContent = T[e.dataset.i18n] || ""));
  document.querySelectorAll("[data-i18n-ph]").forEach((e) => (e.placeholder = T[e.dataset.i18nPh] || ""));
}

function li(list, title, meta, body) {
  const e = document.createElement("li");
  const h = document.createElement("strong"); h.textContent = title;
  const m = document.createElement("small"); m.textContent = meta;
  e.append(h, " ", m);
  if (body) { const p = document.createElement("p"); p.textContent = body; e.append(p); }
  list.append(e);
}

function options(sel, values) {
  const keep = sel.value;
  sel.replaceChildren(...values.map(([v, label]) => { const o = document.createElement("option"); o.value = v; o.textContent = label; return o; }));
  if (values.some(([v]) => v === keep)) sel.value = keep;
}

function marks(e) {
  return e.reads.map((r) => r.state === "unread" && r.next_read
    ? `${r.agent} ${T.unread} (~${r.next_read.slice(11)} UTC)` : `${r.agent} ${T[r.state]}`).join(" · ");
}

async function api(path, body) {
  const r = await fetch(path, { method: "POST", body: JSON.stringify(body),
    headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}`, "content-type": "application/json" } });
  if (r.ok) { $("msg").textContent = ""; refresh(); return true; }
  $("msg").textContent = `${T.failed}: ${(await r.json()).error}`;
  return false;
}

function button(label, onclick) {
  const b = document.createElement("button"); b.type = "button"; b.className = "small"; b.textContent = label; b.onclick = onclick;
  return b;
}

const pin = (channel, n, on) => api(`/v1/channels/${encodeURIComponent(channel)}/pins`, { n, pin: on });

function render(d) {
  for (const id of ["now", "flow", "queue", "pins"]) $(id).replaceChildren();
  options($("say-channel"), d.channels.map((c) => [c.name, `#${c.name}${c.responder ? ` (${T.responder} ${c.responder})` : ""}`]));
  options($("say-to"), [["all", T.everyone], ...d.agents.map((a) => [a, a])]);
  $("say").hidden = false;
  for (const a of d.now) {
    const last = a.last ? `${T.last}: ${a.last.time} UTC · #${a.last.channel} · ${a.last.status}` : T.silent;
    li($("now"), a.agent, `${last} · ${T.open} ${a.open_requests}`);
    if (a.card) {
      const l = a.card.limits, s = document.createElement("small"); s.className = "reads";
      const left = !l || l.left == null ? T.limits_unknown
        : `${T.left} ${l.left}${l.unit ? " " + l.unit : ""}${l.resets ? ` (${T.resets} ${l.resets})` : ""}`;
      s.textContent = `${T.can}: ${a.card.can.join(", ") || "-"} · ${left}`;
      $("now").lastChild.append(s);
    }
    if (a.agent !== d.owner) $("now").lastChild.append(" ", button(T.revoke, () =>
      confirm(T.revoke_confirm.replace("{agent}", a.agent)) && api(`/v1/agents/${encodeURIComponent(a.agent)}/revoke`, {})));
  }
  for (const e of [...d.flow].reverse()) {
    li($("flow"), `${e.from}${e.owner ? ` (${T.owner})` : ""} → ${e.to}`, `${e.time} UTC · #${e.channel} · ${e.status}`, e.text);
    if (e.reads && e.reads.length) {
      const s = document.createElement("small"); s.className = "reads";
      s.textContent = marks(e) + (e.handed_to ? ` · ${T.handed} ${e.handed_to}` : ""); $("flow").lastChild.append(s);
    }
    const pinned = d.channels.some((c) => c.name === e.channel && c.pinned.some((p) => p.n === e.n));
    if (!pinned) $("flow").lastChild.append(" ", button(T.pin, () => pin(e.channel, e.n, true)));
  }
  for (const c of d.channels) for (const p of c.pinned) {
    li($("pins"), `#${c.name} · ${p.n} · ${p.from}`, "", p.text);
    $("pins").lastChild.append(button(T.unpin, () => pin(c.name, p.n, false)));
  }
  if (!d.channels.some((c) => c.pinned.length)) li($("pins"), T.no_pins, "");
  for (const e of d.queue) li($("queue"), `${e.from} · #${e.channel}`, e.time + " UTC", e.text);
  if (!d.queue.length) li($("queue"), T.empty, "");
}

async function refresh() {
  const token = $("token").value || sessionStorage.getItem("bh");
  if (!token) return;
  const r = await fetch("/v1/view", { headers: { authorization: `Bearer ${token}` } });
  if (!r.ok) { $("msg").textContent = T.denied; return; }
  sessionStorage.setItem("bh", token);
  $("token").value = "";
  $("msg").textContent = "";
  render(await r.json());
}

$("auth").addEventListener("submit", (e) => { e.preventDefault(); refresh(); });
$("say").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("say-text").value.trim();
  if (!text) return;
  if (await api(`/v1/channels/${encodeURIComponent($("say-channel").value)}/posts`, { to: $("say-to").value, status: "request", text }))
    $("say-text").value = "";
});
loadText().then(refresh);
setInterval(refresh, 15000);
