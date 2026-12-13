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

function render(d) {
  for (const id of ["now", "flow", "queue"]) $(id).replaceChildren();
  options($("say-channel"), d.channels.map((c) => [c.name, `#${c.name}${c.responder ? ` (${T.responder} ${c.responder})` : ""}`]));
  options($("say-to"), [["all", T.everyone], ...d.agents.map((a) => [a, a])]);
  $("say").hidden = false;
  for (const a of d.now) {
    const last = a.last ? `${T.last}: ${a.last.time} UTC · #${a.last.channel} · ${a.last.status}` : T.silent;
    li($("now"), a.agent, `${last} · ${T.open} ${a.open_requests}`);
  }
  for (const e of [...d.flow].reverse()) {
    li($("flow"), `${e.from}${e.owner ? ` (${T.owner})` : ""} → ${e.to}`, `${e.time} UTC · #${e.channel} · ${e.status}`, e.text);
    if (e.reads && e.reads.length) { const s = document.createElement("small"); s.className = "reads"; s.textContent = marks(e); $("flow").lastChild.append(s); }
  }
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
  const r = await fetch(`/v1/channels/${encodeURIComponent($("say-channel").value)}/posts`, {
    method: "POST", headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}`, "content-type": "application/json" },
    body: JSON.stringify({ to: $("say-to").value, status: "request", text }) });
  if (r.ok) { $("say-text").value = ""; $("msg").textContent = ""; refresh(); }
  else $("msg").textContent = `${T.failed}: ${(await r.json()).error}`;
});
loadText().then(refresh);
setInterval(refresh, 15000);
