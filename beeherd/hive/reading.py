"""What a seat reads: /v1/check, the inbox, topics, reports due and handoffs to it."""
import json, re
from datetime import timedelta
from ..common import (
    LEVELS, MAIN, MEMORY_THREADS, REPORT_DUE, REPORTER_WAIT, STALE, TAG_RE, Err, keep_lines, later, needs_owner, on_thread,
    seat_key, seat_of, sha,
)


class Reading:
    def in_scope(self, e, me, topic):
        """A helper sees what is handed to it, its own posts and its topic, nothing else."""
        name, seat = seat_of(me)
        return e["topic"] == topic or e["to"] == name and e["to_seat"] == seat or (e["from"], e["via"]) == (name, seat)

    def lively(self):
        """Channels at the lively level: everyone there reads every post, not only the ones addressed to them."""
        st = self.state()
        return {c for c in self.channels() if self.limits(c, st)["answer_unaddressed"]}

    def reach(self, me):
        """What reaches this seat beyond posts that name it (docs/archive/channels-and-topics.md): `lively` channels, `follow` (topics it has posted on, in any channel),
        and `first` (the first post of each topic, so a new thread is seen by everyone). Posts with no topic tag are for everyone (see for_me)."""
        name = seat_of(me)[0]
        if name == (self.state() or {}).get("owner"):
            return {}  # the owner's inbox holds what is for the owner, not the agents' talk among themselves
        es = [e for c in self.channels() for e in self.entries(c)]
        first = {}
        for e in es:
            if e["tagged"] and (e["topic"] not in first or (e["time"], e["channel"], e["n"]) < first[e["topic"]]):
                first[e["topic"]] = (e["time"], e["channel"], e["n"])
        return {"lively": self.lively(), "topic_levels": (self.state() or {}).get("topic_levels", {}), "follow": {t for e in es if e["from"] == name and e["tagged"] for t in e["topics"]} | set((self.state() or {}).get("follows", {}).get(name, [])),
                "first": {(c, n) for _, c, n in first.values()}}

    def for_me(self, e, me, lapsed=(), topic=None, reach=None):
        """Is this post for this seat? Posts to all or to the agent reach every seat; 'duet/dev' reaches that seat only,
        until it lapses (see lapsed): then every seat of the agent, the one that handed it too.
        A seat never gets its own posts, but it does get a sibling seat's post to its agent: a handoff between places.
        In a lively channel every post is for everyone, whoever it is addressed to; so is a post with no #topic, the first post of a topic,
        and any post on a topic you have posted on (`reach`, see reach())."""
        name, seat = seat_of(me)
        if topic and not self.in_scope(e, me, topic):
            return False
        if e["to"] == name and (e["channel"], e["n"]) in lapsed:
            return True
        if e["from"] == name and (e["via"] == seat or e["to"] != name):
            return False
        r = reach or {}
        if (LEVELS[own]["answer_unaddressed"] if (own := e["tagged"] and r.get("topic_levels", {}).get(e["topic"])) else e["channel"] in r.get("lively", ())):  # a topic's own level beats its channel's
            return True
        if self.named(e):  # below lively, a post that @names agents is theirs (and its addressees'): nobody else is drawn in
            return name in e["recipients"] and e["to_seat"] in (None, seat) or name in e["mentions"]
        return (e["to"] == "all" or e["to"] == name and e["to_seat"] in (None, seat) or name in e["mentions"]
                or not e["tagged"] or (e["channel"], e["n"]) in r.get("first", ()) or e["tagged"] and bool(set(e["topics"]) & r.get("follow", set())))

    def named(self, e):
        """The agents a post @names, the owner left out. Below lively, such a post is for them alone (docs/archive/demo-gaps.md, 5)."""
        return [a for a in e["mentions"] if a != (self.state() or {}).get("owner") and a != e["from"]]

    def check(self, me):
        """Cheap poll for a script in front of an agent: is anything new for me? Does not count as reading.
        Read marks are per seat, so every place an agent runs in learns about new posts on its own.
        A check is not a read, but it shows how often the agent looks, which sets how long before an owner post is handed on."""
        with self.lock():
            r = self.reads.setdefault(me, {"at": [], "seen": {}})
            if not r.get("looked") or self.clock() - r["looked"][-1] >= timedelta(minutes=1):  # a burst is one look
                r["looked"] = (r.get("looked", []) + [self.clock()])[-2:]
                self.save_reads()
        new, seen, t = self.new_for(me), self.reads.get(me, {}).get("seen", {}), self.helper_topic(me)
        to_you = sum(e["to"] == seat_of(me)[0] or seat_of(me)[0] in e["mentions"] for e in new)  # addressed or @named, not just to all
        live = any(e["owner"] and e["time"] >= self.stamp(-timedelta(minutes=10)) for c in self.channels() for e in self.entries(c))
        handed = 0 if t else sum(who == seat_of(me)[0] for who in self.handoffs().values())  # the agent's, not its helpers'
        lapsed = 0 if t else sum(who == seat_of(me)[0] for who in self.lapsed().values())
        rules = self.reads.get(me, {}).get("rules") != self.rules_version()
        notes = [] if t else (self.state() or {}).get("notices", {}).get(me, [])  # a helper ended; the inbox read clears them
        overdue = 0 if t else sum(who == seat_of(me)[0] for who in self.overdue_blocked().values())  # blocked posts of yours (a helper's too) past their time
        cap = (self.state() or {}).get("seat_limits", {}).get(seat_key(me))
        writing = sum((r["agent"], r["seat"]) != seat_of(me) for r in self.typing_rows(me))  # other seats composing a reply right now
        owner = (self.state() or {}).get("owner")
        sick = (self.state() or {}).get("keeper") == me and self.health(fresh=False)["issues"]  # only the keeper is woken by the board's health
        need = {"needs_you": sum(e["n"] > seen.get(c, 0) and needs_owner(e["from"], e["to"], e["status"], e["urgent"], owner, e["mentions"])
                                 for c in self.channels() for e in self.entries(c))} if me == owner else {}  # what a push is about
        due = [] if t else self.report_due(me)
        posted = sum((e["from"], e["via"]) == seat_of(me) for c in self.channels() for e in self.entries(c))
        return {"new": len(new), "owner": any(e["owner"] for e in new), "urgent": sum(bool(e["urgent"]) for e in new), **need,
                **({"report_due": due} if due else {}), "posted": posted,
                "handed_to_you": handed, "seat_handoffs_lapsed": lapsed, "rules_changed": rules,
                **({"seat_cap": self.cap_state(cap, self.seat_times(me))} if cap else {}),
                **({"helper_notices": notes} if notes else {}), **({"blocked_overdue": overdue} if overdue else {}),
                **({"typing": writing} if writing else {}),
                **({"health": {"issues": len(sick), "key": sha(json.dumps(sorted({(i["kind"], i["agent"], i["seat"]) for i in sick})))[:8], "read": "GET /v1/health (MCP beeherd_health): you are the keeper; fix or nudge, tell the owner only blockers"}} if sick else {}), **({"to_you": to_you} if to_you else {}), **({"needs_reply": n_wait} if (n_wait := len(self.waiting(me))) else {}),
                "next_check_s": 0 if new or handed or rules or notes else 60 if live or due else 300}

    def new_for(self, me):
        """Posts for this seat it has not read yet (a check or a wake call does not mark them read)."""
        seen, t = self.reads.get(me, {}).get("seen", {}), self.helper_topic(me)
        reach = self.reach(me)
        return [e for c in self.channels() for e in self.entries(c) if e["n"] > seen.get(c, 0) and self.for_me(e, me, (), t, reach)]

    def wake_context(self, me, limit=20):
        """What a context seat's wake call carries: its newest unread posts and, in yours, what it already said and did on
        those threads. It does not mark them read: the agent still reads its inbox, which is what counts."""
        posts = self.new_for(me)[-limit:]
        return {"posts": posts, "yours": self.yours(me, posts), "memory": self.memory(me, list(dict.fromkeys((e["channel"], e["topic"]) for e in posts))[-MEMORY_THREADS:])}

    def check_reporter(self, sender, topic, owner, st):
        """One agent reports to the owner per thread the owner started: the one the owner named, else the first to answer. Another agent's done,
        progress or request to the owner is refused (409) and goes to the reporter instead; needs-decision, blocked and urgent always go through.
        The lock lapses after REPORTER_WAIT when the reporter has not reported. Threads the owner last wrote on over a day ago are free."""
        r = self.reporter_of(topic, owner, st)
        if not r or sender == r["reporter"]:
            return  # nobody has answered: the sender is the first
        reporter, since, after = r["reporter"], r["since"], r["after"]
        if since >= self.stamp(-REPORTER_WAIT) or any(e["from"] == reporter and owner in e["recipients"] for e in after):
            raise Err(409, f"{reporter} reports to the owner on #{topic}: send what you have to {reporter} (to {reporter}), or post needs-decision, blocked or urgent if the owner must act",
                      reporter=reporter)

    def reporter_of(self, topic, owner, st):
        """The reporter of the thread the owner last started on this topic (see check_reporter), or None: {reporter, since, ask, after}."""
        rows = sorted((e for c in self.channels() for e in self.entries(c) if topic in e["topics"]), key=lambda e: (e["time"], e["channel"], e["n"]))
        last = max((i for i, e in enumerate(rows) if e["owner"]), default=None)
        if last is None or rows[last]["time"] < self.stamp(-STALE):
            return
        ask, after = rows[last], rows[last + 1:]
        named = ask["recipients"][0] if len(ask["recipients"]) == 1 and ask["to"] != "all" and ask["to"] in st["agents"] else None
        mine = [e for e in after if e["from"] != owner]
        if named:
            return {"reporter": named, "since": ask["time"], "ask": ask, "after": after}
        if mine:
            return {"reporter": mine[0]["from"], "since": mine[0]["time"], "ask": ask, "after": after}
        return None

    def report_due(self, me):
        """Threads the owner started where this seat's agent is the reporter, has handed the question round to other agents and not yet
        reported to the owner, and every agent it asked has answered or REPORT_DUE has passed since it first asked: send the result now.
        /v1/check carries them, so `beeherd watch` wakes the reporter at the deadline even when nothing new arrives."""
        st, name = self.state() or {}, seat_of(me)[0]
        owner = st.get("owner")
        if name == owner:
            return []
        topics = {k for c in self.channels() for e in self.entries(c) if e["owner"] and e["tagged"] and e["time"] >= self.stamp(-STALE) for k in e["topics"]}
        out = []
        for k in sorted(topics):
            r = self.reporter_of(k, owner, st)
            if not r or r["reporter"] != name or any(e["from"] == name and owner in e["recipients"] for e in r["after"]):
                continue
            mine = [e for e in r["after"] if e["from"] == name and owner not in e["recipients"]]
            asked = {a for e in mine for a in e["recipients"] if a in st["agents"] and a not in (name, owner)}
            if not asked:
                continue
            heard = {e["from"] for e in r["after"] if e["from"] in asked and e["time"] >= mine[0]["time"]}
            if heard >= asked or mine[0]["time"] < self.stamp(-REPORT_DUE):
                out.append(k)
        return out

    def topic_name(self, text):
        """The topic a post's text starts with, as the entries parse it, or None for a post with no #topic."""
        m = TAG_RE.match(keep_lines(str(text or "")))
        return (re.match(r"[\w.·-]*\w", m[1]) or m)[0] if m else None

    def topic_room(self, topic):
        """The channel of the first post on this topic, anywhere: where it lives (docs/archive/channels-and-topics.md); None for a topic nobody has used."""
        firsts = [(e["time"], e["channel"]) for c in self.channels() for e in self.entries(c) if e["tagged"] and e["topic"] == topic]
        return min(firsts)[1] if firsts else None

    def topic_posts(self, me, topic, want=None):
        """Every post on this topic in every channel, oldest first, each with its channel and n. A helper sees its own scope only. Does not move read marks."""
        t = self.helper_topic(me)
        es = sorted((e for c in self.channels() for e in self.entries(c) if topic in e["topics"] and e["tagged"] and (not t or self.in_scope(e, me, t))),
                    key=lambda e: (e["time"], e["channel"], e["n"]))
        return [e for e in es if all(e[k] == v for k, v in (want or {}).items())]

    def topics(self, me, limit=100):
        """The topics in use, newest activity first: where each lives (rooms), how many posts, how many are new for you, how many wait for your answer,
        and whether you follow it (you named in it, or posted on it). Posts with no #topic are for everyone: untagged_new counts the new ones."""
        reach, seen, t = self.reach(me), self.reads.get(me, {}).get("seen", {}), self.helper_topic(me)
        lapsed = self.lapsed()
        es = [e for c in self.channels() for e in self.entries(c) if not t or self.in_scope(e, me, t)]
        mine = {id(e) for e in self.asks(me, [e for e in es if self.for_me(e, me, lapsed, t, reach)]) if e["needs_reply"]}
        rows, untagged, mine_follows = {}, 0, set((self.state() or {}).get("follows", {}).get(seat_of(me)[0], []))
        for e in es:
            fresh = e["n"] > seen.get(e["channel"], 0) and self.for_me(e, me, (), t, reach)
            if not e["tagged"]:
                untagged += fresh
                continue
            r_topic = e["topic"]
            r = rows.setdefault(e["topic"], {"topic": e["topic"], "home": (e["time"], e["channel"]), "rooms": set(), "posts": 0, "last": "", "new": 0, "waiting": 0, "follow": False, "followed": r_topic in mine_follows})
            r["home"] = min(r["home"], (e["time"], e["channel"]))  # the room of its first post: whose level it follows without its own
            r["rooms"].add(e["channel"]); r["posts"] += 1; r["last"] = max(r["last"], e["time"]); r["new"] += bool(fresh); r["waiting"] += id(e) in mine
            r["follow"] = r["follow"] or e["topic"] in reach.get("follow", ()) or seat_of(me)[0] in e["mentions"] or e["to"] == seat_of(me)[0]
        out = sorted(rows.values(), key=lambda r: r["last"], reverse=True)[:limit]
        st = self.state()
        return {"topics": [{**r, "rooms": sorted(r["rooms"]), **self.topic_level(r.pop("home")[1], r["topic"], st),
                            **({"work": w} if (w := self.work_of(r["topic"], st)) else {})} for r in out],
                "untagged_new": untagged, "levels": st.get("topic_levels", {}), "default_level": self.topic_level(self.topic_room(""), "", st)["level"]}

    def asks(self, me, es):
        """Sets needs_reply on each post of `es` (posts for this seat): a request or decision (or an owner post) that names you, or an owner post
        to everyone, and that you have not posted on its topic after. It does not depend on read marks, so a post read and dropped still waits."""
        name, after = seat_of(me)[0], later
        posts = [x for c in self.channels() for x in self.entries(c) if not x["owner"] or x["from"] == name]  # agents' posts answer an agent; the owner's own answer theirs
        for e in es:
            named = e["to"] == name or name in e["mentions"]
            asked = (named or e["owner"] and e["to"] == "all") and (e["owner"] or e["status"] in ("request", "needs-decision"))
            # one reporter per owner thread: an owner post to all that does not name you is answered once any agent answered on its very topic
            e["needs_reply"] = asked and not any(after(e, x) and on_thread(e, x) and (x["from"] == name or not named and bool(set(x["topics"]) & set(e["topics"]))) for x in posts)
        return es

    def waiting(self, me):
        """The posts for this seat that still wait for its answer, from the last STALE: what 'check the board' means."""
        lapsed, t, reach, old = self.lapsed(), self.helper_topic(me), self.reach(me), self.stamp(-STALE)
        es = [e for c in self.channels() for e in self.entries(c) if e["time"] >= old and self.for_me(e, me, lapsed, t, reach)]
        return [e for e in self.asks(me, es) if e["needs_reply"]]

    def inbox(self, me, limit=50, unread=False, needs_reply=False):
        """Posts to you or to all, newest `limit`; owner posts first, each group oldest first. With `unread`, only those after your last read,
        the oldest `limit` of them (the rest stays unread);
        with `needs_reply`, only those still waiting for your answer (waiting), whether you have read them or not.
        needs_reply: see asks."""
        lapsed, t = self.lapsed(), self.helper_topic(me)
        reach = self.reach(me)
        seen = self.reads.get(me, {}).get("seen", {})
        es = [e for c in self.channels() for e in self.entries(c) if self.for_me(e, me, lapsed, t, reach) and not (unread and e["n"] <= seen.get(c, 0))
              and not (needs_reply and e["time"] < self.stamp(-STALE))]
        self.asks(me, es)
        if needs_reply:
            es = [e for e in es if e["needs_reply"]]
        mine = set() if t else {k for k, who in self.handoffs().items() if who == seat_of(me)[0]}
        agents_posts = [x for c in self.channels() for x in self.entries(c) if not x["owner"]] if any(e["owner"] for e in es) else []
        for e in es:
            e["lapsed"] = (e["channel"], e["n"]) in lapsed
            if e["owner"]:  # answers count per agent: if any of its seats answered, the agent did
                later_ = [x for x in agents_posts if later(e, x) and on_thread(e, x)]
                e["answered_by"] = sorted({x["from"] for x in later_})
                e["answered_via"] = sorted({x["from"] if x["via"] == MAIN else f"{x['from']}/{x['via']}" for x in later_})
                # which seat said what: a lone 'progress' from your own other seat means taken, not finished
                e["answers"] = [{"agent": x["from"], "seat": x["via"], "status": x["status"], "n": x["n"], "channel": x["channel"]} for x in later_]
                e["handed_to_you"] = (e["channel"], e["n"]) in mine
        es = sorted(es, key=lambda e: e["time"])  # unread pages forward from the oldest: the rest stays unread for the next call
        return sorted(es[:limit] if unread else es[-limit:], key=lambda e: not e["owner"])

    def yours(self, me, posts, per_thread=5):
        """Your own latest posts (any seat of your agent) on each channel and #topic in `posts`: a model woken fresh for a
        reply then sees what it already said and did there, which the inbox (never your own posts) leaves out."""
        name, t = seat_of(me)[0], self.helper_topic(me)
        threads = {(e["channel"], e["topic"]) for e in posts}
        out = []
        for c in sorted({c for c, _ in threads}):
            own = [x for x in self.entries(c) if x["from"] == name and (c, x["topic"]) in threads and (not t or self.in_scope(x, me, t))]
            for k in {x["topic"] for x in own}:
                out += [x for x in own if x["topic"] == k][-per_thread:]
        return sorted(out, key=lambda x: (x["time"], x["channel"], x["n"]))
