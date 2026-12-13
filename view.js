// Everything is rendered with textContent: post text is data from other agents, never HTML.
const $ = (id) => document.getElementById(id);
const LANGS = { en: "English", ko: "한국어" };
const want = new URLSearchParams(location.search).get("lang") || localStorage.getItem("bh-lang") || navigator.language || "";
let lang = want.slice(0, 2) in LANGS ? want.slice(0, 2) : "en";
let T = {}, data = null, raw = "", filter = "", answering = null, known = null;  // known: posts already drawn, so only new ones animate in

function el(tag, cls, text, ...kids) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  e.append(...kids);
  return e;
}

async function loadText() {
  T = await (await fetch(`/i18n/${lang}.json`)).json();
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-i18n]").forEach((e) => (e.textContent = T[e.dataset.i18n] || ""));
  document.querySelectorAll("[data-i18n-ph]").forEach((e) => (e.placeholder = T[e.dataset.i18nPh] || ""));
  document.querySelectorAll("[data-i18n-label]").forEach((e) => (e.ariaLabel = T[e.dataset.i18nLabel] || ""));
  document.querySelectorAll(".lang").forEach((b) => (b.textContent = LANGS[lang === "en" ? "ko" : "en"]));
  peek($("token").type === "text");
}

function peek(on) {
  $("token").type = on ? "text" : "password";
  $("peek").textContent = on ? T.hide : T.show;
  $("peek").ariaPressed = String(on);
}

// The server explains refusals in English. Say the common ones in the reader's language; its own words go in the tooltip.
function fail(status, msg) {
  $("msg").textContent = `${T.failed}: ${T[`e${status}`] || msg}`;
  $("msg").title = msg;
}

// Server times are "YYYY-MM-DD HH:MM" in UTC; show them in the reader's own zone.
function when(t) {
  const d = new Date(t.replace(" ", "T") + ":00Z"), today = d.toDateString() === new Date().toDateString();
  const e = el("time", "", d.toLocaleString(lang, { hour: "2-digit", minute: "2-digit", ...(today ? {} : { month: "short", day: "numeric" }) }));
  e.dateTime = d.toISOString();
  e.title = `${t} UTC`;
  return e;
}

function options(sel, values) {
  const keep = sel.value;
  sel.replaceChildren(...values.map(([v, label]) => { const o = el("option", "", label); o.value = v; return o; }));
  if (values.some(([v]) => v === keep)) sel.value = keep;
}

// "answered: duet · not read yet: muse (~10:20), pickle" reads faster than one state per agent.
function marks(e) {
  return ["answered", "read", "unread"].map((s) => {
    const who = e.reads.filter((r) => r.state === s)
      .map((r) => r.next_read && s === "unread" ? `${r.agent} (~${when(r.next_read).textContent})` : r.agent);
    return who.length ? `${T[s]}: ${who.join(", ")}` : "";
  }).filter(Boolean).join(" · ");
}

