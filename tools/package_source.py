"""Write the source record for a browser web payload."""

import hashlib
import json

LICENSE_SHA256 = "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def normalize_lf(data):
    return data.replace(b"\r\n", b"\n")


def license_bytes(root):
    path = root / "LICENSE"
    if not path.is_file():
        raise ValueError("The root LICENSE is required.")
    data = normalize_lf(path.read_bytes())
    if sha256(data) != LICENSE_SHA256:
        raise ValueError("The root LICENSE does not match the pinned AGPL-3.0 text.")
    return data


def source_input(path, data, kind):
    return {"path": path, "type": kind, "sha256": sha256(data)}


def mapped_member(source, data, kind):
    return {
        "sha256": sha256(data),
        "transform": "normalize-lf" if kind == "lf" else "copy",
        "inputs": [source_input(source, data, kind)],
    }


def source_record(root, target, builder, members):
    builders = [
        source_input(path, normalize_lf((root / path).read_bytes()), "lf")
        for path in (builder, "tools/package_source.py")
    ]
    record = {
        "formatVersion": 1,
        "repository": "https://github.com/Ejupi-Labs/kareero-browser-extension",
        "target": target,
        "license": {"spdx": "AGPL-3.0-only", "scope": "Kareero project code", "path": "LICENSE"},
        "artworkNotice": "icons/NOTICE.md",
        "builders": builders,
        "members": members,
    }
    return (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")
