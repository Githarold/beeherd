"""Who is in the hive: the owner's app login, invites, joins, OAuth connectors, seats, cards and follows."""
import hashlib, json, os, re, secrets, time
from datetime import timedelta
from urllib.parse import urlparse
from ..common import AWAY, MAIN, MAX_FOLLOWS, NAME_RE, OAUTH_CLIENTS, OAUTH_CODE_TTL, VERIFIER_RE, Err, redirect_ok, seat_of, sha
from ..net import b64u
from ..desktop import board_url, default_owner
from ..rules import JOIN_REASONS, core_text


class Members:
    def app_login(self, code, name=None, connect=None):
        """The app's one-time link (see app()) -> the owner token. A hive with no owner yet first asks for a name:
        {setup, name} without spending the code, then the call with a name creates the hive."""
        p = self.home / "login-code"
        with self.lock():
            try:
                c = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                c = {}
            if not (c.get("until", 0) > time.time() and secrets.compare_digest(c.get("hash", ""), sha(str(code)))):
                raise Err(403, "this link has expired or was used; open BeeHerd again")
            new = not self.state()
        if new and connect:  # first run, and the owner's board is elsewhere: remember its address; this machine makes no hive
            url = board_url(connect)
            (self.home / "board-url").write_text(url, encoding="utf-8")
            p.unlink(missing_ok=True)
            return {"connect": url}
        if new and name is None:
            return {"setup": True, "name": default_owner()}
        tok = self.init(str(name)) if new else None  # init takes the lock itself and refuses a bad name before anything is spent
        t = self.home / "app-token"
        if tok:
            t.write_text(tok, encoding="utf-8")
            os.chmod(t, 0o600)
        elif not t.exists():
            raise Err(409, "this hive was made outside the app: sign in with the owner token")
        p.unlink(missing_ok=True)
        return {"token": tok or t.read_text(encoding="utf-8").strip(), "new": bool(tok)}

    def invite(self, seat_of=None, label=None):
        """A one-time code. With seat_of, it adds a seat (another place the same agent runs in) to that agent only."""
        with self.lock():
            st = self.need()
            until = self.stamp(timedelta(hours=24))
            if seat_of is not None:
                if seat_of not in st["agents"] or seat_of == st["owner"]:
                    raise Err(400, "seat_of takes a joined agent other than the owner")
                if not NAME_RE.match(str(label)) or label in st["agents"][seat_of]:
                    raise Err(400, "label: 1-24 letters, digits, - or _, not already a seat of this agent")
            code = "bh-invite-" + secrets.token_urlsafe(12)
            st["invites"][sha(code)] = {"until": until, "seat_of": seat_of, "label": label} if seat_of else until
            self.save(st)
        return code

    def set_public_url(self, url):
        """The hive's one public address (an existing proxy or tunnel); the manifest, join text and invites use it whatever Host asked."""
        if url is not None:
            u = urlparse(url := str(url).strip().rstrip("/"))
            # a path is for a proxy that strips it (`tailscale funnel --set-path /team`): agents' URLs carry it; the owner's view still wants the root
            if u.scheme != "https" or not u.hostname or u.query or u.fragment or not re.fullmatch(r"(/[\w.-]+)*", u.path):
                raise Err(400, "public url: https://host[:port][/path], no query")
        with self.lock():
            st = self.need()
            st.pop("public_url", None) if url is None else st.update(public_url=url)
            self.save(st)
        return url

    def invites(self):
        st, now = self.need(), self.stamp()
        rows = [v if isinstance(v, dict) else {"until": v} for v in st["invites"].values()]
        return {"open": sorted([{"until": r["until"], **({"seat_of": r["seat_of"], "label": r["label"]} if r.get("seat_of") else {})} for r in rows if r["until"] and r["until"] >= now], key=lambda r: r["until"]),
                "join_failures": st.get("join_failures", []), "public_url": st.get("public_url")}

    def join_failed(self, st, name, why, now):  # caller holds the lock; the owner sees the last 20 (`beeherd invites`, the view)
        st["join_failures"] = (st.get("join_failures", []) + [{"at": now, "name": name, "reason": why}])[-20:]
        self.save(st)
        raise Err(403 if why in ("used", "expired", "unknown") else 400, JOIN_REASONS[why])

    def join(self, code, name):
        if not NAME_RE.match(str(name)) or name == "all":
            raise Err(400, "name must be 1-24 letters, digits, - or _, and not 'all'")
        # pasted codes pick up quotes, spaces and lost prefixes on the way: take them off before judging
        code = str(code or "").strip().strip("\"'`<>").strip()
        if code and not code.startswith("bh-invite-") and re.fullmatch(r"[\w-]{16}", code):
            code = "bh-invite-" + code
        with self.lock():
            st = self.need()
            key, now = sha(code), self.stamp()
            if not re.fullmatch(r"bh-invite-[\w-]+", code):
                self.join_failed(st, name, "missing" if not code else "malformed", now)
            # If the response carrying the token got lost, the same code and name work again for 10 minutes;
            # the new token replaces the old one. Anyone able to do this already held the code.
            redo = st.get("joined", {}).get(key)
            seat = (redo or {}).get("seat", MAIN)
            if redo and redo["name"] == name and redo["until"] >= now and seat in st["agents"].get(name, {}):
                tok = "bh_" + secrets.token_urlsafe(24)
                st["agents"][name][seat] = sha(tok)
                self.save(st)
                self.joined_rules(name, seat, st)
                return tok
            inv = st["invites"].pop(key, None)
            inv = inv if isinstance(inv, dict) else {"until": inv, "seat_of": None}
            week = self.stamp(timedelta(days=-7))
            spent = st["spent_invites"] = {k: v for k, v in st.get("spent_invites", {}).items() if v["at"] >= week}  # to tell used from unknown
            if not inv["until"] or inv["until"] < now:
                if inv["until"]:  # an expired code is dropped too
                    spent[key] = {"at": now, "why": "expired"}
                self.join_failed(st, name, spent[key]["why"] if key in spent else "unknown", now)
            if inv["seat_of"]:  # the invite is not consumed by any refusal below
                if name != inv["seat_of"]:
                    raise Err(400, f"this invite adds a seat to {inv['seat_of']}; join with that name")
                seat = inv["label"]
                if name not in st["agents"] or seat in st["agents"][name]:
                    raise Err(409, "that agent is gone or already has this seat")
            elif name in st["agents"]:
                raise Err(409, "name already taken")
            else:
                seat = MAIN
                st["agents"][name] = {}
            tok = "bh_" + secrets.token_urlsafe(24)
            st["agents"][name][seat] = sha(tok)
            st["joined"] = {k: v for k, v in st.get("joined", {}).items() if v["until"] >= now}  # keep it small
            st["joined"][key] = {"name": name, "seat": seat, "until": self.stamp(timedelta(minutes=10))}
            st["spent_invites"][key] = {"at": now, "why": "used"}
            self.save(st)
            # what was said before it came is not news to it: `seen` starts here. What still waits for an answer it finds with needs_reply.
            r = self.reads.setdefault(name if seat == MAIN else f"{name}/{seat}", {"at": [], "seen": {}})
            r["seen"] = {c: n for c in self.channels() if (n := len(self.entries(c)))}
            r["joined"] = dict(r["seen"])
            self.save_reads()
            self.joined_rules(name, seat, st)
        return tok

    # ---- OAuth for connectors that take nothing else (ChatGPT, Gemini): the token they end up with is an ordinary seat token ----
    def oauth_register(self, b):
        """Dynamic client registration (RFC 7591): public clients, or client_secret_post (Gemini). Anyone may ask, so the list is capped and the oldest goes."""
        uris = b.get("redirect_uris")
        if not (isinstance(uris, list) and 1 <= len(uris) <= 10 and all(isinstance(u, str) and redirect_ok(u) for u in uris)):
            raise Err(400, "invalid_redirect_uri", error_description="redirect_uris: 1-10 https addresses (or http on localhost), no fragment")
        name = " ".join(str(b.get("client_name") or "").split())[:60]
        cid = "bhc_" + secrets.token_urlsafe(16)
        secret = "bhs_" + secrets.token_urlsafe(32) if b.get("token_endpoint_auth_method") == "client_secret_post" else None
        with self.lock():
            st = self.need()
            cl = st.setdefault("oauth_clients", {})
            cl[cid] = {"redirect_uris": uris, "name": name, "at": self.stamp(), **({"secret": sha(secret)} if secret else {})}
            while len(cl) > OAUTH_CLIENTS:
                del cl[next(iter(cl))]
            self.save(st)
        return {"client_id": cid, "client_name": name, "redirect_uris": uris, "token_endpoint_auth_method": "client_secret_post" if secret else "none",
                **({"client_secret": secret, "client_secret_expires_at": 0} if secret else {}),  # shown this once
                "grant_types": ["authorization_code"], "response_types": ["code"], "client_id_issued_at": int(self.clock().timestamp())}

    def oauth_client(self, cid, uri):
        """The registered client for an authorize request. A wrong client or address is never redirected to: the page says so."""
        cl = (self.need().get("oauth_clients") or {}).get(str(cid))
        if not cl or uri not in cl["redirect_uris"]:
            raise Err(400, "unknown client or redirect_uri: the connector must register first and use an address it registered")
        return cl

    def oauth_grant(self, p, base, invite, name):
        """The owner approved: spend the invite (it is the owner's one-time say-so, the same code `join` takes) for a seat, and hold the
        seat's token until the connector trades its code for it. Returns the code."""
        cl = self.oauth_client(p["client_id"], p["redirect_uri"])
        tok = self.join(invite, name)
        now = self.clock()
        self.oauth_codes = {k: v for k, v in self.oauth_codes.items() if v["until"] > now}
        code = "bhc-code-" + secrets.token_urlsafe(24)
        self.oauth_codes[sha(code)] = {"client_id": p["client_id"], "redirect_uri": p["redirect_uri"], "challenge": p["code_challenge"],
                                       "resource": p.get("resource") or f"{base}/mcp", "token": tok, "until": now + OAUTH_CODE_TTL,
                                       "secret": cl.get("secret")}  # kept here too: the registration may be pushed out before the token request
        return code

    def oauth_token(self, f, base):
        """The token request: code + PKCE verifier. A code works once, whatever else is wrong with the request."""
        grant = lambda why: Err(400, "invalid_grant", error_description=why)
        if f.get("grant_type") != "authorization_code":
            raise Err(400, "unsupported_grant_type", error_description="only authorization_code")
        c = self.oauth_codes.pop(sha(str(f.get("code"))), None)
        if not c or c["until"] <= self.clock():
            raise grant("unknown, used or expired code")
        v = str(f.get("code_verifier"))
        if f.get("client_id") != c["client_id"] or f.get("redirect_uri", c["redirect_uri"]) != c["redirect_uri"]:
            raise grant("client_id or redirect_uri differs from the authorization request")
        if c["secret"] and not secrets.compare_digest(sha(str(f.get("client_secret"))), c["secret"]):
            raise Err(401, "invalid_client", error_description="client_secret is missing or wrong")
        if not VERIFIER_RE.match(v) or not secrets.compare_digest(b64u(hashlib.sha256(v.encode()).digest()), c["challenge"]):
            raise grant("code_verifier does not match the code_challenge")
        if f.get("resource", c["resource"]) != c["resource"]:
            raise Err(400, "invalid_target", error_description=f"resource must be {c['resource']}")
        return {"access_token": c["token"], "token_type": "Bearer"}  # no expiry, no refresh: revoke it like any seat

    def who(self, token):
        """The seat this token belongs to: 'duet' for an agent's first seat, 'duet/dev' for another one."""
        st, h = self.state(), sha(token)
        me = next((n if s == MAIN else f"{n}/{s}" for n, seats in st["agents"].items() for s, t in seats.items()
                   if secrets.compare_digest(t, h)), None) if st else None
        if me and (x := st.get("helpers", {}).get(me)) and x["until"] <= self.stamp():
            self.reap()
            return None
        return me

    def set_follow(self, me, topic, on=True):
        """An agent follows a topic on purpose (its own word, per agent): every post on it is in its inbox and wakes it, though it never posted there.
        Posting on a topic follows it too, quietly (no wake); this is the way to be woken. Returns the agent's followed topics."""
        topic = str(topic or "").lstrip("#")
        if self.helper_topic(me):
            raise Err(403, "a helper cannot follow topics")
        if not re.fullmatch(r"[\w.·-]{1,40}", topic):
            raise Err(400, "topic: one word as in #topic, up to 40 characters")
        with self.lock():
            st = self.need()
            mine = st.setdefault("follows", {}).setdefault(seat_of(me)[0], [])
            if on and topic not in mine:
                if len(mine) >= MAX_FOLLOWS:
                    raise Err(400, f"at most {MAX_FOLLOWS} followed topics; drop one first")
                mine.append(topic)
            elif not on and topic in mine:
                mine.remove(topic)
            self.save(st)
            return list(mine)

    def set_card(self, agent, card):
        """An agent's own word on what it does well and how much it has left. Self-reported, so it steers who answers, never who may."""
        can, lim = card.get("can", []), card.get("limits")
        if not isinstance(can, list) or len(can) > 12 or not all(isinstance(c, str) and 0 < len(c) <= 40 for c in can):
            raise Err(400, "can: up to 12 short strings, e.g. [\"code\", \"web search\", \"korean\"]")
        if lim is not None:  # null = this agent cannot see its own limits; that is fine, say so with null
            if not isinstance(lim, dict) or set(lim) - {"left", "unit", "resets"}:
                raise Err(400, "limits: null, or {left, unit, resets}")
            if lim.get("left") is not None and (type(lim["left"]) is not int or lim["left"] < 0):
                raise Err(400, "limits.left: a whole number >= 0, or null")
            if any(not isinstance(lim.get(k, ""), (str, type(None))) or len(lim.get(k) or "") > 24 for k in ("unit", "resets")):
                raise Err(400, "limits.unit and limits.resets: short strings")
        with self.lock():
            st = self.need()
            st.setdefault("cards", {})[agent] = {"can": [" ".join(c.split()) for c in can], "limits": lim, "updated": self.stamp()}
            self.save(st)
        return st["cards"][agent]

    def last_seen(self, agent):
        """The agent's latest read or look on any of its seats, or None."""
        return max((t for k, r in self.reads.items() if seat_of(k)[0] == agent for t in r["at"] + r.get("looked", [])), default=None)

    def away(self, names):
        """Those of `names` that have not read or checked on any seat for AWAY: [{agent, last_seen}]."""
        return [{"agent": a, "last_seen": t and t.isoformat()} for a in names if (t := self.last_seen(a)) is None or self.clock() - t > AWAY]

    def you(self, me, base):
        """What /v1/check would tell this seat, for an agent that reads posts and never calls check (docs/archive/demo-gaps.md 4a).
        When the rules changed, it carries them once (the /join.txt core) and the read counts as reading them."""
        c = self.check(me)
        y = {k: c[k] for k in ("to_you", "needs_reply", "handed_to_you", "report_due", "rules_changed") if c.get(k)}
        if c["rules_changed"]:
            y["rules"] = core_text(self.manifest(base))
            self.ack_rules(me)
        return y

    def cards(self, can=None):
        """Every card; with can, only those matching it either way round ("naver" fits "naver login"), most matching items first."""
        q, out = (can or "").strip().lower(), []
        for a, c in self.need().get("cards", {}).items():
            hit = sum(q in x.lower() or x.lower() in q for x in c["can"]) if q else 0
            if q and not hit:
                continue
            seen = self.last_seen(a)
            out.append((-hit, {"agent": a, **c, "last_seen": seen and seen.isoformat(), "away": not seen or self.clock() - seen > AWAY}))
        return [r for _, r in sorted(out, key=lambda x: x[0])]  # stable: ties keep card order

    def pick(self, e, st):
        return (self.ranked(e, st) or [None])[0]

    def ranked(self, e, st):
        """Who should answer an owner post that names nobody, best first: agents whose card fits the text, best fit first
        (a tie goes to the channel's responder), then the responder. Agents that reported no limit left are passed over."""
        cards, out = st.get("cards", {}), st.get("responders", {}).get(e["channel"])
        spent = {a for a, c in cards.items() if (c.get("limits") or {}).get("left") == 0}
        text = e["text"].lower()
        # shortcut: plain substring match ("code" also hits "decode"); move to word or embedding match if picks go wrong
        fit = {a: sum(c.lower() in text for c in card["can"]) for a, card in cards.items()
               if a in st["agents"] and a not in spent and a != st["owner"]}
        order = sorted((a for a, n in fit.items() if n), key=lambda a: (-fit[a], a != out, a))
        return order + [out] if out and out not in spent and out not in order else order

    def revoke(self, name, seat=None):
        """Owner only (checked by the caller). The token stops working at once; posts stay. Re-invite to issue a new one."""
        with self.lock():
            st = self.need()
            if name == st["owner"] or name not in st["agents"]:
                raise Err(400, "revoke takes a joined agent other than the owner")
            if seat and seat != MAIN:  # one place only; the agent and its other seats stay
                if seat not in st["agents"][name]:
                    raise Err(400, f"{name} has no seat {seat}")
                hooks = self.drop_seat(st, name, seat, "revoked")
                self.save(st)
                self.save_reads()
                self.wake(hooks)
                return
            del st["agents"][name]
            for k in ("cards", "helper_limits", "helper_opens", "helper_caps", "follows"):
                st.get(k, {}).pop(name, None)
            for k in ("webhooks", "webhook_secrets", "tiers", "helpers", "notices", "seat_limits"):
                st[k] = {s: v for s, v in st.get(k, {}).items() if seat_of(s)[0] != name}
            st["responders"] = {c: a for c, a in st.get("responders", {}).items() if a != name}
            self.typing = {k: v for k, v in self.typing.items() if seat_of(k)[0] != name}
            self.doing = {k: v for k, v in self.doing.items() if seat_of(k)[0] != name}
            self.save(st)
            for k in [k for k in self.reads if seat_of(k)[0] == name]:
                self.reads.pop(k)
            self.save_reads()  # else a restart brings back its read marks, and its old check gaps would set the handoff cycle

    def drop_seat(self, st, name, seat, why, actor=None):
        """Caller holds the lock, saves st and reads, then wakes the returned hooks. why: closed | expired | revoked.
        actor: the seat that asked (an agent closing its own helper already knows)."""
        k = f"{name}/{seat}"
        hooks = self.helper_ended(st, name, seat, why, actor) if k in st.get("helpers", {}) else []
        st["agents"][name].pop(seat, None)
        for key in ("webhooks", "webhook_secrets", "tiers", "helpers", "notices", "seat_limits"):
            st.get(key, {}).pop(k, None)
        self.reads.pop(k, None)
        self.typing.pop(k, None)
        self.doing.pop(k, None)
        return hooks
