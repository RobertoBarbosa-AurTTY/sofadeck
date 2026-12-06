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
import base64
import ctypes
import ctypes.util
import email.parser
import email.policy
import fcntl
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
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
    "alt+Left", "alt+Right", "ctrl+shift+t", "ctrl+Tab", "ctrl+shift+Tab", "f", "m",
    "XF86AudioPlay", "XF86AudioNext", "XF86AudioPrev",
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
    if not shutil.which("openssl"):
        return None
    ips = sorted({*ips, ip, "127.0.0.1"})
    san = ",".join(["DNS:localhost", *(f"IP:{a}" for a in ips)])
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                        "-nodes", "-days", "3650", "-subj", "/CN=sofadeck", "-addext", f"subjectAltName={san}",
                        "-keyout", str(key), "-out", str(cert)],
                       capture_output=True, check=False)
    if r.returncode:
        return None
    key.chmod(0o600)
    meta.write_text(json.dumps({"ips": ips}))
    return cert, key


class Server(ThreadingHTTPServer):
    daemon_threads = True
    tls: ssl.SSLContext | None = None
    force_https = False

    def finish_request(self, request, client_address):
        # Runs in the request's own thread, so a slow client doesn't block others.
        if self.tls:
            request.settimeout(10)
            try:
                first = request.recv(1, socket.MSG_PEEK)
                if first == b"\x16":  # TLS ClientHello
                    request = self.tls.wrap_socket(request, server_side=True)
            except (OSError, ssl.SSLError):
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


class UInputDesktop:
    """Mouse and keyboard through uinput (Wayland, or X11 without XTest)."""
    BTN = {1: 0x110, 2: 0x112, 3: 0x111}  # left, middle, right

    def __init__(self):
        self.dev = UInputDevice("sofadeck mouse and keyboard", keys=[*self.BTN.values(), *EVDEV_KEYS.values()],
                                rel=[REL_X, REL_Y, REL_WHEEL, REL_HWHEEL])
        self.pads = 0

    def pad_start(self):
        pass

    def pad_stop(self):
        pass

    def move(self, dx: int, dy: int):
        self.dev.emit([(EV_REL, REL_X, dx), (EV_REL, REL_Y, dy)])

    def button(self, btn: int, down: bool):
        if btn in self.BTN:
            self.dev.emit([(EV_KEY, self.BTN[btn], int(down))])
        elif down and btn in (4, 5, 6, 7):   # wheel "buttons", as in X11
            rel = REL_WHEEL if btn in (4, 5) else REL_HWHEEL
            self.dev.emit([(EV_REL, rel, 1 if btn in (4, 7) else -1)])

    def click(self, btn: int, times: int = 1):
        for _ in range(times):
            self.button(btn, True)
            self.button(btn, False)

    def key_event(self, name: str, down: bool):
        if name in EVDEV_KEYS:
            self.dev.emit([(EV_KEY, EVDEV_KEYS[name], int(down))])

    def key(self, combo: str):
        names = combo.split("+")
        for n in names:
            self.key_event(n, True)
        for n in reversed(names):
            self.key_event(n, False)

    def type_text(self, text: str):
        if shutil.which("wtype"):
            subprocess.run(["wtype", "--", text], check=False)
            return
        for ch in text:
            low = US_SHIFTED.get(ch, ch.lower() if ch.isupper() else ch)
            name = US_CHARS.get(low, low)
            if name not in EVDEV_KEYS:
                continue
            self.key(f"shift+{name}" if ch in US_SHIFTED or ch.isupper() else name)
            time.sleep(0.004)


# ----------------------------------------------------------- clipboard ----
def clipboard_get() -> str:
    for cmd in (["wl-paste", "-n"], ["xclip", "-o", "-selection", "clipboard"], ["xsel", "-bo"]):
        if shutil.which(cmd[0]):
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=2, check=False)
            except subprocess.TimeoutExpired:
                continue
            if r.returncode == 0:
                return r.stdout.decode("utf-8", "replace")[:100_000]
    return ""


def clipboard_set(text: str) -> bool:
    wayland = os.environ.get("WAYLAND_DISPLAY")
    for cmd in ((["wl-copy"] if wayland else []), ["xclip", "-i", "-selection", "clipboard"], ["xsel", "-bi"]):
        if cmd and shutil.which(cmd[0]):
            try:  # these fork to keep owning the selection, so don't wait for them
                subprocess.run(cmd, input=text.encode(), stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=2, check=False)
                return True
            except subprocess.TimeoutExpired:
                return True
    return False


