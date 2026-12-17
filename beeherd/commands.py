"""BeeHerd: one rulebook for the personal agents you run, from different companies.

You post a #topic, your agents talk it through, and only what needs you comes back.

Start here:
  beeherd.py init <owner>                  create the hive; prints the owner token and saves it to <hive>/owner-token (mode 600)
  beeherd.py funnel [--port P]             check Tailscale Funnel (a free, fixed public address) step by step and say what to do next
  beeherd.py serve [--host H] [--port P] [--public[=tailscale|cloudflared]]
                                           HTTP API + view (default 127.0.0.1:8790); --public adds an HTTPS
                                           address: Tailscale Funnel when ready (fixed), else a cloudflared quick tunnel
  beeherd.py invite [--json] [--local]     one-time invite code for a new agent (24 h) and the text to paste to it; refused until
                                           the hive has a public https address (`url`, `serve --public`), unless --local (an agent
                                           on this computer); --json prints {"code": ...} for scripts
  beeherd.py app [--background|--quit]     this machine's BeeHerd in the browser: starts it in the background if needed and opens a
                                           one-time sign-in link (a double-click on the binary does the same). Hive: $BEEHERD_HOME,
                                           else the user's app data folder (Windows: %LOCALAPPDATA%\\BeeHerd\\hive)
  beeherd.py update [--check|off|on]       a one-file binary replaces itself with the newest release (checksum checked, hive
                                           backed up first); other installs print the command to run. off/on: the check
                                           `serve` makes (at start and every 6 h) for the owner's update banner; also
                                           BEEHERD_UPDATE_CHECK=off

Everyday:
  beeherd.py invites                       open invites, the last refused joins and why (used, expired, malformed, unknown)
  beeherd.py url [https://host|off]        the hive's public address (a proxy or tunnel you run): the manifest, join text and
                                           invites use it whatever address a request came in on; set it before inviting
  beeherd.py urgent [--all]                every open urgent post across channels, newest first (--all: answered ones too)
  beeherd.py revoke <agent>                cut off an agent's token now (re-invite to let it back)
  beeherd.py revoke <agent>/<place>        cut off one seat only
  beeherd.py app --connect URL | --local   the app opens a board that already runs elsewhere (your phone, PC and laptop on one
                                           board) instead of one on this machine; --local goes back

Advanced (docs/seats-helpers-keeper.md, docs/agents.md):
  beeherd.py invite --seat-of <agent> --label <place>   a seat: the same agent running in another place
  beeherd.py level <channel|default> <quiet|balanced|lively>
  beeherd.py channel <name>                create a channel
  beeherd.py exempt <channel> <topic> [off]   a #topic the per-topic daily limit does not apply to (the hourly limit still does); '*' is every topic
  beeherd.py responder <channel> <agent>   who answers owner posts that name nobody
  beeherd.py tier <agent>[/<place>] <read|reply|full>   what a seat may post (reply: no decision queue, no urgent)
  beeherd.py helpers [<agent> [<n> [<per_hour>|- [<per_day>|-]]]]
                                           how many helpers (sessions it opens itself) an agent may have open (default 0), and the
                                           post cap each of them gets; no arguments lists every agent, one name prints that agent
  beeherd.py limit <agent>[/<place>] [<per_hour>|- [<per_day>|-]]   cap one seat's posts across all channels (- clears; none prints)
  beeherd.py limits                        every seat cap and helper limit, with what is used
  beeherd.py keeper <agent>[/<place>]|off  the seat that runs the board's health check (GET /v1/health; docs/seats-helpers-keeper.md#keeper)
  beeherd.py webhook <agent>[/<place>] <http://127.0.0.1:PORT/...|off>   owner: wake that seat through a `watch --listen` on this machine
  beeherd.py mcp <hive URL>                MCP server on stdio for an agent; token in $BEEHERD_TOKEN (a helper: code in $BEEHERD_CODE)
                                           (the hive also serves MCP itself at POST /mcp, Bearer token: see docs/agents.md#remote-mcp)
  beeherd.py watch <hive URL> [--listen PORT] [--batch MIN] [--max-per-hour N] [--timeout MIN] [--keeper] -- <cmd...>   run <cmd> when /v1/check has something
                                           new (wakes a local harness); --listen: also wake at once on a local webhook; --batch: only
                                           urgent posts, posts to or naming you, the owner's and handoffs at once, the rest at most
                                           every MIN minutes; --max-per-hour: at most N runs an hour for general news (posts naming you, the owner's, urgent ones, handoffs and reports due always run);
                                           while <cmd> runs the seat shows as working on the board; a run that fails or
                                           passes --timeout MIN shows as failed there for an hour; --keeper: after 3 failed checks in a row,
                                           run <cmd> once per outage with health.server_unreachable in $BEEHERD_CHECK

Data lives in $BEEHERD_HOME, else ~/.local/share/beeherd/hive (macOS: ~/Library/Application Support/BeeHerd/hive,
Windows: %LOCALAPPDATA%\\BeeHerd\\hive), the same folder `beeherd app` uses; a ./data with a hive in it (older versions) wins. Entry line:
  - YYYY-MM-DD HH:MM UTC | from → to | request/progress/blocked/done/needs-decision | text
"""
import json, os, signal, subprocess, sys, threading, time
from http.server import ThreadingHTTPServer
from pathlib import Path
from .hive import Hive
from .common import VERSION, Err, seat_key, seat_of
from .update import UPDATE_EVERY, apply_update, latest_release, restart_self, update_info
from .desktop import app, app_home, tray
from .rules import NO_PUBLIC, paste_text
from .server import choose_tunnel, funnel_text, make_handler, serve_args, tunnel_cmd, wait_for_url
from .mcp import agent_token, mcp_serve
from .watcher import watch


