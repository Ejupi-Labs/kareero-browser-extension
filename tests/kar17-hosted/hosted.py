#!/usr/bin/env python3
"""One reviewed, disposable ARM64 Chrome/fixture attempt; never run unreviewed."""
import ast
import grp
import hashlib
import importlib.util
import io
import ipaddress
import json
import os
from pathlib import Path
import platform
import pwd
import re
import resource
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

BASE = Path(__file__).resolve().parent
PUBLIC_COMMIT = 'b9ec756f09201357e34e46bc7db50cf8129746f7'
PUBLIC_REPO = 'https://github.com/Ejupi-Labs/kareero-browser-extension.git'
CHROME_URL = 'https://dl.google.com/linux/chrome/deb/pool/main/g/google-chrome-stable/google-chrome-stable_158.0.8127.88-1_arm64.deb'
CHROME_SHA = '6c7439981240ba7fb05c3534b4aa3ea3104ce388f300c2bbdf66884f8c554098'
CHROME_SIZE = 142083448
MANIFEST_SHA = '8c4d8aa3a375e9d289aa7ae0a847f8cfe0eec0e7e3849b0e50bcd8cd944caad0'
PINS = {
    'fixture-owner.py': '8514aa625052891065fb9e7828abe949b8f232f8cae4f3f6367614ff84f5a22c',
    'relay.py': '99e42067d0fc4f53da993f2a93e2d4dcac0e8330debbd8109639b33cb8e27cd1',
    'browser-namespace.sh': 'eed7ac564726297c48d0d6d833afe4cdb3625bcf6ae0d8b2045ac0812c5f2fe8',
    'chrome-dbus-daemon.sh': 'bfcf390ff8c260a17db4fffa9ffedf8211a228fde3f3daceb9a52b3b81c0d57b',
    'browser-session.py': '76396a5036e0df5a813d6c528e059b3a76c749571dd215445ee695c3f7cd6964',
    'fixture-evidence.py': '667831c3444c197f0d8a81b2c71a8ba93e4b96b49394f077e630033276752c79',
    'package-evidence.py': '7a688753ec39ca091b4901b9895ffe1eebb038424b34ea9d40a2b211aba14499',
    'chrome-journey.py': '2dd636f4cbf869f9280d90cdd61ac6c27efcca31ef9670518bbdeaba29999987',
    'netns-forward.py': '6aa4863a59f23b08af0d4a69408d72e1c3265878afd4b36fa39fbee2d6d246c3',
    'scope-probe.py': '002b7a3b496a0cb6fa98022b80568e2b18aa64433ac303d118435077c12e6ab6',
    'extension-probe.py': '00df28303e9e4518a8833ebcfa56e4eb9a312839536efff694caaca88de2d23b',
    'cgroup-launch.sh': 'f5ee59242ddf05e1424ca0bab680935cb477240a330a4a3ec211e7905b7ee063',
}
PUBLIC_STAGES = {'PREFLIGHT', 'LOAD_UNPACKED', 'OWNED_LISTING', 'FIRST_TOOLBAR_OPEN',
                 'KEYBOARD_REOPEN_AND_READ', 'POINTER_READ_PREVIEW', 'COMPLETE'}
SESSION_REASONS = {'ACCOUNT_UNAVAILABLE', 'SCOPE_UNAVAILABLE', 'DBUS_UNAVAILABLE', 'NETWORK_SCOPE_UNAVAILABLE',
                   'MANIFEST_UNAVAILABLE', 'HOST_ABSENCE_UNAVAILABLE', 'XAUTH_UNAVAILABLE', 'DISPLAY_UNAVAILABLE',
                   'RELAY_LISTENER_UNAVAILABLE', 'FIXTURE_READER_CLEANUP_UNCONFIRMED', 'FIXTURE_READER_DEADLINE',
                   'FIXTURE_RECEIPT_UNAVAILABLE', 'FIXTURE_LISTING_UNAVAILABLE', 'CHROME_START_UNAVAILABLE',
                   'OUTER_SCOPE_ATTESTATION_UNAVAILABLE', 'DRIVER_RECEIPT_UNAVAILABLE', 'JOURNEY_INCOMPLETE',
                   'RENDERER_RECHECK_UNAVAILABLE', 'CHROME_PROCESS_EXITED', 'STARTUP_LOG_CAPTURE_UNAVAILABLE', 'OWNED_PROCESS_UNAVAILABLE', 'OWNED_PROCESS_CUSTODY_UNKNOWN',
                   'SCOPED_COMMAND_UNAVAILABLE', 'SESSION_UNAVAILABLE'}
DRIVER_REASONS = {'NONROOT_SCOPE_UNAVAILABLE', 'SCOPE_UNAVAILABLE', 'DISPLAY_SCOPE_UNAVAILABLE',
                  'SCOPED_FILE_UNAVAILABLE', 'INSTALLED_INPUT_UNAVAILABLE', 'NATIVE_INPUT_UNAVAILABLE',
                  'CHROME_IDENTITY_UNAVAILABLE', 'CHROME_IDENTITY_CHANGED', 'JOURNEY_DEADLINE',
                  'FOREGROUND_CHROME_UNAVAILABLE', 'ACCESSIBILITY_TREE_UNAVAILABLE', 'ACCESSIBILITY_BUS_UNAVAILABLE',
                  'CHROME_ACCESSIBILITY_UNAVAILABLE', 'CHROME_ACCESSIBILITY_AMBIGUOUS', 'ACCESSIBILITY_GEOMETRY_UNAVAILABLE',
                  'POST_KEY_BINDING_CHANGED', 'POST_KEY_BINDING_UNAVAILABLE', 'POST_KEY_FOCUS_UNAVAILABLE',
    'NAMED_KEY_FOCUS_UNAVAILABLE', 'INSTALL_CONTROL_UNAVAILABLE', 'INSTALL_CONTROL_AMBIGUOUS',
                  'ADDRESS_BAR_FOCUS_UNAVAILABLE', 'DEVELOPER_MODE_CONTROL_UNAVAILABLE', 'FOLDER_CHOOSER_UNAVAILABLE',
                  'FOLDER_CHOOSER_BINDING_CHANGED', 'FOLDER_FOREIGN_WINDOW','FOLDER_FOREIGN_OWNER','FOLDER_REBIND_UNAVAILABLE', 'FOLDER_PARENT_RETURN_UNAVAILABLE', 'POST_INSTALL_PARENT_UNAVAILABLE', 'POST_INSTALL_FOREIGN_WINDOW', 'POST_INSTALL_FOREIGN_OWNER', 'PIN_DETAILS_UNAVAILABLE', 'PIN_DETAILS_CHANGED', 'PIN_EXTENSION_UNAVAILABLE', 'PIN_CONTROL_UNAVAILABLE', 'PIN_CONTROL_CHANGED', 'PIN_FOCUS_UNAVAILABLE', 'PIN_NOT_CONFIRMED', 'PINNED_TOOLBAR_BINDING_UNAVAILABLE', 'PREEXISTING_EXTENSION_UNAVAILABLE', 'INSTALLED_ID_AMBIGUOUS', 'INSTALLED_ID_UNAVAILABLE',
                  'TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE', 'OWNED_LISTING_UNAVAILABLE', 'INITIAL_POPUP_UNAVAILABLE',
                  'EXPLICIT_LINUX_SCOPE_REQUIRED', 'FOREGROUND_CHROME_CHANGED', 'NAMED_ACTION_BINDING_UNAVAILABLE',
                  'NATIVE_GEOMETRY_UNAVAILABLE', 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE',
    'POINTER_TARGET_CHANGED','POINTER_POSITION_UNAVAILABLE','POINTER_TARGET_DISABLED','POINTER_GEOMETRY_UNAVAILABLE','POINTER_TARGET_OUTSIDE_CLIENT','POINTER_HIT_TEST_UNAVAILABLE','POINTER_MENU_TRIGGER_UNAVAILABLE','POINTER_PRIMARY_UNAVAILABLE','POINTER_READ_UNAVAILABLE',
                  'BROWSER_RETURN_UNAVAILABLE', 'PREVIEW_FIELDS_UNAVAILABLE', 'HOSTED_INTERACTION_UNAVAILABLE'}
FIXTURE_REASONS = {'FIXTURE_SOURCE_MISMATCH', 'FIXTURE_PARENT_UNAVAILABLE', 'DOCKER_UNAVAILABLE',
                   'FIXTURE_IMAGE_UNAVAILABLE', 'FIXTURE_IMAGE_MISMATCH', 'FIXTURE_INITIAL_INVENTORY_UNAVAILABLE',
                   'FIXTURE_INITIAL_INVENTORY_CONFLICT', 'FIXTURE_DATABASE_START_UNAVAILABLE',
                   'FIXTURE_ROLE_UNAVAILABLE', 'FIXTURE_APP_ROLE_UNAVAILABLE', 'FIXTURE_APP_ROLE_MISMATCH',
                   'FIXTURE_SQL_READ_UNAVAILABLE', 'FIXTURE_SQL_READ_MISMATCH',
                   'FIXTURE_DATABASE_BINDING_UNAVAILABLE', 'FIXTURE_DATABASE_BINDING_CHANGED',
                   'FIXTURE_INITIALIZE_UNAVAILABLE', 'FIXTURE_SEED_UNAVAILABLE',
                   'FIXTURE_SERVICE_UNAVAILABLE', 'FIXTURE_GATEWAY_UNAVAILABLE', 'FIXTURE_GATEWAY_MISMATCH',
                   'FIXTURE_GATEWAY_ENDPOINT_MISMATCH', 'FIXTURE_GATEWAY_ROUTE_UNAVAILABLE',
                   'FIXTURE_SCOPE_MISMATCH', 'FIXTURE_INVENTORY_UNAVAILABLE', 'FIXTURE_INVENTORY_MISMATCH'}


POINTER_FACTS = {'pointerMenuTrigger': 'OWNED_EXTENSIONS_RETURN_DISPATCHED', 'pointerMenuPrimary': 'OWNED_MENU_PRIMARY_CLICK_RETURNED', 'pointerPopup': 'INSTALLED_POPUP_BOUND', 'pointerInitial': 'EMPTY_OBSERVED', 'pointerRead': 'OWNED_READ_CLICK_RETURNED', 'pointerPreview': 'SYNTHETIC_PROVENANCE_FIELDS_OBSERVED', 'pointerEscape': 'LISTING_CONTEXT_OBSERVED'}

class Stop(Exception):
    def __init__(self, stage, *, unknown=False):
        super().__init__(stage)
        self.stage, self.unknown = stage, unknown


def need(condition, stage, *, unknown=False):
    if not condition:
        raise Stop(stage, unknown=unknown)


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as leaf:
        while chunk := leaf.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def pinned_inputs():
    for leaf, digest in PINS.items():
        path = BASE / leaf
        item = path.lstat()
        need(stat.S_ISREG(item.st_mode) and not path.is_symlink() and file_hash(path) == digest,
             'SOURCE_PIN_MISMATCH')
    tree = ast.parse((BASE / 'chrome-journey.py').read_bytes())
    values = [ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == 'MANIFEST_SHA' for target in node.targets)]
    need(values == [MANIFEST_SHA], 'DRIVER_MANIFEST_PIN_MISMATCH')


def run(args, stage, *, timeout=60, cwd=None, input_bytes=None, output=False, privileged=False,
        accepted=(0,), with_status=False):
    command = list(args)
    if privileged:
        command = ['/usr/bin/sudo', '-n', '/usr/bin/timeout', '--signal=TERM', '--kill-after=5s',
                   str(max(1, timeout - 7)) + 's', *command]
    with tempfile.TemporaryFile() as result:
        try:
            def bound_output():
                resource.setrlimit(resource.RLIMIT_FSIZE, (65536, 65536))
            child = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
                                     stdout=result if output else subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     close_fds=True, start_new_session=True, preexec_fn=bound_output if output else None)
            try:
                child.communicate(input=input_bytes, timeout=timeout)
            except subprocess.TimeoutExpired:
                if not privileged:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                        child.wait(timeout=3)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                raise Stop(stage, unknown=True)
        except OSError:
            raise Stop(stage)
        need(child.returncode in accepted, stage, unknown=privileged and child.returncode in (124, 137))
        if not output:
            return (child.returncode, b'') if with_status else b''
        need(result.tell() <= 65536, stage)
        result.seek(0)
        data = result.read(65537)
        return (child.returncode, data) if with_status else data


