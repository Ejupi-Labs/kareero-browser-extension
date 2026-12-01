#!/usr/bin/env python3
"""Read-only private cgroup/namespace join for the hosted outer owner."""
import json
import hashlib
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


def exact_uid_slots(status, uid):
    return parse_uid_status(status) == (uid, uid, uid, uid)


def proc_parent(data, pid):
    parse_proc_start(data, pid, require_live=True)
    fields = data[data.rfind(b')') + 1:].split()
    if not fields[1].isdigit():
        raise ValueError('parent')
    return int(fields[1])


def numeric_status_field(status, name):
    rows = [line.split()[1:] for line in status.splitlines() if line.startswith(name + b':')]
    if len(rows) != 1 or not rows[0] or any(not item.isdigit() for item in rows[0]):
        raise ValueError('status')
    return tuple(int(item) for item in rows[0])


def renderer_fields(status, pid):
    nspid = numeric_status_field(status, b'NSpid')
    seccomp = numeric_status_field(status, b'Seccomp')
    if nspid[0] != pid or any(item <= 0 for item in nspid) or len(seccomp) != 1:
        raise ValueError('status')
    return nspid, seccomp[0]


def renderer_attributes(status, pid, path):
    try:
        nspid = numeric_status_field(status, b'NSpid')
        if nspid[0] != pid or any(item <= 0 for item in nspid):
            nspid = None
    except (ValueError, IndexError):
        nspid = None
    try:
        values = numeric_status_field(status, b'Seccomp')
        seccomp = values[0] if len(values) == 1 else None
    except (ValueError, IndexError):
        seccomp = None
    try:
        ns = os.stat(path / 'ns/pid')
        pidns = (ns.st_dev, ns.st_ino)
    except OSError:
        pidns = None
    return nspid, seccomp, pidns


def chrome_tokens(args):
    if type(args) is not list or not args or any(type(item) is not bytes for item in args):
        return None
    parts = list(args)
    while parts and not parts[-1]:
        parts.pop()
    if not parts or any(not item for item in parts):
        return None
    flattened = len(parts) == 1 and b' ' in parts[0]
    if flattened:
        title = parts[0]
        if (any(c < 32 or c == 127 for c in title) or any(c in title for c in (b'"', b"'", b'\\'))
                or b'  ' in title):
            return None
        parts = title.split(b' ')
        if any(not item for item in parts):
            return None
    return parts, flattened


def renderer_cmdline(args):
    parsed = chrome_tokens(args)
    if parsed is None:
        return False
    tokens, flattened = parsed
    types = [token for token in tokens[1:] if token == b'--type' or token.startswith(b'--type=')]
    return (len(tokens) > 1 and tokens[1] == b'--type=renderer' and types == [b'--type=renderer']
            and (not flattened or tokens[0] == b'/opt/google/chrome/chrome'))


def sandbox_args_safe(args):
    parsed = chrome_tokens(args)
    if parsed is None:
        return False
    tokens, _ = parsed
    bypass = (b'--no-sandbox', b'--disable-sandbox', b'--disable-setuid-sandbox',
              b'--disable-seccomp-filter-sandbox', b'--disable-namespace-sandbox',
              b'--disable-gpu-sandbox', b'--single-process', b'--no-zygote', b'--renderer-cmd-prefix')
    return not any(arg == option or arg.startswith(option + b'=') for arg in tokens for option in bypass)


def descends_from(records, pid, root):
    current, seen = records[pid]['parent'], {pid}
    while current != root and current in records and current not in seen:
        seen.add(current)
        current = records[current]['parent']
    return current == root


def chrome_child_observation(records, root):
    """Classify process-shape evidence without emitting identifiers or arguments."""
    found = False
    zygote = False
    for pid, candidate in records.items():
        if pid == root or candidate['exe'] != '/opt/google/chrome/chrome':
            continue
        if not descends_from(records, pid, root):
            continue
        found = True
        private_words = b' '.join(candidate['args']).split()
        if b'--type=renderer' in private_words:
            return 'RENDERER_MARKER_PRESENT_UNRECOGNIZED'
        zygote |= b'--type=zygote' in private_words
    if zygote:
        return 'ZYGOTE_WITHOUT_RENDERER_MARKER'
    return 'CHROME_CHILD_WITHOUT_RENDERER_MARKER' if found else 'NO_BOUND_CHROME_CHILD'


def qualifying_renderer(records, root):
    if root not in records or not records[root].get('nspid') or not records[root].get('pidns'):
        return None, 'RENDERER_ROOT_IDENTITY_UNAVAILABLE'
    root_entry = records[root]
    rank = 0
    seccomp_unavailable = False
    for pid, candidate in records.items():
        if pid == root or candidate['exe'] != '/opt/google/chrome/chrome' or not renderer_cmdline(candidate['args']):
            continue
        rank = max(rank, 1)
        if not descends_from(records, pid, root):
            continue
        rank = max(rank, 2)
        if (not candidate.get('nspid') or not candidate.get('pidns')
                or len(candidate['nspid']) <= len(root_entry['nspid']) or candidate['pidns'] == root_entry['pidns']):
            continue
        rank = max(rank, 3)
        if candidate.get('seccomp') is None:
            seccomp_unavailable = True
            continue
        if candidate['seccomp'] != 2:
            continue
        return pid, None
    if rank == 3 and seccomp_unavailable:
        return None, 'RENDERER_SECCOMP_UNAVAILABLE'
    return None, ('RENDERER_NO_CANDIDATE', 'RENDERER_ANCESTRY_UNAVAILABLE',
                  'RENDERER_PID_NAMESPACE_UNAVAILABLE', 'RENDERER_SECCOMP_NOT_2')[rank]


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


