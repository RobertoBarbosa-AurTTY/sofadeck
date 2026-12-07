#!/bin/sh
# Install sofadeck as a systemd user service, started with your session.
#   ./install.sh            the service only
#   ./install.sh --uinput   also let your user create virtual gamepads (and
#                           use the mouse on Wayland): installs a udev rule, asks for sudo
set -eu
DIR=$(cd "$(dirname "$0")" && pwd)
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/sofadeck.service"
# What the service needs from your graphical session to move the mouse.
SESSION_VARS="DISPLAY WAYLAND_DISPLAY XAUTHORITY XDG_SESSION_TYPE XDG_CURRENT_DESKTOP"

for cmd in python3 parec; do
    command -v "$cmd" >/dev/null || { echo "missing: $cmd (see the README's requirements)"; exit 1; }
done

UINPUT=0
for arg in "$@"; do
    case $arg in
        --uinput) UINPUT=1 ;;
        *) echo "unknown option: $arg"; exit 1 ;;
    esac
done

if [ "$UINPUT" = 1 ]; then
    sudo install -m644 "$DIR/contrib/60-sofadeck-uinput.rules" /etc/udev/rules.d/
    sudo install -m644 "$DIR/contrib/sofadeck-uinput.conf" /etc/modules-load.d/
    sudo modprobe uinput
    sudo udevadm control --reload
    sudo udevadm trigger --name-match=uinput --action=add
    echo "uinput: ok"
fi

mkdir -p "$(dirname "$UNIT")"
cat > "$UNIT" <<UNIT
[Unit]
Description=sofadeck: phone as speaker, touchpad, keyboard and gamepad
After=pipewire-pulse.service graphical-session.target

[Service]
ExecStart=/usr/bin/env python3 -u "$DIR/server.py"
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
UNIT

# shellcheck disable=SC2086 # one name per word
systemctl --user import-environment $SESSION_VARS 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable --now sofadeck.service
sleep 1
journalctl --user -u sofadeck -n 30 --no-pager -o cat 2>/dev/null || true
cat <<MSG

Installed. The service picks up your display when the session starts. If
the mouse never moves after a reboot, your session doesn't share it with
systemd: add this to your window manager's autostart (bspwmrc, i3 config,
Hyprland exec-once...):

    systemctl --user import-environment $SESSION_VARS

The address and PIN: journalctl --user -u sofadeck
MSG