def prepare_public_source(work):
    source = work / 'public-source'
    run(['/usr/bin/git', 'clone', '--no-checkout', PUBLIC_REPO, str(source)], 'PUBLIC_SOURCE_UNAVAILABLE', timeout=180)
    run(['/usr/bin/git', '-C', str(source), 'fetch', '--depth=1', 'origin', PUBLIC_COMMIT], 'PUBLIC_SOURCE_UNAVAILABLE', timeout=180)
    run(['/usr/bin/git', '-C', str(source), '-c', 'core.hooksPath=/dev/null', 'checkout', '--detach', PUBLIC_COMMIT],
        'PUBLIC_SOURCE_UNAVAILABLE', timeout=30)
    head = run(['/usr/bin/git', '-C', str(source), 'rev-parse', 'HEAD'], 'PUBLIC_SOURCE_UNAVAILABLE', output=True).strip()
    status = run(['/usr/bin/git', '-C', str(source), 'status', '--porcelain', '--untracked-files=all'],
                 'PUBLIC_SOURCE_UNAVAILABLE', output=True)
    need(head == PUBLIC_COMMIT.encode() and not status, 'PUBLIC_SOURCE_MISMATCH')
    out = work / 'packages'
    out.mkdir(mode=0o700)
    run(['/usr/bin/pwsh', '-NoLogo', '-NoProfile', '-File', str(source / 'tools/package.ps1'),
         '-OutputDirectory', str(out)], 'PACKAGE_BUILD_UNAVAILABLE', timeout=60)
    evidence = run([sys.executable, '-I', '-B', str(BASE / 'package-evidence.py'), 'chromium'],
                   'PACKAGE_EVIDENCE_UNAVAILABLE', cwd=out, output=True)
    try:
        data = json.loads(evidence)
    except ValueError:
        raise Stop('PACKAGE_EVIDENCE_UNAVAILABLE')
    need(data.get('outcome') == 'APPROVED_ARCHIVE' and data.get('engine') == 'chromium'
         and data.get('sha256') == '5b74fa8bea1c229638055d4232198e1a3f93e013841e6b1f70285c7ee5f15a02',
         'PACKAGE_EVIDENCE_MISMATCH')
    archive = (out / 'approved-kareero-chromium.zip').read_bytes()
    need(hashlib.sha256(archive).hexdigest() == data['sha256'], 'PACKAGE_EVIDENCE_MISMATCH')
    names = ['manifest.json', 'popup.html', 'popup.css', 'popup.mjs', 'listing.mjs',
             'icons/kareero-16.png', 'icons/kareero-32.png', 'icons/kareero-48.png', 'icons/NOTICE.md']
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        need(bundle.namelist() == names, 'PACKAGE_EVIDENCE_MISMATCH')
        leaves = {name: bundle.read(name) for name in names}
    need(hashlib.sha256(leaves['manifest.json']).hexdigest() == MANIFEST_SHA, 'PACKAGE_EVIDENCE_MISMATCH')
    return leaves


def install_chrome(work):
    deb = work / 'chrome-arm64.deb'
    run(['/usr/bin/curl', '--fail', '--silent', '--noproxy', '*', '--proto', '=https', '--max-time', '300',
         '--max-filesize', str(CHROME_SIZE), '--output', str(deb), CHROME_URL], 'CHROME_DOWNLOAD_UNAVAILABLE', timeout=310)
    item = deb.lstat()
    need(stat.S_ISREG(item.st_mode) and item.st_size == CHROME_SIZE and file_hash(deb) == CHROME_SHA,
         'CHROME_PACKAGE_MISMATCH')
    metadata = run(['/usr/bin/dpkg-deb', '-f', str(deb), 'Package', 'Version', 'Architecture'],
                   'CHROME_PACKAGE_MISMATCH', output=True)
    need(b'google-chrome-stable' in metadata and b'158.0.8127.88-1' in metadata and b'arm64' in metadata,
         'CHROME_PACKAGE_MISMATCH')
    unpacked = work / 'chrome-unpacked'
    unpacked.mkdir(mode=0o700)
    run(['/usr/bin/dpkg-deb', '-x', str(deb), str(unpacked)], 'CHROME_PACKAGE_MISMATCH', timeout=60)
    run(['/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive', '/usr/bin/apt-get', '-qq', 'update'],
        'APT_UNAVAILABLE', privileged=True, timeout=420)
    run(['/usr/bin/env', 'DEBIAN_FRONTEND=noninteractive', '/usr/bin/apt-get', '-y', '--no-install-recommends',
         'install', str(deb), 'xvfb', 'xauth', 'x11-utils', 'xdotool', 'openbox', 'python3-gi',
         'gir1.2-atspi-2.0', 'at-spi2-core', 'dbus-x11', 'iproute2', 'libgtk-4-1'], 'APT_UNAVAILABLE', privileged=True, timeout=600)
    version = run(['/usr/bin/dpkg-query', '-W', '-f=${Version}|${Architecture}', 'google-chrome-stable'],
                  'CHROME_INSTALL_UNAVAILABLE', output=True)
    binary = Path('/opt/google/chrome/chrome')
    info = binary.stat()
    need(version == b'158.0.8127.88-1|arm64' and info.st_uid == 0 and not stat.S_IMODE(info.st_mode) & 0o022
         and file_hash(binary) == file_hash(unpacked / 'opt/google/chrome/chrome'), 'CHROME_INSTALL_MISMATCH')


def cgroup_empty(path, identity):
    info = path.lstat()
    need(stat.S_ISDIR(info.st_mode) and (info.st_dev, info.st_ino) == identity, 'CGROUP_IDENTITY_UNAVAILABLE', unknown=True)
    values = dict(line.split() for line in (path / 'cgroup.events').read_text(encoding='ascii').splitlines())
    return values.get('populated') == '0'


def uid_result(uid):
    try:
        code, output = run(['/usr/bin/python3', '-B', str(BASE / 'scope-probe.py'), '--uid-empty', str(uid)],
                           'UID_SCAN_UNAVAILABLE', privileged=True, output=True, timeout=15,
                           accepted=(0, 1, 2), with_status=True)
        data = json.loads(output)
        expected = {0: 'UID_EMPTY', 1: 'UID_PRESENT', 2: 'UID_SCAN_UNAVAILABLE'}
        if type(data) is dict and data == {'outcome': expected[code]}:
            return expected[code]
    except (Stop, ValueError, UnicodeError, KeyError, TypeError):
        pass
    return 'UID_SCAN_UNAVAILABLE'


def uid_empty(uid):
    return uid_result(uid) == 'UID_EMPTY'


def select_unused_uid():
    # Fixed high IDs avoid the system allocation pool used by container images.
    for candidate in range(420000, 420016):
        code, output = run(['/usr/bin/getent', 'passwd', str(candidate)], 'ACCOUNT_NSS_UNAVAILABLE',
                           output=True, timeout=10, accepted=(0, 2), with_status=True)
        if code == 0:
            need(bool(output.strip()), 'ACCOUNT_NSS_UNAVAILABLE', unknown=True)
            continue
        need(not output.strip(), 'ACCOUNT_NSS_UNAVAILABLE', unknown=True)
        try:
            pwd.getpwuid(candidate)
        except KeyError:
            pass
        else:
            continue
        state = uid_result(candidate)
        if state == 'UID_EMPTY':
            return candidate
        need(state == 'UID_PRESENT', 'ACCOUNT_UID_SCAN_UNAVAILABLE', unknown=True)
    raise Stop('ACCOUNT_UID_POOL_EXHAUSTED')


def extension_binding(token, uid, gid):
    code, output = run(['/usr/bin/python3', '-B', str(BASE / 'extension-probe.py'), token, str(uid), str(gid)],
                       'EXTENSION_CUSTODY_UNAVAILABLE', privileged=True, output=True, timeout=15,
                       accepted=(0, 1), with_status=True)
    try:
        result = json.loads(output)
    except (ValueError, UnicodeError):
        raise Stop('EXTENSION_CUSTODY_UNAVAILABLE')
    reasons = {'SCOPE', 'DIRECTORY', 'MEMBERSHIP', 'LEAF_METADATA', 'LEAF_CONTENT', 'IO_OR_INVALID'}
    if (code == 1 and type(result) is dict and set(result) == {'outcome', 'reason'}
            and result['outcome'] == 'UNAVAILABLE' and type(result['reason']) is str and result['reason'] in reasons):
        raise Stop('EXTENSION_' + result['reason'] + '_UNAVAILABLE')
    need(code == 0 and isinstance(result, dict) and set(result) == {'outcome', 'binding'} and result['outcome'] == 'PACKAGE_BOUND'
         and isinstance(result['binding'], str) and re.fullmatch(r'[0-9a-f]{64}', result['binding']) is not None,
         'EXTENSION_CUSTODY_UNAVAILABLE')
    return result['binding']


def gateway_reachable(endpoint):
    try:
        address = ipaddress.IPv4Address(endpoint['address'])
        router = ipaddress.IPv4Address(endpoint['router'])
        subnet = ipaddress.IPv4Network(endpoint['subnet'], strict=True)
        private = tuple(ipaddress.IPv4Network(value) for value in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
        if (not any(subnet.subnet_of(block) for block in private) or address not in subnet or router not in subnet
                or address in (router, subnet.network_address, subnet.broadcast_address)):
            return False
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
            connection.settimeout(3)
            connection.connect((endpoint['address'], 8080))
            return (connection.getpeername() == (endpoint['address'], 8080)
                    and connection.getsockname()[0] == endpoint['router'])
    except (OSError, KeyError, TypeError, ValueError):
        return False


def fixture_rebind_failure(fixture, unavailable_type):
    try:
        return None if fixture.snapshot() == fixture.inventory else 'FIXTURE_REBIND_UNAVAILABLE'
    except unavailable_type as exc:
        return exc.stage if exc.stage in FIXTURE_REASONS else 'FIXTURE_REBIND_UNAVAILABLE'
    except Exception:
        return 'FIXTURE_REBIND_UNAVAILABLE'


def preinput_gate(fixture, unavailable_type, write_marker):
    failure = fixture_rebind_failure(fixture, unavailable_type)
    if failure is not None:
        return failure
    try:
        write_marker()
    except Exception:
        return 'ATTESTATION_UNAVAILABLE'
    return None


def scope_result(code, result, phase, previous):
    if (code != 0 or phase not in ('pre', 'post') or type(result) is not dict
            or set(result) != {'outcome', 'binding'} or result['outcome'] != 'OWNED_CHROME_DISPLAY_RENDERER_MATCHED'
            or type(result['binding']) is not str or re.fullmatch(r'[0-9a-f]{64}', result['binding']) is None):
        return 'UNAVAILABLE'
    if phase == 'post' and result['binding'] != previous:
        return 'CHANGED'
    return 'MATCHED'


def write_attestation(scope, gid, phase='pre'):
    need(phase in ('pre', 'post'), 'ATTESTATION_UNAVAILABLE')
    marker = scope / ('outer-attestation' if phase == 'pre' else 'outer-attestation-after')
    fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o640)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(b'OWNER_SCOPE_VERIFIED\n')
    os.chmod(marker, 0o640)
    bound = marker.lstat()
    need(stat.S_ISREG(bound.st_mode) and bound.st_uid == os.geteuid()
         and bound.st_gid == gid and bound.st_nlink == 1, 'ATTESTATION_UNAVAILABLE')


WRAPPER_STAGES = ('CGROUP_VALIDATE', 'CGROUP_JOIN', 'NAMESPACE_CREATE', 'NAMESPACE_VALIDATE',
                  'ACCOUNT_BIND', 'MOUNT_PRIVATE', 'RUN_MOUNT', 'TEMP_MASKS', 'PROC_MOUNT',
                  'LOOPBACK', 'FORWARDING', 'WORKDIR', 'ACCOUNT_DROP', 'DBUS_START', 'PYTHON_START')


def wrapper_exit(code):
    if code == 0: return 'EXIT_ZERO'
    if code == 1: return 'EXIT_ONE'
    if code in (20, 21, 22, 23): return 'EXIT_GUARD'
    if code in (124, 137): return 'EXIT_TIMEOUT_OR_KILLED'
    if code < 0: return 'EXIT_SIGNALLED'
    return 'EXIT_OTHER'


