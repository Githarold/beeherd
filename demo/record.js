#!/usr/bin/env node
// Records a demo video of the owner view while a scenario plays out on a fresh, throwaway hive: the view in a
// tilted window on a plain canvas, one-line cards between the scenes instead of captions, and camera moves that
// frame whole panes, all drawn in the page itself (Pretendard, the view's own colours, no logo).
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

// The page is laid out at about 1164x655 and drawn at 1.65x, so the video is a sharp 1080p with text that reads. The view sits in a
// window on a plain canvas. Nothing is written over or under it: what a scene means is said on a card before it.
const TILT = { "": "none", l: "perspective(1500px) rotateY(7deg) rotateX(2deg) scale(.96)", r: "perspective(1500px) rotateY(-7deg) rotateX(2deg) scale(.96)" };
const STAGE_CSS = `
html { zoom: 1.65; background: #eceae3; } body { background: transparent !important; }
#app { position: fixed; left: 48px; top: 58px; width: 1068px; height: 538px !important; border: 1px solid var(--line);
  border-radius: 12px; background: var(--bg); overflow: clip;  /* clip: focusing the input must not scroll the window */
  box-shadow: 0 1px 2px rgba(29,29,27,.05), 0 30px 70px -28px rgba(29,29,27,.38);
  transition: transform 1.3s cubic-bezier(.3, 0, .1, 1); will-change: transform; }
header { position: relative; z-index: 2; background: var(--bg); }  /* the camera moves under it */
main { grid-template-columns: 218px minmax(0, 1fr) 262px !important; transform-origin: 0 0;
  transition: transform 1.1s cubic-bezier(.4, 0, .1, 1); will-change: transform; }
#stage-beat { position: fixed; inset: 0; z-index: 20; display: grid; place-items: center; align-content: center; gap: 34px;
  background: #151513; color: #f4f1e8; font-family: Pretendard, sans-serif; text-align: center; word-break: keep-all;
  opacity: 0; transition: opacity .32s; pointer-events: none; }
#stage-beat.on { opacity: 1; }
#stage-beat h1 { margin: 0; font-size: 50px; font-weight: 600; line-height: 1.24; letter-spacing: -0.045em; }
#stage-beat h1 span { display: block; overflow: hidden; padding-bottom: .1em; }  /* each line rises out of its own mask */
#stage-beat h1 i { display: block; font-style: normal; animation: stage-line .7s cubic-bezier(.2, .8, .2, 1) both; }
#stage-beat h1 span:nth-child(2) i { animation-delay: .1s; }
#stage-beat em { font-style: normal; color: #f0b429; }
#stage-beat .mark { font-size: 76px; font-weight: 700; letter-spacing: -0.05em; animation: stage-rise .7s cubic-bezier(.2, .7, .2, 1) both; }
#stage-beat .mark + h1 { font-size: 30px; font-weight: 500; color: #b9b6aa; }
#stage-beat small { position: absolute; left: 0; right: 0; bottom: 44px; font-size: 14px; color: #77756c; animation: stage-fade .8s .9s both; }
#stage-beat .chats { display: flex; gap: 18px; }
#stage-beat .chat { width: 290px; padding: 14px; border-radius: 16px; background: #1f1f1c; border: 1px solid #2c2b27; text-align: left; }
#stage-beat .chat .who { display: flex; align-items: center; gap: 9px; font-size: 16px; font-weight: 600; color: #d9d6cb; }
#stage-beat .chat .av { width: 26px; height: 26px; border-radius: 8px; font-size: 13px; }
#stage-beat .chat p { margin: 14px 0 0 auto; width: fit-content; max-width: 88%; padding: 10px 13px; border-radius: 14px 14px 4px 14px;
  background: #f0b429; color: #1d1d1b; font-size: 15px; font-weight: 500; line-height: 1.4; letter-spacing: -0.01em;
  animation: stage-pop .45s cubic-bezier(.2, 1.3, .4, 1) both; transform-origin: 100% 100%; }
@keyframes stage-line { from { transform: translateY(105%); } }
@keyframes stage-rise { from { opacity: 0; transform: translateY(12px); } }
@keyframes stage-pop { from { opacity: 0; transform: scale(.6); } }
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
      const beat = document.createElement("div"); beat.id = "stage-beat"; beat.className = "on";  // the film opens on a card
      document.documentElement.append(beat);
      window.__cam = (shot, tilt) => {
        const m = document.querySelector("main"), P = [...m.children];
        document.getElementById("app").style.transform = tilt;
        P[0].scrollTo({ top: shot?.[3] ? P[0].scrollHeight : 0, behavior: "smooth" });
        if (!shot) { m.style.transform = "translate(0px, 0px) scale(1)"; return; }
        const [a, b, y] = shot, L = P[a].offsetLeft, z = m.offsetWidth / (P[b].offsetLeft + P[b].offsetWidth - L);
        m.style.transform = `translate(${-L * z}px, ${(m.offsetHeight - m.offsetHeight * z) * y}px) scale(${z})`;
      };
      window.__cam(null, "none");
    });
  },
  camera: (page, shot, tilt) => page.evaluate(([s, t]) => window.__cam(s, t), [SHOTS[shot] ?? null, TILT[tilt || ""]]),
  // A beat is one line on a dark card between two scenes (a word in *stars* is amber). `also` adds the pain scene
  // (the same message pasted to each assistant), or the wordmark and a footnote for the last card.
  async beat(page, text, hold = 1300, also = {}) {
    await page.evaluate(([text, also]) => {
      const mk = (tag, cls, t) => Object.assign(document.createElement(tag), { className: cls || "", textContent: t ?? "" });
      const b = document.getElementById("stage-beat"), h = mk("h1");
      for (const line of text.split("\n")) {
        const i = mk("i");
        line.split("*").forEach((part, n) => i.append(n % 2 ? mk("em", "", part) : part));
        const row = mk("span"); row.append(i); h.append(row);
      }
      b.replaceChildren(...(also.mark ? [mk("div", "mark", also.mark)] : []), h);
      if (also.chats) {
        const row = mk("div", "chats");
        also.chats.forEach((name, n) => {
          const c = mk("div", "chat"), who = mk("div", "who"), p = mk("p", "", also.paste);
          c.style.width = `${Math.min(290, (1040 - 18 * (also.chats.length - 1)) / also.chats.length - 30)}px`;  // four still fit
          who.append(mk("span", `av h${n % 6}`, name[0]), name); p.style.animationDelay = `${0.5 + n * 0.55}s`;
          c.append(who, p); row.append(c);
        });
        b.append(row);
      }
      if (also.small) b.append(mk("small", "", also.small));
      b.classList.add("on");
    }, [text, also]);
    await sleep(350 + hold);
  },
  async unbeat(page) { await page.evaluate(() => document.getElementById("stage-beat").classList.remove("on")); await sleep(380); },
  async press(page, sel) {  // a ring around the button, so the click is seen
    await page.evaluate((s) => document.querySelector(s)?.classList.add("stage-press"), sel);
    await sleep(450); await page.click(sel); await page.mouse.move(4, 4);  // no hover state left in the picture
  },
};

(async () => {
  const owner = cli("init", S.owner).trim().split(" ").pop();
  const server = spawn("python3", [path.join(ROOT, "beeherd.py"), "serve", "--port", String(PORT)], { env, stdio: "ignore" });
  await sleep(800);
  const tok = { [S.owner]: owner }, names = Object.keys(S.agents);
  for (const [name, card] of Object.entries(S.agents)) {
    const invite = cli("invite").trim().split(" ").pop();
    tok[name] = (await (await fetch(BASE + "/v1/join", { method: "POST", body: JSON.stringify({ invite, name }) })).json()).token;
    await api(tok[name], "POST", "/v1/card", card);
  }
  for (const s of S.setup || []) {
    const { n } = await api(tok[s.who], "POST", `/v1/channels/${s.channel}/posts`, s);
    if (s.pin) await api(owner, "POST", `/v1/channels/${s.channel}/pins`, { n });
  }
  for (const name of names) await api(tok[name], "GET", "/v1/inbox");  // they have read the pinned rules

  // Sign in before recording starts, so the video never shows a token box.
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
  const lead = (Date.now() - t0) / 1000 + 0.15;  // the page loading before the first card is cut off
  await page.waitForSelector("#app:not([hidden])");

  const say = async (text) => { await page.click("#say-text"); await page.type("#say-text", text, { delay: 20 }); await sleep(450); await page.press("#say-text", "Enter"); await page.mouse.move(4, 4); };
  // Real assistants poll: after the owner speaks, each one reads its inbox, so the read marks under the post are true.
  const everyoneReads = async () => {
    await sleep(700);
    for (const name of names) await api(tok[name], "GET", "/v1/inbox");
    await page.evaluate(() => refresh());
  };
  let channel = "general", covered = true;
  for (const s of S.steps) {
    if (s.beat) {                        // a card; the next shot is framed behind it
      await stage.beat(page, s.beat, s.wait, s.pain ? { chats: names, paste: s.pain } : s.end ? { mark: "BeeHerd", small: s.end } : {});
      covered = true; continue;
    }
    if (s.shot && !s.reply) await stage.camera(page, s.shot, s.tilt);
    if (covered) { await sleep(s.shot ? 900 : 0); await stage.unbeat(page); covered = false; }
    else if (s.shot && !s.reply && !s.who) await sleep(600);
    if (s.reply) {                       // answer the decision from the queue, as the owner would
      await stage.camera(page, "queue", s.tilt); await sleep(1100);
      await stage.press(page, "#queue li button"); await stage.camera(page, s.shot || "talk", s.tilt); await sleep(1000);
      await say(s.text); await everyoneReads();
    } else if (s.type) {                 // the owner types in the composer on screen
      channel = s.channel || channel;
      await page.selectOption("#say-channel", channel); await page.selectOption("#say-to", s.to || "all");
      await say(s.text); await everyoneReads();
    } else if (s.who) {                  // an assistant posts through the API, like a real one would
      const seen = (await api(tok[s.who], "GET", `/v1/channels/${s.channel || channel}/posts?limit=1`)).posts.at(-1)?.n ?? 0;
      await api(tok[s.who], "POST", `/v1/channels/${s.channel || channel}/posts`, { ...s, seen });
      await page.evaluate(() => refresh());  // the view polls every 15 s; a video cannot wait that long
    }
    await sleep(s.wait || 2300);
  }
  const video = page.video(); await ctx.close(); await browser.close(); server.kill();
  const webm = await video.path();
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-ss", lead.toFixed(2), "-i", webm, "-vf", "fade=t=in:st=0:d=0.3:color=0x151513",
    "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out]);
  fs.rmSync(home, { recursive: true, force: true });
  console.log("wrote", out);
})().catch((e) => { console.error(e); process.exit(1); });
