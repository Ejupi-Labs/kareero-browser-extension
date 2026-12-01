"""Draft Firefox-only runtime predicates; caller supplies bound observations.

These functions do not inspect a live process, launch a browser, or establish
that a content process hosts the listing. The future outer collector must bind
all samples to the owned cgroup, executable and process start tokens.
"""
import re
import hashlib
import os
from pathlib import Path
import stat
import subprocess


def package_metadata(status, version, architecture, owner_line, binary_path, verification_output):
    if (type(status) is not str or status != 'ii ' or type(version) is not str
            or type(architecture) is not str or architecture != 'arm64' or type(binary_path) is not str
            or not binary_path.startswith('/usr/lib/firefox/') or any(part in ('', '.', '..') for part in binary_path.split('/')[1:])
            or type(owner_line) is not str
            or owner_line != 'firefox: ' + binary_path or verification_output != b''):
        return False
    match = re.match(r'^([0-9]+)(?:[.][0-9]+)', version)
    return match is not None and int(match.group(1)) >= 161


EXPECTED_VERSION = '161.0+build1-0ubuntu0.24.04.1~mt1'
LOCALE_PATH = '/usr/lib/firefox/browser/defaults/preferences/syspref.js'
LOCALE_TARGET = '/etc/firefox/syspref.js'
LOCALE_SUFFIX = b'pref("intl.locale.requested","en_US");\n'
LOCALE_MD5 = '09e457e65435a1a043521f2bd19cd2a1'
LOCALE_SHA256 = '4f8e1d860c59299e44ca762d2380908c4b54aa576b5010ebb8cfe8c831948d0f'
PACKAGE_STAGES = frozenset(('PATH','METADATA','VERIFY','LOCALE_LINK','LOCALE_CONTENT','ELF_IDENTITY'))

class PackageUnavailable(ValueError):
    def __init__(self, stage):
        self.stage = stage if stage in PACKAGE_STAGES else 'UNKNOWN'
        super().__init__('package unavailable')


def package_verification(output):
    if output == b'':
        return 'DPKG_NO_REPORTED_DIFFERENCES'
    if type(output) is bytes and re.fullmatch(rb'[?.]{2}5[?.]{6}[ ]+c[ ]+/etc/firefox/syspref[.]js\n?', output):
        return 'DPKG_CONFFILE_DIFFERENCE'
    return None


def conffile_binding(contents, metadata, expected_sha=LOCALE_SHA256, expected_md5=LOCALE_MD5):
    if type(contents) is not bytes or type(metadata) is not bytes:
        return None
    rows={}
    for line in metadata.splitlines():
        match=re.fullmatch(rb'[ ]+(/[^ \t\r\n]+)[ ]+([0-9a-f]{32})(?:[ ]+(obsolete))?[ ]*',line)
        if not match or match.group(1) in rows:
            return None
        rows[match.group(1)]=(match.group(2).decode('ascii'),match.group(3))
    if rows.get(b'/etc/firefox/syspref.js') != (expected_md5,None):
        return None
    if contents.endswith(LOCALE_SUFFIX):
        original=contents[:-len(LOCALE_SUFFIX)]; result='LOCALE_APPEND_MATCHED'
    else:
        original=contents; result='LOCALE_ORIGINAL_MATCHED'
    if (len(original)!=163 or hashlib.sha256(original).hexdigest()!=expected_sha
            or hashlib.md5(original,usedforsecurity=False).hexdigest()!=expected_md5):
        return None
    return result


def verify_locale_link():
    path=Path(LOCALE_PATH)
    for parent in (path.parent,*path.parent.parents):
        item=parent.lstat()
        if not stat.S_ISDIR(item.st_mode) or item.st_uid!=0 or stat.S_IMODE(item.st_mode)&0o022:
            raise ValueError('package')
    before=path.lstat()
    if not stat.S_ISLNK(before.st_mode) or before.st_uid!=0 or before.st_nlink!=1 or os.readlink(path)!=LOCALE_TARGET:
        raise ValueError('package')
    after=path.lstat()
    identity=lambda value:(value.st_dev,value.st_ino,value.st_uid,value.st_nlink,value.st_mtime_ns,value.st_ctime_ns)
    if identity(before)!=identity(after):raise ValueError('package')
    return identity(after)


def _stage(name, fn):
    try:
        return fn()
    except (OSError,ValueError,UnicodeError,subprocess.SubprocessError) as exc:
        raise PackageUnavailable(name) from exc


def arm64_elf_header(header):
    return (type(header) is bytes and len(header) >= 20 and header[:4] == b'\x7fELF'
            and header[4] == 2 and header[5] == 1 and int.from_bytes(header[18:20], 'little') == 183)


def content_argv(args, expected_exe):
    if (type(args) is not tuple or not args or any(type(item) is not bytes or not item for item in args)
            or type(expected_exe) is not str):
        return False
    flattened = len(args) == 1 and b' ' in args[0]
    if flattened:
        raw = args[0]
        if (len(raw) > 65536 or any(c < 32 or c == 127 for c in raw)
                or b'  ' in raw or any(c in raw for c in (b'"', b"'", b'\\'))):
            return False
        tokens = raw.split(b' ')
        if any(not item for item in tokens) or tokens[0] != os.fsencode(expected_exe):
            return False
    else:
        tokens = args
    return (len(tokens) >= 3 and tokens[1] == b'-contentproc' and tokens.count(b'-contentproc') == 1
            and tokens[-1] == b'tab')


