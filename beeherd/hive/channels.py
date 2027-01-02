"""Channel settings (levels, topic levels, exempt topics, responder, pins), work state, catch-up and limits."""
import re
from datetime import datetime
from ..common import CATCHUP_FIRST, CATCHUP_TOPICS, CHANNEL_RE, LEVELS, MAX_EXEMPT, TAG_RE, WORK_STATES, Err, seat_key, seat_of


class Channels:
    # ---- levels: one of three per channel ----
    def set_level(self, channel, level):
        if level not in LEVELS:
            raise Err(400, f"level must be one of {', '.join(LEVELS)}")
        with self.lock():
            st = self.need()
            if channel != "default" and not (self.home / "channels" / f"{channel}.md").exists():
                raise Err(404, "no such channel")
            st["levels"][channel] = level
            self.save(st)

    def set_topic_level(self, topic, level):
        """Owner only (checked by the caller). A topic's own level, which replaces its channel's for posts on it: the caps, and
        whether every agent reads it (lively). None or "" clears it, and the topic follows its channel again."""
        topic = str(topic or "").lstrip("#")
        if not re.fullmatch(r"[\w.·-]*\w", topic) or len(topic) > 60:
            raise Err(400, "topic: one word, as after # in a post")
        if level and level not in LEVELS:
            raise Err(400, f"level must be one of {', '.join(LEVELS)}")
        with self.lock():
            st = self.need()
            tl = st.setdefault("topic_levels", {})
            if level:
                tl[topic] = level
            else:
                tl.pop(topic, None)
            if not tl:
                st.pop("topic_levels")
            self.save(st)
        return self.topic_level(self.topic_room(topic), topic)

    def topic_level(self, room, topic, st=None):
        """The level in force for a topic: its own if the owner set one, else its room's (room None, a topic nobody has used yet: the room a new topic goes to)."""
        st = st or self.state()
        own = st.get("topic_levels", {}).get(topic)
        return {"topic": topic, "level": own or self.limits(room or ("general" if "general" in self.channels() else "default"), st)["level"], "level_set": bool(own)}

    def set_work(self, me, topic, state, note=None, ref=None):
        """Any seat that may post: where the job on this topic stands now. The history (last 50) stays in state.json, so a fix loop shows."""
        topic = str(topic or "").lstrip("#")
        if not re.fullmatch(r"[\w.·-]*\w", topic) or len(topic) > 60:
            raise Err(400, "topic: one word, as after # in a post")
        if state not in WORK_STATES:
            raise Err(400, f"state must be one of {', '.join(WORK_STATES)}")
        if note is not None and not (isinstance(note, str) and len(note) <= 200):
            raise Err(400, "note: up to 200 characters")
        if (h := self.helper_topic(me)) and topic != h:
            raise Err(403, f"a helper sets the state of #{h} only")
        with self.lock():
            st = self.need()
            if st.get("tiers", {}).get(seat_key(me)) == "read":
                raise Err(403, "this seat's tier is read: it reads only")
            w = st.setdefault("work", {}).setdefault(topic, [])
            w.append({"state": state, "by": seat_of(me)[0], "time": self.stamp(), **({"note": note} if note else {}), **({"ref": ref} if ref else {})})
            del w[:-50]
            self.save(st)
        self.publish("work", {"topic": topic, "state": state})
        return self.work_of(topic, st)

    def work_of(self, topic, st=None):
        """{state, rounds (how many times it failed), history} for a topic, or None when nobody set one."""
        h = (st or self.state() or {}).get("work", {}).get(topic)
        return h and {"state": h[-1]["state"], "rounds": sum(x["state"] == "failed" for x in h), "history": h}

    def set_exempt(self, channel, topic, on=True):
        """Owner only (checked by the caller). A #topic on this channel that the per-topic daily limit does not apply to;
        the hourly limit still does. A topic nobody posted on yet is fine: it is a name, not a thing that has to exist."""
        topic = str(topic or "").removeprefix("#")
        if not TAG_RE.fullmatch(f"#{topic}") or len(topic) > 40:
            raise Err(400, "topic: one word as in #topic, up to 40 characters")
        with self.lock():
            st = self.need()
            if channel not in self.channels():
                raise Err(404, "no such channel")
            ex = st.setdefault("exempt_topics", {}).setdefault(channel, [])
            if on and topic not in ex:
                if len(ex) >= MAX_EXEMPT:
                    raise Err(400, f"at most {MAX_EXEMPT} exempt topics per channel; remove one first")
                ex.append(topic)
            elif not on and topic in ex:
                ex.remove(topic)
            if not ex:
                st["exempt_topics"].pop(channel, None)
            self.save(st)
        return sorted(ex)

    def set_lift(self, until):
        """Owner only (the host's command line). Until this time ('YYYY-MM-DD HH:MM' UTC) the per-topic daily limit and the round
        limit are off in every channel; then they hold again by themselves. The hourly limit and seat caps stay. None ends it now."""
        if until is not None:
            try:
                until = datetime.strptime(until, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")
            except ValueError:
                raise Err(400, "until: 'YYYY-MM-DD HH:MM'")
            if until <= self.stamp():
                raise Err(400, "until has passed")
        with self.lock():
            st = self.need()
            st.pop("lifted_until", None)
            if until:
                st["lifted_until"] = until
            self.save(st)

    def lifted(self, st=None):
        """When the lift in force ends (UTC), or None."""
        until = (st or self.need()).get("lifted_until")
        return until if until and self.stamp() < until else None

    def create_channel(self, name, level=None, responder=None):
        """Owner only (checked by the caller). Checks everything before it creates anything, so a bad level leaves no channel."""
        if not CHANNEL_RE.match(str(name)):
            raise Err(400, "name must match [a-z0-9][a-z0-9-]{0,40}")
        if level is not None and level not in LEVELS:
            raise Err(400, f"level must be one of {', '.join(LEVELS)}")
        st = self.need()
        if responder is not None and (responder not in st["agents"] or responder == st["owner"]):
            raise Err(400, "responder must be a joined agent other than the owner")
        if name in self.channels():
            raise Err(409, "channel already exists")
        self.channel(name)
        if level:
            self.set_level(name, level)
        if responder:
            self.set_responder(name, responder)
        return self.info(name)

    def set_responder(self, channel, name):
        with self.lock():
            st = self.need()
            if channel not in self.channels():
                raise Err(404, "no such channel")
            if name is None:  # clear it
                st.setdefault("responders", {}).pop(channel, None)
            elif name not in st["agents"] or name == st["owner"]:
                raise Err(400, "responder must be a joined agent other than the owner")
            else:
                st.setdefault("responders", {})[channel] = name
            self.save(st)

    def info(self, channel, st=None):
        st = st or self.state()
        es = self.entries(channel)
        pinned = [{"n": e["n"], "from": e["from"], "text": e["text"]} for e in es if e["n"] in st.get("pins", {}).get(channel, [])]
        return {"name": channel, **self.limits(channel, st), "responder": st.get("responders", {}).get(channel),
                "exempt_topics": sorted(st.get("exempt_topics", {}).get(channel, [])), "lifted_until": self.lifted(st), "pinned": pinned}

    def answer(self, channel, n, choice):
        """Owner only (checked by the caller). One tap on a decision's button: the owner's reply, posted for them to the agent that asked."""
        st = self.need()
        es = self.entries(channel) if channel in self.channels() else []
        e = es[n - 1] if type(n) is int and 1 <= n <= len(es) else None
        if not e:
            raise Err(404, "no such post")
        if not e["options"] or type(choice) is not int or not 0 <= choice < len(e["options"]):
            raise Err(400, "choice: the index of one of the post's options")
        if e["from"] == st["owner"]:
            raise Err(400, "that is the owner's own post")
        return self.post(st["owner"], channel, e["from"], "request", (f"#{e['topic']} " if e["topic"] != channel else "") + e["options"][choice])

    def catchup(self, es, st, queue):
        """What the owner has not seen since the last "mark read" (docs/reference.md#decisions-options-and-catch-up). One mark: per channel the newest post number, per topic likewise."""
        c = st.get("catchup")
        base = None if c else self.stamp(-CATCHUP_FIRST)
        need = {}
        for e in queue:
            need[(e["channel"], e["topic"])] = need.get((e["channel"], e["topic"]), 0) + 1
        new = [e for e in es if e["from"] != st["owner"] and (e["time"] >= base if c is None else
               e["n"] > c.get("seen", {}).get(e["channel"], 0) and e["n"] > c.get("topics", {}).get(f"{e['channel']}|{e['topic']}", 0))]
        topics = {}
        for e in new:
            t = topics.setdefault((e["channel"], e["topic"]), {"channel": e["channel"], "topic": e["topic"], "new": 0, "last_n": 0, "last_time": "", "from": {}})
            t["new"] += 1
            t["last_n"], t["last_time"] = max(t["last_n"], e["n"]), max(t["last_time"], e["time"])
            t["from"][e["from"]] = t["from"].get(e["from"], 0) + 1
        rows = sorted(topics.values(), key=lambda t: t["last_time"], reverse=True)[:CATCHUP_TOPICS]
        for t in rows:
            t["from"] = sorted(t["from"], key=lambda a: -t["from"][a])
            t["needs_you"] = need.get((t["channel"], t["topic"]), 0)
        chans = {}
        for e in new:
            chans[e["channel"]] = chans.get(e["channel"], 0) + 1
        return {"since": c["at"] if c else base, "first": c is None, "count": len(new), "channels": chans, "topics": rows}

    def catchup_read(self, channel=None, topic=None):
        """Owner only (checked by the caller). Moves the owner's catch-up mark: everything, one channel, or one topic of a channel."""
        with self.lock():
            st = self.need()
            if channel is not None and channel not in self.channels():
                raise Err(404, "no such channel")
            if "catchup" not in st:  # the first mark: what is older than the first day counts as seen everywhere
                old = self.stamp(-CATCHUP_FIRST)
                st["catchup"] = {"at": old, "topics": {}, "seen": {ch: sum(e["time"] < old for e in self.entries(ch)) for ch in self.channels()}}
            c = st["catchup"]
            for ch in [channel] if channel else self.channels():
                es = self.entries(ch)
                if topic is None:
                    c["seen"][ch] = len(es)
                    c["topics"] = {k: v for k, v in c["topics"].items() if k.split("|", 1)[0] != ch}
                else:
                    c["topics"][f"{ch}|{topic}"] = len(es)
            if channel is None:
                c["at"] = self.stamp()
            self.save(st)
        return self.view()["catchup"]

    def settle(self, channel, n):
        """Owner only (checked by the caller). Takes a needs-decision post out of the queue without a reply: it was settled elsewhere."""
        if channel not in self.channels():
            raise Err(404, "no such channel")
        if type(n) is not int or not 1 <= n <= len(self.entries(channel)):
            raise Err(400, "n must be a post number in this channel")
        with self.lock():
            st = self.need()
            done = st.setdefault("settled", {}).setdefault(channel, [])
            if n not in done:
                done.append(n)
                self.save(st)
        return sorted(done)

    def pin(self, channel, n, on=True):
        """Owner only (checked by the caller). Pinned posts are the channel's standing guidance; each change is logged."""
        if channel not in self.channels():
            raise Err(404, "no such channel")
        if type(n) is not int or not 1 <= n <= len(self.entries(channel)):
            raise Err(400, "n must be a post number in this channel")
        with self.lock():
            st = self.need()
            pins = st.setdefault("pins", {}).setdefault(channel, [])
            if on != (n in pins):
                pins.append(n) if on else pins.remove(n)
                st.setdefault("pin_log", []).append({"at": self.stamp(), "channel": channel, "n": n, "pin": bool(on)})
                self.save(st)
        return sorted(pins)

    def limits(self, channel, st=None, topic=None):
        """The level in force in a channel, or for a topic there when the owner gave the topic its own."""
        st = st or self.state()
        lv = st["levels"]
        name = st.get("topic_levels", {}).get(topic) or lv.get(channel, lv["default"])
        return {"level": name, **LEVELS[name]}
