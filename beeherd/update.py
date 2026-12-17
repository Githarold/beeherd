"""Updates: a one-file binary replaces itself; any other install is told the command to run."""
import hashlib, json, os, platform, plistlib, re, shutil, subprocess, sys, urllib.request
from datetime import datetime
from pathlib import Path
from .common import APP, VERSION, Err

# ---- updates: a one-file binary replaces itself; any other install is told the command to run ----
UPDATE_URL = "https://api.github.com/repos/Githarold/beeherd/releases/latest"  # BEEHERD_UPDATE_URL overrides it (tests, a mirror)
UPDATE_EVERY = 6 * 3600


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])


def install_kind():
    """binary (it can replace itself), brew, docker, pipx, pip or source."""
    if getattr(sys, "frozen", False):
        return "brew" if "Cellar" in Path(sys.executable).resolve().parts else "binary"  # Homebrew keeps its own record of it
    if Path("/.dockerenv").exists():
        return "docker"
    if "site-packages" in APP.parts or "dist-packages" in APP.parts:
        return "pipx" if "pipx" in sys.prefix else "pip"
    return "source"


def update_command(kind, tag):
    return {"brew": "brew upgrade beeherd", "docker": f"docker build -t beeherd https://github.com/Githarold/beeherd.git#{tag}",
            "pipx": f"pipx install --force git+https://github.com/Githarold/beeherd@{tag}",
            "pip": f"pip install -U git+https://github.com/Githarold/beeherd@{tag}",
            "source": f"git -C {APP} pull"}.get(kind)


def asset_name():
    o = {"linux": "linux", "darwin": "macos", "win32": "windows"}.get(sys.platform)
    a = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower())
    if o == "linux" and a and os.environ.get("APPIMAGE"):  # an AppImage replaces itself with the next AppImage
        return f"BeeHerd-linux-{a}.AppImage"
    return o and a and f"beeherd-{o}-{a}" + (".exe" if o == "windows" else "")


def program():
    """The file this BeeHerd runs from and would replace: the AppImage when inside one, else the binary itself."""
    return os.environ.get("APPIMAGE") or sys.executable


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"user-agent": f"BeeHerd/{VERSION}", "accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest_release(url=None):
    """{version, tag, assets: {name: url}} of the newest release."""
    try:
        r = json.loads(fetch(url or os.environ.get("BEEHERD_UPDATE_URL") or UPDATE_URL))
        tag = str(r["tag_name"])
        return {"version": tag.lstrip("v"), "tag": tag, "assets": {a["name"]: a["browser_download_url"] for a in r.get("assets", [])}}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Err(502, f"cannot read the latest release: {e}")


def update_info(rel, kind=None):
    """What the owner's banner shows, or None when this is the newest version."""
    if vtuple(rel["version"]) <= vtuple(VERSION):
        return None
    kind = kind or install_kind()
    can = kind == "binary" and asset_name() in rel["assets"] and "SHA256SUMS" in rel["assets"]
    return {"current": VERSION, "latest": rel["version"], "kind": kind, "can_apply": can,
            **({} if can else {"command": update_command(kind, rel["tag"]) or f"download {rel['tag']} from GitHub Releases"})}


def pe_subsystem(path, value=None):
    """A Windows .exe's subsystem: 2 = GUI (no console window), 3 = console; None for anything else. With value, sets it.
    The installer's BeeHerd.exe is the release binary set to GUI, so nothing flashes a console; it keeps that through updates."""
    with open(path, "r+b" if value else "rb") as f:
        head = f.read(4096)
        if head[:2] != b"MZ" or len(head) < 64:
            return None
        at = int.from_bytes(head[60:64], "little") + 4 + 20 + 68  # PE header, COFF header, then Subsystem in the optional header
        if head[at - 92:at - 88] != b"PE\0\0" or at + 2 > len(head):
            return None
        if value:
            f.seek(at)
            f.write(value.to_bytes(2, "little"))
        return value or int.from_bytes(head[at:at + 2], "little")


UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{D5506B59-6690-4719-9C14-0CC65CD42989}_is1"  # deploy/windows/beeherd.iss AppId


