#!/usr/bin/env python3
"""Turn a phone into a speaker, touchpad, keyboard and gamepad for this PC,
over the local network.

Audio: captures the default sink's monitor with `parec` (PipeWire/PulseAudio)
and sends raw 16-bit PCM, or Opus when ffmpeg is installed, over a long-lived
HTTPS response. The phone's microphone comes back as a PulseAudio source.

Control: a WebSocket at /ws, open to paired clients on the local network only,
receives touchpad gestures and keys and injects them through XTest (X11) or
uinput (Wayland); each phone can also become a virtual Xbox 360 pad.
"""

import argparse
import atexit
import base64
import configparser
import contextlib
import ctypes
import ctypes.util
import email.parser
import email.policy
import fcntl
import hashlib
import hmac
import io
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

RATE = 48000
CHANNELS = 2
CHUNK = RATE * CHANNELS * 2 // 100  # 10 ms of s16le audio
VIEWS = (Path(__file__).parent / "views").resolve()
PAGES = {"/": "index.html", "/ps2": "gamepad.html", "/snes": "gamepad.html"}
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# Keys the page may send by name; anything else is rejected.
ALLOWED_KEYS = {
    "Return", "BackSpace", "Escape", "Tab", "space", "Delete",
    "Up", "Down", "Left", "Right", "Home", "End", "Prior", "Next",
    "F5", "F11", "super",
    "XF86AudioRaiseVolume", "XF86AudioLowerVolume", "XF86AudioMute",
    "alt+Tab", "alt+F4", "ctrl+w", "ctrl+t", "ctrl+l", "ctrl+c", "ctrl+v",
    "alt+Left", "alt+Right", "ctrl+shift+t", "ctrl+Tab", "ctrl+shift+Tab", "f", "m",
    "XF86AudioPlay", "XF86AudioNext", "XF86AudioPrev",
}

# Keys the gamepad pages may hold down (matching the emulator bindings).
GAMEPAD_KEYS = {"Return", "BackSpace", "Up", "Down", "Left", "Right"} | set("hjkluiopwasdnm8264")

# WebSocket commands that need the mouse/keyboard backend.
INPUT_COMMANDS = {"m", "s", "c", "d", "u", "k", "t", "gd", "gu"}

for _type, _ext in (("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg"),
                    ("application/manifest+json", ".webmanifest"), ("image/webp", ".webp")):
    mimetypes.add_type(_type, _ext)


def content_type(name: str) -> str:
    """Content type for a file name (static files, app icons, cover art)."""
    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype in ("application/json", "application/manifest+json"):
        ctype += "; charset=utf-8"
    return ctype


# ---------------------------------------------------------- subprocess ----
def run(*cmd: str, timeout: float = 2) -> subprocess.CompletedProcess | None:
    """Run cmd capturing its text output; None if it can't start or times out."""
    try:
        return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                              timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def out(*cmd: str, timeout: float = 2) -> str:
    r = run(*cmd, timeout=timeout)
    return r.stdout if r else ""


def ok(*cmd: str, timeout: float = 2) -> bool:
    r = run(*cmd, timeout=timeout)
    return bool(r) and r.returncode == 0


def spawn(*cmd: str):
    """Start cmd detached, without waiting for it."""
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def ini_section(path: Path, section: str) -> dict[str, str]:
    """One [section] of an INI-style file (.desktop, index.theme, settings.ini)."""
    cp = configparser.ConfigParser(interpolation=None, strict=False, delimiters=("=",),
                                   comment_prefixes=("#",))
    cp.optionxform = str
    try:
        cp.read_string(path.read_text(errors="replace"))
    except (OSError, configparser.Error):
        return {}
    return dict(cp[section]) if cp.has_section(section) else {}


# ------------------------------------------------------------- pairing ----
# A phone must pair once before it can hear the audio or control the PC:
# scanning the QR code (which carries the PIN) or typing the PIN sets a
# long-lived cookie. Changing the PIN (--new-pin) unpairs every phone.
CONF_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "sofadeck"
COOKIE = "sofadeck"
# A device is locked out after MAX_FAILS wrong PINs; everyone is, after
# GLOBAL_MAX_FAILS within LOCK_SECONDS (several devices guessing together).
MAX_FAILS, GLOBAL_MAX_FAILS, LOCK_SECONDS = 5, 20, 60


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
        self.fails: dict[str, int] = {}             # ip -> wrong PINs since its last lockout
        self.locked: dict[str, float] = {}          # ip -> locked until
        self.recent: deque[float] = deque()         # times of all recent failures
        self.locked_until = 0.0                     # everyone locked until
        self.lock = threading.Lock()

    def check_pin(self, pin: str, ip: str) -> str:
        """'ok', 'wrong' or 'locked'."""
        now = time.monotonic()
        with self.lock:
            if now < self.locked_until or now < self.locked.get(ip, 0):
                return "locked"
            if hmac.compare_digest(pin.strip().encode(), self.pin.encode()):
                self.fails.pop(ip, None)
                return "ok"
            self.fails[ip] = self.fails.get(ip, 0) + 1
            if self.fails[ip] >= MAX_FAILS:
                del self.fails[ip]
                self.locked[ip] = now + LOCK_SECONDS
            self.recent.append(now)
            while self.recent[0] < now - LOCK_SECONDS:
                self.recent.popleft()
            if len(self.recent) >= GLOBAL_MAX_FAILS:
                self.recent.clear()
                self.locked_until = now + LOCK_SECONDS
            return "wrong"

    def has_cookie(self, header: str | None) -> bool:
        for part in (header or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE and hmac.compare_digest(value.encode(), self.token.encode()):
                return True
        return False


# ----------------------------------------------------------------- tls ----
# Browsers only allow installing the page as an app, sharing to it, the
# microphone, the gyroscope, the clipboard and Opus decoding on HTTPS. A LAN
# address can't get a public certificate, so a self-signed one is made once.
# The same port answers both: HTTP by default (no browser warning), and
# HTTPS for whoever opts into those extras (or for everyone with --https).
def ensure_cert(ip: str) -> tuple[Path, Path] | None:
    cert, key, meta = CONF_DIR / "cert.pem", CONF_DIR / "key.pem", CONF_DIR / "cert.json"
    try:
        ips = json.loads(meta.read_text())["ips"] if meta.exists() else []
    except (ValueError, KeyError):
        ips = []
    if cert.exists() and key.exists() and ip in ips:
        return cert, key
    ips = sorted({*ips, ip, "127.0.0.1"})
    san = ",".join(["DNS:localhost", *(f"IP:{a}" for a in ips)])
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    if not ok("openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
              "-nodes", "-days", "3650", "-subj", "/CN=sofadeck", "-addext", f"subjectAltName={san}",
              "-keyout", str(key), "-out", str(cert), timeout=30):
        return None
    key.chmod(0o600)
    meta.write_text(json.dumps({"ips": ips}))
    return cert, key


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, app: "App"):
        self.app = app
        super().__init__(address, handler)

    def finish_request(self, request, client_address):
        # Runs in the request's own thread, so a slow client doesn't block others.
        if self.app.tls:
            request.settimeout(10)
            try:
                if request.recv(1, socket.MSG_PEEK) == b"\x16":  # TLS ClientHello
                    request = self.app.tls.wrap_socket(request, server_side=True)
            except OSError:
                return
            request.settimeout(None)
        self.RequestHandlerClass(request, client_address, self)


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
    return '"yes"' in out("busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
                          "org.freedesktop.login1.Manager", what)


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
    elif action in ("suspend", "reboot", "poweroff") or (action == "hibernate" and hibernate_resumes()):
        cmd = ["systemctl", action]
    else:
        return
    print(f"* power: {action}")
    if cmd:
        spawn(*cmd)


