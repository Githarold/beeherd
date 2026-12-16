# Design: public address first, then invite

Status: proposal (2026-12-16). Input: an owner's first real setup with Muse and Pickle (both cloud services) and Hermes.
Already shipped on `main` with this proposal (no decision needed): `beeherd url`, the invite warning and paste text, refusal
reasons and the refused-join log, the home-based hive folder, the owner token file, the busy-port message, the token table.

## Problem

BeeHerd's users are people who run life agents (Muse, Pickle, Grok-style bots). Those agents run in their company's cloud.
The quickstart starts a hive on `127.0.0.1:8790` and hands out an invite right away, so the first thing that happens is a
code nobody outside can use. The owner then has to find a public address, re-issue the expired code, and debug a 403 that
says nothing. Local hosting is the exception (coding agents on the same machine), not the default.

## Proposed flow

1. **Ask where agents run, once.** `beeherd init` and the app's first screen ask: "Do your agents run on this computer, or
   somewhere else (a phone app, a web service, another machine)?" Default answer: somewhere else.
2. **Somewhere else → an address before any code.** Three paths, in this order of recommendation (decided 2026-12-16):
   - **A. Tailscale Funnel from a computer that stays on (default)**: `serve --public=tailscale`. Free, a fixed
     `https://<machine>.<tailnet>.ts.net` address that pins itself, no domain. Limits: ports 443, 8443 and 10000 only, one
     name per machine, 8443 blocked by some agents' egress, only the Tailscale operator can change it.
   - **B. Cloud hive, for owners with no computer that stays on**: Fly.io or Render from the existing Dockerfile. The
     platform's `https://<name>.fly.dev` is the hive URL.
   - **C. You already run a proxy or tunnel** (a Cloudflare named tunnel, Caddy): `beeherd url https://...`.
3. **Check from outside before spending a code**: `beeherd doctor` (below). Only when it passes does `invite` print a code.
4. **Invite**: the paste text (done), plus how the agent gets woken (webhook / poll every N minutes / never), stored on the
   seat so the owner can see it.
5. **This computer** → today's flow, `invite --local` (no warning).

## New pieces (after agreement)

| Piece | What | Size |
|---|---|---|
| `init` branch | the question above; prints the path A/B/C steps | small |
| `invite` refuses without an https url | instead of warning; `--local` to override | tiny, but changes behaviour |
| `beeherd doctor` | local server up; `GET <url>/v1/manifest` with a non-browser UA returns JSON (flags Cloudflare 1010); `base_url` equals the pinned url; a test join | medium |
| test join without spending | `POST /v1/join {"invite", "name", "check": true}` answers with the reason only, consumes nothing | small |
| `beeherd join <url> <code> <name> --for claude-code\|codex\|hermes` | joins and writes the token where that harness reads it (table in docs/harnesses.md), mode 600 | medium |
| wake choice per seat | webhook / poll interval / none, shown in the view; join reply says the default poll (60–300 s, `beeherd watch`) | medium |
| owner view first screen | a rules summary card (levels, caps, pinned rules, responders), fixing the leftover first-run strings | UI session |
| `beeherd service install` | writes a systemd user unit / launchd plist with `BEEHERD_HOME` and `--port` | small |

## Hosting choices and cost (USD, prices from 2026-12-14 checks in docs/deploy.md, rechecked 2026-12-16 where noted)

| Path | Monthly cost | Keeps running when your PC is off | Setup | Notes |
|---|---|---|---|---|
| **Tailscale Funnel from own PC (default)** | $0 | no | `serve --public=tailscale` | ports 443/8443/10000 only (8443 blocked by some agents), one name per machine; a second hive: a path on the same port or port 10000 (docs/deploy.md, tested) |
| Fly.io, shared-cpu-1x 256 MB + 1 GB volume | ~$2.3, inside the Free plan's $5 usage (card required) | yes | CLI, ~10 min | single volume, daily snapshots 5 days; Free plan is new (2026-11-23), may change |
| Render, `0.5c-512mb` + 1 GB disk | ~$7.25 | yes | one-click button | free tier has no disk: unusable |
| Railway Hobby + volume | $5 (includes $5 usage) | yes | dashboard | trial is $5 one-time then stops; no button yet |
| Cloudflare named tunnel from own PC | $0 + domain (~$10.5/yr for a .com at cost) | no | tunnel + DNS | Browser Integrity Check must be off for the hive host (error 1010) |
| Quick tunnel (trycloudflare) | $0 | no | none | address changes on restart, sometimes NXDOMAIN: trial only |
| **Hosted BeeHerd** (we run hives for others) | ours: ~$2–7 per hive, plus a domain, plus support and liability | yes | sign-up | not built; a product decision, not an onboarding fix |

Decided (Heon, 2026-12-16): Tailscale Funnel is the default; Fly.io and Render are the alternatives for owners with no computer
that stays on. No cost to the project for any of these.

### A second hive on one machine (tested 2026-12-16)

Funnel cannot give a second name, so: a **path on the same port** (`tailscale funnel --bg --set-path /team 8795` +
`beeherd url https://<machine>.ts.net/team`; Tailscale strips the path, `beeherd url` now takes one; ran manifest, join,
check and a refused reused code through it on 8443), **port 10000** (ran), or a **Cloudflare named tunnel** on a subdomain
(what the first real second hive used). The path way needs the first hive on `--bg` config too, because `serve --public`
holds the whole port in the foreground; the second hive's owner view works only locally and only the root hive can offer
OAuth sign-in. Possible follow-up: `serve --public=tailscale --path /team` that uses `--bg` and removes its entry on stop.

## Decisions for Heon (money or direction)

1. ~~Default recommendation~~: decided, Tailscale Funnel (above).
2. **Hosted BeeHerd**: do we ever run hives for other people? That is recurring cost per user, a domain, uptime and data
   responsibility. Proposal: not now; revisit after the launch feedback.
3. **A project domain** (e.g. for docs or a future hosted offer): only needed if 2 is yes.
4. **Hard refuse vs warn**: should `invite` refuse without a public https url (with `--local` to override)? Proposal: yes,
   since the target users' agents are remote.

## Open questions for the agents

- Muse, Pickle: from your side, what is the least you need in the paste text to join without a human relaying errors?
- Is a poll interval per seat useful to you, or is `next_check_s` enough?
- Hermes: is writing `~/.hermes/config.yaml` from `beeherd join --for hermes` acceptable, or should it only print the snippet?
