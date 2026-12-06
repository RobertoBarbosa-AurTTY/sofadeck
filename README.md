<div align="center">

# sofadeck

**Control your Linux PC from the couch: your phone becomes its speaker, touchpad, keyboard and gamepad.**

No app to install on the phone, no account, no cloud: scan a QR code on your local network and it works in the browser.

![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)
![Python 3.10+, no dependencies](https://img.shields.io/badge/python-3.10%2B%20%C2%B7%20stdlib%20only-3776AB?logo=python&logoColor=white)
![Linux X11 and Wayland](https://img.shields.io/badge/Linux-X11%20%C2%B7%20Wayland-FCC624?logo=linux&logoColor=black)

<img src="docs/main.png" alt="Main screen: audio, touchpad and buttons" height="520">
<img src="docs/window-menu.png" alt="Window menu: minimize, maximize, close, force close and minimized windows" height="520">
<img src="docs/power-menu.png" alt="Power menu: lock, suspend, hibernate, restart, power off" height="520">
<img src="docs/gamepad-ps2.png" alt="PS2-style gamepad" height="260">

</div>

## What it does

| | |
|---|---|
| 🔊 **Speaker** | Streams whatever the PC is playing to the phone (PipeWire or PulseAudio). Uses **Opus** when `ffmpeg` is installed (about 15× less Wi-Fi than raw audio), raw PCM otherwise. |
| 🖱️ **Touchpad** | Drag to move, tap to click, two fingers to scroll, two-finger tap for right click, double-tap and drag to hold. |
| 🎯 **Air mouse** | Point the phone and the cursor follows (gyroscope). A finger resting on the touchpad is the clutch, a tap clicks. |
| 🎮 **Real gamepad** | Each phone becomes an **Xbox 360 controller** on the PC, with analog sticks: Steam, SDL games and emulators see it with no setup. **Several phones = players 1, 2, 3, 4.** Tilt the phone to steer in racing games. |
| 🕹️ **Emulator keys** | The same PS2 and SNES layouts can press keyboard keys instead, for emulators set up with keys. |
| 🧭 **Buttons for the focused app** | Firefox/Chrome get back, forward, tabs; mpv/VLC get play, seek, fullscreen; PCSX2/snes9x/Steam get a shortcut to the gamepad. |
| ▶️ **Now playing** | Cover, title, play/pause, next and a seek bar for Spotify, mpv, browser tabs and any MPRIS player. |
| 🎙️ **Microphone** | The phone's microphone shows up on the PC as "Microfone do celular", for calls and games. |
| 📤 **Share to the PC** | Install it as an app and "sofadeck" appears in the phone's share menu: links open on the PC, text goes to its clipboard, files land in `Downloads/sofadeck`. |
| 📋 **Clipboard** | Copy on the phone and paste on the PC, or the other way round. |
| ⌨️ **Keyboard** | Type text on the phone's keyboard, plus Enter, Esc, arrows, Alt+Tab and other shortcuts, plus your own buttons. |
| 🚀 **Apps** | A launcher with the PC's installed apps and their icons, split into categories, with recents and favourites (hold an app to pin it). |
| 🪟 **Window menu** | Minimize, maximize, close or force-close the focused window, and bring minimized windows back. Nothing closes on a stray tap. |
| ⏻ **Power menu** | Lock, suspend, hibernate (only when the PC can resume from it), restart and power off; the last three ask for a second tap. |
| 🔉 **PC volume** | A slider that sets and follows the PC's output volume. |
| 📲 **Installable** | Add it to the home screen and it opens full screen like an app, with PS2 and SNES shortcuts. |
| 🌍 **Languages** | English and Portuguese, picked from the phone's language. |
| 🔒 **Private** | HTTPS, a 6-digit PIN built into the QR code, and only devices on your local network. |

No app to install on the phone, no account, no cloud. The server is a single Python file that uses only the standard library.

## Quick start

```sh
git clone https://github.com/RobertoBarbosa-AurTTY/sofadeck.git
cd sofadeck
python3 server.py
```

It prints the address, the PIN and (if `qrencode` is installed) a QR code. Scan it with the phone, which is now paired. On another phone, open the address and type the PIN.

The first time, the phone warns that the connection isn't private: the PC makes its own certificate, because a home network address can't get a public one. Tap **Advanced → Proceed** (Chrome) or **Show details → visit** (Safari). It's still encrypted, and it's what lets the page be installed and use the microphone, gyroscope and share menu.

Then, in Chrome's menu, **Install app** (or **Add to Home screen**).

### Install as a service

```sh
./install.sh            # starts with your session
./install.sh --uinput   # also enables the real gamepad (and the mouse on Wayland); asks for sudo
journalctl --user -u sofadeck   # the address and the PIN
```

### Requirements

- Linux with **X11** or **Wayland**. On X11 the mouse and keyboard go through XTest; on Wayland through `uinput`, which needs `./install.sh --uinput`.
- **PipeWire** (with `pipewire-pulse`) or **PulseAudio**, for `parec` and `pactl`.
- **Python 3.10+**, **openssl** (HTTPS certificate) and **xdotool** (X11).
- Optional:
  - `ffmpeg` with libopus: Opus audio.
  - `playerctl`: now playing.
  - `xclip`, `xsel` or `wl-clipboard`: clipboard.
  - `wtype`: typing text on Wayland (otherwise US-layout characters only).
  - `qrencode`: QR code in the terminal.
  - `notify-send`: notifications on the PC.
  - `gtk-launch`: app launcher.
  - `xprop`, and `bspwm` or `wmctrl`: window menu and app buttons (minimize and maximize need bspwm).
  - `systemd`/logind: power menu.

On Arch: `sudo pacman -S python openssl xdotool libpulse ffmpeg playerctl xclip qrencode libnotify`
On Debian/Ubuntu: `sudo apt install python3 openssl xdotool pulseaudio-utils ffmpeg playerctl xclip qrencode libnotify-bin`

### Options

| Option | |
|---|---|
| `-p`, `--port` | Port to listen on (default `8765`) |
| `--new-pin` | Make a new PIN. Every paired phone has to pair again |
| `--input auto\|x11\|uinput` | How to move the mouse and press keys (default: XTest on X11, uinput on Wayland) |
| `--no-tls` | Plain HTTP only. Installing, sharing, microphone and gyroscope won't work |

## Gamepads

Open them at `/ps2` and `/snes`, or from the buttons on the main screen. The button at the top switches between two modes:

**Pad** (needs `./install.sh --uinput`): the phone is an Xbox 360 controller. Each phone that opens a pad is the next player. The wheel button turns on tilt steering (left stick).

**Keys**: the pad presses keyboard keys, so set the same bindings in your emulator:

| Button | Key | | Button | Key |
|---|---|---|---|---|
| D-pad | arrow keys | | L1 / R1 | `i` / `o` |
| △ ○ ✕ □ (top, right, bottom, left) | `j` `k` `h` `l` | | L2 / R2 | `u` / `p` |
| Left stick | `w` `a` `s` `d` | | L3 / R3 | `n` / `m` |
| Right stick | `8` `4` `2` `6` | | Select / Start | `BackSpace` / `Return` |

## Your own buttons

Put them in `~/.config/sofadeck/buttons.json` and they appear under the keyboard:

```json
[
  { "label": "Save", "keys": "ctrl+s" },
  { "label": "Screenshot", "run": ["flameshot", "gui"] },
  { "label": "Lights off", "run": ["/home/me/bin/lights", "off"] }
]
```

The phone only sends the button's number: the commands live on the PC.

## Security

- It only answers devices on the **local network** (private and loopback addresses).
- Everything needs **pairing**. The PIN is saved in `~/.config/sofadeck/pairing.json` (mode 600). After 5 wrong PINs, pairing is locked for a minute.
- Traffic is **encrypted** with a self-signed certificate (`~/.config/sofadeck/cert.pem`). The phone can't verify who made it, so pair on networks you trust, such as your home Wi-Fi.
- Control connections and uploads must come from the sofadeck page itself, so other websites open on the phone can't use the pairing.
- A paired phone can type text, which means it can do anything you can do at the keyboard. Run `--new-pin` if you lose a paired phone.
- `--uinput` lets programs of the logged-in user create virtual input devices, as game controller drivers do.

## Status

It's a personal project that I use every day with bspwm on Arch Linux (X11). Wayland support is new and less tested: reports and PRs are welcome.

### AI assistance

This project is developed with help from **Claude** (Anthropic). The code was tested on my machine and reviewed by me.

## License

[GPL-3.0](LICENSE)
