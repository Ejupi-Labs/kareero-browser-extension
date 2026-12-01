#!/bin/bash
# Root wrapper for exactly one new cgroup owned by the outer controller.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:CGROUP_VALIDATE'
[[ "$#" == 4 && "$(id -u)" == 0 ]] || exit 20
token=$1
scope=$2
account=$3
host_net=$4
[[ "$host_net" =~ ^[0-9]+:[0-9]+$ && "$(stat -Lc '%d:%i' /proc/self/ns/net)" == "$host_net" ]] || exit 21
[[ "$token" =~ ^[0-9a-f]{32}$ && "$scope" == "/run/browser-scope-$token" ]] || exit 21
[[ "$account" == "preview${token:0:16}" ]] || exit 21
group="/sys/fs/cgroup/browser-qualification-$token"
[[ -d "$group" && ! -L "$group" && -f "$group/cgroup.procs" ]] || exit 22
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:CGROUP_JOIN'
printf '%s\n' "$$" > "$group/cgroup.procs"
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:NAMESPACE_CREATE'
exec /usr/bin/timeout --signal=TERM --kill-after=5s 200s \
    /usr/bin/unshare --mount --net --fork \
    /bin/bash "$scope/firefox-browser-namespace.sh" "$scope" "$account" "$host_net"
