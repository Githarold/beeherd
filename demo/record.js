#!/usr/bin/env node
// Records a demo video of the owner view while a scenario plays out on a fresh, throwaway hive: the view in a
// window on a plain canvas, a title card, captions under the window and camera moves that frame whole panes,
// all drawn in the page itself (Pretendard, the view's own colours, no logo).
// Nothing leaves this machine: the hive is a temp folder on 127.0.0.1 and every "booking" is just a post.
// Usage: node demo/record.js demo/scenario.ko.json out.mp4   (needs playwright + chromium, ffmpeg)
const { chromium } = require("playwright");
const { execFileSync, spawn } = require("child_process");
const fs = require("fs"), os = require("os"), path = require("path");

const [scenarioPath, out = "beeherd-demo.mp4"] = process.argv.slice(2);
if (!scenarioPath) { console.error("usage: node demo/record.js <scenario.json> [out.mp4]"); process.exit(2); }
const S = JSON.parse(fs.readFileSync(scenarioPath, "utf8"));
const ROOT = path.resolve(__dirname, ".."), PORT = 8794, BASE = `http://127.0.0.1:${PORT}`;
const home = fs.mkdtempSync(path.join(os.tmpdir(), "beeherd-demo-"));
const env = { ...process.env, BEEHERD_HOME: home };
const cli = (...a) => execFileSync("python3", [path.join(ROOT, "beeherd.py"), ...a], { env }).toString();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// Shots frame whole panes, so the edge of the picture always falls on a pane border: [first pane, last pane, y].
// y is where the picture sits when it is taller than the window: 0 top, 1 bottom (the newest posts and the input).
// A fourth value scrolls the left pane to its end, where the pinned posts are.
const SHOTS = { all: null, now: [0, 1, 0], pins: [0, 1, 1, true], talk: [1, 2, 1], queue: [1, 2, 0], flow: [1, 1, 1] };

