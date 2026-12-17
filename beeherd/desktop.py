"""The desktop app: `beeherd app`, the tray / menu bar, the one-time sign-in link."""
import json, os, re, secrets, signal, subprocess, sys, threading, time, urllib.request
from pathlib import Path
from .common import APP, NAME_RE, VERSION, Err, sha
from .update import FRESH, program

# The desktop app: `beeherd app` (or a double-click on the binary) runs `serve --app` in the background on this machine and
# opens the browser signed in as the owner through a one-time link. The app keeps the owner token in its hive folder: whoever
# can read that folder can already rewrite state.json, so the file gives nobody more than they have.
APP_PORT, LOGIN_MINUTES = 8790, 5


def app_home():
    if os.environ.get("BEEHERD_HOME"):
        return Path(os.environ["BEEHERD_HOME"])
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "BeeHerd"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "BeeHerd"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "beeherd"
    return base / "hive"


def default_owner():
    try:
        import getpass
        name = re.sub(r"[^\w-]", "", getpass.getuser())[:24]
    except Exception:  # no user name to be had (some containers): fall back
        name = ""
    return name if NAME_RE.match(name) and name != "all" else "owner"


def app_running(home):
    """The port of this hive's app server, if one answers."""
    try:
        port = int(json.loads((Path(home) / "app.json").read_text(encoding="utf-8"))["port"])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/manifest.webmanifest", timeout=3) as r:
            return port if r.status == 200 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def login_code(home):
    """A one-time sign-in code for the app's link; one at a time: a newer one replaces an unused older one."""
    code, p = secrets.token_urlsafe(18), Path(home) / "login-code"
    p.write_text(json.dumps({"hash": sha(code), "until": time.time() + LOGIN_MINUTES * 60}), encoding="utf-8")
    os.chmod(p, 0o600)
    return code


def board_url(url):
    """The address of a board that already runs somewhere else, for an app that only opens it."""
    u = urllib.parse.urlsplit(str(url).strip())
    if u.scheme not in ("http", "https") or not u.hostname or u.username:
        raise Err(400, "the board's address starts with https:// or http://")
    return f"{u.scheme}://{u.netloc}"


def show(url, env=os.environ, exists=os.path.exists, run=subprocess.Popen, nt=os.name == "nt"):
    """Open the view. On Windows in a window of its own, not a browser tab: Edge (on every Windows 10 and 11) or Chrome in app mode."""
    if env.get("BEEHERD_NO_BROWSER") in ("1", "true", "yes"):
        return
    if nt:
        for exe in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            for base in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
                if env.get(base) and exists(p := f"{env[base]}\\{exe}"):
                    return run([p, f"--app={url}"])
    import webbrowser
    webbrowser.open(url)


def open_app(home, port):
    """This machine's BeeHerd, signed in through a one-time link."""
    url = f"http://127.0.0.1:{port}/#login={login_code(home)}"
    print(f"BeeHerd is running. Open (works once, for {LOGIN_MINUTES} minutes): {url}\n(beeherd --help lists the other commands)", flush=True)
    show(url)


