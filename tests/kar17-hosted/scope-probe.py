#!/usr/bin/env python3
"""Read-only private cgroup/namespace join for the hosted outer owner."""
import json
import errno
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


def fail():
    return {'outcome': 'UNAVAILABLE'}


def parse_proc_start(data, pid, *, require_live=False):
    close = data.rfind(b')')
    if close < 0 or not data.startswith(str(pid).encode('ascii') + b' ('):
        raise ValueError('process')
    fields = data[close + 1:].split()
    if len(fields) < 20 or not fields[19].isdigit() or len(fields[0]) != 1 or (require_live and fields[0] == b'Z'):
        raise ValueError('process')
    return fields[19]


def proc_start(pid):
    return parse_proc_start((Path('/proc') / str(pid) / 'stat').read_bytes(), pid, require_live=True)


def parse_uid_status(data):
    lines = [line for line in data.splitlines() if line.startswith(b'Uid:')]
    if len(lines) != 1:
        raise ValueError('uid')
    fields = lines[0].split()
    if (len(fields) != 5 or fields[0] != b'Uid:' or any(not item.isdigit() for item in fields[1:])
            or any(int(item) > 4294967295 for item in fields[1:])):
        raise ValueError('uid')
    return tuple(int(item) for item in fields[1:])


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
        uids = parse_uid_status((process / 'status').read_bytes())
        if uids[0] != uid:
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


def scan_uid_once(uid, list_pids, read):
    try:
        before = list_pids()
        if not before or len(before) > 8192:
            return 'UID_SCAN_UNAVAILABLE'
        starts = {}
        observed_uids = {}
        for pid in before:
            first = parse_proc_start(read(pid, 'stat'), pid)
            uids = parse_uid_status(read(pid, 'status'))
            if parse_proc_start(read(pid, 'stat'), pid) != first:
                return 'RETRY'
            starts[pid] = first
            observed_uids[pid] = uids
            if uid in uids:
                return 'UID_PRESENT'
        if before != list_pids():
            return 'RETRY'
        for pid, start in starts.items():
            later_uids = parse_uid_status(read(pid, 'status'))
            if parse_proc_start(read(pid, 'stat'), pid) != start:
                return 'RETRY'
            if uid in later_uids:
                return 'UID_PRESENT'
            if later_uids != observed_uids[pid]:
                return 'RETRY'
        if before != list_pids():
            return 'RETRY'
        return 'UID_EMPTY'
    except OSError as exc:
        return 'RETRY' if exc.errno in (errno.ENOENT, errno.ESRCH) else 'UID_SCAN_UNAVAILABLE'
    except (ValueError, TypeError, IndexError):
        return 'UID_SCAN_UNAVAILABLE'


def uid_observation(uid):
    if os.geteuid() != 0 or type(uid) is not int or uid <= 0:
        return 'UID_SCAN_UNAVAILABLE'
    def list_pids():
        with os.scandir('/proc') as entries:
            return frozenset(entry.name for entry in entries if re.fullmatch(r'[0-9]+', entry.name))
    def read(pid, leaf):
        with open(Path('/proc') / pid / leaf, 'rb') as stream:
            data = stream.read(131073)
        if len(data) > 131072:
            raise ValueError('proc')
        return data
    for _ in range(5):
        outcome = scan_uid_once(uid, list_pids, read)
        if outcome != 'RETRY':
            return outcome
    return 'UID_SCAN_UNAVAILABLE'


def main(args):
    try:
        if len(args) == 2 and args[0] == '--uid-empty':
            result = {'outcome': uid_observation(int(args[1]))}
        else:
            result = probe(args[0], int(args[1])) if len(args) == 2 else fail()
    except (OSError, ValueError, UnicodeError, IndexError, TypeError, subprocess.SubprocessError):
        result = fail()
    print(json.dumps(result, sort_keys=True, separators=(',', ':')))
    if result['outcome'] in ('OWNED_CHROME_DISPLAY_NAMESPACE_MATCHED', 'UID_EMPTY'):
        return 0
    return 1 if result['outcome'] == 'UID_PRESENT' else 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
