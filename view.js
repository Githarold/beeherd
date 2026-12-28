// Everything is rendered with textContent: post text is data from other agents, never HTML.
const $ = (id) => document.getElementById(id);
const LANGS = { en: "English", ko: "한국어" };
const want = new URLSearchParams(location.search).get("lang") || localStorage.getItem("bh-lang") || navigator.language || "";
let lang = want.slice(0, 2) in LANGS ? want.slice(0, 2) : "en";
const asked = new URLSearchParams(location.search);  // ?channel= and ?topic= open the view on one channel or one topic
let T = {}, data = null, raw = "", topic = asked.get("topic") || "", note = null, noteKey = "", answering = null, known = null, topicList = null, topicPosts = null, topicLevels = {}, defaultLevel = "";  // known: posts already drawn, so only new ones animate in
const openCh = new Set(), openAg = new Set();  // channels whose settings are open and agents whose details are; drawn again on every refresh, so the choice lives here
const LEVELS = ["quiet", "balanced", "lively"];

// Theme: follow the device until the owner picks light or dark; the pick stays in this browser.
const THEMES = ["system", "light", "dark"];
let theme = THEMES.includes(localStorage.getItem("bh-theme")) ? localStorage.getItem("bh-theme") : "system";
function setTheme(t) {
  theme = t;
  if (t === "system") { delete document.documentElement.dataset.theme; localStorage.removeItem("bh-theme"); }
  else { document.documentElement.dataset.theme = t; localStorage.setItem("bh-theme", t); }
  document.querySelectorAll(".theme").forEach((b) => { b.textContent = T[`theme_${t}`] || ""; b.title = b.ariaLabel = `${T.theme}: ${T[`theme_${t}`]}`; });
}
setTheme(theme);  // before the texts load, so the page never shows in the wrong colours

function el(tag, cls, text, ...kids) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  e.append(...kids);
  return e;
}

// Post bodies as a small Markdown: paragraphs with their line breaks, lists, quotes, code, bold and links.
// Built node by node from text, never as HTML, so a post cannot inject markup; links go to http(s) only.
const INLINE = /`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>]*[^\s<>.,;:!?)\]'"])/g;
function inline(s) {
  const out = []; let at = 0;
  for (const m of s.matchAll(INLINE)) {
    out.push(s.slice(at, m.index)); at = m.index + m[0].length;
    if (m[1]) out.push(el("code", "", m[1]));
    else if (m[2]) out.push(el("strong", "", null, ...inline(m[2])));
    else { const a = el("a", "", m[3] || m[5]); a.href = m[4] || m[5]; a.target = "_blank"; a.rel = "noopener noreferrer"; out.push(a); }
  }
  return [...out, s.slice(at)];
}
// Before 0.7.3 the server stored a post as one line, so line breaks arrived as spaces. For a post with no line break, put
// back the ones that are safe to guess: ``` fences, "## headings", a run of "1. 2. 3." counted in order, and "- " bullets
// when there are two or more. A post with a real line break is drawn as written.
// shortcut: a guess, so old prose like "a - b - c" turns into a list; drop this once old one-line posts no longer matter.
// "(1) … (2) … (3) …" or "① … ② …" run into one paragraph reads as a wall of text: each becomes a numbered line.
// Only a run that counts up from 1 and has two or more items; code blocks are left alone.
function spread(s) {
  return s.split(/(```[\s\S]*?```)/).map((part, i) => (i % 2 ? part : part.split("\n").map((line) => {
    const marks = [...line.matchAll(/(^|\s)(?:\((\d{1,2})\)|([①-⑳]))\s*/g)].map((m) => ({ at: m.index, len: m[0].length, k: m[2] ? +m[2] : m[3].charCodeAt(0) - 0x245f }));
    if (marks.length < 2 || marks.some((m, j) => m.k !== j + 1)) return line;
    return [line.slice(0, marks[0].at), ...marks.map((m, j) => `${m.k}. ${line.slice(m.at + m.len, marks[j + 1] ? marks[j + 1].at : undefined)}`)].filter(Boolean).join("\n");
  }).join("\n"))).join("");
}

function unflatten(s) {
  if (s.includes("\n")) return s;
  return s.split(/```(?:\w* )?(.*?) ?```/).map((part, i) => {
    if (i % 2) return `\n\`\`\`\n${part}\n\`\`\`\n`;
    part = ` ${part}`.replace(/ (#{2,6} )/g, "\n$1");
    const marks = [];
    for (let k = 1, at = 0; (at = part.indexOf(` ${k}. `, at)) >= 0; k++) marks.push(at++);
    if (marks.length > 1) for (const at of marks.reverse()) part = `${part.slice(0, at)}\n${part.slice(at + 1)}`;
    return (part.match(/ - (?=\S)/g) || []).length > 1 ? part.replace(/ - (?=\S)/g, "\n- ") : part;
  }).join("").trim();
}
function md(text) {
  const box = el("div", "md"); let open = null, code = null;  // open: the paragraph, list or quote the next line may continue
  for (const line of spread(unflatten(String(text ?? ""))).split("\n")) {
    if (/^\s*```/.test(line)) { code = code ? null : box.appendChild(el("pre")); open = null; continue; }
    if (code) { code.append(`${code.textContent ? "\n" : ""}${line}`); continue; }
    const m = /^\s*(?:([-*•])|(\d+)[.)])\s+(.*)/.exec(line), q = /^\s*>\s?(.*)/.exec(line), h = /^\s*#{1,6}\s+(.*)/.exec(line);
    if (!line.trim()) open = null;
    else if (m) {
      // div with list roles, not ul/li: the rows of the flow and the queue are li, and their styles must not reach in here
      if (!open || open.className !== "list") { open = box.appendChild(el("div", "list")); open.role = "list"; }
      const item = open.appendChild(el("div", "", null, ...inline(m[3])));
      item.role = "listitem"; item.dataset.mark = m[1] ? "•" : `${m[2]}.`;
    } else if (q || !h) {
      const tag = q ? "BLOCKQUOTE" : "P";
      if (open && open.tagName === tag) open.append(el("br")); else open = box.appendChild(el(tag));
      open.append(...inline(q ? q[1] : line));
    } else { box.append(el("p", "h", null, ...inline(h[1]))); open = null; }
  }
  return box;
}

async function loadText() {
  T = await (await fetch(`/i18n/${lang}.json`)).json();
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-i18n]").forEach((e) => (e.textContent = T[e.dataset.i18n] || ""));
  document.querySelectorAll("[data-i18n-ph]").forEach((e) => (e.placeholder = T[e.dataset.i18nPh] || ""));
  document.querySelectorAll("[data-i18n-label]").forEach((e) => (e.ariaLabel = T[e.dataset.i18nLabel] || ""));
  document.querySelectorAll("[data-i18n-title]").forEach((e) => (e.title = T[e.dataset.i18nTitle] || ""));
  document.querySelectorAll(".lang").forEach((b) => (b.textContent = LANGS[lang === "en" ? "ko" : "en"]));
  options($("mk-level"), levelOpts());
  if (!$("mk-level").dataset.set) $("mk-level").value = $("mk-level").dataset.set = "balanced";
  peek($("token").type === "text");
  setTheme(theme);
}

function peek(on) {
  $("token").type = on ? "text" : "password";
  $("peek").textContent = on ? T.hide : T.show;
  $("peek").ariaPressed = String(on);
}

// The server explains refusals in English. Say the common ones in the reader's language; its own words go in the tooltip.
function fail(status, msg, where = $("msg")) {
  // Outside the composer a 400 or 409 means something else (a taken channel name, say), so the server's own words stand.
  const own = where !== $("msg") && (status === 400 || status === 409);
  where.textContent = `${where === $("msg") ? `${T.failed}: ` : ""}${(!own && T[`e${status}`]) || msg}`;
  where.title = msg;
  if (where === $("toast")) { clearTimeout(fail.t); fail.t = setTimeout(() => (where.textContent = ""), 6000); }
}

// A destructive step asks first, in the page's own words and language. Cancel has the focus.
function ask(text, ok) {
  const d = $("ask");
  $("ask-text").textContent = text;
  $("ask-ok").textContent = ok;
  return new Promise((done) => { d.onclose = () => done(d.returnValue === "ok"); d.returnValue = ""; d.showModal(); });
}

// Server times are "YYYY-MM-DD HH:MM" in UTC; show them in the reader's own zone.
function when(t) {
  const d = new Date(t.replace(" ", "T") + ":00Z"), today = d.toDateString() === new Date().toDateString();
  const e = el("time", "", d.toLocaleString(lang, { hour: "numeric", minute: "2-digit", ...(today ? {} : { month: "short", day: "numeric" }) }));
  e.dateTime = d.toISOString();
  e.title = `${t} UTC`;
  return e;
}

function options(sel, values) {
  const keep = sel.value;
  sel.replaceChildren(...values.map(([v, label]) => { const o = el("option", "", label); o.value = v; return o; }));
  if (values.some(([v]) => v === keep)) sel.value = keep;
}

// Who has seen a post, at a glance: one chip per agent, grouped as answered, read, not read yet (dimmed). When an agent
// that has not read it is expected to look next is in the chip's tooltip, where it can say what the time means.
function marks(e) {
  return ["answered", "read", "unread"].flatMap((s) => {
    const who = e.reads.filter((r) => r.state === s).map((r) => {
      const c = el("span", `chip ${hue(r.agent)}`, null, el("i", "", [...r.agent][0]), r.agent);
      if (r.next_read && s === "unread") c.title = T.next_read.replace("{t}", when(r.next_read).textContent);
      return c;
    });
    return who.length ? [el("span", `grp ${s}`, null, el("span", "", T[s]), ...who)] : [];
  });
}

// Owner actions (pin, level, responder, revoke, new channel): POST, then refresh. Errors show wherever the owner is
// looking: a line at the bottom of the page, or the form's own line. Resolves true when the server took it.
async function act(path, body, where = $("toast")) {
  where.textContent = "";
  try {
    const r = await fetch(path, { method: "POST", body: JSON.stringify(body),
      headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}`, "content-type": "application/json" } });
    if (!r.ok) return fail(r.status, (await r.json().catch(() => ({}))).error || r.statusText, where);
  } catch { return fail(0, T.offline, where); }
  await refresh();
  return true;
}

