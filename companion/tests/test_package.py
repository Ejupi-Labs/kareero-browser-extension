import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from package import build_zip, MEMBERS  # noqa: E402


class ApprovedReaderPackageTests(unittest.TestCase):
    def test_build_reproduces_exact_closed_chrome_input(self):
        source = ROOT / "src"
        first = build_zip(source)
        with tempfile.TemporaryDirectory() as working:
            copy = Path(working) / "copy"
            shutil.copytree(source, copy)
            self.assertEqual(first, build_zip(copy))
        with zipfile.ZipFile(io.BytesIO(first)) as archive:
            self.assertEqual(archive.namelist(), sorted(MEMBERS))
            for entry in archive.infolist():
                self.assertEqual(entry.compress_type, zipfile.ZIP_STORED)
                self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(archive.read(entry), (source / entry.filename).read_bytes())

    def test_extra_member_and_changed_identity_or_permissions_are_refused(self):
        source = ROOT / "src"
        with tempfile.TemporaryDirectory() as working:
            copy = Path(working) / "copy"
            shutil.copytree(source, copy)
            extra = copy / "unreviewed.mjs"
            extra.write_text("export {}")
            with self.assertRaises(ValueError):
                build_zip(copy)
            extra.unlink()
            manifest = copy / "manifest.json"
            original = json.loads(manifest.read_text())
            for change in ({"key": "YWJj"}, {"host_permissions": ["https://*/*"]}):
                manifest.write_text(json.dumps({**original, **change}))
                with self.assertRaises(ValueError):
                    build_zip(copy)

    def test_normal_companion_package_matches_reader_and_preserves_destinations(self):
        builder = ROOT.parent / "tools" / "package.ps1"
        with tempfile.TemporaryDirectory() as working:
            output = Path(working) / "build"
            command = ["pwsh", "-NoProfile", "-File", str(builder), "-OutputDirectory", str(output), "-Companion"]
            conflict = subprocess.run([*command, "-FirefoxDelivery"], capture_output=True, timeout=30)
            self.assertNotEqual(conflict.returncode, 0)
            self.assertFalse(output.exists())

            subprocess.run(command, capture_output=True, check=True, timeout=30)
            expected = build_zip(ROOT / "src")
            archive = output / "kareero-companion.zip"
            self.assertEqual(list(output.iterdir()), [archive])
            self.assertEqual(archive.read_bytes(), expected)

            repeated = subprocess.run(command, capture_output=True, timeout=30)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertEqual(archive.read_bytes(), expected)

    def test_read_only_build_rejects_another_target_before_creating_output(self):
        builder = ROOT.parent / "tools" / "package.ps1"
        with tempfile.TemporaryDirectory() as working:
            destination = Path(working) / "packages"
            for other in ("-BrowserSession", "-FirefoxDelivery"):
                result = subprocess.run(["pwsh", "-NoProfile", "-File", str(builder),
                                         "-OutputDirectory", str(destination), "-Companion", other],
                                        capture_output=True, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(destination.exists())

    def test_checksum_gate_refuses_output_before_creating_a_file(self):
        with tempfile.TemporaryDirectory() as working:
            output = Path(working) / "approved-listing-reader.zip"
            command = [sys.executable, "-B", str(ROOT / "package.py"), str(output), "--expected-sha256"]
            rejected = subprocess.run([*command, "0" * 64], capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertFalse(output.exists())
            expected = hashlib.sha256(build_zip(ROOT / "src")).hexdigest()
            accepted = subprocess.run([*command, expected], capture_output=True, check=True, text=True)
            self.assertEqual(accepted.stdout.strip(), expected)
            self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), expected)


if __name__ == "__main__":
    unittest.main()
