#!/usr/bin/env python3
"""Exercise the bundle inspector against explicitly synthetic Apple bundle metadata."""

import importlib.util
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
script = Path(__file__).resolve().parents[2] / "tools/package_safari.py"
spec = importlib.util.spec_from_file_location("safari_pack", script)
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)


class Inspection(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="safari-bundle-shape-")
        self.addCleanup(self.temp.cleanup)
        self.app = Path(self.temp.name) / "Preview.app"
        self.root = self.app / "Contents"
        self.nested = self.root / "PlugIns/Preview.appex/Contents"
        for root, name, ident, kind in ((self.root, "Preview", pack.APP_ID, "APPL"),
                                       (self.nested, "Extension", pack.EXT_ID, "XPC!")):
            directory = root / "MacOS"
            directory.mkdir(parents=True)
            file = directory / name
            file.write_bytes(b"fixture, not a Mach-O")
            file.chmod(0o700)
            info = {"CFBundleIdentifier": ident, "CFBundlePackageType": kind, "CFBundleExecutable": name}
            if kind == "XPC!":
                info["NSExtension"] = {"NSExtensionPointIdentifier": "com.apple.Safari.web-extension",
                                       "NSExtensionPrincipalClass": "Preview_Extension.SafariWebExtensionHandler"}
            (root / "Info.plist").write_bytes(plistlib.dumps(info))
        self.web = self.nested / "Resources"
        pack.stage(self.web)

    def test_resources_zip_repeats_identically_and_never_replaces_a_prior_file(self):
        root = Path(self.temp.name)
        first = pack.archive_resources(root / "first.zip")
        self.assertEqual(first["sha256"], pack.archive_resources(root / "second.zip")["sha256"])
        self.assertEqual(first["resources"], pack.pins())
        with self.assertRaisesRegex(ValueError, "new resources archive"):
            pack.archive_resources(root / "first.zip")

    def test_metadata_and_web_members_are_linked_to_the_named_nested_app(self):
        ext, files = pack.bundle_identity(self.app)
        self.assertEqual(ext, self.nested.parent)
        self.assertEqual(files, [self.root / "MacOS/Preview", self.nested / "MacOS/Extension"])

    def test_wrong_extension_bundle_identifier_is_rejected(self):
        path = self.nested / "Info.plist"
        value = plistlib.loads(path.read_bytes())
        value["CFBundleIdentifier"] = "com.ejupilabs.another.Extension"
        path.write_bytes(plistlib.dumps(value))
        with self.assertRaisesRegex(ValueError, "expected Safari web extension"):
            pack.bundle_identity(self.app)

    def test_non_safari_extension_point_is_rejected(self):
        path = self.nested / "Info.plist"
        value = plistlib.loads(path.read_bytes())
        value["NSExtension"]["NSExtensionPointIdentifier"] = "com.apple.share-services"
        path.write_bytes(plistlib.dumps(value))
        with self.assertRaisesRegex(ValueError, "expected Safari web extension"):
            pack.bundle_identity(self.app)

    def test_extra_extension_is_rejected(self):
        (self.root / "PlugIns/Unknown.appex").mkdir()
        with self.assertRaisesRegex(ValueError, "one embedded"):
            pack.bundle_identity(self.app)

    def test_modified_popup_is_rejected(self):
        (self.web / "popup.mjs").write_text("null", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "approved sources"):
            pack.bundle_identity(self.app)

    def test_extra_browser_script_is_rejected(self):
        (self.web / "background.js").write_text("null", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unexpected native bundle resource"):
            pack.bundle_identity(self.app)

    def test_missing_native_binary_is_rejected(self):
        (self.nested / "MacOS/Extension").unlink()
        with self.assertRaisesRegex(ValueError, "Native executable missing"):
            pack.bundle_identity(self.app)

    def test_no_native_build_output_created_on_an_ineligible_host(self):
        if sys.platform != "darwin":
            path = Path(self.temp.name) / "native"
            with self.assertRaisesRegex(ValueError, "native Apple Silicon Mac"):
                pack.build(path)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