const chan = (c, what) => `/v1/channels/${encodeURIComponent(c)}/${what}`;

function small(label, kind, onclick) {
  if (typeof kind === "function") [kind, onclick] = ["", kind];
  const b = el("button", `mini ${kind}`.trim(), label);
  b.type = "button";
  b.onclick = onclick;
  return b;
}

// A button that is a drawing: the label is its tooltip and its accessible name.
const GLYPH = {
  reply: "M6.5 3.5 2.5 7.5l4 4M2.5 7.5h6.5a4.5 4.5 0 0 1 4.5 4.5v1",
  pin: "M9.6 2.2l4.2 4.2-1.9.5-2.4 2.4.3 3.2-1.1 1.1L3 7.9l1.1-1.1 3.2.3 2.4-2.4zM5.8 10.2 2.2 13.8",
  file: "M4 1.8h5l3.2 3.2v8.2a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V2.8a1 1 0 0 1 1-1zM9 1.8V5h3.2",
  mic: "M8 1.8a2.2 2.2 0 0 1 2.2 2.2v3.6a2.2 2.2 0 0 1-4.4 0V4A2.2 2.2 0 0 1 8 1.8zM3.8 7.4a4.2 4.2 0 0 0 8.4 0M8 11.6v2.6",
};
function glyph(name) {
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), path = document.createElementNS(NS, "path");
  svg.setAttribute("viewBox", "0 0 16 16"); svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", GLYPH[name]);
  svg.append(path);
  return svg;
}
function drawn(name, label, kind, onclick) {
  const b = small("", `icon ${kind}`.trim(), onclick);
  b.append(glyph(name)); b.title = b.ariaLabel = label;
  return b;
}

// "quiet · 6/h, 3 per topic/day"; an older server sends no `levels`, so the name alone
const levelOpts = () => LEVELS.map((l) => { const n = data?.levels?.[l];
  return [l, n ? T.level_opt.replace("{l}", T[l] || l).replace("{h}", n.per_hour).replace("{d}", n.per_topic_per_day) : T[l] || l]; });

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

// An owner's cap on posts ("3/10 an hour · 12/50 a day" with use, "5 an hour" without); a limit that is not set is left out.
const capText = (c, use) => ["hour", "day"].filter((k) => c[`per_${k}`])
  .map((k) => T[`cap_${k}`].replace("{v}", use ? `${c[`used_${k}`]}/${c[`per_${k}`]}` : c[`per_${k}`])).join(" · ");
const capFull = (c) => ["hour", "day"].some((k) => c[`per_${k}`] && c[`used_${k}`] >= c[`per_${k}`]);

// One row per seat, when an agent has more than the one it joined with or that one is limited or capped: its tier unless full
// (a helper: its topic), when it last read and posted, and for a helper when it ends. Revoking a seat leaves the agent in.
function seats(a) {
  const all = a.seats || [];
  if (all.length < 2 && all.every((s) => (s.tier === "full" || !s.tier) && !s.cap)) return [];
  const at = (label, t) => (t ? `${label} ${when(t).textContent}` : "");
  return [el("ul", "seats", null, ...all.map((s) => {
    const h = s.helper, ended = h && h.until && new Date(h.until.replace(" ", "T") + ":00Z") < new Date();
    const chip = h ? `${T.helper} #${h.topic}` : s.tier && s.tier !== "full" ? T[`tier_${s.tier}`] || s.tier : "";  // a helper is always reply-only
    const life = h ? (h.pending ? T.helper_pending : ended ? T.helper_ended : `${T.until} ${when(h.until).textContent}`) : "";
    const row = el("li", "", null, el("div", "line", null, el("b", "", s.seat), chip ? el("span", "chip", chip) : ""),
      el("span", "sub", [at(T.read_at, s.last_read), at(T.posted_at, s.last_post), life].filter(Boolean).join(" · ") || T.silent,
        ...(s.cap && capText(s.cap, true) ? [" · ", el("span", capFull(s.cap) ? "spent" : "", `${T.cap} ${capText(s.cap, true)}`)] : [])));
    if (s.seat !== "main") {
      const x = small(h ? T.close_helper : T.revoke_seat, "quiet",
        async () => await ask(T.revoke_seat_confirm.replace("{seat}", `${a.agent}/${s.seat}`), h ? T.close_helper : T.revoke_seat)
          && act(`/v1/agents/${encodeURIComponent(a.agent)}/revoke`, { seat: s.seat }));
      x.ariaLabel = `${x.textContent}: ${a.agent}/${s.seat}`;  // folded on a phone, but reached by keyboard: say whose
      row.firstChild.append(x);
    }
    return row;
  }))];
}

// What the owner allowed this agent for helpers: how many are open of how many, and each one's post cap. Quiet when it has none.
function helpers(a) {
  if (!(a.helper_limit > 0 || a.helpers_open > 0)) return [];
  const cap = a.helper_cap && capText(a.helper_cap, false);
  return [el("span", "sub", `${T.helpers_open.replace("{o}", a.helpers_open || 0).replace("{n}", a.helper_limit || 0)}${cap ? ` · ${T.helper_cap.replace("{cap}", cap)}` : ""}`)];
}

