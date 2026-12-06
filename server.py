#!/usr/bin/env python3
"""Turn a phone into a speaker and touchpad for this PC, over the local network.

Audio: captures the default sink's monitor with `parec` (PipeWire/PulseAudio)
and sends raw 16-bit PCM over a long-lived HTTP response.

Control: a WebSocket at /ws, open to clients on the local network only,
receives touchpad gestures and injects them into X11 through XTest.
"""

import argparse
import base64
import ctypes
import ctypes.util
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

RATE = 48000
CHANNELS = 2
CHUNK = RATE * CHANNELS * 2 // 100  # 10 ms of s16le audio
HERE = Path(__file__).parent
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# Keys the page may send by name; anything else is rejected.
ALLOWED_KEYS = {
    "Return", "BackSpace", "Escape", "Tab", "space", "Delete",
    "Up", "Down", "Left", "Right", "Home", "End", "Prior", "Next",
    "F5", "F11", "super",
    "XF86AudioRaiseVolume", "XF86AudioLowerVolume", "XF86AudioMute",
    "alt+Tab", "alt+F4", "ctrl+w", "ctrl+t", "ctrl+l", "ctrl+c", "ctrl+v",
}

# Keys the gamepad pages may hold down (matching the emulator bindings).
GAMEPAD_KEYS = {"Return", "BackSpace", "Up", "Down", "Left", "Right"} | set("hjkluiopwasdnm8264")


# ------------------------------------------------------------- pairing ----
# A phone must pair once before it can hear the audio or control the PC:
# scanning the QR code (which carries the PIN) or typing the PIN sets a
# long-lived cookie. Changing the PIN (--new-pin) unpairs every phone.
CONF_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "sofadeck"
COOKIE = "sofadeck"
MAX_FAILS, LOCK_SECONDS = 5, 60


