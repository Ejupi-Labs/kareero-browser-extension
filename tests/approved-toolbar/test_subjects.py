"""Synthetic, offline subject-admission controls."""
import hashlib
import io
import stat
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
import subjects


class SubjectTests(unittest.TestCase):
    def test_archive_digest_binds_complete_length_and_content_in_bounded_reads(self):
        class Limited(io.BytesIO):
            def read(self, size=-1):
                self.assert_read_size(size)
                return super().read(size)

            @staticmethod
            def assert_read_size(size):
                if not 0 < size <= 1024 * 1024:
                    raise AssertionError('unbounded read')

        original = b'fixed synthetic archive' * 60000
        expected = hashlib.sha256(original).hexdigest()
        subjects.archive_digest(Limited(original), len(original), expected)
        for value in (original[:-1], original + b'x', b'X' + original[1:]):
            with self.subTest(length=len(value)), self.assertRaises(ValueError):
                subjects.archive_digest(Limited(value), len(original), expected)

    def environment(self):
        sha = 'a' * 40
        return {'GITHUB_SHA': sha, 'GITHUB_EVENT_NAME': 'workflow_dispatch',
                'GITHUB_REPOSITORY': 'Ejupi-Labs/kareero-browser-extension',
                'GITHUB_REF': 'refs/heads/exercise-a-site-decision-in-the-real-toolbar',
                'GITHUB_REF_TYPE': 'branch', 'GITHUB_RUN_ATTEMPT': '1',
                'GITHUB_WORKFLOW': 'Companion checks', 'GITHUB_WORKFLOW_SHA': sha,
                'GITHUB_WORKFLOW_REF': 'Ejupi-Labs/kareero-browser-extension/.github/workflows/checks.yml@refs/heads/exercise-a-site-decision-in-the-real-toolbar',
                'GITHUB_WORKSPACE': '/checkout'}

    def event(self):
        return {'inputs': {'verified_revision': 'a' * 40},
                'repository': {'full_name': 'Ejupi-Labs/kareero-browser-extension'},
                'ref': 'refs/heads/exercise-a-site-decision-in-the-real-toolbar'}

    def test_exact_manual_dispatch(self):
        self.assertEqual(subjects.event_ok(self.environment(), self.event(), Path('/checkout')), 'a' * 40)
        for field, value in (('GITHUB_EVENT_NAME', 'push'), ('GITHUB_RUN_ATTEMPT', '2'),
                             ('GITHUB_REF', 'refs/heads/main'), ('GITHUB_WORKFLOW_SHA', 'b' * 40),
                             ('GITHUB_REPOSITORY', 'other/repository'), ('GITHUB_WORKSPACE', '/other')):
            env = self.environment()
            env[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                subjects.event_ok(env, self.event(), Path('/checkout'))
        for inputs in ({}, {'verified_revision': 'b' * 40}, {'verified_revision': 'a' * 40, 'other': 'true'}):
            event = self.event()
            event['inputs'] = inputs
            with self.assertRaises(ValueError):
                subjects.event_ok(self.environment(), event, Path('/checkout'))

    def test_only_named_verifier_changes(self):
        for path in ('tests/approved-toolbar/test_subjects.py', 'tests/approved-toolbar/scope.sh',
                     '.github/workflows/checks.yml', 'specs/browser-agent-session/check-a-site-decision-in-the-real-toolbar.md'):
            self.assertTrue(subjects.allowed(path))
        for path in ('src/popup.mjs', 'tests/approved-toolbar/nested/test.py',
                     'tests/approved-toolbar/../../src/x.py', '.github/workflows/other.yml'):
            self.assertFalse(subjects.allowed(path))

    def test_member_inventory_rejects_escape_symlink_privilege_and_duplicate(self):
        def item(name, mode=stat.S_IFREG | 0o755, size=1):
            value = zipfile.ZipInfo(name)
            value.create_system = 3
            value.external_attr = mode << 16
            value.file_size = size
            return value
        good = item('chrome-linux64/chrome')
        self.assertEqual(subjects.inventory([good]), {'chrome-linux64/chrome'})
        for bad in (item('chrome-linux64/../escape'), item('/chrome-linux64/evil'),
                    item('chrome-linux64/link', stat.S_IFLNK | 0o777),
                    item('chrome-linux64/suid', stat.S_IFREG | 0o4755),
                    item('chrome-linux64/huge', size=subjects.MAX_MEMBER + 1), good):
            with self.subTest(name=bad.filename), self.assertRaises(ValueError):
                subjects.inventory([good, bad])

    def test_invalid_archive_path_does_not_create_destination(self):
        with patch.object(subjects.os, 'open') as opened:
            with self.assertRaisesRegex(ValueError, '^subject admission failed$'):
                subjects.chrome(Path('relative'), Path('/unused'))
            opened.assert_not_called()

    def test_pins_are_distinct_and_exact(self):
        self.assertEqual(subjects.revisions(), {
            'original': '8820c821cd01cfad3d84a678dcf8a5521927833d',
            'changed': '87238bf8303f692b851c71dbeb8618397d12b0a8'} if subjects.RECEIPT else {
            'original': '5e7b2de77d24e358421eb8a0311de217372f0f4c',
            'changed': '8820c821cd01cfad3d84a678dcf8a5521927833d'})
        self.assertEqual(subjects.CHROME_SIZE, 209036698)
        self.assertEqual(subjects.CHROME_SHA256, '6b10f4a9d82f26bff4c2ad4884f3ff955245de7cd8c9ec0745eee485fdd2f4eb')


if __name__ == '__main__':
    unittest.main()
