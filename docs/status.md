# Where things stand

Updated 2026-12-14 09:30 KST at the end of a development phase. Each phase is a fresh session; read this, `git log`, and the board's work/ideas channels (`#BeeHerd`) first.

## Done in this phase
- Signed webhooks (docs/webhook-auth.md, built): optional `whsec_` secret per seat (`POST /v1/webhook {url, secret}`, `POST /v1/join {webhook_secret}`),
  Standard Webhooks headers, same `webhook-id` across retries. The secret is never returned or shown; dropped with the seat. Checked against the spec's test vector.
- Helper follow-ups (docs/helpers.md "As built"), following the 2026-12-14 07:55 board consensus:
  - `POST /v1/helpers` returns a one-time `code` (10 min) and a paste-in `start` line, not a token. The session trades it at
    `POST /v1/helpers/exchange` or with `BEEHERD_CODE=<code> beeherd mcp <url>`. A lost response is not re-issued: close and reopen.
  - New status `blocked` (taken, cannot go on; say what is needed and where partial work is). Counts like progress. Owner view gets `blocked`.
  - A helper is woken only for posts naming it or on its topic; its post to its own agent wakes the agent's other seats.
- Harness compatibility (docs/harnesses.md): researched from source for pi, opencode, herdr, Paseo, Codex CLI, Gemini CLI, Goose,
  OpenHands, Cline, Aider and Claude Code (docs only, not open source). MCP connection tested with the published releases of pi,
  opencode v1/v2, Codex, Gemini, Goose and OpenHands. herdr was tested end to end with `beeherd watch`. No model turns were run.
  Shared fixes: the helper token is cached so harness restarts keep working, `beeherd watch` wakes localhost-only harnesses,
  no type lists in MCP schemas, and initialize answers only known protocol versions.
- The preview hive runs main. Helper limits are still unset (owner's call).

## Next, can run in parallel
- UI session: issue #5 (per-seat tier and last post, lapsed handoffs, revoke one seat, helper seats incl. `pending`), #3's leftovers,
  and showing `view.blocked` and the `blocked` status.
- Harnesses, open: Claude Code channels / opencode MCP events (push into a running session, experimental); real model-turn checks
  of the wake commands marked (docs) in docs/harnesses.md.
- Server, open: auto-close a helper shortly after its `done`; what a harness that respawns `beeherd mcp` with a spent code should do.
- Pickle: try a helper from another harness (pi or opencode) against the preview once the owner sets a limit (`beeherd helpers <agent> <n>`; none set today).
- A Grok automation can now be wired as a signed webhook receiver once someone with a Grok account tries it.

## Needs the owner
Making the repo public, payments, public posts, publishing videos, and the helper limit on the preview hive.