def tray(home, port, quit):
    """Windows: the app's icon in the notification area (Open BeeHerd, Quit; a double-click opens). Standard library only
    (ctypes); it runs its own message loop on a thread. Returns a function that removes the icon. The menu items arrive as
    WM_COMMAND 1 and 2 on the window class "BeeHerdTray", which is also how deploy/test-app.py presses them."""
    import ctypes
    from ctypes import wintypes as W
    u32, s32, k32 = ctypes.windll.user32, ctypes.windll.shell32, ctypes.windll.kernel32
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", W.HINSTANCE), ("hIcon", W.HICON), ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH),
                    ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR)]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT), ("uFlags", W.UINT), ("uCallbackMessage", W.UINT),
                    ("hIcon", W.HICON), ("szTip", W.WCHAR * 128), ("dwState", W.DWORD), ("dwStateMask", W.DWORD),
                    ("szInfo", W.WCHAR * 256), ("uVersion", W.UINT), ("szInfoTitle", W.WCHAR * 64), ("dwInfoFlags", W.DWORD),
                    ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", W.HICON)]

    u32.DefWindowProcW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    u32.DefWindowProcW.restype = LRESULT
    u32.CreateWindowExW.restype = W.HWND
    u32.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]
    u32.TrackPopupMenu.argtypes = [W.HMENU, W.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.HWND, W.LPVOID]
    u32.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    s32.ExtractIconW.restype = W.HICON
    s32.ExtractIconW.argtypes = [W.HINSTANCE, W.LPCWSTR, W.UINT]
    ko = k32.GetUserDefaultUILanguage() & 0x3FF == 0x12  # LANG_KOREAN
    labels = ("BeeHerd 열기", "종료") if ko else ("Open BeeHerd", "Quit")
    CB, WM_COMMAND, WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_CONTEXTMENU = 0x8001, 0x0111, 0x0203, 0x0205, 0x007B
    nid, ready, keep = NOTIFYICONDATAW(), threading.Event(), {}

    def proc(hwnd, msg, wp, lp):
        if msg == CB and lp & 0xFFFF == WM_LBUTTONDBLCLK:
            u32.PostMessageW(hwnd, WM_COMMAND, 1, 0)
        elif msg == CB and lp & 0xFFFF in (WM_RBUTTONUP, WM_CONTEXTMENU):
            menu, pt = u32.CreatePopupMenu(), W.POINT()
            u32.AppendMenuW(menu, 0, 1, labels[0])
            u32.AppendMenuW(menu, 0, 2, labels[1])
            u32.GetCursorPos(ctypes.byref(pt))
            u32.SetForegroundWindow(hwnd)  # or the menu does not close when the user clicks elsewhere
            cmd = u32.TrackPopupMenu(menu, 0x0100 | 0x0002, pt.x, pt.y, 0, hwnd, None)  # TPM_RETURNCMD | TPM_RIGHTBUTTON
            u32.DestroyMenu(menu)
            if cmd:
                u32.PostMessageW(hwnd, WM_COMMAND, cmd, 0)
        elif msg == WM_COMMAND and wp in (1, 2):
            try:
                open_app(home, port) if wp == 1 else (s32.Shell_NotifyIconW(2, ctypes.byref(nid)), quit())  # NIM_DELETE
            except Exception as e:  # a failed open must not take the icon down
                print(f"tray: {e}", flush=True)
            return 0
        return u32.DefWindowProcW(hwnd, msg, wp, lp)

    def loop():
        keep["proc"] = WNDPROC(proc)  # held, or ctypes frees the callback under Windows
        hinst = k32.GetModuleHandleW(None)
        wc = WNDCLASSW(lpfnWndProc=keep["proc"], hInstance=hinst, lpszClassName="BeeHerdTray")
        u32.RegisterClassW(ctypes.byref(wc))
        hwnd = u32.CreateWindowExW(0, "BeeHerdTray", "BeeHerd", 0, 0, 0, 0, 0, None, None, hinst, None)
        icon = s32.ExtractIconW(hinst, sys.executable, 0) if getattr(sys, "frozen", False) else None
        nid.cbSize, nid.hWnd, nid.uID, nid.uFlags, nid.uCallbackMessage = ctypes.sizeof(nid), hwnd, 1, 0x1 | 0x2 | 0x4, CB
        nid.hIcon = icon or u32.LoadIconW(None, ctypes.c_void_p(32512))  # IDI_APPLICATION when run from source
        nid.szTip = f"BeeHerd {VERSION}"
        keep["on"] = bool(s32.Shell_NotifyIconW(0, ctypes.byref(nid)))  # NIM_ADD
        print(f"tray icon {'on' if keep['on'] else 'failed'}", flush=True)
        ready.set()
        msg = W.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=loop, daemon=True).start()
    ready.wait(10)
    return lambda: s32.Shell_NotifyIconW(2, ctypes.byref(nid))  # shortcut: no re-add after Explorer restarts; reopen BeeHerd to get it back


def app_stop(home):
    """Stop this machine's BeeHerd (the app's Quit, `app --quit`, the uninstallers). True once it is down."""
    port = app_running(home)
    if not port:
        return True
    tok = (home / "app-token").read_text(encoding="utf-8").strip() if (home / "app-token").exists() else ""
    try:
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/v1/quit", method="POST",
                                                      headers={"authorization": f"Bearer {tok}"}), timeout=10).close()
    except OSError:  # no owner yet (setup never finished): stop it the hard way
        os.kill(json.loads((home / "app.json").read_text(encoding="utf-8"))["pid"], signal.SIGTERM)
    for _ in range(50):
        if not app_running(home):
            return True
        time.sleep(0.2)
    return False


