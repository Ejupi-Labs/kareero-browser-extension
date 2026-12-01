#!/bin/bash
# dbus-run-session sends its address through a separate inherited descriptor.
set -euo pipefail
[[ $# == 4 && $1 == --nofork && $2 == --print-address && $4 == --session ]] || exit 20
[[ $3 =~ ^([3-9]|[1-9][0-9]{1,6})$ ]] || exit 20
exec /usr/bin/dbus-daemon "$@" >/dev/null
