"""Offline controls for the toolbar harness, with no browser or desktop."""
import base64
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

import browser


class BrowserTests(unittest.TestCase):
    def test_pipe_rejects_bad_json_and_stray_replies(self):
        for raw in (b'', b'[]', b'{"id":1,"id":2}', b'{"id":NaN}'):
            with self.subTest(raw=raw), self.assertRaises(browser.BrowserFailure):
                browser.decode_message(raw)
        self.assertEqual(browser.decode_message(b'{"id":1,"result":{}}'), {'id': 1, 'result': {}})
        for frame in ({'id': 2, 'result': {}}, {'id': True, 'result': {}},
                      {'id': 1, 'result': {}, 'sessionId': 'other'},
                      {'id': 1, 'result': {}, 'error': {'code': -1}}):
            with self.subTest(frame=frame), self.assertRaises(browser.BrowserFailure):
                browser.read_reply(frame, 1, None)

    def test_target_scope_is_exact_and_keeps_the_same_blank_tab(self):
        gate = browser.Targets('full')
        worker = {'targetId': 'worker', 'url': browser.EXTENSION + 'browser-session.mjs',
                  'type': 'service_worker'}
        blank = {'targetId': 'blank', 'url': 'about:blank', 'type': 'page'}
        popup = {'targetId': 'popup', 'url': browser.EXTENSION + 'browser-session.html', 'type': 'other'}
        gate.verify([worker, blank, popup], popup_allowed=True)
        for altered in ([worker, {**blank, 'targetId': 'other'}, popup],
                        [worker, {**blank, 'url': browser.SITE}, popup],
                        [worker, blank, {**popup, 'url': browser.EXTENSION + 'approved-reader.html'}],
                        [worker, blank, popup, {**popup, 'targetId': 'extra'}]):
            with self.subTest(altered=altered), self.assertRaises(browser.BrowserFailure):
                gate.verify(altered, popup_allowed=True)
        with self.assertRaises(browser.BrowserFailure):
            gate.verify([worker, blank, popup], popup_allowed=False)
        gate.event('Target.targetInfoChanged', {'targetInfo': {**blank, 'url': browser.SITE}})
        with self.assertRaises(browser.BrowserFailure):
            gate.verify([worker, blank], popup_allowed=False)

    def test_positive_native_markers_cannot_be_substituted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            offered = root / 'offered'
            offered.write_bytes(b'offered\n')
            offered.chmod(0o600)
            self.assertEqual(browser.markers(root), {'offered'})
            offered.write_bytes(b'closed\n')
            with self.assertRaises(browser.BrowserFailure):
                browser.markers(root)
            offered.unlink()
            offered.symlink_to(root / 'missing')
            with self.assertRaises(browser.BrowserFailure):
                browser.markers(root)

    def test_visual_or_absent_prompt_is_not_negative_result(self):
        self.assertEqual(browser.recovery_status(browser.PENDING, {'offered'}), 'permission-pending')
        self.assertEqual(browser.recovery_status(browser.UNCONFIRMED, {'offered', 'denied'}), 'access-unconfirmed')
        for status, markers in ((browser.UNCONFIRMED, {'offered'}), (browser.PENDING, {'offered', 'denied'}),
                                ('', {'offered'}), (browser.PENDING, {'offered', 'closed'})):
            with self.subTest(status=status), self.assertRaises(browser.BrowserFailure):
                browser.recovery_status(status, markers)

    def test_screenshot_binds_png_dimensions_and_size(self):
        def chunk(name, data):
            return struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data))

        raw = (b'\x89PNG\r\n\x1a\n'
               + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 3, 8, 0, 0, 0, 0))
               + chunk(b'IDAT', zlib.compress(bytes(9))) + chunk(b'IEND', b''))
        data = base64.b64encode(raw).decode()
        self.assertEqual(browser.checked_screenshot(data, (2, 3)), raw)
        for offered, size in ((data, (2, 4)), ('?', (2, 3)), (data, (0, 3)),
                              (base64.b64encode(raw[:-1]).decode(), (2, 3))):
            with self.subTest(size=size), self.assertRaises(browser.BrowserFailure):
                browser.checked_screenshot(offered, size)

    def test_only_the_fixed_site_and_actual_native_decision_controls_are_recognized(self):
        real = {'buttons': ['Allow', 'Cancel'], 'text': ['Read data on careers.example.invalid']}
        self.assertTrue(browser.dialog_has_offer(real))
        for offered in ({**real, 'buttons': ['Open approved page', 'Allow access to this site']},
                        {**real, 'text': ['https://careers.example.invalid.extra']},
                        {**real, 'text': ['other-careers.example.invalid']},
                        {**real, 'text': ['http://careers.example.invalid']},
                        {**real, 'text': ['https://foreign.example/careers.example.invalid']},
                        {**real, 'buttons': ['Allow', 'Allow', 'Cancel']}):
            with self.subTest(offered=offered):
                self.assertFalse(browser.dialog_has_offer(offered))

    def test_driver_maps_internal_failures_without_raw_data_and_keeps_retirement(self):
        with self.assertRaisesRegex(browser.BrowserFailure, '^startup$'):
            with browser.boundary('startup'):
                raise OSError('synthetic private path')
        with self.assertRaisesRegex(browser.BrowserFailure, '^browser-retirement$'):
            with browser.boundary('protocol'), browser.boundary('browser-retirement'):
                raise OSError('untrusted process result')
