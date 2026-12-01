#!/bin/bash
# Executed only by the reviewed outer owner via sudo + unshare --mount --net.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:NAMESPACE_VALIDATE'
[[ "$#" == 3 && "$(id -u)" == 0 ]] || exit 20
scope=$1
account=$2
host_net=$3
[[ "$host_net" =~ ^[0-9]+:[0-9]+$ ]] || exit 21
[[ "$scope" =~ ^/run/browser-scope-[0-9a-f]{32}$ ]] || exit 21
[[ "$account" =~ ^preview[a-f0-9]{16}$ ]] || exit 21
[[ -d "$scope" && ! -L "$scope" && -d /mnt && ! -L /mnt ]] || exit 21
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:ACCOUNT_BIND'
uid=$(id -u "$account")
gid=$(id -g "$account")
hostuid=$(stat -c '%u' "$scope")
[[ "$uid" =~ ^[0-9]+$ && "$gid" =~ ^[0-9]+$ && "$uid" -gt 0 && "$gid" -gt 0 ]] || exit 22
[[ "$hostuid" =~ ^[0-9]+$ && "$hostuid" -gt 0 && "$hostuid" != "$uid" ]] || exit 22
[[ "$(stat -c '%g:%a' "$scope")" == "$gid:2710" ]] || exit 22
[[ "$(id -G "$account")" == "$gid" ]] || exit 22

# /mnt is a temporary mount point only inside this private mount namespace.
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:MOUNT_PRIVATE'
mount --make-rprivate /
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:RUN_MOUNT'
mount --bind "$scope" /mnt
mount -t tmpfs -o mode=0755,nosuid,nodev tmpfs /run
mkdir -p "$scope"
mount --bind /mnt "$scope"
umount /mnt
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:TEMP_MASKS'
for target in /tmp /dev/shm; do
    mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs "$target"
done
for target in /var /home /root /mnt; do
    mount -t tmpfs -o mode=0755,nosuid,nodev tmpfs "$target"
done
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:PROC_MOUNT'
mount -t proc -o nosuid,nodev,noexec,hidepid=2 proc /proc
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:LOOPBACK'
ip link set lo up
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:FORWARDING'
private_net=$(stat -Lc '%d:%i' /proc/self/ns/net) || exit 23
[[ "$private_net" =~ ^[0-9]+:[0-9]+$ && "$private_net" != "$host_net" ]] || exit 23
/usr/bin/python3 -B "$scope/netns-forward.py" "$host_net" "$private_net"
[[ "$(stat -Lc '%d:%i' /proc/self/ns/net)" == "$private_net" ]] || exit 23

# Environment is explicit and contains no runner credentials or host proxies.
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:WORKDIR'
cd "$scope/browser-home"
printf '%s\n' 'BROWSER_QUALIFICATION_STAGE:ACCOUNT_DROP'
exec runuser -u "$account" -- env -i PATH=/usr/bin:/bin LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    HOME="$scope/browser-home" BROWSER_QUALIFICATION_SCOPE_DIR="$scope" \
    BROWSER_QUALIFICATION_HOST_UID="$hostuid" BROWSER_QUALIFICATION_BROWSER_UID="$uid" BROWSER_QUALIFICATION_BROWSER_GID="$gid" \
    /bin/bash -c 'printf "%s\n" "BROWSER_QUALIFICATION_STAGE:DBUS_START"; exec /usr/bin/dbus-run-session --dbus-daemon="$BROWSER_QUALIFICATION_SCOPE_DIR/firefox-dbus-daemon.sh" -- /usr/bin/python3 -B "$BROWSER_QUALIFICATION_SCOPE_DIR/firefox-code/firefox_session.py" >/dev/null'
