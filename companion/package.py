import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from tools.package_source import license_bytes, mapped_member, sha256, source_record

EXTENSION_ID = "ecmebohahpppjkdmbelpjhgjajogncjk"
MEMBERS = {
    "approved-reader-popup.mjs",
    "approved-reader-worker.mjs",
    "approved-reader.html",
    "browser-application-form.mjs",
    "browser-automatic-reader.mjs",
    "browser-configured-reader.mjs",
    "browser-reader-page.mjs",
    "browser-session-wire.mjs",
    "icons/NOTICE.md",
    "icons/kareero-16.png",
    "icons/kareero-32.png",
    "icons/kareero-48.png",
    "manifest.json",
    "popup.css",
}
MANIFEST = {
    "manifest_version": 3,
    "name": "Kareero Companion",
    "version": "0.1.0",
    "description": "Open and read an approved listing or application form.",
    "permissions": ["scripting", "nativeMessaging"],
    "optional_host_permissions": ["https://*/*"],
    "background": {"service_worker": "approved-reader-worker.mjs", "type": "module"},
    "action": {"default_title": "Kareero browser session", "default_popup": "approved-reader.html"},
    "icons": {"16": "icons/kareero-16.png", "32": "icons/kareero-32.png", "48": "icons/kareero-48.png"},
}


def build_zip(source):
    if source.is_symlink() or not source.is_dir():
        raise ValueError("The extension source must be a regular directory.")
    members = {}
    for path in source.rglob("*"):
        name = path.relative_to(source).as_posix()
        if path.is_symlink():
            raise ValueError("The extension source contains a link.")
        if path.is_dir() and name == "icons":
            continue
        if not path.is_file() or name not in MEMBERS:
            raise ValueError("The extension source contains an unexpected member.")
        members[name] = path.read_bytes()
    if members.keys() != MEMBERS:
        raise ValueError("The extension source is missing a required member.")

    manifest = json.loads(members["manifest.json"])
    key = base64.b64decode(manifest.pop("key"), validate=True)
    fingerprint = sha256(key)
    identity = "".join(chr(ord("a") + int(nibble, 16)) for nibble in fingerprint[:32])
    if manifest != MANIFEST or identity != EXTENSION_ID:
        raise ValueError("The extension manifest or development identity differs.")

    evidence = {name: mapped_member("companion/src/" + name, data, "raw") for name, data in members.items()}
    evidence["manifest.json"].update(identity=identity, publicKeySha256=fingerprint)
    members["LICENSE"] = license_bytes(ROOT)
    evidence["LICENSE"] = mapped_member("LICENSE", members["LICENSE"], "lf")
    members["SOURCE.json"] = source_record(ROOT, "companion", "companion/package.py", evidence)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, data in sorted(members.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description="Build the Kareero Companion approved listing reader ZIP.")
    parser.add_argument("output", type=Path)
    parser.add_argument("--expected-sha256")
    args = parser.parse_args()
    payload = build_zip(Path(__file__).resolve().parent / "src")
    digest = hashlib.sha256(payload).hexdigest()
    if args.expected_sha256 is not None and digest != args.expected_sha256:
        parser.error("The package does not match the expected SHA-256.")
    with args.output.open("xb") as file:
        file.write(payload)
    print(digest)


if __name__ == "__main__":
    main()
