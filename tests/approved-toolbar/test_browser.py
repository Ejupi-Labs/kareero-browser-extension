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


class StartupBoundaryTests(unittest.TestCase):
    def test_namespace_outcomes_are_closed_and_bounded(self):
        from unittest.mock import patch
        for status, expected in ((0, None), (10 << 8, 'namespace-denied'),
                                 (11 << 8, 'namespace-unavailable'), (12 << 8, 'namespace-probe'),
                                 (9, 'namespace-probe')):
            with self.subTest(status=status), patch.object(browser.ctypes, 'CDLL'), \
                 patch.object(browser.os, 'fork', return_value=123), \
                 patch.object(browser.os, 'waitpid', return_value=(123, status)) as wait:
                if expected:
                    with self.assertRaisesRegex(browser.BrowserFailure, '^' + expected + '$'):
                        browser.namespace_probe()
                else:
                    browser.namespace_probe()
                wait.assert_called_once_with(123, browser.os.WNOHANG)
        with patch.object(browser.ctypes, 'CDLL'), patch.object(browser.os, 'fork', return_value=123), \
             patch.object(browser.os, 'waitpid', side_effect=[(0, 0), (123, 9)]) as wait, \
             patch.object(browser.os, 'kill') as kill, \
             patch.object(browser.time, 'monotonic', side_effect=[0, 4]):
            with self.assertRaisesRegex(browser.BrowserFailure, '^namespace-probe$'):
                browser.namespace_probe()
            kill.assert_called_once_with(123, browser.signal.SIGKILL)
            self.assertEqual(wait.call_count, 2)

    def test_resources_are_checked_by_closed_group_before_launch(self):
        import stat
        from types import SimpleNamespace
        from unittest.mock import patch
        bad_paths = {
            'resource-browser': '/tools/chrome-linux64/chrome',
            'resource-helper': '/tools/chrome-linux64/chrome_crashpad_handler',
            'resource-packs': '/tools/chrome-linux64/resources.pak',
            'resource-locale': '/tools/chrome-linux64/locales/en-US.pak',
            'resource-libraries': '/tools/chrome-linux64/libEGL.so',
            'resource-visit': '/visit/extension/manifest.json',
        }
        def details(path, *, missing=None):
            if str(path) == missing:
                raise OSError('private synthetic path')
            directory = str(path) in ('/visit/profile', '/visit/state', '/visit/home', '/visit/run', '/visit/result')
            return SimpleNamespace(st_mode=(stat.S_IFDIR | 0o700 if directory else stat.S_IFREG | 0o755),
                                   st_nlink=1, st_size=3, st_uid=61002)
        for label, missing in bad_paths.items():
            with self.subTest(label=label), \
                 patch.object(Path, 'lstat', autospec=True, side_effect=lambda path: details(path, missing=missing)), \
                 patch.object(browser.os, 'access', return_value=True), patch.object(browser.os, 'geteuid', return_value=61002):
                with self.assertRaisesRegex(browser.BrowserFailure, '^' + label + '$'):
                    browser.launch_resources()
        with patch.object(Path, 'lstat', autospec=True, side_effect=details), \
             patch.object(browser.os, 'access', return_value=True), patch.object(browser.os, 'geteuid', return_value=61002):
            browser.launch_resources()

    def test_early_exit_is_observed_without_reaping(self):
        from unittest.mock import patch
        with patch.object(browser.os, 'waitid', return_value=None) as wait:
            browser.process_alive(42)
            wait.assert_called_once_with(browser.os.P_PID, 42,
                browser.os.WEXITED | browser.os.WNOHANG | browser.os.WNOWAIT)
        with patch.object(browser.os, 'waitid', return_value=object()):
            with self.assertRaisesRegex(browser.BrowserFailure, '^process-exit$'):
                browser.process_alive(42)

    def test_first_response_version_discovery_and_inventory_are_distinct(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        for failure, expected in (('first', 'first-response'), ('exit', 'process-exit'),
                                  ('version', 'browser-version'), ('discovery', 'target-discovery'),
                                  ('inventory', 'initial-inventory')):
            with self.subTest(failure=failure):
                client = Mock()
                def request(method, *args, **kwargs):
                    if method == 'Browser.getVersion':
                        if failure == 'first':
                            raise OSError('private reply')
                        return {'product': 'wrong' if failure == 'version' else 'Chrome/159.0.8154.112'}
                    if failure == 'discovery':
                        raise OSError('private discovery')
                    return {}
                client.request.side_effect = request
                toolbar = SimpleNamespace(client=client, targets=object(), pid=42,
                                          live_targets=Mock(side_effect=browser.BrowserFailure('private')
                                                            if failure == 'inventory' else None,
                                                            return_value={}))
                alive = browser.BrowserFailure('process-exit') if failure == 'exit' else None
                with patch.object(browser, 'process_alive', side_effect=alive), \
                     self.assertRaisesRegex(browser.BrowserFailure, '^' + expected + '$'):
                    browser.journey(toolbar, Mock(), Mock())
                if failure in ('first', 'exit', 'version'):
                    self.assertFalse(any(call.args[0] == 'Target.setDiscoverTargets' for call in client.request.call_args_list))

    def test_pipe_and_spawn_failures_are_distinct_and_spawn_never_follows_bad_pipe(self):
        from unittest.mock import patch
        with patch.object(browser.os, 'pipe2', side_effect=OSError('private pipe')), \
             patch.object(browser.os, 'posix_spawn') as spawn:
            with self.assertRaisesRegex(browser.BrowserFailure, '^pipe-setup$'):
                browser.launch({}, object(), 10)
            spawn.assert_not_called()
        with patch.object(browser.os, 'pipe2', side_effect=[(3, 4), (5, 6)]), \
             patch.object(browser.fcntl, 'fcntl', side_effect=[10, 11, 12, 13]), \
             patch.object(browser.os, 'close'), patch.object(browser.os, 'listdir', return_value=[]), \
             patch.object(browser.os, 'posix_spawn', side_effect=OSError('private spawn')) as spawn:
            with self.assertRaisesRegex(browser.BrowserFailure, '^process-spawn$'):
                browser.launch({}, object(), 10)
            spawn.assert_called_once()
