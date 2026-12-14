"""The desktop app flow of a built binary, against a fake release on 127.0.0.1 (CI runs it on every platform):
     python deploy/test-app.py BINARY RELEASE_FILE [PACKAGE]
BINARY is the build under test, RELEASE_FILE the "newer release" (the same program built as 99.0.0, under the name the
update downloads). PACKAGE is what a user installs, tested instead of BINARY, then removed:
  BeeHerd-Setup.exe (Windows): silent install, Start menu, sign-in start, tray icon, Apps list version, uninstaller
  BeeHerd-macos-*.dmg: BeeHerd.app copied to /Applications from the image, its version after the update, the menu bar
    icon when opened from Finder (`open`), which goes away with BeeHerd; removal = delete the app
  BeeHerd-linux-*.AppImage (RELEASE_FILE: the 99.0.0 AppImage): run from a folder of its own, its app-list entry, the
    update replaces the AppImage; removal = delete it and its app-list entry
Checks: `app` starts one hidden server and prints a one-time link; the link asks for a name, then signs in as the owner;
a second `app` reuses the server; the update banner's swap comes back as 99.0.0, still in app mode; `app --quit` stops it;
the uninstaller stops a running BeeHerd and removes the program and its shortcuts but keeps the hive. With Setup also:
the installed BeeHerd.exe has no console (GUI subsystem) and keeps that through the update, Windows' Apps list shows the
updated version, and the tray icon's Open and Quit work.
The app's data goes to a temporary folder (HOME, LOCALAPPDATA and XDG_DATA_HOME point there), except with Setup and the
.dmg: Windows' uninstaller and macOS's `open` use the real profile, so there it is the runner's own (runners are thrown away)."""
import hashlib, http.server, json, os, re, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from pathlib import Path

binary, release, package = sys.argv[1], Path(sys.argv[2]), (sys.argv[3] if len(sys.argv) > 3 else "")
setup, dmg, appimage = package.endswith(".exe"), package.endswith(".dmg"), package.endswith(".AppImage")
t = Path(tempfile.mkdtemp())
env = {**os.environ, "HOME": str(t), "LOCALAPPDATA": str(t / "local"), "XDG_DATA_HOME": str(t / "data"),
       "BEEHERD_NO_BROWSER": "1", "BEEHERD_UPDATE_URL": "http://127.0.0.1:8811/latest.json"}
env.pop("BEEHERD_HOME", None)
if setup:
    env["LOCALAPPDATA"] = os.environ["LOCALAPPDATA"]
if dmg:
    env["HOME"] = os.environ["HOME"]
home = (Path(env["LOCALAPPDATA"]) / "BeeHerd" if os.name == "nt" else Path(env["HOME"]) / "Library" / "Application Support" / "BeeHerd"
        if sys.platform == "darwin" else t / "data" / "beeherd") / "hive"  # where the app keeps its hive


done = False
import atexit
atexit.register(lambda: done or not (home / "beeherd.log").exists() or print("-- beeherd.log\n" + (home / "beeherd.log").read_text(encoding="utf-8", errors="replace")[-4000:]))


def step(msg):
    print(f"-- {msg}", flush=True)


def wait(what, ok, secs=60):
    end = time.time() + secs
    while time.time() < end:
        try:
            if ok():
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    raise SystemExit(f"FAILED: {what}")