# ---------------------------------------------------------------- apps ----
def data_dirs() -> list[Path]:
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    rest = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [Path(d) for d in [home, *rest.split(":")] if d]


def name_keys() -> list[str]:
    """Localized Name keys for the current locale, e.g. Name[pt_BR], Name[pt]."""
    lang = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
    tag = re.split(r"[.@]", lang)[0]
    return [f"Name[{t}]" for t in dict.fromkeys([tag, tag.split("_")[0]]) if t and t not in ("C", "POSIX")]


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
    names = name_keys()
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
            e = ini_section(f, "Desktop Entry")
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
            name = next((e[k] for k in names if e.get(k)), None) or e.get("Name", app_id)
            apps[app_id] = {"name": name, "icon": e.get("Icon", ""),
                            "cat": app_category(e.get("Categories", ""))}
    return apps


def icon_theme() -> str:
    settings = ini_section(Path.home() / ".config/gtk-3.0/settings.ini", "Settings")
    return settings.get("gtk-icon-theme-name") or "hicolor"


def theme_chain(name: str) -> list[Path]:
    """Directories of a theme and the themes it inherits, then fallbacks."""
    roots = [Path.home() / ".icons"] + [d / "icons" for d in data_dirs()]
    dirs, todo, done = [], [name], set()
    while todo:
        t = todo.pop(0)
        if t in done:
            continue
        done.add(t)
        for r in roots:
            d = r / t
            if d.is_dir():
                dirs.append(d)
                inherits = ini_section(d / "index.theme", "Icon Theme").get("Inherits", "")
                todo += [x.strip() for x in inherits.split(",") if x.strip()]
        if not todo:
            todo += [x for x in ("Papirus", "Adwaita", "hicolor") if x not in done]
    return dirs


ICON_EXT = (".svg", ".png", ".jpg", ".jpeg", ".webp")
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
                    if ext.lower() in ICON_EXT:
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
    spawn(*cmd)


# ------------------------------------------------------------- windows ----
HIDE_META = Path("/tmp/Minimize_meta")      # where gh0stzk's HideNode remembers desktops
HIDE_THUMBS = Path("/tmp/Minimize_thumbs")


def bspc(*args: str) -> str:
    return out("bspc", *args).strip()


def close_window(force: bool = False):
    """Politely close the focused window, or kill its client when force is set."""
    if ok("bspc", "node", "-k" if force else "-c"):
        return
    if not force:
        ok("wmctrl", "-c", ":ACTIVE:")
    elif wid := active_window():
        ok("xkill", "-id", wid)


def window_action(action: str):
    """Window menu: max (toggle fullscreen), min (hide), restore <wid>, close, kill."""
    if action in ("close", "kill"):
        close_window(force=action == "kill")
    elif action == "max":
        bspc("node", "-t", "~fullscreen")
    elif action == "min":
        hide_node = Path.home() / ".config/bspwm/bin/HideNode"
        if hide_node.exists():   # keeps its thumbnail, so ctrl+alt+h can restore it too
            ok(str(hide_node), "--hide", timeout=10)
        elif wid := bspc("query", "-N", "-n", "focused"):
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
    if not HIDE_META.is_dir():
        return []
    hidden = set(bspc("query", "-N", "-n", ".hidden.window").split())
    return [f.stem for f in HIDE_META.glob("0x*.desktop") if f.stem in hidden]


def active_window() -> str | None:
    m = re.search(r"window id # (0x[0-9a-f]+)", out("xprop", "-root", "_NET_ACTIVE_WINDOW"))
    return m.group(1) if m and int(m.group(1), 16) else None


def describe(wid: str) -> dict:
    props = out("xprop", "-id", wid, "_NET_WM_NAME", "WM_NAME", "WM_CLASS")

    def prop(name):
        m = re.search(rf'^{name}\([^)]*\) = (.*)$', props, re.M)
        return re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)) if m else []
    title = (prop("_NET_WM_NAME") or prop("WM_NAME") or [""])[0]
    cls = prop("WM_CLASS")
    return {"title": title, "app": cls[-1] if cls else ""}


def focused_window() -> dict:
    return describe(wid) if (wid := active_window()) else {}


def window_info() -> dict:
    """Focused window, whether it is maximized, and the minimized ones, for the window menu."""
    return {**focused_window(), "full": bool(bspc("query", "-N", "-n", "focused.fullscreen")),
            "hidden": [{"id": w, **describe(w)} for w in minimized()]}


# -------------------------------------------------------------- volume ----
def pc_volume() -> dict:
    """Default output's volume (average of channels) and mute, via pactl."""
    vols = [int(v) for v in re.findall(r"(\d+)%", out("pactl", "get-sink-volume", "@DEFAULT_SINK@"))]
    if not vols:
        return {}
    return {"volume": round(sum(vols) / len(vols)),
            "muted": "yes" in out("pactl", "get-sink-mute", "@DEFAULT_SINK@")}


def set_pc_volume(percent: int):
    percent = max(0, min(100, percent))
    ok("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{percent}%")
    if percent:
        ok("pactl", "set-sink-mute", "@DEFAULT_SINK@", "0")


# -------------------------------------------------------------- uinput ----
# Virtual input devices through /dev/uinput (no dependencies: ioctl + struct).
# Used for real gamepads (one per phone, seen by games as an Xbox 360 pad) and
# for the mouse and keyboard on Wayland, where XTest doesn't exist.
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0, 1, 6, 8
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045566, 0x40045567
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
ABS_CNT = 64


def uinput_ok() -> bool:
    return os.access("/dev/uinput", os.W_OK)


class UInputDevice:
    def __init__(self, name: str, keys=(), rel=(), axes: dict | None = None,
                 vendor=0x1209, product=0x5d0c, version=1, bustype=0x06):
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        self.lock = threading.Lock()
        axes = axes or {}
        if keys:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
            for k in keys:
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, k)
        if rel:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_REL)
            for r in rel:
                fcntl.ioctl(self.fd, UI_SET_RELBIT, r)
        absmax, absmin, absfuzz, absflat = ([0] * ABS_CNT for _ in range(4))
        if axes:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
            for code, (lo, hi, fuzz, flat) in axes.items():
                fcntl.ioctl(self.fd, UI_SET_ABSBIT, code)
                absmin[code], absmax[code], absfuzz[code], absflat[code] = lo, hi, fuzz, flat
        # struct uinput_user_dev: name[80], input_id (4 x u16), ff_effects_max, 4 x abs[64]
        dev = struct.pack(f"80sHHHHi{ABS_CNT * 4}i", name.encode()[:79], bustype, vendor, product,
                          version, 0, *absmax, *absmin, *absfuzz, *absflat)
        os.write(self.fd, dev)
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        time.sleep(0.05)  # let udev and the compositor notice the device

    def emit(self, events, sync=True):
        now = time.time()
        sec, usec = int(now), int((now % 1) * 1e6)
        data = b"".join(struct.pack("llHHi", sec, usec, t, c, v) for t, c, v in events)
        if sync:
            data += struct.pack("llHHi", sec, usec, EV_SYN, 0, 0)
        with self.lock:
            try:
                os.write(self.fd, data)
            except OSError:
                pass

    def close(self):
        with self.lock:
            if self.fd is not None:
                try:
                    fcntl.ioctl(self.fd, UI_DEV_DESTROY)
                finally:
                    os.close(self.fd)
                    self.fd = None