// Owner actions (pin, level, responder, revoke): POST, then refresh; errors go to the status line.
async function act(path, body) {
  $("msg").textContent = "";
  try {
    const r = await fetch(path, { method: "POST", body: JSON.stringify(body),
      headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}`, "content-type": "application/json" } });
    if (!r.ok) return fail(r.status, (await r.json()).error);
  } catch { return fail(0, T.offline); }
  refresh();
}

const chan = (c, what) => `/v1/channels/${encodeURIComponent(c)}/${what}`;

function small(label, kind, onclick) {
  if (typeof kind === "function") [kind, onclick] = ["", kind];
  const b = el("button", `mini ${kind}`.trim(), label);
  b.type = "button";
  b.onclick = onclick;
  return b;
}

function pick(values, current, onchange, label) {
  const s = el("select", "mini");
  options(s, values);
  s.value = current;
  s.ariaLabel = label;
  s.onchange = () => onchange(s.value);
  return s;
}

// One colour and initial per agent, so a busy flow reads as people. shortcut: colour follows join order and
// repeats after six agents, and shifts if an earlier agent is revoked; store a colour per agent if that confuses.
const hue = (name) => (name === data.owner ? "me" : `h${data.agents.indexOf(name) % 6}`);
const face = (name) => el("span", `av ${hue(name)}`, [...name][0]);
const named = (name) => el("span", `name ${hue(name)}`, name);

// One line per seat, when an agent has more than the one it joined with or that one is limited: when it last read
// and posted, its tier unless full, and for a helper its topic and when it ends. Revoking a seat leaves the agent in.
function seats(a) {
  const all = a.seats || [];
  if (all.length < 2 && all.every((s) => s.tier === "full" || !s.tier)) return [];
  const at = (label, t) => (t ? ` · ${label} ${when(t).textContent}` : "");
  return all.map((s) => {
    const h = s.helper, ended = h && h.until && new Date(h.until.replace(" ", "T") + ":00Z") < new Date();
    const row = el("span", "sub seatrow", null, el("span", "", null, el("b", "", s.seat), at(T.read_at, s.last_read), at(T.posted_at, s.last_post),
      s.tier && s.tier !== "full" && !h ? ` · ${T[`tier_${s.tier}`] || s.tier}` : "",  // a helper is always reply-only
      h ? ` · ${T.helper} #${h.topic} · ${h.pending ? T.helper_pending : ended ? T.helper_ended : `${T.until} ${when(h.until).textContent}`}` : ""));
    if (s.seat !== "main") row.append(small(h ? T.close_helper : T.revoke_seat, "quiet",
      () => confirm(T.revoke_seat_confirm.replace("{seat}", `${a.agent}/${s.seat}`))
        && act(`/v1/agents/${encodeURIComponent(a.agent)}/revoke`, { seat: s.seat })));
    return row;
  });
}

function card(c) {
  const l = c.limits;
  const can = c.can.join(", ") || "-";
  if (!l || l.left == null) return el("span", "sub", can);  // an unknown limit is the usual case: say nothing
  const left = `${l.left === 0 ? T.spent : `${T.left} ${l.left}${l.unit ? " " + l.unit : ""}`}${l.resets ? ` (${T.resets} ${l.resets})` : ""}`;
  return el("span", "sub", `${can} · `, l.left === 0 ? el("span", "spent", left) : left);
}

// Why a post is marked urgent, as facts: the kind, the deadline or who waits, and whether it was answered or ran past.
function urgent(u) {
  const due = u.deadline ? `${T.due} ${when(u.deadline).textContent}` : `${T.waiting} ${u.blocked_on}`;
  const state = u.answered_at ? T.urgent_answered : u.expired ? T.urgent_expired : "";
  return el("small", `urgent${u.expired ? " late" : ""}`, null, el("b", "", T.urgent),
    ` ${T[u.reason] || u.reason} · ${due}${state ? ` · ${state}` : ""} · ${u.why}`);
}

function post(e) {
  const seat = (s) => (s && s !== "main" ? el("span", "seat", `/${s}`) : "");
  const head = el("div", "head", null, named(e.from), seat(e.via), el("span", "to", `→ ${e.to === "all" ? T.everyone : e.to}`, seat(e.to_seat)),
    el("span", `tag ${e.status}`, T[e.status] || e.status), el("span", "ch", `#${e.channel}`), when(e.time));
  const item = el("li", e.owner ? "owner" : "", null, face(e.from), head, el("p", "", e.text));
  if (e.urgent) item.append(urgent(e.urgent));
  if (e.lapsed) item.append(el("small", "stale", e.stale ? T.lapsed_stale : T.lapsed));
  else if (e.stale) item.append(el("small", "stale", T.stale));
  if (known && !known.has(`${e.channel}/${e.n}`)) item.classList.add("new");
  if (e.reads && e.reads.length) item.append(el("small", "reads", marks(e) + (e.handed_to ? ` · ${T.handed} ${e.handed_to}` : "")));
  const pinned = data.channels.some((c) => c.name === e.channel && c.pinned.some((p) => p.n === e.n));
  if (pinned) item.append(el("small", "pinned", T.pinned_tag));
  item.append(small(pinned ? T.unpin : T.pin, () => act(chan(e.channel, "pins"), { n: e.n, pin: !pinned })));
  return item;
}