def parse_wrapper_output(raw):
    if len(raw) > 65536:
        return 'NOT_OBSERVED', 'SESSION_RECEIPT_OVERSIZE', None, None
    success = {'ALREADY_DISABLED', 'CHANGED_TO_DISABLED'}
    failure = {'NAMESPACE_NOT_DISTINCT', 'TOPOLOGY_UNAVAILABLE', 'READ_INVALID',
               'NAMESPACE_CHANGED', 'POST_NOT_ZERO', 'UNAVAILABLE'}
    lines = raw.splitlines()
    count = 0
    forwarding = None
    index = 0
    while index < len(lines):
        line = lines[index]
        if count < len(WRAPPER_STAGES) and line == ('KAR17_STAGE:' + WRAPPER_STAGES[count]).encode('ascii'):
            if WRAPPER_STAGES[count] == 'WORKDIR' and forwarding not in success:
                break
            count += 1
            index += 1
            continue
        if (count and WRAPPER_STAGES[count - 1] == 'FORWARDING' and forwarding is None
                and line.startswith(b'KAR17_FORWARD:')):
            try:
                candidate = line[len(b'KAR17_FORWARD:'):].decode('ascii')
            except UnicodeError:
                break
            if candidate not in success | failure:
                break
            forwarding = candidate
            index += 1
            continue
        break
    stage = WRAPPER_STAGES[count - 1] if count else 'NOT_OBSERVED'
    rest = lines[index:]
    if not rest:
        if forwarding in failure:
            return stage, 'PRIVATE_FORWARDING_' + forwarding, None, forwarding
        return stage, 'SESSION_RECEIPT_MISSING', None, forwarding
    if count != len(WRAPPER_STAGES) or len(rest) != 1:
        return stage, 'SESSION_RECEIPT_MALFORMED', None, forwarding
    try:
        data = json.loads(rest[0])
    except (ValueError, UnicodeError):
        return stage, 'SESSION_RECEIPT_MALFORMED', None, forwarding
    if type(data) is not dict or data.get('schema') != 'kar17-chrome-session-v1':
        return stage, 'SESSION_RECEIPT_MALFORMED', None, forwarding
    return stage, None, data, forwarding


def host_network_state():
    first = os.stat('/proc/self/ns/net')
    value = Path('/proc/sys/net/ipv4/ip_forward').read_bytes()
    second = os.stat('/proc/self/ns/net')
    if (first.st_dev, first.st_ino) != (second.st_dev, second.st_ino) or value not in (b'0\n', b'1\n'):
        raise ValueError('host network')
    return (first.st_dev, first.st_ino, value[:1].decode('ascii'))


def renderer_observation(code, result):
    if code != 2 or type(result) is not dict or result.get('outcome') != 'UNAVAILABLE':
        return {}
    reason = result.get('reason')
    if reason == 'RENDERER_NO_CANDIDATE':
        child = result.get('chromeChildObservation')
        if (set(result) == {'outcome', 'reason', 'chromeChildObservation'}
                and child in ('NO_BOUND_CHROME_CHILD', 'CHROME_CHILD_WITHOUT_RENDERER_MARKER',
                              'ZYGOTE_WITHOUT_RENDERER_MARKER', 'RENDERER_MARKER_PRESENT_UNRECOGNIZED')):
            return {'rendererObservation': reason, 'chromeChildObservation': child}
    elif (set(result) == {'outcome', 'reason'}
          and reason in ('RENDERER_ROOT_IDENTITY_UNAVAILABLE', 'RENDERER_ANCESTRY_UNAVAILABLE',
                         'RENDERER_PID_NAMESPACE_UNAVAILABLE', 'RENDERER_SECCOMP_NOT_2',
                         'RENDERER_SECCOMP_UNAVAILABLE')):
        return {'rendererObservation': reason}
    return {}


POINTER_PREVIEW_FIELDS=('previewObservation','previewReady','excerptObservation','excerptEvidence','excerptMatchObservation','previewScroll','previewBeforeScroll','previewAfterScroll','previewCumulative','previewScrollMethods','previewScrollMovement','previewScrollAttempt','previewScrollPhase','previewKeyScroll','postKeyBinding','postKeyFocus','previewPointer','previewScrollFailure','excerptBeforeScroll','excerptAfterScroll','keyScope','postKeyDrift')

KEYBOARD_READ_FIELDS=('readFocusDiagnostic','readSampleProbe','keyboardPreviewObservation','keyboardPreviewBefore','keyboardExcerptObservation','keyboardExcerptEvidence','keyboardPreviewCumulative','keyboardPreviewReady','keyboardScrollEvidence','keyboardPreviewMode',)

KEYBOARD_PROGRESS=('FIRST_MENU_RETURNED','FIRST_ACTION_RETURNED','FIRST_POPUP_BOUND','FIRST_EMPTY_OBSERVED',
                   'FIRST_ESCAPE_RETURNED','FIRST_LISTING_REBOUND','SECOND_MENU_RETURNED','SECOND_ACTION_RETURNED',
                   'SECOND_POPUP_BOUND','READ_FOCUS_OBSERVED','READ_ENTER_RETURNED','PREVIEW_OBSERVED',
                   'SECOND_ESCAPE_RETURNED','SECOND_LISTING_REBOUND')


def project_read_probe(value,progress,stage):
    probe=value.get('readSampleProbe')
    phases=('INITIAL_SCOPE','TARGET_SEARCH','TARGET_IDENTITY','TARGET_GEOMETRY','TARGET_BINDING',
            'FOCUS_ENUMERATION','FOCUS_PATH','FOCUS_STATE','FOCUS_RECHECK','SCOPE_RECHECK','TARGET_RECHECK')
    issues=('UPWARD_PATH_UNAVAILABLE','UPWARD_PATH_SHORT','INCOMING_PATH_MISMATCH','TARGET_ALIAS_CHANGED',
            'FOCUS_ALIAS_CHANGED','TARGET_NOT_ENUMERATED','TARGET_PATH_CHANGED','MEMBERSHIP_UNAVAILABLE','MEMBERSHIP_MISMATCH')
    if (value.get('outcome')!='INCOMPLETE' or stage!='KEYBOARD_REOPEN_AND_READ'
            or progress!=list(KEYBOARD_PROGRESS[:9]) or value.get('toolbarStep')!='POPUP_READ_FOCUS'
            or value.get('reason')!='POPUP_DOCUMENT_FOCUS_UNAVAILABLE' or 'readFocusDiagnostic' in value
            or type(probe) is not dict or set(probe) not in ({'lastPhase'},{'lastPhase','pathIssue'},{'lastPhase','pathIssue','pathDetail'})
            or type(probe['lastPhase']) is not str or probe['lastPhase'] not in phases):return None
    if 'pathIssue' in probe and (probe['lastPhase']!='FOCUS_PATH' or type(probe['pathIssue']) is not str or probe['pathIssue'] not in issues):return None
    if 'pathDetail' in probe:
        detail=probe['pathDetail']
        if (probe.get('pathIssue')!='INCOMING_PATH_MISMATCH' or type(detail) is not dict
                or set(detail)!={'subject','document','divergence'}
                or any(type(detail[key]) is not str for key in ('subject','document','divergence'))
                or detail['subject'] not in ('READ_TARGET','OTHER_FOCUSED')
                or detail['document'] not in ('POPUP','LISTING','UNKNOWN')
                or detail['divergence'] not in ('ABOVE_DOCUMENT','LOCAL_CHAIN','UNKNOWN')
                or ((detail['document']=='UNKNOWN') != (detail['divergence']=='UNKNOWN'))):return None
    return dict(probe)


def project_keyboard_progress(value,stage):
    progress=value.get('keyboardProgress')
    if value.get('keyboardMethod')!='UNPINNED_EXTENSIONS_MENU' or type(progress) is not list:return None
    n=len(progress)
    if n>len(KEYBOARD_PROGRESS) or progress!=list(KEYBOARD_PROGRESS[:n]):return None
    if 'readSampleProbe' in value and n>=10:return None
    if not ((stage=='FIRST_TOOLBAR_OPEN' and n<=6) or (stage=='KEYBOARD_REOPEN_AND_READ' and 6<=n<=13)
            or (stage=='COMPLETE' and n==14)):return None
    checks=((4,'initialPreview','EMPTY_OBSERVED'),(6,'firstEscape','LISTING_CONTEXT_OBSERVED'),
            (9,'keyboardOpen','NAMED_ACTION_AND_POPUP_OBSERVED'),(9,'keyboardRoute','EXTENSIONS_MENU_TWICE'),
            (10,'readFocus','NAMED_FOCUS_OBSERVED'),(11,'readEnter','NATIVE_DISPATCH_RETURNED'),
            (12,'preview','SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'),(14,'secondEscape','LISTING_CONTEXT_OBSERVED'))
    if any((value.get(k)==v)!=(n>=minimum) for minimum,k,v in checks):return None
    if any(k in value for k in (*POINTER_FACTS,*POINTER_PREVIEW_FIELDS,'toolbarSetup','toolbarPinBefore','toolbarPinAction','toolbarPinAfter')):return None
    event=value.get('keyboardFocusEvent');match=value.get('keyboardFocusMatch')
    if event is not None and (type(event) is not str or event not in ('LISTENER_UNAVAILABLE','PREARM_UNAVAILABLE','ARMED_NO_TARGET','TARGET_OBSERVED','COMPETING_FOCUS_UNQUALIFIED','LISTING_EVENT_QUALIFIED','FOREIGN_OR_UNKNOWN','OVERRUN','CONFLICT','CLEANUP_UNCONFIRMED')):return None
    if (match=='LISTING_EVENT') != (event=='LISTING_EVENT_QUALIFIED'):return None
    if match=='PENDING_EVENT' and event!='ARMED_NO_TARGET':return None
    if match in ('LISTING_EVENT','PENDING_EVENT'):
        traversal=project_keyboard_traversal(value.get('keyboardTraversal'),progress)
        if traversal is None or project_keyboard_focus(match,traversal,event) is None:return None
    preview_keys=('keyboardPreviewObservation','keyboardPreviewBefore','keyboardExcerptObservation','keyboardExcerptEvidence','keyboardPreviewCumulative','keyboardPreviewReady','keyboardScrollEvidence','keyboardPreviewMode')
    if n<11 and any(k in value for k in preview_keys):return None
    if n<12 and 'keyboardPreviewMode' in value:return None
    if n>=10 and value.get('reason')=='NAMED_KEY_FOCUS_UNAVAILABLE':return None
    if 'readFocusDiagnostic' in value and project_read_focus(value['readFocusDiagnostic'],progress,stage) is None:return None
    if n>=10 and project_read_focus(value.get('readFocusDiagnostic'),progress,stage) is None:return None
    if n>=12 and not keyboard_preview_qualified(value):return None
    return list(progress)


