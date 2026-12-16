#!/usr/bin/env python3
"""The MCP Python SDK's own OAuth client against a throwaway hive: discovery, dynamic registration, PKCE, then /mcp with the issued token.
The script plays the browser and the owner on the consent page. Needs `pip install mcp` (run with 2.3.0). Usage: python3 deploy/test-oauth.py [port]"""
import asyncio, os, re, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx2 as httpx  # installed with mcp
import mcp
from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
from mcp.shared.auth import OAuthClientMetadata

APP, PORT = Path(__file__).resolve().parent.parent / "beeherd.py", int(sys.argv[1]) if len(sys.argv) > 1 else 18977
home = tempfile.mkdtemp()
env = {**os.environ, "BEEHERD_HOME": home}
run = lambda *a: subprocess.run([sys.executable, APP, *a], env=env, capture_output=True, text=True, check=True).stdout
run("init", "owner")
srv = subprocess.Popen([sys.executable, APP, "serve", "--port", str(PORT)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.5)
base, landed = f"http://127.0.0.1:{PORT}", {}


class Store(TokenStorage):
    t = c = None
    async def get_tokens(self): return self.t
    async def set_tokens(self, t): self.t = t
    async def get_client_info(self): return self.c
    async def set_client_info(self, c): self.c = c


async def browser(url):  # the owner opens the consent page, pastes an invite and approves
    async with httpx.AsyncClient() as b:
        page = await b.get(url)
        assert page.status_code == 200 and 'name="invite"' in page.text, page.text[:300]
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        r = await b.post(base + "/oauth/authorize", data={**q, "name": "sdkclient", "invite": re.search(r"bh-invite-\S+", run("invite", "--local"))[0]})
        assert r.status_code == 302, (r.status_code, r.text[:300])
        landed["to"] = r.headers["location"]


async def callback():
    q = parse_qs(urlparse(landed["to"]).query)
    return AuthorizationCodeResult(code=q["code"][0], state=q.get("state", [None])[0], iss=q.get("iss", [None])[0])


async def main():
    meta = OAuthClientMetadata(client_name="SDK test client", redirect_uris=["http://localhost:9/cb"], grant_types=["authorization_code"],
                               response_types=["code"], token_endpoint_auth_method="none")
    async with create_mcp_http_client(auth=OAuthClientProvider(base + "/mcp", meta, Store(), browser, callback)) as http:
        async with streamable_http_client(base + "/mcp", http_client=http) as streams, mcp.ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            assert len((await s.list_tools()).tools) >= 10
            assert '"new"' in (await s.call_tool("beeherd_check", {})).content[0].text
            print("ok: OAuth sign-in, tools/list and beeherd_check over /mcp with the issued token")

try:
    asyncio.run(main())
finally:
    srv.terminate()