# Xbox 360 pad as the kernel's xpad driver reports it, so SDL, Steam and
# emulators recognise it without any mapping. Note xpad's quirk: the left
# face button (X) is BTN_X (0x133) and the top one (Y) is BTN_Y (0x134).
PAD_BUTTONS = {
    "a": 0x130, "b": 0x131, "x": 0x133, "y": 0x134, "l1": 0x136, "r1": 0x137,
    "select": 0x13a, "start": 0x13b, "home": 0x13c, "l3": 0x13d, "r3": 0x13e,
}
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ, ABS_HAT0X, ABS_HAT0Y = 0, 1, 2, 3, 4, 5, 0x10, 0x11
PAD_STICKS = {"lx": ABS_X, "ly": ABS_Y, "rx": ABS_RX, "ry": ABS_RY}


class VirtualPad:
    """One Xbox 360 pad per phone. Sticks come in as -1000..1000."""
    slots: set[int] = set()
    slots_lock = threading.Lock()

    def __init__(self):
        with self.slots_lock:
            self.player = next(i for i in range(1, 99) if i not in self.slots)
            self.slots.add(self.player)
        stick, trig, hat = (-32768, 32767, 16, 128), (0, 255, 0, 0), (-1, 1, 0, 0)
        try:
            self.dev = UInputDevice(
                "Microsoft X-Box 360 pad", keys=PAD_BUTTONS.values(),
                axes={ABS_X: stick, ABS_Y: stick, ABS_RX: stick, ABS_RY: stick,
                      ABS_Z: trig, ABS_RZ: trig, ABS_HAT0X: hat, ABS_HAT0Y: hat},
                vendor=0x045e, product=0x028e, version=0x110, bustype=0x03)
        except OSError:
            self.release_slot()
            raise
        self.dpad = {"up": 0, "down": 0, "left": 0, "right": 0}

    def button(self, name: str, down: bool):
        if name in PAD_BUTTONS:
            self.dev.emit([(EV_KEY, PAD_BUTTONS[name], int(down))])
        elif name in ("l2", "r2"):
            self.dev.emit([(EV_ABS, ABS_Z if name == "l2" else ABS_RZ, 255 if down else 0)])
        elif name in self.dpad:
            self.dpad[name] = int(down)
            d = self.dpad
            self.dev.emit([(EV_ABS, ABS_HAT0X, d["right"] - d["left"]),
                           (EV_ABS, ABS_HAT0Y, d["down"] - d["up"])])

    def stick(self, axis: str, value: int):
        if axis in PAD_STICKS:
            v = max(-1000, min(1000, value))
            self.dev.emit([(EV_ABS, PAD_STICKS[axis], v * 32767 // 1000)])

    def release_slot(self):
        with self.slots_lock:
            self.slots.discard(self.player)

    def close(self):
        self.dev.close()
        self.release_slot()


# Linux key codes for every key name the pages may send.
EVDEV_KEYS = {
    "Escape": 1, "BackSpace": 14, "Tab": 15, "Return": 28, "space": 57, "Delete": 111,
    "Up": 103, "Down": 108, "Left": 105, "Right": 106, "Home": 102, "End": 107,
    "Prior": 104, "Next": 109, "F5": 63, "F11": 87, "super": 125,
    "XF86AudioMute": 113, "XF86AudioLowerVolume": 114, "XF86AudioRaiseVolume": 115,
    "XF86AudioNext": 163, "XF86AudioPlay": 164, "XF86AudioPrev": 165,
    "ctrl": 29, "shift": 42, "alt": 56,
    "minus": 12, "equal": 13, "bracketleft": 26, "bracketright": 27, "semicolon": 39,
    "apostrophe": 40, "grave": 41, "backslash": 43, "comma": 51, "period": 52, "slash": 53,
}
EVDEV_KEYS.update(zip("qwertyuiop", range(16, 26)))
EVDEV_KEYS.update(zip("asdfghjkl", range(30, 39)))
EVDEV_KEYS.update(zip("zxcvbnm", range(44, 51)))
EVDEV_KEYS.update(zip("1234567890", range(2, 12)))
# US layout, for typing text where no typing tool exists.
US_SHIFTED = dict(zip('!@#$%^&*()_+{}:"~|<>?', "1234567890-=[];'`\\,./"))
US_CHARS = {"-": "minus", "=": "equal", "[": "bracketleft", "]": "bracketright", ";": "semicolon",
            "'": "apostrophe", "`": "grave", "\\": "backslash", ",": "comma", ".": "period",
            "/": "slash", " ": "space", "\n": "Return"}


class InputBackend:
    """Mouse and keyboard injection. Subclasses provide move, button, key_event and type_text."""

    def move(self, dx: int, dy: int): ...
    def button(self, btn: int, down: bool): ...
    def key_event(self, name: str, down: bool): ...
    def type_text(self, text: str): ...

    def pad_start(self):
        pass

    def pad_stop(self):
        pass

    def close(self):
        pass

    def click(self, btn: int, times: int = 1):
        for _ in range(times):
            self.button(btn, True)
            self.button(btn, False)

    def key(self, combo: str):
        names = combo.split("+")
        for n in names:
            self.key_event(n, True)
        for n in reversed(names):
            self.key_event(n, False)


class UInputDesktop(InputBackend):
    """Mouse and keyboard through uinput (Wayland, or X11 without XTest)."""
    BTN = {1: 0x110, 2: 0x112, 3: 0x111}  # left, middle, right

    def __init__(self):
        self.dev = UInputDevice("sofadeck mouse and keyboard", keys=[*self.BTN.values(), *EVDEV_KEYS.values()],
                                rel=[REL_X, REL_Y, REL_WHEEL, REL_HWHEEL])

    def move(self, dx: int, dy: int):
        self.dev.emit([(EV_REL, REL_X, dx), (EV_REL, REL_Y, dy)])

    def button(self, btn: int, down: bool):
        if btn in self.BTN:
            self.dev.emit([(EV_KEY, self.BTN[btn], int(down))])
        elif down and btn in (4, 5, 6, 7):   # wheel "buttons", as in X11
            rel = REL_WHEEL if btn in (4, 5) else REL_HWHEEL
            self.dev.emit([(EV_REL, rel, 1 if btn in (4, 7) else -1)])

    def key_event(self, name: str, down: bool):
        if name in EVDEV_KEYS:
            self.dev.emit([(EV_KEY, EVDEV_KEYS[name], int(down))])

    def type_text(self, text: str):
        if run("wtype", "--", text, timeout=30):
            return
        for ch in text:
            low = US_SHIFTED.get(ch, ch.lower() if ch.isupper() else ch)
            name = US_CHARS.get(low, low)
            if name not in EVDEV_KEYS:
                continue
            self.key(f"shift+{name}" if ch in US_SHIFTED or ch.isupper() else name)
            time.sleep(0.004)


KB_KEY, KB_AUTO_REPEAT_MODE = 1 << 6, 1 << 7


class XKeyboardControl(ctypes.Structure):
    _fields_ = [(f, ctypes.c_int) for f in (
        "key_click_percent", "bell_percent", "bell_pitch", "bell_duration",
        "led", "led_mode", "key", "auto_repeat_mode")]


class X11Input(InputBackend):
    """Mouse injection through libXtst; keys and text through xdotool."""

    def __init__(self):
        self.lock = threading.Lock()       # Xlib calls on the shared display
        self.pad_lock = threading.Lock()   # the gamepad counter
        self.pads = 0                      # connected clients that are using the gamepad
        x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
        xtst = ctypes.CDLL(ctypes.util.find_library("Xtst"))
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XStringToKeysym.restype = ctypes.c_ulong
        x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XChangeKeyboardControl.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XKeyboardControl)]
        xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        xtst.XTestFakeRelativeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.x11, self.xtst = x11, xtst
        self.dpy = x11.XOpenDisplay(None)
        if not self.dpy:
            raise RuntimeError("não consegui abrir o display X11 (DISPLAY não definido?)")
        self._set_autorepeat(True)  # in case a previous run died with a gamepad connected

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
                    self.x11.XChangeKeyboardControl(self.dpy, KB_KEY | KB_AUTO_REPEAT_MODE, ctypes.byref(ctl))
            self.x11.XFlush(self.dpy)

    def pad_start(self):
        with self.pad_lock:
            self.pads += 1
            if self.pads == 1:
                self._set_autorepeat(False)

    def pad_stop(self):
        with self.pad_lock:
            self.pads -= 1
            if self.pads == 0:
                self._set_autorepeat(True)

    def close(self):
        self._set_autorepeat(True)

    def move(self, dx: int, dy: int):
        with self.lock:
            self.xtst.XTestFakeRelativeMotionEvent(self.dpy, dx, dy, 0)
            self.x11.XFlush(self.dpy)

    def button(self, btn: int, down: bool):
        with self.lock:
            self.xtst.XTestFakeButtonEvent(self.dpy, btn, int(down), 0)
            self.x11.XFlush(self.dpy)

    def key_event(self, name: str, down: bool):
        with self.lock:
            if code := self._keycode(name):
                self.xtst.XTestFakeKeyEvent(self.dpy, code, int(down), 0)
                self.x11.XFlush(self.dpy)

    def key(self, combo: str):
        ok("xdotool", "key", "--clearmodifiers", combo)

    def type_text(self, text: str):
        ok("xdotool", "type", "--delay", "8", "--", text, timeout=30)


SESSION_VARS = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP")


def import_session_env():
    """A service started before the graphical session has no DISPLAY; take it
    (and friends) from the systemd user manager once the session exported it."""
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return
    for line in out("systemctl", "--user", "show-environment").splitlines():
        k, _, v = line.partition("=")
        if k in SESSION_VARS and v and not v.startswith("$'"):
            os.environ.setdefault(k, v)


def pick_input(choice: str, quiet: bool = False) -> InputBackend | None:
    """XTest on X11; uinput on Wayland (or when asked, or when X11 fails)."""
    import_session_env()
    display, wayland_display = os.environ.get("DISPLAY"), os.environ.get("WAYLAND_DISPLAY")
    if choice == "auto" and not (display or wayland_display):
        if not quiet:
            print("aviso: sem display ainda; o controle do mouse liga quando a sessão gráfica abrir")
        return None
    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or (wayland_display and not display)
    order = {"x11": ["x11"], "uinput": ["uinput"]}.get(choice, ["uinput", "x11"] if wayland else ["x11", "uinput"])
    errors = []
    for kind in order:
        try:
            return X11Input() if kind == "x11" else UInputDesktop()
        except Exception as e:
            errors.append(f"{kind}: {e}")
    if not quiet:
        print("aviso: controle do mouse desativado (" + "; ".join(errors) + ")")
        if not uinput_ok():
            print("  no Wayland, instale contrib/60-sofadeck-uinput.rules (veja o README)")
    return None


# ----------------------------------------------------------- clipboard ----
def clipboard_get() -> str:
    for cmd in (["wl-paste", "-n"], ["xclip", "-o", "-selection", "clipboard"], ["xsel", "-bo"]):
        r = run(*cmd)
        if r and r.returncode == 0:
            return r.stdout[:100_000]
    return ""


def clipboard_set(text: str) -> bool:
    cmds = [["xclip", "-i", "-selection", "clipboard"], ["xsel", "-bi"]]
    if os.environ.get("WAYLAND_DISPLAY"):
        cmds.insert(0, ["wl-copy"])
    for cmd in cmds:
        try:  # these fork to keep owning the selection: no pipes they could hold open
            subprocess.run(cmd, input=text.encode(), stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=2, check=False)
        except OSError:
            continue
        except subprocess.TimeoutExpired:
            pass
        return True
    return False


def notify(title: str, body: str = ""):
    spawn("notify-send", "-a", "sofadeck", "-i", str(VIEWS / "icons/icon-192.png"), title, body)


# --------------------------------------------------------------- share ----
URL_RE = re.compile(r"https?://[^\s<>\"']+")
MAX_UPLOAD = 128 * 1024 * 1024


def download_dir() -> Path:
    d = out("xdg-user-dir", "DOWNLOAD").strip()
    return (Path(d) if d and d != str(Path.home()) else Path.home() / "Downloads") / "sofadeck"


def save_upload(filename: str, data: bytes) -> Path:
    name = re.sub(r"[^\w.\- ()\[\]]+", "_", Path(filename or "arquivo").name).strip(". ") or "arquivo"
    folder = download_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target, stem, ext, n = folder / name, Path(name).stem, Path(name).suffix, 1
    while target.exists():
        n += 1
        target = folder / f"{stem} ({n}){ext}"
    target.write_bytes(data)
    return target


def handle_share(fields: dict[str, str], saved: list[Path]) -> dict:
    """What the phone shared or sent: links open on the PC, text goes to its
    clipboard, files (already saved to Downloads/sofadeck) are announced."""
    if saved:
        notify(f"{len(saved)} arquivo(s) do celular", "\n".join(str(p) for p in saved))
    names = [p.name for p in saved]
    text = " ".join(v for k in ("title", "text", "url") if (v := fields.get(k, "").strip()))
    url = fields.get("url", "").strip()
    if not url.startswith(("http://", "https://")):
        m = URL_RE.search(text)
        url = m.group(0) if m else ""
    if url:
        spawn("xdg-open", url)
        notify("Link do celular", url)
        return {"opened": url, "saved": names}
    if fields.get("text", "").strip():
        clipboard_set(fields["text"])
        notify("Texto do celular copiado", fields["text"][:200])
        return {"copied": True, "saved": names}
    return {"saved": names}


# --------------------------------------------------------------- media ----
MEDIA_FMT = "\t".join(["{{playerInstance}}", "{{status}}", "{{playerName}}", "{{title}}", "{{artist}}",
                       "{{mpris:length}}", "{{position}}", "{{mpris:artUrl}}", "{{xesam:url}}"])
PLAYER_ID = re.compile(r"[\w.-]+")
_last_player = ""


def media_players() -> list[dict]:
    """Every MPRIS player with something loaded (Spotify, VLC, mpv, browser
    tabs...), in one playerctl call."""
    players = []
    for line in out("playerctl", "-a", "metadata", "--format", MEDIA_FMT).splitlines():
        parts = line.split("\t")
        if len(parts) != 9 or parts[1] not in ("Playing", "Paused") or not PLAYER_ID.fullmatch(parts[0]):
            continue
        pid, status, player, title, artist, length, pos, art, url = parts
        if art.startswith("file://"):
            art = "/art"
        elif not art.startswith("https://"):
            art = ""
        us = lambda v: int(v) / 1e6 if v.isdigit() else 0
        file = media_file(url)
        players.append({"id": pid, "status": status.lower(), "player": player, "title": title,
                        "artist": artist, "length": us(length), "position": us(pos), "art": art,
                        "file": file[1] if file else "", **media_source(player, title)})
    return players


def pick_player(players: list[dict], wanted: str = "") -> dict | None:
    """The player the phone asked for; else the first one playing, else the
    last one picked (paused, it is still the one on the phone), else the first
    one. Plain `playerctl` takes the first listed even while another plays."""
    global _last_player
    ids = {p["id"]: p for p in players}
    pick = (ids.get(wanted) or next((p for p in players if p["status"] == "playing"), None)
            or ids.get(_last_player) or next(iter(players), None))
    if pick and not wanted:
        _last_player = pick["id"]
    return pick


def media_state() -> dict:
    """For /state: every player, and the one shown when the phone chose none."""
    players = media_players()
    current = pick_player(players)
    return {"media": current or {}, "players": players}


def player_id(wanted: str) -> str:
    """A player id from the phone, checked against the players running now."""
    pick = pick_player(media_players(), wanted)
    return pick["id"] if pick else ""


def playerctl(player: str, *args: str) -> list[str]:
    return ["playerctl", *(["-p", player] if player else []), *args]


# Sites whose name the browser puts in the window title ("Video - YouTube - Chromium").
MEDIA_SITES = (("YouTube", "youtube"), ("Netflix", "netflix"), ("SoundCloud", "soundcloud"),
               ("Deezer", "deezer"), ("Spotify", "spotify"), ("Twitch", "twitch"))
PLAYER_NAMES = {"vlc": "VLC", "chromium": "Chromium", "chrome": "Chrome", "firefox": "Firefox",
                "brave": "Brave", "spotify": "Spotify", "mpv": "mpv"}
MEDIA_FALLBACK_ICONS = ("multimedia-video-player", "applications-multimedia", "audio-x-generic")
_media_sites: dict[tuple[str, str], dict] = {}


def media_source(player: str, title: str) -> dict:
    """The name and icon of what is playing: the site (YouTube...) when a browser
    window shows the track's title next to the site's name, else the player's
    own icon (vlc, spotify, firefox...). The window title only names the site
    while its tab is the visible one, so a site, once seen, is kept for the
    rest of the track."""
    key = (player, title)
    if key in _media_sites:
        return _media_sites[key]
    if title and shutil.which("wmctrl"):
        for line in out("wmctrl", "-l").splitlines():
            if title in line:
                site = next((s for s in MEDIA_SITES if f" - {s[0]}" in line and find_icon(s[1])), None)
                if site:
                    if len(_media_sites) > 50:
                        _media_sites.clear()
                    _media_sites[key] = {"source": site[0], "icon": site[1]}
                    return _media_sites[key]
    base = player.split(".")[0].lower()
    icon = next((n for n in (base, *MEDIA_FALLBACK_ICONS) if find_icon(n)), "")
    return {"icon": icon, "source": PLAYER_NAMES.get(base, player.split(".")[0])}


def media_file(url: str) -> tuple[Path, str] | None:
    """The local file the player is playing (VLC, mpv...) and its type, when
    it is audio or video the phone could play."""
    url = urlparse(url)
    if url.scheme != "file":
        return None
    path = Path(unquote(url.path))
    ctype = mimetypes.guess_type(path.name)[0] or ""
    if path.suffix.lower() == ".mkv":
        ctype = "video/x-matroska"
    if not ctype.startswith(("video/", "audio/")) or not path.is_file():
        return None
    return path, ctype


IMAGE_MAGIC = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"),
               (b"GIF8", ".gif"), (b"RIFF", ".webp"))