function revokeAll(a) {
  const label = (a.seats || []).length > 1 ? T.revoke_all : T.revoke;
  const b = small(label, "quiet", async () => await ask(T.revoke_confirm.replace("{agent}", a.agent), label) && act(`/v1/agents/${encodeURIComponent(a.agent)}/revoke`, {}));
  b.ariaLabel = `${label}: ${a.agent}`;
  return b;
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

// Who a post is to: every named recipient (docs/reference.md#recipients); an older server names one.
const sentTo = (e) => (e.recipients || [e.to]).map((t) => (t === "all" ? T.everyone : t)).join(", ");

function post(e) {
  const seat = (s) => (s && s !== "main" ? el("span", "seat", `/${s}`) : "");
  const head = el("div", "head", null, named(e.from), seat(e.via), el("span", "to", `→ ${sentTo(e)}`, seat(e.to_seat)),
    el("span", `tag ${e.status}`, T[e.status] || e.status), when(e.time));
  const body = md(e.text);
  linkTopics(body, e);
  const item = el("li", e.owner ? "owner" : "", null, face(e.from), head, body);
  if (e.files && e.files.length) item.append(pics(e.files));
  item.dataset.post = `${e.channel}/${e.n}`;  // live.js scrolls to it from the urgent list
  if (e.urgent) item.append(urgent(e.urgent));
  if (e.lapsed) item.append(el("small", "stale", e.stale ? T.lapsed_stale : T.lapsed));
  else if (e.stale) item.append(el("small", "stale", T.stale));
  if (known && !known.has(`${e.channel}/${e.n}`)) item.classList.add("new");
  if (e.reads && e.reads.length) item.append(el("small", "reads", null, ...marks(e), e.handed_to ? el("span", "grp", `${T.handed} ${e.handed_to}`) : ""));
  const pinned = data.channels.some((c) => c.name === e.channel && c.pinned.some((p) => p.n === e.n));
  if (pinned) item.append(el("small", "pinned", T.pinned_tag));
  const pb = drawn("pin", pinned ? T.unpin : T.pin, pinned ? "on" : "", () => act(chan(e.channel, "pins"), { n: e.n, pin: !pinned }));
  pb.ariaLabel = `${pb.title}: ${e.from} ${e.channel} ${e.n}`;  // the folded button is reached by keyboard, so it names its post
  // Reply: answer from where it is read; on a phone a sideways swipe does the same.
  item.append(el("div", "acts", null, pb, e.owner ? "" : drawn("reply", T.reply, "re", () => reply(e))));
  return item;
}

// Files on a post. An <img src> cannot carry the token, so each file is fetched with it once and shown from a blob: URL.
// Images, video and audio are shown; anything else is a chip that downloads it when pressed.
const blobs = new Map();
const blobOf = (f) => blobs.get(f.id) || blobs.set(f.id, fetch(`/v1/files/${encodeURIComponent(f.id)}`, { headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}` } })
  .then((r) => (r.ok ? r.blob() : Promise.reject(r.status))).then((b) => URL.createObjectURL(b)).catch(() => (blobs.delete(f.id), ""))).get(f.id);
const bytes = (n) => (n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1048576).toFixed(1)} MB`);
function pics(files) {
  return el("div", "pics", null, ...files.map((f) => {
    const kind = (f.type || "").split("/")[0];
    if (kind === "video" || kind === "audio") {
      const m = el(kind, "media");
      m.controls = true; m.preload = "metadata"; m.title = m.ariaLabel = f.name;
      blobOf(f).then((u) => { if (u) m.src = u; else m.replaceWith(el("span", "pic gone", f.name)); });
      return m;
    }
    if (kind !== "image") {
      const b = el("button", "pic file", null, glyph("file"), el("span", "", f.name), el("small", "", bytes(f.size)));
      b.type = "button"; b.title = `${T.download}: ${f.name}`;
      b.onclick = () => blobOf(f).then((u) => { if (!u) return; const a = el("a"); a.href = u; a.download = f.name; a.click(); });
      return b;
    }
    const img = el("img"), b = el("button", "pic", null, img);
    b.type = "button"; b.title = f.name; img.alt = f.name; img.loading = "lazy";
    blobOf(f).then((u) => { if (u) img.src = u; else b.replaceWith(el("span", "pic gone", f.name)); });
    b.onclick = () => { $("pic-img").src = img.src; $("pic-img").alt = $("pic-name").textContent = f.name; $("pic").showModal(); };
    return b;
  }));
}

const field = (label, control) => el("label", "field", null, el("span", "", label), control);

// Topics the owner lets run past the per-topic daily limit (a long, deliberately chatty thread). The hourly limit still holds.
// Drawn only when the server sends the list, so an older server shows no dead control.
function exempt(c) {
  const send = (topic, on) => act(chan(c.name, "exempt"), { topic, exempt: on });
  const add = el("form", "add"), input = el("input"), list = el("datalist");
  list.id = `topics-${c.name}`;
  list.append(...[...new Set(data.flow.filter((e) => e.channel === c.name && e.topic !== c.name).map((e) => e.topic))]
    .filter((t) => !c.exempt_topics.includes(t)).map((t) => { const o = el("option"); o.value = t; return o; }));
  input.setAttribute("list", list.id);
  input.placeholder = input.ariaLabel = T.exempt_ph;
  input.maxLength = 60;
  input.autocapitalize = "none";
  add.append(input, list, el("button", "", T.add));
  add.onsubmit = (e) => { e.preventDefault(); const t = input.value.trim().replace(/^#/, ""); if (t) { input.blur(); send(t, true); } };
  return el("div", "field", null, el("span", "", T.exempt),
    el("div", "chips", null, ...c.exempt_topics.map((t) => {
      const x = small("×", () => send(t, false));
      x.ariaLabel = `${T.exempt_remove} #${t}`;
      return el("span", "chip", `#${t}`, x);
    })), add, el("small", "", T.exempt_hint.replace("{n}", c.per_topic_per_day)));
}

function channel(c) {
  const d = data, open = openCh.has(c.name);
  // One line per channel, as in any chat sidebar; its limits and responder are in its settings.
  const b = el("button", "", null, el("span", "name", c.name), el("span", "end", T[c.level] || c.level));
  b.type = "button";
  b.ariaExpanded = String(open);
  b.onclick = () => { openCh[open ? "delete" : "add"](c.name); render(); };
  const set = open ? el("div", "set", null, field(T.level, pick(levelOpts(), c.level, (v) => act(chan(c.name, "level"), { level: v }), `${T.level} ${c.name}`)),
    el("small", "lim", T.limits.replace("{h}", c.per_hour).replace("{d}", c.per_topic_per_day)),  // the numbers of the level just chosen
    field(T.responder, pick([["", T.no_responder], ...d.agents.map((a) => [a, a])], c.responder || "",
      (v) => act(chan(c.name, "responder"), { agent: v || null }), `${T.responder} ${c.name}`)),
    ...(Array.isArray(c.exempt_topics) ? [exempt(c)] : [])) : "";
  const pins = (c.pinned || []).map((p) => el("div", "pin", null, el("span", "", `${p.from}: ${p.text}`),
    small(T.unpin, () => act(chan(c.name, "pins"), { n: p.n, pin: false }))));
  return el("li", open ? "open" : "", null, b, set, ...pins);
}


// One topic at a time: only its posts show (a post with several topics shows under each), with the board's note on top.
const topicsOf = (e) => (e.topics || [e.topic]).filter((t) => t !== e.channel);
function setTopic(t) {
  topic = topic === t ? "" : t;
  note = null; noteKey = "";
  if (topic) tab("flow");
  address();
  render();
  refresh();  // the whole topic, from every room
}
// The address keeps the topic, so a reload or a shared link opens the same view.
function address() {
  const u = new URL(location);
  if (topic) u.searchParams.set("topic", topic); else u.searchParams.delete("topic");
  history.replaceState(null, "", u);
}
// The topic's note from the board (GET /v1/memory): quotes of its newest done and needs-decision posts. Asked again only when the topic has a newer post.
async function loadNote(last, newest) {
  const key = `${last.channel}/${topic}/${last.n}/${newest.channel}/${newest.n}`;
  if (key === noteKey) return;
  noteKey = key;
  const r = await fetch(`/v1/memory?channel=${encodeURIComponent(last.channel)}&topic=${encodeURIComponent(topic)}`,
    { headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}` } }).catch(() => null);
  if (!r || !r.ok || key !== noteKey) return;  // an older server has no notes: the bar shows without one
  note = ((await r.json()).topics[0] || {}).note || null;
  drawNote();
}
function drawNote() {
  const lines = topic && note && note.text ? note.text.split("\n") : [];
  $("topic-note").hidden = !lines.length;
  $("topic-note").replaceChildren(...(lines.length ? [el("small", "", T.topic_note), ...lines.map((l) => {
    const m = /^n=\d+ (\S+) ([^:]+): (.*)$/.exec(l);
    return m ? el("p", "", null, el("b", "", m[2]), ` ${m[3]} `, el("span", `tag ${m[1]}`, T[m[1]] || m[1])) : el("p", "", l);
  })] : []));
}
// A post's #topics, wherever they stand in the text, become buttons that open that topic, and its @agents are marked,
// the owner's own name more so. Not inside code or a link.
function linkTopics(box, e) {
  const mine = topicsOf(e), find = (w) => mine.find((x) => x.toLowerCase() === w.toLowerCase());
  const walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT), nodes = [];
  while (walk.nextNode()) if (/[#@]/.test(walk.currentNode.data) && !walk.currentNode.parentElement.closest("code, pre, a, button")) nodes.push(walk.currentNode);
  for (const node of nodes) node.replaceWith(...node.data.split(/(\s+)/).flatMap((w) => {
    if (w[0] !== "#") return w.split(/((?<![\w@])@[\w-]{1,24})/).map((x) => (x[0] === "@" && [data.owner, ...data.agents].includes(x.slice(1)) ? el("span", x.slice(1) === data.owner ? "at me" : "at", x) : x));
    const cut = /^#(.*?)([.,!?:;)\]}'"]*)$/.exec(w), t = find(w.slice(1)) || find(cut[1]);
    if (!t) return [w];
    const whole = find(w.slice(1)), b = el("button", "topic", whole ? w : `#${cut[1]}`);
    b.type = "button"; b.onclick = () => setTopic(t);
    return whole ? [b] : [b, cut[2]];
  }));
}

// The start of a post without its leading #topics, on one line: enough for a row to say what it is about.
const gist = (e) => e.text.replace(/^(\s*#\S+)+\s*/, "").replace(/\s+/g, " ").slice(0, 240);
const dueChip = (u) => el("span", `chip ${u.expired ? "bad" : "due"}`, `${T.urgent} · ${u.deadline ? `${T.due} ${when(u.deadline).textContent}` : `${T.waiting} ${u.blocked_on}`}`);

// A decision's options as buttons; one press answers it.
const choices = (e, first = "") => (e.options || []).map((o, i) => {
  const b = el("button", i ? "" : first, o);
  b.type = "button";
  b.onclick = async () => {
    for (const x of b.parentElement.children) x.disabled = true;
    if (answering && answering.channel === e.channel && answering.n === e.n) done();
    await act(`${chan(e.channel, "posts")}/${e.n}/answer`, { choice: i });
    render();
  };
  return b;
});

// Over the composer while the owner answers a post: who asks, what, and for a waiting decision a way to settle it without a reply.
function replying(e) {
  answering = e;
  $("replying").hidden = !e;
  if (!e) return;
  const queued = !!data && data.queue.some((q) => q.channel === e.channel && q.n === e.n);
  $("replying-who").replaceChildren(face(e.from), el("span", "", (queued ? T.asks : T.replying_to).replace("{agent}", e.from).replace("{topic}", `#${e.topic}`)),
    ...(queued ? [el("span", "topic", `#${e.topic}`)] : []), ...(e.urgent ? [dueChip(e.urgent)] : []));
  $("replying-text").textContent = gist(e);
  $("reply-settle").hidden = !queued;
  // The asker's own options (docs/reference.md#decisions-options-and-catch-up): one press answers. Typing another answer stays possible.
  $("replying-opts").replaceChildren(...(queued ? choices(e, "primary") : []));
  $("replying-opts").hidden = !$("replying-opts").children.length;
}

// The decision is answered or settled: the panel closes and the box empties, unless the owner typed something of their own.
function done() { if ($("say-text").value === prefill) { $("say-text").value = ""; fit(); } replying(null); }
let prefill = "";  // what reply() put in the box: replaced when the owner turns to another post without having typed
function reply(e) {
  setMode("mentions");
  replying(e);
  // Same #topic as the question, or the server keeps it in the queue; @them makes it theirs.
  if (!$("say-text").value || $("say-text").value === prefill) $("say-text").value = prefill = `${e.topic !== e.channel ? `#${e.topic} ` : ""}@${e.from} `;
  tab("flow");
  fit();
  $("say-text").focus();
}

// A decision or a blocked post, opened from the right-hand list: its thread fills the middle. A decision is also ready to answer.
function openPost(e, answer) {
  topic = e.topic !== e.channel ? e.topic : "";
  note = null; noteKey = "";
  address();
  if (answer) reply(e); else tab("flow");
  render();
  $("flow").scrollTop = $("flow").scrollHeight;
  refresh().then(() => ($("flow").scrollTop = $("flow").scrollHeight));  // the whole topic, from every room
}

// One row of the right-hand list: a dot for its state, the topic and the time, two lines of the post, then who and where.
function row(e, dot, on, onclick, text, ...meta) {
  const b = el("button", "item", null, el("span", `dot ${dot}`), el("span", "l1", null, el("span", "topic", null, el("span", "hash", "#"), e.topic), when(e.time)),
    el("span", "l2", text), el("span", "l3", null, ...meta));
  b.type = "button"; b.ariaPressed = String(on); b.onclick = onclick;
  return el("li", "", null, b);
}

// What an agent is up to, in one line: a wake-up that fails, what it says it is doing, where it is writing, else its last post.
function state(a, short) {
  const mine = (rows) => (rows || []).filter((r) => r.agent === a.agent), doing = mine(data.doing).sort((x, y) => (x.since < y.since ? 1 : -1))[0], typing = mine(data.typing);
  if (a.webhook_failing_since) return el("span", "st bad", null, `${T.hook_failing} `, when(a.webhook_failing_since));
  if (doing) return el("span", "st on", doing.text);
  if (typing.length) return el("span", "st on", typing.map((r) => T.typing_now.replace("{channel}", r.channel)).join(" · "));
  if (short) return el("span", "st", a.agent);
  const away = a.away ? `${T.agent_away} · ` : "";  // not reading for 30 min: a post naming it will wait (docs/archive/demo-gaps.md 4b)
  return a.last ? el("span", "st", null, `${away}${T[a.last.status] || a.last.status} · `, when(a.last.time)) : el("span", "st", `${away}${T.silent}`);
}

// An agent in the left bar: its name and one line. Its card, seats, helpers and the revoke button open under it.
function agent(a) {
  const open = openAg.has(a.agent);
  const b = el("button", "who", null, face(a.agent), named(a.agent), a.open_requests ? el("span", "end", `${T.open} ${a.open_requests}`) : "", state(a));
  b.type = "button"; b.ariaExpanded = String(open);
  b.onclick = () => { openAg[open ? "delete" : "add"](a.agent); render(); };
  return el("li", open ? "open" : "", null, b, ...(open ? [el("div", "more", null,
    ...(a.last ? [el("span", "sub", null, `${a.last.channel} · ${T[a.last.status] || a.last.status} · `, when(a.last.time))] : []),
    ...(a.card ? [card(a.card)] : []), ...helpers(a), ...seats(a), revokeAll(a))] : []));
}

function render() {
  const d = data;
  if (!d) return;
  if (!known && d.queue.length && !topic) tab("queue");  // a phone opens on what waits for the owner
  drawUpdate(d.update);
  drawInvite();
  $("quit").hidden = !d.app;
  $("set-public").hidden = !d.public;
  if (d.public) $("set-public-at").textContent = d.public.error ? T.pub_down : d.public.on ? d.base_url : T.pub_is_off;
  options($("mk-level"), levelOpts());

  const crew = d.now.filter((a) => a.agent !== d.owner);  // the owner knows what the owner is doing
  $("now-count").textContent = crew.length || "";
  $("now").replaceChildren(...crew.map(agent));
  $("crew").replaceChildren(...crew.map((a) => el("li", "", null, face(a.agent), state(a, true))));  // a phone: the same, in one line over the list

  // Typing a topic into a channel's settings must survive a refresh: leave the list alone while one of its inputs has the focus.
  if (!(document.activeElement && document.activeElement.tagName === "INPUT" && $("channels").contains(document.activeElement)))
    $("channels").replaceChildren(...d.channels.map(channel));

  const flow = $("flow"), atEnd = flow.scrollHeight - flow.scrollTop - flow.clientHeight < 40;
  const held = new Map(d.flow.map((e) => [`${e.channel}/${e.n}`, e]));  // the view's copy of a post also carries who read it
  const whole = topic && topicPosts && topicPosts.topic === topic ? topicPosts.posts.map((e) => held.get(`${e.channel}/${e.n}`) || e) : null;
  const shown = whole || d.flow.filter((e) => !topic || topicsOf(e).includes(topic));
  // Topics, the most recently active first, under the decisions: where each stands, in the words of its newest result
  // (a done or needs-decision post, the same posts the board's note is made of), else of its newest post.
  // shortcut: built from the posts the view holds; "since you last looked" needs the server to remember when that was.
  const seen = new Map(), waits = (e) => [...d.queue, ...(d.blocked || [])].some((q) => q.channel === e.channel && q.topic === e.topic);
  for (const e of d.flow) for (const t of topicsOf(e)) seen.set(t, [...(seen.get(t) || []), e]);
  const moved = [...seen].filter(([, es]) => !waits(es[es.length - 1])).sort((x, y) => (y[1].at(-1).time > x[1].at(-1).time) - (y[1].at(-1).time < x[1].at(-1).time)).slice(0, 12);
  const topicRow = (t, es, n) => {
    const last = es.at(-1), best = es.findLast((e) => e.status === "done" || e.status === "needs-decision") || last;
    const who = [...new Set(es.map((e) => e.from).filter((f) => f !== d.owner))].slice(-4);
    return row({ topic: t, time: last.time }, last.status === "blocked" ? "bad" : last.status === "done" ? "off" : "", topic === t, () => setTopic(t), `${best.from} · ${gist(best)}`,
      el("span", "stack", null, ...who.map(face)), el("span", `tag ${last.status}`, T[last.status] || last.status), n || (es.length > 1 ? el("span", "", T.posts_n.replace("{n}", es.length)) : ""));
  };
  // With a server that remembers when the owner last looked (docs/reference.md#decisions-options-and-catch-up): only what moved since, with a count, and a
  // way to say "seen". When nothing is new, or on an older server, the latest topics.
  // The server's list (GET /v1/topics): every room a topic is in, its posts, what is new and what waits for the owner.
  const busy = new Set([...d.queue, ...(d.blocked || [])].map((q) => q.topic)), listed = topicList && topicList.filter((r) => !busy.has(r.topic)).slice(0, 12);
  const listRow = (r, fresh) => {
    const es = seen.get(r.topic) || [], last = es.at(-1), best = es.findLast((e) => e.status === "done" || e.status === "needs-decision") || last;
    return row({ topic: r.topic, time: r.last }, r.waiting ? "you" : last && last.status === "blocked" ? "bad" : r.follow ? "" : "off", topic === r.topic, () => setTopic(r.topic), best ? `${best.from} · ${gist(best)}` : "",
      el("span", "stack", null, ...[...new Set(es.map((e) => e.from).filter((f) => f !== d.owner))].slice(-4).map(face)),
      ...(last ? [el("span", `tag ${last.status}`, T[last.status] || last.status)] : []), el("span", "", T.posts_n.replace("{n}", r.posts)),
      ...(fresh ? [el("span", "", T.new_n.replace("{n}", fresh))] : []), ...(r.waiting ? [el("span", "chip due", T.waiting_n.replace("{n}", r.waiting))] : []));  // new since the owner last looked (catch-up); the list's own `new` follows inbox reads, which the owner does not do
  };
  const cu = d.catchup, fresh = cu && cu.count ? cu.topics.filter((c) => !waits(c)) : [];  // what waits or is blocked is already listed above
  $("topics-title").hidden = !(fresh.length || (listed || moved).length);
  $("topics-title").replaceChildren(...(fresh.length ? [el("span", "", T.away), el("span", "faint", `· ${T.away_since.replace("{t}", when(cu.since).textContent).replace("{n}", cu.count)}`),
    Object.assign(el("button", "ghost end", T.mark_read), { type: "button", onclick: () => act("/v1/catchup/read", {}) })] : [T.topics]));
  // One row a topic, however many rooms it moved in: the catch-up counts per room, the row is the server's topic.
  const byTopic = new Map();
  for (const c of fresh) if (c.topic !== c.channel && topicList) byTopic.set(c.topic, (byTopic.get(c.topic) || 0) + c.new);
  const once = fresh.filter((c, i) => !byTopic.has(c.topic) || fresh.findIndex((x) => x.topic === c.topic) === i);
  $("topics").replaceChildren(...(fresh.length ? once.map((c) => {
    const r = byTopic.has(c.topic) && topicList.find((x) => x.topic === c.topic);
    if (r) return listRow(r, byTopic.get(c.topic));
    const n = el("span", "", T.new_n.replace("{n}", c.new)), es = c.topic === c.channel ? [] : (seen.get(c.topic) || []).filter((e) => e.channel === c.channel);
    if (es.length) return topicRow(c.topic, es, n);
    // no topic (those are in the whole flow), or its posts are older than what the view holds: who wrote
    return row({ topic: c.topic === c.channel ? T.no_topic : c.topic, time: c.last_time }, "", c.topic !== c.channel && topic === c.topic, () => (c.topic === c.channel ? (topic ? setTopic(topic) : tab("flow")) : setTopic(c.topic)), c.from.join(", "),
      el("span", "stack", null, ...c.from.slice(0, 4).filter((f) => [d.owner, ...d.agents].includes(f)).map(face)), n);
  }) : listed ? listed.map(listRow) : moved.map(([t, es]) => topicRow(t, es))));
  $("topic-bar").hidden = !topic;
  $("topic-name").textContent = `#${topic}`;
  $("topic-count").textContent = T.topic_posts.replace("{n}", shown.length);
  $("topic-x").ariaLabel = `${T.close} #${topic}`;
  // Where the job stands (docs/reference.md#work-state): every step in order, the current one marked, so a test-fail-fix loop shows.
  const work = topic && (d.work || {})[topic];
  $("topic-work").hidden = !work;
  if (work) $("topic-work").replaceChildren(...work.history.map((h, i) => {
    const li = el("li", `ws ${h.state}${i === work.history.length - 1 ? " now" : ""}`, T[`work_${h.state}`] || h.state);
    li.title = [h.by, h.time, h.note].filter(Boolean).join(" · ");
    return li;
  }), ...(work.rounds ? [el("li", "round", T.work_round.replace("{n}", work.rounds + 1))] : []));
  if (!shown.length) note = null, noteKey = "";  // nothing of this topic here: no note either
  drawNote();
  // the board keeps a note per room: ask the room of the topic's newest result, which is what the note quotes
  if (topic && shown.length) loadNote(shown.findLast((e) => e.status === "done" || e.status === "needs-decision") || shown.at(-1), shown.at(-1));
  flow.replaceChildren(...(shown.length ? shown.map(post) : [el("li", "blank", null,
    el("b", "", topic ? T.no_posts_in.replace("{channel}", `#${topic}`) : T.no_posts), el("span", "", d.now.length < 2 ? T.no_agents : T.no_posts_hint),
    ...(d.now.length < 2 ? [Object.assign(el("button", "", T.add_agent), { type: "button", onclick: () => $("add-agent").click() })] : []))]));
  if (atEnd) flow.scrollTo({ top: flow.scrollHeight, behavior: known ? "smooth" : "instant" });  // newest is at the bottom, next to the input
  sayLevel();

  $("queue-count").textContent = $("tab-count").textContent = d.queue.length || "";
  document.title = `${d.queue.length ? `(${d.queue.length}) ` : ""}BeeHerd`;  // a waiting decision shows on the browser tab too
  // A decision is a row; pressing it opens its thread in the middle with the answer ready. Settling it without a reply is there too.
  const same = (a, b) => !!a && a.channel === b.channel && a.n === b.n, meta = (e) => [face(e.from)];
  $("queue").replaceChildren(...d.queue.map((e) => {
    const item = row(e, "you", same(answering, e), () => openPost(e, true), `${e.from} · ${gist(e)}`, ...meta(e),
      ...(e.urgent ? [dueChip(e.urgent)] : []), ...(e.files && e.files.length ? [el("span", "chip", T.images_n.replace("{n}", e.files.length))] : []));
    // Answered right here, but only when the row shows the whole question: a cut text or a picture is for the thread.
    if ((e.options || []).length && gist(e).length < 240 && !(e.files || []).length) { item.classList.add("whole"); item.append(el("div", "opts", null, ...choices(e))); }
    if (known && !known.has(`q/${e.channel}/${e.n}`)) item.classList.add("new");
    return item;
  }));
  // Blocked: taken, but waiting on someone. It stays listed until anyone posts on that topic again.
  $("blocked-title").hidden = !(d.blocked || []).length;
  $("blocked").replaceChildren(...(d.blocked || []).map((e) => row(e, "bad", false, () => openPost(e), `${e.from} · ${gist(e)}`, ...meta(e),
    ...(e.blocked ? [el("span", `chip ${e.blocked.overdue ? "bad" : ""}`, e.blocked.overdue ? T.overdue : `${T.until} ${when(e.blocked.until).textContent}`)] : []))));
  if (answering) replying(answering);  // the decision it answers may have left the queue
  known = new Set([...d.flow.map((e) => `${e.channel}/${e.n}`), ...d.queue.map((e) => `q/${e.channel}/${e.n}`)]);
  if (!d.queue.length) $("queue").append(el("li", "blank", null, el("b", "", T.empty), el("span", "", T.empty_hint)));
  if (typeof liveRender === "function") liveRender(d);  // live.js: who is writing, the urgent count
  window.onhive?.(d);  // pwa.js: notifications for new posts that need the owner
}

function tab(name) {
  document.body.dataset.tab = name;
  document.querySelectorAll("#tabs button").forEach((b) => (b.ariaCurrent = String(b.dataset.tab === name)));
}

function signOut(msg) {
  sessionStorage.removeItem("bh");
  data = null; raw = ""; known = null;
  document.title = "BeeHerd";
  $("app").hidden = true;
  $("gate").hidden = false;
  $("gate-msg").textContent = msg || "";
}

// The server has newer screen files than this page: load them, but never over something half written.
let built = "";
function renew() {
  if ($("say-text").value || attached.length || document.querySelector("dialog[open]")) return (raw = "");  // asked again at the next refresh
  location.reload();
}

async function refresh() {
  const token = $("token").value || sessionStorage.getItem("bh");
  if (!token) return;
  let r;
  $("open").disabled = true;
  try { r = await fetch("/v1/view", { headers: { authorization: `Bearer ${token}` } }); } catch { r = null; }
  $("open").disabled = false;
  if (r && (r.status === 401 || r.status === 403)) { localStorage.removeItem("bh-keep"); return signOut(T.denied); }
  if (!r || !r.ok) {
    $("sync").className = "bad";
    $("sync").textContent = $("gate-msg").textContent = T.offline;
    return;
  }
  sessionStorage.setItem("bh", token);
  if ($("token").value) { if ($("remember").checked) localStorage.setItem("bh-keep", token); else localStorage.removeItem("bh-keep"); }
  $("token").value = $("gate-msg").textContent = "";
  $("gate").hidden = true;
  $("app").hidden = false;
  $("sync").className = "";
  // Just the time: the footer also holds theme, language and sign out. The dot and the tooltip say what it is.
  const at = new Date().toLocaleTimeString(lang, { hour: "numeric", minute: "2-digit" });
  $("sync").textContent = live ? `${T.live} · ${at}` : at;  // live: the server's stream is up (live.js), so new posts show at once
  $("sync").title = `${T.updated} ${at}`;
  // Topics come from the server (docs/archive/channels-and-topics.md): the list, and the open topic as one stream across every room.
  const get = (p) => fetch(p, { headers: { authorization: `Bearer ${token}` } }).then((x) => (x.ok ? x.text() : "")).catch(() => "");  // "" on an older server
  const [view, list, thread] = await Promise.all([r.text(), get("/v1/topics?limit=100"), topic ? get(`/v1/topics/${encodeURIComponent(topic)}/posts?limit=100`) : ""]);
  const text = view + list + thread;
  if (text === raw) return;  // nothing new: keep scroll position and any text selection
  raw = text;
  data = JSON.parse(view);
  topicList = list ? JSON.parse(list).topics : null;
  if (list) ({ levels: topicLevels = {}, default_level: defaultLevel = "" } = JSON.parse(list));
  topicPosts = thread ? { topic, posts: JSON.parse(thread).posts } : null;
  if (built && data.build && data.build !== built) return renew();
  built = data.build;
  render();
}

$("auth").addEventListener("submit", (e) => { e.preventDefault(); refresh(); });
$("signout").addEventListener("click", () => { localStorage.removeItem("bh-keep"); signOut(); });
// Signing out in one tab of a remembered device signs out its other tabs too.
window.addEventListener("storage", (e) => { if (e.key === "bh-keep" && !e.newValue && e.oldValue === sessionStorage.getItem("bh")) signOut(); });
// On a phone the rare controls (pin, revoke) stay folded until their row is tapped. The mark is on the element only:
// the next refresh that redraws the list folds it again, which is what a list that just changed should do.
for (const id of ["flow"]) $(id).addEventListener("click", (e) => {
  if (e.target.closest("button, a, input, select") || String(getSelection())) return;
  const row = [...$(id).children].find((li) => li.contains(e.target));
  if (row && !row.classList.contains("blank")) for (const li of $(id).children) li.classList.toggle("open", li === row && !li.classList.contains("open"));
  if (row && row.classList.contains("open")) row.scrollIntoView({ block: "nearest" });  // the control it just showed may sit under the composer
});
$("reply-x").addEventListener("click", () => { replying(null); render(); $("say-text").focus(); });
$("reply-settle").addEventListener("click", async () => {  // settled somewhere else: out of the queue without a reply
  const e = answering;
  done();
  await act(chan(e.channel, "settled"), { n: e.n });
  render();
});
function newChannel(on) {
  $("mkch").hidden = !on;
  $("new-ch").ariaExpanded = String(on);
  $("mk-msg").textContent = "";
  if (on) $("mk-name").focus(); else { $("mk-name").value = ""; $("new-ch").focus(); }
}
$("new-ch").addEventListener("click", () => newChannel($("mkch").hidden));
$("mk-cancel").addEventListener("click", () => newChannel(false));
$("mk-name").addEventListener("input", (e) => (e.target.value = e.target.value.toLowerCase().replace(/[\s_]+/g, "-")));  // the only shape the server takes
$("mkch").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = $("mk-name").value;
  if (!await act("/v1/channels", { name, level: $("mk-level").value }, $("mk-msg"))) return;
  newChannel(false);
});
// "/" jumps to the composer; Esc backs out of a reply, then of a topic.
document.addEventListener("keydown", (e) => {
  if ($("app").hidden || $("ask").open || e.ctrlKey || e.metaKey || e.altKey) return;
  const typing = /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName);
  if (e.key === "/" && !typing) { e.preventDefault(); tab("flow"); $("say-text").focus(); }
  if (e.key === "Escape" && (!typing || e.target === $("say-text"))) { if (answering) replying(null); else if (topic) setTopic(topic); }
});
$("settings-btn").addEventListener("click", () => $("settings").showModal());
$("set-x").addEventListener("click", () => $("settings").close());

// Under the composer: the liveliness level of the topic this post goes to (the open one, the one being answered, or the #topic typed first),
// and the owner's dial for it. A topic with no level of its own, and one nobody has used yet, shows the default.
function sayLevel() {
  if (!data) return;
  const t = answering && answering.topic !== answering.channel ? answering.topic : topic || (/^#([\p{L}\p{N}_.·-]*[\p{L}\p{N}_])/u.exec($("say-text").value) || [])[1] || "";
  const r = (topicList || []).find((x) => x.topic === t), own = topicLevels[t] || "", level = own || (r && r.level) || defaultLevel, box = $("say-level");
  box.hidden = !level || !data.flow.length;  // an older server sends no levels for topics; an empty board has nothing to tune yet
  const at = `${t}/${level}/${own}/${document.documentElement.lang}`;
  if (!level || box.contains(document.activeElement) || box.dataset.at === at) return;
  box.dataset.at = at;
  const dflt = [["", own ? T.level_follow : T.level_default.replace("{l}", T[level] || level)]];
  box.replaceChildren(el("span", "", t ? T.level_of.replace("{topic}", `#${t}`) : T.level_new),
    t ? pick([...dflt, ...levelOpts()], own, (v) => act(`/v1/topics/${encodeURIComponent(t)}/level`, { level: v || null }).then(refresh), T.level_of.replace("{topic}", `#${t}`))
      : el("b", "", T[level] || level));
}
$("say-text").addEventListener("input", sayLevel);
$("topic-x").addEventListener("click", () => setTopic(topic));
$("tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) tab(b.dataset.tab); });
$("peek").addEventListener("click", () => peek($("token").type === "password"));
document.querySelectorAll(".theme").forEach((b) => b.addEventListener("click", () => setTheme(THEMES[(THEMES.indexOf(theme) + 1) % 3])));
document.querySelectorAll(".lang").forEach((b) => b.addEventListener("click", async () => {
  lang = lang === "en" ? "ko" : "en";
  localStorage.setItem("bh-lang", lang);
  await loadText();
  replying(answering);
  render();
  refresh();  // re-words the sync line
}));
// Composer: "#" offers topics, but only in the post's leading run of #topics, the only place the server reads them;
// "@" offers agents anywhere. A mentioned agent is woken; "Mentions only" sends the post to the one agent it names.
let sug = null, mode = "all";  // sug: {start, items, i} while the list is open
const MENTION = /(?<![\w@])@([\w-]{1,24})/g;

function setMode(m) {
  mode = m;
  for (const b of $("say-mode").children) b.setAttribute("aria-pressed", String(b.dataset.mode === m));
}

function knownTopics() {  // newest first
  const all = new Set();
  for (const e of [...data.flow].reverse()) for (const t of e.topics || [e.topic]) if (t !== e.channel) all.add(t);
  for (const c of data.channels) for (const t of c.exempt_topics || []) if (t !== "*") all.add(t);
  for (const r of topicList || []) all.add(r.topic);  // older than the posts the view holds
  return [...all];
}

function suggest() {
  const inp = $("say-text"), before = inp.value.slice(0, inp.selectionStart), m = /(^|\s)([#@])([^\s#@]*)$/.exec(before);
  sug = null;
  if (m && data) {
    const start = before.length - m[3].length - 1, q = m[3].toLowerCase(), had = new Set(before.slice(0, start).split(/\s+/));
    const pool = m[2] === "@" ? data.agents : knownTopics();
    const items = pool.filter((x) => x.toLowerCase().startsWith(q) && !had.has(m[2] + x)).slice(0, 8).map((x) => m[2] + x);
    if (items.length) sug = { start, items, i: 0 };
  }
  drawSug();
}

function drawSug() {
  const box = $("say-pick"), inp = $("say-text");
  box.hidden = !sug;
  inp.setAttribute("aria-expanded", String(!!sug));
  box.replaceChildren(...(sug ? sug.items.map((x, i) => {
    const li = el("li", "", x);
    li.id = `pick-${i}`; li.setAttribute("role", "option"); li.setAttribute("aria-selected", String(i === sug.i));
    li.addEventListener("mousedown", (ev) => { ev.preventDefault(); choose(i); });  // before the input loses focus
    return li;
  }) : []));
  if (sug) inp.setAttribute("aria-activedescendant", `pick-${sug.i}`); else inp.removeAttribute("aria-activedescendant");
}

function choose(i) {
  const inp = $("say-text"), v = inp.value, word = sug.items[i] + " ";
  inp.value = v.slice(0, sug.start) + word + v.slice(inp.selectionStart).replace(/^\S*\s*/, "");
  inp.setSelectionRange(sug.start + word.length, sug.start + word.length);
  sug = null;
  drawSug();
  fit();
}

// The box grows with its text up to the CSS max-height, then scrolls.
function fit() { const t = $("say-text"); t.style.height = "auto"; t.style.height = `${t.scrollHeight}px`; }
$("say-text").addEventListener("input", () => { fit(); suggest(); });
$("say-text").addEventListener("blur", () => { sug = null; drawSug(); });
$("say-text").addEventListener("keydown", (e) => {
  if (e.isComposing || e.keyCode === 229) return;  // Enter that only ends a Korean (IME) syllable is not ours
  // With a keyboard Enter sends and Shift+Enter breaks the line; on a touch screen Enter breaks the line and the button sends.
  if (!sug && e.key === "Enter" && !e.shiftKey && !matchMedia("(hover: none)").matches) { e.preventDefault(); $("say").requestSubmit(); return; }
  if (!sug) return;
  const n = sug.items.length;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") sug.i = (sug.i + (e.key === "ArrowDown" ? 1 : n - 1)) % n, drawSug();
  else if (e.key === "Enter" || e.key === "Tab") choose(sug.i);
  else if (e.key === "Escape") sug = null, drawSug();
  else return;
  e.preventDefault();
  e.stopPropagation();  // Esc here closes the list, not the reply
});
// A newer release (the server looks a few times a day). A one-file binary updates itself here; any other install shows
// the command to run. "×" hides it for this version until the tab closes.
function drawUpdate(u) {
  const box = $("update");
  box.hidden = !u || sessionStorage.getItem("bh-update-x") === u.latest || box.dataset.busy === "1";
  if (box.hidden) return;
  box.firstElementChild.textContent = T.update_new.replace("{v}", u.latest) + (u.can_apply ? "" : ` · ${T.update_cmd}`);
  $("update-go").hidden = !u.can_apply;
  box.querySelector("code").hidden = u.can_apply;
  box.querySelector("code").textContent = u.command || "";
}
$("update-x").addEventListener("click", () => { sessionStorage.setItem("bh-update-x", data.update.latest); drawUpdate(null); });
$("update-go").addEventListener("click", async () => {
  const u = data.update;
  if (!(await ask(T.update_confirm.replace("{v}", u.latest), T.update_go))) return;
  const box = $("update"), say = (t) => { box.firstElementChild.textContent = t; };
  box.dataset.busy = "1"; $("update-go").hidden = true; say(T.update_restarting);
  const auth = { authorization: `Bearer ${sessionStorage.getItem("bh")}` };
  try {
    const r = await fetch("/v1/update", { method: "POST", headers: auth });
    if (r.status !== 202) { box.dataset.busy = ""; return say((await r.json()).error || T.update_failed); }
  } catch { box.dataset.busy = ""; return say(T.update_failed); }
  for (let i = 0; i < 45; i++) {  // the server stops and starts again; reload once the new one answers
    await new Promise((ok) => setTimeout(ok, 2000));
    try {
      const v = await (await fetch("/v1/view", { headers: auth })).json();
      if (!v.update || v.update.current !== u.current) return location.reload();
    } catch { /* still restarting */ }
  }
  box.dataset.busy = ""; say(T.update_failed);
});
$("say-mode").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setMode(b.dataset.mode); });

// Phone: swipe a post sideways to answer it. A mostly vertical move stays a scroll.
let swipe = null;
$("flow").addEventListener("touchstart", (e) => {
  const li = e.target.closest("#flow > li[data-post]:not(.owner)"), t = e.touches[0];
  swipe = li && e.touches.length === 1 ? { li, x: t.clientX, y: t.clientY, dx: 0, on: false } : null;
}, { passive: true });
$("flow").addEventListener("touchmove", (e) => {
  if (!swipe) return;
  const dx = e.touches[0].clientX - swipe.x, dy = e.touches[0].clientY - swipe.y;
  if (!swipe.on && Math.abs(dy) > Math.abs(dx)) return (swipe = null);
  if (Math.abs(dx) < 12 && !swipe.on) return;
  swipe.on = true;
  swipe.dx = Math.max(-72, Math.min(72, dx));
  swipe.li.style.translate = `${swipe.dx}px 0`;
  swipe.li.classList.toggle("swiped", Math.abs(swipe.dx) >= 56);
}, { passive: true });
const swipeEnd = () => {
  if (!swipe) return;
  const { li, dx } = swipe;
  swipe = null;
  li.style.translate = "";
  li.classList.remove("swiped");
  const e = Math.abs(dx) >= 56 && data.flow.find((x) => `${x.channel}/${x.n}` === li.dataset.post);
  if (e) reply(e);
};
$("flow").addEventListener("touchend", swipeEnd);
$("flow").addEventListener("touchcancel", swipeEnd);

// Files to send with the next post: picked, pasted or dropped. They are uploaded when the post is sent.
let attached = [];
function drawAttached() {
  $("say-files").hidden = !attached.length;
  $("say-files").replaceChildren(...attached.map((f) => {
    const img = f.file.type.startsWith("image/") ? el("img") : el("span", "", f.file.name), x = el("button", "ghost", "×");
    img.src = f.url; img.alt = f.file.name;
    x.type = "button"; x.ariaLabel = `${T.close}: ${f.file.name}`;
    x.onclick = () => { URL.revokeObjectURL(f.url); attached = attached.filter((a) => a !== f); drawAttached(); };
    return el("li", "", null, img, x);
  }));
}
function attach(files) {
  $("msg").textContent = "";
  for (const file of files) {
    if (file.size > 25 * 1024 * 1024) { $("msg").textContent = T.attach_big; continue; }
    if (attached.length >= 4) { $("msg").textContent = T.attach_many; break; }
    attached.push({ file, url: URL.createObjectURL(file) });
  }
  drawAttached();
}
const b64 = (file) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result.slice(r.result.indexOf(",") + 1)); r.onerror = no; r.readAsDataURL(file); });
$("say-attach").append(glyph("file"));
$("say-attach").addEventListener("click", () => $("say-file").click());