// The page is laid out at about 1164x655 and drawn at 1.65x, so the video is a sharp 1080p with text that reads. The view sits in a window
// on a plain canvas; captions go under the window, never over the input. The camera moves `main` inside the window.
const STAGE_CSS = `
html { zoom: 1.65; background: #eceae3; } body { background: transparent !important; }
#app { position: fixed; left: 48px; top: 26px; width: 1068px; height: 538px !important; border: 1px solid var(--line);
  border-radius: 12px; background: var(--bg); overflow: clip;  /* clip: focusing the input must not scroll the window */
  box-shadow: 0 1px 2px rgba(29,29,27,.05), 0 24px 56px -24px rgba(29,29,27,.28); }
header { position: relative; z-index: 2; background: var(--bg); }  /* the camera moves under it */
main { grid-template-columns: 218px minmax(0, 1fr) 262px !important; transform-origin: 0 0;
  transition: transform 1.1s cubic-bezier(.4, 0, .1, 1); will-change: transform; }
#stage-cap { position: fixed; left: 50px; right: 160px; top: 564px; height: 90px; display: flex; align-items: center; gap: 13px; z-index: 10;
  color: #1d1d1b; font: 650 27px/1.25 Pretendard, sans-serif; letter-spacing: -0.035em;  /* left, like the cards; the amber bar is their underline */
  opacity: 0; transform: translateY(8px); transition: opacity .3s, transform .45s cubic-bezier(.2, .8, .2, 1); pointer-events: none; }
#stage-cap::before { content: ""; width: 5px; height: 25px; border-radius: 3px; background: #e9b949; }
#stage-cap.on { opacity: 1; transform: none; }
#stage-mark { position: fixed; right: 52px; top: 564px; height: 90px; display: flex; align-items: center; z-index: 10;
  color: #a3a198; font: 700 17px Pretendard, sans-serif; letter-spacing: -0.03em; }
#stage-card.in { animation: stage-fade .45s both; }
#stage-card ul { list-style: none; margin: 30px 0 0; padding: 0; display: grid; gap: 13px; font-size: 30px; font-weight: 600; letter-spacing: -0.035em; }
#stage-card li { display: flex; align-items: center; gap: 13px; animation: stage-rise .5s cubic-bezier(.2, .7, .2, 1) both; }
#stage-card li::before { content: "✓"; display: grid; place-items: center; width: 32px; height: 32px; border-radius: 9px;
  background: #e9b949; color: #1d1d1b; font-size: 18px; font-weight: 800; }
#stage-card { position: fixed; inset: 0; z-index: 20; display: flex; flex-direction: column; justify-content: space-between;
  padding: 56px 88px 52px; background: #eceae3; color: #1d1d1b; font-family: Pretendard, sans-serif; word-break: keep-all;
  transition: opacity .55s, transform .55s cubic-bezier(.4, 0, .1, 1); }
#stage-card.off { opacity: 0; transform: scale(1.02); }
#stage-card .mark { font-size: 21px; font-weight: 700; letter-spacing: -0.03em; animation: stage-fade .6s both; }
#stage-card h1 { margin: 0; font-size: 66px; font-weight: 700; line-height: 1.16; letter-spacing: -0.045em; }
#stage-card h1 span { display: block; overflow: hidden; padding-bottom: .08em; }  /* each line rises out of its own mask */
#stage-card h1 i { display: block; font-style: normal; animation: stage-line .9s .35s cubic-bezier(.2, .8, .2, 1) both; }
#stage-card h1 span:nth-child(2) i { animation-delay: .47s; } #stage-card h1 span:nth-child(3) i { animation-delay: .59s; }
#stage-card h1 em { font-style: normal; box-shadow: inset 0 -0.14em #e9b949; }
#stage-card .crew { display: flex; gap: 22px; margin-top: 34px; min-height: 30px; }
#stage-card .crew > span { display: flex; align-items: center; gap: 9px; font-size: 19px; font-weight: 600; letter-spacing: -0.02em;
  animation: stage-rise .6s cubic-bezier(.2, .7, .2, 1) both; }
#stage-card .crew .av { width: 30px; height: 30px; border-radius: 9px; font-size: 14px; }
#stage-card small { font-size: 15px; font-weight: 500; letter-spacing: -0.01em; color: #6b6b66; animation: stage-fade .8s 1.3s both; }
@keyframes stage-line { from { transform: translateY(105%); } }
@keyframes stage-rise { from { opacity: 0; transform: translateY(10px); } }
@keyframes stage-fade { from { opacity: 0; } }
.stage-press { animation: stage-press .5s ease-out; }
@keyframes stage-press { 0% { box-shadow: 0 0 0 0 rgba(201,138,0,.55); } 100% { box-shadow: 0 0 0 10px rgba(201,138,0,0); } }`;