def project_read_focus(value,progress,stage):
    fields={'phase','tabReturned','candidate','state','focus'}
    outside_fields={'outsideScope','outsideAction','popupFocus'}
    if type(value) is not dict or set(value) not in (fields,fields|outside_fields) or type(progress) is not list:return None
    phase=value['phase'];count=value['tabReturned'];candidate=value['candidate'];state=value['state'];focus=value['focus'];n=len(progress)
    if stage not in ('KEYBOARD_REOPEN_AND_READ','COMPLETE') or n<9:return None
    if type(count) is not int or not 0<=count<=22 or phase not in ('SAMPLE','TAB_ENTERED','TAB_RETURNED','TARGET_FOCUSED','RETURN_ENTERED','RETURN_RETURNED'):return None
    if candidate not in ('ZERO','ONE','MULTIPLE') or state not in ('NOT_SAMPLED','ENABLED','DISABLED','UNAVAILABLE','GEOMETRY_UNAVAILABLE','MARKER_UNAVAILABLE') or focus not in ('NOT_SAMPLED','TARGET','TARGET_CHAIN','OTHER_POPUP','OTHER_POPUP_CHAIN','POPUP_CONFLICT','NONE','AMBIGUOUS','OUTSIDE','LISTING_POPUP_SAFE'):return None
    if outside_fields<=set(value):
        if (candidate!='ONE' or state!='ENABLED' or focus not in ('OUTSIDE','POPUP_CONFLICT','LISTING_POPUP_SAFE')
                or value['outsideScope'] not in ('LISTING','CHROME','MIXED','UNKNOWN')
                or value['outsideAction'] not in ('NO_ACTION','ACTION','UNKNOWN')
                or value['popupFocus'] not in ('PRESENT','NONE')):return None
        if value['popupFocus']=='NONE' and focus!='OUTSIDE':return None
    elif focus=='LISTING_POPUP_SAFE':return None
    if focus=='LISTING_POPUP_SAFE' and (value['outsideScope'],value['outsideAction'],value['popupFocus'])!=('LISTING','NO_ACTION','PRESENT'):return None
    if focus=='LISTING_POPUP_SAFE' and ((phase=='TAB_ENTERED' and count!=0) or (phase=='TAB_RETURNED' and count!=1)):return None
    if candidate!='ONE' and (state!='NOT_SAMPLED' or focus!='NOT_SAMPLED'):return None
    if state!='ENABLED' and focus!='NOT_SAMPLED':return None
    if phase in ('TAB_ENTERED','TAB_RETURNED') and (candidate!='ONE' or state!='ENABLED' or focus not in ('OTHER_POPUP','OTHER_POPUP_CHAIN','LISTING_POPUP_SAFE') or (phase=='TAB_RETURNED' and count==0) or (phase=='TAB_ENTERED' and count>=22)):return None
    if phase in ('TARGET_FOCUSED','RETURN_ENTERED','RETURN_RETURNED') and (candidate!='ONE' or state!='ENABLED' or focus not in ('TARGET','TARGET_CHAIN')):return None
    if (n>=11)!=(phase=='RETURN_RETURNED'):return None
    if n==10 and phase not in ('TARGET_FOCUSED','RETURN_ENTERED'):return None
    if n==9 and phase in ('TARGET_FOCUSED','RETURN_ENTERED','RETURN_RETURNED'):return None
    return dict(value)


