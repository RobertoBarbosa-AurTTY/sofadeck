<div align="center">

# sofadeck

**Control your Linux PC from the couch: your phone becomes its speaker, touchpad, keyboard and gamepad.**

No app to install on the phone, no account, no cloud: scan a QR code on your local network and it works in the browser.

![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)
![Python 3.10+, no dependencies](https://img.shields.io/badge/python-3.10%2B%20%C2%B7%20stdlib%20only-3776AB?logo=python&logoColor=white)
![Linux X11](https://img.shields.io/badge/Linux-X11-FCC624?logo=linux&logoColor=black)

<img src="docs/main.png" alt="Main screen: audio, touchpad and buttons" height="520">
<img src="docs/apps.png" alt="App launcher: favourites, recents and categories" height="520">
<img src="docs/window-menu.png" alt="Window menu: minimize, maximize, close, force close and minimized windows" height="520">
<img src="docs/power-menu.png" alt="Power menu: lock, suspend, hibernate, restart, power off" height="520">
<img src="docs/gamepad-ps2.png" alt="PS2-style gamepad" height="260">

</div>

## What it does

| | |
|---|---|
| 🔊 **Speaker** | Streams whatever the PC is playing to the phone (PipeWire or PulseAudio); the phone's own volume keys set how loud it plays there. |
| 🖱️ **Touchpad** | Drag to move, tap to click, two fingers to scroll, two-finger tap for right click, double-tap and drag to hold. |
| ⌨️ **Keyboard** | Type text on the phone's keyboard, plus Enter, Esc, arrows, Alt+Tab and other shortcuts. |
| 🚀 **Apps** | A launcher with the PC's installed apps and their icons, split into categories (Games, Internet, Dev...), with recents and favourites (hold an app to pin it). |
| 🎮 **Gamepads** | PS2 and SNES layouts, in landscape, that press keyboard keys: map them in your emulator (PCSX2, snes9x...) or game. |
| 🪟 **Window menu** | Minimize, maximize, close or force-close the focused window, and bring minimized windows back. Nothing closes on a stray tap: it is a menu, and force close asks twice. |
| ⏻ **Power menu** | Lock, suspend, hibernate (only when the PC can resume from it), restart and power off; the last three ask for a second tap. |
| 🔉 **PC volume** | A slider that sets and follows the PC's output volume, plus quick up and down buttons. |
| 🔒 **Pairing** | A 6-digit PIN, built into the QR code, so nobody else on the network can listen or take control. |

The server is a single Python file that uses only the standard library.

## Quick start

```sh
git clone https://github.com/RobertoBarbosa-AurTTY/sofadeck.git
cd sofadeck
python3 server.py
```

It prints the address, the PIN and (if `qrencode` is installed) a QR code. Scan it with the phone, which is now paired. On another phone, open the address and type the PIN.

### Requirements

- Linux with an **X11** session (Wayland isn't supported yet: input goes through XTest).
- **PipeWire** (with `pipewire-pulse`) or **PulseAudio**, for `parec`.
- **Python 3.10+** and **xdotool**.
- Optional: `qrencode` (QR code in the terminal), `notify-send` (a notification when a phone connects), `gtk-launch` (app launcher), `xprop` and `bspwm` or `wmctrl` (window menu; minimize and maximize need bspwm), `systemd`/logind (power menu).

On Arch: `sudo pacman -S python xdotool libpulse qrencode libnotify`
On Debian/Ubuntu: `sudo apt install python3 xdotool pulseaudio-utils qrencode libnotify-bin`

### Start it with your session (systemd)

`~/.config/systemd/user/sofadeck.service`:

```ini
[Unit]
Description=sofadeck: phone as speaker, touchpad and gamepad
After=pipewire-pulse.service

[Service]
ExecStart=/usr/bin/python3 -u %h/sofadeck/server.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
```

```sh
systemctl --user enable --now sofadeck
journalctl --user -u sofadeck   # shows the address and the PIN
```

### Options

| Option | |
|---|---|
| `-p`, `--port` | Port to listen on (default `8765`) |
| `--new-pin` | Make a new PIN. Every paired phone has to pair again |

## Gamepad keys

The gamepads press these keys, so set the same bindings in your emulator:

| Button | Key | | Button | Key |
|---|---|---|---|---|
| D-pad | arrow keys | | L1 / R1 | `i` / `o` |
| △ ○ ✕ □ (top, right, bottom, left) | `j` `k` `h` `l` | | L2 / R2 | `u` / `p` |
| Left stick | `w` `a` `s` `d` | | L3 / R3 | `n` / `m` |
| Right stick | `8` `4` `2` `6` | | Select / Start | `BackSpace` / `Return` |

Open them at `/ps2` and `/snes`, or from the buttons on the main screen.

## Security

- It only answers devices on the **local network** (private and loopback addresses).
- Audio and control need **pairing**. The PIN is saved in `~/.config/sofadeck/pairing.json` (mode 600). After 5 wrong PINs, pairing is locked for a minute.
- Traffic is **not encrypted** (plain HTTP on your LAN). Use it on networks you trust, such as your home Wi-Fi, not on public Wi-Fi.
- A paired phone can type text, which means it can do anything you can do at the keyboard. Run `--new-pin` if you lose a paired phone.

## Status

It's a personal project that I use every day with bspwm on Arch Linux. The interface is in **Portuguese** for now; translations and PRs are welcome.

### AI assistance

This project is developed with help from **Claude** (Anthropic). The code was tested on my machine and reviewed by me.

## License

[GPL-3.0](LICENSE)