def media_art(player: str) -> tuple[bytes, str] | None:
    """The current track's local cover and its content type. Only the file the
    player points at right now is served, and only if it really is an image:
    browsers (YouTube in Chrome, Firefox) hand over a temporary file with no
    extension, so the type comes from the file's first bytes."""
    url = urlparse(out(*playerctl(player, "metadata", "mpris:artUrl")).strip())
    if url.scheme != "file":
        return None
    path = Path(unquote(url.path))
    try:
        if not path.is_file() or path.stat().st_size > 10 * 1024 * 1024:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    for magic, ext in IMAGE_MAGIC:
        if data.startswith(magic) and (magic != b"RIFF" or data[8:12] == b"WEBP"):
            return data, content_type("cover" + ext)
    if path.suffix.lower() == ".svg" and b"<svg" in data[:4096]:
        return data, content_type("cover.svg")
    return None


# A single YouTube video in Chrome has no next/previous track for MPRIS, so
# the arrows press YouTube's own keys instead (in the focused browser).
VIDEO_KEYS = {"next": ("CanGoNext", "shift+n"), "previous": ("CanGoPrevious", "alt+Left")}


def media_can(player: str, prop: str) -> bool:
    if not player:
        return True
    res = out("busctl", "--user", "get-property", f"org.mpris.MediaPlayer2.{player}",
              "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", prop).strip()
    return res != "b false"


