"""Offline admission of the two sources and the pinned Chrome for Testing archive."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import zipfile

ORIGINAL = '5e7b2de77d24e358421eb8a0311de217372f0f4c'
CHANGED = '8820c821cd01cfad3d84a678dcf8a5521927833d'
TREES = {ORIGINAL: '2df5fea4eac9260be1bb98471ff76ec2db3b2900',
         CHANGED: '0694508b321e18ff285bb6961e318574c87371b2'}
REPO = 'Ejupi-Labs/kareero-browser-extension'
REF = 'refs/heads/exercise-a-site-decision-in-the-real-toolbar'
RECEIPT_REF = 'refs/heads/inspect-the-selected-application-from-the-browser-toolbar'
RECEIPT = os.environ.get('GITHUB_REF') == RECEIPT_REF
RECEIPT_HEADS = {
    'return-to-the-approved-page-after-a-permission-decision': CHANGED,
    'keep-the-chosen-tab-through-receipt-verification': '87238bf8303f692b851c71dbeb8618397d12b0a8',
}
if RECEIPT:
    ORIGINAL, CHANGED = RECEIPT_HEADS.values()
    TREES = {ORIGINAL: TREES[ORIGINAL], CHANGED: '53a1ee8a2c9f872c5c08476c3f197ab33c76d4d1'}
WORKFLOW = '.github/workflows/checks.yml'
CHROME_SIZE = 209036698
CHROME_SHA256 = '6b10f4a9d82f26bff4c2ad4884f3ff955245de7cd8c9ec0745eee485fdd2f4eb'
MAX_FILES = 2048
MAX_TOTAL = 1024 * 1024 * 1024
MAX_MEMBER = 512 * 1024 * 1024


def require(value):
    if not value:
        raise ValueError('subject admission failed')


def revisions():
    return {'original': ORIGINAL, 'changed': CHANGED}


def unique(items):
    result = {}
    for key, value in items:
        require(key not in result)
        result[key] = value
    return result


def event_ok(env, event, root, ref=REF):
    sha = env.get('GITHUB_SHA', '')
    require(re.fullmatch(r'[0-9a-f]{40}', sha) is not None)
    expected = {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REPOSITORY': REPO,
                'GITHUB_REF': ref, 'GITHUB_REF_TYPE': 'branch', 'GITHUB_RUN_ATTEMPT': '1',
                'GITHUB_WORKFLOW': 'Companion checks', 'GITHUB_WORKFLOW_SHA': sha,
                'GITHUB_WORKFLOW_REF': f'{REPO}/{WORKFLOW}@{ref}', 'GITHUB_WORKSPACE': str(root)}
    require(all(env.get(name) == value for name, value in expected.items()))
    require(type(event) is dict and type(event.get('inputs')) is dict
            and event['inputs'] == {'verified_revision': sha}
            and type(event.get('repository')) is dict and event['repository'].get('full_name') == REPO
            and event.get('ref') in (ref, ref.removeprefix('refs/heads/')))
    return sha


def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=20, check=True, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
                                                      'GIT_CONFIG_NOSYSTEM': '1', 'HOME': '/nonexistent'})
    require(len(result.stdout) <= 1024 * 1024)
    return result.stdout


def allowed(name):
    return (name == 'specs/browser-agent-session/check-a-site-decision-in-the-real-toolbar.md'
            or (RECEIPT and name == 'specs/browser-agent-session/check-the-receipt-choice-before-attaching.md')
            or name == '.github/workflows/checks.yml'
            or re.fullmatch(r'tests/approved-toolbar/[a-z][a-z0-9_]*\.(?:py|sh)', name) is not None)


def check(root: Path):
    try:
        require(isinstance(root, Path) and root.is_absolute() and root.resolve() == root
                and (root / '.git').is_dir() and not (root / '.git').is_symlink())
        event_file = Path(os.environ.get('GITHUB_EVENT_PATH', ''))
        require(event_file.is_absolute() and not event_file.is_symlink() and event_file.is_file()
                and event_file.stat().st_size <= 1024 * 1024)
        event = json.loads(event_file.read_text('utf-8'), object_pairs_hook=unique)
        head = event_ok(os.environ, event, root, RECEIPT_REF if RECEIPT else REF)
        if RECEIPT:
            require(os.environ.get('GITHUB_REPOSITORY_OWNER') == 'Ejupi-Labs')
            require(re.fullmatch('[1-9][0-9]{0,18}', os.environ.get('GITHUB_RUN_ID', '')))
            for name, revision in {**RECEIPT_HEADS, RECEIPT_REF.removeprefix('refs/heads/'): head}.items():
                require(git(root, 'rev-parse', '--verify', 'refs/remotes/origin/' + name).decode().strip() == revision)
            git(root, 'merge-base', '--is-ancestor', '739a18ec811f71826b0b179a504a5e9fff54dc16', head)
        require(git(root, 'rev-parse', '--verify', 'HEAD').decode('ascii').strip() == head)
        require(git(root, 'status', '--porcelain=v1', '--untracked-files=all') == b'')
        for commit, tree in TREES.items():
            require(git(root, 'rev-parse', '--verify', commit + '^{tree}').decode('ascii').strip() == tree)
        git(root, 'merge-base', '--is-ancestor', ORIGINAL, CHANGED)
        git(root, 'merge-base', '--is-ancestor', CHANGED, head)
        changes = git(root, 'diff', '--name-only', '--no-renames', '-z', CHANGED, head).split(b'\0')
        require(all(allowed(path.decode('utf-8')) for path in changes if path))
        require(not any(line.startswith(b'160000 ') for line in git(root, 'ls-files', '--stage').splitlines()))
        return revisions()
    except Exception:
        raise ValueError('subject admission failed') from None


def inventory(infos):
    require(0 < len(infos) <= MAX_FILES)
    seen, size = set(), 0
    for info in infos:
        name = info.filename
        parts = name.rstrip('/').split('/')
        mode = info.external_attr >> 16
        require(type(name) is str and len(name) <= 240 and name.startswith('chrome-linux64/')
                and all(part not in ('', '.', '..') and len(part) <= 120
                        and re.fullmatch(r'[A-Za-z0-9._+@-]+', part) for part in parts)
                and name not in seen and not (info.flag_bits & 1)
                and not (mode & 0o7000) and stat.S_IFMT(mode) in (0, stat.S_IFREG, stat.S_IFDIR)
                and 0 <= info.file_size <= MAX_MEMBER)
        require(info.is_dir() == name.endswith('/') and (not info.is_dir() or info.file_size == 0))
        seen.add(name)
        size += info.file_size
        require(size <= MAX_TOTAL)
    require('chrome-linux64/chrome' in seen)
    return seen


def archive_digest(file, size, expected):
    require(type(size) is int and size > 0 and type(expected) is str
            and re.fullmatch(r'[0-9a-f]{64}', expected) is not None)
    digest = hashlib.sha256()
    remaining = size
    while remaining:
        maximum = min(1024 * 1024, remaining)
        block = file.read(maximum)
        require(type(block) is bytes and 0 < len(block) <= maximum)
        digest.update(block)
        remaining -= len(block)
    require(file.read(1) == b'' and digest.hexdigest() == expected)


def chrome(archive: Path, destination: Path):
    try:
        require(isinstance(archive, Path) and archive.is_absolute() and isinstance(destination, Path)
                and destination.is_absolute() and not archive.is_symlink())
        fd = os.open(archive, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as file:
            before = os.fstat(file.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size == CHROME_SIZE)
            archive_digest(file, CHROME_SIZE, CHROME_SHA256)
            file.seek(0)
            with zipfile.ZipFile(file) as bundle:
                inventory(bundle.infolist())
                destination.mkdir(mode=0o755)
                try:
                    for info in bundle.infolist():
                        target = destination.joinpath(*PurePosixPath(info.filename).parts)
                        if info.is_dir():
                            target.mkdir(mode=0o755, parents=True, exist_ok=True)
                            target.chmod(0o755)
                            continue
                        target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                        with bundle.open(info) as source, target.open('xb') as output:
                            remaining = info.file_size
                            while remaining:
                                data = source.read(min(1024 * 1024, remaining))
                                require(bool(data))
                                output.write(data)
                                remaining -= len(data)
                            require(source.read(1) == b'')
                        mode = info.external_attr >> 16
                        target.chmod(0o755 if mode & 0o111 or info.filename == 'chrome-linux64/chrome' else 0o644)
                    for directory, _, _ in os.walk(destination):
                        Path(directory).chmod(0o755)
                    after = os.fstat(file.fileno())
                    require((after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) ==
                            (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns))
                except BaseException:
                    shutil.rmtree(destination)
                    raise
    except Exception:
        raise ValueError('subject admission failed') from None