def probe(token, uid, phase):
    if os.geteuid() != 0 or not re.fullmatch(r'[0-9a-f]{32}', token) or uid <= 0:
        return fail()
    group = Path('/sys/fs/cgroup') / ('kar17-' + token)
    if not group.is_dir() or group.is_symlink():
        return fail()
    members = (group / 'cgroup.procs').read_text(encoding='ascii').splitlines()
    if not members or len(members) > 256 or any(not item.isdecimal() for item in members):
        return fail()
    scope = Path('/run') / ('kar17-hosted-' + token)
    if phase not in ('pre', 'post'):
        return fail()
    if phase == 'post':
        request = scope / 'browser-home/post-attestation-request'
        fd = os.open(request, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not (stat.S_ISREG(info.st_mode) and info.st_uid == uid and info.st_nlink == 1
                    and stat.S_IMODE(info.st_mode) == 0o600 and stream.read(32) == b'POST_DRIVER\n'):
                return fail()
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
    records = {}
    for member in members:
        process = Path('/proc') / member
        status = (process / 'status').read_bytes()
        uids = parse_uid_status(status)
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
        stat_data = (process / 'stat').read_bytes()
        parent = proc_parent(stat_data, member)
        if parse_proc_start(stat_data, member, require_live=True) != starts[member]:
            return fail()
        if exe == '/opt/google/chrome/chrome':
            if ((int(member) == chrome or renderer_cmdline(args)) and not exact_uid_slots(status, uid)):
                return fail()
            if not sandbox_args_safe(args):
                return fail()
            nspid, seccomp, pidns = renderer_attributes(status, int(member), process)
            records[int(member)] = {'parent': parent, 'exe': exe, 'args': args, 'nspid': nspid,
                                    'seccomp': seccomp, 'pidns': pidns}
        else:
            records[int(member)] = {'parent': parent, 'exe': exe, 'args': args}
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
    renderer, renderer_reason = qualifying_renderer(records, chrome)
    if renderer is None:
        result = {'outcome': 'UNAVAILABLE', 'reason': renderer_reason}
        if renderer_reason == 'RENDERER_NO_CANDIDATE':
            result['chromeChildObservation'] = chrome_child_observation(records, chrome)
        return result
    if not all(only_loopback(pid, require_lo=identity == chrome_net) for identity, pid in process_nets.items()):
        return fail()
    for member, start in starts.items():
        net = os.stat(Path('/proc') / member / 'ns/net')
        current = (Path('/proc') / member / 'stat').read_bytes()
        status = (Path('/proc') / member / 'status').read_bytes()
        if (parse_proc_start(current, member, require_live=True) != start
                or proc_parent(current, member) != records[int(member)]['parent']
                or parse_uid_status(status)[0] != uid
                or (net.st_dev, net.st_ino) != bound_nets[member]):
            return fail()
    if (group / 'cgroup.procs').read_text(encoding='ascii').splitlines() != members:
        return fail()
    for pid in (chrome, renderer):
        process = Path('/proc') / str(pid)
        record = records[pid]
        pidns = os.stat(process / 'ns/pid')
        if (proc_start(pid) != starts[str(pid)] or not exact_uid_slots((process / 'status').read_bytes(), uid)
                or os.readlink(process / 'exe') != record['exe']
                or (process / 'cmdline').read_bytes().split(b'\0') != record['args']
                or renderer_fields((process / 'status').read_bytes(), pid) != (record['nspid'], record['seccomp'])
                or (pidns.st_dev, pidns.st_ino) != record['pidns']):
            return fail()
    group_info = group.stat()
    exe_info = (Path('/proc') / str(chrome) / 'exe').stat()
    installed = Path('/opt/google/chrome/chrome').stat()
    if (exe_info.st_dev, exe_info.st_ino) != (installed.st_dev, installed.st_ino):
        return fail()
    binding = hashlib.sha256(json.dumps([chrome, starts[str(chrome)].decode('ascii'), uid, group_info.st_dev,
                           group_info.st_ino, installed.st_dev, installed.st_ino, chrome_net], separators=(',', ':')).encode()).hexdigest()
    return {'outcome': 'OWNED_CHROME_DISPLAY_RENDERER_MATCHED', 'binding': binding}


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
            result = probe(args[0], int(args[1]), args[2]) if len(args) == 3 else fail()
    except (OSError, ValueError, UnicodeError, IndexError, TypeError, subprocess.SubprocessError):
        result = fail()
    print(json.dumps(result, sort_keys=True, separators=(',', ':')))
    if result['outcome'] in ('OWNED_CHROME_DISPLAY_RENDERER_MATCHED', 'UID_EMPTY'):
        return 0
    return 1 if result['outcome'] == 'UID_PRESENT' else 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