def media_command(arg: str, xinput: InputBackend | None):
    """`[@player] cmd [value]`: the player is the one the phone shows."""
    wanted = ""
    if arg.startswith("@"):
        wanted, _, arg = arg[1:].partition(" ")
    player = player_id(wanted)
    cmd, _, val = arg.partition(" ")
    if cmd in VIDEO_KEYS:
        prop, keys = VIDEO_KEYS[cmd]
        if not media_can(player, prop) and xinput:
            xinput.key(keys)
        else:
            ok(*playerctl(player, cmd))
    elif cmd in ("play-pause", "play", "pause"):
        ok(*playerctl(player, cmd))
    elif cmd == "seek" and re.fullmatch(r"\d+(\.\d+)?", val):
        ok(*playerctl(player, "position", val))


# -------------------------------------------------------------- buttons ----
def custom_buttons() -> list[dict]:
    """The user's own buttons, from ~/.config/sofadeck/buttons.json:
    [{"label": "Salvar", "keys": "ctrl+s"}, {"label": "Print", "run": ["flameshot", "gui"]}]"""
    try:
        items = json.loads((CONF_DIR / "buttons.json").read_text())
    except (OSError, ValueError):
        return []
    return [b for b in items if isinstance(b, dict) and b.get("label") and (b.get("keys") or b.get("run"))]


def run_custom(index: int, xinput: InputBackend | None):
    buttons = custom_buttons()
    if not 0 <= index < len(buttons):
        return
    b = buttons[index]
    if b.get("keys") and xinput:
        xinput.key(str(b["keys"]))
    elif isinstance(b.get("run"), list) and b["run"]:
        spawn(*(str(a) for a in b["run"]))


