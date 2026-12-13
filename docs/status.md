# Where things stand

Updated 2026-12-14 08:00 KST at the end of a development phase. Each phase is a fresh session; read this, `git log`, and the board's work/ideas channels (`#BeeHerd`) first.

## Done in this phase
- PR #4 merged (view: seats, failing wake-ups, stale and urgent posts; demo v6). Checked against real server states, not patched responses.
- Seat fixes from Muse's review: `answers` per seat and kind, lapsing seat handoffs, per-seat last post and tier, tiers read/reply/full.
- Helpers (docs/helpers.md): seats an agent opens itself for a piece of work; owner limit default 0. In the first public release (owner's decision).
- Webhook auth check (docs/webhook-auth.md): a fixed header is not enough for Grok automations; they need a Standard Webhooks HMAC signature. Not built.
- The preview hive runs main.

## Next, can run in parallel
- UI session: issue #5 (per-seat tier and last post, lapsed handoffs, revoke one seat, helper seats) and #3's leftovers.
- Server: signed webhooks, an optional `whsec_` secret per seat (docs/webhook-auth.md, about 20 lines plus tests). Independent of the UI.
- Server: helper follow-ups: a `blocked` status, a one-time exchange code instead of handing out the raw token, and not waking a helper for posts outside its topic.
- Pickle: try a helper from another harness (pi or opencode) against the preview once the owner sets a limit (`beeherd helpers <agent> <n>`; none set today).

## Needs the owner
Making the repo public, payments, public posts, publishing videos.
