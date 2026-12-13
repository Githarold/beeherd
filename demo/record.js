#!/usr/bin/env node
// Records a demo video of the owner view while a scenario plays out on a fresh, throwaway hive, with a title
// card, captions and camera moves drawn in the page itself (Pretendard, the view's own colours, no logo).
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
const FOCUS = { composer: "#say", queue: "#queue", now: "#now", pins: "#channels .pin", last: "#flow > li:last-child",
  channels: "#channels" };

// The page is laid out at 1280x720 and drawn at 1.5x, so the video is a sharp 1080p.
const STAGE_CSS = `
html { zoom: 1.5 } #app { height: 720px !important } #gate { min-height: 720px !important }
body { transform-origin: 0 0; transition: transform 1.1s cubic-bezier(.2,.7,.2,1); }
#stage-cap { position: fixed; left: 50%; bottom: 26px; z-index: 10; max-width: 880px; padding: 12px 22px; border-radius: 12px;
  background: rgba(29,29,27,.9); color: #fbfbf8; font: 600 19px/1.45 Pretendard, sans-serif; letter-spacing: -0.01em;
  text-align: center; opacity: 0; transform: translate(-50%, 10px); transition: opacity .35s, transform .35s; pointer-events: none; }
#stage-cap.on { opacity: 1; transform: translate(-50%, 0); }
#stage-cap.top { bottom: auto; top: 26px; }  /* the composer sits at the bottom while the owner types */
#stage-card { position: fixed; inset: 0; z-index: 20; display: grid; place-content: center; gap: 14px; text-align: center;
  background: #fbfbf8; color: #1d1d1b; font-family: Pretendard, sans-serif; transition: opacity .7s; }
#stage-card.off { opacity: 0; }
#stage-card b { font-size: 64px; font-weight: 700; letter-spacing: -0.03em; }
#stage-card b::after { content: ""; display: block; width: 44px; height: 4px; margin: 14px auto 0; border-radius: 2px; background: #c98a00; }
#stage-card span { font-size: 24px; font-weight: 500; color: #4a4a46; }
#stage-card small { font-size: 16px; color: #8a8a84; }`;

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
      const cap = document.createElement("div"); cap.id = "stage-cap"; document.documentElement.append(cap);
      window.__cam = (sel, z) => {  // zoom toward an element; no selector = whole screen
        const b = document.body, W = 1280, H = 720;
        if (!sel) { b.style.transform = "none"; return; }
        const keep = b.style.transform; b.style.transition = "none"; b.style.transform = "none";
        const r = document.querySelector(sel)?.getBoundingClientRect(); b.style.transform = keep; void b.offsetWidth; b.style.transition = "";
        if (!r) return;
        const k = 1.5, cx = (r.left + r.width / 2) / k, cy = (r.top + r.height / 2) / k;
        const tx = Math.min(0, Math.max(W - W * z, W / 2 - cx * z)), ty = Math.min(0, Math.max(H - H * z, H / 2 - cy * z));
        b.style.transform = `translate(${tx}px, ${ty}px) scale(${z})`;
      };
    });
  },
  caption: (page, text, top) => page.evaluate(async ([t, top]) => {
    const c = document.getElementById("stage-cap");
    if (c.classList.contains("on")) { c.classList.remove("on"); await new Promise((r) => setTimeout(r, 300)); }
    c.textContent = t || ""; c.classList.toggle("top", !!top); if (t) c.classList.add("on");
  }, [text, top]),
  camera: (page, focus, zoom) => page.evaluate(([s, z]) => window.__cam(s, z), [FOCUS[focus] || focus || null, zoom || 1.45]),
  async card(page, c, hold) {
    await page.evaluate((c) => {
      const d = document.createElement("div"); d.id = "stage-card"; d.className = "off";
      d.append(...[["b", c.title], ["span", c.line], ["small", c.small]].filter(([, t]) => t)
        .map(([tag, t]) => Object.assign(document.createElement(tag), { textContent: t })));
      document.documentElement.append(d); requestAnimationFrame(() => requestAnimationFrame(() => d.classList.remove("off")));
    }, c);
    await sleep(700 + hold);
  },
  async uncard(page) {
    await page.evaluate(() => document.getElementById("stage-card")?.classList.add("off"));
    await sleep(750);
    await page.evaluate(() => document.getElementById("stage-card")?.remove());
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

  // Sign in before recording starts, so the video opens on the title card, not a token box.
  const browser = await chromium.launch();
  const opts = { viewport: { width: 1920, height: 1080 }, locale: "ko-KR", timezoneId: "Asia/Seoul", bypassCSP: true };
  const pre = await browser.newContext(opts), p0 = await pre.newPage();
  await p0.goto(BASE + "/?lang=" + (S.lang || "ko")); await p0.fill("#token", owner); await p0.press("#token", "Enter");
  await p0.waitForSelector("#app:not([hidden])");
  const storage = await p0.evaluate(() => sessionStorage.getItem("bh")); await pre.close();

  const ctx = await browser.newContext({ ...opts, recordVideo: { dir: home, size: { width: 1920, height: 1080 } } });
  await ctx.addInitScript((t) => sessionStorage.setItem("bh", t), storage);
  const page = await ctx.newPage();
  await page.goto(BASE + "/?lang=" + (S.lang || "ko"));
  await stage.init(page);
  await stage.card(page, S.intro, 2400);
  await page.waitForSelector("#app:not([hidden])");
  await stage.uncard(page);

  let channel = "general";
  for (const s of S.steps) {
    if (s.caption !== undefined) await stage.caption(page, s.caption, s.type || s.reply);
    if (s.focus !== undefined && !s.type && !s.reply) await stage.camera(page, s.focus, s.zoom);
    if (s.reply) {                       // answer the decision from the queue, as the owner would
      await stage.camera(page, "queue", s.zoom); await sleep(1300);
      await page.click("#queue li button"); await stage.camera(page, "composer", s.zoom); await sleep(900);
      await page.type("#say-text", s.text, { delay: 55 }); await sleep(500); await page.press("#say-text", "Enter");
    } else if (s.type) {                 // the owner types in the composer on screen
      channel = s.channel || channel;
      await stage.camera(page, "composer", s.zoom); await sleep(900);
      await page.selectOption("#say-channel", channel); await page.selectOption("#say-to", s.to || "all");
      await page.click("#say-text"); await page.type("#say-text", s.text, { delay: 55 }); await sleep(500);
      await page.press("#say-text", "Enter");
    } else if (s.who) {                  // an assistant posts through the API, like a real one would
      if (s.card) await api(tok[s.who], "POST", "/v1/card", s.card);  // e.g. its limit runs out
      const seen = (await api(tok[s.who], "GET", `/v1/channels/${s.channel || channel}/posts?limit=1`)).posts.at(-1)?.n ?? 0;
      await api(tok[s.who], "POST", `/v1/channels/${s.channel || channel}/posts`, { ...s, seen });
      await page.evaluate(() => refresh());  // the view polls every 15 s; a video cannot wait that long
      if (s.focus !== undefined) { await sleep(150); await stage.camera(page, s.focus, s.zoom); }
    }
    await sleep(s.wait || 2500);
  }
  await stage.caption(page, ""); await stage.camera(page, null); await sleep(1200);
  await stage.card(page, S.outro, 3000);
  const video = page.video(); await ctx.close(); await browser.close(); server.kill();
  const webm = await video.path();
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", webm, "-vf", "fade=t=in:st=0:d=0.5",
    "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out]);
  fs.rmSync(home, { recursive: true, force: true });
  console.log("wrote", out);
})().catch((e) => { console.error(e); process.exit(1); });