class Pairing:
    def __init__(self, new_pin: bool = False):
        path = CONF_DIR / "pairing.json"
        data = {}
        if path.exists() and not new_pin:
            data = json.loads(path.read_text())
        if not data.get("pin") or not data.get("key"):
            data = {"pin": f"{secrets.randbelow(10**6):06d}", "key": secrets.token_hex(32)}
            CONF_DIR.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data))
            tmp.chmod(0o600)
            tmp.replace(path)
        self.pin = data["pin"]
        self.token = hmac.new(bytes.fromhex(data["key"]), self.pin.encode(), "sha256").hexdigest()
        self.fails, self.locked_until = 0, 0.0
        self.lock = threading.Lock()

    def check_pin(self, pin: str) -> str:
        """'ok', 'wrong' or 'locked'. Failures are counted for all clients together."""
        with self.lock:
            if time.monotonic() < self.locked_until:
                return "locked"
            if hmac.compare_digest(pin.strip().encode(), self.pin.encode()):
                self.fails = 0
                return "ok"
            self.fails += 1
            if self.fails >= MAX_FAILS:
                self.fails, self.locked_until = 0, time.monotonic() + LOCK_SECONDS
            return "wrong"

    def has_cookie(self, header: str | None) -> bool:
        for part in (header or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE and hmac.compare_digest(value.encode(), self.token.encode()):
                return True
        return False


# --------------------------------------------------------------- power ----
def lock_command() -> list[str] | None:
    """The first screen locker found: gh0stzk's ScreenLocker, betterlockscreen, i3lock, logind."""
    own = Path.home() / ".config/bspwm/bin/ScreenLocker"
    for cmd in (["ScreenLocker"], [str(own)] if own.exists() else None,
                ["betterlockscreen", "-l"], ["i3lock", "-c", "1a1b26"]):
        if cmd and shutil.which(cmd[0]):
            return cmd
    return ["loginctl", "lock-session"] if shutil.which("loginctl") else None


def logind_can(what: str) -> bool:
    """Asks logind (CanPowerOff, CanReboot...) without doing anything."""
    if not shutil.which("busctl"):
        return what in ("CanPowerOff", "CanReboot")
    r = subprocess.run(["busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
                        "org.freedesktop.login1.Manager", what],
                       capture_output=True, text=True, check=False)
    return '"yes"' in r.stdout


def hibernate_resumes() -> bool:
    """Hibernating only helps if the next boot resumes from swap (resume= or
    systemd's resume support set /sys/power/resume); otherwise the PC just
    boots fresh and everything open is lost."""
    try:
        return Path("/sys/power/resume").read_text().strip() not in ("", "0:0")
    except OSError:
        return False


def power_actions() -> dict[str, bool]:
    return {
        "lock": lock_command() is not None,
        "suspend": logind_can("CanSuspend"),
        "hibernate": logind_can("CanHibernate") and hibernate_resumes(),
        "reboot": logind_can("CanReboot"),
        "poweroff": logind_can("CanPowerOff"),
    }


def power(action: str):
    if action == "lock":
        cmd = lock_command()
    elif action in ("suspend", "hibernate", "reboot", "poweroff"):
        cmd = ["systemctl", action]
    else:
        return
    if action == "hibernate" and not hibernate_resumes():
        return
    print(f"* power: {action}")
    if cmd:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


# ---------------------------------------------------------------- apps ----
def data_dirs() -> list[Path]:
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    rest = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [Path(d) for d in [home, *rest.split(":")] if d]


def read_desktop(path: Path) -> dict:
    """The [Desktop Entry] group of a .desktop file, preferring pt_BR names."""
    entry, group = {}, None
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return entry
    for line in lines:
        if line.startswith("["):
            group = line.strip()
            continue
        if group != "[Desktop Entry]" or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        if k in ("Name[pt_BR]", "Name[pt]") and "Name_l" not in entry:
            entry["Name_l"] = v.strip()
        elif "[" not in k:
            entry[k] = v.strip()
    return entry


# Main menu categories (freedesktop "Categories"), first match wins.
CATEGORIES = [
    ("games", {"Game"}),
    ("internet", {"Network", "WebBrowser", "Email", "Chat"}),
    ("media", {"AudioVideo", "Audio", "Video", "Player"}),
    ("graphics", {"Graphics", "Photography"}),
    ("office", {"Office"}),
    ("dev", {"Development", "IDE"}),
    ("system", {"System", "Settings", "FileManager", "TerminalEmulator", "Monitor"}),
    ("utils", {"Utility", "Accessories"}),
]


def app_category(categories: str) -> str:
    cats = {c for c in categories.split(";") if c}
    return next((name for name, keys in CATEGORIES if cats & keys), "other")


def list_apps() -> dict[str, dict]:
    """Visible desktop applications by id (same rules as an app menu)."""
    desktop = set(os.environ.get("XDG_CURRENT_DESKTOP", "").lower().split(":"))
    apps, seen = {}, set()
    for base in data_dirs():
        root = base / "applications"
        if not root.is_dir():
            continue
        for f in sorted(root.rglob("*.desktop")):
            app_id = str(f.relative_to(root)).replace("/", "-")
            if app_id in seen:  # earlier dirs override later ones
                continue
            seen.add(app_id)
            e = read_desktop(f)
            if e.get("Type") != "Application" or not e.get("Exec"):
                continue
            if e.get("NoDisplay") == "true" or e.get("Hidden") == "true":
                continue
            only = {x.lower() for x in e.get("OnlyShowIn", "").split(";") if x}
            never = {x.lower() for x in e.get("NotShowIn", "").split(";") if x}
            if (only and not only & desktop) or never & desktop:
                continue
            if (t := e.get("TryExec")) and not shutil.which(t):
                continue
            apps[app_id] = {"name": e.get("Name_l") or e.get("Name", app_id),
                            "icon": e.get("Icon", ""),
                            "cat": app_category(e.get("Categories", ""))}
    return apps


def icon_theme() -> str:
    try:
        for line in (Path.home() / ".config/gtk-3.0/settings.ini").read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "gtk-icon-theme-name":
                return v.strip()
    except OSError:
        pass
    return "hicolor"


def theme_chain(name: str) -> list[Path]:
    """Directories of a theme and the themes it inherits, then fallbacks."""
    roots = [Path.home() / ".icons"] + [d / "icons" for d in data_dirs()]
    out, todo, done = [], [name], set()
    while todo:
        t = todo.pop(0)
        if t in done:
            continue
        done.add(t)
        for r in roots:
            d = r / t
            if d.is_dir():
                out.append(d)
                idx = d / "index.theme"
                if idx.is_file():
                    for line in idx.read_text(errors="replace").splitlines():
                        if line.startswith("Inherits="):
                            todo += [x.strip() for x in line[9:].split(",") if x.strip()]
                            break
        if not todo:
            todo += [x for x in ("Papirus", "Adwaita", "hicolor") if x not in done]
    return out


ICON_EXT = (".svg", ".png", ".jpg", ".jpeg", ".webp", ".xpm")
_icon_index: tuple[str, list[dict[str, list[Path]]]] | None = None
_icon_lock = threading.Lock()


def icon_index() -> list[dict[str, list[Path]]]:
    """Per theme in lookup order: icon name -> files. Built once per theme."""
    global _icon_index
    theme = icon_theme()
    with _icon_lock:
        if _icon_index and _icon_index[0] == theme:
            return _icon_index[1]
        index = []
        for d in theme_chain(theme) + [Path("/usr/share/pixmaps")]:
            names: dict[str, list[Path]] = {}
            for dirpath, _, files in os.walk(d, followlinks=True):
                if "symbolic" in dirpath:
                    continue
                for f in files:
                    stem, ext = os.path.splitext(f)
                    if ext in (".svg", ".png"):
                        names.setdefault(stem, []).append(Path(dirpath, f))
            index.append(names)
        _icon_index = (theme, index)
        return index


def find_icon(icon: str) -> Path | None:
    if not icon:
        return None
    if "/" in icon:
        p = Path(icon) if icon.startswith("/") else Path.home() / icon
        return p if p.is_file() and p.suffix.lower() in ICON_EXT else None
    def score(p: Path) -> tuple:
        m = re.search(r"/(\d+)(?:x\d+)?(?:@\d)?/", str(p))
        size = int(m.group(1)) if m else (256 if "scalable" in str(p) else 48)
        return ("apps" in p.parts, p.suffix == ".svg", size)
    for names in icon_index():
        if hits := names.get(icon):
            return max(hits, key=score)
    return None


def launch_app(app_id: str):
    # A scope of its own, so the app survives restarts of this service.
    cmd = ["gtk-launch", app_id]
    if shutil.which("systemd-run"):
        cmd = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", *cmd]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def close_window(force: bool = False):
    """Politely close the focused window, or kill its client when force is set."""
    if shutil.which("bspc"):
        r = subprocess.run(["bspc", "node", "-k" if force else "-c"], check=False)
        if r.returncode == 0:
            return
    if force:
        wid = active_window()
        if wid:
            subprocess.run(["xkill", "-id", wid], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.run(["wmctrl", "-c", ":ACTIVE:"], check=False)


HIDE_META = Path("/tmp/Minimize_meta")      # where gh0stzk's HideNode remembers desktops
HIDE_THUMBS = Path("/tmp/Minimize_thumbs")


def bspc(*args: str) -> str:
    return subprocess.run(["bspc", *args], capture_output=True, text=True, check=False).stdout.strip()


def window_action(action: str):
    """Window menu: max (toggle fullscreen), min (hide), restore <wid>."""
    if not shutil.which("bspc"):
        return
    if action == "max":
        bspc("node", "-t", "~fullscreen")
    elif action == "min":
        hide_node = Path.home() / ".config/bspwm/bin/HideNode"
        if hide_node.exists():   # keeps its thumbnail, so ctrl+alt+h can restore it too
            subprocess.run([str(hide_node), "--hide"], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            wid = bspc("query", "-N", "-n", "focused")
            if wid:
                HIDE_META.mkdir(exist_ok=True)
                (HIDE_META / f"{wid}.desktop").write_text(bspc("query", "-D", "-d", "focused", "--names") + "\n")
                bspc("node", wid, "-g", "hidden=on")
    elif action.startswith("restore ") and re.fullmatch(r"0x[0-9A-Fa-f]+", wid := action[8:]):
        if wid not in minimized():
            return
        # Same steps as HideNode's restore().
        (HIDE_THUMBS / f"{wid}.webp").unlink(missing_ok=True)
        bspc("node", wid, "-g", "hidden=off")
        bspc("node", wid, "-t", "tiled ~")
        meta = HIDE_META / f"{wid}.desktop"
        desk = meta.read_text().strip() if meta.exists() else ""
        if desk:
            bspc("node", wid, "-d", desk)
            bspc("desktop", desk, "-f")
        else:
            bspc("node", wid, "-d", "focused")
        bspc("node", wid, "-f")
        meta.unlink(missing_ok=True)


def minimized() -> list[str]:
    """Windows hidden by minimizing (not scratchpads, which hide themselves too)."""
    hidden = set(bspc("query", "-N", "-n", ".hidden.window").split())
    return [f.stem for f in HIDE_META.glob("0x*.desktop") if f.stem in hidden] if HIDE_META.is_dir() else []


# -------------------------------------------------------------- volume ----
def pc_volume() -> dict:
    """Default output's volume (average of channels) and mute, via pactl."""
    def run(*a):
        return subprocess.run(["pactl", *a, "@DEFAULT_SINK@"], capture_output=True,
                              text=True, check=False).stdout
    vols = [int(v) for v in re.findall(r"(\d+)%", run("get-sink-volume"))]
    if not vols:
        return {}
    return {"volume": round(sum(vols) / len(vols)), "muted": "yes" in run("get-sink-mute")}


def set_pc_volume(percent: int):
    percent = max(0, min(100, percent))
    subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{percent}%"], check=False)
    if percent:
        subprocess.run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"], check=False)


def active_window() -> str | None:
    out = subprocess.run(["xprop", "-root", "_NET_ACTIVE_WINDOW"],
                         capture_output=True, text=True, check=False).stdout
    m = re.search(r"window id # (0x[0-9a-f]+)", out)
    return m.group(1) if m and int(m.group(1), 16) else None


def window_info() -> dict:
    """Focused window, whether it is maximized, and the minimized ones, for the window menu."""
    info = describe(active_window()) if active_window() else {}
    info["full"] = bool(shutil.which("bspc") and bspc("query", "-N", "-n", "focused.fullscreen"))
    info["hidden"] = [{"id": w, **describe(w)} for w in minimized()]
    return info


def describe(wid: str) -> dict:
    out = subprocess.run(["xprop", "-id", wid, "_NET_WM_NAME", "WM_NAME", "WM_CLASS"],
                         capture_output=True, text=True, check=False).stdout
    def prop(name):
        m = re.search(rf'^{name}\([^)]*\) = (.*)$', out, re.M)
        return re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)) if m else []
    title = (prop("_NET_WM_NAME") or prop("WM_NAME") or [""])[0]
    cls = prop("WM_CLASS")
    return {"title": title, "app": cls[-1] if cls else ""}


def lan_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


KB_KEY, KB_AUTO_REPEAT_MODE = 1 << 6, 1 << 7


class XKeyboardControl(ctypes.Structure):
    _fields_ = [(f, ctypes.c_int) for f in (
        "key_click_percent", "bell_percent", "bell_pitch", "bell_duration",
        "led", "led_mode", "key", "auto_repeat_mode")]


class X11Input:
    """Mouse injection through libXtst; keys and text through xdotool."""

    def __init__(self):
        self.lock = threading.Lock()
        x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
        self.xtst = ctypes.CDLL(ctypes.util.find_library("Xtst"))
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XStringToKeysym.restype = ctypes.c_ulong
        x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.xtst.XTestFakeKeyEvent.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong,
        ]
        for fn in ("XTestFakeRelativeMotionEvent", "XTestFakeButtonEvent"):
            getattr(self.xtst, fn).argtypes = (
                [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
                if fn == "XTestFakeRelativeMotionEvent"
                else [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
            )
        self.x11 = x11
        self.dpy = x11.XOpenDisplay(None)
        if not self.dpy:
            raise RuntimeError("não consegui abrir o display X11 (DISPLAY não definido?)")
        x11.XChangeKeyboardControl.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XKeyboardControl),
        ]
        self.pads = 0  # connected clients that are using the gamepad

    def _keycode(self, name: str) -> int:
        keysym = self.x11.XStringToKeysym(name.encode())
        return self.x11.XKeysymToKeycode(self.dpy, keysym) if keysym else 0

    def _set_autorepeat(self, on: bool):
        # X auto-repeats only the most recently pressed key, so holding a stick
        # direction and then pressing a button made the game see the direction
        # as released. A real gamepad never repeats, so turn it off for its keys.
        ctl = XKeyboardControl(auto_repeat_mode=int(on))
        with self.lock:
            for name in GAMEPAD_KEYS:
                ctl.key = self._keycode(name)
                if ctl.key:
                    self.x11.XChangeKeyboardControl(
                        self.dpy, KB_KEY | KB_AUTO_REPEAT_MODE, ctypes.byref(ctl))
            self.x11.XFlush(self.dpy)

    def pad_start(self):
        self.pads += 1
        if self.pads == 1:
            self._set_autorepeat(False)

    def pad_stop(self):
        self.pads -= 1
        if self.pads == 0:
            self._set_autorepeat(True)

    def move(self, dx: int, dy: int):
        with self.lock:
            self.xtst.XTestFakeRelativeMotionEvent(self.dpy, dx, dy, 0)
            self.x11.XFlush(self.dpy)

    def button(self, btn: int, down: bool):
        with self.lock:
            self.xtst.XTestFakeButtonEvent(self.dpy, btn, int(down), 0)
            self.x11.XFlush(self.dpy)

    def click(self, btn: int, times: int = 1):
        for _ in range(times):
            self.button(btn, True)
            self.button(btn, False)

    def key_event(self, name: str, down: bool):
        keysym = self.x11.XStringToKeysym(name.encode())
        if not keysym:
            return
        code = self.x11.XKeysymToKeycode(self.dpy, keysym)
        if not code:
            return
        with self.lock:
            self.xtst.XTestFakeKeyEvent(self.dpy, code, int(down), 0)
            self.x11.XFlush(self.dpy)

    @staticmethod
    def key(name: str):
        subprocess.run(["xdotool", "key", "--clearmodifiers", name], check=False)

    @staticmethod
    def type_text(text: str):
        subprocess.run(["xdotool", "type", "--delay", "8", "--", text], check=False)