def call(port, method, path, body=None, token=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    if token:
        req.add_header("authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def run(*args):
    out = subprocess.run([exe, *args], env=env, capture_output=True, text=True, timeout=120)
    if out.returncode:
        raise SystemExit(f"FAILED: {exe} {' '.join(args)} -> {out.returncode}\n{out.stdout}{out.stderr}")
    return out.stdout


def link():
    m = re.search(r"http://127\.0\.0\.1:(\d+)/#login=([\w-]+)", run("app"))
    assert m, "no sign-in link printed"
    return int(m[1]), m[2]


def alive(port):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/manifest.webmanifest", timeout=3).close()
        return True
    except OSError:
        return False


# the fake release: RELEASE_BINARY under its asset name, with SHA256SUMS
rel = t / "rel"
rel.mkdir()
(rel / release.name).write_bytes(release.read_bytes())
(rel / "SHA256SUMS").write_text(f"{hashlib.sha256(release.read_bytes()).hexdigest()}  {release.name}\n")
(rel / "latest.json").write_text(json.dumps({"tag_name": "v99.0.0", "assets": [
    {"name": n, "browser_download_url": f"http://127.0.0.1:8811/{n}"} for n in (release.name, "SHA256SUMS")]}))
web = http.server.ThreadingHTTPServer(("127.0.0.1", 8811), lambda *a: http.server.SimpleHTTPRequestHandler(*a, directory=str(rel)))
threading.Thread(target=web.serve_forever, daemon=True).start()

if setup:
    step("install with Setup (silent, with 'start at sign-in')")
    subprocess.run([package, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS=startup", f"/LOG={t / 'setup.log'}"], check=True, timeout=300)
    app_dir = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "BeeHerd"
    menu = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    exe = str(app_dir / "BeeHerd.exe")
    for f in (Path(exe), app_dir / "unins000.exe", menu / "BeeHerd.lnk", menu / "Startup" / "BeeHerd.lnk"):
        assert f.exists(), f"Setup did not make {f}"
    import winreg
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import beeherd
    reg = lambda name: winreg.QueryValueEx(winreg.OpenKey(winreg.HKEY_CURRENT_USER, beeherd.UNINSTALL_KEY), name)[0]
    assert reg("DisplayName") == "BeeHerd"
    assert beeherd.pe_subsystem(exe) == 2, "the installed BeeHerd.exe must not open a console"
elif dmg:
    step("install from the disk image: BeeHerd.app into /Applications")
    app_dir = Path("/Applications/BeeHerd.app")
    subprocess.run(["rm", "-rf", str(app_dir)], check=True)
    subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", str(t / "mnt"), package], check=True, timeout=120)
    assert (t / "mnt" / "Applications").is_symlink(), "the image should offer the Applications folder to drag onto"
    subprocess.run(["cp", "-R", str(t / "mnt" / "BeeHerd.app"), "/Applications/"], check=True)
    subprocess.run(["hdiutil", "detach", "-quiet", str(t / "mnt")], check=True, timeout=120)
    exe = str(app_dir / "Contents" / "MacOS" / "BeeHerd")
    import plistlib
    version = lambda: plistlib.loads((app_dir / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"]
    print(f"   BeeHerd.app {version()}")
else:
    exe = str(t / "app" / Path(package or binary).name)
    Path(exe).parent.mkdir()
    Path(exe).write_bytes(Path(package or binary).read_bytes())
    os.chmod(exe, 0o755)

step("first run: one hidden server, a one-time link that asks for the owner's name")
port, code = link()
assert alive(port)
s, b = call(port, "POST", "/v1/login", {"code": code})
assert s == 200 and b.get("setup") is True and b["name"], (s, b)
s, b = call(port, "POST", "/v1/login", {"code": code, "name": "tester"})
assert s == 200 and b["new"] is True, (s, b)
tok = b["token"]
assert call(port, "POST", "/v1/login", {"code": code})[0] == 403, "a link works once"
s, v = call(port, "GET", "/v1/view", token=tok)
assert s == 200 and v["app"] is True and v["owner"] == "tester", (s, v.get("owner"))

step("second run: the same server, a new link signs in as the same owner")
port2, code2 = link()
assert port2 == port, (port, port2)
assert call(port, "POST", "/v1/login", {"code": code2})[1] == {"token": tok, "new": False}
assert (home / "app.json").exists() and (home / "app-token").exists(), f"no app files in {home}"
if appimage:
    entry = t / "data" / "applications" / "beeherd.desktop"
    assert f'Exec="{exe}" app' in entry.read_text(), "the AppImage should add itself to the app list"
    assert (t / "data" / "icons" / "hicolor" / "512x512" / "apps" / "beeherd.png").exists()

step("update from the banner: swap to 99.0.0 and come back on the same port, still the app")
wait("update banner", lambda: call(port, "GET", "/v1/view", token=tok)[1].get("update", {}).get("latest") == "99.0.0")
s, b = call(port, "POST", "/v1/update", token=tok)
assert s == 202, (s, b)
time.sleep(3)
wait("server back as 99.0.0", lambda: (v := call(port, "GET", "/v1/view", token=tok)[1]) and "update" not in v and v.get("app") is True, 120)
assert run("--version").strip() == "beeherd 99.0.0"
assert list(home.parent.glob("hive.bak-*")), "hive backed up before the swap"

if setup:
    step("installed app after the update: still no console, Apps list says 99.0.0, tray Open and Quit")
    assert beeherd.pe_subsystem(exe) == 2, "the update brought a console back"
    assert reg("DisplayVersion") == "99.0.0", reg("DisplayVersion")
    import ctypes
    log = home / "beeherd.log"
    wait("tray icon", lambda: "tray icon on" in log.read_text(encoding="utf-8", errors="replace"), 30)
    hwnd = ctypes.windll.user32.FindWindowW("BeeHerdTray", None)
    assert hwnd, "no tray window"
    before = log.read_text(encoding="utf-8", errors="replace").count("#login=")
    ctypes.windll.user32.PostMessageW(hwnd, 0x0111, 1, 0)  # menu: Open BeeHerd
    wait("tray Open makes a sign-in link", lambda: log.read_text(encoding="utf-8", errors="replace").count("#login=") > before, 20)
    ctypes.windll.user32.PostMessageW(hwnd, 0x0111, 2, 0)  # menu: Quit
    wait("tray Quit stops BeeHerd", lambda: not alive(port), 30)
    print("   tray: Open and Quit worked")
elif dmg:
    step("BeeHerd.app after the update: Get Info says 99.0.0; opened from Finder it sits in the menu bar, and goes with BeeHerd")
    assert version() == "99.0.0", version()
    log = home / "beeherd.log"
    subprocess.run(["launchctl", "setenv", "BEEHERD_NO_BROWSER", "1"], check=True)  # what `open` hands the app
    subprocess.run(["open", str(app_dir)], check=True)
    wait("menu bar icon", lambda: "menu bar icon on" in log.read_text(encoding="utf-8", errors="replace"), 60)
    bar = lambda: subprocess.run(["pgrep", "-f", f"^{exe}( -psn\\S*)?$"], capture_output=True).returncode == 0  # not the server
    assert bar(), "the menu bar process is gone too soon"
    print("   " + run("app", "--quit").strip())
    wait("menu bar icon gone with BeeHerd", lambda: not bar(), 30)
    subprocess.run(["launchctl", "unsetenv", "BEEHERD_NO_BROWSER"])
    print("   menu bar: on while BeeHerd ran, gone after it stopped")
else:
    step("quit")
    print("   " + run("app", "--quit").strip())
    assert not alive(port)

if setup:
    step("uninstall while BeeHerd runs in the background: it is stopped, the program goes, the hive stays")
    print("   " + run("app", "--background").strip())
    assert alive(port)
    subprocess.run([str(app_dir / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True, timeout=300)
    wait("program removed", lambda: not Path(exe).exists() and not (menu / "BeeHerd.lnk").exists() and not (menu / "Startup" / "BeeHerd.lnk").exists(), 120)
    assert not alive(port), "uninstall left BeeHerd running"
    assert (home / "state.json").exists(), "uninstall must keep the hive"

if dmg or appimage:
    step("remove: delete the app; the hive stays")
    subprocess.run(["rm", "-rf", str(app_dir) if dmg else exe], check=True)
    if appimage:
        entry.unlink()
    assert (home / "state.json").exists()

web.shutdown()
done = True
print("app flow ok")
