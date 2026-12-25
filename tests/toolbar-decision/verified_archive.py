"""Verify the toolbar package against the exact, independently pinned checkout."""

import hashlib
from io import BytesIO
import json
from pathlib import Path
import stat
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as CompressionError


BASE = (
    "popup.html popup.css popup.mjs listing.mjs listing-delivery-client.mjs "
    "listing-delivery-protocol.mjs listing-delivery-background.mjs "
    "icons/kareero-16.png icons/kareero-32.png icons/kareero-48.png icons/NOTICE.md"
).split()
PAIRED = ["firefox-listing-background.mjs", "firefox-transfer-permission.mjs"]
RECORD = "SOURCE.json"
ARCHIVE_LIMIT = 2 * 1024 * 1024
RECORD_LIMIT = 64 * 1024
LICENSE_SHA256 = "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"


def require(condition):
    if not condition:
        raise ValueError("Invalid toolbar package")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_bounded(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit)
    return data


def source_bytes(root, relative, kind):
    path = (root / relative).resolve(strict=True)
    require(path.is_relative_to(root) and path.is_file())
    data = read_bounded(path, ARCHIVE_LIMIT)
    return data.replace(b"\r\n", b"\n") if kind == "lf" else data


def source_input(path, kind, data):
    return {"path": path, "type": kind, "sha256": sha256(data)}


def expected_sources(root, target):
    mapping = {name: "src/" + name for name in BASE + (PAIRED if target == "firefox-paired" else [])}
    mapping.update({"manifest.json": f"src/manifest.{target}.json", "LICENSE": "LICENSE"})
    content, evidence = {}, {}
    for member, path in mapping.items():
        kind = "lf" if member == "LICENSE" else "raw"
        data = content[member] = source_bytes(root, path, kind)
        item = source_input(path, kind, data)
        evidence[member] = {"sha256": item["sha256"],
                            "transform": "normalize-lf" if kind == "lf" else "copy", "inputs": [item]}
    require(sha256(content["LICENSE"]) == LICENSE_SHA256)
    builder = "tools/package.ps1"
    return content, {
        "formatVersion": 1, "repository": "https://github.com/Ejupi-Labs/kareero-browser-extension",
        "target": target, "license": {"spdx": "AGPL-3.0-only", "scope": "Kareero project code", "path": "LICENSE"},
        "artworkNotice": "icons/NOTICE.md", "members": evidence,
        "builders": [source_input(builder, "lf", source_bytes(root, builder, "lf"))],
    }


def unique_object(items):
    result = dict(items)
    require(len(result) == len(items))
    return result


def open_package(root: Path, archive: Path, profile: str) -> tuple[dict[str, bytes], str]:
    """Return original member bytes and the SHA-256 of the same archive read."""
    require(profile in ("chromium", "paired"))
    target = "chromium" if profile == "chromium" else "firefox-paired"
    require(archive.name == f"kareero-{target}." + ("zip" if profile == "chromium" else "xpi"))
    try:
        raw = read_bounded(archive, ARCHIVE_LIMIT)
        require(raw.startswith(b"PK\x03\x04") and raw[-22:-18] == b"PK\x05\x06" and raw[-2:] == b"\x00\x00")
        expected, expected_record = expected_sources(root.resolve(strict=True), target)
        with ZipFile(BytesIO(raw)) as package:
            entries = package.infolist()
            names = {entry.orig_filename for entry in entries}
            require(len(entries) == len(names) and names == expected.keys() | {RECORD})
            require(min(entry.header_offset for entry in entries) == 0)
            members = {}
            for entry in entries:
                name = entry.orig_filename
                require(entry.filename == name and not entry.is_dir() and not entry.flag_bits & 1 and
                        stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFREG) and
                        entry.compress_type in (ZIP_STORED, ZIP_DEFLATED))
                require(0 < entry.file_size <= RECORD_LIMIT if name == RECORD else
                        entry.file_size == len(expected[name]))
                members[name] = package.read(entry)
                if name != RECORD:
                    require(members[name] == expected[name])
        serialized = members[RECORD]
        require(serialized.startswith(b"{") and serialized.endswith(b"\n") and b"\r" not in serialized)
        record = json.loads(serialized.decode("utf-8"), object_pairs_hook=unique_object)
        require(record == expected_record and type(record["formatVersion"]) is int)
        return members, sha256(raw)
    except (OSError, BadZipFile, CompressionError, RuntimeError, EOFError) as error:
        raise ValueError("Invalid toolbar package") from error