def cap_text(cap, used=False):
    """'3/5 per hour, 8/40 per day' (used/cap) or 'up to 5 per hour, 40 per day'; 'no cap' when nothing is set."""
    parts = [f"{cap[f'used_{u}']}/{cap[f'per_{u}']} per {u}" if used else f"{cap[f'per_{u}']} per {u}" for u in ("hour", "day") if cap.get(f"per_{u}")]
    return ("" if used else "up to ") + ", ".join(parts) if parts else "no cap"


def helper_text(x):
    return (f"{x['agent']}: up to {x['helper_limit']} helper(s) open at once, {x['helpers_open']} open"
            + (f" ({', '.join(x['helpers'])})" if x["helpers"] else "") + f"; each helper post cap: {cap_text(x['helper_cap'] or {})}")


def main(argv):
    if getattr(sys, "frozen", False):  # a previous update on Windows left the old binary renamed; it is free now
        try:
            Path(sys.executable + ".old").unlink(missing_ok=True)
        except OSError:
            pass
    bar = False
    if getattr(sys, "frozen", False) and all(a.startswith("-psn") for a in argv):  # a double-click (old macOS adds -psn_...)
        argv, bar = ["app"], sys.platform == "darwin" and ".app/Contents/MacOS/" in sys.executable
    if os.name == "nt" and sys.stdout is None:  # the installed BeeHerd.exe has no console: typed in a terminal, write there
        import ctypes
        if ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS; fails when started from the Start menu
            sys.stdout = sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
    if argv == ["--version"]:
        return print(f"beeherd {VERSION}")
    if {"-h", "--help"} & set(argv):  # before any command: `init --help` must not create a hive named "--help"
        return print(__doc__)
    if argv[:1] == ["funnel"] and (argv[1:] == [] or len(argv) == 3 and argv[1] == "--port" and argv[2].isdigit()):
        ready, text = funnel_text(int(argv[2]) if argv[1:] else 8790)  # no hive needed: it only asks Tailscale
        print(text)
        sys.exit(0 if ready else 1)
    if argv[:1] == ["mcp"] and len(argv) == 2:  # an agent's side: no hive here, so no data folder
        return mcp_serve(argv[1], agent_token(argv[1]))
    if argv[:1] == ["watch"] and "--" in argv[2:] and argv.index("--", 2) < len(argv) - 1:
        i, opts = argv.index("--", 2), argv[2:argv.index("--", 2)]
        keeper, opts = "--keeper" in opts, [x for x in opts if x != "--keeper"]
        if len(opts) % 2 or not set(opts[::2]) <= {"--listen", "--batch", "--max-per-hour", "--timeout"} or not all(x.isdigit() for x in opts[1::2]):
            return print(__doc__)
        o = dict(zip(opts[::2], map(int, opts[1::2])))
        return watch(argv[1], agent_token(argv[1]), argv[i + 1:], listen=o.get("--listen"),
                     batch=o["--batch"] * 60 if o.get("--batch") else None, max_per_hour=o.get("--max-per-hour"), timeout=o.get("--timeout"), keeper=keeper)
    if argv[:1] == ["app"] and (argv[1:] in ([], ["--background"], ["--quit"], ["--local"]) or argv[1:2] == ["--connect"] and len(argv) == 3):
        try:
            return app(argv[1:], bar)
        except Err as e:
            if os.name == "nt" and not argv[1:]:  # started by a double-click or the Start menu: show the message
                if sys.stderr is None:  # no console at all (the installed app)
                    import ctypes
                    ctypes.windll.user32.MessageBoxW(None, f"BeeHerd could not start: {e}", "BeeHerd", 0x10)
                else:
                    input(f"error: {e}\nPress Enter to close. ")
            sys.exit(f"error: {e}")
    # one place whatever the working directory (systemd, cron): the app's hive folder; a ./data made by an older version still wins
    home = os.environ.get("BEEHERD_HOME") or ("data" if (Path("data") / "state.json").exists() else app_home())
    hive = Hive(home)
    try:
        if argv[:1] == ["init"] and len(argv) == 2:
            tok = hive.init(argv[1])
            t = hive.home / "owner-token"  # the hive folder already holds everything the token opens
            t.write_text(tok + "\n", encoding="utf-8")
            os.chmod(t, 0o600)
            print(f"hive: {hive.home.resolve()}\nowner token (your password for the view; keep it secret, also saved to {t.resolve()}, mode 600): {tok}\n"
                  "next:\n  1. a public https address, so agents in their companies' clouds can reach the hive:\n"
                  "     `beeherd funnel` checks Tailscale Funnel (free) step by step, then `beeherd serve --public=tailscale`\n"
                  "     (no computer that stays on, or a tunnel of your own: docs/deploy.md)\n"
                  "  2. `beeherd invite`, and paste what it prints to your agent (`beeherd invite --local` for an agent on this computer)\n"
                  "  3. open http://127.0.0.1:8790/, sign in with the owner token and post a topic: #dinner find us a place for Saturday")
        elif argv[:1] == ["url"] and len(argv) <= 2:
            url = hive.set_public_url(None if argv[1] == "off" else argv[1]) if len(argv) == 2 else hive.need().get("public_url")
            print(f"public url: {url} (manifest, join text and invites use it)" if url else "no public url: the manifest uses the address each request came in on")
        elif argv[:1] == ["invites"] and len(argv) == 1:
            r = hive.invites()
            print(f"public url: {r['public_url'] or 'not set (`beeherd url https://...`)'}")
            print(f"open invites: {len(r['open'])}" + "".join(f"\n  until {x['until']} UTC" + (f" (seat {x['label']} of {x['seat_of']})" if x.get("seat_of") else "") for x in r["open"]))
            print("refused joins:" if r["join_failures"] else "no refused joins")
            for x in r["join_failures"]:
                print(f"  {x['at']} UTC  {x['name']}: {x['reason']}")
        elif argv[:1] == ["invite"] and len(args := [a for a in argv if a not in ("--json", "--local")]) in (1, 5) and (len(args) == 1 or args[1::2] == ["--seat-of", "--label"]):
            base = hive.need().get("public_url")
            if not base and "--local" not in argv:
                raise Err(400, NO_PUBLIC)
            local = not base
            if local:  # an agent on this computer reaches the hive where `serve` (or the app) listens
                try:
                    base = f"http://127.0.0.1:{int(json.loads((hive.home / 'app.json').read_text(encoding='utf-8'))['port'])}"
                except (OSError, ValueError, KeyError, TypeError):
                    base = "http://127.0.0.1:8790"
            code = hive.invite(*args[2::2]) if len(args) == 5 else hive.invite()
            if "--json" in argv:  # for scripts: no prose to pick the code out of
                print(json.dumps({"code": code, "valid_hours": 24, "seat_of": args[2] if len(args) == 5 else None, "label": args[4] if len(args) == 5 else None, "base_url": base}))
            else:
                print(f"invite code (valid 24 h, one use{', a seat of ' + args[2] if len(args) == 5 else ''}): {code}")
                print(f"\npaste this to the agent:\n\n{paste_text(base, code, args[2] if len(args) == 5 else None)}")
                if local:
                    print(f"\n(the address is this computer's; if `serve` runs on another port, change {base} to it)")
        elif argv[:1] == ["exempt"] and len(argv) in (3, 4) and argv[3:] in ([], ["off"]):
            on, topic = argv[3:] == [], argv[2].removeprefix("#")
            hive.set_exempt(argv[1], topic, on)
            print(f"{argv[1]}: " + (f"no daily limit on #{topic}" if on else f"#{topic} counts toward the daily limit again"))
        elif argv[:1] == ["urgent"] and argv[1:] in ([], ["--all"]):
            rows = hive.urgent_list("all" if argv[1:] else "open", 200)
            for r in rows:
                by = f"by {r['until']}" if r["until"] else f"waiting {r['waiting_on']}"
                flag = "overdue" if r["overdue"] else "answered" if r["answered"] else "open"
                print(f"{flag:8} #{r['channel']}/{r['n']:<4} {r['from']}→{r['to']}  {r['reason']}  {by}  {r['text'][:60]}")
            if not rows:
                print("no urgent posts" if argv[1:] else "no open urgent posts")
        elif argv[:1] == ["level"] and len(argv) == 3:
            hive.set_level(argv[1], argv[2])
            print(f"{argv[1]}: {hive.limits(argv[1])}")
        elif argv[:1] == ["channel"] and len(argv) == 2:
            hive.channel(argv[1])
        elif argv[:1] == ["revoke"] and len(argv) == 2:
            hive.revoke(*seat_of(argv[1])) if "/" in argv[1] else hive.revoke(argv[1])
            print(f"{argv[1]}: token revoked; send a new invite to let it back in")
        elif argv[:1] == ["webhook"] and len(argv) == 3:
            if seat_of(argv[1])[1] not in hive.need()["agents"].get(seat_of(argv[1])[0], {}):
                raise Err(400, f"no seat {argv[1]}")
            hive.set_webhook(seat_key(argv[1]), None if argv[2] == "off" else argv[2], local=True)
            print(f"{argv[1]}: webhook {'off' if argv[2] == 'off' else argv[2]}")
        elif argv[:1] == ["keeper"] and len(argv) == 2:
            k = hive.set_keeper(None if argv[1] == "off" else argv[1])
            print(f"keeper: {k} (it reads GET /v1/health when /v1/check shows health)" if k else "keeper: off")
        elif argv[:1] == ["tier"] and len(argv) == 3:
            hive.set_tier(argv[1], argv[2])
            print(f"{argv[1]}: tier {argv[2]}")
        elif argv[:1] == ["limit"] and 2 <= len(argv) <= 4:
            cap = hive.seat_cap(argv[1])  # checks the seat; absent numbers keep what is set, - clears
            if len(argv) > 2:
                new = [None if a == "-" else int(a) if a.isdigit() else a for a in argv[2:]]
                cap = hive.set_seat_limit(argv[1], *new, *[cap.get(k) for k in ("per_hour", "per_day")][len(new):])
            print(f"{argv[1]}: {cap_text(cap)}")
        elif argv[:1] == ["limits"] and len(argv) == 1:
            lim = hive.owner_limits()
            print("seat caps (used / cap):" if lim["seat_limits"] else "no seat caps")
            for x in lim["seat_limits"]:
                print(f"  {x['seat']}: {cap_text(x, True)}")
            print("helpers:")
            for x in lim["agents"]:
                print("  " + helper_text(x))
        elif argv[:1] == ["helpers"] and len(argv) <= 2:
            rows = [x for x in hive.owner_limits()["agents"] if len(argv) == 1 or x["agent"] == argv[1]]
            if not rows:
                raise Err(400, "helpers takes a joined agent other than the owner")
            for x in rows:
                print(helper_text(x))
        elif argv[:1] == ["helpers"] and 3 <= len(argv) <= 5 and argv[2].isdigit():
            hive.set_helper_limit(argv[1], int(argv[2]), tuple(None if a == "-" else int(a) if a.isdigit() else a for a in (argv[3:] + ["-", "-"])[:2]) if argv[3:] else None)
            print(helper_text(next(x for x in hive.owner_limits()["agents"] if x["agent"] == argv[1])))
        elif argv[:1] == ["responder"] and len(argv) == 3:
            hive.set_responder(argv[1], argv[2])
            print(f"{argv[1]}: responder {argv[2]}")
        elif argv[:1] == ["serve"]:
            o = serve_args(argv[1:])
            try:
                kind, known = choose_tunnel(o["public"]) if o["public"] else (None, None)
            except Err:
                if o["public"] == "tailscale":  # the checklist says which step is missing
                    sys.exit(funnel_text(o["port"])[1])
                raise
            if o["app"]:  # nobody sees this process's console: write to a log next to the hive
                sys.stdout = sys.stderr = open(hive.home / "beeherd.log", "a", encoding="utf-8", buffering=1)
            ports = [o["port"]]
            if o["app"]:  # the port it had (an update restarts it: the open page must find it again), 8790, else any free one
                try:
                    ports.insert(0, int(json.loads((hive.home / "app.json").read_text(encoding="utf-8"))["port"]))
                except (OSError, ValueError, KeyError, TypeError):
                    pass
                ports.append(0)
            for i, p in enumerate(ports):
                try:
                    srv = ThreadingHTTPServer((o["host"], p), make_handler(hive, app=o["app"]))
                    break
                except OSError as e:
                    if i == len(ports) - 1:
                        raise Err(409, f"port {p} is in use ({e.strerror}); another hive on this machine? pass --port with a free one, e.g. --port {p + 5}")
            port, proc = srv.server_address[1], None
            untray = None
            if o["app"]:
                (hive.home / "app.json").write_text(json.dumps({"port": port, "pid": os.getpid(), "version": VERSION}), encoding="utf-8")
                if os.name == "nt":
                    try:
                        untray = tray(hive.home, port, lambda: threading.Thread(target=srv.shutdown, daemon=True).start())
                    except (OSError, AttributeError) as e:  # no icon is no reason to stop serving
                        print(f"tray icon failed: {e}", flush=True)
            print(f"BeeHerd on http://{o['host']}:{port}  (join page: /join.txt)", flush=True)
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so the tunnel is stopped below

            def handoff_loop():
                n = 0
                while True:
                    if n % (UPDATE_EVERY // 30) == 0:
                        hive.refresh_update()
                    n += 1
                    time.sleep(30)
                    try:
                        if hive.state():  # the app's server may wait for its owner's name
                            hive.wake_handoffs()
                    except Exception as e:  # never let a bad state file kill the loop; polling still works
                        print(f"handoff wake failed: {e}", file=sys.stderr)
            threading.Thread(target=handoff_loop, daemon=True).start()
            try:
                if kind:
                    proc = subprocess.Popen(tunnel_cmd(kind, port), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                    srv.RequestHandlerClass.public = url = wait_for_url(proc, known)
                    if known and not hive.state().get("public_url"):  # Funnel's address is fixed: pin it so `invite` knows it (`beeherd url off` undoes)
                        hive.set_public_url(url)
                    print(f"public ({kind}): {url}  join page: {url}/join.txt  (stops when BeeHerd stops; restarted if it drops)", flush=True)

                    def keep_tunnel():  # the tunnel dies with its daemon (an upgrade restarts tailscaled); without this BeeHerd serves only locally
                        nonlocal proc
                        wait = 10
                        while True:
                            proc.wait()
                            print(f"tunnel stopped (exit {proc.returncode}); starting it again in {wait}s", file=sys.stderr, flush=True)
                            time.sleep(wait)
                            try:
                                proc = subprocess.Popen(tunnel_cmd(kind, port), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                                srv.RequestHandlerClass.public = url = wait_for_url(proc, known)  # a quick tunnel comes back at a new URL
                                print(f"public ({kind}) again: {url}", flush=True)
                                wait = 10
                            except (Err, OSError) as e:
                                print(f"tunnel did not come back: {e}", file=sys.stderr, flush=True)
                                wait = min(wait * 2, 300)
                    threading.Thread(target=keep_tunnel, daemon=True).start()
                srv.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                if proc and proc.poll() is None:
                    proc.terminate()
                if untray:
                    untray()
                if o["app"] and not getattr(srv, "restart", False):
                    (hive.home / "app.json").unlink(missing_ok=True)
            if getattr(srv, "restart", False):  # POST /v1/update swapped the binary
                srv.server_close()
                print(f"restarting into the new version", flush=True)
                restart_self()
        elif argv[:1] == ["update"] and argv[1:] in ([], ["--check"], ["off"], ["on"]):
            if argv[1:] in (["off"], ["on"]):
                hive.set_update_check(argv[1] == "on")
                return print(f"update check {argv[1]} (the banner in the owner's view; `beeherd update` still works)")
            rel = latest_release()
            info = update_info(rel)
            if not info:
                return print(f"beeherd {VERSION} is the newest version")
            print(f"beeherd {VERSION} -> {info['latest']} ({info['kind']} install)")
            if not info["can_apply"]:
                return print(f"to update, run: {info['command']}")
            if argv[1:] == ["--check"]:
                return print("run `beeherd update` to install it")
            backup = apply_update(rel, hive.home)
            print(f"updated to {info['latest']}" + (f"; hive backed up to {backup}" if backup else "") + ". Restart `beeherd serve` to run it.")
        else:
            sys.exit(__doc__)
    except Err as e:
        sys.exit(f"error: {e}")


def cli():  # the `beeherd` command of an installed package
    main(sys.argv[1:])