def desktop_entry():
    """Linux AppImage: put BeeHerd in the desktop's app list (again on each start, as the AppImage may have moved)."""
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    try:
        (data / "applications").mkdir(parents=True, exist_ok=True)
        icon = data / "icons" / "hicolor" / "512x512" / "apps" / "beeherd.png"
        icon.parent.mkdir(parents=True, exist_ok=True)
        icon.write_bytes((APP / "icons" / "icon-512.png").read_bytes())
        (data / "applications" / "beeherd.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=BeeHerd\nComment=The go-between for your personal agents\n"
            f"Exec=\"{os.environ['APPIMAGE']}\" app\nIcon=beeherd\nTerminal=false\nCategories=Network;Office;\n", encoding="utf-8")
    except OSError as e:  # no app-list entry is no reason not to start
        print(f"could not add BeeHerd to the app list: {e}")


def app(argv, bar=False):
    """beeherd app [--background|--quit|--connect URL|--local]: start this machine's BeeHerd if it is not running, then open it in the browser.
    bar (macOS, BeeHerd.app opened from Finder): then stay in the menu bar until BeeHerd stops."""
    home = app_home()
    home.mkdir(parents=True, exist_ok=True)
    if argv == ["--quit"]:
        if not app_running(home):
            return print("BeeHerd is not running")
        if not app_stop(home):
            raise Err(500, "BeeHerd did not stop")
        return print("BeeHerd stopped")
    if os.environ.get("APPIMAGE"):
        desktop_entry()
    # A board that already runs elsewhere (the phone, the PC and the laptop on one board): this app only opens it.
    remote = home / "board-url"
    if argv[:1] == ["--connect"] and len(argv) == 2:
        remote.write_text(board_url(argv[1]), encoding="utf-8")
        argv = []
    elif argv == ["--local"]:
        remote.unlink(missing_ok=True)
        argv = []
    if remote.exists():
        url = remote.read_text(encoding="utf-8").strip()
        return print(f"BeeHerd opens the board at {url} (beeherd app --local goes back to a board on this machine)") or (argv == ["--background"] or show(f"{url}/?app=1"))
    port = app_running(home)
    if not port:
        # not frozen: run the package folder (its __main__.py), from a checkout or an install
        cmd = [program()] + ([] if getattr(sys, "frozen", False) else [str(Path(__file__).resolve().parent)]) + ["serve", "--app"]
        env = {**FRESH, "BEEHERD_HOME": str(home)}
        if os.name == "nt":  # no console window, and not tied to the console this was started from
            subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=0x08000000 | 0x00000200)  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
        else:
            subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        for _ in range(150):
            if port := app_running(home):
                break
            time.sleep(0.2)
        else:
            raise Err(500, f"BeeHerd did not start; see {home / 'beeherd.log'}")
    if argv == ["--background"]:
        return print(f"BeeHerd is running on http://127.0.0.1:{port}")
    open_app(home, port)
    if bar:
        menubar(home)


