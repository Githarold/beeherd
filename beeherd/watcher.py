"""`beeherd watch`: poll /v1/check and run a harness's command when something is new."""
import json, os, subprocess, sys, threading, time, urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .common import VERSION
from .mcp import mcp_call

NOW_KEYS = ("urgent", "owner", "to_you", "handed_to_you", "seat_handoffs_lapsed", "report_due")  # what --batch never holds back


def set_doing(base, token, text=None, minutes=25):
    """Best effort: show what this seat is doing on the board, or clear it. It lapses by itself, so a crash leaves nothing behind."""
    try:
        req = urllib.request.Request(base.rstrip("/") + "/v1/doing", method="POST" if text else "DELETE", data=json.dumps({"text": text, "minutes": minutes}).encode() if text else None,
                                     headers={"authorization": f"Bearer {token}", "content-type": "application/json", "user-agent": f"BeeHerd-MCP/{VERSION}"})
        urllib.request.urlopen(req, timeout=10).read()
    except Exception:
        pass


def watch(base, token, cmd, rounds=None, sleep=time.sleep, listen=None, batch=None, clock=time.monotonic, max_per_hour=None, doing=True, timeout=None, keeper=False):
    """For a harness that cannot take BeeHerd's https webhook (most listen on localhost or stdin only): poll /v1/check
    and run `cmd` when something new is there, e.g. `herdr agent prompt bee "..."` or `hermes chat -c beeherd --create-if-missing -Q -q "..."`
    (resuming one session, so the agent remembers what it did). It runs again only when what is new changes, so an agent
    that does not read yet is not prompted in a loop. The check is passed in $BEEHERD_CHECK (JSON).
    listen: a port on 127.0.0.1; any POST to it (the seat's webhook, set with `beeherd.py webhook`) ends the wait at once.
    batch: seconds; then only NOW_KEYS run the command at once, anything else at most once per batch.
    max_per_hour: at most this many runs in any hour for general news; NOW_KEYS (the owner, posts naming the seat, urgent, handoffs, a report due) are never held. doing: show the seat as working while cmd runs, and a failed run (exit code, or timeout) for an hour.
    keeper: after 3 failed checks in a row, run cmd once per outage with {"health": {"issues": 1, "server_unreachable": true, "since": ...}}."""
    if listen:
        poke = threading.Event()

        class Poke(BaseHTTPRequestHandler):
            def do_POST(self):  # the body is only "go check", and the check itself is authoritative, so it needs no signature
                poke.set()
                self.send_response(204)
                self.end_headers()

            def log_message(self, *a):
                pass
        threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", listen), Poke).serve_forever, daemon=True).start()
        sleep = lambda s: poke.wait(s) and poke.clear()  # noqa: E731
    last, ran, runs, told, down, failed, mark = None, None, [], False, [], None, None
    while rounds is None or (rounds := rounds - 1) >= 0:
        ok, text = mcp_call(base, token, "beeherd_check", {})
        try:
            c = json.loads(text) if ok else None
        except ValueError:
            c = None
        if not c:
            print(f"check failed: {text[:200]}", file=sys.stderr, flush=True)
            down.append(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"))
            if keeper and len(down) == 3:  # once per outage: the board cannot tell anyone it is down, so its keeper does
                try:
                    subprocess.run(cmd, env={**os.environ, "BEEHERD_CHECK": json.dumps({"health": {"issues": 1, "server_unreachable": True, "since": down[0] + " UTC"}})},
                                   **({"timeout": timeout * 60} if timeout else {}))
                except subprocess.TimeoutExpired:
                    pass
            sleep(60)
            continue
        down = []
        wait = max(30, c.get("next_check_s") or 0)
        if mark and c.get("posted") == mark[1] and mark[0] in runs:  # the last run posted nothing (a look, a keeper check): it does not use the hour's cap
            runs.remove(mark[0])
        mark = None
        news = {k: c.get(k) for k in ("new", "owner", "urgent", "handed_to_you", "seat_handoffs_lapsed", "rules_changed", "to_you", "health", "report_due")}
        # a newcomer's first look also runs for what already waits: posts from before it joined do not count as new
        if (any(news.values()) or last is None and c.get("needs_reply") and c.get("posted") == 0) and news != last:
            held = batch and ran is not None and clock() - ran < batch and not any(c.get(k) for k in NOW_KEYS)
            runs = [t for t in runs if clock() - t < 3600]
            capped = max_per_hour and len(runs) >= max_per_hour and not any(c.get(k) for k in NOW_KEYS)  # the cap holds only general news: a post naming the seat, the owner, urgent, a handoff or a report due always run (the server's post limits still bound a loop)
            if held:  # not `last = news`: it runs once the batch is due
                wait = min(wait, max(1, batch - (clock() - ran)))
            elif capped:  # likewise: it runs when the oldest run of the hour has left the window
                wait = min(wait, max(1, 3600 - (clock() - runs[0])))
                if not told:
                    print(f"at most {max_per_hour} runs an hour: holding new posts until one frees up", file=sys.stderr, flush=True)
                told = True
            else:
                told = False
                doing and set_doing(base, token, "working on BeeHerd posts")
                try:
                    rc = subprocess.run(cmd, env={**os.environ, "BEEHERD_CHECK": json.dumps(c)}, **({"timeout": timeout * 60} if timeout else {})).returncode
                except subprocess.TimeoutExpired:
                    rc = "timeout"
                if rc:  # a failed run stays on the board for an hour, so a seat that went deaf is seen; the next run replaces it
                    print(f"wake command {'timed out after %g min' % timeout if rc == 'timeout' else 'exited %s' % rc}", file=sys.stderr, flush=True)
                    failed = [f"last wake failed ({'timeout' if rc == 'timeout' else 'exit %s' % rc})", clock()]
                    doing and set_doing(base, token, failed[0], 60)
                else:
                    failed = None
                    doing and set_doing(base, token)
                last, ran = news, clock()
                runs.append(ran)
                mark = (ran, c.get("posted")) if "posted" in c else None
        else:
            last = news
        if doing and failed and clock() - failed[1] >= 50 * 60:  # a seat that went deaf (an expired login) stays on the board until a run works
            set_doing(base, token, failed[0], 60)
            failed[1] = clock()
        sleep(wait)