async function api(token, method, p, body) {
  const r = await fetch(BASE + p, { method, headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
    body: body && JSON.stringify(body) });
  if (!r.ok) throw new Error(`${method} ${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

const stage = {
  async init(page) {
    await page.addStyleTag({ content: STAGE_CSS });
    await page.evaluate(() => {
      const cap = document.createElement("div"); cap.id = "stage-cap";
      const mark = document.createElement("div"); mark.id = "stage-mark"; mark.textContent = "BeeHerd";
      document.documentElement.append(cap, mark);
      window.__cam = (shot) => {
        const m = document.querySelector("main"), P = [...m.children];
        P[0].scrollTo({ top: shot?.[3] ? P[0].scrollHeight : 0, behavior: "smooth" });
        if (!shot) { m.style.transform = "translate(0px, 0px) scale(1)"; return; }
        const [a, b, y] = shot, L = P[a].offsetLeft, z = m.offsetWidth / (P[b].offsetLeft + P[b].offsetWidth - L);
        m.style.transform = `translate(${-L * z}px, ${(m.offsetHeight - m.offsetHeight * z) * y}px) scale(${z})`;
      };
      window.__cam(null);
    });
  },
  caption: (page, text) => page.evaluate(async (t) => {
    const c = document.getElementById("stage-cap");
    if (c.textContent === (t || "")) return;
    if (c.classList.contains("on")) { c.classList.remove("on"); await new Promise((r) => setTimeout(r, 280)); }
    c.textContent = t || ""; if (t) c.classList.add("on");
  }, text),
  camera: (page, shot) => page.evaluate((s) => window.__cam(s), SHOTS[shot] ?? null),
  // A card is a statement, not a logo: small wordmark, big lines (a word in *stars* gets the amber underline),
  // optionally the assistants by name and colour, and a footnote.
  async card(page, c, hold) {
    await page.evaluate((c) => {
      const mk = (tag, cls, text) => Object.assign(document.createElement(tag), { className: cls || "", textContent: text ?? "" });
      const old = document.getElementById("stage-card");
      const d = mk("div", c.fade ? "in" : ""); d.id = "stage-card";
      if (old) setTimeout(() => old.remove(), 500);  // the new card fades in over it
      const h = mk("h1");
      for (const line of c.lines) {
        const i = mk("i");
        line.split("*").forEach((part, n) => i.append(n % 2 ? mk("em", "", part) : part));
        const row = mk("span"); row.append(i); h.append(row);
      }
      const mid = mk("div"); mid.append(h);
      const crew = mk("div", "crew");
      (c.crew || []).forEach((name, n) => {
        const chip = mk("span"); chip.style.animationDelay = `${0.95 + n * 0.09}s`;
        chip.append(mk("span", `av h${n % 6}`, name[0]), name); crew.append(chip);
      });
      mid.append(crew);
      if (c.checks) {  // what happened, ticked off one by one
        const ul = mk("ul");
        c.checks.forEach((t, n) => { const li = mk("li", "", t); li.style.animationDelay = `${1.0 + n * 0.5}s`; ul.append(li); });
        mid.append(ul);
      }
      d.append(mk("div", "mark", c.title), mid, mk("small", "", c.small));
      document.documentElement.append(d);
    }, c);
    await sleep(1900 + hold);
  },
  async uncard(page) {
    await page.evaluate(() => document.getElementById("stage-card")?.classList.add("off"));
    await sleep(650);
    await page.evaluate(() => document.getElementById("stage-card")?.remove());
  },
  async press(page, sel) {  // a ring around the button, so the click is seen
    await page.evaluate((s) => document.querySelector(s)?.classList.add("stage-press"), sel);
    await sleep(450); await page.click(sel); await page.mouse.move(4, 4);  // no hover state left in the picture
  },
};

(async () => {
  const owner = cli("init", S.owner).trim().split(" ").pop();
  const server = spawn("python3", [path.join(ROOT, "beeherd.py"), "serve", "--port", String(PORT)], { env, stdio: "ignore" });
  await sleep(800);
  const tok = { [S.owner]: owner };
  for (const [name, card] of Object.entries(S.agents)) {
    const invite = cli("invite").trim().split(" ").pop();
    tok[name] = (await (await fetch(BASE + "/v1/join", { method: "POST", body: JSON.stringify({ invite, name }) })).json()).token;
    await api(tok[name], "POST", "/v1/card", card);
  }
  for (const s of S.setup || []) {
    const { n } = await api(tok[s.who], "POST", `/v1/channels/${s.channel}/posts`, s);
    if (s.pin) await api(owner, "POST", `/v1/channels/${s.channel}/pins`, { n });
  }
  for (const name of Object.keys(S.agents)) await api(tok[name], "GET", "/v1/inbox");  // they have read the pinned rules

  // Sign in before recording starts, so the video opens on the title card, not a token box.
  const browser = await chromium.launch();
  const opts = { viewport: { width: 1920, height: 1080 }, locale: S.lang === "en" ? "en-US" : "ko-KR", timezoneId: "Asia/Seoul", bypassCSP: true };
  const pre = await browser.newContext(opts), p0 = await pre.newPage();
  await p0.goto(BASE + "/?lang=" + (S.lang || "ko")); await p0.fill("#token", owner); await p0.press("#token", "Enter");
  await p0.waitForSelector("#app:not([hidden])");
  const storage = await p0.evaluate(() => sessionStorage.getItem("bh")); await pre.close();

  const ctx = await browser.newContext({ ...opts, recordVideo: { dir: home, size: { width: 1920, height: 1080 } } });
  await ctx.addInitScript((t) => sessionStorage.setItem("bh", t), storage);
  const t0 = Date.now(), page = await ctx.newPage();
  await page.goto(BASE + "/?lang=" + (S.lang || "ko"));
  await stage.init(page);
  const lead = (Date.now() - t0) / 1000 + 0.15;  // the page loading before the title card is cut off
  await stage.card(page, { ...S.intro, crew: Object.keys(S.agents) }, 300);
  await page.waitForSelector("#app:not([hidden])");
  await stage.camera(page, S.steps[0].shot); await sleep(1200);  // the card lifts on the first shot, already framed
  await stage.uncard(page);

  const say = async (text) => { await page.click("#say-text"); await page.type("#say-text", text, { delay: 20 }); await sleep(450); await page.press("#say-text", "Enter"); await page.mouse.move(4, 4); };
  // Real assistants poll: after the owner speaks, each one reads its inbox, so the read marks under the post are true.
  const everyoneReads = async () => {
    await sleep(700);
    for (const name of Object.keys(S.agents)) await api(tok[name], "GET", "/v1/inbox");
    await page.evaluate(() => refresh());
  };
  let channel = "general";
  for (const s of S.steps) {
    if (s.caption !== undefined) await stage.caption(page, s.caption);
    if (s.shot && !s.reply) { await stage.camera(page, s.shot); if (!s.who) await sleep(600); }
    if (s.reply) {                       // answer the decision from the queue, as the owner would
      await stage.camera(page, "queue"); await sleep(1100);
      await stage.press(page, "#queue li button"); await stage.camera(page, s.shot || "talk"); await sleep(1000);
      await say(s.text); await everyoneReads();
    } else if (s.type) {                 // the owner types in the composer on screen
      channel = s.channel || channel;
      await page.selectOption("#say-channel", channel); await page.selectOption("#say-to", s.to || "all");
      await say(s.text); await everyoneReads();
    } else if (s.who) {                  // an assistant posts through the API, like a real one would
      if (s.card) await api(tok[s.who], "POST", "/v1/card", s.card);  // e.g. its limit runs out
      const seen = (await api(tok[s.who], "GET", `/v1/channels/${s.channel || channel}/posts?limit=1`)).posts.at(-1)?.n ?? 0;
      await api(tok[s.who], "POST", `/v1/channels/${s.channel || channel}/posts`, { ...s, seen });
      await page.evaluate(() => refresh());  // the view polls every 15 s; a video cannot wait that long
    }
    await sleep(s.wait || 2500);
  }
  await stage.caption(page, ""); await stage.camera(page, "all"); await sleep(700);
  if (S.recap) await stage.card(page, { ...S.recap, fade: true }, S.recap.checks.length * 500 + 900);
  await stage.card(page, { ...S.outro, fade: true }, 2200);
  const video = page.video(); await ctx.close(); await browser.close(); server.kill();
  const webm = await video.path();
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-ss", lead.toFixed(2), "-i", webm, "-vf", "fade=t=in:st=0:d=0.3:color=0xeceae3",
    "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out]);
  fs.rmSync(home, { recursive: true, force: true });
  console.log("wrote", out);
})().catch((e) => { console.error(e); process.exit(1); });
