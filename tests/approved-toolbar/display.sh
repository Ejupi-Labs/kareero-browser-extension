#!/bin/bash
set -euo pipefail
umask 077
printf '%s\n' bus-child >/visit/result/status
cd /visit
[[ $DBUS_SESSION_BUS_ADDRESS =~ ^unix:path=/visit/run/session-bus(,guid=[0-9a-f]{32})?$ ]]
[[ -S /visit/run/session-bus && -O /visit/run/session-bus ]]
printf '%s\n' bus-address >result/status
timeout 4 /usr/bin/dbus-send --session --type=method_call --print-reply --reply-timeout=2000 \
    --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames >/dev/null
printf '%s\n' bus-ready >result/status
printf '%s\n' display-account >result/status
[[ $(id -u) == 61002 && $(id -g) == 61002 && $DISPLAY == :87 ]]
[[ $(awk 'NR>2{print $1}' /proc/net/dev) == lo: ]]
mkdir -p -m700 "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$HOME/.local"
printf '%s\n' display >result/status
# Only this temporary display receives the browser's keyboard input.
xauth -f "$HOME/display.auth" add "$DISPLAY" . "$(mcookie)"
cat "$HOME/display.auth" >"$XAUTHORITY"
Xvfb "$DISPLAY" -auth "$XAUTHORITY" -nolisten tcp -screen 0 1280x900x24 -noreset &
xserver=$!
wm=
finish() {
    if [[ -n $wm ]]; then kill "$wm" 2>/dev/null || true; wait "$wm" || true; fi
    kill "$xserver" 2>/dev/null || true
    wait "$xserver" || true
}
trap finish EXIT
for i in {1..100}; do if xdpyinfo >/dev/null 2>&1; then break; fi; sleep 0.05; done
xdpyinfo >/dev/null
printf '%s\n' window-manager >result/status
openbox --sm-disable &
wm=$!
for i in {1..100}; do
    if xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id # 0x'; then break; fi
    sleep 0.05
done
xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id # 0x'
kill -0 "$xserver" "$wm"
printf '%s\n' display-ready >result/status
/usr/bin/python3 -Bs /visit/check/session.py "$1" "$2"
kill -0 "$xserver" "$wm"
