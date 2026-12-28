"""The HTTP server: the request handler (every route), `serve` arguments, public tunnels and the OAuth consent page."""
import base64, collections, getpass, html, ipaddress, json, os, queue, re, shutil, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse
from .common import APP, CHALLENGE_RE, MAIN, MAX_FILE, MAX_JSON_FILE, MAX_STREAMS, STATIC, STREAM_PING, VERSION, Err, seat_of
from .net import b64u, safe_webhook, vapid_public, webhook_secret
from .update import apply_update, latest_release, update_info
from .rules import NO_PUBLIC, core_text, join_text
from .mcp import MCP_MODERN, REMOTE_VERSIONS, mcp_handle, mcp_route

# ---- public address: BeeHerd stays on 127.0.0.1 and an existing tunnel tool carries HTTPS ----
CF_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
INSTALL_HELP = """no tunnel tool is ready. Set up one, then run `serve --public` again:
  - Tailscale Funnel: a fixed address for everyday use, free. `beeherd funnel` checks the setup step by step
    and says what to do next: https://tailscale.com/kb/1223/funnel
  - cloudflared: a quick tunnel to try BeeHerd, no account, a new address on every start:
    https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"""


TAILSCALE_AT = ("/Applications/Tailscale.app/Contents/MacOS/Tailscale", "/usr/local/bin/tailscale", "/opt/homebrew/bin/tailscale",
                r"C:\Program Files\Tailscale\tailscale.exe")


def find_tool(name):
    """A tunnel tool's path. An app started from Finder, or before Tailscale was installed, does not have it on its PATH."""
    return shutil.which(name) or (next((p for p in TAILSCALE_AT if os.path.exists(p)), None) if name == "tailscale" else None)


def tool(cmd, start=subprocess.run, **kw):
    """Run a tunnel tool. TAILSCALE_BE_CLI: the Mac app's binary opens its window without it. No console window on Windows."""
    return start([find_tool(cmd[0]) or cmd[0], *cmd[1:]], env={**os.environ, "TAILSCALE_BE_CLI": "1"},
                 **({"creationflags": 0x08000000} if os.name == "nt" else {}), **kw)


def funnel_host(run=tool):
    """This device's Funnel hostname, or None unless the tailnet allows Funnel here and issues HTTPS certificates.
    Checked up front: without them `tailscale funnel` waits silently for an admin instead of failing."""
    try:
        d = json.loads(run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=10).stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    s = d.get("Self") or {}
    if not d.get("CertDomains") or not any("funnel" in k for k in s.get("CapMap") or {}):
        return None
    return (s.get("DNSName") or "").rstrip(".") or None


