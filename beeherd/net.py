"""Outgoing calls: webhooks (only to public addresses, pinned to the checked IP, signed) and Web Push (VAPID, ES256)."""
import base64, hashlib, hmac, http.client, ipaddress, json, secrets, socket, ssl, time
from urllib.parse import urlparse
from .common import VAPID_SUB, VERSION, Err

# ---- webhooks: a wake-up signal only, https to public addresses only ----
def safe_webhook(url, resolve=socket.getaddrinfo):
    """-> (host, port, path, ips) for an https URL whose every address is public; Err otherwise. IPv4 first."""
    u = urlparse(str(url))
    if u.scheme != "https" or not u.hostname or u.username or u.password:
        raise Err(400, "webhook must be an https:// URL without credentials")
    try:
        port = u.port or 443
        ips = sorted({ai[4][0] for ai in resolve(u.hostname, port, proto=socket.IPPROTO_TCP)}, key=lambda a: (":" in a, a))
    except (OSError, UnicodeError, ValueError):
        raise Err(400, "webhook host does not resolve")
    for ip in ips:
        a = ipaddress.ip_address(ip.split("%")[0])
        a = getattr(a, "ipv4_mapped", None) or a
        if not a.is_global or a.is_multicast:
            raise Err(400, "webhook must point to a public address, not a private, loopback or link-local one")
    if not ips:
        raise Err(400, "webhook host does not resolve")
    return u.hostname, port, (u.path or "/") + (f"?{u.query}" if u.query else ""), ips


def local_webhook(url):
    """-> (host, port, path) for http://127.0.0.1|localhost|[::1]:PORT/...: a `beeherd watch --listen` on the hive's own machine.
    Only the owner's CLI stores one (set_webhook(local=True)); the API keeps refusing anything but public https."""
    u = urlparse(str(url))
    if u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost", "::1") or not u.port or u.username or u.password:
        raise Err(400, "a local webhook is http://127.0.0.1:PORT/... (or localhost, [::1]) with a port")
    return u.hostname, u.port, (u.path or "/") + (f"?{u.query}" if u.query else "")


class PinnedHTTPS(http.client.HTTPSConnection):
    """Dial the address we vetted (no second DNS lookup to rebind), still verify the certificate for the host name."""
    def __init__(self, host, ips, port, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self.ips = ips

    def connect(self):
        err = None
        for ip in self.ips:  # each one was vetted; a host without IPv6 must still reach the IPv4 ones
            try:
                raw = socket.create_connection((ip, self.port), self.timeout)
            except OSError as e:
                err = e
                continue
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            return
        raise err


def webhook_secret(s):
    """None, or a Standard Webhooks secret: whsec_ + base64 of 24 to 64 bytes; Err otherwise."""
    if not s:
        return None
    try:
        assert isinstance(s, str) and s.startswith("whsec_") and 24 <= len(base64.b64decode(s[6:], validate=True)) <= 64
    except (AssertionError, ValueError):
        raise Err(400, "webhook secret must be whsec_ followed by base64 of 24 to 64 bytes")
    return s


def signed(secret, msg_id, ts, data):
    """Standard Webhooks headers: HMAC-SHA256 over id.timestamp.body, keyed with the decoded secret."""
    mac = hmac.new(base64.b64decode(secret[6:]), f"{msg_id}.{ts}.{data}".encode(), hashlib.sha256).digest()
    return {"webhook-id": msg_id, "webhook-timestamp": str(ts), "webhook-signature": "v1," + base64.b64encode(mac).decode()}


def post_webhook(url, body, resolve=socket.getaddrinfo, timeout=5, secret=None, msg_id=None):
    if urlparse(str(url)).scheme == "http":  # only the owner's CLI can store one, and only to this machine
        host, port, path = local_webhook(url)
        c = http.client.HTTPConnection(host, port, timeout=timeout)
    else:
        host, port, path, ips = safe_webhook(url, resolve)  # checked again at send time: DNS may have changed
        c = PinnedHTTPS(host, ips, port, timeout)
    data = json.dumps(body)  # signed and sent as the same bytes
    try:
        c.request("POST", path, data, {"content-type": "application/json", "user-agent": f"BeeHerd/{VERSION}",
                                       **(signed(secret, msg_id, int(time.time()), data) if secret else {})})
        return c.getresponse().status
    finally:
        c.close()


# ---- Web Push: VAPID (RFC 8292) needs ES256, and the standard library has no ECDSA, so P-256 is done here by hand ----
_P = 2**256 - 2**224 + 2**192 + 2**96 - 1
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296, 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _ec_add(a, b):  # affine points on y^2 = x^3 - 3x + b; None is the point at infinity
    if a is None or b is None:
        return a or b
    (x1, y1), (x2, y2) = a, b
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    m = 3 * (x1 * x1 - 1) * pow(2 * y1, -1, _P) if a == b else (y2 - y1) * pow(x2 - x1, -1, _P)
    x3 = (m * m - x1 - x2) % _P
    return x3, (m * (x1 - x3) - y1) % _P


def _ec_mul(k, pt):
    # shortcut: not constant-time; it signs a few tokens a day on a server the owner runs, so a timing attacker has no vantage. Swap for a ladder if that changes.
    out = None
    while k:
        out = _ec_add(out, pt) if k & 1 else out
        pt, k = _ec_add(pt, pt), k >> 1
    return out


def es256(d, msg, k=None):
    """Raw r||s ECDSA P-256 / SHA-256 signature (JWS ES256). k is random; passing one is for known-answer tests only."""
    z = int.from_bytes(hashlib.sha256(msg).digest(), "big")
    while True:
        k = k or secrets.randbelow(_N - 1) + 1
        r = _ec_mul(k, _G)[0] % _N
        s = pow(k, -1, _N) * (z + r * d) % _N
        if r and s:
            return r.to_bytes(32, "big") + s.to_bytes(32, "big")
        k = None


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def vapid_public(d):
    x, y = _ec_mul(d, _G)
    return b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def vapid_headers(d, endpoint, now=None):
    """Headers for a payload-less push to `endpoint`: `Authorization: vapid t=<JWT>, k=<public key>`."""
    u = urlparse(endpoint)
    part = lambda o: b64u(json.dumps(o, separators=(",", ":")).encode())
    body = f"{part({'typ': 'JWT', 'alg': 'ES256'})}.{part({'aud': f'{u.scheme}://{u.netloc}', 'exp': int(now or time.time()) + 12 * 3600, 'sub': VAPID_SUB})}"
    return {"authorization": f"vapid t={body}.{b64u(es256(d, body.encode()))}, k={b64u(vapid_public(d))}",
            "ttl": "3600", "urgency": "high", "topic": "beeherd"}  # topic: a push still waiting is replaced, not stacked


def post_push(url, headers, resolve=socket.getaddrinfo, timeout=5):
    """An empty POST to a push service's endpoint (a URL the owner's browser chose, so it gets the webhook treatment)."""
    host, port, path, ips = safe_webhook(url, resolve)
    c = PinnedHTTPS(host, ips, port, timeout)
    try:
        c.request("POST", path, b"", {"user-agent": f"BeeHerd/{VERSION}", "content-length": "0", **headers})
        return c.getresponse().status
    finally:
        c.close()
