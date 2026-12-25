import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import warnings
import zipfile

from verified_archive import open_package


ROOT = Path(__file__).resolve().parents[2]
FILES = (
    "popup.html popup.css popup.mjs listing.mjs listing-delivery-client.mjs "
    "listing-delivery-protocol.mjs listing-delivery-background.mjs "
    "icons/kareero-16.png icons/kareero-32.png icons/kareero-48.png icons/NOTICE.md"
).split()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fixture(profile):
    target = "firefox-paired" if profile == "paired" else "chromium"
    files = FILES + (["firefox-listing-background.mjs", "firefox-transfer-permission.mjs"] if profile == "paired" else [])
    sources = {name: "src/" + name for name in files}
    sources.update({"manifest.json": f"src/manifest.{target}.json", "LICENSE": "LICENSE"})
    members, records = {}, {}
    for name, path in sources.items():
        data = (ROOT / path).read_bytes()
        lf = name == "LICENSE"
        members[name] = data = data.replace(b"\r\n", b"\n") if lf else data
        records[name] = {"sha256": digest(data), "transform": "normalize-lf" if lf else "copy",
                         "inputs": [{"path": path, "type": "lf" if lf else "raw", "sha256": digest(data)}]}
    record = {"formatVersion": 1, "repository": "https://github.com/Ejupi-Labs/kareero-browser-extension",
              "target": target, "license": {"spdx": "AGPL-3.0-only", "scope": "Kareero project code", "path": "LICENSE"},
              "artworkNotice": "icons/NOTICE.md", "members": records, "builders": [{
                  "path": "tools/package.ps1", "type": "lf",
                  "sha256": digest((ROOT / "tools/package.ps1").read_bytes().replace(b"\r\n", b"\n")),
              }]}
    return members, record


class VerifiedArchive(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def write(self, profile, members, record, extra=None):
        extension = "firefox-paired.xpi" if profile == "paired" else "chromium.zip"
        path = self.directory / ("kareero-" + extension)
        serialized = record if isinstance(record, bytes) else json.dumps(record).encode() + b"\n"
        with zipfile.ZipFile(path, "w") as archive, warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for name, data in [*members.items(), ("SOURCE.json", serialized), *([extra] if extra else [])]:
                archive.writestr(name, data)
        return path

    def test_exact_package_bytes_and_archive_digest(self):
        for profile in ("chromium", "paired"):
            with self.subTest(profile=profile):
                members, record = fixture(profile)
                path = self.write(profile, members, record)
                opened, checksum = open_package(ROOT, path, profile)
                self.assertEqual(opened, members | {"SOURCE.json": json.dumps(record).encode() + b"\n"})
                self.assertEqual(checksum, digest(path.read_bytes()))

    def test_refuses_missing_duplicate_traversal_and_foreign_flavor(self):
        for fault in ("missing", "duplicate", "traversal", "foreign", "symlink"):
            with self.subTest(fault=fault):
                members, record = fixture("paired" if fault == "foreign" else "chromium")
                extra = None
                if fault == "missing":
                    members.pop("popup.html")
                if fault == "duplicate":
                    extra = ("popup.html", members["popup.html"])
                if fault == "traversal":
                    extra = ("icons/../../outside", b"foreign")
                if fault == "symlink":
                    entry = zipfile.ZipInfo("popup.html")
                    entry.create_system = 3
                    entry.external_attr = 0o120777 << 16
                    extra = (entry, members.pop("popup.html"))
                with self.assertRaises(ValueError):
                    open_package(ROOT, self.write("chromium", members, record, extra), "chromium")

    def test_refuses_changed_payload_even_with_matching_forged_hash(self):
        members, record = fixture("chromium")
        name = "popup.html"
        members[name] = b"x" + members[name][1:]
        record["members"][name]["sha256"] = digest(members[name])
        record["members"][name]["inputs"][0]["sha256"] = digest(members[name])
        with self.assertRaises(ValueError):
            open_package(ROOT, self.write("chromium", members, record), "chromium")

    def test_refuses_wrong_record_source_duplicate_key_and_corrupt_crc(self):
        for fault in ("source", "duplicate key", "crc", "trailing bytes"):
            with self.subTest(fault=fault):
                members, record = fixture("chromium")
                if fault == "source":
                    record["members"]["manifest.json"]["inputs"][0]["path"] = "src/manifest.firefox.json"
                if fault == "duplicate key":
                    record = ('{"formatVersion":0,' + json.dumps(record)[1:]).encode() + b"\n"
                path = self.write("chromium", members, record)
                if fault == "crc":
                    path.write_bytes(path.read_bytes().replace(members["popup.html"], b"x" + members["popup.html"][1:], 1))
                if fault == "trailing bytes":
                    path.write_bytes(path.read_bytes() + b"extra")
                with self.assertRaises(ValueError):
                    open_package(ROOT, path, "chromium")
