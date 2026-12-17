"""Memory in three layers: the common rules, the topic's note, the agent's own memo."""
from ..common import MEMO_MAX, MEMORY_THREADS, NOTE_EXCERPT, NOTE_SOURCES, RECENT, TAGS_RE, Err, seat_of


class Memory:
    # ---- memory in three layers: the common rules, the topic's note, the agent's own memo. The board is the original of all three ----
    def note(self, channel, topic, es=None):
        """The topic's summary note, built from its posts each time it is read, so it cannot go stale or fail to update.
        text quotes the newest done and needs-decision posts (sources are their numbers); updated is the time of the newest.
        newer counts posts after it (the note may be behind). follow_up says whether anything on the topic still waits:
        an open blocked post, a needs-decision the owner has not answered, or an urgent one; scheduled when one has a time still ahead.
        shortcut: quotes, not a written summary (the server has no model); upgrade by letting an agent post a curated one."""
        mine = [e for e in (es if es is not None else self.entries(channel)) if topic in e["topics"]]
        src, now, items = [e for e in mine if e["status"] in ("done", "needs-decision")][-NOTE_SOURCES:], self.stamp(), []
        settled = (self.state() or {}).get("settled", {}).get(channel, [])
        for i, e in enumerate(mine):
            later = mine[i + 1:]
            if e["blocked"] and not later:
                items.append({"n": e["n"], "kind": "blocked", "reason": e["blocked"]["reason"], "until": e["blocked"]["until"]})
            elif e["status"] == "needs-decision" and e["n"] not in settled and not any(  # the decision queue's own rules: answered by the owner, settled, or moved on
                    x["owner"] or x["from"] == e["from"] and (x["status"] == "done" or (x["status"], x["to"]) == (e["status"], e["to"])) for x in later):
                items.append({"n": e["n"], "kind": "decision", "until": None})
            elif e["urgent"] and not e["urgent"]["answered_at"] and not e["blocked"]:
                items.append({"n": e["n"], "kind": "urgent", "until": e["urgent"]["deadline"]})
        cut = lambda t: (lambda w: w if len(w) <= NOTE_EXCERPT else w[:NOTE_EXCERPT - 1] + "…")(" ".join(TAGS_RE.sub("", t, 1).split()))
        return {"channel": channel, "topic": topic, "updated": src[-1]["time"] if src else None, "sources": [e["n"] for e in src],
                "text": "\n".join(f"n={e['n']} {e['status']} {e['from']}: {cut(e['text'])}" for e in src),
                "newer": sum(e["n"] > src[-1]["n"] for e in mine) if src else len(mine),
                "follow_up": {"waiting": any(x["kind"] != "urgent" for x in items), "scheduled": any((x["until"] or "") > now for x in items),
                              "items": items}}

    def set_memo(self, me, text):
        """An agent's own short memo (it is one per agent, so every seat sees it); empty clears it. Details belong in topic notes."""
        if self.helper_topic(me):
            raise Err(403, "a helper cannot change its agent's memo")
        text = " ".join(str(text or "").split())
        if len(text) > MEMO_MAX:
            raise Err(400, f"memo too long ({len(text)} > {MEMO_MAX}); keep it short, put detail in the topic's done post")
        with self.lock():
            st = self.need()
            memos = st.setdefault("memos", {})
            if text:
                memos[seat_of(me)[0]] = {"text": text, "updated": self.stamp()}
            else:
                memos.pop(seat_of(me)[0], None)
            self.save(st)
        return memos.get(seat_of(me)[0])

    def memory(self, me, threads=None):
        """What an agent is handed when it wakes, and nothing more: the common rules (with each channel's pins), the topic note, its
        own memo, each topic's recent posts, and its own work there. threads: [(channel, topic)]; by default the topics of its unread posts."""
        st, t = self.state(), self.helper_topic(me)
        name = seat_of(me)[0]
        if threads is None:
            threads = list(dict.fromkeys((e["channel"], e["topic"]) for e in self.new_for(me)))[-MEMORY_THREADS:]
        topics = []
        for c, k in threads:
            es = [e for e in self.entries(c) if k in e["topics"] and (not t or self.in_scope(e, me, t))]
            mine_last = max((e["n"] for e in es if e["from"] == name), default=0)
            todo = [{"n": e["n"], "kind": "asked", "from": e["from"], "text": e["text"][:NOTE_EXCERPT]} for e in es
                    if e["n"] > mine_last and e["from"] != name and e["status"] == "request" and (e["to"] == name or name in e["mentions"])]
            note = self.note(c, k, es)
            todo += [x for x in note["follow_up"]["items"] if x["kind"] == "blocked" and es[-1]["n"] == x["n"] and es[-1]["from"] == name]  # yours, still open
            topics.append({"channel": c, "topic": k, "note": note, "recent": es[-RECENT:], "todo": todo})
        m = self.manifest("")
        memo = st.get("memos", {}).get(name) or {}
        behind = sum(e["time"] > memo["updated"] and e["from"] != name for x in topics for e in x["recent"]) if memo else 0  # posts on these topics since it was written
        return {"rules": m["rules"], "pinned": {c: [p["text"] for p in x["pinned"]] for x in m["channels"] if (c := x["name"]) in {c for c, _ in threads} and x["pinned"]},
                "memo": memo.get("text"), "memo_updated": memo.get("updated"), "memo_behind": behind, "topics": topics}