APP_ICON = Path(__file__).resolve().parent / "icons" / "icon-192.png"


def notify(title: str, body: str = ""):
    if shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "-a", "sofadeck", "-i", str(APP_ICON), title, body],
                         stderr=subprocess.DEVNULL)


# --------------------------------------------------------------- share ----
URL_RE = re.compile(r"https?://[^\s<>\"']+")


def download_dir() -> Path:
    d = None
    if shutil.which("xdg-user-dir"):
        out = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, check=False).stdout.strip()
        d = Path(out) if out and out != str(Path.home()) else None
    return (d or Path.home() / "Downloads") / "sofadeck"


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


def open_url(url: str):
    if url.startswith(("http://", "https://")) and shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


def handle_share(fields: dict[str, str], files: list[tuple[str, bytes]]) -> dict:
    """What the phone shared or sent: links open on the PC, text goes to its
    clipboard, files are saved to Downloads/sofadeck."""
    saved = [save_upload(name, data) for name, data in files if data]
    if saved:
        notify(f"{len(saved)} arquivo(s) do celular", "\n".join(str(p) for p in saved))
    text = " ".join(v for k in ("title", "text", "url") if (v := fields.get(k, "").strip()))
    url = fields.get("url", "").strip()
    if not url.startswith(("http://", "https://")):
        m = URL_RE.search(text)
        url = m.group(0) if m else ""
    if url:
        open_url(url)
        notify("Link do celular", url)
        return {"opened": url, "saved": [p.name for p in saved]}
    if fields.get("text", "").strip():
        clipboard_set(fields["text"])
        notify("Texto do celular copiado", fields["text"][:200])
        return {"copied": True, "saved": [p.name for p in saved]}
    return {"saved": [p.name for p in saved]}


# --------------------------------------------------------------- media ----
MEDIA_FMT = "\t".join(["{{status}}", "{{playerName}}", "{{title}}", "{{artist}}",
                       "{{mpris:length}}", "{{position}}", "{{mpris:artUrl}}"])


def media_info() -> dict:
    """What the active MPRIS player (Spotify, mpv, a browser tab...) is playing."""
    if not shutil.which("playerctl"):
        return {}
    try:
        r = subprocess.run(["playerctl", "metadata", "--format", MEDIA_FMT],
                           capture_output=True, text=True, timeout=2, check=False)
    except subprocess.TimeoutExpired:
        return {}
    parts = r.stdout.rstrip("\n").split("\t")
    if r.returncode or len(parts) != 7 or parts[0] not in ("Playing", "Paused"):
        return {}
    status, player, title, artist, length, pos, art = parts
    us = lambda v: int(v) / 1e6 if v.isdigit() else 0
    return {"status": status.lower(), "player": player, "title": title, "artist": artist,
            "length": us(length), "position": us(pos),
            "art": "/art" if art.startswith("file://") else art if art.startswith("https://") else ""}


IMAGE_MAGIC = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"),
               (b"GIF8", "image/gif"), (b"RIFF", "image/webp"))


def media_art() -> tuple[bytes, str] | None:
    """The current track's local cover and its content type. Only the file the
    player points at right now is served, and only if it really is an image:
    browsers (YouTube in Chrome, Firefox) hand over a temporary file with no
    extension, so the type comes from the file's first bytes."""
    if not shutil.which("playerctl"):
        return None
    r = subprocess.run(["playerctl", "metadata", "mpris:artUrl"], capture_output=True, text=True, check=False)
    url = r.stdout.strip()
    if not url.startswith("file://"):
        return None
    from urllib.parse import unquote
    path = Path(unquote(url[7:]))
    try:
        if not path.is_file() or path.stat().st_size > 10 * 1024 * 1024:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    for magic, ctype in IMAGE_MAGIC:
        if data.startswith(magic) and (magic != b"RIFF" or data[8:12] == b"WEBP"):
            return data, ctype
    if path.suffix.lower() == ".svg" and b"<svg" in data[:4096]:
        return data, "image/svg+xml"
    return None


def media_command(arg: str):
    if not shutil.which("playerctl"):
        return
    cmd, _, val = arg.partition(" ")
    if cmd in ("play-pause", "next", "previous"):
        subprocess.run(["playerctl", cmd], check=False)
    elif cmd == "seek" and re.fullmatch(r"\d+(\.\d+)?", val):
        subprocess.run(["playerctl", "position", val], check=False)


