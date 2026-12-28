"""Build and check exactly one synthetic extension package before extraction."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import zipfile

ID = 'ecmebohahpppjkdmbelpjhgjajogncjk'
LICENSE = '0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0'
ICONS = {'icons/NOTICE.md', 'icons/kareero-16.png', 'icons/kareero-32.png', 'icons/kareero-48.png'}
FULL = ICONS | {'manifest.json', 'browser-session.html', 'browser-session-popup.mjs', 'browser-session.mjs',
 'browser-session-page.mjs', 'browser-session-wire.mjs', 'browser-session-portal.mjs', 'browser-configured-reader.mjs',
 'browser-reader-page.mjs', 'browser-automatic-reader.mjs', 'browser-application-form.mjs',
 'browser-hosted-application.mjs', 'browser-lever-receipt.mjs', 'browser-portal-isolated.js', 'popup.css'}
READER = ICONS | {'manifest.json', 'approved-reader-popup.mjs', 'approved-reader-worker.mjs', 'approved-reader.html',
 'browser-application-form.mjs', 'browser-automatic-reader.mjs', 'browser-configured-reader.mjs',
 'browser-reader-page.mjs', 'browser-session-wire.mjs', 'popup.css'}
MAX_ARCHIVE = 8 * 1024 * 1024
MAX_MEMBER = 2 * 1024 * 1024


def fail():
    raise ValueError('package verification failed')


def digest(value):
    return hashlib.sha256(value).hexdigest()


def read(root, name):
    path = root
    for part in name.split('/'):
        path = path / part
        if path.is_symlink():
            fail()
    if not path.is_file() or path.stat().st_size > MAX_MEMBER:
        fail()
    return path.read_bytes()


def lf(data):
    return data.replace(b'\r\n', b'\n')


def source_input(path, data, kind):
    return {'path': path, 'type': kind, 'sha256': digest(data)}


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            fail()
        result[key] = value
    return result


def load(data):
    return json.loads(data.decode('utf-8'), object_pairs_hook=pairs)


def runtime_members(package, attachment):
    if attachment:
        if package != 'full':
            fail()
        return FULL | {'browser-session-attachment.mjs'}
    return FULL if package == 'full' else READER


def verify(source, payload, package, *, attachment=False):
    if (package not in ('full', 'reader') or len(payload) > MAX_ARCHIVE or len(payload) < 22
            or payload[-22:-18] != b'PK\x05\x06' or payload[-2:] != b'\x00\x00'):
        fail()
    allowed = runtime_members(package, attachment) | {'SOURCE.json', 'LICENSE'}
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        infos = archive.infolist()
        if (len(infos) != len(allowed) or {i.filename for i in infos} != allowed
                or sum(i.file_size for i in infos) > MAX_ARCHIVE):
            fail()
        entries = {}
        for info in infos:
            mode = info.external_attr >> 16
            if (info.filename in entries or info.flag_bits & 1 or info.is_dir() or info.file_size > MAX_MEMBER
                    or info.compress_size > MAX_ARCHIVE or stat.S_ISLNK(mode)
                    or info.compress_type != (zipfile.ZIP_DEFLATED if package == 'full' else zipfile.ZIP_STORED)
                    or (stat.S_IFMT(mode) not in (0, stat.S_IFREG))
                    or info.date_time != ((2000, 1, 1, 0, 0, 0) if package == 'full' else (1980, 1, 1, 0, 0, 0))):
                fail()
            entries[info.filename] = archive.read(info)
    if digest(entries['LICENSE']) != LICENSE or entries['LICENSE'] != lf(read(source, 'LICENSE')):
        fail()
    manifest = load(entries['manifest.json'])
    original_manifest = load(read(source, ('src/manifest.browser-session.json' if package == 'full' else 'companion/src/manifest.json')))
    key = read(source, 'tools/companion-development-public-key.txt').decode('ascii').strip()
    der = base64.b64decode(key, validate=True)
    if ''.join(chr(97 + int(c, 16)) for c in digest(der)[:32]) != ID:
        fail()
    if package == 'full':
        original_manifest['key'] = key
    if manifest != original_manifest or manifest.get('key') != key or manifest.get('manifest_version') != 3:
        fail()
    if manifest.get('permissions') != (['activeTab', 'scripting', 'nativeMessaging'] if package == 'full' else ['scripting', 'nativeMessaging']):
        fail()
    if manifest.get('optional_host_permissions') != ['https://*/*'] or any(k in manifest for k in ('host_permissions', 'content_scripts', 'externally_connectable')):
        fail()
    if package == 'full' and (manifest.get('optional_permissions') != ['webRequest'] or
                              manifest.get('action', {}).get('default_popup') != 'browser-session.html' or
                              manifest.get('background') != {'service_worker': 'browser-session.mjs', 'type': 'module'}):
        fail()
    record = load(entries['SOURCE.json'])
    if set(record) != {'formatVersion', 'repository', 'target', 'license', 'artworkNotice', 'builders', 'members'} or \
       record['formatVersion'] != 1 or record['repository'] != 'https://github.com/Ejupi-Labs/kareero-browser-extension' or \
       record['target'] != ('browser-session' if package == 'full' else 'companion') or \
       record['license'] != {'spdx': 'AGPL-3.0-only', 'scope': 'Kareero project code', 'path': 'LICENSE'} or \
       record['artworkNotice'] != 'icons/NOTICE.md' or set(record['members']) != allowed - {'SOURCE.json'}:
        fail()
    builders = ['tools/package.ps1'] if package == 'full' else ['companion/package.py', 'tools/package_source.py']
    if record['builders'] != [source_input(p, lf(read(source, p)), 'lf') for p in builders]:
        fail()
    for name in allowed - {'SOURCE.json'}:
        member = record['members'][name]
        if member.get('sha256') != digest(entries[name]):
            fail()
        if package == 'full' and name in ('manifest.json', 'browser-portal-isolated.js'):
            continue
        path = 'LICENSE' if name == 'LICENSE' else ('src/' if package == 'full' else 'companion/src/') + name
        kind = 'lf' if name == 'LICENSE' else 'raw'
        data = read(source, path)
        if kind == 'lf':
            data = lf(data)
        expected = {'sha256': digest(data), 'transform': 'normalize-lf' if kind == 'lf' else 'copy',
                    'inputs': [source_input(path, data, kind)]}
        if package == 'reader' and name == 'manifest.json':
            expected.update(identity=ID, publicKeySha256=digest(der))
        if member != expected or entries[name] != data:
            fail()
    if package == 'full':
        paths = ['src/browser-hosted-application.mjs', 'src/browser-portal-page.mjs', 'src/browser-portal-isolated.js']
        route, page, isolated = [lf(read(source, p)).decode('utf-8') for p in paths]
        first, second = 'export function hostedApplicationRoute', 'export function createPortalFormEvaluator'
        imp = "import { hostedApplicationRoute } from './browser-hosted-application.mjs';"
        if route.count(first) != 1 or page.count(second) != 1 or not page.startswith(imp):
            fail()
        assembled = ("(() => {\n'use strict';\n" + '\n'.join([route.replace(first, first[7:]),
                    page[len(imp):].replace(second, second[7:]), isolated]) + '\n})();\n').encode('utf-8')
        portal = {'sha256': digest(assembled), 'transform': 'assemble-portal',
                  'inputs': [source_input(p, lf(read(source, p)), 'lf') for p in paths]}
        manifest_record = {'sha256': digest(entries['manifest.json']), 'transform': 'browser-session-manifest',
            'inputs': [source_input('src/manifest.browser-session.json', lf(read(source, 'src/manifest.browser-session.json')), 'lf'),
                       source_input('tools/companion-development-public-key.txt', der, 'public-key')], 'identity': ID}
        if entries['browser-portal-isolated.js'] != assembled or record['members']['browser-portal-isolated.js'] != portal or record['members']['manifest.json'] != manifest_record:
            fail()
    membership = ''.join(name + '\n' for name in sorted(allowed)).encode('ascii')
    return entries, {'archive': digest(payload), 'manifest': digest(entries['manifest.json']), 'membership': digest(membership)}


def extract(destination, entries):
    directories = {destination}
    for name, data in entries.items():
        parts = name.split('/')
        if (not parts or any(part in ('', '.', '..') for part in parts)
                or not isinstance(data, bytes)):
            fail()
        path = destination.joinpath(*parts)
        path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        parent = path.parent
        while parent != destination:
            if not stat.S_ISDIR(parent.lstat().st_mode):
                fail()
            directories.add(parent)
            parent = parent.parent
        with path.open('xb') as file:
            file.write(data)
        path.chmod(0o644)
    for directory in directories:
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode):
            fail()
        directory.chmod(0o755)
    for directory in directories:
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o755:
            fail()
    for name in entries:
        info = destination.joinpath(*name.split('/')).lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o644:
            fail()


def prepare(source: Path, destination: Path, package: str, *, attachment=False):
    try:
        if not isinstance(source, Path) or not isinstance(destination, Path) or not source.is_absolute() or not destination.is_absolute() or source.is_symlink() or not source.is_dir() or package not in ('full', 'reader'):
            fail()
        destination.mkdir(mode=0o755)
        try:
            stage = destination / '.stage'
            stage.mkdir(mode=0o700)
            env = {'PATH': '/usr/bin:/bin', 'HOME': str(stage), 'XDG_CONFIG_HOME': str(stage),
                   'XDG_CACHE_HOME': str(stage), 'XDG_DATA_HOME': str(stage), 'TMPDIR': str(stage),
                   'POWERSHELL_TELEMETRY_OPTOUT': '1', 'DOTNET_CLI_TELEMETRY_OPTOUT': '1', 'LANG': 'C.UTF-8'}
            subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-NonInteractive', '-File', str(source / 'tools/package.ps1'),
                            '-OutputDirectory', str(stage), '-BrowserSession' if package == 'full' else '-Companion'],
                           cwd=stage, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60, check=True)
            archive = stage / ('kareero-browser-session.zip' if package == 'full' else 'kareero-companion.zip')
            if archive.is_symlink() or not archive.is_file() or archive.stat().st_size > MAX_ARCHIVE:
                fail()
            entries, evidence = verify(source, archive.read_bytes(), package, attachment=attachment)
            shutil.rmtree(stage)
            extract(destination, entries)
            return evidence
        except BaseException:
            shutil.rmtree(destination)
            raise
    except Exception:
        raise ValueError('package verification failed') from None
