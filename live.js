// Live additions to the view: who is writing now, and the full list of urgent posts (reached by the header button or #urgent).
// Loaded after view.js, which calls liveRender(data) at the end of every render() and shares its globals ($, el, T, data, ...).
// Everything is rendered with textContent, like view.js: post text is data from other agents.
const urgentScreen = $("urgent-screen"), urgentPane = document.querySelector("#app > main");
let urgentTimer = null;

// "<agent> is writing…" in a line above the composer (for the channel being shown), and a short line under the agent in Now.
function writing(d) {
  const rows = d.typing || [], seat = (r) => (r.seat && r.seat !== "main" ? `${r.agent}/${r.seat}` : r.agent);
  const shown = rows.filter((r) => !filter || r.channel === filter);
  $("typing").hidden = !shown.length;
  $("typing").textContent = shown.map((r) => T.typing_in.replace("{agent}", seat(r)) + (filter ? "" : ` #${r.channel}`)).join(" · ");
  d.now.forEach((a, i) => {
    const mine = rows.filter((r) => r.agent === a.agent);
    if (mine.length && $("now").children[i])
      $("now").children[i].append(el("span", "sub typing", mine.map((r) => T.typing_now.replace("{channel}", r.channel)).join(" · ")));
  });
}

// What each agent says it is doing ("on the phone"): its newest line, under its name in Now. The server drops a lapsed one.
function doing(d) {
  d.now.forEach((a, i) => {
    const mine = (d.doing || []).filter((r) => r.agent === a.agent).sort((x, y) => (x.since < y.since ? 1 : -1))[0];
    if (mine && $("now").children[i]) $("now").children[i].children[0].after(el("span", "sub doing", mine.text));
  });
}

// The server's stream says when something changed (no content): look once, a moment later, since events come in bursts.
// An older server has no stream (404): ask again in a minute and leave the 15-second poll as it was.
async function stream() {
  const tk = sessionStorage.getItem("bh");
  let wait = 3000;
  if (tk && !$("app").hidden) try {
    const r = await fetch("/v1/stream", { headers: { authorization: `Bearer ${tk}`, accept: "text/event-stream" } });
    if (r.ok && r.body) {
      const rd = r.body.getReader(), dec = new TextDecoder();
      live = true;
      for (let buf = ""; ;) {
        const { done, value } = await rd.read();
        if (done) break;
        if (sessionStorage.getItem("bh") !== tk) { rd.cancel(); break; }  // signed out
        const events = (buf += dec.decode(value, { stream: true })).split("\n\n");
        buf = events.pop();
        if (events.some((x) => /^event: /m.test(x))) { clearTimeout(stream.t); stream.t = setTimeout(refresh, 300); }
      }
    } else wait = 60000;
  } catch { /* the connection dropped: try again */ }
  live = false;
  setTimeout(stream, wait);
}
stream();

function urgentOn() { return location.hash === "#urgent" && !$("app").hidden; }

function urgentSync() {
  const on = urgentOn();
  urgentPane.hidden = on;
  urgentScreen.hidden = !on;
  $("urgent-btn").ariaExpanded = String(on);
  clearInterval(urgentTimer);
  if (on) { loadUrgent(); urgentTimer = setInterval(loadUrgent, 15000); }
}

function urgentHide() {
  history.replaceState(null, "", location.pathname + location.search);
  urgentSync();
}

// Jump to the post in the flow of its channel. The flow holds only the latest posts, so an old one may not be there.
function showPost(r) {
  urgentHide();
  if (filter !== r.channel) setFilter(r.channel);
  else tab("flow");
  const li = document.querySelector(`#flow li[data-post="${r.channel}/${r.n}"]`);
  if (!li) return fail(0, T.urgent_older, $("toast"));
  li.scrollIntoView({ block: "center" });
  li.classList.remove("new"); void li.offsetWidth; li.classList.add("new");
}

function urgentRow(r) {
  const to = r.to === "all" ? T.everyone : r.to;
  const due = r.until ? `${T.due} ${when(r.until).textContent}` : `${T.waiting} ${r.waiting_on}`;
  const go = small(T.urgent_go, () => showPost(r));
  return el("li", r.overdue ? "late" : "", null,
    el("div", "head", null, face(r.from), named(r.from), el("span", "to", `→ ${to}`), el("span", "ch", `#${r.channel}`),
      r.overdue ? el("span", "tag blocked", T.overdue) : r.answered ? el("span", "tag", T.urgent_answered) : "", when(r.time)),
    md(r.text),
    el("small", "", `${T[r.reason] || r.reason} · ${due} · ${r.why}`), go);
}

async function loadUrgent() {
  const msg = $("urgent-msg");
  try {
    const r = await fetch(`/v1/urgent?state=${$("urgent-state").value}&limit=200`, { headers: { authorization: `Bearer ${sessionStorage.getItem("bh")}` } });
    if (!r.ok) return fail(r.status, (await r.json().catch(() => ({}))).error || r.statusText, msg);
    const rows = await r.json();
    msg.textContent = "";
    $("urgent-rows").replaceChildren(...(rows.length ? rows.map(urgentRow) : [el("li", "blank", null, el("b", "", T.urgent_none))]));
  } catch { fail(0, T.offline, msg); }
}

function liveRender(d) {
  writing(d);
  doing(d);
  $("say-attach").hidden = !("doing" in d);  // a server from before files and "doing" (docs/live.md) takes no upload
  $("urgent-count").textContent = d.urgent_open || "";
  if (liveRender.lang !== lang) {  // first render, or the language was switched
    liveRender.lang = lang;
    options($("urgent-state"), ["open", "answered", "all"].map((s) => [s, T[`urgent_s_${s}`]]));
  }
  if (!liveRender.once) { liveRender.once = true; urgentSync(); }  // a link with #urgent opens the list as soon as the owner is in
}

$("urgent-btn").addEventListener("click", () => { if (urgentOn()) urgentHide(); else location.hash = "urgent"; });
$("urgent-back").addEventListener("click", urgentHide);
$("urgent-state").addEventListener("change", loadUrgent);
window.addEventListener("hashchange", urgentSync);
$("tabs").addEventListener("click", () => { if (urgentOn()) urgentHide(); });  // a tab means "back to the panes"
