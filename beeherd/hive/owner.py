"""The owner's view: handoffs, urgent posts, the update banner, the decision queue, keeper health."""
import difflib, os
from datetime import timedelta
from ..common import (
    BACKLOG_AGE, BACKLOG_N, DAY, HEALTH_EVERY, HOOK_DOWN, LEVELS, MAIN, MAX_CYCLE, REFUSALS_N, RULES_GRACE, SAME_ASK,
    SEAT_SILENT, STALE, VERSION, XFAIL, answers, build, Err, later, on_thread, seat_key, seat_of,
)
from ..update import latest_release, update_info


class OwnerView:
    def cycle(self):
        """How long the slowest agent takes to look again: the gap between its last two checks (or reads), at its fastest
        seat. The owner and agents silent for a day are left out, and it is never more than MAX_CYCLE; 10 minutes until
        anyone has looked twice."""
        owner, gaps = (self.state() or {}).get("owner"), {}
        for k, r in self.reads.items():
            t = r.get("looked") if len(r.get("looked") or []) == 2 else r["at"]
            a = seat_of(k)[0]
            if len(t) == 2 and a != owner and t[1] >= self.clock() - STALE:
                gaps[a] = min(gaps.get(a, t[1] - t[0]), t[1] - t[0])
        return min(max(gaps.values(), default=timedelta(minutes=10)), MAX_CYCLE)

    def unanswered(self, es, e):
        """An owner post to all that no agent has answered on its thread (on_thread), in any room. es: every post."""
        return e["owner"] and e["to"] == "all" and not any(later(e, x) and answers(e, x) and not x["owner"] for x in es)

    def lapsed(self, fresh=False):
        """Handoffs to one seat ('duet/dev') that seat has not taken with a post on the topic within one cycle:
        {(channel, n): agent}. They reach every seat of the agent, so work is not stuck in a place that is gone.
        fresh: only those younger than STALE (to wake for); older ones are shown as stale.
        A seat that is gone (a closed or expired helper, a revoked seat) lapses at once, unless it posted done on the topic."""
        self.reap()
        st, cyc, old, out = self.state(), self.cycle(), self.stamp(-STALE), {}
        for c in self.channels():
            es = self.entries(c)
            for e in es:
                if not e["to_seat"]:
                    continue
                gone = e["to"] in st["agents"] and e["to_seat"] not in st["agents"][e["to"]]
                mine = [x for x in es if x["n"] > e["n"] and on_thread(e, x) and (x["from"], x["via"]) == (e["to"], e["to_seat"])]
                late = any((x["blocked"] or {}).get("overdue") for x in mine)  # it said it waits, the time is up, nobody posted since
                if (gone or late or e["time"] < self.stamp(-cyc)) and (not fresh or e["time"] >= old) and (
                        late or not any(not gone or x["status"] == "done" for x in mine)):
                    out[(c, e["n"])] = e["to"]
        return out

    def overdue_blocked(self, fresh=False):
        """blocked posts past their time with nobody posting after on the topic: {(channel, n): the agent that posted}.
        Handoffs to the blocked seat lapse through lapsed(); this is what wakes the agent's seats, once (wake_handoffs)."""
        owner, old = (self.state() or {}).get("owner"), self.stamp(-STALE)
        return {(c, e["n"]): e["from"] for c in self.channels() for e in self.entries(c)
                if (e["blocked"] or {}).get("overdue") and e["from"] != owner and (not fresh or e["time"] >= old)}

    def handoffs(self, st=None):
        """Owner posts to all that no agent answered within one cycle (see cycle): {(channel, n): who should answer}.
        Each further cycle without an answer moves it to the next in line. Posts older than STALE are not handed on:
        a missed request is picked up again, an old one is not brought back to life."""
        st = st or self.state()
        cyc, out, old = self.cycle(), {}, self.stamp(-STALE)
        every = self.timeline()
        for c in self.channels():
            for e in self.entries(c):
                if old <= e["time"] < self.stamp(-cyc) and self.unanswered(every, e) and (line := self.named(e) or self.ranked(e, st)):  # a post that @names agents goes round them only
                    out[(c, e["n"])] = line[sum(e["time"] < self.stamp(-cyc * m) for m in range(2, len(line) + 1))]
        return out

    def read_marks(self, e, agents, es=None):
        """For an owner post: who answered it, who read past it without answering, who has not read it yet."""
        after = [x for x in es or self.timeline() if later(e, x) and on_thread(e, x)]
        out = []
        for a in agents:
            rs = [r for k, r in self.reads.items() if seat_of(k)[0] == a]  # any seat reading counts for the agent
            if any(x["from"] == a for x in after):
                state = "answered"
            elif any(r["seen"].get(e["channel"], 0) >= e["n"] > r.get("joined", {}).get(e["channel"], 0) for r in rs):  # a post from before it joined was never shown to it
                state = "read"
            else:
                state = "unread"
            nxt = min((r["at"][1] + (r["at"][1] - r["at"][0]) for r in rs if len(r["at"]) == 2), default=None)  # same gap as last time
            out.append({"agent": a, "state": state, "next_read": nxt.strftime("%Y-%m-%d %H:%M") if nxt and state == "unread" else None})
        return out

    def timeline(self):
        return sorted((e for c in self.channels() for e in self.entries(c)), key=lambda e: e["time"])

    def replied(self, es, i):
        """Has es[i] been answered by a later post (see answers)? The queue and the urgent list both ask this."""
        return any(answers(es[i], x) for x in es[i + 1:])

    def urgent_rows(self, es):
        """Every post with an urgent tag, newest first. answered: see answers, the same as the "answered" tag in the flow
        (urgent.answered_at). overdue: the deadline has passed and it is not answered. blocked_on is called waiting_on here."""
        now, out = self.stamp(), []
        for e in es:
            if u := e["urgent"]:
                done = bool(u["answered_at"])
                out.append({"channel": e["channel"], "n": e["n"], "from": e["from"], "to": e["to"], "topic": e["topic"], "time": e["time"],
                            "status": e["status"], "reason": u["reason"], "until": u["deadline"], "waiting_on": u["blocked_on"],
                            "why": u["why"], "text": e["text"], "answered": done, "overdue": bool(u["deadline"] and u["deadline"] < now and not done)})
        return out[::-1]

    def urgent_list(self, state="open", limit=50):
        """The owner's full list of urgent posts across all channels (the view's flow shows only the last 50 posts)."""
        if state not in ("open", "answered", "all"):
            raise Err(400, "state: open, answered or all")
        self.reap()
        return [r for r in self.urgent_rows(self.timeline()) if state == "all" or r["answered"] == (state == "answered")][:limit]

    def update_check_on(self):
        return os.environ.get("BEEHERD_UPDATE_CHECK", "on").lower() not in ("0", "off", "false", "no") and (self.state() or {}).get("update_check", True)

    def set_update_check(self, on):
        with self.lock():
            st = self.need()
            if on:
                st.pop("update_check", None)
            else:
                st["update_check"] = False
            self.save(st)

    def refresh_update(self):
        """Look for a newer release (owner's banner). Quiet on failure: being offline must not bother anyone."""
        try:
            self.update = update_info(latest_release()) if self.update_check_on() else None
        except Err:
            pass

    def decision_queue(self, es, st):
        """The owner's open decisions: needs-decision posts to the owner not answered, not settled, and not closed by the asker."""
        def moved_on(i):  # the asker itself closed it: later, on the same channel and topic, it reported done or asked the owner again
            e = es[i]
            return any(x["from"] == e["from"] and x["channel"] == e["channel"] and x["topic"] == e["topic"] and
                       (x["status"] == "done" or (x["status"], x["to"]) == (e["status"], e["to"])) for x in es[i + 1:])

        settled = st.get("settled", {})
        return [e for i, e in enumerate(es) if st["owner"] in e["recipients"] and e["status"] == "needs-decision" and not self.replied(es, i)
                and not moved_on(i) and e["n"] not in settled.get(e["channel"], [])]

    def health(self, fresh=True):
        """The board's health from what the server already knows, for the owner and the keeper seat (docs/seats-helpers-keeper.md#keeper).
        fresh=False (the keeper's /v1/check) reuses an answer younger than HEALTH_EVERY."""
        now = self.clock()
        if not fresh and self.health_at and now - self.health_at[0] < HEALTH_EVERY:
            return self.health_at[1]
        st, es, fmt = self.need(), self.timeline(), lambda d: d and d.strftime("%Y-%m-%d %H:%M")
        rv, day, seats, issues = self.rules_version(st), self.stamp(-DAY), [], []
        if not self.rules_new or self.rules_new[0] != rv:  # in memory: after a restart the grace starts again
            self.rules_new = (rv, now)

        def add(kind, agent, seat, detail, severity):
            issues.append({"kind": kind, "agent": agent, "seat": seat, "detail": detail, "severity": severity})
        for a, ss in st["agents"].items():
            for s in ss if a != st["owner"] else ():
                k = seat_key(f"{a}/{s}")
                if k in st.get("helpers", {}):  # a helper lives a few hours on one topic; the agent that opened it answers for it
                    continue
                r, d = self.reads.get(k, {}), self.doing.get(k)
                read, fresh_, wait = (r.get("at") or [None])[-1], self.new_for(k), [e["time"] for e in self.waiting(k)]
                unread = [e["time"] for e in fresh_]
                hook = self.hook_fail.get(st.get("webhooks", {}).get(k))
                wake = d["text"] if d and d["until"] > now and d["text"].startswith("last wake failed") else None  # set by `beeherd watch`
                ref = [x for x in self.refusals.get(k, ()) if now - x[0] < DAY]
                seats.append({"agent": a, "seat": s, "last_read": fmt(read), "unread": len(unread), "rules_current": r.get("rules") == rv,
                              "webhook_failing_since": hook, "wake_failed": wake, "needs_reply": len(wait), "oldest_waiting": min(wait, default=None),
                              "refusals": {str(c): sum(x[1] == c for x in ref) for c in (409, 429) if any(x[1] == c for x in ref)},
                              **({"last_refusal": ref[-1][2]} if ref else {})})
                # a read-only seat reads on demand; a post to the agent reaches every seat, so a seat is not "not reading" while a sibling read after it
                sib = max((x["at"][-1] for kk, x in self.reads.items() if kk != k and seat_of(kk)[0] == a and x.get("at") and st.get("tiers", {}).get(kk) != "read"), default=None)
                own = [e["time"] for e in fresh_ if e["to"] == a and e["to_seat"] == s]  # handed to this very seat
                late = min(own, default=None) if sib and sib.strftime("%Y-%m-%d %H:%M") >= min(unread, default="") else min(unread, default=None)
                if late and late < self.stamp(-SEAT_SILENT) and st.get("tiers", {}).get(k) != "read":
                    add("not_reading", a, s, f"{len(unread)} unread, oldest {min(unread)} UTC; last read {fmt(read) or 'never'}", "blocker")
                if hook and hook < self.stamp(-HOOK_DOWN):
                    add("webhook_failing", a, s, f"webhook failing since {hook} UTC", "blocker")
                if wake:
                    add("wake_failed", a, s, wake, "blocker")
                if wait and (len(wait) >= BACKLOG_N or min(wait) < self.stamp(-BACKLOG_AGE)):
                    add("backlog", a, s, f"{len(wait)} post(s) wait for its answer, oldest {min(wait)} UTC", "nudge")
                if r.get("rules") != rv and now - self.rules_new[1] >= RULES_GRACE:
                    add("stale_rules", a, s, "has not read the current rules (GET /v1/manifest)", "nudge")
                if len(ref) >= REFUSALS_N:
                    add("refusals", a, s, f"{len(ref)} posts refused (409/429) in 24 h; last: {ref[-1][2]}", "nudge")
        dec, settled = [(i, e) for i, e in enumerate(es) if e["status"] == "needs-decision" and st["owner"] in e["recipients"]], st.get("settled", {})
        for i, e in dec:  # asked again though an earlier decision on the topic was answered or settled
            if e["time"] >= day and any(j < i and x["topic"] == e["topic"] and difflib.SequenceMatcher(None, x["text"], e["text"]).ratio() >= SAME_ASK and (self.replied(es, j) or x["n"] in settled.get(x["channel"], [])) for j, x in dec):
                add("decision_again", e["from"], e["via"], f"#{e['topic']} ({e['channel']}/{e['n']}): needs-decision again after an earlier one was answered", "nudge")
        by = {}
        for e in self.decision_queue(es, st):
            by.setdefault(e["topic"], []).append(e)
        for t, q in by.items():  # the same open question from two agents
            if len({e["from"] for e in q}) > 1:
                add("decision_twice", q[-1]["from"], q[-1]["via"], f"#{t}: open needs-decision from {', '.join(sorted({e['from'] for e in q}))}", "nudge")
        h = {"version": VERSION, "started": fmt(self.started), "at": fmt(now), "keeper": st.get("keeper"), "seats": seats, "issues": issues}
        self.health_at = (now, h)
        return h

    def view(self):
        self.reap()
        st = self.state()
        es = self.timeline()

        def open_for(who, status):  # addressed to `who`, not answered by a later post of theirs in the same topic
            return [e for i, e in enumerate(es) if who in e["recipients"] and e["status"] == status and not self.replied(es, i)]

        queue = self.decision_queue(es, st)
        now = []
        for a in st["agents"]:
            last = next((e for e in reversed(es) if e["from"] == a), None)
            seats = [{"seat": k, "last_read": ((self.reads.get(a if k == MAIN else f"{a}/{k}") or {}).get("at") or [None])[-1],
                      "last_post": next((e["time"] for e in reversed(es) if (e["from"], e["via"]) == (a, k)), None),
                      "tier": st.get("tiers", {}).get(a if k == MAIN else f"{a}/{k}", "full"),
                      "cap": (c := st.get("seat_limits", {}).get(a if k == MAIN else f"{a}/{k}")) and self.cap_state(c, self.seat_times(f"{a}/{k}", es)),
                      **({"helper": {"topic": x["topic"], "until": x["until"], "pending": "code" in x,
                                     **({"code_fails": x["code_fails"]} if x.get("code_fails") else {})}}
                         if (x := st.get("helpers", {}).get(f"{a}/{k}")) else {})} for k in st["agents"][a]]
            now.append({"agent": a, "last": last, "away": bool(self.away([a])), "open_requests": len(open_for(a, "request")), "card": st.get("cards", {}).get(a),
                        "helper_limit": st.get("helper_limits", {}).get(a, 0), "helper_cap": st.get("helper_caps", {}).get(a),
                        "helpers_open": sum(seat_of(h)[0] == a for h in st.get("helpers", {})),
                        "webhook_failing_since": min((self.hook_fail[u] for k, u in st.get("webhooks", {}).items() if seat_of(k)[0] == a and u in self.hook_fail), default=None),
                        "seats": [dict(x, last_read=x["last_read"] and x["last_read"].strftime("%Y-%m-%d %H:%M")) for x in seats]})
        agents = [a for a in st["agents"] if a != st["owner"]]
        handed, lapsed = self.handoffs(st), self.lapsed()
        old = self.stamp(-STALE)
        flow = [dict(e, reads=self.read_marks(e, [a for a in agents if a in self.named(e)] if self.named(e) and not self.limits(e["channel"], st)["answer_unaddressed"] else agents, es), handed_to=handed.get((e["channel"], e["n"])),
                     stale=e["time"] < old and self.unanswered(es, e))
                if e["owner"] else dict(e, lapsed=True, stale=e["time"] < old) if (e["channel"], e["n"]) in lapsed else e
                for e in es[-50:]]
        blocked = [e for i, e in enumerate(es) if e["status"] == "blocked" and not any(  # until anyone posts on its thread again
            x["channel"] == e["channel"] and on_thread(e, x) for x in es[i + 1:])]
        failed = sum(f > self.clock() - XFAIL[0] for f in self.xall)  # helper codes tried and refused lately, from anyone (not tied to a helper)
        return {"now": now, "flow": flow, "join_failures": st.get("join_failures", [])[-5:], "helper_exchange": {"failed": failed, "limited": failed >= XFAIL[2]}, "queue": queue, "blocked": blocked[-50:], "owner": st["owner"],
                "agents": agents, "channels": [self.info(c, st) for c in self.channels()], "pin_log": st.get("pin_log", [])[-20:],
                "urgent": [dict(e["urgent"], channel=e["channel"], n=e["n"], time=e["time"], **{"from": e["from"]})
                           for e in es if e["urgent"]][-50:],  # facts for the owner (deadline met, time to answer, expired); nothing is scored
                "catchup": self.catchup(es, st, queue), "urgent_open": sum(not r["answered"] for r in self.urgent_rows(es)), "typing": self.typing_rows(st["owner"]), "doing": self.doing_rows(),
                "levels": {k: {x: v[x] for x in ("per_hour", "per_topic_per_day")} for k, v in LEVELS.items()},
                "work": {t: self.work_of(t, st) for t in st.get("work", {})}, "build": build(), **({"update": self.update} if self.update else {})}
