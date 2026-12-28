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
check_interfaces() {
    local header columns row
    local -a table
    mapfile -t -n 4 table || return 1
    [[ ${#table[@]} -eq 3 ]] || return 1
    header='^Inter-\|[[:blank:]]+Receive[[:blank:]]+\|[[:blank:]]+Transmit[[:blank:]]*$'
    columns='^[[:blank:]]*face[[:blank:]]+\|bytes[[:blank:]]+packets[[:blank:]]+errs[[:blank:]]+drop[[:blank:]]+fifo[[:blank:]]+frame[[:blank:]]+compressed[[:blank:]]+multicast\|bytes[[:blank:]]+packets[[:blank:]]+errs[[:blank:]]+drop[[:blank:]]+fifo[[:blank:]]+colls[[:blank:]]+carrier[[:blank:]]+compressed[[:blank:]]*$'
    row='^[[:blank:]]*lo:([[:blank:]]+[0-9]+){16}[[:blank:]]*$'
    [[ ${table[0]} =~ $header && ${table[1]} =~ $columns && ${table[2]} =~ $row ]]
}
printf '%s\n' display-interfaces >result/status
check_interfaces </proc/net/dev
printf '%s\n' display-files >result/status
[[ -x /usr/bin/xkbcomp && -r /usr/share/X11/xkb/rules/evdev ]]
[[ -r /usr/share/fonts/X11/misc/fonts.dir && -r /visit/openbox.xml ]]
mkdir -p -m700 "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$HOME/.local"
printf '%s\n' display >result/status
# Only this temporary display receives the browser's keyboard input.
xauth -f "$HOME/display.auth" add "$DISPLAY" . "$(mcookie)"
cat "$HOME/display.auth" >"$XAUTHORITY"
Xvfb "$DISPLAY" -auth "$XAUTHORITY" -nolisten tcp -screen 0 1920x1350x24 -noreset &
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
confirm_manager() {
    local id pattern='^_NET_SUPPORTING_WM_CHECK\(WINDOW\): window id # (0x[0-9a-f]+)$'
    local property
    property=$(xprop -root _NET_SUPPORTING_WM_CHECK) || return 1
    [[ $property =~ $pattern ]] || return 1
    id=${BASH_REMATCH[1]}
    [[ $id != 0x0 ]] || return 1
    [[ $(xprop -id "$id" _NET_SUPPORTING_WM_CHECK) == "$property" ]] || return 1
    [[ $(xprop -id "$id" _NET_WM_NAME) == '_NET_WM_NAME(UTF8_STRING) = "Openbox"' ]] || return 1
    kill -0 "$xserver" "$wm"
}
openbox --config-file /visit/openbox.xml --sm-disable &
wm=$!
for i in {1..100}; do
    if confirm_manager; then break; fi
    sleep 0.05
done
confirm_manager
printf '%s\n' display-ready >result/status
/usr/bin/python3 -Bs /visit/check/session.py "$1" "$2"
kill -0 "$xserver" "$wm"