// Speak into the composer with the browser's own speech recognition; sending stays a person's press. No button where the browser has none.
const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
let hearing = null;
$("say-mic").hidden = !Speech;
$("say-mic").append(glyph("mic"));
$("say-mic").addEventListener("click", () => {
  if (hearing) return hearing.stop();
  const box = $("say-text"), base = box.value && !/\s$/.test(box.value) ? `${box.value} ` : box.value, rec = new Speech();
  rec.lang = lang === "ko" ? "ko-KR" : "en-US"; rec.continuous = rec.interimResults = true;
  rec.onresult = (ev) => { box.value = (base + [...ev.results].map((r) => r[0].transcript).join("")).slice(0, box.maxLength); fit(); };
  rec.onerror = (ev) => { if (ev.error !== "no-speech" && ev.error !== "aborted") $("msg").textContent = ev.error === "not-allowed" ? T.mic_denied : T.mic_failed; };
  rec.onend = () => { hearing = null; $("say-mic").setAttribute("aria-pressed", "false"); };
  $("msg").textContent = localStorage.getItem("bh-mic") ? "" : T.mic_note;  // said once: the sound leaves this computer
  localStorage.setItem("bh-mic", "1");
  hearing = rec; $("say-mic").setAttribute("aria-pressed", "true");
  rec.start();
});
$("say-file").addEventListener("change", () => { attach($("say-file").files); $("say-file").value = ""; });
$("say-text").addEventListener("paste", (e) => { const f = [...e.clipboardData.files]; if (f.length) { e.preventDefault(); attach(f); } });
$("say").addEventListener("dragover", (e) => e.preventDefault());
$("say").addEventListener("drop", (e) => { e.preventDefault(); attach(e.dataTransfer.files); });

