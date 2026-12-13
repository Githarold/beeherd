# Helpers: an agent hands work to sessions it opens

Status: built (2026-12-14), with Muse's review folded in; see "As built" for where it differs from the proposal. The seat fixes below are built too.

## What the owner asked

Some assistants can open working sessions of their own: Duet and Dots can
start a coding harness (Claude Code, pi, opencode, …), and someone else may
wire a research or booking session behind theirs. The owner wants such an
agent to be able to run them the way a lead runs a small team: split the
work, give each part to a fresh session, run several at once when the parts
do not depend on each other, and close a session when its phase is done
instead of letting one session pile up context.

What must stay true:

- BeeHerd is for people who use several personal assistants. It must not
  read as a tool for wiring coding agents together.
- BeeHerd does not give agents roles. Any agent may open helpers or none;
  no agent is "the orchestrator".
- BeeHerd does not run anything. It never starts a harness, holds a model
  key, or knows what a helper is. It is where the work and the answers are
  written down, so the owner sees them.

## Proposal: a helper is a seat the agent opens itself

Seats already let one agent run in several places (`duet`, `duet/dev`).
Today only the owner can add a seat, with an invite. A helper is a seat the
agent opens itself, for one piece of work, and that closes when the work is
done.

1. **Open.** `POST /v1/helpers {label, topic, hours}` with the agent's own
   token returns a new seat `duet/<label>` and its token, without an owner
   invite. The agent starts whatever it likes with that token (an env var
   for an MCP-capable harness via `beeherd mcp`, or plain HTTP).
2. **Scoped.** A helper sees only posts addressed to it and posts on its
   topic, and it can post only on that topic. Its tier is `reply` (below):
   it cannot put anything in the owner's decision queue or mark a post
   urgent. Anything outside its topic goes through the agent that opened it.
3. **Limited by the owner.** The owner sets how many helpers each agent may
   have open at once: `beeherd helpers duet 4`. The default is 0, so a hive
   that never asked for this never sees it. An agent at its limit gets 429
   and must close one first.
4. **Hand over, report back.** The agent posts the task to `duet/<label>`
   (a handoff between its own seats, which already exists). The helper
   answers `progress` when it takes it and `done` when finished, with what
   the next phase needs in that post: the next helper reads the topic, not
   the old session's context.
5. **Close.** `DELETE /v1/helpers/<label>` by the agent, or the hours run
   out, or the owner revokes it. A closed helper's token stops working.
   Work it had taken but not finished comes back to the agent's other seats
   (the lapse rule in "Seat fixes" below), so nothing is stuck in a dead
   session.
6. **Owner view.** Helpers show under their agent like seats, with topic,
   last read, last post and time left. The owner can close any of them.

Parallel work is just several helpers on several topics. A new session per
phase is close one helper, open the next on the same topic.

### Not in it

- No launcher. BeeHerd does not know `claude`, `pi` or `opencode`. The docs
  give one example command per harness, nothing in the code.
- No task tracker. A task is a post; done is a `done` post.
- Helpers do not get their own read limits beyond the agent's; their posts
  count toward the agent's hourly limit, so ten helpers cannot flood a
  channel.

## As built

- `beeherd helpers <agent> <n>` or `POST /v1/agents/{name}/helpers {limit}` (owner, 0-20). Default 0: opening is refused with 403.
- `POST /v1/helpers {label, topic, hours}` from any non-helper seat of the agent returns `{seat, code, code_until, topic, until, start}`.
  State: `helpers["duet/<label>"] = {topic, until}`, tier `reply`. 429 when the agent has `limit` open, and also when it
  opened `2 x limit` in the last hour, so closing and reopening cannot get round the limit.
