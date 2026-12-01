#!/usr/bin/env python3
"""Private before/after binding of the exact approved unpacked Chrome package."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

EXPECTED = {
    'manifest.json': '8c4d8aa3a375e9d289aa7ae0a847f8cfe0eec0e7e3849b0e50bcd8cd944caad0',
    'popup.html': '3480067d4321071dde405545378661bd041403e5fc9ad80dcd730a399aaf28e4',
    'popup.css': '9517019f74fbc1dfcf804dc4c533f909b79d659309288ce4bc39b12b69341fa1',
    'popup.mjs': 'aa4ab3d07dbaff9a1c64de1cfea415a95391cbeade12cc113703a987d132b353',
    'listing.mjs': 'a6c3c97f72025b5fac88630cc0705407dc3cfd3087b920f9bcff30fbbd173f39',
    'icons/kareero-16.png': 'eeb459bcdab0bff34fad7a9b4df0eef0d10fb3c3808499076be88fa799fb5dc1',
    'icons/kareero-32.png': 'a98d07dc3816d01f8d4c6fd928fa19f814ddb7eb92f94a6f383d46d9ed62a1a6',
    'icons/kareero-48.png': '3d61c299053b9b92f8caf3d217fb7a1da4f9fc46d6a1b6634d5f97d0df559c8d',
    'icons/NOTICE.md': '49b11d5e6d3e683de19f84ff486484b12b6c8854c5ca6115b567260d3a6478cb',
}


class ProbeError(ValueError):
    pass


def probe(token, uid, gid):
    if os.geteuid() != 0 or not re.fullmatch(r'[0-9a-f]{32}', token) or min(uid, gid) <= 0:
        raise ProbeError('SCOPE')
    root = Path('/run') / ('kar17-hosted-' + token) / 'extension'
    identities = []
    for folder in (root, root / 'icons'):
        item = folder.lstat()
        if not (stat.S_ISDIR(item.st_mode) and item.st_uid == uid and item.st_gid == gid
                and stat.S_IMODE(item.st_mode) == 0o500 and os.path.realpath(folder) == str(folder)):
            raise ProbeError('DIRECTORY')
        identities.append((str(folder.relative_to(root)), item.st_dev, item.st_ino))
    if (set(os.listdir(root)) != {'manifest.json', 'popup.html', 'popup.css', 'popup.mjs', 'listing.mjs', 'icons'}
            or set(os.listdir(root / 'icons')) != {'kareero-16.png', 'kareero-32.png', 'kareero-48.png', 'NOTICE.md'}):
        raise ProbeError('MEMBERSHIP')
    for name, expected in EXPECTED.items():
        fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as leaf:
            before = os.fstat(leaf.fileno())
            if not (stat.S_ISREG(before.st_mode) and before.st_uid == uid and before.st_gid == gid
                    and before.st_nlink == 1 and stat.S_IMODE(before.st_mode) == 0o444
                    and 0 < before.st_size <= 65536):
                raise ProbeError('LEAF_METADATA')
            raw = leaf.read(65537)
            after = os.fstat(leaf.fileno())
            if (len(raw) != before.st_size or hashlib.sha256(raw).hexdigest() != expected
                    or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
                raise ProbeError('LEAF_CONTENT')
            identities.append((name, before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns))
    return hashlib.sha256(json.dumps(identities, separators=(',', ':')).encode()).hexdigest()


def main(args):
    try:
        digest = probe(args[0], int(args[1]), int(args[2])) if len(args) == 3 else None
        result = {'outcome': 'PACKAGE_BOUND', 'binding': digest} if digest else {'outcome': 'UNAVAILABLE'}
    except ProbeError as exc:
        result = {'outcome': 'UNAVAILABLE', 'reason': str(exc)}
    except (OSError, ValueError, UnicodeError, IndexError, TypeError):
        result = {'outcome': 'UNAVAILABLE', 'reason': 'IO_OR_INVALID'}
    print(json.dumps(result, sort_keys=True, separators=(',', ':')))
    return 0 if result['outcome'] == 'PACKAGE_BOUND' else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
