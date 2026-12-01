"""Draft privileged Firefox scope sampler; staging and outer custody are required.

The caller must pin this file and both imported modules before use. A matching
sample does not establish that the observed content process owns a specific tab.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

import firefox_identity
import firefox_runtime

HERE = Path(__file__).parent
SPEC = importlib.util.spec_from_file_location('browser_scope_common', HERE / 'scope-probe.py')
common = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(common)
LISTING = 'http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1'
KEYS = {'firefoxPid','profileDir','xpiPath','display','xauthority','binaryPath'}


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate')
        result[key] = value
    return result


def read_owned(path, uid, maximum, mode):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as leaf:
        first = os.fstat(leaf.fileno())
        if not (stat.S_ISREG(first.st_mode) and first.st_uid == uid and first.st_nlink == 1
                and stat.S_IMODE(first.st_mode) == mode and 0 < first.st_size <= maximum):
            raise ValueError('owned')
        raw = leaf.read(maximum + 1)
        last = os.fstat(leaf.fileno())
        identity = lambda x: (x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
        if len(raw) != first.st_size or identity(first) != identity(last) or identity(first) != identity(path.lstat()):
            raise ValueError('owned')
        return raw, identity(first)


def descriptor(scope, uid):
    raw, identity = read_owned(scope / 'browser-home/driver-scope.json', uid, 4096, 0o600)
    data = json.loads(raw, object_pairs_hook=unique_pairs)
    if (type(data) is not dict or set(data) != KEYS or type(data['firefoxPid']) is not int or data['firefoxPid'] <= 0
            or data['profileDir'] != str(scope / 'browser-home/profile')
            or data['xpiPath'] != str(scope / 'browser-home/approved.xpi')
            or data['xauthority'] != str(scope / 'browser-home/Xauthority') or data['display'] != ':83'
            or type(data['binaryPath']) is not str or not data['binaryPath'].startswith('/usr/lib/firefox/')
            or os.path.realpath(data['binaryPath']) != data['binaryPath']):
        raise ValueError('descriptor')
    return data, identity


def sandbox_environment_safe(environment):
    if type(environment) is not bytes or len(environment) > 131072:
        return False
    forbidden = (b'MOZ_DISABLE_CONTENT_SANDBOX', b'MOZ_DISABLE_GMP_SANDBOX', b'MOZ_DISABLE_RDD_SANDBOX',
                 b'MOZ_DISABLE_GPU_SANDBOX', b'MOZ_SANDBOX_DISABLE')
    return not any(item.split(b'=', 1)[0] in forbidden for item in environment.split(b'\0') if item)


def process(pid):
    root = Path('/proc') / str(pid)
    raw_stat = (root / 'stat').read_bytes()
    start = common.parse_proc_start(raw_stat, pid, require_live=True)
    parent = common.proc_parent(raw_stat, pid)
    status = (root / 'status').read_bytes()
    uids = common.parse_uid_status(status)
    rows = [line.split()[1:] for line in status.splitlines() if line.startswith(b'Seccomp:')]
    if len(rows) != 1 or len(rows[0]) != 1 or not rows[0][0].isdigit():
        raise ValueError('status')
    filter_rows = [line.split()[1:] for line in status.splitlines() if line.startswith(b'Seccomp_filters:')]
    filters = (int(filter_rows[0][0]) if len(filter_rows) == 1 and len(filter_rows[0]) == 1
               and filter_rows[0][0].isdigit() and int(filter_rows[0][0]) <= 1024 else None)
    args = (root / 'cmdline').read_bytes().split(b'\0')
    while args and not args[-1]:
        args.pop()
    if not args or any(not item for item in args):
        raise ValueError('cmdline')
    net = os.stat(root / 'ns/net')
    environment = (root / 'environ').read_bytes()
    if not sandbox_environment_safe(environment):
        raise ValueError('sandbox environment')
    accessibility=[item for item in environment.split(b'\0') if item.split(b'=',1)[0]==b'GNOME_ACCESSIBILITY']
    return {'environment':hashlib.sha256(environment).digest(), 'accessibility':accessibility==[b'GNOME_ACCESSIBILITY=1'],
            'start':start,'parent':parent,'uids':uids,'seccomp':int(rows[0][0]),'filters':filters,
            'exe':os.readlink(root / 'exe'),'args':tuple(args),'net':(net.st_dev,net.st_ino)}


def assess_family(records, root_pid, uid, data):
    root = records.get(root_pid)
    expected_args = (os.fsencode(data['binaryPath']), b'--new-instance', b'--profile',
                     os.fsencode(data['profileDir']), os.fsencode(LISTING))
    if (root is None or root['exe'] != data['binaryPath'] or root['args'] != expected_args
            or root['uids'] != (uid,)*4 or root.get('accessibility') is not True):
        raise ValueError('root')
    displays = [row for row in records.values() if row['exe'] == '/usr/bin/Xvfb' and
                b':83' in row['args'] and b'-nolisten' in row['args'] and b'tcp' in row['args'] and
                os.fsencode(data['xauthority']) in row['args'] and row['net'] == root['net']]
    if len(displays) != 1:
        raise ValueError('display')
    return firefox_runtime.content_candidate(root_pid,records,uid,data['binaryPath'])


def probe(token, uid, phase):
    if (os.geteuid() != 0 or re.fullmatch(r'[0-9a-f]{32}', token) is None
            or type(uid) is not int or uid <= 0 or phase not in ('pre','post')):
        raise ValueError('scope')
    scope = Path('/run') / ('browser-scope-' + token)
    if owned_home(token,uid) != scope / 'browser-home':
        raise ValueError('home')
    if phase == 'post':
        request, _ = read_owned(scope / 'browser-home/post-attestation-request', uid, 32, 0o600)
        if request != b'POST_DRIVER\n':
            raise ValueError('request')
    data, descriptor_id = descriptor(scope, uid)
    xpi, xpi_id = read_owned(Path(data['xpiPath']), uid, 131072, 0o400)
    if not firefox_identity.approved_xpi(xpi):
        raise ValueError('xpi')
    group = Path('/sys/fs/cgroup') / ('browser-qualification-' + token)
    if not group.is_dir() or group.is_symlink():
        raise ValueError('group')
    group_info = group.stat()
    if not stat.S_ISDIR(group_info.st_mode) or group_info.st_uid != 0:
        raise ValueError('group')
    members = (group / 'cgroup.procs').read_text(encoding='ascii').splitlines()
    if not members or len(members) > 256 or any(not item.isdecimal() for item in members):
        raise ValueError('group')
    host = os.stat('/proc/1/ns/net')
    host_net = (host.st_dev,host.st_ino)
    records, nets = {}, {}
    for member in members:
        preliminary = common.parse_uid_status((Path('/proc') / member / 'status').read_bytes())
        if preliminary[0] != uid:
            continue
        entry = process(int(member))
        if entry['uids'] != preliminary:
            raise ValueError('uid changed')
        if entry['net'] == host_net:
            raise ValueError('network')
        records[int(member)] = entry
        nets.setdefault(entry['net'],int(member))
    root_pid = data['firefoxPid']
    root = records.get(root_pid)
    candidate = assess_family(records, root_pid, uid, data)
    exe = Path(data['binaryPath']).stat()
    live = (Path('/proc') / str(root_pid) / 'exe').stat()
    if ((exe.st_dev,exe.st_ino) != (live.st_dev,live.st_ino) or exe.st_uid != 0
            or not stat.S_ISREG(exe.st_mode) or stat.S_IMODE(exe.st_mode) & 0o022):
        raise ValueError('binary')
    if len(nets) > 8:
        raise ValueError('network')
    if candidate is None:
        return {'outcome':'UNAVAILABLE','reason':'FIREFOX_CONTENT_NOT_OBSERVED'}
    content_exe = (Path('/proc') / str(candidate) / 'exe').stat()
    if (content_exe.st_dev,content_exe.st_ino) != (exe.st_dev,exe.st_ino):
        raise ValueError('content binary')
    if not all(common.only_loopback(pid, require_lo=identity == root['net']) for identity,pid in nets.items()):
        raise ValueError('network')
    for pid, entry in records.items():
        if process(pid) != entry:
            raise ValueError('process changed')
    xpi_after, xpi_after_id = read_owned(Path(data['xpiPath']),uid,131072,0o400)
    if ((group / 'cgroup.procs').read_text(encoding='ascii').splitlines() != members
            or descriptor(scope,uid)[1] != descriptor_id or xpi_after_id != xpi_id
            or not firefox_identity.approved_xpi(xpi_after)):
        raise ValueError('changed')
    installed = Path(data['binaryPath']).stat()
    content_final = (Path('/proc') / str(candidate) / 'exe').stat()
    root_final = (Path('/proc') / str(root_pid) / 'exe').stat()
    if ((content_final.st_dev,content_final.st_ino) != (exe.st_dev,exe.st_ino)
            or (root_final.st_dev,root_final.st_ino) != (exe.st_dev,exe.st_ino)):
        raise ValueError('process binary changed')
    if (installed.st_dev,installed.st_ino,installed.st_size,installed.st_mtime_ns,installed.st_ctime_ns) != (
            exe.st_dev,exe.st_ino,exe.st_size,exe.st_mtime_ns,exe.st_ctime_ns):
        raise ValueError('binary changed')
    binding = hashlib.sha256(json.dumps([root_pid,root['start'].decode('ascii'),uid,group_info.st_dev,group_info.st_ino,
                 exe.st_dev,exe.st_ino,root['net'],hashlib.sha256(xpi).hexdigest()],separators=(',',':')).encode()).hexdigest()
    return {'outcome':'FIREFOX_SCOPE_MATCHED','binding':binding}


def owned_home(token, uid):
    if os.geteuid() != 0 or re.fullmatch(r'[0-9a-f]{32}',token) is None or type(uid) is not int or uid <= 0:
        raise ValueError('scope')
    scope = Path('/run') / ('browser-scope-' + token)
    home = scope / 'browser-home'
    info = home.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700
            or os.path.realpath(home) != str(home)):
        raise ValueError('home')
    return home


def read_receipt(token, uid):
    home = owned_home(token,uid)
    raw, _ = read_owned(home/'firefox-session-receipt.json',uid,16384,0o600)
    data = json.loads(raw,object_pairs_hook=unique_pairs)
    if type(data) is not dict or data.get('schema') != 'firefox-browser-session-v1':
        raise ValueError('receipt')
    return {'outcome':'RECEIPT_READ','receipt':data}


def read_diagnostic(token,uid):
    home=owned_home(token,uid)
    files={'daemonEntered':('firefox-daemon-entered',b'DAEMON_ENTERED\n'),
           'daemonExec':('firefox-daemon-exec',b'DAEMON_EXEC_REQUESTED\n'),
           'pythonEntered':('firefox-python-entered',b'PYTHON_ENTERED\n'),
           'receiptWritten':('firefox-receipt-written',b'RECEIPT_WRITTEN\n')}
    markers={}
    for key,(name,expected) in files.items():
        try:raw,_=read_owned(home/name,uid,64,0o600)
        except FileNotFoundError:markers[key]='MISSING'
        except (OSError,ValueError):markers[key]='INVALID'
        else:markers[key]='PRESENT' if raw==expected else 'INVALID'
    try:
        raw,_=read_owned(home/'firefox-session-receipt.json',uid,16384,0o600)
        value=json.loads(raw,object_pairs_hook=unique_pairs)
        receipt='VALID' if type(value) is dict and value.get('schema')=='firefox-browser-session-v1' else 'INVALID'
    except FileNotFoundError:receipt='MISSING'
    except (OSError,ValueError,TypeError,UnicodeError):receipt='INVALID'
    return {'outcome':'DIAGNOSTIC_READ','markers':markers,'receipt':receipt}


def xpi_binding(token, uid):
    home = owned_home(token,uid)
    raw, info = read_owned(home/'approved.xpi',uid,131072,0o400)
    if not firefox_identity.approved_xpi(raw):
        raise ValueError('xpi')
    digest = hashlib.sha256(json.dumps([*info,hashlib.sha256(raw).hexdigest()],separators=(',',':')).encode()).hexdigest()
    return {'outcome':'XPI_BOUND','binding':digest}


def main(args):
    try:
        if len(args)==3 and args[0]=='--diagnostic':
            result = read_diagnostic(args[1],int(args[2]))
        elif len(args)==3 and args[0]=='--receipt':
            result = read_receipt(args[1],int(args[2]))
        elif len(args)==3 and args[0]=='--xpi':
            result = xpi_binding(args[1],int(args[2]))
        else:
            result = probe(args[0],int(args[1]),args[2]) if len(args)==3 else {'outcome':'UNAVAILABLE'}
    except (OSError,ValueError,TypeError,KeyError,IndexError,UnicodeError,subprocess.SubprocessError):
        result = {'outcome':'UNAVAILABLE','reason':'FIREFOX_SCOPE_UNAVAILABLE'}
    print(json.dumps(result,sort_keys=True,separators=(',',':')))
    return 0 if result['outcome'] in ('FIREFOX_SCOPE_MATCHED','XPI_BOUND','RECEIPT_READ','DIAGNOSTIC_READ') else 2


if __name__=='__main__':
    sys.exit(main(sys.argv[1:]))
