<div align="center">

<img src="views/icons/icon.svg" alt="" width="96" height="96">

# sofadeck

**Control your Linux PC from the couch: your phone becomes its speaker, touchpad, keyboard, gamepad and webcam.**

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
| 🔊 **Speaker** | Streams whatever the PC is playing to the phone (PipeWire or PulseAudio). With the extras on and `ffmpeg` installed it uses **Opus** (about 15× less Wi-Fi than raw audio). |
| 🖱️ **Touchpad** | Drag to move, tap to click, two fingers to scroll, two-finger tap for right click, double-tap and drag to hold. |
| 🎯 **Air mouse** | Point the phone and the cursor follows (gyroscope). A finger resting on the touchpad is the clutch, a tap clicks. *(extra)* |
| 🎮 **Real gamepad** | Each phone becomes an **Xbox 360 controller** on the PC, with analog sticks: Steam, SDL games and emulators see it with no setup. **Several phones = players 1, 2, 3, 4.** Tilt the phone to steer in racing games *(extra)*. |
| 🕹️ **Emulator keys** | The same PS2 and SNES layouts can press keyboard keys instead, for emulators set up with keys. |
| 🧭 **Buttons for the focused app** | Firefox/Chrome get back, forward, tabs; mpv/VLC get play, seek, fullscreen; PCSX2/snes9x/Steam get a shortcut to the gamepad. |
| ▶️ **Now playing** | Cover, title, play/pause, next and a seek bar for Spotify, mpv, browser tabs and any MPRIS player. |
| 🎙️ **Microphone** | The phone's microphone shows up on the PC as "Microfone do celular", for calls and games. *(extra)* |
| 📷 **Webcam** | The phone's camera becomes a webcam named "sofadeck" for Meet, Discord, OBS or any video app, with the phone's mic turned on too. Front or back camera, with a small preview on the phone. Needs `./install.sh --webcam`. *(extra)* |
| 📤 **Share to the PC** | Install it as an app and "sofadeck" appears in the phone's share menu: links open on the PC, text goes to its clipboard, files land in `Downloads/sofadeck`. *(extra)* |
| 📋 **Clipboard** | Copy on the phone and paste on the PC, or the other way round. |
| ⌨️ **Keyboard** | Type text on the phone's keyboard, plus Enter, Esc, arrows, Alt+Tab and other shortcuts, plus your own buttons. |
| 🚀 **Apps** | A launcher with the PC's installed apps and their icons, split into categories, with recents and favourites (hold an app to pin it). |
| 🪟 **Window menu** | Minimize, maximize, close or force-close the focused window, and bring minimized windows back. Nothing closes on a stray tap. |
| ⏻ **Power menu** | Lock, suspend, hibernate (only when the PC can resume from it), restart and power off; the last three ask for a second tap. |
| 🔉 **PC volume** | A slider that sets and follows the PC's output volume. |
| 📲 **Installable** | Add it to the home screen and it opens full screen like an app, with PS2 and SNES shortcuts. *(extra)* |
| 🌍 **Languages** | English and Portuguese, picked from the phone's language. |
| 🔒 **Private** | A 6-digit PIN built into the QR code, only devices on your local network, and HTTPS when you want it. |

No app to install on the phone, no account, no cloud. Items marked *(extra)* need the [extras](#extras-secure-mode) turned on. The server is a single Python file that uses only the standard library.

## Quick start

```sh
git clone https://github.com/RobertoBarbosa-AurTTY/sofadeck.git
cd sofadeck
python3 server.py
```

It prints the address, the PIN and (if `qrencode` is installed) a QR code. Scan it with the phone, which is now paired. On another phone, open the address and type the PIN.

That's all it takes for the speaker, touchpad, keyboard, gamepads, apps and menus.

### Extras (secure mode)

Browsers only allow some things on HTTPS: **installing as an app, the share menu, the microphone, the webcam, the air mouse, tilt steering and Opus audio**. The same address also answers on `https://`, with a certificate the PC makes itself (a home network address can't get a public one).

On the phone, open **Settings → Turn on extras**. The first time the browser warns that the connection isn't private: tap **Advanced → Proceed** (Chrome) or **Show details → visit** (Safari). Then, in Chrome's menu, **Install app**. The pairing carries over.

To make HTTPS the default for everyone (the QR code opens `https://`), start it with `--https`.

### Install as a service

```sh
./install.sh            # starts with your session
./install.sh --uinput   # also enables the real gamepad (and the mouse on Wayland); asks for sudo
./install.sh --webcam   # also sets up the "sofadeck" webcam (needs v4l2loopback); asks for sudo
journalctl --user -u sofadeck   # the address and the PIN
```

### Requirements

- Linux with **X11** or **Wayland**. On X11 the mouse and keyboard go through XTest; on Wayland through `uinput`, which needs `./install.sh --uinput`.
- **PipeWire** (with `pipewire-pulse`) or **PulseAudio**, for `parec` and `pactl`.
- **Python 3.10+** and **xdotool** (X11). **openssl** for the extras (HTTPS certificate).
- Optional:
  - `ffmpeg` with libopus: Opus audio.
  - `playerctl`: now playing.
  - `v4l2loopback` (Arch and Debian/Ubuntu: `v4l2loopback-dkms`) and `ffmpeg`: the webcam.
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
| `--https` | Make HTTPS the default: the QR code opens `https://` and plain HTTP is redirected |
| `--no-tls` | No HTTPS at all. The extras won't be available |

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
- Everything needs **pairing**. The PIN is saved in `~/.config/sofadeck/pairing.json` (mode 600). After 5 wrong PINs, that device is locked out for a minute (and everyone is, after 20 wrong PINs within a minute).
- By default traffic is **plain HTTP**, so use it on networks you trust, such as your home Wi-Fi, not on public Wi-Fi. With the extras turned on (or `--https`) it is **encrypted** with a self-signed certificate (`~/.config/sofadeck/cert.pem`), which the phone can't verify, so pair on a network you trust anyway.
- Control connections and uploads must come from the sofadeck page itself, so other websites open on the phone can't use the pairing.
- A paired phone can type text, which means it can do anything you can do at the keyboard. Run `--new-pin` if you lose a paired phone.
- `--uinput` lets programs of the logged-in user create virtual input devices, as game controller drivers do.
- The webcam only sends video while its button is on (it shows in red, with a preview on the phone), and the phone's browser asks for camera permission the first time.

## Project layout

No build step and no dependencies: the server is one Python file using only the standard library, and the phone's pages are plain HTML, CSS and JavaScript modules.

```
server.py              HTTP/WebSocket server, input injection, audio, mic, webcam
install.sh             installs the user service (and the optional extras)
views/                 everything the phone loads
  index.html, app.js   main page: only component tags; app.js loads them
  components/<name>/   one Web Component per piece of the screen (<name>.js + <name>.css)
  features/            audio player, phone mic, webcam (no UI)
  lib/                 shared helpers: control socket, PC state, settings, i18n, ...
  gamepad.html         the PS2/SNES pads (gamepad/: layout, touch, mode, tilt)
  styles/base.css      theme and shared styles
  icons/               app icon and the UI icon sprite (ui.svg)
```

## Status

It's a personal project that I use every day with bspwm on Arch Linux (X11). Wayland support is new and less tested: reports and PRs are welcome.

### AI assistance

This project is developed with help from **Claude** (Anthropic). The code was tested on my machine and reviewed by me.

## License

[GPL-3.0](LICENSE)