def ws_frames(rfile):
    """Yield text payloads from a client WebSocket until it closes."""
    while True:
        head = rfile.read(2)
        if len(head) < 2:
            return
        opcode, length = head[0] & 0x0F, head[1] & 0x7F
        if length == 126:
            length = struct.unpack(">H", rfile.read(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", rfile.read(8))[0]
        mask = rfile.read(4) if head[1] & 0x80 else b"\0\0\0\0"
        data = bytearray(rfile.read(length))
        for i in range(len(data)):
            data[i] ^= mask[i % 4]
        if opcode == 0x8:  # close
            return
        if opcode == 0x1:
            yield data.decode("utf-8", "replace")


class Handler(BaseHTTPRequestHandler):
    xinput = None
    pairing: Pairing
    apps: dict[str, dict] = {}
    icons: dict[str, Path | None] = {}

    def lan_only(self) -> bool:
        client = ipaddress.ip_address(self.client_address[0])
        if client.is_private or client.is_loopback:
            return True
        self.send_error(403)
        return False

    def paired(self) -> bool:
        """LAN client with a valid pairing cookie; answers 403/401 otherwise."""
        if not self.lan_only():
            return False
        if self.pairing.has_cookie(self.headers.get("Cookie")):
            return True
        self.send_error(401)
        return False

    def pair(self, pin: str, redirect: bool):
        result = self.pairing.check_pin(pin)
        print(f"{'+' if result == 'ok' else '!'} pairing ({result}): {self.client_address[0]}")
        if result != "ok":
            if redirect:  # a stale QR code: show the page, which asks for the PIN
                self.send_response(303)
                self.send_header("Location", "/")
                self.end_headers()
            else:
                self.reply(json.dumps({"ok": False, "reason": result}).encode(), "application/json")
            return
        self.send_response(303 if redirect else 200)
        self.send_header("Set-Cookie", f"{COOKIE}={self.pairing.token}; Max-Age=31536000; "
                                       "Path=/; HttpOnly; SameSite=Strict")
        if redirect:
            self.send_header("Location", "/")
            self.end_headers()
        else:
            body = b'{"ok": true}'
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def reply(self, body: bytes, ctype: str, cache: str = "no-store"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        url = urlparse(self.path)
        page = {"/": "index.html", "/index.html": "index.html",
                "/ps2": "gamepad.html", "/snes": "gamepad.html"}.get(url.path)
        if page:
            html = (HERE / page).read_bytes().replace(
                b"</body>", b'<script src="/pair.js"></script>\n</body>', 1)
            self.reply(html, "text/html; charset=utf-8")
        elif url.path == "/pair.js":
            self.reply((HERE / "pair.js").read_bytes(), "text/javascript; charset=utf-8")
        elif url.path == "/paired":
            if self.paired():
                self.reply(b"{}", "application/json")
        elif url.path == "/pair":  # what the QR code opens
            if self.lan_only():
                self.pair(parse_qs(url.query).get("pin", [""])[0], redirect=True)
        elif url.path == "/volume":
            if self.paired():
                self.reply(json.dumps(pc_volume()).encode(), "application/json")
        elif url.path == "/window":
            if self.paired():
                self.reply(json.dumps(window_info()).encode(), "application/json")
        elif url.path == "/power":
            if self.paired():
                self.reply(json.dumps(power_actions()).encode(), "application/json")
        elif url.path == "/apps":
            if not self.paired():
                return
            Handler.apps = list_apps()
            items = sorted(({"id": k, "name": v["name"], "cat": v["cat"]} for k, v in self.apps.items()),
                           key=lambda a: a["name"].lower())
            self.reply(json.dumps(items).encode(), "application/json")
        elif url.path == "/icon":
            if not self.paired():
                return
            app_id = parse_qs(url.query).get("id", [""])[0]
            app = self.apps.get(app_id)
            if app is None:
                self.send_error(404)
                return
            if app_id not in self.icons:
                Handler.icons[app_id] = find_icon(app["icon"])
            path = self.icons[app_id]
            if not path:
                self.send_error(404)
                return
            ctype = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
                     ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(path.suffix.lower(), "image/x-xpixmap")
            self.reply(path.read_bytes(), ctype, "max-age=86400")
        elif url.path == "/stream":
            if self.paired():
                self.stream()
        elif url.path == "/ws":
            if not self.xinput:
                self.send_error(403)
            elif self.paired():
                self.websocket()
        else:
            self.send_error(404)

    def do_POST(self):
        if urlparse(self.path).path != "/pair" or not self.lan_only():
            self.send_error(404)
            return
        length = min(int(self.headers.get("Content-Length") or 0), 64)
        self.pair(self.rfile.read(length).decode("utf-8", "replace"), redirect=False)

    # --- audio --------------------------------------------------------------
    def stream(self):
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Sample-Rate", str(RATE))
        self.send_header("X-Channels", str(CHANNELS))
        self.end_headers()

        proc = subprocess.Popen(
            [
                "parec", "--raw", "--format=s16le",
                f"--rate={RATE}", f"--channels={CHANNELS}",
                "--latency-msec=20", "--device=@DEFAULT_MONITOR@",
                "--client-name=sofadeck",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        print(f"+ áudio: {self.client_address[0]}")
        try:
            while chunk := proc.stdout.read(CHUNK):
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.kill()
            proc.wait()
            print(f"- áudio: {self.client_address[0]}")

    # --- control ------------------------------------------------------------
    def websocket(self):
        ws_key = self.headers.get("Sec-WebSocket-Key", "")
        accept = base64.b64encode(hashlib.sha1((ws_key + WS_GUID).encode()).digest()).decode()
        # Browsers require an HTTP/1.1 status line here; BaseHTTPRequestHandler
        # would answer with HTTP/1.0, so the handshake is written by hand.
        self.wfile.write(
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n".encode()
        )
        self.wfile.flush()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.held = set()  # gamepad keys currently pressed by this client
        self.is_pad = False  # set on the first gamepad key from this client
        print(f"+ controle: {self.client_address[0]}")
        subprocess.Popen(
            ["notify-send", "-a", "Controle do PC", "Celular conectado",
             f"{self.client_address[0]} está controlando o mouse"],
            stderr=subprocess.DEVNULL,
        )
        try:
            for msg in ws_frames(self.rfile):
                self.handle_command(msg)
        except (ConnectionResetError, BrokenPipeError, OSError):
            pass
        finally:
            for btn in (1, 2, 3):  # never leave a button stuck down
                self.xinput.button(btn, False)
            for key in self.held:
                self.xinput.key_event(key, False)
            if self.is_pad:
                self.xinput.pad_stop()
            print(f"- controle: {self.client_address[0]}")

    def handle_command(self, msg: str):
        cmd, _, arg = msg.partition(" ")
        x = self.xinput
        try:
            if cmd == "m":
                dx, dy = (int(v) for v in arg.split())
                x.move(dx, dy)
            elif cmd == "s":  # scroll: vertical steps, horizontal steps
                vy, vx = (int(v) for v in arg.split())
                if vy:
                    x.click(5 if vy > 0 else 4, min(abs(vy), 20))
                if vx:
                    x.click(7 if vx > 0 else 6, min(abs(vx), 20))
            elif cmd in ("c", "d", "u"):
                btn = int(arg)
                if btn in (1, 2, 3):
                    if cmd == "c":
                        x.click(btn)
                    else:
                        x.button(btn, cmd == "d")
            elif cmd == "k" and arg in ALLOWED_KEYS:
                x.key(arg)
            elif cmd in ("gd", "gu") and arg in GAMEPAD_KEYS:
                down = cmd == "gd"
                if not self.is_pad:
                    self.is_pad = True
                    x.pad_start()
                if down != (arg in self.held):
                    (self.held.add if down else self.held.discard)(arg)
                    x.key_event(arg, down)
            elif cmd == "close":
                close_window()
            elif cmd == "kill":
                close_window(force=True)
            elif cmd == "w":
                window_action(arg)
            elif cmd == "a" and arg in (self.apps or list_apps()):
                launch_app(arg)
            elif cmd == "vol" and arg.isdigit():
                set_pc_volume(int(arg))
            elif cmd == "power":
                power(arg)
            elif cmd == "t" and arg:
                x.type_text(arg[:500])
        except ValueError:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-p", "--port", type=int, default=8765)
    parser.add_argument("--new-pin", action="store_true",
                        help="make a new PIN; every paired phone has to pair again")
    args = parser.parse_args()
    Handler.pairing = Pairing(new_pin=args.new_pin)

    if not shutil.which("parec"):
        sys.exit("parec não encontrado (pacote libpulse).")

    try:
        Handler.xinput = X11Input()
    except Exception as e:  # audio still works without control
        print(f"aviso: controle do mouse desativado: {e}")

    threading.Thread(target=icon_index, daemon=True).start()  # warm the cache

    url = f"http://{lan_ip()}:{args.port}"
    print(f"\n  Abra no celular: {url}\n  PIN: {Handler.pairing.pin}\n")
    if shutil.which("qrencode"):  # the QR code pairs the phone in one step
        subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "2",
                        f"{url}/pair?pin={Handler.pairing.pin}"])

    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nencerrado")


if __name__ == "__main__":
    main()
