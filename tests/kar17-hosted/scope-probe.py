#!/usr/bin/env python3
"""Read-only private cgroup/namespace join for the hosted outer owner."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


def fail():
    return {'outcome': 'UNAVAILABLE'}


def proc_start(pid):
    fields = (Path('/proc') / str(pid) / 'stat').read_text(encoding='ascii').rsplit(')', 1)[1].split()
    if len(fields) < 20 or fields[0] == 'Z':
        raise ValueError('process')
    return fields[19]


def only_loopback(pid, *, require_lo=False):
    def query(*args):
        value = subprocess.run(['/usr/bin/nsenter', '--net=/proc/' + str(pid) + '/ns/net',
                                '/usr/sbin/ip', '-j', *args], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2, check=False)
        if value.returncode != 0 or len(value.stdout) > 65536:
            raise ValueError('namespace')
        return json.loads(value.stdout)
    links = query('link', 'show')
    routes = query('-4', 'route', 'show', 'table', 'all') + query('-6', 'route', 'show', 'table', 'all')
    return ((len(links) == 1 if require_lo else len(links) <= 1) and all(item.get('ifname') == 'lo' for item in links)
            and all(item.get('dev') == 'lo' or (not item.get('dev') and item.get('type') in ('unreachable', 'prohibit', 'blackhole'))
                    for item in routes))


def probe(token, uid):
    if os.geteuid() != 0 or not re.fullmatch(r'[0-9a-f]{32}', token) or uid <= 0:
        return fail()
    group = Path('/sys/fs/cgroup') / ('kar17-' + token)
    if not group.is_dir() or group.is_symlink():
        return fail()
    members = (group / 'cgroup.procs').read_text(encoding='ascii').splitlines()
    if not members or len(members) > 256 or any(not item.isdecimal() for item in members):
        return fail()
    scope = Path('/run') / ('kar17-hosted-' + token)
    leaf = scope / 'browser-home/driver-scope.json'
    fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not (stat.S_ISREG(info.st_mode) and info.st_uid == uid and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= 4096):
            return fail()
        raw = stream.read(4097)
    data = json.loads(raw)
    if (len(raw) != info.st_size or not isinstance(data, dict)
            or set(data) != {'chromePid', 'profileDir', 'extensionDir', 'display', 'xauthority'}
            or type(data['chromePid']) is not int or data['chromePid'] <= 0
            or data['profileDir'] != str(scope / 'browser-home/profile')
            or data['extensionDir'] != str(scope / 'extension') or data['display'] != ':83'
            or data['xauthority'] != str(scope / 'browser-home/Xauthority')):
        return fail()
    chrome = data['chromePid']
    if str(chrome) not in members:
        return fail()
    host_net = os.stat('/proc/1/ns/net')
    process_nets = {}
    chrome_net = display_net = None
    found_chrome = found_display = False
    starts = {}
    bound_nets = {}
    for member in members:
        process = Path('/proc') / member
        status = (process / 'status').read_text(encoding='ascii').splitlines()
        uids = [line.split()[1:] for line in status if line.startswith('Uid:')]
        if len(uids) != 1 or len(uids[0]) != 4:
            return fail()
        if uids[0][0] != str(uid):
            continue
        starts[member] = proc_start(member)
        net = os.stat(process / 'ns/net')
        identity = (net.st_dev, net.st_ino)
        bound_nets[member] = identity
        if identity == (host_net.st_dev, host_net.st_ino):
            return fail()
        process_nets.setdefault(identity, int(member))
        exe = os.readlink(process / 'exe')
        args = (process / 'cmdline').read_bytes().split(b'\0')
        if int(member) == chrome:
            if (exe != '/opt/google/chrome/chrome' or os.fsencode('--user-data-dir=' + data['profileDir']) not in args
                    or b'--force-renderer-accessibility' not in args
                    or any(arg.startswith((b'--no-sandbox', b'--disable-setuid-sandbox', b'--disable-seccomp-filter-sandbox')) for arg in args)):
                return fail()
            found_chrome = True
            chrome_net = identity
        if exe == '/usr/bin/Xvfb':
            if (b':83' not in args or b'-nolisten' not in args or b'tcp' not in args
                    or os.fsencode(data['xauthority']) not in args):
                return fail()
            if found_display:
                return fail()
            found_display = True
            display_net = identity
    if not found_chrome or not found_display or chrome_net is None or chrome_net != display_net or len(process_nets) > 8:
        return fail()
    if not all(only_loopback(pid, require_lo=identity == chrome_net) for identity, pid in process_nets.items()):
        return fail()
    for member, start in starts.items():
        net = os.stat(Path('/proc') / member / 'ns/net')
        if proc_start(member) != start or (net.st_dev, net.st_ino) != bound_nets[member]:
            return fail()
    if (group / 'cgroup.procs').read_text(encoding='ascii').splitlines() != members:
        return fail()
    return {'outcome': 'OWNED_CHROME_DISPLAY_NAMESPACE_MATCHED'}


def uid_empty(uid):
    if os.geteuid() != 0 or uid <= 0:
        return False
    for path in Path('/proc').iterdir():
        if not path.name.isdecimal():
            continue
        try:
            lines = (path / 'status').read_text(encoding='ascii').splitlines()
        except FileNotFoundError:
            continue
        found = [line.split()[1:] for line in lines if line.startswith('Uid:')]
        if len(found) != 1 or len(found[0]) != 4 or any(not item.isdecimal() for item in found[0]):
            return False
        if str(uid) in found[0]:
            return False
    return True


def main(args):
    try:
        if len(args) == 2 and args[0] == '--uid-empty':
            result = {'outcome': 'UID_EMPTY'} if uid_empty(int(args[1])) else fail()
        else:
            result = probe(args[0], int(args[1])) if len(args) == 2 else fail()
    except (OSError, ValueError, UnicodeError, IndexError, TypeError, subprocess.SubprocessError):
        result = fail()
    print(json.dumps(result, sort_keys=True, separators=(',', ':')))
    return 0 if result['outcome'] in ('OWNED_CHROME_DISPLAY_NAMESPACE_MATCHED', 'UID_EMPTY') else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