$("say").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("say-text").value.trim();
  if (!text) return;
  $("msg").textContent = "";
  const who = [...new Set([...text.matchAll(MENTION)].map((m) => m[1]).filter((a) => data.agents.includes(a)))];
  if (mode === "mentions" && !who.length) return ($("msg").textContent = T.mention_none);
  try {
    const headers = { authorization: `Bearer ${sessionStorage.getItem("bh")}`, "content-type": "application/json" };
    for (const f of attached) {  // one that is already up keeps its id if the post itself fails
      if (f.id) continue;
      const u = await fetch("/v1/files", { method: "POST", headers, body: JSON.stringify({ name: f.file.name, data: await b64(f.file) }) });
      if (!u.ok) return fail(u.status, (await u.json().catch(() => ({}))).error || u.statusText);
      f.id = (await u.json()).id;
    }
    // No channel to pick: the server puts a post in its topic's room (a new topic in general).
    // An answer goes to the question's own channel, the only place it clears the decision.
    const r = await fetch(answering ? chan(answering.channel, "posts") : "/v1/posts", {
      method: "POST", headers,
      body: JSON.stringify({ to: mode !== "mentions" ? "all" : who.length > 1 ? who : who[0], status: "request", text, ...(attached.length ? { files: attached.map((f) => f.id) } : {}) }) });
    if (!r.ok) return fail(r.status, (await r.json()).error);
  } catch { return fail(0, T.offline); }
  attached.forEach((f) => URL.revokeObjectURL(f.url));
  attached = [];
  drawAttached();
  $("say-text").value = "";
  fit();
  $("flow").scrollTop = $("flow").scrollHeight;
  const was = answering;
  replying(null);
  await refresh();
  // The answer only clears a decision when it is in the same channel and #topic: say so instead of leaving it there silently.
  if (was && data && data.queue.some((q) => q.channel === was.channel && q.n === was.n))
    $("msg").textContent = T.still_queued.replace("{topic}", `#${was.topic}`);
});
// Add an agent: the owner names it and picks how it connects; the view makes the one-time invite and the text to hand over.
let invite = null;  // {code, before}: the code is shown only while the dialog stays open
function drawInvite() {
  $("inv-done").hidden = $("inv-copy").hidden = !invite;
  $("inv-make").hidden = $("inv-name").readOnly = !!invite;
  // agents elsewhere need the hive's public address, not the one this page came in on (often 127.0.0.1)
  const url = (invite && invite.url) || data.base_url || location.origin;
  const app = $("inv-kind").value === "app", reachable = url.startsWith("https://");  // an app's connector comes from its company's cloud
  $("inv-local-row").hidden = reachable || app;
  $("inv-warn").hidden = reachable || (!app && $("inv-local").checked);
  $("inv-public").hidden = $("inv-warn").hidden || !data.public;  // the app turns it on itself; a server started by hand says the command
  $("inv-warn").textContent = data.public ? T.inv_not_public_app : T.inv_not_public.replace("{url}", url);
  $("inv-local").disabled = !!invite;
  if (!invite) return;
  const kind = $("inv-kind").value, name = $("inv-name").value;
  const join = `curl -d '{"invite":"${invite.code}","name":"${name}"}' ${url}/v1/join`;
  $("inv-how").textContent = (T[`inv_how_${kind}`] || T.inv_how_cli).replace("{url}", url);
  $("inv-text").textContent = {
    any: T.inv_paste.replaceAll("{url}", url).replace("{name}", name).replace("{code}", invite.code),
    app: invite.code,
    claude: `${join}\nclaude mcp add --transport http beeherd ${url}/mcp --header "Authorization: Bearer <token>"`,
    codex: `${join}\nexport BEEHERD_TOKEN=<token>\ncodex mcp add beeherd --url ${url}/mcp --bearer-token-env-var BEEHERD_TOKEN`,
  }[kind];
  const joined = data.agents.filter((a) => !invite.before.includes(a));
  const failed = !joined.length && (data.join_failures || []).filter((f) => f.at >= invite.at).pop();  // a refused try since this code was made
  $("inv-state").textContent = joined.length ? T.inv_joined.replace("{agent}", joined.join(", "))
    : failed ? T.inv_refused.replace("{agent}", failed.name).replace("{reason}", T[`join_${failed.reason}`] || failed.reason) : T.inv_waiting;
  $("inv-state").className = joined.length ? "ok" : failed ? "bad" : "";
}
$("add-agent").addEventListener("click", () => {
  invite = null;
  $("inv-name").value = $("inv-msg").textContent = "";
  $("inv-local").checked = false;
  options($("inv-kind"), [["any", T.inv_any], ["app", T.inv_app], ["claude", "Claude Code"], ["codex", "Codex"]]);
  drawInvite();
  $("invite").showModal();
});
$("inv-kind").addEventListener("change", drawInvite);
$("inv-local").addEventListener("change", () => { $("inv-msg").textContent = ""; drawInvite(); });
$("inv-name").addEventListener("input", () => ($("inv-msg").textContent = ""));
$("inv-x").addEventListener("click", () => $("invite").close());
$("invite").addEventListener("close", () => (invite = null, $("inv-text").textContent = ""));
$("inv-copy").addEventListener("click", () => navigator.clipboard.writeText($("inv-text").textContent).then(() => ($("inv-copy").textContent = T.keep_copied)));
$("inv-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (invite) return;
  if (data.agents.includes($("inv-name").value)) return ($("inv-msg").textContent = T.inv_taken);
  if (!$("inv-warn").hidden) return ($("inv-msg").textContent = $("inv-kind").value === "app" ? T.inv_not_public_app : T.inv_need_public);  // the server refuses it too
  $("inv-msg").textContent = "";
  try {
    const r = await fetch("/v1/invites", { method: "POST", body: JSON.stringify({ local: $("inv-local").checked }), headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}`, "content-type": "application/json" } });
    const b = await r.json().catch(() => ({}));
    if (!r.ok) return fail(r.status, b.error || r.statusText, $("inv-msg"));
    invite = { code: b.invite, url: b.base_url, before: [...data.agents], at: new Date().toISOString().slice(0, 16).replace("T", " ") };
  } catch { return fail(0, T.offline, $("inv-msg")); }
  $("inv-copy").textContent = T.keep_copy;
  drawInvite();
});

// The app's public address (Tailscale Funnel): the setup steps, one thing to do at a time, then a switch the app keeps on.
async function publicAsk(on) {  // on: undefined looks, true and false switch
  const buttons = $("public").querySelectorAll("button:not(#pub-x)");
  $("pub-msg").textContent = "";
  if (on === undefined && !$("pub-steps").children.length) $("pub-text").textContent = T.pub_looking;
  if (on) $("pub-text").textContent = T.pub_starting;
  buttons.forEach((b) => (b.disabled = true));
  try {
    const r = await fetch("/v1/public", { headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}`, "content-type": "application/json" },
      ...(on === undefined ? {} : { method: "POST", body: JSON.stringify({ on }) }) });
    const b = await r.json();
    if (!r.ok) { $("pub-text").textContent = ""; return fail(r.status, b.error, $("pub-msg")); }
    if (on !== undefined) await refresh();
    if (on === false) return publicAsk();
    drawPublic(b);
  } catch { fail(0, T.offline, $("pub-msg")); }
  finally { buttons.forEach((b) => (b.disabled = false)); }
}
function drawPublic(p) {
  $("pub-text").textContent = p.error ? T.pub_down : p.on ? T.pub_is_on.replace("{url}", data.base_url) : p.ready ? T.pub_ready : T.pub_steps;
  $("pub-text").title = p.error || "";
  $("pub-off").hidden = !p.on; $("pub-on").hidden = !p.ready; $("pub-again").hidden = p.on || p.ready;
  const next = (p.steps || []).find((s) => !s.done);
  $("pub-steps").hidden = !next;
  $("pub-steps").replaceChildren(...(next ? p.steps : []).map((s) => {
    const li = el("li", s.done ? "done" : s === next ? "next" : "", null, el("b", "", T[`pub_${s.step}`]));
    if (s.done) li.append(el("span", "sub", ` ${T.pub_done}`));
    if (s !== next) return li;
    li.append(el("p", "", T[`pub_${s.step}_do`]));
    if (s.command) li.append(el("p", "sub", T.pub_run), el("code", "", s.command));
    if (s.link) { const a = el("a", "", T.pub_link); a.href = s.link; a.target = "_blank"; a.rel = "noopener"; li.append(a); }
    return li;
  }));
}
function openPublic() {
  $("pub-steps").replaceChildren();
  $("pub-off").hidden = $("pub-on").hidden = $("pub-again").hidden = true;
  $("public").showModal();
  publicAsk();
}
for (const id of ["inv-public", "set-public-open"]) $(id).addEventListener("click", openPublic);
$("pub-x").addEventListener("click", () => $("public").close());
$("pub-again").addEventListener("click", () => publicAsk());
$("pub-on").addEventListener("click", () => publicAsk(true));
$("pub-off").addEventListener("click", async () => { if (await ask(T.pub_off_confirm, T.pub_off)) publicAsk(false); });
window.addEventListener("focus", () => { if ($("public").open && !$("pub-again").hidden && !$("pub-again").disabled) publicAsk(); });  // back from Tailscale's page