def note_installed_version(version, exe):
    """After an update of the installed app, Windows' Apps list shows the new version too. Quiet when not installed by Setup."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            where = Path(winreg.QueryValueEx(k, "InstallLocation")[0])
            if where.resolve() == Path(exe).resolve().parent:
                winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
    except (ImportError, OSError):
        pass


def apply_update(rel, home=None, exe=None):
    """Replace this one-file binary with the release's. Download, check it against SHA256SUMS, run it once, back up the
    hive, then swap; nothing changes when a step before the swap fails, and a failed swap leaves the old binary in place.
    Windows cannot overwrite a running .exe but can rename it: it becomes <name>.old, removed at the next start.
    Returns the backup folder (or None without a hive)."""
    exe, name = Path(exe or program()), asset_name()
    if name not in rel["assets"] or "SHA256SUMS" not in rel["assets"]:
        raise Err(400, f"release {rel['tag']} has no {name} or SHA256SUMS")
    try:
        sums = {n.lstrip("*"): h for h, n in (x.split(None, 1) for x in fetch(rel["assets"]["SHA256SUMS"]).decode().splitlines() if x.strip())}
        data = fetch(rel["assets"][name], timeout=300)
    except (OSError, ValueError) as e:
        raise Err(502, f"download failed: {e}")
    if hashlib.sha256(data).hexdigest() != sums.get(name):
        raise Err(502, f"{name} does not match SHA256SUMS: not installed")
    new, old = exe.with_name(exe.name + ".new"), exe.with_name(exe.name + ".old")
    try:
        new.write_bytes(data)
        new.chmod(0o755)
        if pe_subsystem(exe) == 2:  # the installed app: keep it free of a console window
            pe_subsystem(new, 2)
        r = subprocess.run([str(new), "--version"], capture_output=True, text=True, timeout=120,
                           env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        if r.returncode or not r.stdout.startswith("beeherd "):
            raise Err(502, f"the new binary did not run: {(r.stdout + r.stderr).strip()[:200]}")
    except (OSError, subprocess.TimeoutExpired) as e:
        new.unlink(missing_ok=True)
        raise Err(500, f"cannot write or run {new} ({e}); reinstall with deploy/install.sh")
    except Err:
        new.unlink(missing_ok=True)
        raise
    backup = None
    if home and Path(home).is_dir():
        backup = Path(f"{Path(home).resolve()}.bak-{VERSION}-{datetime.now():%Y%m%d%H%M%S}")
        shutil.copytree(home, backup)
    try:
        if os.name == "nt":
            old.unlink(missing_ok=True)
            exe.rename(old)
        os.replace(new, exe)
    except OSError as e:
        if os.name == "nt" and old.exists() and not exe.exists():
            old.rename(exe)
        new.unlink(missing_ok=True)
        raise Err(500, f"could not replace {exe} ({e}); the old binary is still in place")
    if os.name == "nt":
        note_installed_version(rel["version"], exe)
    plist = exe.parent.parent / "Info.plist"
    if exe.parent.name == "MacOS" and plist.exists():  # BeeHerd.app: Finder's Get Info shows the new version too
        try:  # plistlib is imported at the top: after the swap a one-file binary cannot load modules from itself
            info = plistlib.loads(plist.read_bytes())
            info["CFBundleShortVersionString"] = info["CFBundleVersion"] = rel["version"]
            plist.write_bytes(plistlib.dumps(info))
        except (OSError, ValueError):
            pass
    return backup


FRESH = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}  # else a one-file binary started from one reuses its unpacked files


def restart_self():
    """Run the (new) binary with the same arguments in place of this one. The caller has closed the listening socket."""
    args = [program(), *sys.argv[1:]]
    if os.name != "nt":
        os.execve(args[0], args, FRESH)  # same PID, so a service manager keeps tracking it
    hide = 0x08000000 if "--app" in args else 0  # CREATE_NO_WINDOW: the app's server has no console
    try:  # leave a job object the old process may be in, so the new one outlives it
        subprocess.Popen(args, env=FRESH, creationflags=0x01000000 | hide)  # CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        subprocess.Popen(args, env=FRESH, creationflags=hide)
    os._exit(0)
