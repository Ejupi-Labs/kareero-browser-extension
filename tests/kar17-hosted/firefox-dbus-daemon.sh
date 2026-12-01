#!/bin/bash
# Draft Firefox-only dbus-run-session daemon shim; not installed or invoked.
set -euo pipefail
export PATH=/usr/bin:/bin
[[ "$(id -u)" != 0 && "${KAR17_SCOPE_DIR:-}" =~ ^/run/kar17-hosted-[0-9a-f]{32}$ ]] || exit 20
[[ "${HOME:-}" == "$KAR17_SCOPE_DIR/browser-home" && -d "$HOME" && ! -L "$HOME" ]] || exit 20
[[ "$(realpath -e -- "$HOME")" == "$HOME" && "$(stat -c '%u:%a' -- "$HOME")" == "$(id -u):700" ]] || exit 20
for argument in "$@"; do
    [[ "$argument" != --address && "$argument" != --address=* ]] || exit 20
done
socket="$HOME/firefox-session-bus"
[[ ! -e "$socket" && ! -L "$socket" ]] || exit 20
exec /usr/bin/dbus-daemon "$@" "--address=unix:path=$socket"