def additional_content_filter(root, content):
    if type(root) is not dict or type(content) is not dict or type(content.get('seccomp')) is not int or content['seccomp'] != 2:
        return False
    if type(root.get('seccomp')) is not int:
        return False
    if root['seccomp'] == 0:
        return True
    if root['seccomp'] != 2:
        return False
    first, after = root.get('filters'), content.get('filters')
    return type(first) is int and type(after) is int and 0 < first < after <= 1024


def content_candidate(root_pid, records, uid, expected_exe):
    """Return a sampled candidate PID, not a document or sandbox acceptance."""
    if (type(root_pid) is not int or type(uid) is not int or uid <= 0
            or type(records) is not dict or root_pid not in records or type(records[root_pid]) is not dict):
        return None
    root = records[root_pid]
    if root.get('exe') != expected_exe or root.get('uids') != (uid, uid, uid, uid):
        return None
    for pid, row in records.items():
        if (type(pid) is not int or type(row) is not dict or pid == root_pid or row.get('exe') != expected_exe
                or row.get('uids') != (uid, uid, uid, uid) or not additional_content_filter(root, row)):
            continue
        args = row.get('args')
        if not content_argv(args, expected_exe):
            continue
        current, seen = row.get('parent'), {pid}
        while type(current) is int and current != root_pid and current in records and current not in seen:
            seen.add(current)
            if type(records[current]) is not dict or records[current].get('uids') != (uid, uid, uid, uid):
                break
            current = records[current].get('parent')
        if current == root_pid:
            return pid
    return None


def protected_read(path, maximum, expected_mode=None):
    for component in (path.parent, *path.parent.parents):
        info = component.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o022:
            raise ValueError('package')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as leaf:
        before = os.fstat(leaf.fileno())
        if not (stat.S_ISREG(before.st_mode) and before.st_uid == 0 and before.st_nlink == 1
                and not stat.S_IMODE(before.st_mode) & 0o022 and 0 < before.st_size <= maximum
                and (expected_mode is None or stat.S_IMODE(before.st_mode)==expected_mode)):
            raise ValueError('package')
        data = leaf.read(maximum + 1)
        after = os.fstat(leaf.fileno())
        identity = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
        if len(data) != before.st_size or identity(before) != identity(after) or identity(before) != identity(path.lstat()):
            raise ValueError('package')
        return data


def inspect_package(binary_path):
    """Collect a private identity from the installed distro package; never publish paths."""
    def path_check():
        if type(binary_path) is not str or not binary_path.startswith('/usr/lib/firefox/'):
            raise ValueError('package')
        binary=Path(binary_path)
        if not binary.is_absolute() or os.path.realpath(binary)!=binary_path:
            raise ValueError('package')
        for component in (binary.parent,*binary.parent.parents):
            item=component.lstat()
            if not stat.S_ISDIR(item.st_mode) or item.st_uid!=0 or stat.S_IMODE(item.st_mode)&0o022:
                raise ValueError('package')
        return binary
    binary=_stage('PATH',path_check)
    def command(*args):
        result=subprocess.run(list(args),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,timeout=15,check=False)
        if result.returncode!=0 or len(result.stdout)>4096:raise ValueError('package')
        return result.stdout
    def metadata_check():
        meta=command('/usr/bin/dpkg-query','-W','-f=${db:Status-Abbrev}|${Version}|${Architecture}','firefox')
        status,version,architecture=meta.decode('ascii').split('|')
        owner=command('/usr/bin/dpkg-query','-S',binary_path).decode('utf-8').rstrip('\n')
        if version!=EXPECTED_VERSION or not package_metadata(status,version,architecture,owner,binary_path,b''):
            raise ValueError('package')
        return version,architecture
    version,architecture=_stage('METADATA',metadata_check)
    def verify_check():
        classification=package_verification(command('/usr/bin/dpkg','--verify-format=rpm','--verify','firefox'))
        if classification is None:raise ValueError('package')
        return classification
    verification=_stage('VERIFY',verify_check)
    link_before=_stage('LOCALE_LINK',verify_locale_link)
    def locale_check():
        contents=protected_read(Path(LOCALE_TARGET),65536,0o644)
        metadata=command('/usr/bin/dpkg-query','-W','-f=${Conffiles}','firefox')
        result=conffile_binding(contents,metadata)
        if result is None:raise ValueError('package')
        if verification=='DPKG_CONFFILE_DIFFERENCE' and result!='LOCALE_APPEND_MATCHED':raise ValueError('package')
        return result
    locale=_stage('LOCALE_CONTENT',locale_check)
    # Recheck the link after the target read, so a changed target cannot qualify.
    link_after=_stage('LOCALE_LINK',verify_locale_link)
    if link_before!=link_after:raise PackageUnavailable('LOCALE_LINK')
    def binary_check():
        fd=os.open(binary,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as leaf:
            before=os.fstat(leaf.fileno())
            if not (stat.S_ISREG(before.st_mode) and before.st_uid==0 and before.st_nlink==1
                    and not stat.S_IMODE(before.st_mode)&0o022 and 20<=before.st_size<=268435456):
                raise ValueError('package')
            header=leaf.read(64)
            if not arm64_elf_header(header):raise ValueError('package')
            digest=hashlib.sha256(header)
            while True:
                block=leaf.read(1048576)
                if not block:break
                digest.update(block)
            after=os.fstat(leaf.fileno())
            original=(before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)
            final=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)
            if original!=final or os.stat(binary)[:3]!=(before.st_mode,before.st_ino,before.st_dev):
                raise ValueError('package')
            return digest.hexdigest(),original
    digest,identity=_stage('ELF_IDENTITY',binary_check)
    return {'binaryPath':binary_path,'version':version,'architecture':architecture,'sha256':digest,
            'identity':identity,'packageVerification':verification,'localeVerification':locale}