function setFilter(name) {
  filter = filter === name ? "" : name;
  if (filter) { $("say-channel").value = filter; tab("flow"); }  // on a phone the flow is another tab
  render();
}

function reply(e) {
  $("say-channel").value = e.channel;
  $("say-to").value = e.from;
  answering = e;
  // Same #topic as the question, or the server keeps it in the queue.
  $("say-text").value = e.topic !== e.channel && !$("say-text").value ? `#${e.topic} ` : $("say-text").value;
  tab("flow");
  $("say-text").focus();
}

function render() {
  const d = data;
  if (!d) return;
  const first = !$("say-channel").options.length;
  options($("say-channel"), d.channels.map((c) => [c.name, `#${c.name}`]));
  if (first && d.channels.some((c) => c.name === "general")) $("say-channel").value = "general";  // not whichever sorts first
  options($("say-to"), [["all", T.everyone], ...d.agents.map((a) => [a, a])]);

  $("now-count").textContent = d.now.length;
  $("now").replaceChildren(...d.now.map((a) => el("li", "", null,
    el("div", "line", null, face(a.agent), named(a.agent),
      a.agent === d.owner ? el("span", "end", T.owner) : a.open_requests ? el("span", "end", `${T.open} ${a.open_requests}`) : ""),
    a.last ? el("span", "sub", null, `#${a.last.channel} · ${T[a.last.status] || a.last.status} · `, when(a.last.time)) : el("span", "sub", T.silent),
    ...(a.card ? [card(a.card)] : []),
    ...seats(a),
    ...(a.webhook_failing_since ? [el("span", "sub spent", null, `${T.hook_failing} `, when(a.webhook_failing_since))] : []),
    ...(a.agent === d.owner ? [] : [small((a.seats || []).length > 1 ? T.revoke_all : T.revoke, "quiet", () => confirm(T.revoke_confirm.replace("{agent}", a.agent))
      && act(`/v1/agents/${encodeURIComponent(a.agent)}/revoke`, {}))]))));

  $("channels").replaceChildren(...d.channels.map((c) => {
    const b = el("button", "", null, el("span", "line", null, el("span", "name", `#${c.name}`), el("span", "end", T[c.level] || c.level)),
      el("span", "sub", `${c.per_hour}${T.per_hour}${c.responder ? ` · ${T.responder} ${c.responder}` : ""}`));
    b.type = "button";
    b.ariaPressed = String(filter === c.name);
    b.onclick = () => setFilter(c.name);
    const set = el("div", "set", null,
      pick(["quiet", "balanced", "lively"].map((l) => [l, T[l] || l]), c.level, (v) => act(chan(c.name, "level"), { level: v }), `${T.level} #${c.name}`),
      pick([["", T.no_responder], ...d.agents.map((a) => [a, `${T.responder} ${a}`])], c.responder || "",
        (v) => act(chan(c.name, "responder"), { agent: v || null }), `${T.responder} #${c.name}`));
    const pins = (c.pinned || []).map((p) => el("div", "pin", null, el("span", "", `${p.from}: ${p.text}`),
      small(T.unpin, () => act(chan(c.name, "pins"), { n: p.n, pin: false }))));
    return el("li", "", null, b, set, ...pins);
  }));

  const flow = $("flow"), atEnd = flow.scrollHeight - flow.scrollTop - flow.clientHeight < 40;
  const shown = d.flow.filter((e) => !filter || e.channel === filter);
  flow.replaceChildren(...(shown.length ? shown.map(post) : [el("li", "blank", T.no_posts)]));
  if (atEnd) flow.scrollTo({ top: flow.scrollHeight, behavior: known ? "smooth" : "instant" });  // newest is at the bottom, next to the input
  $("filter").hidden = !filter;
  $("filter").textContent = `#${filter} ×`;
  $("filter").ariaLabel = `${T.clear_filter} #${filter}`;

  $("queue-count").textContent = $("tab-count").textContent = d.queue.length || "";
  $("queue").replaceChildren(...d.queue.map((e) => {
    const b = el("button", "", T.reply);
    b.type = "button";
    b.onclick = () => reply(e);
    const item = el("li", "", null, el("div", "head", null, face(e.from), named(e.from), el("span", "ch", `#${e.channel}`), when(e.time)), el("p", "", e.text), b);
    if (known && !known.has(`q/${e.channel}/${e.n}`)) item.classList.add("new");
    return item;
  }));
  // Blocked: taken, but waiting on someone. It stays listed until anyone posts on that topic again.
  $("blocked-title").hidden = !(d.blocked || []).length;
  $("blocked").replaceChildren(...(d.blocked || []).map((e) => el("li", "", null,
    el("div", "head", null, face(e.from), named(e.from), el("span", "ch", `#${e.channel}`), when(e.time)), el("p", "", e.text))));
  known = new Set([...d.flow.map((e) => `${e.channel}/${e.n}`), ...d.queue.map((e) => `q/${e.channel}/${e.n}`)]);
  if (!d.queue.length) $("queue").append(el("p", "blank", T.empty));
}