def menubar(home):
    """macOS: BeeHerd's icon in the menu bar while its server runs (Open BeeHerd, Quit); opening BeeHerd.app again opens
    the browser. Standard library only: ctypes on the Objective-C runtime. Runs on the main thread until BeeHerd stops."""
    import ctypes, ctypes.util
    V, S = ctypes.c_void_p, ctypes.c_char_p
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    ctypes.cdll.LoadLibrary(ctypes.util.find_library("AppKit"))
    for f, res, args in (("objc_getClass", V, [S]), ("sel_registerName", V, [S]), ("objc_allocateClassPair", V, [V, S, ctypes.c_size_t]),
                         ("class_addMethod", ctypes.c_bool, [V, V, V, S]), ("objc_registerClassPair", None, [V])):
        getattr(objc, f).restype, getattr(objc, f).argtypes = res, args
    send = ctypes.cast(objc.objc_msgSend, V).value

    def msg(obj, name, *args, restype=V, argtypes=()):  # objc_msgSend with this call's exact types (arm64 needs them)
        return ctypes.CFUNCTYPE(restype, V, V, *argtypes)(send)(obj, objc.sel_registerName(name.encode()), *args)

    cls = lambda n: objc.objc_getClass(n.encode())
    text = lambda t: msg(cls("NSString"), "stringWithUTF8String:", t.encode(), argtypes=(S,))
    lang = msg(msg(cls("NSLocale"), "preferredLanguages"), "firstObject")
    ko = (msg(lang, "UTF8String", restype=S) or b"").startswith(b"ko") if lang else False
    nsapp = msg(cls("NSApplication"), "sharedApplication")

    def log(line):
        with open(home / "beeherd.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def do_open(*_):
        try:
            open_app(home, app_running(home))
        except Exception as e:  # a failed open must not take the icon down
            log(f"menu bar: {e}")

    def do_quit(*_):
        app_stop(home)
        msg(nsapp, "terminate:", None, restype=None, argtypes=(V,))

    def reopen(*_):
        do_open()
        return True

    keep = [ctypes.CFUNCTYPE(None, V, V, V)(do_open), ctypes.CFUNCTYPE(None, V, V, V)(do_quit),
            ctypes.CFUNCTYPE(ctypes.c_bool, V, V, V, ctypes.c_bool)(reopen)]  # held, or ctypes frees them under AppKit
    delegate_cls = objc.objc_allocateClassPair(cls("NSObject"), b"BeeHerdMenu", 0)
    for name, fn, types in (("openBeeHerd:", keep[0], b"v@:@"), ("quitBeeHerd:", keep[1], b"v@:@"),
                            ("applicationShouldHandleReopen:hasVisibleWindows:", keep[2], b"c@:@c")):
        objc.class_addMethod(delegate_cls, objc.sel_registerName(name.encode()), ctypes.cast(fn, V), types)
    objc.objc_registerClassPair(delegate_cls)
    delegate = msg(msg(delegate_cls, "alloc"), "init")
    msg(nsapp, "setActivationPolicy:", 1, restype=ctypes.c_bool, argtypes=(ctypes.c_long,))  # accessory: menu bar, no Dock icon
    msg(nsapp, "setDelegate:", delegate, restype=None, argtypes=(V,))
    item = msg(msg(cls("NSStatusBar"), "systemStatusBar"), "statusItemWithLength:", -1.0, argtypes=(ctypes.c_double,))
    msg(item, "retain")
    button = msg(item, "button")
    img = msg(msg(cls("NSImage"), "alloc"), "initWithContentsOfFile:", text(str(APP / "icons" / "icon-192.png")), argtypes=(V,))

    class NSSize(ctypes.Structure):
        _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]
    if img:
        msg(img, "setSize:", NSSize(18, 18), restype=None, argtypes=(NSSize,))
        msg(button, "setImage:", img, restype=None, argtypes=(V,))
    else:
        msg(button, "setTitle:", text("BeeHerd"), restype=None, argtypes=(V,))
    msg(button, "setToolTip:", text(f"BeeHerd {VERSION}"), restype=None, argtypes=(V,))
    menu = msg(msg(cls("NSMenu"), "alloc"), "init")
    for title, action in ((("BeeHerd 열기" if ko else "Open BeeHerd"), "openBeeHerd:"), (("종료" if ko else "Quit"), "quitBeeHerd:")):
        mi = msg(msg(cls("NSMenuItem"), "alloc"), "initWithTitle:action:keyEquivalent:", text(title),
                 objc.sel_registerName(action.encode()), text(""), argtypes=(V, V, V))
        msg(mi, "setTarget:", delegate, restype=None, argtypes=(V,))
        msg(menu, "addItem:", mi, restype=None, argtypes=(V,))
    msg(item, "setMenu:", menu, restype=None, argtypes=(V,))
    log(f"menu bar icon {'on' if item and button else 'failed'}")

    def watch():  # BeeHerd stopped some other way (the view's Quit, an uninstall): the icon goes with it
        while app_running(home):
            time.sleep(3)
        msg(nsapp, "performSelectorOnMainThread:withObject:waitUntilDone:", objc.sel_registerName(b"terminate:"), None, False,
            restype=None, argtypes=(V, V, ctypes.c_bool))
    threading.Thread(target=watch, daemon=True).start()
    msg(nsapp, "run", restype=None)
