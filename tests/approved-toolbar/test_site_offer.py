"""In-memory protocol controls; these do not run a browser or native host."""
import unittest
from unittest.mock import patch
import site_offer as host


class SiteOfferTests(unittest.TestCase):
    origin = 'chrome-extension://' + 'a' * 32 + '/'

    def run_frames(self, frames, *, actual=None, expected=None, now=1000):
        markers, offered = [], []
        with patch.object(host, 'read_frame', side_effect=frames), \
             patch.object(host, 'write_offer', side_effect=lambda fd, value, deadline: offered.append(value)), \
             patch.object(host, 'marker', side_effect=lambda fd, name: markers.append(name)), \
             patch.object(host.time, 'time', return_value=now), \
             patch.object(host.time, 'monotonic', return_value=0):
            host.serve(0, 1, 2, self.origin if actual is None else actual,
                       self.origin if expected is None else expected)
        return markers, offered

    def test_second_launch_leaves_an_irreversible_conflict_even_after_offer(self):
        import os
        import tempfile
        import browser
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                self.assertTrue(host.enter(fd))
                host.marker(fd, 'offered')
                self.assertFalse(host.enter(fd))
                self.assertFalse(host.enter(fd))
                self.assertEqual((root / 'entered').read_bytes(), b'entered\n')
                self.assertEqual((root / 'duplicate').read_bytes(), b'duplicate\n')
                self.assertEqual((root / 'offered').read_bytes(), b'offered\n')
                with self.assertRaises(browser.BrowserFailure):
                    browser.markers(root)
            finally:
                os.close(fd)

    def test_wrong_directory_owner_refuses_before_execution_entry(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(host, 'STATE', directory), patch.object(host.os, 'getuid', return_value=-1):
                with self.assertRaises(ValueError):
                    host.main()
            self.assertFalse((Path(directory) / 'entered').exists())

    def test_denial_is_separate_from_eof(self):
        markers, offers = self.run_frames([host.HELLO, host.NEGATIVE, None])
        self.assertEqual(markers, ['offered', 'denied', 'closed'])
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0]['origin'], 'https://careers.example.invalid')
        self.assertEqual(offers[0]['expiresAt'], 1055)
        self.assertEqual(set(offers[0]), {'type', 'version', 'readId', 'goalId',
                                       'grantRevision', 'origin', 'selectionDigest', 'expiresAt'})

    def test_close_without_decision_is_not_denial(self):
        self.assertEqual(self.run_frames([host.HELLO, None])[0], ['offered', 'closed'])
        self.assertEqual(self.run_frames([None])[0], ['closed'])

    def test_wrong_origin_and_greeting_are_refused(self):
        for origin in ('chrome-extension://' + 'b' * 32 + '/', 'https://example.invalid/', ''):
            self.assertEqual(self.run_frames([], actual=origin)[0], ['refused'])
        for value in ({'type': 'automatic_reader_hello', 'version': True},
                      {'type': 'automatic_reader_hello', 'version': 2, 'extra': 1}, {}):
            self.assertEqual(self.run_frames([value])[0], ['refused'])

    def test_positive_crossed_duplicate_and_extra_frames_are_refused(self):
        for frame in ({**host.NEGATIVE, 'state': 'ready'},
                      {**host.NEGATIVE, 'readId': host.GOAL},
                      {**host.NEGATIVE, 'grantRevision': True},
                      {**host.NEGATIVE, 'extra': 1}, {}):
            self.assertEqual(self.run_frames([host.HELLO, frame])[0], ['offered', 'refused'])
        self.assertEqual(self.run_frames([host.HELLO, host.NEGATIVE, host.NEGATIVE])[0],
                         ['offered', 'denied', 'refused'])

    def test_bounded_input_failures_are_refused(self):
        for failure in (TimeoutError(), ValueError('bad frame'), UnicodeError()):
            self.assertEqual(self.run_frames([host.HELLO, failure])[0], ['offered', 'refused'])
        for payload in (b'{"a":1,"a":2}', b'{"a":NaN}', b'[]', b'\xff'):
            with self.assertRaises((ValueError, UnicodeError)):
                host.decode(payload)

    def test_late_negative_is_refused(self):
        markers = []
        with patch.object(host, 'read_frame', side_effect=[host.HELLO, host.NEGATIVE]), \
             patch.object(host, 'write_offer'), \
             patch.object(host, 'marker', side_effect=lambda fd, name: markers.append(name)), \
             patch.object(host.time, 'time', side_effect=[1000, 1055]), \
             patch.object(host.time, 'monotonic', return_value=0):
            host.serve(0, 1, 2, self.origin, self.origin)
        self.assertEqual(markers, ['offered', 'refused'])


if __name__ == '__main__':
    unittest.main()
