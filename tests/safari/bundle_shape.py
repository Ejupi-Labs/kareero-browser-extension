#!/usr/bin/env python3
"""Exercise the bundle inspector against explicitly synthetic Apple bundle metadata."""

from pathlib import Path
import plistlib
import hashlib
import json
import shutil
import subprocess
from unittest.mock import patch
import sys
import tempfile
import unittest
import zipfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools import package_safari as pack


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

    def generated_build(self, *, extra_app=False, wrong_effective_id=False, rename_embedding=False,
                        settings_for_another_target=False):
        root = Path(self.temp.name) / "native"
        calls = []
        products = {
            "Host for macOS": ("application", "app", "Preview.app"),
            "Independent extension target name": ("app-extension", "appex", "Preview.appex"),
        }
        if extra_app:
            products["Another host"] = products["Host for macOS"]

        def settings(target, arguments):
            kind, suffix, product = products[target]
            bundle_id = "generated.host" if suffix == "app" else "generated.plugin"
            overrides = dict(arg.split("=", 1) for arg in arguments if "=" in arg)
            if "PRODUCT_BUNDLE_IDENTIFIER" in overrides:
                self.assertEqual(overrides["PRODUCT_BUNDLE_IDENTIFIER"],
                                 "$(KAREERO_BUNDLE_IDENTIFIER_$(WRAPPER_EXTENSION))")
                bundle_id = overrides["KAREERO_BUNDLE_IDENTIFIER_" + suffix]
                if wrong_effective_id and suffix == "appex":
                    bundle_id = pack.APP_ID
            return {"target": target, "buildSettings": {
                "TARGET_NAME": target, "PRODUCT_TYPE": "com.apple.product-type." + kind,
                "PLATFORM_NAME": "macosx", "WRAPPER_EXTENSION": suffix,
                "FULL_PRODUCT_NAME": product, "PRODUCT_BUNDLE_IDENTIFIER": bundle_id,
            }}

        def query(args):
            if "-list" in args:
                return json.dumps({"project": {"targets": list(products), "schemes": ["Preview Scheme"]}})
            if "-showBuildSettings" in args:
                if "-alltargets" in args:
                    return json.dumps([settings("Host for macOS", args)])
                target = args[args.index("-target") + 1]
                row = settings(target, args)
                if settings_for_another_target:
                    row["buildSettings"]["TARGET_NAME"] = "Unrelated target"
                return json.dumps([row])
            if args[0] == "lipo":
                return "arm64"
            if args == ["xcodebuild", "-version"]:
                return "Synthetic toolchain"
            self.fail("Unexpected build query")

        def run(args, **kwargs):
            if args[:2] == ["xcrun", "safari-web-extension-packager"]:
                project_root = Path(args[args.index("--project-location") + 1])
                (project_root / "Generated.xcodeproj").mkdir()
                (project_root / "SafariWebExtensionHandler.swift").touch()
                return
            self.assertEqual(args[0], "xcodebuild")
            self.assertIn("build", args)
            self.assertEqual(args[args.index("-target") + 1], "Host for macOS")
            self.assertEqual(settings("Host for macOS", args)["buildSettings"]["PRODUCT_BUNDLE_IDENTIFIER"], pack.APP_ID)
            self.assertEqual(settings("Independent extension target name", args)["buildSettings"]["PRODUCT_BUNDLE_IDENTIFIER"], pack.EXT_ID)
            self.assertIn("CODE_SIGNING_ALLOWED=NO", args)
            self.assertIn("CODE_SIGNING_REQUIRED=NO", args)
            calls.append("build")
            app = root / "Products" / self.app.name
            shutil.copytree(self.app, app)
            if rename_embedding:
                plugin = app / "Contents/PlugIns/Preview.appex"
                plugin.rename(plugin.with_name("Unrelated.appex"))

        with patch.object(pack, "apple_worker"), patch.object(pack, "output", side_effect=query), \
                patch.object(pack.subprocess, "run", side_effect=run):
            self.build_calls = calls
            return pack.build(root)

    def test_individual_product_targets_get_their_distinct_ids_and_build_together(self):
        result = self.generated_build()
        self.assertEqual(self.build_calls, ["build"])
        self.assertEqual(result["build"]["containingApp"], pack.APP_ID)
        self.assertEqual(result["build"]["extension"], pack.EXT_ID)

    def test_ambiguous_containing_target_stops_before_build(self):
        with self.assertRaisesRegex(ValueError, "unique macOS"):
            self.generated_build(extra_app=True)
        self.assertEqual(self.build_calls, [])

    def test_another_targets_settings_cannot_qualify_the_requested_product(self):
        with self.assertRaisesRegex(ValueError, "requested target"):
            self.generated_build(settings_for_another_target=True)
        self.assertEqual(self.build_calls, [])

    def test_effective_extension_id_must_match_before_build(self):
        with self.assertRaisesRegex(ValueError, "effective"):
            self.generated_build(wrong_effective_id=True)
        self.assertEqual(self.build_calls, [])

    def test_embedded_product_must_match_the_selected_extension_target(self):
        with self.assertRaisesRegex(ValueError, "embedded product"):
            self.generated_build(rename_embedding=True)

    def test_resources_zip_repeats_identically_and_never_replaces_a_prior_file(self):
        root = Path(self.temp.name)
        first = pack.archive_resources(root / "first.zip")
        self.assertEqual(first["sha256"], pack.archive_resources(root / "second.zip")["sha256"])
        self.assertEqual(first["resources"], pack.pins())
        with zipfile.ZipFile(root / "first.zip") as archive:
            names = archive.namelist()
            self.assertEqual(len(names), len(set(names)))
            self.assertEqual(len(names), 11)
            for name in names:
                self.assertEqual(archive.read(name), (self.web / name).read_bytes())
        with self.assertRaisesRegex(ValueError, "new resources archive"):
            pack.archive_resources(root / "first.zip")

    def test_web_source_record_and_archive_reproduce_from_an_export_with_crlf(self):
        root = Path(self.temp.name)
        export = root / "export"
        export.mkdir()
        sources = {
            "manifest.json": "safari/manifest.json",
            "popup.html": "safari/popup.html",
            "popup.css": "src/popup.css",
            "popup.mjs": "src/popup.mjs",
            "listing.mjs": "src/listing.mjs",
            "icons/NOTICE.md": "src/icons/NOTICE.md",
            "icons/kareero-16.png": "src/icons/kareero-16.png",
            "icons/kareero-32.png": "src/icons/kareero-32.png",
            "icons/kareero-48.png": "src/icons/kareero-48.png",
            "LICENSE": "LICENSE",
        }
        builders = ["tools/package_safari.py", "tools/package_source.py"]
        for path in [*sources.values(), *builders]:
            dest = export / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = (pack.ROOT / path).read_bytes()
            if dest.suffix != ".png":
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            dest.write_bytes(data)
        record_bytes = (self.web / "SOURCE.json").read_bytes()
        self.assertTrue(record_bytes.startswith(b"{") and record_bytes.endswith(b"\n"))
        self.assertNotIn(b"\r", record_bytes)
        record = json.loads(record_bytes)
        self.assertEqual(record["formatVersion"], 1)
        self.assertEqual(record["target"], "safari")
        self.assertEqual(record["artworkNotice"], "icons/NOTICE.md")
        self.assertEqual(record["members"].keys(), sources.keys())
        builder_records = []
        for path in builders:
            data = (export / path).read_bytes().replace(b"\r\n", b"\n")
            builder_records.append({"path": path, "type": "lf", "sha256": hashlib.sha256(data).hexdigest()})
        self.assertEqual(record["builders"], builder_records)
        for name, path in sources.items():
            data = (export / path).read_bytes()
            kind = "raw" if path.endswith(".png") else "lf"
            if kind == "lf":
                data = data.replace(b"\r\n", b"\n")
            self.assertEqual(data, (self.web / name).read_bytes())
            digest = hashlib.sha256(data).hexdigest()
            self.assertEqual(record["members"][name], {
                "sha256": digest,
                "transform": "normalize-lf" if kind == "lf" else "copy",
                "inputs": [{"path": path, "type": kind, "sha256": digest}],
            })
        original = pack.archive_resources(root / "original.zip")["sha256"]
        command = [sys.executable, "-B", str(export / builders[0])]
        exported = json.loads(subprocess.check_output([*command, "archive", str(root / "export.zip")], timeout=30))
        self.assertEqual(exported["sha256"], original)
        (export / "LICENSE").write_bytes(b"wrong license")
        for mode, leaf in (("stage", "invalid-stage"), ("archive", "invalid.zip")):
            result = subprocess.run([*command, mode, str(root / leaf)], capture_output=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"LICENSE", result.stderr)
            self.assertFalse((root / leaf).exists())
        (export / "LICENSE").unlink()
        result = subprocess.run([*command, "archive", str(root / "missing.zip")], capture_output=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"LICENSE", result.stderr)
        self.assertFalse((root / "missing.zip").exists())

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

    def test_linked_plugins_directory_cannot_qualify_an_external_extension(self):
        original = self.root / "PlugIns"
        moved = Path(self.temp.name) / "external"
        original.rename(moved)
        try:
            original.symlink_to(moved, target_is_directory=True)
        except OSError as error:
            self.skipTest("Test filesystem cannot create a directory symlink: " + str(error))
        with self.assertRaisesRegex(ValueError, "linked app bundle"):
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