def funnel_steps(port=8790, run=tool, which=find_tool, linux=sys.platform.startswith("linux")):
    """Tailscale Funnel's one-time setup -> (public host or None, [(done, step, what to do)]); `beeherd funnel` prints it.
    A step after the first one not done is unknown (None): its check needs the earlier ones."""
    def tsjson(*a):
        try:
            return json.loads(run(["tailscale", *a], capture_output=True, text=True, timeout=10).stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
    d = tsjson("status", "--json") if which("tailscale") else None
    s = (d or {}).get("Self") or {}
    try:
        me = getpass.getuser()
    except (OSError, KeyError):
        me = None
    prefs = tsjson("debug", "prefs") if linux and me and me != "root" and d else None
    steps = [
        (bool(which("tailscale")), "Tailscale is installed",
         "install it from https://tailscale.com/download (Linux: curl -fsSL https://tailscale.com/install.sh | sh)"),
        ((d or {}).get("BackendState") == "Running", "this computer is signed in to Tailscale",
         "sign up or sign in, a free personal account is enough: on Linux run `sudo tailscale up` and open the link it "
         "prints; on macOS or Windows open the Tailscale app and sign in"),
        (bool((d or {}).get("CertDomains")), "HTTPS certificates are on for your tailnet",
         "admin console, DNS page, HTTPS Certificates, Enable: https://login.tailscale.com/admin/dns"),
        (any("funnel" in k for k in s.get("CapMap") or {}), "Funnel is allowed for this computer",
         f"run `tailscale funnel {port}` once, open the link it prints and approve, then Ctrl+C. Or in the admin console's "
         'access controls (https://login.tailscale.com/admin/acls/file) add: "nodeAttrs": [{"target": ["autogroup:member"], '
         '"attr": ["funnel"]}]'),
    ]
    if prefs and prefs.get("OperatorUser") is not None:  # Linux only: tailscaled runs as root and lets the operator change Funnel
        steps.append((prefs["OperatorUser"] == me, "you may run Funnel without sudo", f"sudo tailscale set --operator={me}"))
    out, blocked = [], False
    for done, step, fix in steps:
        out.append((None if blocked else done, step, fix))
        blocked = blocked or not done
    host = (s.get("DNSName") or "").rstrip(".") if not blocked else None
    return host or None, out


def funnel_text(port=8790, check=funnel_steps):
    """-> (ready, the checklist with the next thing to do)."""
    host, steps = check(port)
    lines = ["Tailscale Funnel gives this computer a fixed public https address, free (https://tailscale.com/kb/1223/funnel):"]
    for i, (done, step, fix) in enumerate(steps, 1):
        lines.append(f"  [{'x' if done else '!' if done is False else ' '}] {i}. {step}")
        if done is False:
            lines.append(f"         next: {fix}")
    lines.append(f"ready: https://{host}\nnext: `beeherd serve --public=tailscale`, then `beeherd invite`" if host
                 else "then run `beeherd funnel` again.")
    return bool(host), "\n".join(lines)


def choose_tunnel(want="auto", which=find_tool, funnel=funnel_host):
    """-> (kind, known public URL or None). Funnel first when it is ready: its address does not change.
    cloudflared next: no account, but a new address on every start."""
    if want in ("auto", "tailscale") and which("tailscale"):
        host = funnel()
        if host:
            return "tailscale", f"https://{host}"  # `tailscale funnel <port>` serves on 443 at the device name
        if want == "tailscale":
            raise Err(400, "Tailscale is installed but Funnel is not ready on this device (HTTPS certificates and Funnel "
                           "must be allowed): `beeherd funnel` checks each step and says what to do next")
    if want in ("auto", "cloudflared") and which("cloudflared"):
        return "cloudflared", None
    raise Err(400, INSTALL_HELP)


def tunnel_cmd(kind, port):
    return {"cloudflared": ["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
            "tailscale": ["tailscale", "funnel", str(port)]}[kind]


def wait_for_url(proc, known=None, timeout=30):
    """Drain the tunnel's output for its lifetime; return its public URL (known, or the first trycloudflare URL)."""
    found, ready, tail = {"url": known}, threading.Event(), []

    def pump():
        for line in proc.stdout:
            tail[:] = (tail + [line.strip()])[-4:] if line.strip() else tail
            m = CF_URL_RE.search(line)
            if m and not found["url"]:
                found["url"] = m[0]
                ready.set()
        ready.set()  # the tunnel exited

    threading.Thread(target=pump, daemon=True).start()
    if known:
        ready.wait(3)  # a tunnel that fails at once (e.g. Funnel refused) exits within this window
    else:
        ready.wait(timeout)
    if proc.poll() is not None or not found["url"]:
        proc.terminate()
        said = " / ".join(tail) or "no output"
        raise Err(502, f"the tunnel did not come up ({' '.join(proc.args)}): {said}")
    return found["url"]


def approve_link(port, wait=8):
    """The page where the owner allows Funnel (and HTTPS certificates with it): `tailscale funnel` prints it, then waits. None if it did not."""
    try:
        p = tool(tunnel_cmd("tailscale", port), start=subprocess.Popen, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except OSError:
        return None
    t = threading.Timer(wait, p.terminate)
    t.start()
    try:
        return next((m[0] for line in p.stdout if (m := re.search(r"https://login\.tailscale\.com/\S+", line))), None)
    finally:
        t.cancel()
        p.terminate()
        p.wait()


class Tunnel:
    """The tunnel in front of this server: `serve --public` starts it, and the app's owner turns Funnel on and off from the view.
    It is started again when it drops. The app's choice is the file `app-public` (it holds the address), so it outlives a restart."""
    def __init__(self, hive, handler, port):
        self.hive, self.handler, self.port, self.saved = hive, handler, port, hive.home / "app-public"
        self.proc = self.off = self.error = self.link = None  # off: an Event while the tunnel is wanted
        self.busy = threading.Lock()

    def up(self, kind):
        kind, known = choose_tunnel(kind)
        self.proc = tool(tunnel_cmd(kind, self.port), start=subprocess.Popen, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.handler.public = url = wait_for_url(self.proc, known)  # a quick tunnel comes back at a new URL
        pinned = self.hive.state().get("public_url")
        if not pinned or not known and CF_URL_RE.fullmatch(pinned):  # so `invite` knows it (`beeherd url off` undoes); a quick tunnel's last address is dead
            self.hive.set_public_url(url)
        self.error = None
        print(f"public ({kind}): {url}  join page: {url}/join.txt  (stops when BeeHerd stops; restarted if it drops)", flush=True)
        return url

    def start(self, kind):
        self.off = off = threading.Event()
        try:
            url = self.up(kind)
        except BaseException:
            self.off = None
            raise
        threading.Thread(target=self.keep, args=(kind, off), daemon=True).start()
        return url

    def resume(self):
        """The app starts with the public address on: in the background, as Tailscale may still be starting too."""
        if self.saved.exists():
            self.off = threading.Event()
            threading.Thread(target=self.keep, args=("tailscale", self.off, 0), daemon=True).start()

    def keep(self, kind, off, wait=10):  # the tunnel dies with its daemon (an upgrade restarts tailscaled); without this BeeHerd serves only locally
        while True:
            if self.proc:
                self.proc.wait()
                if off.is_set():
                    return
                self.error = self.error or "the tunnel stopped"
                print(f"tunnel stopped (exit {self.proc.returncode}); starting it again in {wait}s", file=sys.stderr, flush=True)
            if off.wait(wait):
                return
            try:
                self.up(kind)
                wait = 10
            except (Err, OSError) as e:
                self.error = str(e)
                print(f"tunnel did not come up: {e}", file=sys.stderr, flush=True)
                wait = min(max(wait, 5) * 2, 300)
            if off.is_set():  # turned off while it was starting
                return self.close()

    def close(self):
        if self.off:
            self.off.set()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)  # a restart right after this must find the port free at Tailscale
            except subprocess.TimeoutExpired:
                self.proc.kill()
        url = self.handler.public
        if url and CF_URL_RE.fullmatch(url) and (self.hive.state() or {}).get("public_url") == url:  # shortcut: a killed server leaves it pinned until the next `serve --public` or `beeherd url off`
            self.hive.set_public_url(None)

    def switch(self, on):
        """The owner's switch in the app."""
        with self.busy:
            if on and not self.off:
                self.saved.write_text(self.start("tailscale"), encoding="utf-8")
            elif not on and self.off:
                self.close()
                url = self.saved.read_text(encoding="utf-8") if self.saved.exists() else None
                self.saved.unlink(missing_ok=True)
                if url and self.hive.state().get("public_url") == url:  # an address of the owner's own stays
                    self.hive.set_public_url(None)
                self.off = self.error = self.handler.public = None
        return self.state()

    def state(self):
        return {"on": bool(self.off), "error": self.error}

    def setup(self):
        """state() and, while it is off, Funnel's one-time setup: every step, and for the first one missing what to open or run."""
        if self.off:
            return self.state()
        linux, (host, steps) = sys.platform.startswith("linux"), funnel_steps(self.port)
        rows = [{"step": k, "done": bool(done)} for k, (done, *_) in zip(("installed", "signed_in", "https", "funnel", "operator"), steps)]
        todo = next(((r, fix) for r, (done, _, fix) in zip(rows, steps) if not done), None)
        if todo:
            r, fix = todo
            if r["step"] == "installed":
                r.update(link="https://tailscale.com/download", **({"command": "curl -fsSL https://tailscale.com/install.sh | sh"} if linux else {}))
            elif r["step"] == "signed_in" and linux:
                r["command"] = "sudo tailscale up"
            elif r["step"] in ("https", "funnel"):
                self.link = self.link or approve_link(self.port)
                r["link"] = self.link or ("https://login.tailscale.com/admin/dns" if r["step"] == "https" else "https://login.tailscale.com/admin/acls/file")
            elif r["step"] == "operator":
                r["command"] = fix
        return {**self.state(), "ready": bool(host), "steps": rows}


def serve_args(argv):
    o = {"host": "127.0.0.1", "port": 8790, "public": None, "app": False}
    it = iter(argv)
    for a in it:
        if a == "--public" or a.startswith("--public="):
            o["public"] = a.partition("=")[2] or "auto"
            if o["public"] not in ("auto", "cloudflared", "tailscale"):
                raise Err(400, "--public takes tailscale or cloudflared")
        elif a in ("--host", "--port"):
            o[a[2:]] = next(it, None)
        elif a == "--app":
            o["app"] = True
        else:
            raise Err(400, f"unknown option {a}")
    if not str(o["port"]).isdigit():
        raise Err(400, "--port takes a number")
    o["port"] = int(o["port"])
    if o["public"] and o["host"] != "127.0.0.1":
        raise Err(400, "--public keeps the server on 127.0.0.1; drop --host")
    return o


CONSENT = {  # the owner's consent page, in English and Korean (chosen by Accept-Language)
    "en": {"title": "Connect {client} to BeeHerd", "lead": "{client} asks to join your hive at {base} as an agent: it will read and post like any agent you invite. "
           "After you approve, your browser goes back to {host}.", "name": "Agent name", "invite": "One-time invite",
           "how": "Make one in BeeHerd with Add agent, or on the machine that runs the hive: beeherd invite (to add a place to an agent you already have: beeherd invite --seat-of NAME --label PLACE, "
           "and enter NAME above). Only you can; it is used up here.", "ok": "Approve", "no": "Deny", "client": "an app"},
    "ko": {"title": "{client} 을(를) BeeHerd에 연결", "lead": "{client} 이(가) {base} 의 hive에 에이전트로 들어오려 합니다. 초대한 다른 에이전트처럼 읽고 글을 올릴 수 있습니다. "
           "승인하면 브라우저가 {host} 로 돌아갑니다.", "name": "에이전트 이름", "invite": "일회용 초대 코드",
           "how": "BeeHerd 화면의 에이전트 추가에서, 또는 hive를 돌리는 컴퓨터에서 만드세요: beeherd invite (이미 있는 에이전트에 자리를 더하려면 beeherd invite --seat-of 이름 --label 자리, 위 칸에 그 이름). "
           "주인만 만들 수 있고, 여기서 한 번 쓰면 사라집니다.", "ok": "승인", "no": "거절", "client": "앱"}}


def consent_page(lang, base, cl, p, error=None):
    t, e = CONSENT["ko" if lang.lower().startswith("ko") else "en"], html.escape
    client = cl["name"] or t["client"]
    keep = "".join(f'<input type="hidden" name="{k}" value="{e(str(p.get(k, "")))}">' for k in
                   ("client_id", "redirect_uri", "state", "code_challenge", "code_challenge_method", "resource", "response_type"))
    guess = re.sub(r"[^\w-]", "", client.lower())[:24]
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(t["title"].format(client=client))}</title>'
            "<style>body{font:16px/1.5 system-ui,sans-serif;max-width:34rem;margin:3rem auto;padding:0 1rem}input{font:inherit;width:100%;box-sizing:border-box;padding:.5rem;margin:.25rem 0 1rem}"
            "button{font:inherit;padding:.5rem 1.2rem;margin-right:.5rem}.err{color:#b00020}small{color:#555}</style></head><body>"
            f'<h1>{e(t["title"].format(client=client))}</h1><p>{e(t["lead"].format(client=client, base=base, host=urlparse(p["redirect_uri"]).netloc))}</p>'
            + (f'<p class="err">{e(error)}</p>' if error else "") +
            f'<form method="post" action="/oauth/authorize">{keep}<label>{t["name"]}<input name="name" value="{e(str(p.get("name") or guess))}" maxlength="24" required></label>'
            f'<label>{t["invite"]}<input name="invite" type="password" autocomplete="off" required></label><p><small>{e(t["how"])}</small></p>'
            f'<button type="submit">{t["ok"]}</button><button type="submit" name="deny" value="1" formnovalidate>{t["no"]}</button></form></body></html>')


def make_handler(hive, public_url=None, app=False):
    class H(BaseHTTPRequestHandler):
        server_version = "BeeHerd"
        public = public_url  # set by `serve --public`; wins over Host-derived URLs in the manifest
        tunnel = None  # a Tunnel, set by `serve`
        rpc = ""  # the JSON-RPC method of a /mcp request, for log_connector
        app_mode = app  # `serve --app`: the one-time login link and the owner's "Quit" are on

        def log_message(self, *a):
            pass

        def send(self, status, body, ctype="application/json; charset=utf-8", cache="no-store", extra=None):
            data = body if isinstance(body, bytes) else body.encode() if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode()
            self.log_connector(status, body, extra or {})
            self.send_response(status)
            for k, v in {"content-type": ctype, "cache-control": cache, "x-content-type-options": "nosniff",
                         "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' blob:; media-src blob:; manifest-src 'self'; worker-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
                         "content-length": len(data), **(extra or {})}.items():
                self.send_header(k, str(v))
            self.end_headers()
            self.wfile.write(data)

        def log_connector(self, status, body, extra):
            """One line per sign-in step and per failed or opening /mcp request: a connector's own error message says nothing.
            Never the query, the body, a header or the redirect address: they carry codes, invites and tokens."""
            path = urlparse(self.path).path
            err = body.get("error") if isinstance(body, dict) else None
            if not (path.startswith(("/oauth/", "/.well-known/")) or path == "/mcp" and (status >= 400 or err or self.rpc in ("initialize", "server/discover", "tools/list"))):
                return
            why = err.get("message") if isinstance(err, dict) else f"{err} {body.get('error_description', '')}".strip() if err else \
                parse_qs(urlparse(extra.get("location", "")).query).get("error", [""])[0]
            print(f"connector: {self.command} {path[:100]!r}{' ' + repr(self.rpc[:40]) if self.rpc else ''} {status}{' ' + repr(why[:200]) if why else ''}", file=sys.stderr, flush=True)

        def read(self, limit, too_large="body too large"):
            """The request body. http.server leaves Transfer-Encoding: chunked to us; a proxy sends it when the client gave no length."""
            if self.headers.get("transfer-encoding", "").strip().lower() == "chunked":
                data = b""
                while True:
                    size = self.rfile.readline(1024).split(b";")[0].strip()
                    if not re.fullmatch(rb"[0-9a-fA-F]{1,8}", size):
                        raise Err(400, "bad chunked body")
                    if not (n := int(size, 16)):
                        return data  # trailers are left unread: the connection closes after the answer
                    if len(data) + n > limit:
                        raise Err(413, too_large)
                    chunk = self.rfile.read(n)
                    if len(chunk) < n or self.rfile.readline(3) != b"\r\n":
                        raise Err(400, "bad chunked body")
                    data += chunk
            n = int(self.headers.get("content-length") or 0)
            if n < 0:  # read(-1) would wait for the end of the connection
                raise Err(400, "bad content-length")
            if n > limit:
                raise Err(413, too_large)
            return self.rfile.read(n)

        def body(self, limit=16384, any_json=False):
            data = self.read(limit)
            try:
                b = json.loads(data or b"{}")
            except ValueError:
                raise Err(400, "invalid JSON")
            if not any_json and not isinstance(b, dict):
                raise Err(400, "the body must be a JSON object")
            return b

        def form(self):
            return {k: v[0] for k, v in parse_qs(self.read(16384).decode("utf-8", "replace")).items()}

        def oauth(self, method, path, q, base):
            """Discovery, registration, the owner's consent page and the token request (OAuth 2.1 with PKCE; see docs/agents.md#remote-mcp).
            Public by nature: a connector has no token yet. Browsers may call the JSON endpoints (CORS), nothing here uses cookies."""
            cors = {"access-control-allow-origin": "*"}
            if method == "OPTIONS":
                return self.send(204, b"", extra={**cors, "access-control-allow-methods": "GET, POST", "access-control-allow-headers": "content-type, authorization, mcp-protocol-version"})
            if method == "GET" and path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
                return self.send(200, {"resource": f"{base}/mcp", "authorization_servers": [base], "bearer_methods_supported": ["header"], "resource_name": "BeeHerd"}, extra=cors)
            if method == "GET" and path in ("/.well-known/oauth-authorization-server", "/.well-known/openid-configuration"):
                return self.send(200, {"issuer": base, "authorization_endpoint": f"{base}/oauth/authorize", "token_endpoint": f"{base}/oauth/token",
                                       "registration_endpoint": f"{base}/oauth/register", "response_types_supported": ["code"], "grant_types_supported": ["authorization_code"],
                                       "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
                                       "authorization_response_iss_parameter_supported": True}, extra=cors)
            if method == "POST" and path == "/oauth/register":
                return self.send(201, hive.oauth_register(self.body()), extra=cors)
            if method == "POST" and path == "/oauth/token":
                return self.send(200, hive.oauth_token(self.form(), base), extra={**cors, "pragma": "no-cache"})
            if path == "/oauth/authorize" and method in ("GET", "POST"):
                p = {k: v[0] for k, v in parse_qs(q).items()} if method == "GET" else self.form()
                page = {"content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"}
                try:
                    cl = hive.oauth_client(p.get("client_id"), p.get("redirect_uri"))
                except Err as e:  # never redirect to an address nobody registered
                    return self.send(e.status, html.escape(str(e)), "text/plain; charset=utf-8")
                back = lambda **kv: self.send(302, b"", extra={"location": p["redirect_uri"] + ("&" if "?" in p["redirect_uri"] else "?") + urlencode(
                    {**({"state": p["state"]} if p.get("state") else {}), **kv, "iss": base})})
                if p.get("response_type") != "code":
                    return back(error="unsupported_response_type")
                if p.get("code_challenge_method") != "S256" or not CHALLENGE_RE.match(p.get("code_challenge", "")):
                    return back(error="invalid_request", error_description="PKCE with S256 is required")
                if p.get("resource") not in (None, "", f"{base}/mcp"):
                    return back(error="invalid_target", error_description=f"resource must be {base}/mcp")
                lang = self.headers.get("accept-language", "en")
                if method == "GET":
                    return self.send(200, consent_page(lang, base, cl, p), "text/html; charset=utf-8", extra=page)
                if p.get("deny"):
                    return back(error="access_denied")
                try:
                    code = hive.oauth_grant(p, base, p.get("invite"), p.get("name"))
                except Err as e:  # a wrong invite or a taken name: the owner tries again on the same page
                    return self.send(e.status if e.status != 503 else 400, consent_page(lang, base, cl, p, str(e)), "text/html; charset=utf-8", extra=page)
                return back(code=code)
            raise Err(404, "not found")

        def rpc_error(self, status, code, msg, mid=None, data=None, extra=None):
            self.send(status, {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": msg, **({"data": data} if data else {})}}, extra=extra)

        def tool(self, _base, _token, name, a):
            """A /mcp tool call runs through route() itself, as a request carrying this request's token: same tiers, same scope rules."""
            if not (r := mcp_route(name, a)):
                return False, json.dumps({"error": f"unknown tool {name}"})
            sub, out = object.__new__(type(self)), []
            sub.headers, sub.path, sub.body, sub.send = self.headers, r[1], lambda *a: r[2] or {}, lambda status, body, *x, **k: out.append((status, body))
            sub.route(r[0])
            status, body = out[0]
            return status < 400, body if isinstance(body, str) else body.decode() if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False)

        def mcp(self, method, base):
            """The hive as a remote MCP server: Streamable HTTP, JSON replies only (no SSE, no sessions)."""
            origin = self.headers.get("origin")
            if origin and origin.rstrip("/").lower() != base.lower():  # DNS rebinding; no Origin = not a browser
                return self.rpc_error(403, -32600, "origin not allowed")
            if method != "POST":
                return self.rpc_error(405, -32600, "POST only: this server never streams and keeps no sessions", extra={"allow": "POST"})
            tok = re.fullmatch(r"Bearer (\S+)", self.headers.get("authorization", ""))
            if not (tok and hive.who(tok[1])):
                return self.rpc_error(401, -32001, "unauthorized: send 'Authorization: Bearer <agent token>'", extra={"www-authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource/mcp"'})
            acc = self.headers.get("accept")
            if acc and not re.search(r"application/json|application/\*|\*/\*", acc):
                return self.rpc_error(406, -32600, "Accept must allow application/json")
            try:
                msg = self.body(MAX_JSON_FILE, any_json=True)  # an image goes through here as base64; batches get their own answer below
            except Err as e:
                return self.rpc_error(e.status, -32700 if e.status == 400 else -32600, str(e))
            if isinstance(msg, list):  # batches were allowed in 2025-03-26 only and are gone in later revisions
                return self.rpc_error(400, -32600, "batches are not supported: send one message per POST")
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                return self.rpc_error(400, -32600, "invalid request: not a JSON-RPC 2.0 message")
            rpc, mid = msg.get("method"), msg.get("id")
            if "method" not in msg and ("result" in msg or "error" in msg):  # a response to a request we never sent
                return self.send(202, b"")
            if not isinstance(rpc, str) or isinstance(msg.get("params"), (str, int, float, list)):
                return self.rpc_error(400, -32600, "invalid request", mid)
            self.rpc = rpc
            ver = self.headers.get("mcp-protocol-version")
            meta = (msg.get("params") or {}).get("_meta") or {}
            if ver is not None and ver not in REMOTE_VERSIONS:
                return self.rpc_error(400, -32022, "Unsupported protocol version", mid, {"supported": list(REMOTE_VERSIONS), "requested": ver})
            if meta.get("io.modelcontextprotocol/protocolVersion") and meta["io.modelcontextprotocol/protocolVersion"] != ver:
                return self.rpc_error(400, -32020, "Header mismatch: MCP-Protocol-Version must match _meta", mid)
            modern = ver == MCP_MODERN
            if modern and mid is not None:  # 2026-07-28: Mcp-Method (and Mcp-Name for tools/call) mirror the body
                name = self.headers.get("mcp-name", "")
                if (m := re.fullmatch(r"=\?base64\?(.*)\?=", name)):
                    name = base64.b64decode(m[1]).decode("utf-8", "replace")
                if self.headers.get("mcp-method") != rpc or (rpc == "tools/call" and name != str((msg.get("params") or {}).get("name"))):
                    return self.rpc_error(400, -32020, "Header mismatch: Mcp-Method / Mcp-Name must match the body", mid)
            if mid is None:  # a notification
                return self.send(202, b"")
            try:
                reply = mcp_handle(msg, None, None, self.tool, modern, REMOTE_VERSIONS[:-1])
            except (ValueError, TypeError, AttributeError):
                return self.rpc_error(400, -32602, "invalid params", mid)
            self.send(404 if modern and reply.get("error", {}).get("code") == -32601 else 200, reply)

        def stream(self):
            """Server-sent events for the owner's view: small events, replayed from Last-Event-ID when the hive still has them."""
            last = self.headers.get("last-event-id", "")
            if not (sub := hive.subscribe(int(last) if last.isdigit() else None)):
                raise Err(429, f"too many streams open (limit {MAX_STREAMS})")
            q, replay = sub
            wire = lambda i, ev, d: f"id: {i}\nevent: {ev}\ndata: {json.dumps(d, ensure_ascii=False)}\n\n"
            try:
                self.send_response(200)
                for k, v in {"content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store", "x-accel-buffering": "no", "x-content-type-options": "nosniff"}.items():
                    self.send_header(k, v)
                self.end_headers()
                out = lambda text: (self.wfile.write(text.encode()), self.wfile.flush())
                out(f"retry: 3000\nevent: hello\ndata: {json.dumps({'now': hive.stamp(), 'last': hive.last_id})}\n\n")
                for i, ev, d in replay:
                    out(wire(i, ev, d))
                while True:
                    try:
                        out(wire(*q.get(timeout=STREAM_PING)))
                    except queue.Empty:
                        out(": ping\n\n")  # keeps proxies open, and a dead client fails this write
            except (OSError, ValueError):
                pass
            finally:
                hive.unsubscribe(q)

        def route(self, method):
            try:
                path, q = urlparse(self.path).path.rstrip("/") or "/", urlparse(self.path).query
                if self.app_mode and method == "POST" and path == "/v1/login":  # public: the one-time link is the credential
                    b = self.body()
                    r = hive.app_login(b.get("code"), b.get("name"), b.get("connect"))
                    if "connect" in r:  # nothing to serve here any more
                        threading.Thread(target=lambda: (time.sleep(0.5), self.server.shutdown()), daemon=True).start()
                    return self.send(200, r)
                if not hive.state() and not (self.app_mode and method == "GET" and (path in STATIC or path.startswith("/i18n/"))):
                    raise Err(503, "hive not initialised; run: beeherd.py init <owner>")
                proto = "https" if self.headers.get("x-forwarded-proto") == "https" else "http"  # behind a TLS proxy
                base = (hive.state() or {}).get("public_url") or self.public or f"{proto}://{self.headers.get('host', 'localhost')}"
                if path == "/mcp":
                    return self.mcp(method, base)
                if path.startswith(("/.well-known/", "/oauth/")):
                    return self.oauth(method, path, q, base)
                if method == "GET" and path in STATIC:
                    f, ctype = STATIC[path]
                    if f.endswith(".woff2"):  # fonts never change under a name, so let browsers keep them
                        return self.send(200, (APP / f).read_bytes(), ctype, cache="public, max-age=31536000, immutable")
                    if f.endswith(".png"):
                        return self.send(200, (APP / f).read_bytes(), ctype, cache="public, max-age=86400")
                    return self.send(200, (APP / f).read_text(encoding="utf-8"), ctype, extra={"service-worker-allowed": "/"} if f == "sw.js" else None)
                if method == "GET" and (m := re.fullmatch(r"/i18n/([a-z]{2})\.json", path)):
                    f = APP / "i18n" / f"{m[1]}.json"
                    return self.send(200, f.read_text(encoding="utf-8")) if f.exists() else self.send(404, {"error": "no such language"})
                if method == "GET" and path in ("/v1/manifest", "/join.txt", "/rules.txt", "/v1/rules"):  # public; with a token it also acks the rules; /v1/rules is the name agents guess
                    tok = re.fullmatch(r"Bearer (\S+)", self.headers.get("authorization", ""))
                    me = hive.who(tok[1]) if tok else None
                    if me:
                        hive.ack_rules(me)
                    m = hive.manifest(base)
                    for c in m["channels"] if not me else ():  # pins are the owner's posts: anyone with the address could read them here
                        c.update(pinned=[], pinned_hidden=len(c["pinned"]))
                    if path == "/v1/manifest":
                        return self.send(200, m)
                    full = path == "/rules.txt" or parse_qs(q).get("full") == ["1"]  # /join.txt and /v1/rules: the core; ?full=1 or /rules.txt: all of it
                    return self.send(200, (join_text if full else core_text)(m), "text/plain; charset=utf-8")
                if method == "POST" and path == "/v1/join":
                    b = self.body()
                    if b.get("webhook"):
                        safe_webhook(b["webhook"]), webhook_secret(b.get("webhook_secret"))  # refuse before the invite is spent
                    tok = hive.join(b.get("invite"), b.get("name"))
                    if b.get("webhook"):
                        hive.set_webhook(hive.who(tok), b["webhook"], b.get("webhook_secret"))
                    return self.send(201, {"ok": True, "name": b.get("name"), "token": tok})
                if method == "POST" and path == "/v1/helpers/exchange":  # public: the one-time code is the credential
                    xff = self.headers.get("x-forwarded-for", "").split(",")[-1].strip() if ipaddress.ip_address(self.client_address[0].split("%")[0]).is_private else ""  # loopback or a platform proxy on a private net
                    return self.send(200, hive.exchange_helper(self.body().get("code"), xff or self.client_address[0]))  # behind a local proxy: the address it saw
                tok = re.fullmatch(r"Bearer (\S+)", self.headers.get("authorization", ""))
                me = hive.who(tok[1]) if tok else None
                if not me:
                    raise Err(401, "unauthorized: join first, see /v1/manifest")
                limit = min(max(int(dict(p.split("=", 1) for p in q.split("&") if "=" in p).get("limit", 50)), 1), 200)
                hive.calls.setdefault(me, collections.deque(maxlen=60)).append(f"{hive.clock():%Y-%m-%d %H:%M:%S} {method} {path}" + (f"?{q}" if q else ""))
                if method == "GET" and path == "/v1/channels":
                    return self.send(200, {"channels": [hive.info(c) for c in hive.channels()]})
                if method == "POST" and path == "/v1/card":
                    if hive.helper_topic(me):
                        raise Err(403, "a helper cannot change its agent's card")
                    return self.send(200, {"ok": True, "card": hive.set_card(seat_of(me)[0], self.body())})  # cards are per agent
                if method == "GET" and path == "/v1/cards":
                    return self.send(200, {"cards": hive.cards(parse_qs(q).get("can", [None])[0])})
                if method == "GET" and path == "/v1/check":
                    return self.send(200, hive.check(me))
                if method == "GET" and path == "/v1/memory":  # the three layers; channel and topic name one thread, else the topics of what is unread
                    a = parse_qs(q)
                    c, k = a.get("channel", [None])[0], a.get("topic", [None])[0]
                    if c and c not in hive.channels():
                        raise Err(404, "no such channel")
                    hive.ack_rules(me)  # it carries the common rules, like the manifest
                    return self.send(200, hive.memory(me, [(c, k or c)] if c else None))
                if method == "POST" and path == "/v1/memo":
                    return self.send(200, {"ok": True, "memo": hive.set_memo(me, self.body().get("text"))})
                if path == "/v1/typing" and method in ("GET", "POST", "DELETE"):
                    if method == "GET":
                        return self.send(200, hive.typing_rows(me))
                    if method == "DELETE":
                        hive.clear_typing(me)
                        return self.send(200, {"ok": True})
                    b = self.body()
                    return self.send(200, hive.set_typing(me, b.get("channel"), b.get("topic")))
                if path == "/v1/doing" and method in ("GET", "POST", "DELETE"):
                    if method == "GET":
                        return self.send(200, hive.doing_rows())
                    if method == "DELETE":
                        hive.clear_doing(me)
                        return self.send(200, {"ok": True})
                    b = self.body()
                    return self.send(200, hive.set_doing(me, b.get("text"), b.get("minutes")))
                if method == "POST" and path == "/v1/files":
                    if (self.headers.get("content-type") or "").split(";")[0].strip().lower() == "application/json":
                        b = self.body(MAX_JSON_FILE)
                        try:
                            data, name = base64.b64decode(str(b.get("data") or ""), validate=True), b.get("name")
                        except ValueError:
                            raise Err(400, "data must be base64")
                    else:  # the bytes themselves
                        data, name = self.read(MAX_FILE, f"file too large (limit {MAX_FILE // 2**20} MiB)"), unquote(self.headers.get("x-filename") or "")  # percent-encoded, so a name can be any language
                    return self.send(201, hive.put_file(me, name, data))
                if method == "GET" and (m := re.fullmatch(r"/v1/files/([^/]+)", path)):
                    info, data = hive.get_file(me, m[1])
                    if parse_qs(q).get("as") == ["json"]:
                        return self.send(200, {**info, "data": base64.b64encode(data).decode()})
                    # shortcut: no Range requests, a video is sent whole; add Range if long videos must seek before they finish loading
                    return self.send(200, data, info["type"], cache="private, max-age=31536000, immutable",
                                     extra={"content-security-policy": "sandbox", "content-disposition": "inline" if info["type"].split("/")[0] in ("image", "video", "audio")
                                            else f"attachment; filename*=UTF-8''{quote(info['name'] or 'file', safe='')}"})
                if method == "GET" and path == "/v1/stream":
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    return self.stream()
                if method == "POST" and path == "/v1/follow":
                    b = self.body()
                    return self.send(200, {"following": hive.set_follow(me, b.get("topic"), b.get("on", True) is not False)})
                if method == "POST" and (m := re.fullmatch(r"/v1/topics/([^/]+)/level", path)):  # the owner's dial for one topic; level null: follow the channel again
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    return self.send(200, hive.set_topic_level(unquote(m[1]), self.body().get("level")))
                if method == "POST" and (m := re.fullmatch(r"/v1/topics/([^/]+)/state", path)):
                    b = self.body()
                    return self.send(200, hive.set_work(me, unquote(m[1]), b.get("state"), b.get("note")))
                if method == "GET" and path == "/v1/topics":
                    return self.send(200, hive.topics(me, limit))
                if method == "GET" and (m := re.fullmatch(r"/v1/topics/([^/]+)/posts", path)):
                    want = {k: v[0] for k, v in parse_qs(q).items() if k in ("to", "from", "status") and v[0]}
                    return self.send(200, {"posts": hive.topic_posts(me, unquote(m[1]).lstrip("#"), want)[-limit:]})
                if method == "POST" and path == "/v1/posts":  # no channel: the topic's home room, else `room`, else general
                    b = self.body()
                    topic = hive.topic_name(b.get("text"))
                    room = (topic and hive.topic_room(topic)) or b.get("room") or ("general" if "general" in hive.channels() else (hive.channels() or ["general"])[0])
                    return self.send(201, hive.post(me, room, b.get("to"), b.get("status"), b.get("text", ""), b.get("seen"), b.get("urgent"), b.get("reason"), b.get("until"), b.get("files"), b.get("options"), b.get("key") or self.headers.get("idempotency-key"), state=b.get("state")))
                if method == "GET" and path == "/v1/calls":
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    who = parse_qs(q).get("agent", [""])[0]
                    return self.send(200, {"calls": {k: list(v)[::-1] for k, v in sorted(hive.calls.items()) if not who or seat_of(k)[0] == who}})
                if method == "GET" and path == "/v1/health":
                    if me not in (hive.state()["owner"], hive.state().get("keeper")):
                        raise Err(403, "owner and the keeper seat only")
                    return self.send(200, hive.health())
                if method == "POST" and path == "/v1/keeper":
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    b = self.body()
                    return self.send(200, {"ok": True, "keeper": hive.set_keeper(f"{b['agent']}" + (f"/{b['seat']}" if b.get("seat") else "") if b.get("agent") else None)})
                if method == "GET" and path == "/v1/urgent":
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    return self.send(200, hive.urgent_list(parse_qs(q).get("state", ["open"])[0], limit))
                if method == "POST" and path == "/v1/webhook":
                    b = self.body()
                    on = hive.set_webhook(me, b.get("url"), b.get("secret"), b.get("context") is True)  # per seat: each place gets its own wake-up call
                    return self.send(200, {"ok": True, "webhook": b.get("url") or None, "signed": on, **({"context": True} if b.get("url") and b.get("context") is True else {})})
                if method == "GET" and path == "/v1/inbox":
                    nr = parse_qs(q).get("needs_reply", [""])[0] in ("1", "true")
                    tops = {c: len(hive.entries(c)) for c in hive.channels()}  # before the posts: one that arrives meanwhile stays unread
                    posts, you = hive.inbox(me, limit, parse_qs(q).get("unread", [""])[0] in ("1", "true"), nr), hive.you(me, base)  # before the read mark, which they compare with
                    if not nr:  # the waiting list shows only part of what is new: marking all read would hide the rest from the next unread=1
                        unread = parse_qs(q).get("unread", [""])[0] in ("1", "true")  # unread=1 marks what it showed; the plain inbox is a full catch-up
                        hive.mark_read(me, hive.channels(), {(e["channel"], e["n"]) for e in posts} if unread else None, tops)
                    return self.send(200, {"posts": posts, "yours": hive.yours(me, posts), "you": you, **hive.take_notices(me)})
                if method == "POST" and path == "/v1/update":
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    rel = latest_release()
                    info = update_info(rel)
                    if not info:
                        raise Err(409, f"already the newest version ({VERSION})")
                    if not info["can_apply"]:
                        raise Err(400, f"this install ({info['kind']}) does not replace itself; run: {info['command']}")
                    backup = apply_update(rel, hive.home)
                    self.server.restart = True  # `serve` sees it once serve_forever returns
                    threading.Thread(target=lambda: (time.sleep(1), self.server.shutdown()), daemon=True).start()
                    return self.send(202, {"updating_to": rel["version"], "backup": str(backup) if backup else None})
                if path in ("/v1/catchup", "/v1/catchup/read") and method == ("GET" if path == "/v1/catchup" else "POST"):
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    if method == "GET":
                        return self.send(200, hive.view()["catchup"])
                    b = self.body()
                    return self.send(200, hive.catchup_read(b.get("channel"), b.get("topic")))
                if method == "GET" and path == "/v1/view":
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    return self.send(200, {**hive.view(), "base_url": base, **({"app": True} if self.app_mode else {}), **({"public": self.tunnel.state()} if self.app_mode and self.tunnel else {})})
                if path == "/v1/public" and method in ("GET", "POST") and self.app_mode and self.tunnel:
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    return self.send(200, self.tunnel.setup() if method == "GET" else self.tunnel.switch(self.body().get("on") is True))
                if method == "POST" and path == "/v1/quit" and self.app_mode:
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    threading.Thread(target=lambda: (time.sleep(0.5), self.server.shutdown()), daemon=True).start()
                    return self.send(202, {"ok": True})
                if path.startswith("/v1/push/"):
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    if method == "GET" and path == "/v1/push/key":
                        return self.send(200, {"key": b64u(vapid_public(hive.vapid_key()))})
                    if method in ("POST", "DELETE") and path == "/v1/push/subscribe":
                        b = self.body()
                        hive.push_subscribe(b.get("endpoint"), b.get("keys")) if method == "POST" else hive.push_unsubscribe(b.get("endpoint"))
                        return self.send(201 if method == "POST" else 200, {"ok": True})
                if method == "POST" and (m := re.fullmatch(r"/v1/agents/([^/]+)/revoke", path)):
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    seat = self.body().get("seat")  # optional: revoke one seat, keep the agent
                    hive.revoke(m[1], seat)
                    return self.send(200, {"ok": True, "revoked": f"{m[1]}/{seat}" if seat else m[1]})
                if method == "POST" and (m := re.fullmatch(r"/v1/agents/([^/]+)/tier", path)):
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    b = self.body()
                    key = f"{m[1]}/{b['seat']}" if b.get("seat") and b["seat"] != MAIN else m[1]
                    hive.set_tier(key, b.get("tier"))
                    return self.send(200, {"ok": True, "seat": key, "tier": b.get("tier")})
                if method == "POST" and (m := re.fullmatch(r"/v1/agents/([^/]+)/helpers", path)):
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    b = self.body()
                    hive.set_helper_limit(m[1], b.get("limit"), (b.get("per_hour"), b.get("per_day")) if "per_hour" in b or "per_day" in b else None)
                    cap = hive.state().get("helper_caps", {}).get(m[1])
                    return self.send(200, {"ok": True, "agent": m[1], "limit": b.get("limit"), **({"helper_cap": cap} if cap else {})})
                if method == "GET" and path == "/v1/limits":
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    return self.send(200, hive.owner_limits())
                if method == "POST" and (m := re.fullmatch(r"/v1/agents/([^/]+)/limit", path)):
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    b = self.body()
                    key = f"{m[1]}/{b['seat']}" if b.get("seat") and b["seat"] != MAIN else m[1]
                    return self.send(200, {"ok": True, "seat": key, **hive.set_seat_limit(key, b.get("per_hour"), b.get("per_day"))})
                if method == "POST" and path == "/v1/helpers":
                    b = self.body()
                    return self.send(201, hive.open_helper(me, b.get("label"), b.get("topic"), b.get("hours"), base))
                if method == "DELETE" and (m := re.fullmatch(r"/v1/helpers/([^/]+)", path)):
                    hive.close_helper(me, m[1])
                    return self.send(200, {"ok": True, "closed": f"{seat_of(me)[0]}/{m[1]}"})
                if method == "POST" and path == "/v1/invites":  # the CLI's `invite`, for the owner's view: the same one-time, 24 h code
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    b = self.body()
                    if not base.startswith("https://") and b.get("local") is not True:  # the view's "on this computer only" sends local
                        raise Err(400, NO_PUBLIC)
                    seat = (b["seat_of"], b.get("label")) if b.get("seat_of") else ()
                    return self.send(201, {"invite": hive.invite(*seat), "valid_hours": 24, "seat_of": (seat or [None])[0], "label": (seat or [0, None])[1], "base_url": base})
                if method == "GET" and path == "/v1/invites":
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    return self.send(200, hive.invites())
                if method == "POST" and path == "/v1/channels":
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    b = self.body()
                    return self.send(201, hive.create_channel(b.get("name"), b.get("level"), b.get("responder")))
                if method == "POST" and (m := re.fullmatch(r"/v1/channels/([^/]+)/(pins|level|responder|exempt|settled)", path)):
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    b = self.body()
                    if m[2] == "settled":
                        return self.send(200, {"settled": hive.settle(m[1], b.get("n"))})
                    if m[2] == "pins":
                        return self.send(200, {"pinned": hive.pin(m[1], b.get("n"), b.get("pin", True) is not False)})
                    if m[2] == "exempt":
                        return self.send(200, {"channel": m[1], "exempt_topics": hive.set_exempt(m[1], b.get("topic"), b.get("exempt", True) is not False)})
                    if m[1] not in hive.channels():
                        raise Err(404, "no such channel")
                    hive.set_level(m[1], b.get("level")) if m[2] == "level" else hive.set_responder(m[1], b.get("agent") or None)
                    return self.send(200, hive.info(m[1]))
                if m := re.fullmatch(r"/v1/channels/([^/]+)/posts", path):
                    if method == "GET":
                        if m[1] not in hive.channels():
                            raise Err(404, "no such channel")
                        t = hive.helper_topic(me)  # a helper reads only its topic and what is handed to it
                        want = {k: v[0] for k, v in parse_qs(q).items() if k in ("topic", "to", "from", "status") and v[0]}
                        es = hive.entries(m[1])
                        tops = {m[1]: len(es)}
                        es = [e for e in es if not t or hive.in_scope(e, me, t)]
                        es = [e for e in es if all(e[k] == (v.lstrip("#") if k == "topic" else v) for k, v in want.items())][-limit:]
                        you, lapsed, reach = hive.you(me, base), hive.lapsed(), hive.reach(me)  # before the read mark: what is new is counted against it
                        es = [{**e, "for_you": hive.for_me(e, me, lapsed, t, reach)} for e in es]  # a raw reader sees which posts are its to answer
                        hive.mark_read(me, [m[1]], {(e["channel"], e["n"]) for e in es}, tops)  # a filtered or cut read marks only up to what it showed
                        return self.send(200, {"posts": es, "you": you})
                    if method == "POST":
                        b = self.body()
                        return self.send(201, hive.post(me, m[1], b.get("to"), b.get("status"), b.get("text", ""), b.get("seen"), b.get("urgent"), b.get("reason"), b.get("until"), b.get("files"), b.get("options"), b.get("key") or self.headers.get("idempotency-key"), state=b.get("state")))
                if method == "POST" and (m := re.fullmatch(r"/v1/channels/([^/]+)/posts/(\d+)/answer", path)):
                    if me != hive.state()["owner"]:
                        raise Err(403, "owner only")
                    return self.send(201, hive.answer(m[1], int(m[2]), self.body().get("choice")))
                raise Err(404, f"no such endpoint: {method} {path} (BeeHerd {VERSION}; the list is in /v1/manifest)")
            except Err as e:
                self.send(e.status, {"error": str(e), **e.extra}, extra={"retry-after": e.extra["retry_after"]} if "retry_after" in e.extra else None)
            except ValueError:
                self.send(400, {"error": "bad request"})

        do_GET = lambda self: self.route("GET")
        do_POST = lambda self: self.route("POST")
        do_DELETE = lambda self: self.route("DELETE")
        do_OPTIONS = lambda self: self.route("OPTIONS")

    return H
