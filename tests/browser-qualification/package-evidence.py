#!/usr/bin/env python3
"""Verify one public listing-preview package and, if necessary, normalize ZIP host metadata."""
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import struct
import sys
import zipfile
import zlib

MAX_ARCHIVE = 128 * 1024
MAX_MEMBER = 64 * 1024
PACKAGES = {
    'chromium': ('kareero-chromium.zip',
                 '5b74fa8bea1c229638055d4232198e1a3f93e013841e6b1f70285c7ee5f15a02',
                 '8c4d8aa3a375e9d289aa7ae0a847f8cfe0eec0e7e3849b0e50bcd8cd944caad0'),
    'firefox': ('kareero-firefox.xpi',
                '15f7a5131f1739cea4f34e6ef9805f2e0f3b25b004ae385324daac7778b6108f',
                '373fa43ea79fc8cd2e4da4c360de5e8d3dbbbc263396ca2250de58f55e358ac9'),
}
SHARED = {
    'popup.html': '3480067d4321071dde405545378661bd041403e5fc9ad80dcd730a399aaf28e4',
    'popup.css': '9517019f74fbc1dfcf804dc4c533f909b79d659309288ce4bc39b12b69341fa1',
    'popup.mjs': 'aa4ab3d07dbaff9a1c64de1cfea415a95391cbeade12cc113703a987d132b353',
    'listing.mjs': 'a6c3c97f72025b5fac88630cc0705407dc3cfd3087b920f9bcff30fbbd173f39',
    'icons/kareero-16.png': 'eeb459bcdab0bff34fad7a9b4df0eef0d10fb3c3808499076be88fa799fb5dc1',
    'icons/kareero-32.png': 'a98d07dc3816d01f8d4c6fd928fa19f814ddb7eb92f94a6f383d46d9ed62a1a6',
    'icons/kareero-48.png': '3d61c299053b9b92f8caf3d217fb7a1da4f9fc46d6a1b6634d5f97d0df559c8d',
    'icons/NOTICE.md': '49b11d5e6d3e683de19f84ff486484b12b6c8854c5ca6115b567260d3a6478cb',
}


class Unavailable(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Unavailable(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def approved_archive(raw, engine):
    require(22 < len(raw) <= MAX_ARCHIVE, 'ARCHIVE_SIZE_UNAVAILABLE')
    _, expected, manifest = PACKAGES[engine]
    expected_members = {'manifest.json': manifest, **SHARED}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        require(not archive.comment and [member.filename for member in members] == list(expected_members),
                'MEMBERS_MISMATCH')
        for member in members:
            require(member.create_system in (0, 3) and
                    (member.create_system != 3 or stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG)) and
                    member.date_time == (2000, 1, 1, 0, 0, 0) and
                    member.compress_type == zipfile.ZIP_DEFLATED and
                    member.flag_bits == 0 and not member.extra and not member.comment and
                    0 < member.file_size <= MAX_MEMBER and 0 < member.compress_size <= MAX_ARCHIVE,
                    'MEMBER_METADATA_MISMATCH')
            with archive.open(member) as content:
                leaf = content.read(MAX_MEMBER + 1)
            require(len(leaf) == member.file_size and sha(leaf) == expected_members[member.filename],
                    'MEMBER_BYTES_MISMATCH')
    if sha(raw) == expected:
        return raw, 'EXACT'
    # .NET writes the producing OS and default file modes into the central records.
    # Alter only those fields and require byte equality by the original full hash.
    output = bytearray(raw)
    end = len(output) - 22
    signature, disk, cd_disk, this_count, count, size, offset, comment = struct.unpack_from('<4s4H2LH', output, end)
    require(signature == b'PK\x05\x06' and (disk, cd_disk, comment) == (0, 0, 0) and
            this_count == count == len(members) and offset + size == end, 'CENTRAL_DIRECTORY_UNAVAILABLE')
    for member in members:
        require(offset + 46 <= end and output[offset:offset+4] == b'PK\x01\x02', 'CENTRAL_DIRECTORY_UNAVAILABLE')
        name, extra, note = struct.unpack_from('<HHH', output, offset + 28)
        start = offset + 46
        require(not extra and not note and start + name <= end and
                output[start:start+name] == member.filename.encode('ascii') and
                output[offset + 5] == member.create_system, 'CENTRAL_DIRECTORY_UNAVAILABLE')
        output[offset + 5] = 0
        output[offset + 38:offset + 42] = bytes(4)
        offset = start + name
    require(offset == end and sha(output) == expected, 'APPROVED_DIGEST_UNAVAILABLE')
    return bytes(output), 'NORMALIZED_HOST_METADATA'


def run(engine):
    root = Path.cwd()
    owner = os.geteuid()
    location = root.lstat()
    require(stat.S_ISDIR(location.st_mode) and location.st_uid == owner and
            stat.S_IMODE(location.st_mode) == 0o700, 'WORKSPACE_UNAVAILABLE')
    leaf, digest, _ = PACKAGES[engine]
    with os.fdopen(os.open(root / leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as source:
        metadata = os.fstat(source.fileno())
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1 and
                metadata.st_uid == owner and 22 < metadata.st_size <= MAX_ARCHIVE, 'SOURCE_UNAVAILABLE')
        contents = source.read(MAX_ARCHIVE + 1)
        require(len(contents) == metadata.st_size, 'SOURCE_UNAVAILABLE')
    canonical, mode = approved_archive(contents, engine)
    output = root / ('approved-' + leaf)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(output, flags, 0o600), 'wb') as destination:
        destination.write(canonical)
    with os.fdopen(os.open(output, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as retained:
        check = os.fstat(retained.fileno())
        require(stat.S_ISREG(check.st_mode) and check.st_nlink == 1 and check.st_uid == owner and
                check.st_size == len(canonical) and sha(retained.read(MAX_ARCHIVE + 1)) == digest,
                'RETAINED_ARCHIVE_UNAVAILABLE')
    return mode, digest


def main(argv):
    facts = {'schema': 'listing-preview-package-evidence-v1', 'outcome': 'INCOMPLETE'}
    if len(argv) != 1 or argv[0] not in PACKAGES:
        facts['reason'] = 'EXPLICIT_ENGINE_REQUIRED'
    elif sys.platform != 'linux':
        facts['reason'] = 'HOST_PLATFORM_UNAVAILABLE'
    else:
        facts['engine'] = argv[0]
        try:
            mode, digest = run(argv[0])
            facts.update(outcome='APPROVED_ARCHIVE', mode=mode, sha256=digest)
        except Unavailable as exc:
            facts['reason'] = str(exc)
        except (OSError, ValueError, RuntimeError, EOFError, struct.error, zipfile.BadZipFile, zlib.error):
            facts['reason'] = 'ARCHIVE_UNAVAILABLE'
    print(json.dumps(facts, sort_keys=True, separators=(',', ':')))
    return 0 if facts['outcome'] == 'APPROVED_ARCHIVE' else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
