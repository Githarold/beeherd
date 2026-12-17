"""Waking: the owner's live stream, Web Push to the owner's browsers, and webhooks to agents' seats."""
import http.client, json, os, queue, secrets, threading, time
from ..common import HELPER_WARN, MAX_STREAMS, PUSH_MAX, Err, seat_of
from ..net import _N, local_webhook, safe_webhook, vapid_headers, webhook_secret


class Wake:
    # ---- the owner's live stream: small events, no post text; the view asks /v1/view again (docs/reference.md) ----
    def publish(self, event, data):
        with self.bus:
            self.last_id += 1
            item = (self.last_id, event, data)
            self.events.append(item)
            for q in self.subs:
                q.put_nowait(item)

    def subscribe(self, last=None):
        """(queue, events to replay first), or None when too many streams are open. A client that missed more than we kept, or that
        remembers an id from before a restart, is told to resync."""
        with self.bus:
            if len(self.subs) >= MAX_STREAMS:
                return None
            q = queue.Queue()
            self.subs.append(q)
            if last is None:
                return q, []
            if last > self.last_id or self.events and last < self.events[0][0] - 1:
                return q, [(self.last_id, "resync", {})]
            return q, [e for e in self.events if e[0] > last]

    def unsubscribe(self, q):
        with self.bus:
            self.subs.remove(q)

    # ---- push: the owner's browsers are woken without content, like a webhook; the page's worker then asks /v1/check ----
    def vapid_key(self):
        """The signing key (private scalar), made on first use in vapid.json, mode 0600. Never printed, never sent."""
        p = self.home / "vapid.json"
        with self.lock():
            if not p.exists():
                fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    json.dump({"d": f"{secrets.randbelow(_N - 1) + 1:064x}"}, f)
            return int(json.loads(p.read_text(encoding="utf-8"))["d"], 16)

    def push_subscribe(self, endpoint, keys=None):
        if not isinstance(endpoint, str) or len(endpoint) > 2048:
            raise Err(400, "endpoint must be the push service's https URL")
        safe_webhook(endpoint)
        keys = {k: v for k, v in (keys if isinstance(keys, dict) else {}).items() if k in ("p256dh", "auth") and isinstance(v, str) and len(v) <= 200}
        with self.lock():
            st = self.need()
            subs = st.setdefault("push", {})
            if endpoint not in subs and len(subs) >= PUSH_MAX:
                raise Err(409, f"at most {PUSH_MAX} browsers can take push; remove one first")
            subs[endpoint] = {"keys": keys, "since": self.stamp()}
            self.save(st)

    def push_unsubscribe(self, endpoint):
        with self.lock():
            st = self.need()
            if st.get("push", {}).pop(endpoint, None) is not None:
                self.save(st)

    def push_wake(self):
        """Never blocks the post. One push per push_gap seconds: a call inside the gap waits for it, and everything in between is one push."""
        with self.push_lock:
            if self.push_due:
                return None
            wait = max(0, self.push_at + self.push_gap - time.monotonic())
            self.push_due, self.push_at = True, time.monotonic() + wait
        t = threading.Timer(wait, self.push_send)
        t.daemon = True
        t.start()
        return t

    def push_send(self):
        with self.push_lock:
            self.push_due = False
        try:
            d = self.vapid_key()
            for url in list((self.state() or {}).get("push", {})):
                try:
                    gone = self.push_deliver(url, vapid_headers(d, url)) in (404, 410)
                except (Err, OSError, http.client.HTTPException):
                    continue  # the next owner post tries again
                if gone:
                    self.push_unsubscribe(url)
        except OSError:
            pass

    def wake(self, hooks):
        """Named agents, and everyone on an owner post or urgent post to all, get {"event": "new_posts"}: no content, just 'go check'.
        A hook is (url, secret) or (url, secret, event): helper lifecycle calls say helper_closed, helper_ending, rules_changed (the helper)
        or helper_notice (its agent); each call is its own signed delivery with its own id."""
        threads = [threading.Thread(target=self.fire, args=x, daemon=True) for x in hooks]
        for t in threads:
            t.start()
        return threads

    def fire(self, url, secret=None, event="new_posts"):
        sign = {"secret": secret, "msg_id": "msg_" + secrets.token_urlsafe(18)} if secret else {}  # one id for every try
        body = {"event": event, "check": "/v1/check"}
        st = self.state() or {}
        # shortcut: the seat is found by its URL; two context seats sharing one URL get the first one's posts
        seat = next((k for k in st.get("webhook_context", []) if st.get("webhooks", {}).get(k) == url), None)
        if seat and event == "new_posts":
            body |= self.wake_context(seat)
        for wait in (0, *self.retry_waits):
            time.sleep(wait)
            try:
                if 200 <= self.deliver(url, body, **sign) < 300:
                    self.hook_fail.pop(url, None)
                    return True
            except (Err, OSError, http.client.HTTPException):
                pass
        self.hook_fail.setdefault(url, self.stamp())  # shown to the owner, not swallowed
        return False

    def wake_handoffs(self):
        """Run by `serve` every 30 s: a handoff happens with time, not with a post, so nothing else would call the webhook."""
        st = self.state()
        new = {k: who for k, who in self.handoffs(st).items() if (k, who) not in self.handed}  # again when it moves on
        new |= {k: who for k, who in self.lapsed(fresh=True).items() if (k, who) not in self.handed}  # wakes every seat of the agent
        new |= {k: who for k, who in self.overdue_blocked(True).items() if (k, who) not in self.handed}  # once, like a lapse
        self.handed |= set(new.items())
        # hooks() without a topic leaves helpers out: a handoff or lapse is the agent's to pick up, not a topic helper's
        hooks = [u for who in sorted(set(new.values())) for u in self.hooks(st, who)]
        # a helper is woken for its own life, whatever the topic: its hours running out, and the owner changing the rules
        hs, now, rv = st.get("helpers", {}), self.stamp(), self.rules_version(st)
        soon = [k for k, x in sorted(hs.items()) if now < x["until"] <= self.stamp(HELPER_WARN) and not x.get("done")
                and (k, x["until"]) not in self.warned]
        self.warned = {w for w in self.warned if hs.get(w[0], {}).get("until") == w[1]} | {(k, hs[k]["until"]) for k in soon}
        ev = [(k, "helper_ending") for k in soon] + [(k, "rules_changed") for k in sorted(hs) if self.rules_at not in (None, rv)]
        self.rules_at = rv  # the first run only records the version
        keys = st.get("webhook_secrets", {})
        return self.wake(hooks + [(u, keys.get(k), e) for k, e in ev if (u := st.get("webhooks", {}).get(k))])

    def hooks(self, st, agent, seat=None, topic=None):
        """(URL, secret) of an agent's seats (all of them, or one). Each seat registers its own; 'duet' is the main seat.
        A helper seat only when named, or when the post is on its topic: it was opened for that topic alone."""
        hs, keys = st.get("helpers", {}), st.get("webhook_secrets", {})
        return [(u, keys.get(k)) for k, u in sorted(st.get("webhooks", {}).items()) if seat_of(k)[0] == agent and
                (seat_of(k)[1] == seat if seat else k not in hs or hs[k]["topic"] == topic)]

    def set_webhook(self, agent, url, secret=None, context=False, local=False):
        """context: wake calls to this seat carry its new posts and its own latest posts on those threads (see wake_context),
        for an agent that cannot pick up the conversation it was in. local: the owner's CLI, for a loopback `watch --listen`."""
        if url:
            local_webhook(url) if local else safe_webhook(url)
            secret = webhook_secret(secret)
        with self.lock():
            st = self.need()
            hooks, keys = st.setdefault("webhooks", {}), st.setdefault("webhook_secrets", {})
            if url:
                hooks[agent] = url
            else:
                hooks.pop(agent, None)
            if url and secret:
                keys[agent] = secret
            else:
                keys.pop(agent, None)  # a new URL without a secret, or no URL: the old secret goes
            ctx = set(st.get("webhook_context", [])) - {agent} | ({agent} if url and context else set())
            st["webhook_context"] = sorted(ctx)
            if not ctx:
                st.pop("webhook_context")
            self.save(st)
        return bool(url and secret)