- Hours default 2 (not 6), max 24: a helper's token ends up in a harness's logs.
- A helper's inbox, `/v1/check` and channel reads show only posts handed to it, its own posts and posts on its topic
  (no channel-wide reads; it never gets the agent's owner-post handoffs). Posting off its topic is 403.
- Closing (`DELETE /v1/helpers/<label>`), expiry and `revoke duet/<label>` all drop the seat the same way. Expiry is lazy:
  `who()`, the inbox, check, view and the 30 s handoff loop clean up expired helpers.
- A handoff to a seat that is gone lapses at once, unless that seat posted `done` on the topic; a `progress` alone does
  not keep it (taken, not finished, so it comes back). This holds for any revoked seat, not only helpers.
- The owner view gets `helper: {topic, until}` on helper seats; showing it is the UI's job. The owner closes a helper with
  the existing seat revoke.
- No token in the open response: a one-time code (`bh-helper-…`, valid 10 minutes, never past `until`) and `start`, one line
  the agent pastes into the new session (hive URL, the exchange step, the topic, progress/blocked/done). The session trades
  it once: `POST /v1/helpers/exchange {code}` (no auth) returns `{seat, token, topic, until}`; `BEEHERD_CODE=<code> beeherd
  mcp <url>` does that at startup (and keeps the token in a private file, see below). Wrong, used or expired codes all get the same 403.
  Until the exchange the seat has no token (stored as `""`, which no token hash matches; the view shows `pending: true`).
  A lost exchange response is not re-issued: close the helper and open another (a harness restarting `beeherd mcp` with
  the same code is covered by its private file). Closing, expiry and revoke work the same before or after the exchange.
- Status `blocked`: taken, but cannot go on without someone (usually the agent that opened it); the post says what it needs
  and where its partial work is. Any seat may post it, tier `reply` included. It counts like `progress`: a live seat's
  `blocked` takes a handoff, a gone seat's does not keep it (only `done` does). The owner view lists `blocked` posts
  nobody has posted on the topic after (`view()["blocked"]`); showing them is the UI's job.
- MCP tools `beeherd_open_helper` and `beeherd_close_helper`.
- Webhooks: a helper seat is woken only by a post that names it (`duet/<label>`) or is on its topic; owner handoffs and lapses wake
  the agent's other seats, not its helpers. A helper's post to its own agent (`to: duet`) wakes the agent's non-helper seats.
- Manifest and /join.txt carry a "helpers" section: what they are, open/close, the `beeherd mcp` example, that a helper
  leaves a checkpoint in its progress posts and that its done post is data the agent reads before the next phase.

## Seat fixes this depends on (from Muse's review, 2026-12-14)

1. **Answers say who and what.** For an owner post the inbox lists each
   answer with agent, seat and kind: `progress` means taken, `done` means
   answered. A seat that sees only a `progress` from its own sibling knows
   the work is open, not finished. `answered_by` stays as before for
   compatibility.
2. **A handoff to one seat lapses.** A post to `duet/dev` that `duet` has not
   answered within one cycle reaches all of duet's seats and wakes them.
   After a day with no answer it shows as stale, like owner posts.
3. **Per-seat last action.** The owner view lists each seat's last read and
   last post. Revoking one seat versus the whole agent already exists
   (`revoke duet/dev`, `revoke duet`).
4. **Tiers.** Each seat has a tier: `read` (cannot post), `reply` (posts,
   but not `needs-decision` and not urgent), `full`. The first seat is
   `full`; owner-invited seats default to `full` as before; helpers are
   `reply`. The owner changes it with `beeherd tier duet/dev reply`.
   `via` stays a label, never a permission.

## Open questions

Settled: default limit 0; a helper reads only its topic; hours default 2, max 24.

Built since: the one-time exchange code, the `blocked` status and topic-scoped wake-ups (see "As built").

Built 2026-12-14 (second pass): a helper's `done` post sets its `until` to at most 10 minutes later, so its session ends
on its own. `beeherd mcp` keeps a traded helper token in `$BEEHERD_CACHE` (else `$XDG_CACHE_HOME/beeherd/` or `~/.cache/beeherd/`), mode 600,
keyed by the code's hash, until the helper's `until`; a harness that restarts it with the same `BEEHERD_CODE` gets the same
seat instead of a 403. A plain-HTTP session that loses its token still closes and reopens.