# ----------------------------------------------------------------- mic ----
class Busy(RuntimeError):
    """Another phone is already using the microphone."""


MIC_LOCK = threading.Lock()
MIC_SOURCE = "sofadeck_mic"


@contextlib.contextmanager
def exclusive(lock: threading.Lock):
    if not lock.acquire(blocking=False):
        raise Busy()
    try:
        yield
    finally:
        lock.release()


@contextlib.contextmanager
def phone_mic():
    """A PulseAudio/PipeWire source fed by the phone's microphone (s16le,
    48 kHz, mono). It is the default source while the phone sends audio.
    Yields a function that writes audio to it."""
    with contextlib.ExitStack() as undo:
        undo.enter_context(exclusive(MIC_LOCK))
        fifo = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / f"sofadeck-mic-{os.getpid()}"
        fifo.unlink(missing_ok=True)
        os.mkfifo(fifo, 0o600)
        undo.callback(fifo.unlink, missing_ok=True)
        prev = out("pactl", "get-default-source").strip()
        module = out("pactl", "load-module", "module-pipe-source", f"source_name={MIC_SOURCE}",
                     f"file={fifo}", "format=s16le", "rate=48000", "channels=1",
                     'source_properties=device.description="Microfone do celular"').strip()
        if not module.isdigit():
            raise RuntimeError("module-pipe-source failed")
        undo.callback(ok, "pactl", "unload-module", module)
        fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        undo.callback(os.close, fd)
        ok("pactl", "set-default-source", MIC_SOURCE)

        @undo.callback
        def restore_default():
            if prev and prev != MIC_SOURCE and out("pactl", "get-default-source").strip() == MIC_SOURCE:
                ok("pactl", "set-default-source", prev)

        def write(data: bytes):
            try:
                os.write(fd, data)
            except BlockingIOError:
                pass  # nobody is recording: drop it instead of piling up delay
        yield write


# ---------------------------------------------------------------- opus ----
def opus_ok() -> bool:
    return "libopus" in out("ffmpeg", "-hide_banner", "-encoders", timeout=5)


def ogg_packets(f):
    """Yield the packets of an Ogg stream read from file f."""
    partial = b""
    while True:
        head = f.read(27)
        if len(head) < 27 or head[:4] != b"OggS":
            return
        lacing = f.read(head[26])
        body = f.read(sum(lacing))
        pos = 0
        for n in lacing:
            partial += body[pos:pos + n]
            pos += n
            if n < 255:
                yield partial
                partial = b""


def lan_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


# ----------------------------------------------------------- websocket ----
WS_MAX_FRAME = 16 * 1024 * 1024


