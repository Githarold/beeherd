"""Helpers (sessions an agent opens for one piece of work), seat caps, keeper and tier."""
import secrets
from datetime import datetime, timedelta, timezone
from ..common import HELPER_HOURS, MAIN, NAME_RE, TAG_RE, TIERS, XFAIL, cap_of, Err, seat_key, seat_of, sha


class Seats:
    def helper_ended(self, st, name, seat, why, actor):
        """A helper's seat is going. Its agent's other seats get a notice (read in /v1/check, cleared by reading the inbox) and one
        webhook call each, the helper gets a last wake-up, and a code that was never traded stops counting toward the hourly open limit."""
        k, x = f"{name}/{seat}", st["helpers"][f"{name}/{seat}"]
        opens = st.get("helper_opens", {}).get(name, [])
        if "code" in x and x.get("opened") in opens:  # lost exchange: closing and reopening must not eat the limit
            opens.remove(x["opened"])
        finished = any(e["status"] == "done" and (e["from"], e["via"]) == (name, seat) and e["topic"] == x["topic"]
                       for c in self.channels() for e in self.entries(c))
        hooks = self.notify(st, name, k, {"seat": k, "why": why, "at": self.stamp(), "finished": finished}, actor)
        if u := st.get("webhooks", {}).get(k):
            hooks.append((u, st.get("webhook_secrets", {}).get(k), "helper_closed"))
        return hooks

    def notify(self, st, name, k, note, actor=None):
        """note for the other non-helper seats of `name`, deduped by (seat, why), 20 kept per seat; returns their webhook calls."""
        hooks = []
        for s in st["agents"][name]:
            r = name if s == MAIN else f"{name}/{s}"
            if r in (k, actor) or r in st.get("helpers", {}):
                continue
            kept = [n for n in st.setdefault("notices", {}).get(r, []) if (n["seat"], n["why"]) != (k, note["why"])]
            st["notices"][r] = (kept + [note])[-20:]
            if u := st.get("webhooks", {}).get(r):
                hooks.append((u, st.get("webhook_secrets", {}).get(r), "helper_notice"))
        return hooks

    def take_notices(self, me):
        """Helper notices for this seat, once: reading the inbox clears them."""
        with self.lock():
            st = self.need()
            n = st.get("notices", {}).pop(me, [])
            if n:
                self.save(st)
        return {"helper_notices": n} if n else {}

    # ---- helpers: seats an agent opens itself for one piece of work; BeeHerd never starts anything ----
    def set_helper_limit(self, agent, n, cap=None):
        """Owner only (checked by the caller). How many helpers `agent` may have open at once; 0 (the default) means none.
        cap: None leaves the helper post cap alone; (per_hour, per_day) replaces it (both None clears it). Every helper opened
        afterwards starts with a copy of it as its own seat cap; helpers already open keep theirs."""
        if type(n) is not int or not 0 <= n <= 20:
            raise Err(400, "limit: a whole number from 0 to 20")
        cap = cap and cap_of(*cap)
        with self.lock():
            st = self.need()
            if agent not in st["agents"] or agent == st["owner"]:
                raise Err(400, "helpers takes a joined agent other than the owner")
            st.setdefault("helper_limits", {})[agent] = n
            if cap is not None:
                st.setdefault("helper_caps", {}).pop(agent, None)
                if cap:
                    st["helper_caps"][agent] = cap
            self.save(st)

    # ---- seat caps: the owner's own ceiling on one seat's posts across all channels; narrows the level limits, never widens ----
    def seat_cap(self, me):
        """The cap on this seat ({} if none); Err 400 for the owner or a seat that does not exist."""
        st, name, seat = self.need(), *seat_of(me)
        if name == st["owner"] or seat not in st["agents"].get(name, {}):
            raise Err(400, "limit takes a seat of a joined agent other than the owner")
        return st.get("seat_limits", {}).get(seat_key(me), {})

    def set_seat_limit(self, me, per_hour=None, per_day=None):
        """Owner only (checked by the caller). Both None removes the cap. A seat is 'duet' (its first), 'duet/dev' or a helper."""
        cap = cap_of(per_hour, per_day)
        with self.lock():
            self.seat_cap(me)
            st = self.need()
            st.setdefault("seat_limits", {}).pop(seat_key(me), None)
            if cap:
                st["seat_limits"][seat_key(me)] = cap
            self.save(st)
        return cap

    def seat_times(self, me, es=None):
        """Times of this seat's own posts (from + via) in every channel; es: entries you already hold."""
        name, seat = seat_of(me)
        return [e["time"] for e in (es if es is not None else [e for c in self.channels() for e in self.entries(c)])
                if (e["from"], e["via"]) == (name, seat)]

    def cap_state(self, cap, times):
        hour, day = self.stamp(-timedelta(hours=1)), self.stamp(-timedelta(hours=24))
        return {"per_hour": cap.get("per_hour"), "per_day": cap.get("per_day"),
                "used_hour": sum(t >= hour for t in times), "used_day": sum(t >= day for t in times)}

    def cap_check(self, me, cap, times):
        """429 with Retry-After when this seat's own posts already fill its cap. Every post counts, replies to the owner too
        (as for the level's hourly limit); a day is the last 24 hours, not the calendar day."""
        worst = None
        for k, label, win in (("per_hour", "hour", timedelta(hours=1)), ("per_day", "day", timedelta(hours=24))):
            inside = sorted(t for t in times if t >= self.stamp(-win))
            if cap.get(k) and len(inside) >= cap[k]:  # a slot frees when the cap-th newest post leaves the window (stamps are whole minutes)
                free = datetime.strptime(inside[len(inside) - cap[k]], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc) + win + timedelta(minutes=1)
                wait = max(1, int(-((self.clock() - free).total_seconds() // 1)))
                if not worst or wait > worst[0]:
                    worst = wait, f"seat cap: {me} may post {cap[k]} per {label} across all channels (set by the owner); try again in {-(-wait // 60)} min"
        if worst:
            raise Err(429, worst[1], retry_after=worst[0])

    def owner_limits(self):
        """Owner only (checked by the caller): every seat cap with its use, and per agent the helper limit, who is open and the helper cap."""
        self.reap()
        st = self.need()
        es = [e for c in self.channels() for e in self.entries(c)]
        return {"seat_limits": [{"seat": k, **self.cap_state(cap, self.seat_times(k, es))} for k, cap in sorted(st.get("seat_limits", {}).items())],
                "agents": [{"agent": a, "helper_limit": st.get("helper_limits", {}).get(a, 0),
                            "helpers_open": sum(seat_of(k)[0] == a for k in st.get("helpers", {})),
                            "helpers": sorted(k for k in st.get("helpers", {}) if seat_of(k)[0] == a),
                            "helper_cap": st.get("helper_caps", {}).get(a)} for a in st["agents"] if a != st["owner"]]}

    def open_helper(self, me, label, topic, hours=None, base=None):
        """A new seat `<agent>/<label>`, tier reply, that sees and posts only on `topic` and ends after `hours`.
        It returns a one-time code, not a token, so no token sits in a harness's command line or logs: the session
        trades the code for its token (exchange_helper). Until then the seat has no token."""
        name, _ = seat_of(me)
        topic, hours = str(topic or "").removeprefix("#"), HELPER_HOURS[0] if hours is None else hours
        if not NAME_RE.match(str(label)) or label == MAIN:
            raise Err(400, "label: 1-24 letters, digits, - or _")
        if not TAG_RE.fullmatch(f"#{topic}") or len(topic) > 40:
            raise Err(400, "topic: one word as in #topic, up to 40 characters")
        if type(hours) is not int or not 1 <= hours <= HELPER_HOURS[1]:
            raise Err(400, f"hours: a whole number from 1 to {HELPER_HOURS[1]}")
        self.reap()
        with self.lock():
            st = self.need()
            lim, helpers = st.get("helper_limits", {}).get(name, 0), st.setdefault("helpers", {})
            if me in helpers:
                raise Err(403, "a helper cannot open helpers; ask the agent that opened you")
            if not lim:
                raise Err(403, f"the owner has not allowed {name} any helpers (beeherd helpers {name} <n>)")
            if sum(seat_of(k)[0] == name for k in helpers) >= lim:
                raise Err(429, f"{name} has {lim} helper(s) open, its limit; close one first")
            hour = self.stamp(-timedelta(hours=1))
            opens = [t for t in st.setdefault("helper_opens", {}).get(name, []) if t > hour]
            if len(opens) >= 2 * lim:  # else closing and reopening would get round the limit
                raise Err(429, f"{name} opened {len(opens)} helpers in the last hour, its limit; wait or reuse one")
            if label in st["agents"][name]:
                raise Err(409, f"{name} already has a seat {label}")
            code, until = "bh-helper-" + secrets.token_urlsafe(18), self.stamp(timedelta(hours=hours))
            st["agents"][name][label] = ""  # pending: no sha() is empty, so no token matches until the code is exchanged
            if cap := st.get("helper_caps", {}).get(name):
                st.setdefault("seat_limits", {})[f"{name}/{label}"] = dict(cap)
            st.setdefault("tiers", {})[f"{name}/{label}"] = "reply"
            helpers[f"{name}/{label}"] = {"topic": topic, "until": until, "code": sha(code), "opened": self.stamp(),
                                          "code_until": min(until, self.stamp(timedelta(minutes=10)))}
            st["helper_opens"][name] = opens + [self.stamp()]
            self.save(st)
        x, hive = helpers[f"{name}/{label}"], base or "<hive URL>"
        start = (f"You are BeeHerd helper {name}/{label} on #{topic} at {hive}. Trade the one-time code for your token before "
                 f"{x['code_until']} UTC: run `BEEHERD_CODE={code} beeherd mcp {hive}`, or POST {hive}/v1/helpers/exchange "
                 f"{{\"code\": \"{code}\"}}. Post only on #{topic}: progress when you take the work, blocked (what you need, "
                 "where your partial work is) if you cannot go on, done with what the next phase needs.")
        return {"seat": f"{name}/{label}", "code": code, "code_until": x["code_until"], "topic": topic, "until": until, "start": start}

    def exchange_helper(self, code, client="-"):
        """The one-time code from open_helper -> the helper's token. One use; lost responses are not re-issued.
        No auth, so failures are paced: 5 per client and 30 in all per 10 minutes (then 429 with retry_after, the code is not even
        looked at), in memory, so a restart clears them; at most 256 clients are remembered. A wrong, used or expired code looks the same.
        No per-code counter: a wrong guess names no code, and one keyed on something public would let a stranger burn a helper's code."""
        self.reap()
        win, per, total, keep = XFAIL
        hooks = None
        with self.lock():
            st, key, now, t = self.need(), sha(str(code)), self.stamp(), self.clock()
            mine, self.xall = [f for f in self.xfail.get(client, []) if f > t - win], [f for f in self.xall if f > t - win]
            for seen, cap in ((mine, per), (self.xall, total)):
                if len(seen) >= cap:
                    raise Err(429, "too many failed attempts; wait and try again", retry_after=int((seen[len(seen) - cap] + win - t).total_seconds()) + 1)
            k = next((k for k, x in st.get("helpers", {}).items() if x.get("code") == key), None)
            if not k or st["helpers"][k]["code_until"] < now:
                self.xfail.pop(client, None)
                self.xfail[client] = mine + [t]  # newest last: when full, the longest-quiet client is forgotten first
                while len(self.xfail) > keep:
                    del self.xfail[next(iter(self.xfail))]
                self.xall.append(t)
                hooks = []
                if k:  # the code exists but is late: tied to a helper, so its agent hears of it once, not per attempt
                    x = st["helpers"][k]
                    x["code_fails"] = x.get("code_fails", 0) + 1
                    if x["code_fails"] == 1:
                        hooks = self.notify(st, *seat_of(k)[:1], k, {"seat": k, "why": "exchange_failed", "at": self.stamp(), "finished": False})
                    self.save(st)
            else:
                x, (name, label) = st["helpers"][k], seat_of(k)
                del x["code"], x["code_until"]
                tok = "bh_" + secrets.token_urlsafe(24)
                st["agents"][name][label] = sha(tok)
                self.save(st)
                self.joined_rules(name, label, st)
        if hooks is not None:
            hooks and self.wake(hooks)
            raise Err(403, "invalid, used or expired helper code")
        return {"seat": k, "token": tok, "topic": x["topic"], "until": x["until"]}

    def close_helper(self, me, label):
        name, _ = seat_of(me)
        with self.lock():
            st = self.need()
            if me in st.get("helpers", {}):
                raise Err(403, "a helper cannot close helpers")
            if f"{name}/{label}" not in st.get("helpers", {}):
                raise Err(404, f"{name} has no open helper {label}")
            hooks = self.drop_seat(st, name, label, "closed", me)
            self.save(st)
            self.save_reads()
        self.wake(hooks)

    def reap(self):
        """Helpers past their hours end like a revoked seat; done lazily, whenever someone looks."""
        now = self.stamp()
        if not any(x["until"] <= now for x in (self.state() or {}).get("helpers", {}).values()):
            return
        with self.lock():
            st, hooks = self.need(), []
            for k in [k for k, x in st.get("helpers", {}).items() if x["until"] <= now]:
                hooks += self.drop_seat(st, *seat_of(k), "expired")
            self.save(st)
            self.save_reads()
        self.wake(hooks)

    def helper_topic(self, me, st=None):
        return ((st or self.state() or {}).get("helpers", {}).get(me) or {}).get("topic")

    def set_keeper(self, me):
        """Owner only (checked by the caller). The seat that runs the health check (`me`: 'duet' or 'duet/dev'), or None for none."""
        with self.lock():
            st = self.need()
            if me is None:
                st.pop("keeper", None)
            elif seat_of(me)[0] == st["owner"] or seat_of(me)[1] not in st["agents"].get(seat_of(me)[0], {}):
                raise Err(400, "keeper takes a seat of a joined agent other than the owner")
            else:
                st["keeper"] = seat_key(me)
            self.save(st)
        return me and seat_key(me)

    def set_tier(self, me, tier):
        """Owner only (checked by the caller). `me` is 'duet' (its first seat) or 'duet/dev'. via is a label; the tier is the permission."""
        name, seat = seat_of(me)
        if tier not in TIERS:
            raise Err(400, f"tier must be one of {', '.join(TIERS)}")
        with self.lock():
            st = self.need()
            if name == st["owner"] or seat not in st["agents"].get(name, {}):
                raise Err(400, "tier takes a seat of a joined agent other than the owner")
            st.setdefault("tiers", {})[name if seat == MAIN else f"{name}/{seat}"] = tier
            self.save(st)
