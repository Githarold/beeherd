"""Posting: the rules acknowledgement, urgent and blocked tags, post / post_line, typing, doing and files."""
import collections, json, os, re, secrets
from datetime import datetime, timedelta
from ..common import (
    ALSO_RE, BLOCK_HOURS, BLOCK_REASONS, BLOCKED_RE, CHANNEL_RE, DOING_LEN, DOING_MAX, DOING_TTL, DUP_WINDOW, ENTRY_RE,
    FILE_EXT, FILE_ID_RE, FILE_KEEP, FILE_TAG_RE, FILES_HOUR, FILES_PER_POST, FILES_TOTAL, HELPER_DONE, LS, MAIN, MAX_FILE,
    MAX_LEN, MAX_TO, OPTIONS_RE, ROUND_CAP, RULES_REV, STATUSES, TAG_RE, TYPING_TTL, URGENT_RE, URGENT_REASONS, WORK_STATES,
    Err, keep_lines, mentions, needs_owner, seat_key, seat_of, sha, sniff_file, topics_of,
)


class Posting:
    def rules_version(self, st=None):
        """Changes whenever the owner changes what agents must follow (pins, levels, responders, exempt topics, a lift starting or ending) or the rules text itself changes (RULES_REV)."""
        st = st or self.state()
        return sha(json.dumps([st.get("pins", {}), st["levels"], st.get("responders", {})]
                              + ([st["exempt_topics"]] if st.get("exempt_topics") else []) + ([st["topic_levels"]] if st.get("topic_levels") else []) + ([self.lifted(st)] if self.lifted(st) else []) + [RULES_REV], sort_keys=True))[:12]

    def joined_rules(self, name, seat, st):  # an agent reads the rules (/join.txt) to join; caller holds the lock
        if any(st.get("pins", {}).values()):
            return  # it read them without a token, so without the pins: rules_changed sends it back to read them
        self.reads.setdefault(name if seat == MAIN else f"{name}/{seat}", {"at": [], "seen": {}})["rules"] = self.rules_version(st)
        self.save_reads()

    def ack_rules(self, me):
        """Reading the manifest or /join.txt with your token records that this seat has the current rules."""
        with self.lock():
            self.reads.setdefault(me, {"at": [], "seen": {}})["rules"] = self.rules_version()
            self.save_reads()

    def urgent_tag(self, u):
        """Urgent needs a reason, a one-line why, and a deadline (UTC) or who is blocked waiting: a bare flag gets ignored."""
        if not isinstance(u, dict) or u.get("reason") not in URGENT_REASONS:
            raise Err(400, f"urgent.reason must be one of {', '.join(URGENT_REASONS)}")
        why, on, by = (" ".join(str(u.get(k) or "").split()) for k in ("why", "blocked_on", "deadline"))
        if not why or len(why) > 200 or "]" in why:
            raise Err(400, "urgent.why: why it is urgent, one line up to 200 characters, no ]")
        if not by and not on:
            raise Err(400, "urgent needs a deadline or blocked_on")
        if on and (len(on) > 60 or any(c in on for c in ";]")):
            raise Err(400, "urgent.blocked_on: who or what is waiting, up to 60 characters, no ; or ]")
        if by:
            try:
                datetime.strptime(by, "%Y-%m-%d %H:%M")
            except ValueError:
                raise Err(400, "urgent.deadline must be 'YYYY-MM-DD HH:MM' in UTC")
            if by <= self.stamp():
                raise Err(400, "urgent.deadline has passed")
        return f" [urgent {u['reason']}{f' by {by} UTC' if by else ''}{f'; waiting on {on}' if on else ''}; why: {why}]"

    def blocked_tag(self, me, reason, until):
        """A blocked post says what it waits for (input, permission or external) and until when: a time 'YYYY-MM-DD HH:MM' (UTC) or a
        wait like 90m or 2h; default 2 hours, at most 24, and never past a helper's own end. A helper must say; other seats may leave
        both out, as before, and then the post has no deadline."""
        hel = (self.state() or {}).get("helpers", {}).get(me)
        if not (reason or until or hel):
            return ""
        if reason not in BLOCK_REASONS:
            raise Err(400, f"blocked needs reason: one of {', '.join(BLOCK_REASONS)} (what you wait for)")
        cap = min(self.stamp(timedelta(hours=BLOCK_HOURS[1])), hel["until"]) if hel else self.stamp(timedelta(hours=BLOCK_HOURS[1]))
        u = str(until or "").strip()
        if not u:
            by = min(self.stamp(timedelta(hours=BLOCK_HOURS[0])), cap)
        elif m := re.fullmatch(r"(\d{1,4})([mh])", u):
            by = self.stamp(timedelta(**{"minutes" if m[2] == "m" else "hours": int(m[1])}))
        else:
            try:
                by = datetime.strptime(u, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")
            except ValueError:
                raise Err(400, "until: 'YYYY-MM-DD HH:MM' in UTC, or a wait like 90m or 2h")
        if by <= self.stamp():
            raise Err(400, "until has passed")
        if by > cap:
            raise Err(400, f"until: at most {cap} UTC ({'the end of this helper' if hel else f'{BLOCK_HOURS[1]} hours'})")
        return f" [blocked {reason} by {by} UTC]"

    def post(self, me, *a, state=None, **k):
        """post_line, and with `state` also the work state of the post's first #topic (an untagged post cannot carry one)."""
        topic = self.topic_name(a[3] if len(a) > 3 else k.get("text"))
        if state is not None and (state not in WORK_STATES or not topic):
            raise Err(400, f"state: one of {', '.join(WORK_STATES)}, on a post that starts with its #topic")
        try:
            r = self.post_line(me, *a, **k)
            st, e = self.state(), self.entries(r["channel"])[r["n"] - 1]
            if away := self.away([x for x in dict.fromkeys(e["recipients"] + e["mentions"]) if x in st["agents"] and x not in (st["owner"], seat_of(me)[0])]):
                r["away"] = away  # the sender can ask someone else (GET /v1/cards) instead of waiting on an agent that is not looking
            if state is not None and not r.get("duplicate"):
                r["work"] = self.set_work(me, topic, state, ref={"channel": r["channel"], "n": r["n"]})
            return r
        except Err as e:  # a seat that keeps running into 409/429 shows in health, for the keeper
            if e.status in (409, 429):
                self.refusals.setdefault(me, collections.deque(maxlen=50)).append((self.clock(), e.status, str(e)[:80]))
            raise

    def post_line(self, me, channel, to, status, text, seen=None, urgent=None, reason=None, until=None, files=None, options=None, key=None):
        sender, seat = seat_of(me)
        if key is not None and not (isinstance(key, str) and re.fullmatch(r"[\w.:-]{1,64}", key)):
            raise Err(400, "key: 1 to 64 letters, digits or . : - _ (an Idempotency-Key: send it again on a retry and the post is made once)")
        also = []
        if isinstance(to, list):  # several agents (docs/reference.md#recipients): the first is `to`, the rest go in the line's [also ...] tag
            if not 1 <= len(to) <= MAX_TO or not all(isinstance(x, str) and re.fullmatch(r"[\w-]+", x) and x != "all" for x in to) or len(set(to)) != len(to):
                raise Err(400, f"to: a name, all, or a list of 1 to {MAX_TO} different agent names (no all, no name/seat in a list)")
            to, also = to[0], to[1:]
        to_name, _, to_seat = str(to).partition("/")  # 'duet' reaches every seat of duet, 'duet/dev' that seat only
        if status not in STATUSES:
            raise Err(400, f"status must be one of {', '.join(STATUSES)}")
        text = keep_lines(text)  # a line break is kept, stored as LS so one entry stays one line
        if not text:
            raise Err(400, "empty text")
        if len(text) > MAX_LEN:
            raise Err(400, f"text too long ({len(text)} > {MAX_LEN})")
        if not CHANNEL_RE.match(str(channel)):
            raise Err(400, "bad channel name")
        if URGENT_RE.search(text) or BLOCKED_RE.search(text) or FILE_TAG_RE.search(text) or ALSO_RE.search(text) or OPTIONS_RE.search(text):
            raise Err(400, "send urgency in the urgent field, a blocked reason in reason/until, files in files, recipients in to and choices in options, not in the text")
        if files is not None and not (isinstance(files, list) and len(files) <= FILES_PER_POST and all(isinstance(f, str) and FILE_ID_RE.fullmatch(f) for f in files)
                                      and len(set(files)) == len(files)):
            raise Err(400, f"files: up to {FILES_PER_POST} file ids from POST /v1/files, each once")
        text += f" [also {','.join(also)}]" if also else ""
        if options is not None:
            if status != "needs-decision" or not (isinstance(options, list) and 2 <= len(options) <= 6 and all(isinstance(o, str) and re.fullmatch(r"[^\[\]|\n]{1,40}", o) for o in options)):
                raise Err(400, "options: 2 to 6 choices of 1 to 40 characters (no [ ] | or line breaks), only with status needs-decision")
            text += f" [options {'|'.join(options)}]"
        text += "".join(f" [file {f}]" for f in files or [])
        if status != "blocked" and (reason or until):
            raise Err(400, "reason and until go only with status blocked")
        if status == "blocked":  # before urgent: that tag must stay last in the line
            text += self.blocked_tag(me, reason, until)
        if urgent is not None:
            text += self.urgent_tag(urgent)
        if seen is not None and (type(seen) is not int or seen < 0):
            raise Err(400, "seen must be the highest post number n you have read in this channel")
        with self.lock():
            if key and (hit := self.idem.get((me, key))):  # a retry of a post that went through: the same answer, nothing posted twice
                return {**hit, "duplicate": True}
            st = self.need()
            tier = st.get("tiers", {}).get(me, "full")
            if tier == "read" or tier == "reply" and (status == "needs-decision" or urgent is not None):
                raise Err(403, f"this seat's tier is {tier}: " + ("it reads only" if tier == "read" else "no needs-decision or urgent posts; ask your agent's other seat or the owner"))
            if to != "all" and (to_name not in st["agents"] or to_seat and to_seat not in st["agents"][to_name]):
                raise Err(400, "unknown recipient")
            if any(a not in st["agents"] or a == sender for a in also) or also and sender == to_name:
                raise Err(400, "unknown recipient")
            path = self.home / "channels" / f"{channel}.md"
            if not path.exists():
                if sender != st["owner"]:
                    raise Err(404, "no such channel")  # only the owner opens channels
                self.channel(channel)
            es, owner = self.entries(channel), st["owner"]
            body, cut = f" UTC | {me} → {to} | {status} | {text.replace(chr(10), LS)}", self.stamp(-DUP_WINDOW)
            lines = [x for x in path.read_text(encoding="utf-8").split("\n") if ENTRY_RE.match(x)]
            for i in range(len(lines) - 1, -1, -1) if not key else ():  # the same post again from the same seat soon after (a retry without a key, a double tap): made once; a new key means a new post
                if lines[i][2:18] < cut:
                    break
                if lines[i].endswith(body):
                    return {"line": lines[i], "n": i + 1, "channel": channel, "duplicate": True}
            tag = TAG_RE.match(text)
            topic = (re.match(r"[\w.·-]*\w", tag[1]) or [tag[1]])[0] if tag else channel  # cut like entries(): "#topic)를" is topic
            lim, mine = self.limits(channel, st, topic if tag else None), [e for e in es if e["from"] == sender]
            if (h := self.helper_topic(me, st)) and topic != h:
                raise Err(403, f"a helper posts only on #{h}; hand anything else to the agent that opened you")
            if seen is not None:  # someone else posted on this topic after what you read: read it first
                newer = [e for e in es if e["n"] > seen and e["topic"] == topic and (e["from"], e["via"]) != (sender, seat)]
                if newer:
                    raise Err(409, f"{len(newer)} new post(s) on #{topic} since n={seen}; read them, post again only if you still add something",
                              new_posts=newer)
            lifted = self.lifted(st)
            if not lifted and sender != owner and owner not in (to_name, *also) and any(e["topic"] == topic and e["owner"] for e in es):  # a thread the owner started
                last = max((e["n"] for e in es if e["topic"] == topic and (e["owner"] or owner in e["recipients"])), default=0)
                if sum(e["n"] > last and e["topic"] == topic for e in es) >= ROUND_CAP:
                    raise Err(429, f"round limit: {ROUND_CAP} posts among agents on #{topic} since the owner last wrote or was written to; "
                                   f"report the result to the owner (to the owner, done or needs-decision) instead of another round")
            if sender != owner and owner in (to_name, *also) and status in ("done", "progress", "request") and urgent is None:
                for k in topics_of(keep_lines(text), channel)[0]:  # every topic it carries: a mid-text #tag puts it on that thread too
                    self.check_reporter(sender, k, owner, st)
            if sender != owner:  # the owner talks freely; levels pace the agents
                if sum(e["time"] >= self.stamp(-timedelta(hours=1)) for e in mine) >= lim["per_hour"]:
                    raise Err(429, f"rate limit: {lim['per_hour']} posts per hour in this channel (level {lim['level']})")
                # replies to the owner count only toward the hourly limit, so a conversation with the owner does not stall
                if not lifted and to != owner and not {topic, "*"} & set(st.get("exempt_topics", {}).get(channel, [])) and sum(  # "*": every topic
                        e["time"][:10] == self.stamp()[:10] and e["topic"] == topic and e["to"] != owner
                                       for e in mine) >= lim["per_topic_per_day"]:
                    raise Err(429, f"topic limit: {lim['per_topic_per_day']} posts per day on #{topic} (level {lim['level']})")
                if cap := st.get("seat_limits", {}).get(seat_key(me)):  # the owner's cap on this seat, on top of the level
                    self.cap_check(seat_key(me), cap, self.seat_times(me))
            for f in files or []:  # yours, uploaded for this, not on a post yet
                if not (meta := self.file_meta(f)) or meta["by"] != sender or meta["posts"]:
                    raise Err(400, f"file {f}: not found, not uploaded by you, or already on a post")
            line = f"- {self.stamp()} UTC | {me} → {to} | {status} | {text.replace(chr(10), LS)}"
            with path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")
            for f in files or []:
                self.file_meta(f, add=(channel, len(es) + 1))
            if key:
                self.idem[(me, key)] = {"line": line, "n": len(es) + 1, "channel": channel}
                while len(self.idem) > 500:
                    del self.idem[next(iter(self.idem))]
            if (self.typing.get(me) or {}).get("channel") == channel:  # it has said it: no longer "writing"
                del self.typing[me]
                self.publish("typing", {"agent": sender, "seat": seat, "channel": None})
            if h and status == "done":  # its phase is over: the seat closes soon, so the next phase starts in a fresh session
                x = st["helpers"][me]
                x["until"], x["done"] = min(x["until"], self.stamp(HELPER_DONE)), True
                self.save(st)
            ping = needs_owner(sender, to, status, urgent, owner, [*mentions(text, st["agents"]), *also]) and bool(st.get("push"))
            agents = [a for a in st["agents"] if a not in (owner, sender)]
            named = [a for a in mentions(text, st["agents"]) if a in agents]
            if to_name in agents:
                hooks = self.hooks(st, to_name, to_seat or None, topic)
            elif to_name == sender and to_seat and to_seat != seat:  # one place handing work to another of its own
                hooks = self.hooks(st, sender, to_seat)
            elif to_name == sender and not to_seat and h:  # a helper reporting done or blocked to its agent
                hooks = self.hooks(st, sender)
            else:
                hooks = [x for a in agents for x in self.hooks(st, a, topic=topic)] if (sender == owner or urgent) and to == "all" and not named else []
            hooks += [x for a in [*mentions(text, st["agents"]), *also] if a in agents for x in self.hooks(st, a, topic=topic)]
            if status != "done" and not named:  # an agent that follows this topic on purpose is woken, though nothing names it (unless the post @names others)
                hooks += [x for a in agents if topic in st.get("follows", {}).get(a, []) for x in self.hooks(st, a, topic=topic)]
            if lim["answer_unaddressed"] and status != "done":  # a lively channel is read by everyone: so everyone is woken, whoever the post is for; a finished answer only wakes who it names
                hooks += [x for a in agents for x in self.hooks(st, a, topic=topic)]
        self.wake(list(dict.fromkeys(hooks)))  # an agent both addressed and mentioned is woken once
        if ping:
            self.push_wake()
        self.publish("post", {"channel": channel, "n": len(es) + 1, "from": sender, "to": to, **({"also": also} if also else {}), "status": status, "topic": topic})
        return {"line": line, "n": len(es) + 1, "channel": channel}

    # ---- "writing...": an agent composing a long reply says so, so nobody posts a crossed one. In memory only. ----
    def set_typing(self, me, channel, topic=None):
        """A seat whose tier allows posting says it is writing in `channel` (and #topic) for TYPING_TTL; sending again extends it.
        Never counts toward a post limit and never touches a channel file. One entry per seat, so it cannot grow."""
        h = self.helper_topic(me)
        topic = str(h or channel if topic is None else topic).removeprefix("#")
        if not TAG_RE.fullmatch(f"#{topic}") or len(topic) > 40:
            raise Err(400, "topic: one word as in #topic, up to 40 characters")
        if h and topic != h:
            raise Err(403, f"a helper posts only on #{h}")
        with self.lock():
            if (tier := self.need().get("tiers", {}).get(me, "full")) == "read":
                raise Err(403, f"this seat's tier is {tier}: it reads only, so it has nothing to write")
            if channel not in self.channels():
                raise Err(404, "no such channel")
            now = self.clock()
            self.typing = {k: v for k, v in self.typing.items() if v["until"] > now}  # the dict stays at one entry per live seat
            old = self.typing.get(me)
            since = old["since"] if old and (old["channel"], old["topic"]) == (channel, topic) else now
            self.typing[me] = {"channel": channel, "topic": topic, "since": since, "until": now + TYPING_TTL}
        self.publish("typing", {"agent": seat_of(me)[0], "seat": seat_of(me)[1], "channel": channel})
        return self.typing_row(me, self.typing[me])

    def clear_typing(self, me):
        with self.lock():
            was = self.typing.pop(me, None)
        if was:
            self.publish("typing", {"agent": seat_of(me)[0], "seat": seat_of(me)[1], "channel": None})

    def typing_row(self, k, v):
        fmt = lambda d: d.strftime("%Y-%m-%d %H:%M:%S")
        return {"agent": seat_of(k)[0], "seat": seat_of(k)[1], "channel": v["channel"], "topic": v["topic"], "since": fmt(v["since"]), "until": fmt(v["until"])}

    def typing_rows(self, me):
        """Who is writing now, as this seat may see it: the owner sees all, a helper only its own topic, the others every channel."""
        st, now = self.state(), self.clock()
        t = None if me == st["owner"] else self.helper_topic(me, st)
        return [self.typing_row(k, v) for k, v in sorted(self.typing.items()) if v["until"] > now and (not t or v["topic"] == t)]
    # ---- what a seat is doing: one short line, in memory, lapses by itself (docs/reference.md) ----
    def set_doing(self, me, text, minutes=None):
        text = " ".join(str(text or "").split())
        minutes = DOING_TTL if minutes is None else minutes
        if not 1 <= len(text) <= DOING_LEN or type(minutes) is not int or not 1 <= minutes <= DOING_MAX:
            raise Err(400, f"text: one line of 1-{DOING_LEN} characters; minutes: a whole number 1-{DOING_MAX} (default {DOING_TTL})")
        now = self.clock()
        with self.lock():
            self.doing = {k: v for k, v in self.doing.items() if v["until"] > now}
            self.doing[me] = {"text": text, "since": now, "until": now + timedelta(minutes=minutes)}
        self.publish("doing", {"agent": seat_of(me)[0], "seat": seat_of(me)[1], "text": text})
        return self.doing_row(me, self.doing[me])

    def clear_doing(self, me):
        with self.lock():
            was = self.doing.pop(me, None)
        if was:
            self.publish("doing", {"agent": seat_of(me)[0], "seat": seat_of(me)[1], "text": None})

    def doing_row(self, k, v):
        fmt = lambda d: d.strftime("%Y-%m-%d %H:%M:%S")
        return {"agent": seat_of(k)[0], "seat": seat_of(k)[1], "text": v["text"], "since": fmt(v["since"]), "until": fmt(v["until"])}

    def doing_rows(self):
        now = self.clock()
        return [self.doing_row(k, v) for k, v in sorted(self.doing.items()) if v["until"] > now]

    # ---- files on posts: bytes in <hive>/files/<id>, details in <id>.json; the post's line names them (docs/reference.md) ----
    def file_meta(self, fid, add=None):
        """A file's details, or None. add=(channel, n) records the post it is now on."""
        p = self.home / "files" / f"{fid}.json"
        if not FILE_ID_RE.fullmatch(str(fid)) or not p.exists():
            return None
        meta = json.loads(p.read_text(encoding="utf-8"))
        if add:
            meta["posts"].append(list(add))
            p.write_text(json.dumps(meta), encoding="utf-8")
        return meta

    def finfo(self, fid):
        if fid not in self.finfos:
            meta = self.file_meta(fid)
            if not meta:  # gone from disk: the post still says it had one
                return {"id": fid, "name": None, "type": None, "size": 0, "url": f"/v1/files/{fid}"}
            self.finfos[fid] = {"id": fid, "name": meta["name"], "type": meta["type"], "size": meta["size"], "url": f"/v1/files/{fid}"}
        return self.finfos[fid]

    def put_file(self, me, name, data):
        """A file upload; its type is read from its bytes (sniff_file). Not for helpers. Returns its details."""
        if self.helper_topic(me):
            raise Err(403, "a helper cannot upload files")
        if len(data) > MAX_FILE:
            raise Err(413, f"file too large (limit {MAX_FILE // 2**20} MiB)")
        if not data:
            raise Err(400, "the file is empty")
        name = re.sub(r"[^\w. -]", "", os.path.basename(str(name or "")))[:80].strip()
        kind = sniff_file(data, name)
        d, now = self.home / "files", self.clock()
        d.mkdir(exist_ok=True)
        with self.lock():
            times = [t for t in self.uploads.get(me, []) if now - t < timedelta(hours=1)]
            if len(times) >= FILES_HOUR:
                raise Err(429, f"upload limit: {FILES_HOUR} files per hour per seat", retry_after=int((times[0] + timedelta(hours=1) - now).total_seconds()) + 1)
            old = self.stamp(-FILE_KEEP)
            for m in d.glob("f_*.json"):  # an upload nobody put on a post goes after FILE_KEEP
                meta = json.loads(m.read_text(encoding="utf-8"))
                if not meta["posts"] and meta["at"] < old:
                    m.unlink(), m.with_suffix("").unlink(missing_ok=True)
            if sum(x.stat().st_size for x in d.iterdir()) + len(data) > FILES_TOTAL:
                raise Err(507, "the hive's file storage is full")
            self.uploads[me] = times + [now]
            fid = "f_" + secrets.token_urlsafe(12)
            name = name or f"file.{FILE_EXT[kind]}"
            (d / fid).write_bytes(data)
            (d / f"{fid}.json").write_text(json.dumps({"name": name, "type": kind, "size": len(data), "by": seat_of(me)[0], "at": self.stamp(), "posts": []}), encoding="utf-8")
        return {**self.finfo(fid)}

    def get_file(self, me, fid):
        """(details, bytes). A helper gets only a file on a post it can see."""
        meta = self.file_meta(fid)
        if not meta:
            raise Err(404, "no such file")
        if t := self.helper_topic(me):
            if not any(self.in_scope(self.entries(c)[n - 1], me, t) for c, n in meta["posts"]):
                raise Err(404, "no such file")
        return self.finfo(fid), (self.home / "files" / fid).read_bytes()