def keyboard_preview_qualified(value):
    fields={'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
    if value.get('keyboardPreviewReady')!='READY_OBSERVED' or value.get('keyboardPreviewMode') not in ('NO_SCROLL','PAGE_DOWN'):return False
    current=project_preview_observation(value.get('keyboardPreviewObservation'))
    excerpt=project_excerpt_observation(value.get('keyboardExcerptEvidence'))
    current_excerpt=project_excerpt_observation(value.get('keyboardExcerptObservation'))
    cumulative=value.get('keyboardPreviewCumulative')
    if (current is None or current['binding']!='MATCHED' or current['status'] not in ('READY','NONE_OBSERVED') or excerpt is None or current_excerpt!=excerpt
            or current['excerpt']!='OBSERVED'
            or (excerpt['paragraph'],excerpt['geometry'],excerpt['content'])!=('SHOWING','CONTAINED','EXACT_MATCH')
            or type(cumulative) is not dict or set(cumulative)!=fields or any(cumulative[k]!='OBSERVED' for k in fields)):return False
    if any(k in value for k in ('previewPointer','previewScrollMethods','pointerRead','pointerPreview','pointerPopup')):return False
    if value['keyboardPreviewMode']=='NO_SCROLL':
        return current['status']=='READY' and all(current[k]=='OBSERVED' for k in fields) and 'keyboardScrollEvidence' not in value and 'keyboardPreviewBefore' not in value
    before=project_preview_observation(value.get('keyboardPreviewBefore'));scroll=value.get('keyboardScrollEvidence')
    return (before is not None and before['binding']=='MATCHED' and before['status']=='READY' and current['excerpt']=='OBSERVED'
            and type(scroll) is dict and set(scroll)=={'dispatch','binding','focus'}
            and scroll['dispatch']=='RETURNED' and scroll['binding']=='MATCHED' and scroll['focus'] in ('SAME_SHOWING','SAME_NOT_SHOWING')
            and all(before[k]=='OBSERVED' or current[k]=='OBSERVED' for k in fields))


def project_keyboard_traversal(value,progress):
    keys={'visit','phase','result','downReturned'}
    if type(value) is not dict or set(value)!=keys or type(progress) is not list:return None
    visit=value['visit'];phase=value['phase'];result=value['result'];count=value['downReturned']
    if visit not in ('FIRST','SECOND') or type(count) is not int or not 0<=count<=6:return None
    allowed={'SAMPLE':('CHECKING','UNAVAILABLE','TIMEOUT','CHANGED','AMBIGUOUS'),
             'LISTING':('CHECKING','UNAVAILABLE','TIMEOUT','CHANGED'),
             'FOCUS':('CHECKING','UNAVAILABLE','TIMEOUT','CHANGED','NOT_FOCUSED'),
             'DOWN':('ENTERED','RETURNED'),'ACTION':('ENTERED','RETURNED')}
    if type(phase) is not str or phase not in allowed or type(result) is not str or result not in allowed[phase]:return None
    if (visit=='FIRST' and not 1<=len(progress)<=6) or (visit=='SECOND' and len(progress)<7):return None
    if phase=='DOWN' and result=='RETURNED' and count==0:return None
    if phase=='DOWN' and result=='ENTERED' and count>=6:return None
    if (len(progress)>=(2 if visit=='FIRST' else 8)) != (phase=='ACTION' and result=='RETURNED'):return None
    return dict(value)


def project_keyboard_focus(value,traversal,event=None):
    if type(value) is not str or value not in ('ONE','ALIASES','ZERO','UNAVAILABLE','CONFLICT','LISTING_EVENT','PENDING_EVENT') or traversal is None:return None
    if value=='LISTING_EVENT' and event!='LISTING_EVENT_QUALIFIED':return None
    if value=='PENDING_EVENT' and event!='ARMED_NO_TARGET':return None
    phase=traversal['phase'];result=traversal['result']
    if value=='CONFLICT' and (phase,result)!=('FOCUS','CHANGED'):return None
    if value in ('ZERO','UNAVAILABLE','PENDING_EVENT') and (phase!='FOCUS' or result not in ('CHECKING','TIMEOUT')):return None
    if value in ('ONE','ALIASES','LISTING_EVENT') and not (phase=='ACTION' or (phase=='FOCUS' and result in ('CHECKING','TIMEOUT'))):return None
    return value


def project_post_key_drift(value):
    keys={'comparison','heading','popupGeometry','clientGeometry'}
    if type(value) is not dict or set(value)!=keys:return None
    if value['comparison'] not in ('FIRST','SECOND'):return None
    fields=('heading','popupGeometry','clientGeometry')
    if any(type(value[k]) is not str or value[k] not in ('MATCHED','CHANGED') for k in fields):return None
    if 'CHANGED' not in (value[k] for k in fields):return None
    return dict(value)


def project_excerpt_observation(value):
    if type(value) is not dict or set(value)!={'heading','paragraph','geometry','content'} or any(type(v) is not str for v in value.values()):return None
    if value['heading'] not in ('UNOBSERVED','OBSERVED','AMBIGUOUS','UNAVAILABLE'):return None
    if value['paragraph'] not in ('UNOBSERVED','AMBIGUOUS','NOT_SHOWING','SHOWING','UNAVAILABLE'):return None
    if value['geometry'] not in ('NOT_SAMPLED','CLIPPED','CONTAINED'):return None
    if value['content'] not in ('NOT_SAMPLED','UNAVAILABLE','EXACT_MATCH','EMPTY_FALLBACK','EMPTY','MISMATCH'):return None
    if value['paragraph']!='SHOWING' and (value['geometry']!='NOT_SAMPLED' or value['content']!='NOT_SAMPLED'):return None
    if value['geometry']!='CONTAINED' and value['content']!='NOT_SAMPLED':return None
    return dict(value)


def exact_excerpt_evidence(value):
    proof=project_excerpt_observation(value.get('excerptMatchObservation'))
    return (value.get('previewReady')=='READY_OBSERVED' and value.get('excerptEvidence')=='PARAGRAPH_EXACT_MATCH' and proof is not None
            and proof['paragraph']=='SHOWING' and proof['geometry']=='CONTAINED' and proof['content']=='EXACT_MATCH')


def project_preview_observation(value):
    fields = {'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
    if type(value) is not dict or set(value) != fields | {'binding','status'} or any(type(v) is not str for v in value.values()):return None
    if value['binding'] == 'UNAVAILABLE':
        if value['status'] != 'NOT_SAMPLED' or any(value[k] != 'NOT_SAMPLED' for k in fields):return None
    elif value['binding'] == 'MATCHED':
        if value['status'] not in ('READING','READY','INACCESSIBLE','UNSUPPORTED','UNVERIFIABLE','CHANGED','UNAVAILABLE','TIMEOUT','NONE_OBSERVED','MULTIPLE'):return None
        if any(value[k] not in ('OBSERVED','NOT_OBSERVED') for k in fields):return None
    else:return None
    return dict(value)


def scroll_evidence_ok(value):
    history=('previewScroll','previewBeforeScroll','previewAfterScroll','previewCumulative','previewScrollMethods','previewScrollMovement','previewScrollAttempt','previewScrollPhase','previewKeyScroll','postKeyBinding','postKeyFocus','previewPointer','previewScrollFailure','excerptBeforeScroll','excerptAfterScroll','keyScope')
    if not any(k in value for k in history):return True
    before=project_preview_observation(value.get('previewBeforeScroll'))
    after=project_preview_observation(value.get('previewAfterScroll'))
    fields={'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
    cumulative=value.get('previewCumulative')
    methods=value.get('previewScrollMethods');movement=value.get('previewScrollMovement')
    attempt=value.get('previewScrollAttempt');phase=value.get('previewScrollPhase')
    key_history=any(key in value for key in ('previewKeyScroll','postKeyBinding','postKeyFocus','keyScope'))
    before_excerpt=project_excerpt_observation(value.get('excerptBeforeScroll'))
    after_excerpt=project_excerpt_observation(value.get('excerptAfterScroll'))
    current=project_preview_observation(value.get('previewObservation'))
    methods_ok=('previewScrollFailure' not in value and type(attempt) is int and 1<=attempt<=4 and type(phase) is str
                and phase in ('POST_KEY_BINDING','POST_OBSERVATION')
                and type(methods) is list and 0<len(methods)<=4 and methods[0] in ('POINTER_WHEEL','FOCUSED_PAGE_DOWN')
                and all(type(item) is str and item in ('POINTER_WHEEL','FOCUSED_PAGE_DOWN') for item in methods)
                and len(methods)==attempt and methods.count('FOCUSED_PAGE_DOWN')<=1
                and type(movement) is list and len(movement)==len(methods)
                and all(type(item) is str and item in ('MOVED','UNCHANGED','UNAVAILABLE') for item in movement)
                and (not key_history or 'FOCUSED_PAGE_DOWN' in methods)
                and ('FOCUSED_PAGE_DOWN' not in methods or (value.get('previewKeyScroll')=='NATIVE_PAGE_DOWN_RETURNED'
                     and value.get('postKeyBinding')=='MATCHED' and value.get('postKeyFocus') in ('SAME_SHOWING','SAME_NOT_SHOWING')
                     and value.get('keyScope')=={'phase':'COMPLETE','result':'MATCHED'}))
                and ((methods[-1]=='POINTER_WHEEL' and value.get('previewScroll')=='NATIVE_STEP_RETURNED') or
                     (methods[-1]=='FOCUSED_PAGE_DOWN' and value.get('previewScroll')=='NATIVE_KEY_STEP_RETURNED'
                      and value.get('previewKeyScroll')=='NATIVE_PAGE_DOWN_RETURNED'
                      and value.get('postKeyBinding')=='MATCHED'
                      and value.get('postKeyFocus') in ('SAME_SHOWING','SAME_NOT_SHOWING'))))
    return (methods_ok and before is not None and after is not None and current is not None
            and before_excerpt is not None and after_excerpt is not None and current['binding']=='MATCHED'
            and before['binding']=='MATCHED' and before['status']=='READY'
            and after['binding']=='MATCHED' and after['status'] in ('READY','NONE_OBSERVED')
            and type(cumulative) is dict and set(cumulative)==fields
            and all(type(v) is str and v=='OBSERVED' for v in cumulative.values()))


def project_popup_observation(value):
    keys={'foreground','document','other','missingUri','ancestor','geometry'}
    if type(value) is not dict or set(value)!=keys or any(type(v) is not str for v in value.values()):return None
    if value['foreground'] not in ('SAME','DIFFERENT','UNAVAILABLE') or value['document'] not in ('ZERO','ONE','MULTIPLE','UNAVAILABLE'):return None
    if value['other'] not in ('NONE','SOME','UNAVAILABLE') or value['missingUri'] not in ('NONE','SOME','UNAVAILABLE'):return None
    if value['ancestor'] not in ('NOT_SAMPLED','NONE_ACTIVE','ALERT_ONLY','ACTIVE_WINDOW') or value['geometry'] not in ('NOT_SAMPLED','MATCHED','NOT_MATCHED','UNAVAILABLE'):return None
    if value['foreground']=='UNAVAILABLE' and (value['document'],value['other'],value['missingUri'])!=('UNAVAILABLE','UNAVAILABLE','UNAVAILABLE'):return None
    if value['document']=='UNAVAILABLE' and (value['other'],value['missingUri'])!=('UNAVAILABLE','UNAVAILABLE'):return None
    if (value['document']!='ONE' or value['missingUri']!='NONE') and (value['ancestor'],value['geometry'])!=('NOT_SAMPLED','NOT_SAMPLED'):return None
    if value['ancestor'] in ('NOT_SAMPLED','NONE_ACTIVE','ALERT_ONLY') and value['geometry']!='NOT_SAMPLED':return None
    if value['ancestor']=='ACTIVE_WINDOW' and value['geometry'] not in ('MATCHED','NOT_MATCHED','UNAVAILABLE'):return None
    return dict(value)


def project_menu_snapshot(value):
    keys={'phase','menu','primary','sameWindow','focus'}
    if type(value) is not dict or set(value) not in (keys, keys | {'issue'}):return None
    if any(type(v) is not str for v in value.values()):return None
    if value['phase']!='AFTER_MENU_RETURN_BEFORE_TRAVERSAL':return None
    menu,primary,window,focus=value['menu'],value['primary'],value['sameWindow'],value['focus']
    if menu not in ('ONE','ZERO','MULTIPLE','UNAVAILABLE'):return None
    if menu!='ONE':
        if any(value[k]!='NOT_SAMPLED' for k in ('primary','sameWindow','focus')):return None
    elif primary not in ('ONE','ZERO','MULTIPLE'):return None
    elif primary!='ONE':
        if window!='NOT_SAMPLED' or focus!='NOT_SAMPLED':return None
    elif window not in ('MATCHED','NOT_MATCHED') or focus not in ('FOCUSED','NOT_FOCUSED'):return None
    if 'issue' in value:
        issue=value['issue']
        multiple={'MANAGE_DISTINCT','MANAGE_DUPLICATE_NODE','MANAGE_DOCUMENT','MANAGE_WINDOW_UNMATCHED',
                  'MENU_PARENT_UNAVAILABLE','MENU_DUPLICATE_NODE','MENU_DUPLICATE_CHANGED','MENU_NON_CHAIN',
                  'PRIMARY_PARENT_UNAVAILABLE','PRIMARY_DOCUMENT','PRIMARY_OUTSIDE_CHAIN'}
        if not ((menu=='MULTIPLE' and issue in multiple) or
                (menu=='UNAVAILABLE' and issue=='GEOMETRY_UNAVAILABLE') or
                (menu=='ONE' and primary=='MULTIPLE' and issue=='PRIMARY_MULTIPLE') or
                (menu=='ONE' and primary=='ONE' and window=='NOT_MATCHED' and issue=='PRIMARY_WINDOW_UNMATCHED')):return None
    return dict(value)


def public_session(data):
    if not isinstance(data, dict) or data.get('schema') != 'kar17-chrome-session-v1':
        return {'outcome': 'INCOMPLETE', 'stage': 'PREFLIGHT'}
    journey = data.get('journey') if isinstance(data.get('journey'), dict) else {}
    stage = journey.get('stage') if journey.get('stage') in PUBLIC_STAGES else 'PREFLIGHT'
    output = {'outcome': 'INCOMPLETE', 'stage': stage}
    if data.get('stage') in ('PREFLIGHT', 'JOURNEY', 'HANDOFF'):
        output['sessionStage'] = data['stage']
    if data.get('reason') in SESSION_REASONS:
        output['sessionReason'] = data['reason']
    if journey.get('reason') in DRIVER_REASONS:
        output['driverReason'] = journey['reason']
    for key, expected in (('network', 'LOOPBACK_ONLY'), ('dockerSocket', 'HIDDEN'),
                          ('fixture', 'STOCK_HTML_MATCHED_IN_BROWSER_NAMESPACE'),
                          ('hostAbsent', 'SCOPED_DISCOVERY_EMPTY'), ('nativeMessaging', 'NOT_REQUESTED'),
                          ('outerBinding', 'OWNER_SCOPE_VERIFIED'),
                          ('renderer', 'HOST_NESTED_PID_SECCOMP_2'), ('rendererAfter', 'HOST_NESTED_PID_SECCOMP_2'),
                          ('accessibility', 'FORCE_RENDERER_ACCESSIBILITY'), ('cleanup', 'DIRECT_CHILDREN_JOINED')):
        if data.get(key) == expected:
            output[key] = expected
    keyboard_progress=project_keyboard_progress(journey,stage)
    base_expected={'browserAccessibility':'OWNED_APPLICATION_OBSERVED','nativeFolderChooser':'SAME_CHROME_X11_TRANSIENT_OBSERVED',
                   'nativeFolderResult':'CHROME_PARENT_FOREGROUND_OBSERVED','packageChannel':'DEVELOPER_LOAD_UNPACKED'}
    base_ok=all(journey.get(k)==v for k,v in base_expected.items())
    unpinned=keyboard_progress is not None and base_ok
    pinned=(base_ok and not any(k in journey for k in ('keyboardMethod','keyboardProgress',*POINTER_FACTS))
            and journey.get('toolbarSetup')=='DETAILS_PIN_OBSERVED' and journey.get('toolbarPinAfter')=='CHECKED'
            and (journey.get('toolbarPinBefore')=='CHECKED' or (journey.get('toolbarPinBefore')=='UNCHECKED'
                 and journey.get('toolbarPinAction')=='NATIVE_DISPATCH_RETURNED')))
    for key, expected in (('browserAccessibility', 'OWNED_APPLICATION_OBSERVED'),
                          ('nativeFolderChooser', 'SAME_CHROME_X11_TRANSIENT_OBSERVED'),
                          ('nativeFolderResult', 'CHROME_PARENT_FOREGROUND_OBSERVED'),
                          ('packageChannel', 'DEVELOPER_LOAD_UNPACKED'), ('initialPreview', 'EMPTY_OBSERVED'),
                          ('firstEscape', 'LISTING_CONTEXT_OBSERVED'), ('keyboardOpen', 'NAMED_ACTION_AND_POPUP_OBSERVED'),
                          ('readFocus', 'NAMED_FOCUS_OBSERVED'), ('readEnter', 'NATIVE_DISPATCH_RETURNED'),
                          ('preview', 'SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'), ('secondEscape', 'LISTING_CONTEXT_OBSERVED')):
        legacy_stage=(stage in ('FIRST_TOOLBAR_OPEN','KEYBOARD_REOPEN_AND_READ','COMPLETE') if key in ('initialPreview','firstEscape')
                      else stage in ('KEYBOARD_REOPEN_AND_READ','COMPLETE'))
        if journey.get(key)==expected and (key in base_expected or unpinned or (pinned and legacy_stage)):
            output[key] = expected
    if unpinned:
        output['keyboardMethod']='UNPINNED_EXTENSIONS_MENU';output['keyboardProgress']=keyboard_progress
        probe=project_read_probe(journey,keyboard_progress,stage)
        if probe is not None:output['readSampleProbe']=probe
        read_focus=project_read_focus(journey.get('readFocusDiagnostic'),keyboard_progress,stage)
        if read_focus is not None:output['readFocusDiagnostic']=read_focus
        traversal=project_keyboard_traversal(journey.get('keyboardTraversal'),keyboard_progress)
        if traversal is not None:
            output['keyboardTraversal']=traversal
            event=journey.get('keyboardFocusEvent')
            focus=project_keyboard_focus(journey.get('keyboardFocusMatch'),traversal,event)
            if type(event) is str and event in ('LISTENER_UNAVAILABLE','PREARM_UNAVAILABLE','ARMED_NO_TARGET','TARGET_OBSERVED',
                    'COMPETING_FOCUS_UNQUALIFIED','LISTING_EVENT_QUALIFIED','FOREIGN_OR_UNKNOWN',
                    'OVERRUN','CONFLICT','CLEANUP_UNCONFIRMED'):
                if event!='LISTING_EVENT_QUALIFIED' or focus=='LISTING_EVENT': output['keyboardFocusEvent']=event
            if focus is not None:
                output['keyboardFocusMatch']=focus
                issue=journey.get('keyboardFocusConflict')
                if focus=='CONFLICT' and type(issue) is str and issue in ('PRIMARY_ANCESTRY_MISMATCH','OTHER_FOCUS_PATH_UNAVAILABLE','OTHER_FOCUS_DOCUMENT','OTHER_FOCUS_SAME_MENU','OTHER_FOCUS_OUTSIDE_MENU','ALIAS_PATH_CHANGED','PRIMARY_DOCUMENT','PRIMARY_WINDOW_MISMATCH'):
                    output['keyboardFocusConflict']=issue
    if unpinned and len(keyboard_progress)>=11 and stage in ('KEYBOARD_REOPEN_AND_READ','COMPLETE'):
        for source,target in (('keyboardPreviewObservation','keyboardPreviewObservation'),('keyboardPreviewBefore','keyboardPreviewBefore')):
            observation=project_preview_observation(journey.get(source))
            if observation is not None:output[target]=observation
        for source in ('keyboardExcerptObservation','keyboardExcerptEvidence'):
            excerpt=project_excerpt_observation(journey.get(source))
            if excerpt is not None:output[source]=excerpt
        cumulative=journey.get('keyboardPreviewCumulative');fields={'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
        if type(cumulative) is dict and set(cumulative)==fields and all(type(v) is str and v in ('OBSERVED','NOT_OBSERVED') for v in cumulative.values()):output['keyboardPreviewCumulative']=dict(cumulative)
        if journey.get('keyboardPreviewReady')=='READY_OBSERVED':output['keyboardPreviewReady']='READY_OBSERVED'
        scroll=journey.get('keyboardScrollEvidence')
        if type(scroll) is dict and set(scroll)=={'dispatch','binding','focus'} and scroll.get('dispatch')=='RETURNED' and scroll.get('binding')=='MATCHED' and scroll.get('focus') in ('SAME_SHOWING','SAME_NOT_SHOWING'):output['keyboardScrollEvidence']=dict(scroll)
        if keyboard_preview_qualified(journey):output['keyboardPreviewMode']=journey['keyboardPreviewMode']
    pointer_keys=list(POINTER_FACTS)
    pointer_allowed=not any(k in journey for k in ('keyboardMethod','keyboardProgress',*KEYBOARD_READ_FIELDS,'toolbarSetup','toolbarPinBefore','toolbarPinAction','toolbarPinAfter'))
    if pointer_allowed and stage in ('FIRST_TOOLBAR_OPEN','POINTER_READ_PREVIEW','COMPLETE'):
        for index,key in enumerate(pointer_keys):
            if stage=='FIRST_TOOLBAR_OPEN' and index>=3:break
            if journey.get(key)!=POINTER_FACTS[key]:break
            output[key]=POINTER_FACTS[key]
    pin_before=journey.get('toolbarPinBefore')
    pin_action=journey.get('toolbarPinAction')
    pin_after=journey.get('toolbarPinAfter')
    if (not any(k in journey for k in ('keyboardMethod','keyboardProgress',*POINTER_FACTS))
            and stage in ('LOAD_UNPACKED','OWNED_LISTING','FIRST_TOOLBAR_OPEN','KEYBOARD_REOPEN_AND_READ','COMPLETE') and pin_before in ('CHECKED','UNCHECKED')):
        output['toolbarPinBefore']=pin_before
        if pin_before=='UNCHECKED' and pin_action=='NATIVE_DISPATCH_RETURNED':output['toolbarPinAction']=pin_action
        if pin_after=='CHECKED' and (pin_before=='CHECKED' or pin_action=='NATIVE_DISPATCH_RETURNED'):
            output['toolbarPinAfter']='CHECKED'
            if journey.get('toolbarSetup')=='DETAILS_PIN_OBSERVED':output['toolbarSetup']='DETAILS_PIN_OBSERVED'
    if (unpinned and stage in ('KEYBOARD_REOPEN_AND_READ','COMPLETE') and journey.get('keyboardRoute')=='EXTENSIONS_MENU_TWICE'
            and output.get('keyboardOpen')=='NAMED_ACTION_AND_POPUP_OBSERVED' and output.get('firstEscape')=='LISTING_CONTEXT_OBSERVED'):
        output['keyboardRoute']='EXTENSIONS_MENU_TWICE'
    if stage in ('POINTER_READ_PREVIEW','COMPLETE') and output.get('pointerRead')=='OWNED_READ_CLICK_RETURNED':
        if journey.get('previewReady')=='READY_OBSERVED':output['previewReady']='READY_OBSERVED'
        excerpt=project_excerpt_observation(journey.get('excerptObservation'))
        if excerpt is not None:output['excerptObservation']=excerpt
        if exact_excerpt_evidence(journey):
            output['excerptEvidence']='PARAGRAPH_EXACT_MATCH'
            output['excerptMatchObservation']=project_excerpt_observation(journey.get('excerptMatchObservation'))
        scope=journey.get('keyScope')
        if (type(scope) is dict and set(scope)=={'phase','result'} and type(scope['phase']) is str and type(scope['result']) is str
                and scope['phase'] in ('FOCUS','OWNER','POPUP','LISTING','GEOMETRY','REBIND','COMPLETE')
                and scope['result'] in ('CHECKING','UNAVAILABLE','CHANGED','TIMEOUT','MATCHED')
                and ((scope['phase']=='COMPLETE') == (scope['result']=='MATCHED'))):
            output['keyScope']=dict(scope)
        if journey.get('previewKeyScroll')=='NATIVE_PAGE_DOWN_RETURNED':
            output['previewKeyScroll']='NATIVE_PAGE_DOWN_RETURNED'
            binding=journey.get('postKeyBinding');focus=journey.get('postKeyFocus')
            if ((binding=='MATCHED' and focus in ('SAME_SHOWING','SAME_NOT_SHOWING','UNAVAILABLE','DIFFERENT','AMBIGUOUS'))
                    or (binding in ('UNAVAILABLE','CHANGED') and focus=='NOT_SAMPLED')):
                output['postKeyBinding']=binding;output['postKeyFocus']=focus
                if (stage=='POINTER_READ_PREVIEW' and journey.get('outcome')=='INCOMPLETE'
                        and journey.get('reason')=='POST_KEY_BINDING_CHANGED' and binding=='CHANGED'
                        and focus=='NOT_SAMPLED' and output.get('keyScope')=={'phase':'COMPLETE','result':'MATCHED'}):
                    drift=project_post_key_drift(journey.get('postKeyDrift'))
                    if drift is not None:output['postKeyDrift']=drift
        attempt=journey.get('previewScrollAttempt');phase=journey.get('previewScrollPhase')
        if type(attempt) is int and 1<=attempt<=4 and phase in ('TARGET_BINDING','GEOMETRY','HIT_TEST','MOVE_ATTEMPTED','MOVE_RETURNED','POSITION_INITIAL','POSITION_WAIT','POINTER_POSITION','DISPATCH_ATTEMPTED','DISPATCH_RETURNED','KEY_FOCUS_BINDING','KEY_DISPATCH_ATTEMPTED','KEY_DISPATCH_RETURNED','POST_KEY_BINDING','MOVEMENT_OBSERVATION','POST_OBSERVATION'):
            output['previewScrollAttempt']=attempt;output['previewScrollPhase']=phase
            if journey.get('previewPointer') in ('ALREADY_AT_TARGET','MOVED_TO_TARGET'):
                output['previewPointer']=journey['previewPointer']
            if journey.get('previewScrollFailure') in ('NATIVE_TIMEOUT','NATIVE_OS_ERROR','NATIVE_COMMAND_UNAVAILABLE','POSITION_UNAVAILABLE','POSITION_NOT_CONFIRMED','KEY_FOCUS_UNAVAILABLE'):
                output['previewScrollFailure']=journey['previewScrollFailure']
            movement=journey.get('previewScrollMovement')
            if (type(movement) is list and 0<len(movement)<=4 and len(movement)<=attempt
                    and all(type(item) is str and item in ('MOVED','UNCHANGED','UNAVAILABLE') for item in movement)
                    and journey.get('previewScroll') in ('NATIVE_STEP_RETURNED','NATIVE_KEY_STEP_RETURNED')):
                output['previewScrollMovement']=list(movement)
            methods=journey.get('previewScrollMethods')
            if (type(methods) is list and 0<len(methods)<=4 and len(methods)<=attempt
                    and all(type(item) is str and item in ('POINTER_WHEEL','FOCUSED_PAGE_DOWN') for item in methods)
                    and methods.count('FOCUSED_PAGE_DOWN')<=1):
                output['previewScrollMethods']=list(methods)
        for key in ('excerptBeforeScroll','excerptAfterScroll'):
            item=project_excerpt_observation(journey.get(key))
            if item is not None and type(attempt) is int and 1<=attempt<=4:output[key]=item
    preview_observation=project_preview_observation(journey.get('previewObservation'))
    if stage in ('POINTER_READ_PREVIEW','COMPLETE') and output.get('pointerRead')=='OWNED_READ_CLICK_RETURNED' and preview_observation is not None:
        output['previewObservation']=preview_observation
        width,height=journey.get('popupNativeWidth'),journey.get('popupNativeHeight')
        if type(width) is int and type(height) is int and 0<width<=8192 and 0<height<=8192:
            output['popupNativeWidth']=width;output['popupNativeHeight']=height
        before=project_preview_observation(journey.get('previewBeforeScroll'))
        after=project_preview_observation(journey.get('previewAfterScroll'))
        scroll=journey.get('previewScroll')
        if before is not None and before['binding']=='MATCHED' and before['status']=='READY' and scroll in ('BOUND_STEP_UNAVAILABLE','NATIVE_STEP_RETURNED','NATIVE_KEY_STEP_RETURNED'):
            output['previewBeforeScroll']=before;output['previewScroll']=scroll
            if scroll in ('NATIVE_STEP_RETURNED','NATIVE_KEY_STEP_RETURNED') and after is not None:
                output['previewAfterScroll']=after
                cumulative=journey.get('previewCumulative')
                fields={'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
                if type(cumulative) is dict and set(cumulative)==fields and all(type(v) is str and v in ('OBSERVED','NOT_OBSERVED') for v in cumulative.values()):
                    output['previewCumulative']=dict(cumulative)
    popup_observation=project_popup_observation(journey.get('popupObservation'))
    if stage in ('FIRST_TOOLBAR_OPEN','POINTER_READ_PREVIEW','COMPLETE') and output.get('pointerMenuPrimary')=='OWNED_MENU_PRIMARY_CLICK_RETURNED' and popup_observation is not None:
        output['popupObservation']=popup_observation
    folder_step=journey.get('folderStep')
    if (stage in ('LOAD_UNPACKED','OWNED_LISTING','FIRST_TOOLBAR_OPEN','POINTER_READ_PREVIEW','KEYBOARD_REOPEN_AND_READ','COMPLETE')
            and output.get('nativeFolderChooser')=='SAME_CHROME_X11_TRANSIENT_OBSERVED'
            and folder_step in ('CHOOSER_BOUND','LOCATION_ATTEMPTED','LOCATION_RETURNED','SELECT_ATTEMPTED','SELECT_RETURNED','TEXT_ATTEMPTED','TEXT_RETURNED','RETURN_ATTEMPTED','RETURN_RETURNED','PARENT_WAIT','PARENT_CONFIRMED')
            and (folder_step!='PARENT_CONFIRMED' or output.get('nativeFolderResult')=='CHROME_PARENT_FOREGROUND_OBSERVED')):
        output['folderStep']=folder_step
    snapshot = project_menu_snapshot(journey.get('menuSnapshot'))
    if stage in ('FIRST_TOOLBAR_OPEN', 'KEYBOARD_REOPEN_AND_READ', 'POINTER_READ_PREVIEW', 'COMPLETE') and snapshot is not None:
        output['menuSnapshot'] = snapshot
    if stage in ('LOAD_UNPACKED','OWNED_LISTING','FIRST_TOOLBAR_OPEN','POINTER_READ_PREVIEW','KEYBOARD_REOPEN_AND_READ','COMPLETE') and journey.get('installIdObservation') == 'PROFILE_PATH_ID_OBSERVED':
        output['installIdObservation'] = 'PROFILE_PATH_ID_OBSERVED'
    toolbar_step = journey.get('toolbarStep')
    if (stage in ('FIRST_TOOLBAR_OPEN', 'KEYBOARD_REOPEN_AND_READ', 'POINTER_READ_PREVIEW', 'COMPLETE')
            and toolbar_step in ('TOOLBAR_ENTRY_FOCUS', 'EXTENSIONS_MENU_ACTION_FOCUS',
                                 'POPUP_DOCUMENT_BINDING', 'POPUP_READ_FOCUS')):
        output['toolbarStep'] = toolbar_step
    if data.get('sandboxProbe') in ('SECCOMP_2_SEPARATE_MOUNT', 'MOUNT_READ_DENIED', 'CHROME_MOUNT_READ_DENIED', 'QUALIFYING_RENDERER_NOT_OBSERVED', 'CHROME_IDENTITY_CHANGED'):
        output['sandboxProbe'] = data['sandboxProbe']
    if data.get('startupSurface') in ('OWNED_LISTING_OBSERVED', 'OWNED_WINDOW_LISTING_NOT_CONFIRMED', 'OWNED_SURFACE_UNAVAILABLE'):
        output['startupSurface'] = data['startupSurface']
    if data.get('accessibilityActivation') == 'CHROME_AURALINUX_ENV_ENABLED':
        output['accessibilityActivation'] = 'CHROME_AURALINUX_ENV_ENABLED'
    if data.get('nativeToolkit') == 'GTK4_REQUESTED':
        output['nativeToolkit'] = 'GTK4_REQUESTED'
    if data.get('startupMode') == 'FIRST_RUN_FLOW_SUPPRESSED':
        output['startupMode'] = 'FIRST_RUN_FLOW_SUPPRESSED'
    log_codes = data.get('startupLogCodes')
    allowed_log_codes = {'SANDBOX_START_ERROR', 'SANDBOX_NAMESPACE_ERROR', 'ZYGOTE_HANDSHAKE_ERROR',
                         'X11_START_ERROR', 'PROFILE_SINGLETON_ERROR'}
    if (data.get('startupLog') == 'ALLOWLISTED_CODE_OBSERVED' and type(log_codes) is list
            and 0 < len(log_codes) <= len(allowed_log_codes)
            and all(type(value) is str and value in allowed_log_codes for value in log_codes)
            and log_codes == sorted(set(log_codes))):
        output.update(startupLog='ALLOWLISTED_CODE_OBSERVED', startupLogCodes=log_codes)
    elif data.get('startupLog') in ('NO_ALLOWLISTED_CODE_OBSERVED', 'OBSERVATION_UNAVAILABLE'):
        output['startupLog'] = data['startupLog']
    required = {'network', 'dockerSocket', 'fixture', 'hostAbsent', 'nativeMessaging', 'outerBinding', 'renderer', 'rendererAfter',
                'accessibility', 'accessibilityActivation', 'browserAccessibility', 'cleanup', 'packageChannel', 'toolbarSetup',
                'nativeToolkit', 'nativeFolderChooser', 'nativeFolderResult', 'initialPreview', 'firstEscape', 'keyboardOpen',
                'readFocus', 'readEnter', 'preview', 'secondEscape'}
    if (data.get('outcome') == 'JOURNEY_OBSERVED_CLEANUP_PENDING' and journey.get('outcome') == 'READ_PREVIEW_OBSERVED'
            and stage == 'COMPLETE' and required <= output.keys()):
        output['outcome'] = 'OBSERVED_PENDING_OUTER_CUSTODY'
    menu_required=required-{'toolbarSetup'}
    if (data.get('outcome')=='JOURNEY_OBSERVED_CLEANUP_PENDING' and journey.get('outcome')=='MENU_KEYBOARD_READ_PREVIEW_OBSERVED'
            and stage=='COMPLETE' and menu_required<=output.keys() and journey.get('keyboardRoute')=='EXTENSIONS_MENU_TWICE'
            and output.get('keyboardProgress')==list(KEYBOARD_PROGRESS)
            and not any(k in journey for k in POINTER_FACTS)):
        output['outcome']='MENU_KEYBOARD_OBSERVED_PENDING_OUTER_CUSTODY'
        output['keyboardRoute']='EXTENSIONS_MENU_TWICE'
    pointer_required=(required-{'toolbarSetup','initialPreview','firstEscape','keyboardOpen','readFocus','readEnter','preview','secondEscape'}) | set(POINTER_FACTS)
    if (data.get('outcome')=='JOURNEY_OBSERVED_CLEANUP_PENDING' and journey.get('outcome')=='POINTER_READ_PREVIEW_OBSERVED'
            and stage=='COMPLETE' and pointer_required<=output.keys()
            and exact_excerpt_evidence(journey)
            and scroll_evidence_ok(journey)
            and not any(k in journey for k in ('keyboardOpen','readFocus','readEnter','firstEscape','secondEscape'))):
        output['outcome']='POINTER_OBSERVED_PENDING_OUTER_CUSTODY'
    return output


def public_database(data):
    states = {'NOT_OBSERVED', 'UNKNOWN', 'CREATED', 'RUNNING', 'EXITED', 'RESTARTING', 'PAUSED', 'DEAD'}
    if (type(data) is not dict or set(data) - {'state', 'exitCode', 'health'}
            or type(data.get('state')) is not str or data['state'] not in states):
        return {'state': 'UNKNOWN'}
    state = data['state']
    code = data.get('exitCode')
    if (state == 'EXITED' and (type(code) is not int or not 0 <= code <= 255)) or (state != 'EXITED' and 'exitCode' in data):
        return {'state': 'UNKNOWN'}
    if 'health' in data and data['health'] not in ('STARTING', 'HEALTHY', 'UNHEALTHY'):
        return {'state': 'UNKNOWN'}
    return dict(data)


def main(args):
    facts = {'schema': 'kar17-hosted-chrome-v1', 'outcome': 'INCOMPLETE', 'stage': 'PREFLIGHT',
             'fixtureCleanup': 'NOT_STARTED', 'browserCleanup': 'NOT_STARTED', 'firefox': 'NOT_RUN'}
    fixture = fixture_module = relay = relay_fd = None
    work = scope = cgroup = None
    uid = gid = None
    host_network_before = None
    account = None
    session_terminal = False
    account_attempted = False
    scope_joined = False
    scope_rechecked = False
    scope_binding = None
    deferred_gateway_failure = None
    fixture_closed = browser_closed = False
    try:
        need(args == ['--run-owned'] and sys.platform == 'linux' and platform.machine() in ('aarch64', 'arm64')
             and os.geteuid() > 0 and os.environ.get('GITHUB_ACTIONS') == 'true'
             and os.environ.get('GITHUB_REPOSITORY') == 'Ejupi-Labs/kareero-browser-extension'
             and os.environ.get('GITHUB_EVENT_NAME') == 'push'
             and os.environ.get('GITHUB_REF') == 'refs/heads/kar17-hosted-chrome-verify'
             and re.fullmatch(r'[0-9a-f]{40}', os.environ.get('GITHUB_SHA', '')) is not None, 'HOST_SCOPE_UNAVAILABLE')
        head = run(['/usr/bin/git', '-C', str(BASE), 'rev-parse', 'HEAD'], 'HOST_SOURCE_UNAVAILABLE', output=True).strip()
        clean = run(['/usr/bin/git', '-C', str(BASE), 'status', '--porcelain', '--untracked-files=all'],
                    'HOST_SOURCE_UNAVAILABLE', output=True)
        need(head == os.environ['GITHUB_SHA'].encode() and not clean, 'HOST_SOURCE_MISMATCH')
        facts['sourceCommit'] = os.environ['GITHUB_SHA']
        pinned_inputs()
        parent = Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
        parent_info = parent.stat()
        need(stat.S_ISDIR(parent_info.st_mode) and parent_info.st_uid == os.geteuid(), 'RUNNER_TEMP_UNAVAILABLE')
        work = Path(tempfile.mkdtemp(prefix='kar17-hosted-work-', dir=parent))
        os.chmod(work, 0o700)
        work_identity = (work.stat().st_dev, work.stat().st_ino)
        facts['stage'] = 'PUBLIC_PACKAGE'
        leaves = prepare_public_source(work)
        facts['package'] = 'APPROVED_ARCHIVE'
        facts['stage'] = 'CHROME_INSTALL'
        install_chrome(work)
        facts['chromePackage'] = 'PINNED_ARM64_INSTALLED'
        module_spec = importlib.util.spec_from_file_location('fixture_owner', BASE / 'fixture-owner.py')
        fixture_module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(fixture_module)
        facts['stage'] = 'FRESH_FIXTURE'
        fixture = fixture_module.FixtureOwner(parent)
        fixture.start()
        if fixture.role_observation == 'APP_TCP_READ_MATCHED':
            facts['fixtureRole'] = 'APP_TCP_READ_MATCHED'
        if fixture.sql_read_observation == 'POSTGRES_UID_SQL_READ_MATCHED':
            facts['fixtureSqlRead'] = 'POSTGRES_UID_SQL_READ_MATCHED'
        facts['fixture'] = 'OWNED_PRIVATE_GATEWAY_MATCHED'
        need(gateway_reachable(fixture.inventory['gatewayEndpoint']), 'FIXTURE_GATEWAY_REACHABILITY_UNAVAILABLE')
        need(fixture.snapshot() == fixture.inventory, 'FIXTURE_REBIND_UNAVAILABLE')
        facts['gatewayReachability'] = 'HOST_TCP_CONNECTED'
        token = secrets.token_hex(16)
        account = 'kar17' + token[:16]
        try:
            pwd.getpwnam(account)
            raise Stop('ACCOUNT_CONFLICT')
        except KeyError:
            pass
        try:
            grp.getgrnam(account)
            raise Stop('ACCOUNT_CONFLICT')
        except KeyError:
            pass
        facts['stage'] = 'DEDICATED_ACCOUNT'
        selected_uid = select_unused_uid()
        account_attempted = True
        run(['/usr/sbin/useradd', '--system', '--uid', str(selected_uid), '--no-create-home', '--shell', '/usr/sbin/nologin', '--user-group', account],
            'ACCOUNT_SETUP_UNAVAILABLE', privileged=True, timeout=20)
        record = pwd.getpwnam(account)
        need(record.pw_uid == selected_uid and pwd.getpwuid(selected_uid).pw_name == account,
             'ACCOUNT_SETUP_UNAVAILABLE', unknown=True)
        uid, gid = record.pw_uid, record.pw_gid
        need(uid > 0 and gid > 0 and uid != os.geteuid() and grp.getgrnam(account).gr_gid == gid,
             'ACCOUNT_SETUP_UNAVAILABLE', unknown=True)
        need(not any(account in group.gr_mem and group.gr_gid != gid for group in grp.getgrall()),
             'ACCOUNT_GROUP_CONFLICT', unknown=True)
        uid_state = uid_result(uid)
        facts['accountUidScan'] = uid_state
        need(uid_state == 'UID_EMPTY', 'ACCOUNT_UID_CONFLICT' if uid_state == 'UID_PRESENT'
             else 'ACCOUNT_UID_SCAN_UNAVAILABLE', unknown=True)
        scope = Path('/run') / ('kar17-hosted-' + token)
        need(not os.path.lexists(scope), 'SCOPE_CONFLICT')
        run(['/usr/bin/install', '-d', '-o', str(os.geteuid()), '-g', str(gid), '-m', '2710', str(scope)],
            'SCOPE_SETUP_UNAVAILABLE', privileged=True, timeout=15)
        info = scope.lstat()
        need(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and info.st_gid == gid
             and stat.S_IMODE(info.st_mode) == 0o2710, 'SCOPE_SETUP_UNAVAILABLE', unknown=True)
        scope_identity = (info.st_dev, info.st_ino)
        for leaf in ('relay.py', 'browser-namespace.sh', 'browser-session.py', 'fixture-evidence.py',
                     'chrome-journey.py', 'cgroup-launch.sh', 'netns-forward.py', 'chrome-dbus-daemon.sh'):
            target = scope / leaf
            mode = 0o755 if leaf == 'chrome-dbus-daemon.sh' else 0o644
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, 'wb') as stream:
                stream.write((BASE / leaf).read_bytes())
            os.chmod(target, mode)
            info = target.lstat()
            need(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1
                 and stat.S_IMODE(info.st_mode) == mode and file_hash(target) == PINS[leaf],
                 'SCOPE_SOURCE_MISMATCH')
        for path, mode in ((scope / 'browser-home', '00700'), (scope / 'extension', '00500'), (scope / 'extension/icons', '00500')):
            run(['/usr/bin/install', '-d', '-o', str(uid), '-g', str(gid), '-m', mode, str(path)],
                'SCOPE_SETUP_UNAVAILABLE', privileged=True, timeout=15)
        for name, value in leaves.items():
            temp = work / ('leaf-' + str(len(name)) + '-' + hashlib.sha256(name.encode()).hexdigest()[:12])
            temp.write_bytes(value)
            run(['/usr/bin/install', '-o', str(uid), '-g', str(gid), '-m', '0444', str(temp), str(scope / 'extension' / name)],
                'SCOPE_SETUP_UNAVAILABLE', privileged=True, timeout=15)
        extension_before = extension_binding(token, uid, gid)
        cgroup = Path('/sys/fs/cgroup') / ('kar17-' + token)
        need(Path('/sys/fs/cgroup/cgroup.controllers').is_file() and not os.path.lexists(cgroup), 'CGROUP_UNAVAILABLE')
        run(['/usr/bin/mkdir', str(cgroup)], 'CGROUP_UNAVAILABLE', privileged=True, timeout=15)
        info = cgroup.lstat()
        need(stat.S_ISDIR(info.st_mode) and info.st_uid == 0, 'CGROUP_UNAVAILABLE', unknown=True)
        cgroup_identity = (info.st_dev, info.st_ino)
        need(cgroup_empty(cgroup, cgroup_identity), 'CGROUP_UNAVAILABLE', unknown=True)
        relay_env = {'PATH': '/usr/bin:/bin', 'KAR17_SCOPE_DIR': str(scope), 'KAR17_HOST_UID': str(os.geteuid()),
                     'KAR17_BROWSER_UID': str(uid), 'KAR17_BROWSER_GID': str(gid),
                     'KAR17_GATEWAY_IPV4': fixture.inventory['gatewayEndpoint']['address']}
        relay = subprocess.Popen([sys.executable, '-B', str(scope / 'relay.py'), 'host'], env=relay_env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        relay_fd = os.pidfd_open(relay.pid)
        deadline = time.monotonic() + 10
        while True:
            need(relay.poll() is None and time.monotonic() < deadline, 'HOST_RELAY_UNAVAILABLE')
            try:
                info = (scope / 'ingress.sock').lstat()
                if stat.S_ISSOCK(info.st_mode) and info.st_uid == os.geteuid() and info.st_gid == gid and stat.S_IMODE(info.st_mode) == 0o620:
                    relay_identity = (info.st_dev, info.st_ino)
                    break
            except FileNotFoundError:
                pass
            time.sleep(.1)
        need(fixture.snapshot() == fixture.inventory, 'FIXTURE_REBIND_UNAVAILABLE')
        facts['stage'] = 'BROWSER_SESSION'
        try:
            host_network_before = host_network_state()
        except (OSError, ValueError, UnicodeError):
            raise Stop('HOST_NETWORK_UNAVAILABLE', unknown=True)
        host_net = str(host_network_before[0]) + ':' + str(host_network_before[1])
        with tempfile.TemporaryFile(dir=work) as output:
            proc = subprocess.Popen(['/usr/bin/sudo', '-n', '/bin/bash', str(scope / 'cgroup-launch.sh'), token, str(scope), account, host_net],
                                    stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL, close_fds=True)
            facts['browserCleanup'] = 'ATTEMPTED_UNCONFIRMED'
            deadline = time.monotonic() + 220
            while proc.poll() is None:
                if time.monotonic() >= deadline:
                    need(cgroup.lstat().st_ino == cgroup_identity[1], 'CGROUP_IDENTITY_UNAVAILABLE', unknown=True)
                    run(['/usr/bin/tee', str(cgroup / 'cgroup.kill')], 'CGROUP_CLEANUP_UNAVAILABLE',
                        input_bytes=b'1\n', privileged=True, timeout=10)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        raise Stop('SESSION_TERMINAL_UNKNOWN', unknown=True)
                    raise Stop('SESSION_DEADLINE')
                if not scope_rechecked and deferred_gateway_failure is None:
                    phase = 'post' if scope_joined else 'pre'
                    try:
                        code, raw = run(['/usr/bin/python3', '-B', str(BASE / 'scope-probe.py'), token, str(uid), phase],
                                        'SCOPE_PROBE_UNAVAILABLE', privileged=True, output=True, timeout=15,
                                        accepted=(0, 2), with_status=True)
                        result = json.loads(raw)
                        disposition = scope_result(code, result, phase, scope_binding)
                        if disposition == 'CHANGED':
                            deferred_gateway_failure = 'SCOPE_BINDING_CHANGED'
                        elif disposition == 'MATCHED':
                            facts.pop('rendererObservation', None)
                            facts.pop('chromeChildObservation', None)
                            deferred_gateway_failure = preinput_gate(fixture, fixture_module.FixtureUnavailable,
                                              lambda: write_attestation(scope, gid, phase))
                            if deferred_gateway_failure is None:
                                if phase == 'pre':
                                    scope_binding = result['binding']
                                    scope_joined = True
                                    facts['rendererScope'] = 'PRE_MATCHED'
                                else:
                                    scope_rechecked = True
                                    facts['rendererScope'] = 'PRE_AND_POST_MATCHED'
                        else:
                            observed = renderer_observation(code, result)
                            if observed:
                                facts.pop('chromeChildObservation', None)
                                facts.update(observed)
                    except Stop as exc:
                        if exc.unknown:
                            raise
                    except (ValueError, UnicodeError):
                        pass
                time.sleep(.25)
            session_terminal = True
            facts['wrapperExit'] = wrapper_exit(proc.returncode)
            output.seek(0)
            stage, receipt_error, session, forwarding = parse_wrapper_output(output.read(65537))
            facts['wrapperStage'] = stage
            if forwarding is not None:
                facts['privateForwarding'] = forwarding
            need(receipt_error is None, receipt_error or 'SESSION_RECEIPT_MALFORMED')
            projected = public_session(session)
            facts['session'] = projected
            need((proc.returncode == 0) == (projected['outcome'] in ('OBSERVED_PENDING_OUTER_CUSTODY','POINTER_OBSERVED_PENDING_OUTER_CUSTODY','MENU_KEYBOARD_OBSERVED_PENDING_OUTER_CUSTODY')),
                 'SESSION_RECEIPT_UNAVAILABLE')
        need(cgroup_empty(cgroup, cgroup_identity) and uid_empty(uid), 'BROWSER_FAMILY_UNAVAILABLE', unknown=True)
        browser_closed = True
        facts['browserCleanup'] = 'CGROUP_AND_UID_EMPTY'
        need(extension_binding(token, uid, gid) == extension_before, 'EXTENSION_CUSTODY_UNAVAILABLE')
        facts['extensionCustody'] = 'EXACT_PACKAGE_BEFORE_AFTER'
        if deferred_gateway_failure is not None:
            raise Stop(deferred_gateway_failure)
        need(projected['outcome'] in ('OBSERVED_PENDING_OUTER_CUSTODY','POINTER_OBSERVED_PENDING_OUTER_CUSTODY','MENU_KEYBOARD_OBSERVED_PENDING_OUTER_CUSTODY'), 'CHROME_JOURNEY_INCOMPLETE')
        need(scope_joined and scope_rechecked, 'SCOPE_PROBE_UNAVAILABLE')
        need(relay.poll() is None and (scope / 'ingress.sock').lstat().st_ino == relay_identity[1], 'HOST_RELAY_UNAVAILABLE')
        need(fixture.snapshot() == fixture.inventory, 'FIXTURE_REBIND_UNAVAILABLE')
        facts['stage'] = 'POSTFLIGHT'
    except Stop as exc:
        facts['reason'] = deferred_gateway_failure or exc.stage
    except Exception as exc:
        facts['reason'] = deferred_gateway_failure or (exc.stage if fixture_module is not None and isinstance(exc, fixture_module.FixtureUnavailable)
                                                       and exc.stage in FIXTURE_REASONS else 'OWNED_SCOPE_UNAVAILABLE')
    finally:
        if host_network_before is not None:
            try:
                facts['hostForwarding'] = 'UNCHANGED' if host_network_state() == host_network_before else 'CHANGED'
            except (OSError, ValueError, UnicodeError):
                facts['hostForwarding'] = 'UNAVAILABLE'
            if facts['hostForwarding'] != 'UNCHANGED' and 'reason' not in facts:
                facts['reason'] = 'HOST_FORWARDING_UNCONFIRMED'
        if fixture is not None:
            if fixture.role_observation == 'APP_TCP_READ_MATCHED':
                facts['fixtureRole'] = 'APP_TCP_READ_MATCHED'
            if fixture.sql_read_observation == 'POSTGRES_UID_SQL_READ_MATCHED':
                facts['fixtureSqlRead'] = 'POSTGRES_UID_SQL_READ_MATCHED'
            if fixture.db_observation is not None:
                facts['fixtureDatabase'] = public_database(fixture.db_observation)
        if cgroup is not None:
            try:
                if cgroup_empty(cgroup, cgroup_identity):
                    run(['/usr/bin/rmdir', str(cgroup)], 'CGROUP_CLEANUP_UNAVAILABLE', privileged=True, timeout=10)
                    facts['cgroupCleanup'] = 'CLOSED'
                else:
                    facts['cgroupCleanup'] = 'UNKNOWN'
                    facts['browserCleanup'] = 'UNKNOWN'
            except Exception:
                facts['cgroupCleanup'] = 'UNKNOWN'
                facts['browserCleanup'] = 'UNKNOWN'
        if relay is not None:
            try:
                need(cgroup is None or facts.get('cgroupCleanup') == 'CLOSED', 'RELAY_CLEANUP_UNAVAILABLE', unknown=True)
                need(relay_fd is not None, 'RELAY_CLEANUP_UNAVAILABLE', unknown=True)
                if relay.poll() is None:
                    signal.pidfd_send_signal(relay_fd, signal.SIGTERM)
                relay.wait(timeout=5)
                os.close(relay_fd)
                facts['relayCleanup'] = 'JOINED'
            except Exception:
                facts['relayCleanup'] = 'UNKNOWN'
        if fixture is not None:
            try:
                need(cgroup is None or facts.get('cgroupCleanup') == 'CLOSED', 'FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
                need(relay is None or facts.get('relayCleanup') == 'JOINED', 'FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
                closed = fixture.close()
                need(closed in ('FIXTURE_CLOSED', 'FIXTURE_RECOVERY_CLOSED'), 'FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
                fixture_closed = closed == 'FIXTURE_CLOSED'
                facts['fixtureCleanup'] = 'CLOSED' if fixture_closed else 'RECOVERY_CLOSED'
            except Exception:
                facts['fixtureCleanup'] = 'UNKNOWN'
        if scope is not None and uid is not None:
            try:
                need(cgroup is None or facts.get('cgroupCleanup') == 'CLOSED', 'SCOPE_CLEANUP_UNAVAILABLE', unknown=True)
                need(relay is None or facts.get('relayCleanup') == 'JOINED', 'SCOPE_CLEANUP_UNAVAILABLE', unknown=True)
                current = scope.lstat()
                need((current.st_dev, current.st_ino) == scope_identity and uid_empty(uid), 'SCOPE_CLEANUP_UNAVAILABLE', unknown=True)
                run(['/usr/bin/rm', '-rf', '--one-file-system', '--', str(scope)], 'SCOPE_CLEANUP_UNAVAILABLE', privileged=True, timeout=20)
                need(not os.path.lexists(scope), 'SCOPE_CLEANUP_UNAVAILABLE', unknown=True)
                facts['scopeCleanup'] = 'CLOSED'
            except Exception:
                facts['scopeCleanup'] = 'UNKNOWN'
        if account is not None and uid is not None:
            try:
                need(scope is None or facts.get('scopeCleanup') == 'CLOSED', 'ACCOUNT_CLEANUP_UNAVAILABLE', unknown=True)
                current = pwd.getpwnam(account)
                need(current.pw_uid == uid and current.pw_gid == gid and uid_empty(uid), 'ACCOUNT_CLEANUP_UNAVAILABLE', unknown=True)
                run(['/usr/sbin/userdel', account], 'ACCOUNT_CLEANUP_UNAVAILABLE', privileged=True, timeout=15)
                try:
                    current_group = grp.getgrnam(account)
                except KeyError:
                    current_group = None
                if current_group is not None:
                    need(current_group.gr_gid == gid and not current_group.gr_mem, 'ACCOUNT_CLEANUP_UNAVAILABLE', unknown=True)
                    run(['/usr/sbin/groupdel', account], 'ACCOUNT_CLEANUP_UNAVAILABLE', privileged=True, timeout=15)
                try:
                    pwd.getpwnam(account)
                    raise Stop('ACCOUNT_CLEANUP_UNAVAILABLE', unknown=True)
                except KeyError:
                    pass
                facts['accountCleanup'] = 'REMOVED'
            except Exception:
                facts['accountCleanup'] = 'UNKNOWN'
        elif account_attempted:
            facts['accountCleanup'] = 'UNKNOWN'
        if fixture is None and facts.get('stage') == 'FRESH_FIXTURE':
            facts['fixtureCleanup'] = 'UNKNOWN'
        if work is not None:
            try:
                need(cgroup is None or facts.get('cgroupCleanup') == 'CLOSED', 'WORK_CLEANUP_UNAVAILABLE', unknown=True)
                current = work.lstat()
                need((current.st_dev, current.st_ino) == work_identity and work.parent == parent, 'WORK_CLEANUP_UNAVAILABLE')
                shutil.rmtree(work)
            except Exception:
                facts['workCleanup'] = 'UNKNOWN'
            else:
                facts['workCleanup'] = 'CLOSED'
    if (facts.get('stage') == 'POSTFLIGHT' and session_terminal and scope_joined and scope_rechecked and browser_closed and fixture_closed
            and facts.get('cgroupCleanup') == 'CLOSED' and facts.get('browserCleanup') == 'CGROUP_AND_UID_EMPTY'
            and facts.get('extensionCustody') == 'EXACT_PACKAGE_BEFORE_AFTER'
            and facts.get('hostForwarding') == 'UNCHANGED'
            and facts.get('relayCleanup') == 'JOINED' and facts.get('scopeCleanup') == 'CLOSED'
            and facts.get('accountCleanup') == 'REMOVED' and facts.get('workCleanup') == 'CLOSED'):
        facts['outcome'] = {'POINTER_OBSERVED_PENDING_OUTER_CUSTODY':'CHROME_POINTER_READ_PREVIEW_OBSERVED', 'MENU_KEYBOARD_OBSERVED_PENDING_OUTER_CUSTODY':'CHROME_MENU_KEYBOARD_READ_PREVIEW_OBSERVED', 'OBSERVED_PENDING_OUTER_CUSTODY':'CHROME_READ_PREVIEW_OBSERVED'}[facts['session']['outcome']]
        for key in ('popupNativeWidth', 'popupNativeHeight'):
            value = (session.get('journey') or {}).get(key)
            if type(value) is int and 0 < value <= 8192:
                facts.setdefault('session', {})[key] = value
    print(json.dumps(facts, sort_keys=True, separators=(',', ':')))
    return 0 if facts['outcome'] in ('CHROME_READ_PREVIEW_OBSERVED','CHROME_POINTER_READ_PREVIEW_OBSERVED','CHROME_MENU_KEYBOARD_READ_PREVIEW_OBSERVED') else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