# -------------------------------------------------------------- buttons ----
def custom_buttons() -> list[dict]:
    """The user's own buttons, from ~/.config/sofadeck/buttons.json:
    [{"label": "Salvar", "keys": "ctrl+s"}, {"label": "Print", "run": ["flameshot", "gui"]}]"""
    try:
        items = json.loads((CONF_DIR / "buttons.json").read_text())
    except (OSError, ValueError):
        return []
    return [b for b in items if isinstance(b, dict) and b.get("label") and (b.get("keys") or b.get("run"))]


def run_custom(index: int, xinput):
    buttons = custom_buttons()
    if not 0 <= index < len(buttons):
        return
    b = buttons[index]
    if b.get("keys") and xinput:
        xinput.key(str(b["keys"]))
    elif isinstance(b.get("run"), list) and b["run"]:
        subprocess.Popen([str(a) for a in b["run"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


# ----------------------------------------------------------------- mic ----
class PhoneMic:
    """A PulseAudio/PipeWire source fed by the phone's microphone (s16le,
    48 kHz, mono). It becomes the default source while the phone sends audio."""
    lock = threading.Lock()
    NAME = "sofadeck_mic"

    def __init__(self):
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("busy")
        try:
            rt = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp")
            self.fifo = rt / f"sofadeck-mic-{os.getpid()}"
            self.fifo.unlink(missing_ok=True)
            os.mkfifo(self.fifo, 0o600)
            self.prev = subprocess.run(["pactl", "get-default-source"], capture_output=True,
                                       text=True, check=False).stdout.strip()
            r = subprocess.run(["pactl", "load-module", "module-pipe-source", f"source_name={self.NAME}",
                                f"file={self.fifo}", "format=s16le", "rate=48000", "channels=1",
                                'source_properties=device.description="Microfone do celular"'],
                               capture_output=True, text=True, check=False)
            self.module = r.stdout.strip()
            if r.returncode or not self.module.isdigit():
                raise RuntimeError(r.stderr.strip() or "module-pipe-source failed")
            self.fd = os.open(self.fifo, os.O_WRONLY | os.O_NONBLOCK)
            subprocess.run(["pactl", "set-default-source", self.NAME], check=False)
        except Exception:
            self.cleanup()
            raise

    def write(self, data: bytes):
        try:
            os.write(self.fd, data)
        except BlockingIOError:
            pass  # nobody is recording: drop it instead of piling up delay

    def cleanup(self):
        if getattr(self, "fd", None) is not None:
            os.close(self.fd)
            self.fd = None
        if getattr(self, "module", "").isdigit():
            now = subprocess.run(["pactl", "get-default-source"], capture_output=True, text=True,
                                 check=False).stdout.strip()
            if now == self.NAME and self.prev and self.prev != self.NAME:
                subprocess.run(["pactl", "set-default-source", self.prev], check=False)
            subprocess.run(["pactl", "unload-module", self.module], check=False)
            self.module = ""
        if getattr(self, "fifo", None):
            self.fifo.unlink(missing_ok=True)
        if self.lock.locked():
            self.lock.release()


# -------------------------------------------------------------- camera ----
CAM_LABEL = "sofadeck"


def cam_device() -> str | None:
    """The v4l2loopback device named "sofadeck" (see install.sh), if loaded."""
    for d in sorted(Path("/sys/class/video4linux").glob("video*")):
        try:
            if (d / "name").read_text().strip() == CAM_LABEL:
                return f"/dev/{d.name}"
        except OSError:
            continue
    return None


class PhoneCam:
    """Feeds JPEG frames from the phone's camera into the virtual webcam.
    ffmpeg decodes them and writes 1280x720 YUV to the v4l2loopback device;
    portrait frames get side bars instead of being stretched."""
    lock = threading.Lock()
    W, H = 1280, 720

    def __init__(self):
        # Flipping between front and back camera reconnects while the old
        # stream is still closing, so wait a moment before saying "busy".
        if not self.lock.acquire(timeout=4):
            raise RuntimeError("busy")
        self.proc = None
        try:
            dev = cam_device()
            if not dev or not shutil.which("ffmpeg"):
                raise RuntimeError("no virtual camera (v4l2loopback) or no ffmpeg")
            vf = (f"scale={self.W}:{self.H}:force_original_aspect_ratio=decrease,"
                  f"pad={self.W}:{self.H}:(ow-iw)/2:(oh-ih)/2,format=yuv420p")
            self.proc = subprocess.Popen(
                ["ffmpeg", "-loglevel", "error", "-fflags", "nobuffer", "-probesize", "32",
                 "-analyzeduration", "0", "-use_wallclock_as_timestamps", "1",
                 "-f", "image2pipe", "-c:v", "mjpeg", "-i", "pipe:0",
                 "-vf", vf, "-fps_mode", "passthrough", "-f", "v4l2", dev],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        except Exception:
            self.cleanup()
            raise

    def write(self, jpeg: bytes):
        self.proc.stdin.write(jpeg)
        self.proc.stdin.flush()

    def cleanup(self):
        if self.proc:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        if self.lock.locked():
            self.lock.release()


# ---------------------------------------------------------------- opus ----
def opus_ok() -> bool:
    if not shutil.which("ffmpeg"):
        return False
    r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, check=False)
    return "libopus" in r.stdout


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


WS_MAX_FRAME = 16 * 1024 * 1024


def ws_frames(rfile, binary=False):
    """Yield payloads from a client WebSocket until it closes: text frames as
    str, and binary frames as bytes when binary is set."""
    while True:
        head = rfile.read(2)
        if len(head) < 2:
            return
        opcode, length = head[0] & 0x0F, head[1] & 0x7F
        if length == 126:
            length = struct.unpack(">H", rfile.read(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", rfile.read(8))[0]
        if length > WS_MAX_FRAME:
            return
        mask = rfile.read(4) if head[1] & 0x80 else b"\0\0\0\0"
        data = rfile.read(length)
        if mask != b"\0\0\0\0" and data:
            # One big-integer XOR instead of a Python loop: camera frames are
            # ~100 KB each, 25 times a second.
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
        # Not "Secure": the same pairing has to work on http:// and https://.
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

    def is_tls(self) -> bool:
        return isinstance(self.connection, ssl.SSLSocket)

    def to_https(self) -> bool:
        """With --https, send plain-HTTP visitors to the HTTPS address."""
        if not self.server.force_https or self.is_tls():
            return False
        host = self.headers.get("Host") or f"{lan_ip()}:{self.server.server_port}"
        self.send_response(301)
        self.send_header("Location", f"https://{host}{self.path}")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def same_origin(self) -> bool:
        """WebSockets ignore SameSite cookies, so check the page's origin."""
        origin = urlparse(self.headers.get("Origin") or "")
        if origin.netloc and origin.netloc == self.headers.get("Host"):
            return True
        self.send_error(403)
        return False

    STATIC = {  # path -> (file, content type, cache)
        "/pair.js": ("pair.js", "text/javascript; charset=utf-8", "no-cache"),
        "/i18n.js": ("i18n.js", "text/javascript; charset=utf-8", "no-cache"),
        "/sw.js": ("sw.js", "text/javascript; charset=utf-8", "no-cache"),
        "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json", "no-cache"),
        "/icons/icon-192.png": ("icons/icon-192.png", "image/png", "max-age=86400"),
        "/icons/icon-512.png": ("icons/icon-512.png", "image/png", "max-age=86400"),
        "/icons/maskable-512.png": ("icons/maskable-512.png", "image/png", "max-age=86400"),
        "/icons/icon.svg": ("icons/icon.svg", "image/svg+xml", "max-age=86400"),
    }

    def do_GET(self):
        if self.to_https():
            return
        url = urlparse(self.path)
        page = {"/": "index.html", "/index.html": "index.html",
                "/ps2": "gamepad.html", "/snes": "gamepad.html"}.get(url.path)
        if page:
            html = (HERE / page).read_bytes().replace(
                b"</body>", b'<script src="/pair.js"></script>\n</body>', 1)
            self.reply(html, "text/html; charset=utf-8")
        elif url.path in self.STATIC:
            name, ctype, cache = self.STATIC[url.path]
            self.reply((HERE / name).read_bytes(), ctype, cache)
        elif url.path == "/caps":
            if self.paired():
                self.reply(json.dumps(self.caps()).encode(), "application/json")
        elif url.path == "/state":  # polled by the main page
            if self.paired():
                win = describe(w) if (w := active_window()) else {}
                state = {**pc_volume(), "window": win, "media": media_info()}
                self.reply(json.dumps(state).encode(), "application/json")
        elif url.path == "/art":
            if self.paired():
                art = media_art()
                if not art:
                    self.send_error(404)
                    return
                self.reply(*art)
        elif url.path == "/clipboard":
            if self.paired():
                self.reply(json.dumps({"text": clipboard_get()}).encode(), "application/json")
        elif url.path == "/buttons":
            if self.paired():
                items = [{"label": str(b["label"])[:40]} for b in custom_buttons()]
                self.reply(json.dumps(items).encode(), "application/json")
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
                self.stream(opus=parse_qs(url.query).get("codec") == ["opus"] and self.opus)
        elif url.path == "/ws":
            if not self.xinput:
                self.send_error(403)
            elif self.paired() and self.same_origin():
                self.websocket()
        elif url.path == "/mic":
            if self.paired() and self.same_origin():
                self.mic()
        elif url.path == "/cam":
            if self.paired() and self.same_origin():
                self.cam()
        else:
            self.send_error(404)

    opus = False

    def caps(self) -> dict:
        return {"tls": self.is_tls(), "https": bool(self.server.tls), "uinput": uinput_ok(), "opus": self.opus,
                "media": bool(shutil.which("playerctl")), "mic": bool(shutil.which("pactl")),
                "cam": bool(cam_device() and shutil.which("ffmpeg")),
                "clipboard": any(shutil.which(c) for c in ("xclip", "xsel", "wl-copy")),
                "window": bool(shutil.which("xprop")), "bspwm": bool(shutil.which("bspc"))}

    MAX_UPLOAD = 512 * 1024 * 1024

    def do_POST(self):
        if self.to_https():
            return
        path = urlparse(self.path).path
        if path == "/pair" and self.lan_only():
            length = min(int(self.headers.get("Content-Length") or 0), 64)
            self.pair(self.rfile.read(length).decode("utf-8", "replace"), redirect=False)
        elif path == "/upload":
            if self.paired() and self.same_origin():
                self.upload()
        else:
            self.send_error(404)

    def upload(self):
        """Files, links and text from the share sheet or the send button."""
        length = int(self.headers.get("Content-Length") or 0)
        ctype = self.headers.get("Content-Type", "")
        if not 0 < length <= self.MAX_UPLOAD or not ctype.startswith("multipart/form-data"):
            self.send_error(413 if length > self.MAX_UPLOAD else 400)
            return
        body = self.rfile.read(length)
        msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
            b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body)
        fields, files = {}, []
        for part in msg.iter_parts() if msg.is_multipart() else []:
            name = part.get_param("name", header="content-disposition") or ""
            data = part.get_payload(decode=True) or b""
            if part.get_filename() is not None:
                files.append((part.get_filename(), data))
            elif name in ("title", "text", "url"):
                fields[name] = data.decode("utf-8", "replace")[:10_000]
        print(f"* recebido do celular: {len(files)} arquivo(s), campos {sorted(fields)}")
        self.reply(json.dumps(handle_share(fields, files)).encode(), "application/json")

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
            [
                "parec", "--raw", "--format=s16le",
                f"--rate={RATE}", f"--channels={CHANNELS}",
                "--latency-msec=20", "--device=@DEFAULT_MONITOR@",
                "--client-name=sofadeck",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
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
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError, OSError):
            pass
        finally:
            for pr in (enc, proc):
                if pr:
                    pr.kill()
                    pr.wait()
            print(f"- áudio: {self.client_address[0]}")

    # --- control ------------------------------------------------------------
    def ws_send(self, text: str):
        try:
            self.wfile.write(ws_frame(text.encode()))
            self.wfile.flush()
        except OSError:
            pass

    def mic(self):
        """Binary WebSocket with the phone's microphone (s16le, 48 kHz, mono)."""
        self.ws_handshake()
        try:
            mic = PhoneMic()
        except Exception as e:
            print(f"! microfone: {e}")
            self.ws_send("busy" if str(e) == "busy" else "error")
            return
        print(f"+ microfone: {self.client_address[0]}")
        self.ws_send("ok")
        try:
            for data in ws_frames(self.rfile, binary=True):
                if isinstance(data, bytes):
                    mic.write(data)
        except OSError:
            pass
        finally:
            mic.cleanup()
            print(f"- microfone: {self.client_address[0]}")

    def cam(self):
        """Binary WebSocket with the phone's camera, one JPEG per message."""
        self.ws_handshake()
        try:
            cam = PhoneCam()
        except Exception as e:
            print(f"! camera: {e}")
            self.ws_send("busy" if str(e) == "busy" else "error")
            return
        print(f"+ camera: {self.client_address[0]}")
        notify("Câmera do celular ligada", "Escolha a câmera \"sofadeck\" no app de vídeo")
        self.ws_send("ok")
        try:
            for data in ws_frames(self.rfile, binary=True):
                if isinstance(data, bytes) and data[:2] == b"\xff\xd8":
                    cam.write(data)
        except (OSError, ValueError):
            pass
        finally:
            cam.cleanup()
            print(f"- camera: {self.client_address[0]}")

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

    def websocket(self):
        self.ws_handshake()
        self.vpad = None  # this phone's virtual Xbox pad, once it asks for one
        self.held = set()  # gamepad keys currently pressed by this client
        self.is_pad = False  # set on the first gamepad key from this client
        print(f"+ controle: {self.client_address[0]}")
        notify("Celular conectado", f"{self.client_address[0]} está controlando o mouse")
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
            if self.vpad:
                self.vpad.close()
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
            elif cmd == "pad":  # "pad on" / "pad off": a virtual Xbox pad for this phone
                if arg == "on" and not self.vpad:
                    try:
                        self.vpad = VirtualPad()
                        self.ws_send(f"player {self.vpad.player}")
                        print(f"+ controle virtual {self.vpad.player}: {self.client_address[0]}")
                    except OSError as e:
                        print(f"! controle virtual: {e}")
                        self.ws_send("pad-error")
                elif arg == "off" and self.vpad:
                    self.vpad.close()
                    self.vpad = None
            elif cmd == "pb" and self.vpad:  # pad button: "pb a 1"
                name, _, v = arg.partition(" ")
                self.vpad.button(name, v == "1")
            elif cmd == "pa" and self.vpad:  # pad stick: "pa lx -730"
                axis, _, v = arg.partition(" ")
                self.vpad.stick(axis, int(v))
            elif cmd == "clip":
                clipboard_set(arg[:100_000])
            elif cmd == "media":
                media_command(arg)
            elif cmd == "btn" and arg.isdigit():
                run_custom(int(arg), x)
            elif cmd == "power":
                power(arg)
            elif cmd == "t" and arg:
                x.type_text(arg[:500])
        except ValueError:
            pass


def pick_input(choice: str):
    """XTest on X11; uinput on Wayland (or when asked, or when X11 fails)."""
    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or (
        os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"))
    order = {"x11": ["x11"], "uinput": ["uinput"]}.get(choice, ["uinput", "x11"] if wayland else ["x11", "uinput"])
    errors = []
    for kind in order:
        try:
            return X11Input() if kind == "x11" else UInputDesktop()
        except Exception as e:
            errors.append(f"{kind}: {e}")
    print("aviso: controle do mouse desativado (" + "; ".join(errors) + ")")
    if not uinput_ok():
        print("  no Wayland, instale contrib/60-sofadeck-uinput.rules (veja o README)")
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
    Handler.pairing = Pairing(new_pin=args.new_pin)

    if not shutil.which("parec"):
        sys.exit("parec não encontrado (pacote libpulse).")

    Handler.xinput = pick_input(args.input)
    Handler.opus = opus_ok()
    threading.Thread(target=icon_index, daemon=True).start()  # warm the cache

    ip = lan_ip()
    server = Server(("0.0.0.0", args.port), Handler)
    if not args.no_tls:
        if pair := ensure_cert(ip):
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(*map(str, pair))
            server.tls = ctx
            server.force_https = args.https
        else:
            print("aviso: sem openssl, servindo só HTTP")
    url = f"{'https' if server.force_https else 'http'}://{ip}:{args.port}"
    print(f"\n  Abra no celular: {url}\n  PIN: {Handler.pairing.pin}")
    print(f"  Entrada: {type(Handler.xinput).__name__ if Handler.xinput else 'nenhuma'}"
          f" · controle virtual: {'sim' if uinput_ok() else 'não'} · Opus: {'sim' if Handler.opus else 'não'}\n")
    if shutil.which("qrencode"):  # the QR code pairs the phone in one step
        subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "2",
                        f"{url}/pair?pin={Handler.pairing.pin}"])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nencerrado")


if __name__ == "__main__":
    main()
