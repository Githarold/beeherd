"""The hive on disk: state.json (token hashes only), the lock, channels and their entries, read marks."""
import collections, contextlib, json, os, secrets, threading, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
try:
    import fcntl
except ImportError:  # Windows: no flock, so run one process per hive; the server's own threads still take turns (Store.mutex)
    fcntl = None
from ..common import (
    ALSO_RE, BLOCKED_RE, CHANNEL_RE, ENTRY_RE, EVENT_KEEP, FILE_TAG_RE, LS, MAIN, NAME_RE, OPTIONS_RE, PUSH_GAP, URGENT_RE,
    answers, Err, mentions, on_thread, sha, topics_of,
)
from ..net import post_push, post_webhook


def swap(tmp, p):
    """Put tmp in p's place. Windows refuses while another thread has p open, for the moment a read takes: try again."""
    for i in range(50):
        try:
            return tmp.replace(p)
        except PermissionError:
            if os.name != "nt" or i == 49:
                raise
            time.sleep(0.01)


class Store:
    def __init__(self, home, clock=lambda: datetime.now(timezone.utc)):
        self.home, self.clock = Path(home), clock
        self.mutex, self.parsed = threading.Lock(), {}  # parsed: channel -> (what it was read from, its entries)
        self.deliver, self.retry_waits = post_webhook, (2, 10)  # three tries at most; polling covers the rest
        self.push_deliver, self.push_gap = post_push, PUSH_GAP  # injectable, like deliver; one push per gap at most
        self.push_at, self.push_due, self.push_lock = -1e9, False, threading.Lock()
        self.hook_fail = {}  # webhook URL -> since when it fails; in memory, the next delivery clears it
        self.handed = set()  # handoffs already announced by webhook; a restart may announce one again, which is harmless
        self.xfail, self.xall = {}, []  # failed helper-code exchanges (client -> times, and all clients' times); a restart clears them
        self.oauth_codes = {}  # sha(code) -> consent waiting for its token request; in memory and short, a restart just sends the client round again
        self.update = None  # the owner's update banner (update_info), set by `serve` when the check is on
        self.doing = {}  # seat -> {text, since, until}: what a seat says it is doing; like typing, in memory and self-lapsing
        self.uploads, self.finfos = {}, {}  # seat -> upload times (the hourly limit); file id -> its public info (name, type and size never change)
        self.bus, self.subs, self.events = threading.Lock(), [], collections.deque(maxlen=EVENT_KEEP)  # the owner's live stream
        self.last_id = int(time.time())  # ids go on from the clock, so a restart never reuses one a client still remembers
        self.calls = {}  # seat -> its last 60 calls (time, method, path and query; never the token or a body); in memory, for the owner to see what an agent really asked
        self.idem = {}  # (seat, Idempotency-Key) -> the answer of that post, 500 newest; in memory, so a restart forgets them
        self.typing = {}  # seat -> {channel, topic, since, until}: who says it is writing; one entry per seat, in memory, a restart clears it
        self.refusals, self.health_at, self.rules_new = {}, None, None  # seat -> its 409/429s (time, code, message); health cache (time, dict); (rules version, first seen)
        self.started = self.clock()
        self.warned, self.rules_at = set(), None  # helper wake-ups already sent: "ending soon", and the rules version last seen
        (self.home / "channels").mkdir(parents=True, exist_ok=True)
        p = self.home / "reads.json"  # agent -> {"at": [previous, last read time], "seen": {channel: highest n read}, "joined": {channel: its last n when the seat joined}}
        self.reads = {a: {"at": [datetime.fromisoformat(t) for t in r["at"]], "seen": r["seen"], "rules": r.get("rules"), "joined": r.get("joined", {}),
                          "looked": [datetime.fromisoformat(t) for t in r.get("looked", [])]}
                      for a, r in (json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}).items()}

    # ---- state (agents, invites, levels); token hashes only, never plaintext ----
    def state(self):
        p = self.home / "state.json"
        st = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        for a, t in (st or {}).get("agents", {}).items():  # before seats: one hash per agent; the next save keeps the new form
            if isinstance(t, str):
                st["agents"][a] = {MAIN: t}
        return st

    def save(self, st):
        p = self.home / "state.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        swap(tmp, p)
        self.publish("view", {})  # something in the state changed: the owner's view asks again

    def need(self):
        st = self.state()
        if not st:
            raise Err(503, "hive not initialised; run: beeherd.py init <owner>")
        return st

    @contextlib.contextmanager
    def lock(self):
        """One writer at a time: the mutex between this process's threads, flock between processes (the server and the CLI)."""
        with self.mutex, open(self.home / ".lock", "w") as f:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def stamp(self, delta=timedelta()):
        return (self.clock() + delta).strftime("%Y-%m-%d %H:%M")

    def init(self, owner):
        if not NAME_RE.match(owner) or owner == "all":
            raise Err(400, "bad owner name")
        with self.lock():
            if self.state():
                raise Err(409, "already initialised")
            tok = "bh_" + secrets.token_urlsafe(24)
            self.save({"owner": owner, "agents": {owner: {MAIN: sha(tok)}}, "invites": {}, "levels": {"default": "balanced"},
                       "responders": {}})
            for c in ("general", "work"):
                self.channel(c)
        return tok

    def channel(self, name):
        if not CHANNEL_RE.match(name):
            raise Err(400, "channel must match [a-z0-9][a-z0-9-]{0,40}")
        p = self.home / "channels" / f"{name}.md"
        if not p.exists():
            p.write_text(f"# {name}\n\n", encoding="utf-8", newline="\n")

    # ---- entries ----
    def channels(self):
        return sorted(p.stem for p in (self.home / "channels").glob("*.md"))

    def entries(self, channel):
        """n: the post's number in its channel (1, 2, ...). owner: set by the server from who posted, never by the text.
        may_continue: an owner post under a minute old; more may follow, so read to the last one before answering."""
        st = self.state() or {}
        p, owner, agents = self.home / "channels" / f"{channel}.md", st.get("owner"), st.get("agents", {})
        if not p.exists():
            return []
        # one check asks for every channel dozens of times: parse again only when the file, the agents or the minute changed
        at, now = p.stat(), self.stamp()
        key, hit = (at.st_mtime_ns, at.st_size, owner, tuple(agents), now), self.parsed.get(channel)
        if hit and hit[0] == key:
            return [dict(e) for e in hit[1]]  # copies: callers add fields (needs_reply, lapsed, ...)
        out, recent = [], self.stamp(-timedelta(minutes=1))
        for line in p.read_text(encoding="utf-8").split("\n"):  # not splitlines(): LS is inside an entry
            m = ENTRY_RE.match(line)
            if m:
                t = m[7].replace(LS, "\n")
                u, b, fs, al = URGENT_RE.search(t), BLOCKED_RE.search(t), FILE_TAG_RE.search(t), ALSO_RE.search(t)
                op = OPTIONS_RE.search(t)
                text = t[:min((x.start() for x in (u, b, fs, al, op) if x), default=len(t))]
                topics, tagged = topics_of(text, channel)
                out.append(dict(channel=channel, n=len(out) + 1, time=m[1], **{"from": m[2], "to": m[4]}, via=m[3] or MAIN,
                                to_seat=m[5], status=m[6], text=text,
                                also=(also := al[1].split(",") if al else []), recipients=[m[4], *also], options=op[1].split("|") if op else [],
                                files=[self.finfo(i) for i in FILE_TAG_RE.findall(t)],
                                topic=topics[0], topics=topics, tagged=tagged, mentions=list(dict.fromkeys(mentions(t, agents) + also)), owner=m[2] == owner, may_continue=m[2] == owner and m[1] >= recent,
                                urgent=u and {"reason": u[1], "deadline": u[2], "blocked_on": u[3], "why": u[4]},
                                blocked=b and {"reason": b[1], "until": b[2]}))
        for e in out:  # a blocked post is overdue once its time is up and nobody has posted on the topic after it
            if e["blocked"]:
                e["blocked"]["overdue"] = e["blocked"]["until"] < now and not any(on_thread(e, x) for x in out[e["n"]:])
        for e in out:  # urgent is never demoted on its own: past its deadline with nothing after it, it waits for someone to confirm
            if e["urgent"]:
                on = [x for x in out[e["n"]:] if on_thread(e, x)]  # shortcut: this room only; entries() reads one channel
                e["urgent"]["answered_at"] = next((x["time"] for x in on if answers(e, x)), None)
                e["urgent"]["expired"] = bool(e["urgent"]["deadline"] and e["urgent"]["deadline"] < now and not on)
        self.parsed[channel] = (key, out)
        return [dict(e) for e in out]

    def mark_read(self, agent, channels, shown=None, tops=None):
        """shown: the (channel, n) a reader was actually given. With it, a channel is marked only up to its first unread post for
        this seat that was left out (by a limit or a filter), so a partial read never hides the rest from the next unread=1.
        tops: channel -> its post count before the reader's posts were collected; a post that arrived since stays unread."""
        skipped = {}
        if shown is not None:
            for e in self.new_for(agent):
                if (e["channel"], e["n"]) not in shown:
                    skipped[e["channel"]] = min(skipped.get(e["channel"], e["n"]), e["n"])
        with self.lock():
            r = self.reads.setdefault(agent, {"at": [], "seen": {}})
            r["at"] = (r["at"] + [self.clock()])[-2:]
            for c in channels:
                n = min(len(self.entries(c)), (tops or {}).get(c, float("inf")), skipped.get(c, float("inf")) - 1)
                r["seen"][c] = max(r["seen"].get(c, 0), n)
            self.save_reads()

    def save_reads(self):
        p = self.home / "reads.json"  # kept so read marks, handoffs and rule acks survive a restart
        p.with_suffix(".tmp").write_text(json.dumps({a: {"at": [t.isoformat() for t in x["at"]], "seen": x["seen"],
                                                         **({"rules": x["rules"]} if x.get("rules") else {}),
                                                         **({"joined": x["joined"]} if x.get("joined") else {}),
                                                         **({"looked": [t.isoformat() for t in x["looked"]]} if x.get("looked") else {})}
                                                     for a, x in self.reads.items()}), encoding="utf-8")
        swap(p.with_suffix(".tmp"), p)
