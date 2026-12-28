#!/bin/bash
# Runs only in the throwaway job after the source and browser have been verified.
set -Eeuo pipefail
boundary=31
trap 'exit "$boundary"' ERR
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[[ $# == 5 && $EUID -eq 0 && $$ -eq 1 ]]
[[ $1 == /* && $2 == /* && $3 == /* ]]
case $4:$5 in receipt:original|receipt:changed|full:original|reader:original|full:changed|reader:changed) ;; *) exit 1 ;; esac
inputs=$1
files=$2
case_root=$3
root="$case_root/root"
[[ -d $root && ! -L $root && -z $(ls -A "$root") ]]
[[ -d $inputs/chrome-linux64 && -d $case_root/extension ]]
[[ -d $case_root/result && -z $(ls -A "$case_root/result") ]]
[[ $(awk 'NR>2{print $1}' /proc/net/dev) == lo: ]]
boundary=32
hostname toolbar
# The private PID namespace disappears with this process, even on a timeout.
boundary=33
mount -t tmpfs -o size=1G,mode=755,nosuid,nodev tmpfs "$root"
mount --make-private "$root"
cd "$root"
boundary=34
install -d -m755 usr etc proc var var/cache dev dev/shm visit visit/native
install -d -m1777 tmp tmp/.X11-unix
install -d -m755 var/lib/xkb
printf '%s\n' '<openbox_config xmlns="http://openbox.org/3.4/rc">' \
    '<desktops><number>1</number></desktops>' \
    '<focus><focusNew>yes</focusNew><followMouse>no</followMouse></focus>' \
    '</openbox_config>' >visit/openbox.xml
chmod 0444 visit/openbox.xml
mount -t tmpfs -o size=192M,mode=1777,nosuid,nodev,noexec tmpfs dev/shm
mount -t proc -o nosuid,nodev,noexec proc proc
boundary=35
for node in null zero random urandom full; do
    touch "dev/$node"
    mount --bind "/dev/$node" "dev/$node"
done
ln -s /proc/self/fd dev/fd
ln -s /proc/self/fd/0 dev/stdin
ln -s /proc/self/fd/1 dev/stdout
ln -s /proc/self/fd/2 dev/stderr
ln -s usr/bin bin
ln -s usr/lib lib
ln -s usr/lib64 lib64
read_only_tree() {
    install -d -m755 "$2"
    mount --bind "$1" "$2"
    mount -o remount,bind,ro,nosuid,nodev "$2"
}
boundary=36
read_only_tree /usr usr
if [[ -f /etc/ld.so.cache ]]; then install -m0444 /etc/ld.so.cache etc/ld.so.cache; fi
read_only_tree /etc/fonts etc/fonts
read_only_tree /var/cache/fontconfig var/cache/fontconfig
boundary=37
read_only_tree "$inputs" tools
read_only_tree "$files" visit/check
read_only_tree "$case_root/extension" visit/extension
if [[ $4 == receipt ]]; then
    install -m0555 "$files/entry_only.py" visit/native/entry_only.py
else
    install -m0555 "$files/site_offer.py" visit/native/site_offer.py
fi
install -d -m700 -o61002 -g61002 visit/home visit/profile visit/run visit/state visit/result
boundary=38
owner=$(stat -c '%u' "$case_root/result")
[[ $owner -ge 1000 && $owner -ne 61002 ]]
setfacl -m "u:61002:rwx,d:u:${owner}:r--,d:m::r--,d:o::---,d:g::---" "$case_root/result"
# Make the first status readable even if a later service uses a private umask.
install -o "$owner" -m0600 /dev/null "$case_root/result/status"
setfacl -m u:61002:rw- "$case_root/result/status"
mount --bind "$case_root/result" visit/result
mount -o remount,bind,nosuid,nodev,noexec visit/result
boundary=39
touch visit/xauthority
chown 61002:61002 visit/xauthority
chmod 600 visit/xauthority
# All identity, DNS, browser and D-Bus configuration below is disposable.
printf '%s\n' 'root:x:0:0:root:/root:/bin/false' 'viewer:x:61002:61002:Viewer:/visit/home:/bin/bash' >etc/passwd
printf '%s\n' 'root:x:0:' 'viewer:x:61002:' >etc/group
printf '%s\n' 'passwd: files' 'group: files' 'hosts: files' >etc/nsswitch.conf
printf '%s\n' '127.0.0.1 localhost toolbar' >etc/hosts
boundary=40
dbus-uuidgen >etc/machine-id
ln -s /usr/share/zoneinfo/UTC etc/localtime
install -d -m755 etc/dbus-1 run var/lib/dbus visit/activation
ln -s /etc/machine-id var/lib/dbus/machine-id
test -x usr/bin/dbus-daemon
test -x usr/bin/dbus-run-session
test -x usr/bin/dbus-send
install -m0444 usr/share/dbus-1/services/org.a11y.Bus.service visit/activation/org.a11y.Bus.service
cat >etc/dbus-1/toolbar.conf <<'XML'
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:path=/visit/run/session-bus</listen>
  <auth>EXTERNAL</auth>
  <servicedir>/visit/activation</servicedir>
  <policy context="default">
    <deny user="*"/>
    <allow user="viewer"/>
  </policy>
  <policy user="viewer">
    <allow send_destination="*"/>
    <allow receive_sender="*"/>
    <allow own="org.a11y.Bus"/>
  </policy>
</busconfig>
XML
chmod 0444 etc/dbus-1/toolbar.conf
chmod 444 etc/{passwd,group,nsswitch.conf,hosts,machine-id}
# No elevated or inherited capability is needed in the browser or in the fixture.
boundary=41
ulimit -c 0
ulimit -n 4096
ulimit -u 512
# Make this filesystem the root of the private mount namespace. Chrome must
# still be able to create a nested user namespace for its own sandbox.
mkdir -m700 previous-root
boundary=42
pivot_root . previous-root
boundary=43
cd /
umount -l /previous-root
rmdir /previous-root
boundary=44
/usr/bin/setpriv --reuid=61002 --regid=61002 --clear-groups \
    --bounding-set=-all --inh-caps=-all --ambient-caps=-all --no-new-privs \
    /usr/bin/env -i PATH=/usr/bin:/bin HOME=/visit/home USER=viewer LOGNAME=viewer LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    GSETTINGS_BACKEND=memory DISPLAY=:87 XAUTHORITY=/visit/xauthority XDG_RUNTIME_DIR=/visit/run \
    XDG_CONFIG_HOME=/visit/home/.config XDG_CACHE_HOME=/visit/home/.cache \
    KAREERO_FIXTURE_EXTENSION_ORIGIN=chrome-extension://ecmebohahpppjkdmbelpjhgjajogncjk/ \
    /usr/bin/bash -c '
        set -euo pipefail
        test "$(id -u)" = 61002
        test "$(id -g)" = 61002
        test -w /visit/result/status
        printf "%s\n" account >/visit/result/status
        for path in /visit/home /visit/profile /visit/run /visit/state /visit/result; do
            test -x "$path" && test -w "$path" || exit 1
        done
        test -x /tools/chrome-linux64/chrome
        test -r /visit/extension/manifest.json
        test -r /visit/extension/icons/kareero-32.png
        test -r /visit/check/display.sh
        printf "%s\n" session-bus >/visit/result/status
        exec /usr/bin/dbus-run-session --dbus-daemon=/usr/bin/dbus-daemon \
            --config-file=/etc/dbus-1/toolbar.conf -- /usr/bin/bash /visit/check/display.sh "$1" "$2"
    ' viewer "$4" "$5"
