"""Pure in-memory refusal controls; no packaging process or extraction."""
import io
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import packages


def archive(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as writer:
        for name, mode in entries:
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = mode << 16
            writer.writestr(info, b'x')
    return out.getvalue()


class PackageTests(unittest.TestCase):
    def test_bad_inventory_and_archive_are_rejected(self):
        samples = [b'not a zip', archive([('../escape', stat.S_IFREG | 0o644)]),
                   archive([('manifest.json', stat.S_IFLNK | 0o777)]),
                   archive([('manifest.json', stat.S_IFREG | 0o644)] * 2)]
        for payload in samples:
            with self.subTest(length=len(payload)), self.assertRaises((ValueError, zipfile.BadZipFile)):
                packages.verify(Path('/synthetic'), payload, 'reader')

    def test_wrong_package_and_duplicate_json_fields(self):
        with self.assertRaises(ValueError):
            packages.verify(Path('/synthetic'), b'', 'other')
        with self.assertRaises(ValueError):
            packages.load(b'{"permissions":[],"permissions":["nativeMessaging"]}')

    def test_prepare_rejects_bad_inputs_without_launch(self):
        with patch.object(packages.subprocess, 'run') as command:
            for source, destination, kind in ((Path('relative'), Path('/unused'), 'full'),
                                               (Path('/unused'), Path('relative'), 'reader'),
                                               (Path('/unused'), Path('/unused2'), 'bad')):
                with self.assertRaisesRegex(ValueError, '^package verification failed$'):
                    packages.prepare(source, destination, kind)
            command.assert_not_called()

    def test_fixed_inventories_are_distinct_and_bounded(self):
        self.assertIn('browser-session.html', packages.FULL)
        self.assertNotIn('browser-session.html', packages.READER)
        self.assertIn('approved-reader.html', packages.READER)
        self.assertNotIn('approved-reader.html', packages.FULL)
        self.assertTrue(all('..' not in item and not item.startswith('/') for item in packages.FULL | packages.READER))

    def test_prepare_normalizes_every_member_and_ancestor_under_umask_077(self):
        evidence = {'archive': 'a' * 64, 'manifest': 'b' * 64, 'membership': 'c' * 64}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'checkout'
            source.mkdir()
            previous = os.umask(0o077)
            try:
                for kind, allowed, archive_name in (
                    ('full', packages.FULL, 'kareero-browser-session.zip'),
                    ('reader', packages.READER, 'kareero-companion.zip'),
                ):
                    entries = {name: b'synthetic' for name in allowed | {'LICENSE', 'SOURCE.json'}}
                    def build(*args, **kwargs):
                        (Path(kwargs['cwd']) / archive_name).write_bytes(b'controlled')
                    destination = root / kind
                    with patch.object(packages.subprocess, 'run', side_effect=build), \
                         patch.object(packages, 'verify', return_value=(entries, evidence)):
                        self.assertEqual(packages.prepare(source, destination, kind), evidence)
                    directories = {destination}
                    for name, contents in entries.items():
                        path = destination / name
                        self.assertEqual(path.read_bytes(), contents)
                        self.assertTrue(stat.S_ISREG(path.lstat().st_mode))
                        self.assertEqual(stat.S_IMODE(path.lstat().st_mode), 0o644)
                        self.assertEqual(path.lstat().st_nlink, 1)
                        parent = path.parent
                        while parent != destination:
                            directories.add(parent)
                            parent = parent.parent
                    self.assertIn(destination / 'icons', directories)
                    for path in directories:
                        self.assertTrue(stat.S_ISDIR(path.lstat().st_mode))
                        self.assertEqual(stat.S_IMODE(path.lstat().st_mode), 0o755)
                    self.assertEqual({p.relative_to(destination).as_posix() for p in destination.rglob('*') if p.is_file()}, set(entries))
            finally:
                os.umask(previous)


if __name__ == '__main__':
    unittest.main()
