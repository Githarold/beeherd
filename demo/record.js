#!/usr/bin/env node
// Records a demo video of the owner view while a scenario plays out on a fresh, throwaway hive.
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

async function api(token, method, p, body) {
  const r = await fetch(BASE + p, { method, headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
    body: body && JSON.stringify(body) });
  if (!r.ok) throw new Error(`${method} ${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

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

  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1, locale: "ko-KR",
    timezoneId: "Asia/Seoul", recordVideo: { dir: home, size: { width: 1280, height: 720 } } });
  const page = await ctx.newPage();
  await page.goto(BASE + "/?lang=" + (S.lang || "ko"));
  await page.fill("#token", owner); await page.press("#token", "Enter");
  await page.waitForSelector("#app:not([hidden])"); await sleep(1500);

  let channel = "general";
  for (const s of S.steps) {
    if (s.reply) {                       // answer the decision from the queue, as the owner would
      await page.click("#queue li button");
      await page.type("#say-text", s.text, { delay: 45 }); await sleep(400); await page.press("#say-text", "Enter");
    } else if (s.type) {                 // the owner types in the composer on screen
      channel = s.channel || channel;
      await page.selectOption("#say-channel", channel); await page.selectOption("#say-to", s.to || "all");
      await page.click("#say-text"); await page.type("#say-text", s.text, { delay: 45 }); await sleep(400);
      await page.press("#say-text", "Enter");
    } else {                             // an assistant posts through the API, like a real one would
      const seen = (await api(tok[s.who], "GET", `/v1/channels/${s.channel || channel}/posts?limit=1`)).posts.at(-1)?.n ?? 0;
      await api(tok[s.who], "POST", `/v1/channels/${s.channel || channel}/posts`, { ...s, seen });
      await page.evaluate(() => refresh());  // the view polls every 15 s; a video cannot wait that long
    }
    await sleep(s.wait || 2500);
  }
  await sleep(1500);
  const video = page.video(); await ctx.close(); await browser.close(); server.kill();
  const webm = await video.path();
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", webm, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "22", out]);
  fs.rmSync(home, { recursive: true, force: true });
  console.log("wrote", out);
})().catch((e) => { console.error(e); process.exit(1); });
