#!/bin/bash
# Draft Firefox-only dbus-run-session daemon shim; not installed or invoked.
set -euo pipefail
export PATH=/usr/bin:/bin
[[ "$(id -u)" != 0 && "${BROWSER_QUALIFICATION_SCOPE_DIR:-}" =~ ^/run/browser-scope-[0-9a-f]{32}$ ]] || exit 20
[[ "${HOME:-}" == "$BROWSER_QUALIFICATION_SCOPE_DIR/browser-home" && -d "$HOME" && ! -L "$HOME" ]] || exit 20
# Fixed private markers are diagnostic only and never carry process data.
umask 077
(set -o noclobber; printf '%s\n' DAEMON_ENTERED > "$HOME/firefox-daemon-entered") || exit 20
[[ "$(realpath -e -- "$HOME")" == "$HOME" && "$(stat -c '%u:%a' -- "$HOME")" == "$(id -u):700" ]] || exit 20
for argument in "$@"; do
    [[ "$argument" != --address && "$argument" != --address=* ]] || exit 20
done
socket="$HOME/firefox-session-bus"
[[ ! -e "$socket" && ! -L "$socket" ]] || exit 20
(set -o noclobber; printf '%s\n' DAEMON_EXEC_REQUESTED > "$HOME/firefox-daemon-exec") || exit 20
exec /usr/bin/dbus-daemon "$@" "--address=unix:path=$socket"