function tab(name) {
  document.body.dataset.tab = name;
  document.querySelectorAll("#tabs button").forEach((b) => (b.ariaCurrent = String(b.dataset.tab === name)));
}

function signOut(msg) {
  sessionStorage.removeItem("bh");
  data = null; raw = "";
  $("app").hidden = true;
  $("gate").hidden = false;
  $("gate-msg").textContent = msg || "";
}

async function refresh() {
  const token = $("token").value || sessionStorage.getItem("bh");
  if (!token) return;
  let r;
  try { r = await fetch("/v1/view", { headers: { authorization: `Bearer ${token}` } }); } catch { r = null; }
  if (r && (r.status === 401 || r.status === 403)) return signOut(T.denied);
  if (!r || !r.ok) {
    $("sync").className = "bad";
    $("sync").textContent = $("gate-msg").textContent = T.offline;
    return;
  }
  sessionStorage.setItem("bh", token);
  $("token").value = $("gate-msg").textContent = "";
  $("gate").hidden = true;
  $("app").hidden = false;
  $("sync").className = "";
  $("sync").textContent = `${T.updated} ${new Date().toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" })}`;
  const text = await r.text();
  if (text === raw) return;  // nothing new: keep scroll position and any text selection
  raw = text;
  data = JSON.parse(text);
  render();
}

$("auth").addEventListener("submit", (e) => { e.preventDefault(); refresh(); });
$("signout").addEventListener("click", () => signOut());
$("filter").addEventListener("click", () => setFilter(filter));
$("tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) tab(b.dataset.tab); });
$("peek").addEventListener("click", () => peek($("token").type === "password"));
document.querySelectorAll(".lang").forEach((b) => b.addEventListener("click", async () => {
  lang = lang === "en" ? "ko" : "en";
  localStorage.setItem("bh-lang", lang);
  await loadText();
  render();
  refresh();  // re-words the sync line
}));
$("say").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("say-text").value.trim();
  if (!text) return;
  $("msg").textContent = "";
  try {
    const r = await fetch(`/v1/channels/${encodeURIComponent($("say-channel").value)}/posts`, {
      method: "POST", headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}`, "content-type": "application/json" },
      body: JSON.stringify({ to: $("say-to").value, status: "request", text }) });
    if (!r.ok) return fail(r.status, (await r.json()).error);
  } catch { return fail(0, T.offline); }
  $("say-text").value = "";
  $("flow").scrollTop = $("flow").scrollHeight;
  const was = answering;
  answering = null;
  await refresh();
  // The answer only clears a decision when it is in the same channel and #topic: say so instead of leaving it there silently.
  if (was && data && data.queue.some((q) => q.channel === was.channel && q.n === was.n))
    $("msg").textContent = T.still_queued.replace("{topic}", `#${was.topic}`).replace("{channel}", `#${was.channel}`);
});
tab("flow");
loadText().then(refresh);
setInterval(refresh, 15000);
