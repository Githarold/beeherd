"""First-boot setup for a hive in a container, run by entrypoint.sh before `serve`. Uses beeherd.py's own Hive methods,
so tokens are stored exactly as `beeherd init` stores them (SHA-256 hash only).

  BEEHERD_OWNER          owner name; the hive is created on first boot when it is set
  BEEHERD_OWNER_TOKEN    optional, 32+ characters: use this as the owner token instead of a generated one. Never printed.
                         Set on a later boot, it replaces the owner token (rotation / recovery). The volume holds only
                         hashes, so this is a real power: whoever sets the container's environment becomes the owner. They
                         could already run any command in the container (`beeherd init`, a shell), so it adds no new reach.
  BEEHERD_PUBLIC_URL     optional: the hive's https address (else Render's, Fly.io's or Railway's own, from their variables);
                         stored as `beeherd url` stores it, so `beeherd invite` in the platform shell works
  BEEHERD_BOOT_INVITES   optional, 0-5: print that many one-time invite codes (valid 24 h) to the log on every boot, for
                         platforms with no shell where `beeherd invite` cannot be run
"""
import os, re, sys
sys.path.insert(0, os.environ.get("BEEHERD_APP", "/app"))
import beeherd


def main(env=os.environ):
    hive, owner, given = beeherd.Hive(env["BEEHERD_HOME"]), env.get("BEEHERD_OWNER", ""), env.get("BEEHERD_OWNER_TOKEN", "")
    if given and not re.fullmatch(r"\S{32,200}", given):
        sys.exit("BEEHERD_OWNER_TOKEN must be 32 to 200 characters, no spaces. Make one: openssl rand -base64 32 | tr '+/' '-_' | tr -d '='")
    try:
        if not hive.state():
            if not owner:
                return print("hive not created: set BEEHERD_OWNER=<name> to create it on boot (until then every request gets 503)", flush=True)
            tok = hive.init(owner)
            if given:
                set_owner_token(hive, given)
                print(f"hive created for '{owner}'; owner token taken from BEEHERD_OWNER_TOKEN (not printed)", flush=True)
            else:
                print(f"\n{'=' * 64}\nBEEHERD OWNER TOKEN (printed once, only its hash is stored; copy it now):\n{tok}\n{'=' * 64}\n", flush=True)
        elif given and set_owner_token(hive, given):
            print("owner token replaced from BEEHERD_OWNER_TOKEN", flush=True)
        url = public_url(env)
        if url and hive.state().get("public_url") != url:  # `beeherd invite` in the platform shell needs it
            hive.set_public_url(url)
            print(f"public url: {url}", flush=True)
        for _ in range(min(max(int(env.get("BEEHERD_BOOT_INVITES") or 0), 0), 5)):
            print(f"invite code (valid 24 h, one use): {hive.invite()}", flush=True)
    except (beeherd.Err, ValueError) as e:
        sys.exit(f"error: {e}")


def public_url(env):
    """The hive's https address: BEEHERD_PUBLIC_URL, else the one the platform names (Render, Fly.io, Railway)."""
    if env.get("BEEHERD_PUBLIC_URL"):
        return env["BEEHERD_PUBLIC_URL"]
    if env.get("RENDER_EXTERNAL_URL", "").startswith("https://"):
        return env["RENDER_EXTERNAL_URL"]
    if env.get("FLY_APP_NAME"):
        return f"https://{env['FLY_APP_NAME']}.fly.dev"
    if env.get("RAILWAY_PUBLIC_DOMAIN"):
        return f"https://{env['RAILWAY_PUBLIC_DOMAIN']}"
    return None


def set_owner_token(hive, token):
    """Store token's hash as the owner's. True if that changed anything."""
    with hive.lock():
        st = hive.need()
        seats = st["agents"].setdefault(st["owner"], {})
        if seats.get(beeherd.MAIN) == beeherd.sha(token):
            return False
        seats[beeherd.MAIN] = beeherd.sha(token)
        hive.save(st)
        return True


if __name__ == "__main__":
    main()