def ws_frames(rfile, binary=False):
    """Yield payloads from a client WebSocket until it closes: text frames as
    str, and binary frames as bytes when binary is set."""
    while True:
        head = rfile.read(2)
        if len(head) < 2:
            return
        opcode, length = head[0] & 0x0F, head[1] & 0x7F
        if length >= 126:
            size = 2 if length == 126 else 8
            ext = rfile.read(size)
            if len(ext) < size:
                return
            length = int.from_bytes(ext, "big")
        if length > WS_MAX_FRAME:
            return
        mask = rfile.read(4) if head[1] & 0x80 else b"\0\0\0\0"
        data = rfile.read(length)
        if len(mask) < 4 or len(data) < length:
            return
        if mask != b"\0\0\0\0" and data:
            # One big-integer XOR instead of a Python loop: uploads and audio
            # come in big frames.
            n = len(data)
            key = int.from_bytes((mask * (n // 4 + 1))[:n], "big")
            data = (int.from_bytes(data, "big") ^ key).to_bytes(n, "big")
        if opcode == 0x8:  # close
            return
        if opcode == 0x1:
            yield data.decode("utf-8", "replace")
        elif opcode == 0x2 and binary:
            yield bytes(data)


def ws_frame(payload: bytes, opcode=0x1) -> bytes:
    n = len(payload)
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack(">H", n)
    else:
        head += bytes([127]) + struct.pack(">Q", n)
    return head + payload


# ---------------------------------------------------------------- http ----
INPUT_RETRY = 5  # seconds between attempts to find an input backend


class App:
    """State shared by every connection."""

    def __init__(self, args):
        self.pairing = Pairing(new_pin=args.new_pin)
        self.input_choice = args.input
        self.opus = opus_ok()
        self.apps: dict[str, dict] = {}
        self.tls: ssl.SSLContext | None = None
        self.force_https = False
        self._input: InputBackend | None = None
        self._input_lock = threading.Lock()
        self._input_retry: float | None = None   # when to try again; None before the first try

    def input(self) -> InputBackend | None:
        """The mouse/keyboard backend, picked on first use. Retried every few
        seconds while none works (e.g. the service started before the display)."""
        with self._input_lock:
            first = self._input_retry is None
            if self._input is None and (first or time.monotonic() >= self._input_retry):
                self._input = pick_input(self.input_choice, quiet=not first)
                self._input_retry = time.monotonic() + INPUT_RETRY
                if self._input and not first:
                    print(f"* entrada: {type(self._input).__name__}")
            return self._input

    def close(self):
        if self._input:
            self._input.close()


class Session:
    """State of one /ws connection."""

    def __init__(self):
        self.vpad: VirtualPad | None = None   # this phone's virtual Xbox pad, once it asks for one
        self.held: set[str] = set()           # gamepad keys currently pressed
        self.is_pad = False                   # set on the first gamepad key


class Handler(BaseHTTPRequestHandler):
    server: Server

    @property
    def app(self) -> App:
        return self.server.app

    def log_message(self, fmt, *args):
        pass

    # --- checks -------------------------------------------------------------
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
        if self.app.pairing.has_cookie(self.headers.get("Cookie")):
            return True
        self.send_error(401)
        return False

    def same_origin(self) -> bool:
        """WebSockets ignore SameSite cookies, so check the page's origin."""
        origin = urlparse(self.headers.get("Origin") or "")
        if origin.netloc and origin.netloc == self.headers.get("Host"):
            return True
        self.send_error(403)
        return False

    def to_https(self) -> bool:
        """With --https, send plain-HTTP visitors to the HTTPS address."""
        if not self.app.force_https or isinstance(self.connection, ssl.SSLSocket):
            return False
        host = self.headers.get("Host") or f"{lan_ip()}:{self.server.server_port}"
        self.send_response(301)
        self.send_header("Location", f"https://{host}{self.path}")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    # --- replies ------------------------------------------------------------
    def reply(self, body: bytes, ctype: str, cache: str = "no-store", headers=(), code: int = 200):
        self.send_response(code)
        for name, value in (("Content-Type", ctype), ("Content-Length", str(len(body))),
                            ("Cache-Control", cache), *headers):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def send_range(self, path: Path, ctype: str):
        """A file in pieces (HTTP Range), so the phone's player can seek."""
        try:
            f = path.open("rb")
        except OSError:
            return self.send_error(404)
        with f:
            size = os.fstat(f.fileno()).st_size
            start, end = 0, size - 1
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:  # the last N bytes
                    start = max(0, size - int(m.group(2)))
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            for name, value in (("Content-Type", ctype), ("Content-Length", str(end - start + 1)),
                                ("Accept-Ranges", "bytes"), ("Cache-Control", "no-store"),
                                ("X-Content-Type-Options", "nosniff")):
                self.send_header(name, value)
            self.end_headers()
            f.seek(start)
            left = end - start + 1
            with contextlib.suppress(OSError):  # the phone moved on to another piece
                while left > 0 and (chunk := f.read(min(256 * 1024, left))):
                    self.wfile.write(chunk)
                    left -= len(chunk)

    def reply_json(self, obj, code: int = 200, headers=()):
        self.reply(json.dumps(obj).encode(), "application/json", headers=headers, code=code)

    def reply_image(self, data: bytes, ctype: str, cache: str = "no-store"):
        # Cover art and icons are files the PC hands over: never let them run as a page.
        headers = [("X-Content-Type-Options", "nosniff")]
        if ctype.startswith("image/svg"):
            headers.append(("Content-Security-Policy", "sandbox"))
        self.reply(data, ctype, cache, headers)

    def pair(self, pin: str, redirect: bool):
        ip = self.client_address[0]
        result = self.app.pairing.check_pin(pin, ip)
        print(f"{'+' if result == 'ok' else '!'} pairing ({result}): {ip}")
        # Not "Secure": the same pairing has to work on http:// and https://.
        cookie = [("Set-Cookie", f"{COOKIE}={self.app.pairing.token}; Max-Age=31536000; "
                                 "Path=/; HttpOnly; SameSite=Strict")] if result == "ok" else []
        if redirect:  # the QR code; a stale one shows the page, which asks for the PIN
            self.reply(b"", "text/plain", headers=[*cookie, ("Location", "/")], code=303)
        else:
            self.reply_json({"ok": True} if result == "ok" else {"ok": False, "reason": result},
                            headers=cookie)

    # --- routes -------------------------------------------------------------
    def caps(self) -> dict:
        return {"https": bool(self.app.tls), "uinput": uinput_ok(), "opus": self.app.opus,
                "mic": bool(shutil.which("pactl"))}

    def apps_list(self) -> list[dict]:
        self.app.apps = list_apps()
        return sorted(({"id": k, "name": v["name"], "cat": v["cat"]} for k, v in self.app.apps.items()),
                      key=lambda a: a["name"].lower())

    # path -> function(handler) giving the JSON reply; all of them need pairing
    JSON_ROUTES = {
        "/caps": lambda h: h.caps(),
        "/state": lambda h: {**pc_volume(), **media_state()},
        "/window": lambda h: window_info(),
        "/power": lambda h: power_actions(),
        "/apps": lambda h: h.apps_list(),
        "/clipboard": lambda h: {"text": clipboard_get()},
        "/buttons": lambda h: [{"label": str(b["label"])[:40]} for b in custom_buttons()],
        "/paired": lambda h: {},
    }

    def do_GET(self):
        if self.to_https():
            return
        url = urlparse(self.path)
        path, query = url.path, parse_qs(url.query)
        if route := self.JSON_ROUTES.get(path):
            if self.paired():
                self.reply_json(route(self))
        elif path == "/pair":  # what the QR code opens
            if self.lan_only():
                self.pair(query.get("pin", [""])[0], redirect=True)
        elif path == "/art":
            if self.paired():
                if art := media_art(player_id(query.get("p", [""])[0])):
                    self.reply_image(*art)
                else:
                    self.send_error(404)
        elif path == "/media-file":
            if self.paired():
                url = out(*playerctl(player_id(query.get("p", [""])[0]), "metadata", "xesam:url")).strip()
                if file := media_file(url):
                    self.send_range(*file)
                else:
                    self.send_error(404)
        elif path == "/media-icon":
            if self.paired():
                name = query.get("n", [""])[0]
                icon = find_icon(name) if re.fullmatch(r"[\w.+-]+", name) else None
                if icon:
                    self.reply_image(icon.read_bytes(), content_type(icon.name), "max-age=86400")
                else:
                    self.send_error(404)
        elif path == "/icon":
            if self.paired():
                app = self.app.apps.get(query.get("id", [""])[0])
                icon = find_icon(app["icon"]) if app else None
                if icon:
                    self.reply_image(icon.read_bytes(), content_type(icon.name), "max-age=86400")
                else:
                    self.send_error(404)
        elif path == "/stream":
            if self.paired():
                self.stream(opus=query.get("codec") == ["opus"] and self.app.opus)
        elif path == "/ws":
            if self.paired() and self.same_origin():
                self.websocket()
        elif path == "/mic":
            if self.paired() and self.same_origin():
                self.binary_ws("microfone", phone_mic, lambda data: True)
        elif file := static_file(path):
            # The app icons rarely change; the UI sprite (icons/ui.svg) changes with the code.
            cache = "max-age=86400" if path.startswith("/icons/") and file.suffix == ".png" else "no-cache"
            self.reply(file.read_bytes(), content_type(file.name), cache)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.to_https():
            return
        path = urlparse(self.path).path
        if path == "/pair":
            if self.lan_only():
                length = min(self.content_length(), 64)
                self.pair(self.rfile.read(length).decode("utf-8", "replace"), redirect=False)
        elif path == "/upload":
            if self.paired() and self.same_origin():
                self.upload()
        else:
            self.send_error(404)

    def content_length(self) -> int:
        try:
            return max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            return 0

    def upload(self):
        """Files, links and text from the share sheet or the send button."""
        length = self.content_length()
        ctype = self.headers.get("Content-Type", "")
        if length > MAX_UPLOAD:
            self.send_error(413)
            return
        if not length or not ctype.startswith("multipart/form-data"):
            self.send_error(400)
            return
        folder = download_dir()
        folder.mkdir(parents=True, exist_ok=True)
        # Spooled to disk next to where files end up, instead of held in memory.
        with tempfile.TemporaryFile(dir=folder) as spool:
            spool.write(b"Content-Type: " + ctype.encode("utf-8", "replace") + b"\r\n\r\n")
            left = length
            while left:
                chunk = self.rfile.read(min(left, 1 << 16))
                if not chunk:
                    self.send_error(400)
                    return
                spool.write(chunk)
                left -= len(chunk)
            spool.seek(0)
            # What BytesParser.parse does, minus its newline translation, which corrupts binary files.
            text = io.TextIOWrapper(spool, encoding="ascii", errors="surrogateescape", newline="")
            msg = email.parser.Parser(policy=email.policy.HTTP).parse(text)
            text.detach()
        fields, saved = {}, []
        for part in msg.iter_parts() if msg.is_multipart() else []:
            name = part.get_param("name", header="content-disposition") or ""
            if part.get_filename() is not None:
                if data := part.get_payload(decode=True):
                    saved.append(save_upload(part.get_filename(), data))
            elif name in ("title", "text", "url"):
                fields[name] = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")[:10_000]
        print(f"* recebido do celular: {len(saved)} arquivo(s), campos {sorted(fields)}")
        self.reply_json(handle_share(fields, saved))

    # --- audio --------------------------------------------------------------
    def stream(self, opus=False):
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Sample-Rate", str(RATE))
        self.send_header("X-Channels", str(CHANNELS))
        self.send_header("X-Codec", "opus" if opus else "pcm")
        self.end_headers()

        proc = subprocess.Popen(
            ["parec", "--raw", "--format=s16le", f"--rate={RATE}", f"--channels={CHANNELS}",
             "--latency-msec=20", "--device=@DEFAULT_MONITOR@", "--client-name=sofadeck"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        enc = None
        if opus:  # 10 ms Opus packets, each sent as a 2-byte length + packet
            enc = subprocess.Popen(
                ["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(RATE), "-ac", str(CHANNELS),
                 "-i", "pipe:0", "-c:a", "libopus", "-b:a", "128k", "-application", "lowdelay",
                 "-frame_duration", "10", "-flush_packets", "1", "-page_duration", "10000",
                 "-f", "ogg", "pipe:1"],
                stdin=proc.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            proc.stdout.close()
        print(f"+ áudio ({'opus' if opus else 'pcm'}): {self.client_address[0]}")
        try:
            if enc:
                for i, packet in enumerate(ogg_packets(enc.stdout)):
                    if i >= 2:  # skip OpusHead and OpusTags
                        self.wfile.write(struct.pack(">H", len(packet)) + packet)
            else:
                while chunk := proc.stdout.read(CHUNK):
                    self.wfile.write(chunk)
        except OSError:
            pass
        finally:
            for pr in (enc, proc):
                if pr:
                    pr.kill()
                    pr.wait()
            print(f"- áudio: {self.client_address[0]}")

    # --- websockets ---------------------------------------------------------
    def ws_handshake(self):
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

    def ws_send(self, text: str):
        try:
            self.wfile.write(ws_frame(text.encode()))
            self.wfile.flush()
        except OSError:
            pass

    def binary_ws(self, label: str, open_sink, accept):
        """Binary WebSocket feeding the sink open_sink() yields (mic audio). Messages accept() rejects are dropped. Answers "ok",
        "busy" or "error" first."""
        self.ws_handshake()
        ip = self.client_address[0]
        try:
            with open_sink() as write:
                print(f"+ {label}: {ip}")
                self.ws_send("ok")
                try:
                    for data in ws_frames(self.rfile, binary=True):
                        if isinstance(data, bytes) and accept(data):
                            write(data)
                except (OSError, ValueError):  # ValueError: ffmpeg's stdin already closed
                    pass
                print(f"- {label}: {ip}")
        except Busy:
            print(f"! {label}: busy ({ip})")
            self.ws_send("busy")
        except (OSError, RuntimeError) as e:
            print(f"! {label}: {e}")
            self.ws_send("error")

    def websocket(self):
        self.ws_handshake()
        s = Session()
        ip = self.client_address[0]
        print(f"+ controle: {ip}")
        notify("Celular conectado", f"{ip} está controlando o mouse")
        try:
            for msg in ws_frames(self.rfile):
                self.handle_command(s, msg)
        except OSError:
            pass
        finally:
            if x := self.app.input():
                for btn in (1, 2, 3):  # never leave a button stuck down
                    x.button(btn, False)
                for key in s.held:
                    x.key_event(key, False)
                if s.is_pad:
                    x.pad_stop()
            if s.vpad:
                s.vpad.close()
            print(f"- controle: {ip}")

    def handle_command(self, s: Session, msg: str):
        cmd, _, arg = msg.partition(" ")
        x = self.app.input() if cmd in INPUT_COMMANDS or cmd in ("btn", "media") else None
        if cmd in INPUT_COMMANDS and not x:
            return  # no way to inject input (yet)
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
                if not s.is_pad:
                    s.is_pad = True
                    x.pad_start()
                if down != (arg in s.held):
                    (s.held.add if down else s.held.discard)(arg)
                    x.key_event(arg, down)
            elif cmd == "t" and arg:
                x.type_text(arg[:500])
            elif cmd in ("close", "kill"):  # old form of "w close" / "w kill"
                window_action(cmd)
            elif cmd == "w":
                window_action(arg)
            elif cmd == "a" and arg in (self.app.apps or list_apps()):
                launch_app(arg)
            elif cmd == "vol" and arg.isdigit():
                set_pc_volume(int(arg))
            elif cmd == "pad":  # "pad on" / "pad off": a virtual Xbox pad for this phone
                if arg == "on" and not s.vpad:
                    try:
                        s.vpad = VirtualPad()
                        self.ws_send(f"player {s.vpad.player}")
                        print(f"+ controle virtual {s.vpad.player}: {self.client_address[0]}")
                    except OSError as e:
                        print(f"! controle virtual: {e}")
                        self.ws_send("pad-error")
                elif arg == "off" and s.vpad:
                    s.vpad.close()
                    s.vpad = None
            elif cmd == "pb" and s.vpad:  # pad button: "pb a 1"
                name, _, v = arg.partition(" ")
                s.vpad.button(name, v == "1")
            elif cmd == "pa" and s.vpad:  # pad stick: "pa lx -730"
                axis, _, v = arg.partition(" ")
                s.vpad.stick(axis, int(v))
            elif cmd == "clip":
                clipboard_set(arg[:100_000])
            elif cmd == "media":
                media_command(arg, x)
            elif cmd == "btn" and arg.isdigit():
                run_custom(int(arg), x)
            elif cmd == "power":
                power(arg)
        except ValueError:
            pass


def static_file(url_path: str) -> Path | None:
    """The file under views/ a GET path names, if it is a regular, non-hidden one."""
    rel = PAGES.get(url_path) or unquote(url_path).lstrip("/")
    if not rel or any(part.startswith(".") for part in Path(rel).parts):
        return None
    try:
        path = (VIEWS / rel).resolve()
        return path if path.is_relative_to(VIEWS) and path.is_file() else None
    except (OSError, ValueError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-p", "--port", type=int, default=8765)
    parser.add_argument("--new-pin", action="store_true",
                        help="make a new PIN; every paired phone has to pair again")
    parser.add_argument("--input", choices=["auto", "x11", "uinput"], default="auto",
                        help="how to move the mouse and press keys (default: X11 XTest, uinput on Wayland)")
    parser.add_argument("--https", action="store_true",
                        help="make HTTPS the default: the QR code opens https:// (the phone warns about the "
                             "certificate once) and plain HTTP is redirected")
    parser.add_argument("--no-tls", action="store_true",
                        help="plain HTTP only, no HTTPS at all")
    args = parser.parse_args()

    if not shutil.which("parec"):
        sys.exit("parec não encontrado (pacote libpulse).")

    app = App(args)
    atexit.register(app.close)  # gives X key auto-repeat back
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    xinput = app.input()
    threading.Thread(target=icon_index, daemon=True).start()  # warm the cache

    ip = lan_ip()
    server = Server(("0.0.0.0", args.port), Handler, app)
    if not args.no_tls:
        if pair := ensure_cert(ip):
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(*map(str, pair))
            app.tls = ctx
            app.force_https = args.https
        else:
            print("aviso: sem openssl, servindo só HTTP")
    url = f"{'https' if app.force_https else 'http'}://{ip}:{args.port}"
    print(f"\n  Abra no celular: {url}\n  PIN: {app.pairing.pin}")
    print(f"  Entrada: {type(xinput).__name__ if xinput else 'nenhuma'}"
          f" · controle virtual: {'sim' if uinput_ok() else 'não'} · Opus: {'sim' if app.opus else 'não'}\n")
    try:  # the QR code pairs the phone in one step
        subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "2", f"{url}/pair?pin={app.pairing.pin}"],
                       timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nencerrado")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