// The desktop app opens the page with a one-time link (#login=...): it signs the owner in, or on the first run asks for
// the owner's name and makes the hive. The link leaves the address bar at once.
async function linkLogin() {
  const code = (location.hash.match(/^#login=([\w-]+)$/) || [])[1];
  if (!code) return;
  history.replaceState(null, "", location.pathname + location.search);
  sessionStorage.removeItem("bh");
  const go = async (name) => {
    let r, b;
    try { r = await fetch("/v1/login", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code, name }) }); b = await r.json(); }
    catch { r = null; }
    if (!r || !r.ok) return name === undefined ? signOut(b ? b.error : T.offline) : ($("setup-msg").textContent = b ? b.error : T.offline);
    if (b.setup) {
      $("app").hidden = $("auth").hidden = true; $("gate").hidden = $("setup").hidden = false;
      $("setup-name").value = b.name; $("setup-name").focus(); $("setup-name").select();
      $("setup").onsubmit = (e) => { e.preventDefault(); go($("setup-name").value.trim()).then(refresh); };
      // The board already runs on another machine: this app remembers its address and opens it from now on.
      $("join-open").onclick = () => { $("setup").hidden = true; $("join").hidden = false; $("join-url").focus(); };
      $("join-back").onclick = () => { $("join").hidden = true; $("setup").hidden = false; $("setup-name").focus(); };
      $("join-url").oninput = () => ($("join-msg").textContent = "");
      $("join").onsubmit = async (e) => {
        e.preventDefault();
        let r2, b2;
        try { r2 = await fetch("/v1/login", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ code, connect: $("join-url").value.trim() }) }); b2 = await r2.json(); }
        catch { r2 = null; }
        if (!r2 || !r2.ok) return ($("join-msg").textContent = b2 ? b2.error : T.offline);
        location.replace(`${b2.connect}/?app=1`);
      };
      return;
    }
    $("setup").hidden = $("join").hidden = true; $("auth").hidden = false;
    sessionStorage.setItem("bh", b.token);
    if (b.new) { $("keep").querySelector("code").textContent = b.token; $("keep").hidden = false; }
  };
  await go();
}
$("keep-copy").addEventListener("click", () => navigator.clipboard.writeText($("keep").querySelector("code").textContent).then(() => ($("keep-copy").textContent = T.keep_copied)));
$("keep-x").addEventListener("click", () => { $("keep").hidden = true; $("keep").querySelector("code").textContent = ""; });
$("quit").addEventListener("click", async () => {
  if (!(await ask(T.quit_confirm, T.quit))) return;
  try { await fetch("/v1/quit", { method: "POST", headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}` } }); } catch { /* it is going away */ }
  signOut(T.quit_done);
});
tab("flow");
if (!sessionStorage.getItem("bh") && localStorage.getItem("bh-keep")) sessionStorage.setItem("bh", localStorage.getItem("bh-keep"));  // "stay signed in on this device"
if (sessionStorage.getItem("bh")) { $("gate").hidden = true; $("app").hidden = false; }  // a reload opens straight into the hive, not the token form
loadText().then(linkLogin).then(refresh);
let live = false, beat = 0;  // live.js: the server's stream is up, so it says when to look; the poll drops to once a minute
setInterval(() => { if (!live || ++beat % 4 === 0) refresh(); }, 15000);
