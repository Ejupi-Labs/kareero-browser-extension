#!/bin/bash
# Executed only by the reviewed outer owner via sudo + unshare --mount --net.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[[ "$#" == 2 && "$(id -u)" == 0 ]] || exit 20
scope=$1
account=$2
[[ "$scope" =~ ^/run/kar17-hosted-[0-9a-f]{32}$ ]] || exit 21
[[ "$account" =~ ^kar17[a-f0-9]{16}$ ]] || exit 21
[[ -d "$scope" && ! -L "$scope" && -d /mnt && ! -L /mnt ]] || exit 21
uid=$(id -u "$account")
gid=$(id -g "$account")
hostuid=$(stat -c '%u' "$scope")
[[ "$uid" =~ ^[0-9]+$ && "$gid" =~ ^[0-9]+$ && "$uid" -gt 0 && "$gid" -gt 0 ]] || exit 22
[[ "$hostuid" =~ ^[0-9]+$ && "$hostuid" -gt 0 && "$hostuid" != "$uid" ]] || exit 22
[[ "$(stat -c '%g:%a' "$scope")" == "$gid:2710" ]] || exit 22
[[ "$(id -G "$account")" == "$gid" ]] || exit 22

# /mnt is a temporary mount point only inside this private mount namespace.
mount --make-rprivate /
mount --bind "$scope" /mnt
mount -t tmpfs -o mode=0755,nosuid,nodev tmpfs /run
mkdir -p "$scope"
mount --bind /mnt "$scope"
umount /mnt
for target in /tmp /dev/shm; do
    mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs "$target"
done
for target in /var /home /root /mnt; do
    mount -t tmpfs -o mode=0755,nosuid,nodev tmpfs "$target"
done
mount -t proc -o nosuid,nodev,noexec,hidepid=2 proc /proc
ip link set lo up
[[ "$(cat /proc/sys/net/ipv4/ip_forward)" == 0 ]] || exit 23

# Environment is explicit and contains no runner credentials or host proxies.
exec runuser -u "$account" -- env -i PATH=/usr/bin:/bin LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    HOME="$scope/browser-home" KAR17_SCOPE_DIR="$scope" \
    KAR17_HOST_UID="$hostuid" KAR17_BROWSER_UID="$uid" KAR17_BROWSER_GID="$gid" \
    /usr/bin/dbus-run-session -- /usr/bin/python3 -B "$scope/browser-session.py"
