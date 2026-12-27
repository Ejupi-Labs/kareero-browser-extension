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
        blank = {'targetId': 'blank', 'url': 'about:blank', 'type': 'page', 'browserContextId': 'context'}
        popup = {'targetId': 'popup', 'url': browser.EXTENSION + 'browser-session.html',
                 'type': 'other', 'browserContextId': 'context'}
        gate.verify([worker, blank], popup_allowed=False)
        gate.arm_open('worker', 'context')
        gate.event('Target.targetCreated', {'targetInfo': popup})
        gate.verify([worker, blank, popup], popup_allowed=True)
        gate.retire_open('popup')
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
            entered = root / 'entered'
            entered.write_bytes(b'entered\n')
            entered.chmod(0o600)
            offered = root / 'offered'
            offered.write_bytes(b'offered\n')
            offered.chmod(0o600)
            self.assertEqual(browser.markers(root), {'offered'})
            entered.chmod(0o644)
            with self.assertRaises(browser.BrowserFailure):
                browser.markers(root)
            entered.chmod(0o600)
            entered.unlink()
            with self.assertRaises(browser.BrowserFailure):
                browser.markers(root)
            entered.write_bytes(b'entered\n')
            entered.chmod(0o600)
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


class NativePromptControls(unittest.TestCase):
    def test_only_the_stock_gi_spec_can_be_imported_without_site(self):
        from importlib.machinery import SourceFileLoader
        from types import SimpleNamespace
        from unittest.mock import patch

        directory = browser.GI_DIRECTORY
        expected = directory / 'gi' / '__init__.py'
        loader = SourceFileLoader('gi', str(expected))
        packaged = SimpleNamespace(origin=str(expected), loader=loader,
                                   submodule_search_locations=[str(expected.parent)])
        foreign = SimpleNamespace(origin='/visit/home/gi/__init__.py', loader=loader,
                                  submodule_search_locations=[str(expected.parent)])
        for candidate, resolved in ((None, packaged), (foreign, packaged), (packaged, foreign)):
            with (self.subTest(candidate=candidate, resolved=resolved),
                  patch.object(browser.PathFinder, 'find_spec', return_value=candidate) as locate,
                  patch.object(browser.Path, 'resolve', return_value=expected),
                  patch.object(browser.Path, 'is_file', return_value=True),
                  patch.object(browser.Path, 'stat', return_value=SimpleNamespace(st_uid=0, st_mode=0o644)),
                  patch.object(browser, 'find_spec', return_value=resolved),
                  patch.object(browser.sys, 'path', []),
                  patch('builtins.__import__') as load):
                self.assertEqual(browser.native_atspi(), (None, 'binding'))
                locate.assert_called_once_with('gi', [str(directory)])
                load.assert_not_called()
        from unittest.mock import Mock

        gi = SimpleNamespace(require_version=Mock())
        modules = SimpleNamespace(Atspi=Mock(), Gio=Mock(), GLib=Mock())
        for import_result, failure in ((modules, None), (ImportError('missing'), 'support')):
            with (self.subTest(failure=failure),
                  patch.object(browser.PathFinder, 'find_spec', return_value=packaged),
                  patch.object(browser.Path, 'resolve', return_value=expected),
                  patch.object(browser.Path, 'is_file', return_value=True),
                  patch.object(browser.Path, 'stat', return_value=SimpleNamespace(st_uid=0, st_mode=0o644)),
                  patch.object(browser, 'find_spec', return_value=packaged),
                  patch.object(browser.sys, 'path', ['/usr/lib/python3.12']),
                  patch('builtins.__import__', side_effect=[gi, import_result]) as load):
                imported = (modules.Atspi, modules.Gio, modules.GLib) if failure is None else None
                self.assertEqual(browser.native_atspi(), (imported, failure))
                self.assertEqual(browser.sys.path, ['/usr/lib/python3.12', str(directory)])
                self.assertEqual([call.args[0] for call in load.call_args_list], ['gi', 'gi.repository'])
        modules.Atspi.init.assert_not_called()

    def test_direct_typed_native_clear_and_exact_prompt_never_fetch_unrelated_or_web_text(self):
        for show in (False, True):
            with self.subTest(show=show):
                fixture = DirectPromptFixture(prompt=show)
                self.assertEqual(fixture.run(), 'closed-present' if show else 'closed-absent')
                self.assertEqual(fixture.calls.count((fixture.app, 'GetChildren')), 2)
                self.assertEqual(fixture.calls.count((fixture.window, 'GetChildren')), 2)
                self.assertEqual(fixture.calls.count((fixture.root, 'GetChildren')), 2)
                for ref, method in fixture.calls:
                    if ref in (fixture.web, fixture.embedded):
                        self.assertIn(method, ('GetRole', 'GetState'))
                    if ref in (fixture.app, fixture.window, fixture.root):
                        self.assertNotIn(method, ('Get', 'GetText', 'GetInterfaces'))
                self.assertEqual(fixture.clients_at_start, 2)

    def test_only_the_exact_package_toolbar_projection_can_identify_a_clear_or_prompt_sample(self):
        for package in ('full', 'reader'):
            for prompt in (False, True):
                for mutation in (None, 'canonical-second', 'single-edge'):
                    with self.subTest(package=package, prompt=prompt, mutation=mutation):
                        fixture = DirectPromptFixture(package=package, prompt=prompt, projection=True, mutation=mutation)
                        self.assertEqual(fixture.run(), 'present' if prompt else 'absent')
                        expected_witnesses = 2 if mutation == 'single-edge' else 3
                        self.assertEqual(fixture.calls.count((fixture.toolbar, 'Get')), expected_witnesses)
                        self.assertEqual(fixture.calls.count((fixture.toolbar_web, 'GetAttributeValue')), expected_witnesses * 2)
                        for reference, method in fixture.calls:
                            if reference == fixture.web:
                                self.assertIn(method, ('GetRole', 'GetState'))
                            if reference == fixture.toolbar_web:
                                self.assertIn(method, ('GetRole', 'GetState', 'GetAttributeValue'))

    def test_projection_refuses_crossed_switches_hidden_documents_and_extra_structure(self):
        for mutation, outcome in (
                ('wrong-package', 'dialog-other'), ('missing-uri', 'dialog-other'),
                ('spoofed-title', 'dialog-other'), ('background-page', 'dialog-other'),
                ('attribute-type', 'dialog-data'), ('parent-type', 'dialog-data'),
                ('crossed-parent', 'node-owner'), ('crossed-toolbar-owner', 'node-owner'),
                ('outside-parent', 'shared-dialog'), ('changed-parent', 'node-changed'),
                ('changed-uri', 'dialog-other'), ('changed-toolbar', 'node-changed'),
                ('extra-control', 'dialog-other'), ('extra-document', 'dialog-count'),
                ('hidden-toolbar', 'dialog-other'), ('hidden-toolbar-web', 'dialog-other'),
                ('hidden-projection', 'shared-dialog'), ('nested-toolbar', 'dialog-nested'),
                ('third-edge', 'shared-dialog'), ('sibling-toolbar', 'child-duplicate'),
                ('repeat-document', 'child-duplicate'), ('wrong-site', 'dialog-other'),
                ('unexpected-action', 'dialog-other')):
            with self.subTest(mutation=mutation):
                fixture = DirectPromptFixture(prompt=True, projection=True, mutation=mutation)
                self.assertEqual(fixture.run(), outcome)
                self.assertFalse(any(reference[0] == ':1.8' for reference, _ in fixture.calls))
                self.assertNotIn((fixture.toolbar_web, 'GetChildren'), fixture.calls)
                self.assertNotIn((fixture.toolbar_web, 'GetText'), fixture.calls)

    def test_toolbar_absence_requires_independent_stable_closure_after_enter(self):
        from unittest.mock import Mock, patch

        address = 'unix:path=/visit/run/at-spi/bus_87'
        toolbar = Mock(pid=42, package='reader', popup_id='popup-id', environment={},
                       accessibility=((4, 5), address, (4, 6)))
        toolbar.client.deadline = 100
        toolbar.targets.invalid = False
        for native, lifecycle, expected in (
                ('closed-absent', ('closed', 'closed'), 'absent'),
                ('closed-present', ('closed', 'closed'), 'present'),
                ('present', ('open', 'open'), 'present'),
                ('absent', ('open', 'open'), 'absent'),
                ('closed-present', ('open', 'open'), 'dialog-other'),
                ('present', ('closed', 'closed'), 'dialog-other'),
                ('closed-present', ('open', 'closed'), 'unavailable'),
                ('closed-present', ('inventory-only',), 'unavailable'),
                ('closed-present', ('unproven',), 'unavailable')):
            with self.subTest(native=native, lifecycle=lifecycle):
                states = iter(lifecycle)

                def targets(*, absolute):
                    self.assertLessEqual(absolute, 4)
                    state = next(states)
                    toolbar.targets.popup = None if state in ('closed', 'inventory-only') else ('popup-id',)
                    toolbar.targets.destroyed_popup = 'popup-id' if state == 'closed' else None
                    toolbar.targets.confirmed_popup.return_value = state == 'open'
                    return {'popup': 'popup-id'} if state == 'open' else {}

                toolbar.live_targets.side_effect = targets
                with (patch.object(browser.time, 'monotonic', return_value=1),
                      patch.object(browser, 'run_prompt_observer', return_value=native) as observer):
                    self.assertEqual(browser.prompt_state(toolbar, after_enter=True), expected)
                    self.assertEqual(observer.call_count, int(lifecycle[0] in ('open', 'closed')))
        with (patch.object(browser.time, 'monotonic', return_value=1),
              patch.object(browser, 'run_prompt_observer', return_value='closed-absent')):
            self.assertEqual(browser.prompt_state(toolbar), 'dialog-other')

    def test_native_owner_classification_uses_the_original_single_sample(self):
        for mutation, expected in (
                ('empty', 'owner-empty'), ('excess', 'owner-excessive'),
                ('duplicate', 'owner-duplicate'), ('changed-app', 'owner-changing'),
                ('wrong-pid', 'owner-unmatched'), ('wrong-uid', 'owner'),
                ('changed-pid', 'owner'), ('changed-registry', 'registry'),
                ('changed-socket', 'bus'), ('stale-display', 'bus'),
                ('substituted-address', 'bus')):
            with self.subTest(mutation=mutation):
                fixture = DirectPromptFixture(mutation=mutation)
                self.assertEqual(fixture.run(), expected)
                if mutation == 'stale-display':
                    self.assertFalse(fixture.calls)

    def test_first_native_boundary_is_a_closed_refusal_without_extra_reads(self):
        cases = {
            'wrong-type': 'children', 'wrong-reference': 'children', 'app-no-window': 'empty-window',
            'window-limit': 'tree-limit',
            'different-child-owner': 'node-owner', 'changed-children': 'node-changed',
            'unverified-window': 'window-hidden', 'unexpected-role': 'node-role',
            'invalid-role': 'node-invalid', 'unknown-role': 'node-unknown',
            'defunct': 'node-defunct', 'service-error': 'node-state',
            'wrong-variant': 'dialog-data', 'wrong-length-type': 'dialog-data',
            'wrong-name': 'dialog-other', 'wrong-site': 'dialog-other',
            'nested-dialog': 'dialog-nested', 'another-dialog': 'dialog-count',
        }
        self.assertEqual(set(cases.values()), set(browser.TREE_REFUSALS) -
                         {'node-repeat', *browser.REPEATED_REFERENCES})
        self.assertEqual(browser.PROMPT_REPLY_LIMIT, 16)
        for mutation, outcome in cases.items():
            with self.subTest(mutation=mutation):
                fixture = DirectPromptFixture(prompt=True, mutation=mutation)
                self.assertEqual(fixture.run(), outcome)
                self.assertEqual(browser.PROMPT_REPLIES[(outcome + '\n').encode('ascii')], outcome)
                if mutation == 'service-error':
                    self.assertEqual(fixture.calls.count((fixture.window, 'GetState')), 1)
                if mutation == 'different-child-owner':
                    self.assertFalse(any(ref[0] == ':1.8' for ref, method in fixture.calls))
                if mutation in ('invalid-role', 'unknown-role', 'unexpected-role'):
                    self.assertNotIn((fixture.window, 'GetState'), fixture.calls)

    def test_repeated_references_keep_the_first_refusal_without_rereading_roles(self):
        cases = {
            'dupe-root': ('root-duplicate', 'window', 0),
            'dupe-child': ('child-duplicate', 'web', 0),
            'dupe-reread': ('reread-repeat', 'web', 1),
            'app-return': ('app-return', 'app', 1),
            'dupe-app-return': ('app-return', 'app', 1),
            'second-dialog': ('ancestor-cycle', 'dialog', 1),
            'ancestor-window': ('ancestor-cycle', 'window', 1),
            'shared-opaque': ('shared-opaque', 'web', 1),
            'shared-window': ('shared-window', 'window', 1),
            'shared-dialog': ('shared-dialog', 'dialog', 1),
            'shared-control': ('shared-control', 'allow', 1),
            'shared-other': ('shared-other', 'other', 1),
            'dupe-foreign': ('node-owner', 'web', 0),
        }
        self.assertLessEqual(set(browser.REPEATED_REFERENCES), {case[0] for case in cases.values()})
        for mutation, (outcome, name, role_reads) in cases.items():
            with self.subTest(mutation=mutation):
                fixture = DirectPromptFixture(prompt=True, mutation=mutation)
                self.assertEqual(fixture.run(), outcome)
                self.assertEqual(fixture.calls.count((getattr(fixture, name), 'GetRole')), role_reads)
                self.assertEqual(fixture.calls.count((fixture.root, 'GetChildren')), 1)
                self.assertFalse(any(ref[0] == ':1.8' for ref, _ in fixture.calls))
                self.assertEqual(browser.PROMPT_REPLIES[(outcome + '\n').encode('ascii')], outcome)
                self.assertLessEqual(len(outcome), 15)

    def test_existing_unrelated_dialog_does_not_make_the_toolbar_clear(self):
        fixture = DirectPromptFixture(mutation='existing-dialog')
        self.assertEqual(fixture.run(), 'dialog-other')
        self.assertIn((fixture.other, 'GetRole'), fixture.calls)
        self.assertNotIn((fixture.dialog, 'GetRole'), fixture.calls)

    def test_stale_bus_proof_prevents_child_launch(self):
        from unittest.mock import Mock, patch

        toolbar = Mock(pid=42, accessibility=None)
        toolbar.client.deadline = 100
        with patch.object(browser, 'run_prompt_observer') as sample:
            self.assertEqual(browser.prompt_state(toolbar), 'bus')
            toolbar.accessibility = ((4, 5), 'unix:path=/tmp/foreign', (4, 6))
            self.assertEqual(browser.prompt_state(toolbar), 'bus')
            sample.assert_not_called()

    def test_isolated_environment_enables_accessibility_without_host_address(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        expected = {'HOME': '/visit/home', 'DISPLAY': ':87', 'XAUTHORITY': '/visit/xauthority',
                    'XDG_RUNTIME_DIR': '/visit/run', 'XDG_CONFIG_HOME': '/visit/home/.config',
                    'XDG_CACHE_HOME': '/visit/home/.cache', 'KAREERO_FIXTURE_EXTENSION_ORIGIN': browser.EXTENSION,
                    'DBUS_SESSION_BUS_ADDRESS': 'unix:path=/visit/run/bus', 'AT_SPI_BUS_ADDRESS': 'untrusted'}
        def read(path, **_):
            return 'CapEff: 0\nCapPrm: 0\n' if str(path) == '/proc/self/status' else ''
        with patch.dict(browser.os.environ, expected, clear=True), \
             patch.object(browser.os, 'uname', return_value=SimpleNamespace(machine='x86_64')), \
             patch.object(browser.os, 'getuid', return_value=123), patch.object(browser.os, 'geteuid', return_value=123), \
             patch.object(browser.os, 'getgid', return_value=123), patch.object(browser.os, 'getegid', return_value=123), \
             patch.object(browser.socket, 'if_nameindex', return_value=[(1, 'lo')]), \
             patch.object(browser.Path, 'read_text', read):
            result = browser.isolated_env()
        self.assertEqual(result['ACCESSIBILITY_ENABLED'], '1')
        self.assertNotIn('AT_SPI_BUS_ADDRESS', result)
        self.assertEqual(result['DBUS_SESSION_BUS_ADDRESS'], 'unix:path=/visit/run/bus')
        self.assertEqual(result['DISPLAY'], ':87')

    def test_refused_prompt_stops_the_real_journey_without_escape_or_repeat(self):
        from unittest.mock import Mock, call, patch

        for observations, reads, refusal, dismissed in (
            *(([state], 1, 'prompt-before-' + state, False) for state in ('present', *browser.PROMPT_FAILURES)),
            (['absent', 'absent'], 2, 'prompt-after-missing', False),
            (['absent', 'tree'], 2, 'prompt-after-unverified', False),
            *((['absent', state], 2, 'prompt-after-unverified', False)
              for state in browser.REPEATED_REFERENCES),
            (['absent', 'absent', 'owner', 'present'], 3, 'prompt-after-unverified', False),
            (['absent', 'present', 'present', 'tree', 'absent'], 4, 'refusal-unverified', True),
        ):
            with self.subTest(observations=observations):
                toolbar = Mock(revision='changed')
                toolbar.client.deadline = 100
                toolbar.initial_window.return_value = 'focused'
                toolbar.wait_status.return_value = ('ready', {})
                toolbar.snapshot.return_value = {'controls': {'approved-read': {'enabled': True}}}
                toolbar.live_targets.return_value = {}
                stage = Mock()
                now = [1]

                def advance(delay):
                    # Drive the existing polling loop without sleeping.
                    now[0] += 8 if refusal == 'prompt-after-missing' else delay

                with (patch.object(browser, 'first_browser_reply', return_value={'product': 'Chrome/159.0.8154.112'}),
                      patch.object(browser, 'confirm_startup'),
                      patch.object(browser, 'markers', return_value={'offered'}),
                      patch.object(browser, 'prompt_state', side_effect=observations) as sample,
                      patch.object(browser.time, 'monotonic', side_effect=lambda: now[0]),
                      patch.object(browser.time, 'sleep', side_effect=advance),
                      patch.object(browser, 'escape_owned') as escape):
                    self.assertFalse(browser.journey(toolbar, Mock(), stage))
                self.assertEqual(sample.call_count, reads)
                self.assertEqual(toolbar.key.call_args_list, [call('Enter')] +
                                 ([call('Enter', popup_may_close=True)] if reads > 1 else []))
                expected = ['browser-ready', 'initial', 'offered']
                if dismissed:
                    expected.extend(('prompt-witnessed', 'popup-dismissed'))
                    escape.assert_called_once_with(toolbar, 'present')
                    toolbar.live_targets.assert_called_once_with()
                else:
                    escape.assert_not_called()
                self.assertEqual(stage.call_args_list, [call(x) for x in (*expected, refusal)])

    def test_sampler_launch_uses_only_exact_system_command_and_original_budget(self):
        from unittest.mock import Mock, patch

        address = 'unix:path=/visit/run/at-spi/bus_87,guid=' + 'a' * 32
        toolbar = Mock(pid=42, package='reader', environment={'PATH': '/usr/bin:/bin'}, accessibility=((4, 5), address, (4, 6)))
        toolbar.client.deadline = 100
        with (patch.object(browser.time, 'monotonic', return_value=1),
              patch.object(browser, 'run_prompt_observer', return_value='present') as observe):
            self.assertEqual(browser.prompt_state(toolbar), 'present')
            self.assertEqual(browser.prompt_state(toolbar, 2), 'present')
            for call, end in zip(observe.call_args_list, (4, 2)):
                command, environment, deadline = call.args
                wire_ns = str(int((end - browser.PROMPT_RETIREMENT) * 1_000_000_000))
                self.assertEqual(command, ('/usr/bin/python3', '-ISB', str(Path(browser.__file__).resolve()),
                                           '--observe-native-prompt', 'reader', '42', '4', '5', '4', '6', wire_ns))
                self.assertEqual(environment, {**toolbar.environment, 'KAREERO_PRIVATE_ACCESSIBILITY_GUID': 'a' * 32})
                self.assertEqual(deadline, end)
        with patch.object(browser, 'run_prompt_observer', side_effect=FileNotFoundError):
            self.assertEqual(browser.prompt_state(toolbar), 'unavailable')

    def test_private_result_pipe_rejects_console_spoofs_padding_and_failed_exit(self):
        import sys
        import time

        for reply, stdout, stderr, exit_code, expected in (
            (b'present\n', b'', b'', 0, 'present'),
            (b'absent\n', b'', b'', 0, 'absent'),
            (b'owner-unmatched\n', b'', b'', 0, 'owner-unmatched'),
            (b'', b'', b'', 0, 'missing'),
            (b'', b'absent\n', b'', 0, 'stdout'),
            (b'absent\n', b'absent\n', b'', 0, 'stdout'),
            (b'absent\n', b'', b'present\n', 0, 'stderr'),
            (b'absent\n', b'', b'warning', 0, 'stderr'),
            (b'present\n', b'', b'', 1, 'exit'),
            (b'present\n', b'', b'', -15, 'interrupted'),
            (b'absent', b'', b'', 0, 'malformed'),
            (b'absent\nabsent\n', b'', b'', 0, 'malformed'),
            (b'unknown\n', b'', b'', 0, 'malformed'),
            (b'\xff\n', b'', b'', 0, 'malformed'),
            (b'x' * 4096, b'', b'', 0, 'malformed'),
        ):
            with self.subTest(expected=expected, reply=reply[:24]):
                stop = f'os.kill(os.getpid(), {-exit_code})' if exit_code < 0 else f'sys.exit({exit_code})'
                source = (
                    'import os, sys\n'
                    f'os.write(int(sys.argv[1]), {reply!r})\n'
                    f'os.write(1, {stdout!r})\n'
                    f'os.write(2, {stderr!r})\n'
                    + stop
                )
                self.assertEqual(browser.run_prompt_observer(
                    (sys.executable, '-ISB', '-c', source), {}, time.monotonic() + 2), expected)

    def test_transport_refuses_live_child_and_reaps_only_that_child(self):
        import sys
        import time
        from unittest.mock import patch

        start = time.monotonic()
        popen = browser.subprocess.Popen
        children = []

        def observe(*args, **kwargs):
            child = popen(*args, **kwargs)
            children.append(child)
            return child

        with patch.object(browser.subprocess, 'Popen', side_effect=observe):
            command = (sys.executable, '-ISB', '-c')
            ready = 'import os, sys, time; os.write(int(sys.argv[1]), b"absent\\n"); '
            self.assertEqual(browser.run_prompt_observer(
                (*command, ready + 'time.sleep(10)'), {}, start + .4), 'deadline')
            self.assertLess(time.monotonic() - start, 1)
            self.assertEqual(browser.run_prompt_observer(
                (*command, ready + 'os.write(2, b"x" * 200000)'), {}, time.monotonic() + 2), 'stderr')
            self.assertEqual(browser.run_prompt_observer(
                (*command, ready), {}, time.monotonic()), 'deadline')
        self.assertEqual(len(children), 2)
        for child in children:
            self.assertIsNotNone(child.returncode)
            self.assertTrue(child.stdout.closed and child.stderr.closed)

    def test_unclosed_reply_or_console_pipe_cannot_authorize(self):
        import os
        import time
        from contextlib import ExitStack
        from unittest.mock import Mock

        for lingering in ('result', 'stdout', 'stderr'):
            with self.subTest(lingering=lingering), ExitStack() as cleanup:
                channels = {}
                for channel in ('result', 'stdout', 'stderr'):
                    read, write = os.pipe()
                    cleanup.callback(os.close, read)
                    channels[channel] = (read, write)
                    if channel == 'result':
                        os.write(write, b'absent\n')
                    if channel == lingering:
                        cleanup.callback(os.close, write)
                    else:
                        os.close(write)
                child = Mock()
                child.poll.return_value = 0
                child.stdout.fileno.return_value = channels['stdout'][0]
                child.stderr.fileno.return_value = channels['stderr'][0]
                self.assertEqual(browser.collect_prompt_reply(
                    child, channels['result'][0], time.monotonic() + .03), 'unclosed')
                child.wait.assert_not_called()

    def test_expired_native_read_returns_only_the_deadline_refusal(self):
        import os
        from unittest.mock import patch

        read, write = os.pipe()
        try:
            with (patch.object(browser.time, 'monotonic', return_value=16),
                  patch.object(browser, 'native_atspi') as loader):
                browser.write_prompt_reply(['--observe-native-prompt', 'reader', '42', '4', '5', '4', '6', '15000000000', str(write)])
            loader.assert_not_called()
            self.assertEqual(os.read(read, 100), b'deadline\n')
            self.assertEqual(os.read(read, 100), b'')
            self.assertEqual(browser.PROMPT_REFUSALS.count('prompt-before-deadline'), 1)
        finally:
            os.close(read)

    def test_child_clears_inheritance_and_writes_neither_console(self):
        import io
        import os
        from contextlib import redirect_stderr, redirect_stdout
        from unittest.mock import patch

        read, write = os.pipe()
        try:
            os.set_inheritable(write, True)
            stdout, stderr = io.StringIO(), io.StringIO()

            def verified(pid, session, access, deadline, package):
                self.assertEqual((pid, session, access, deadline, package), (42, (4, 5), (4, 6), 15, 'reader'))
                self.assertFalse(os.get_inheritable(write))
                return 'absent'

            with (patch.object(browser, 'native_prompt', side_effect=verified),
                  redirect_stdout(stdout), redirect_stderr(stderr)):
                browser.write_prompt_reply(['--observe-native-prompt', 'reader', '42', '4', '5', '4', '6', '15000000000', str(write)])
            self.assertEqual(stdout.getvalue(), '')
            self.assertEqual(stderr.getvalue(), '')
            self.assertEqual(os.read(read, 100), b'absent\n')
            self.assertEqual(os.read(read, 100), b'')
        finally:
            os.close(read)



class Variant:
    """Only the typed reads which the observer uses, with no GI or bus."""

    def __init__(self, signature, value):
        self.signature, self.value = signature, value

    def get_type_string(self):
        return self.signature

    def n_children(self):
        return len(self.value)

    def get_size(self):
        return 12

    def get_child_value(self, index):
        return Variant(self.signature[1:-1], self.value[index])

    def get_variant(self):
        return self.value

    def unpack(self):
        return self.value


class DirectPromptFixture:
    from enum import IntEnum
    Roles = IntEnum('Roles', 'INVALID UNKNOWN APPLICATION FRAME WINDOW DIALOG ALERT PUSH_BUTTON DOCUMENT_WEB EMBEDDED PANEL')
    States = IntEnum('States', 'VISIBLE SHOWING ENABLED SENSITIVE DEFUNCT', start=33)
    address = 'unix:path=/visit/run/at-spi/bus_87'
    session_address = 'unix:path=/visit/run/session-bus'
    root = (':1.2', browser.ROOT_OBJECT)
    app = (':1.7', browser.ROOT_OBJECT)
    window = (':1.7', '/org/a11y/atspi/accessible/1')
    web = (':1.7', '/org/a11y/atspi/accessible/2')
    embedded = (':1.7', '/org/a11y/atspi/accessible/3')
    dialog = (':1.7', '/org/a11y/atspi/accessible/4')
    allow = (':1.7', '/org/a11y/atspi/accessible/5')
    deny = (':1.7', '/org/a11y/atspi/accessible/6')
    other = (':1.7', '/org/a11y/atspi/accessible/7')
    branch = (':1.7', '/org/a11y/atspi/accessible/8')

    toolbar = (':1.7', '/org/a11y/atspi/accessible/9')
    toolbar_web = (':1.7', '/org/a11y/atspi/accessible/10')
    third = (':1.7', '/org/a11y/atspi/accessible/11')
    extra_web = (':1.7', '/org/a11y/atspi/accessible/12')
    extra_button = (':1.7', '/org/a11y/atspi/accessible/13')

    def __init__(self, *, prompt=False, mutation=None, projection=False, package='reader'):
        self.prompt, self.mutation = prompt, mutation
        self.projection, self.package = projection, package
        self.calls = []
        self.clients_at_start = 0

    def run(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        flags = SimpleNamespace(AUTHENTICATION_CLIENT=1, MESSAGE_BUS_CONNECTION=2)
        gio = SimpleNamespace(DBusConnectionFlags=flags, DBusCallFlags=SimpleNamespace(NO_AUTO_START=4),
                              DBusConnection=SimpleNamespace(new_for_address_sync=self.connect))
        glib = SimpleNamespace(Variant=Variant, VariantType=SimpleNamespace(new=lambda signature: signature))
        atspi = SimpleNamespace(Role=self.Roles, StateType=self.States, init=Mock())
        original = {browser.SESSION_SOCKET: (1, 2), browser.ACCESS_SOCKET: (1, 3)}
        reads = []

        def socket(path):
            reads.append(path)
            if self.mutation == 'changed-socket' and reads.count(path) == 2:
                return (1, 7)
            return original[path]

        environment = {'DISPLAY': ':88' if self.mutation == 'stale-display' else ':87',
                       'DBUS_SESSION_BUS_ADDRESS': self.session_address, 'KAREERO_PRIVATE_ACCESSIBILITY_GUID': ''}
        with (patch.dict(browser.os.environ, environment, clear=True),
              patch.object(browser.os, 'getuid', return_value=browser.VIEWER),
              patch.object(browser.os, 'geteuid', return_value=browser.VIEWER),
              patch.object(browser.time, 'monotonic', return_value=1),
              patch.object(browser, 'private_socket', side_effect=socket),
              patch.object(browser, 'native_atspi', return_value=((atspi, gio, glib), None))):
            outcome = browser.native_prompt(42, (1, 2), (1, 3), 4, self.package)
        atspi.init.assert_not_called()
        return outcome

    def connect(self, address, flags, observer, cancellable):
        from types import SimpleNamespace

        assert address in (self.session_address, self.address)
        assert flags == 3 and observer is None and cancellable is None
        self.clients_at_start += 1
        return SimpleNamespace(set_exit_on_close=lambda *_: None,
                               call_sync=lambda *args: self.query(address, *args))

    def children(self, ref):
        if ref == self.root:
            if self.mutation == 'empty':
                return []
            if self.mutation == 'excess':
                return [self.app] * 33
            if self.mutation == 'duplicate':
                return [self.app, self.app]
            if self.mutation == 'changed-app' and self.calls.count((ref, 'GetChildren')) > 1:
                return [(':1.8', self.app[1])]
            return [self.app]
        if ref == self.app:
            if self.mutation == 'app-no-window':
                return []
            if self.mutation == 'window-limit':
                return [self.window] * 17
            if self.mutation == 'dupe-root':
                return [self.window, self.window]
            if self.mutation == 'shared-window':
                return [self.window, self.branch]
            return [self.window]
        if ref == self.branch:
            if self.projection:
                return [self.toolbar]
            repeated = {'shared-opaque': self.web, 'shared-window': self.window, 'shared-dialog': self.dialog,
                        'shared-control': self.allow, 'shared-other': self.other, 'ancestor-window': self.window}
            return [repeated[self.mutation]]
        if ref in (self.other, self.third):
            return [self.toolbar] if ref == self.third and self.mutation == 'third-edge' else []
        if ref == self.toolbar:
            if self.mutation == 'crossed-toolbar-owner':
                return [(':1.8', self.toolbar_web[1])]
            if self.mutation == 'extra-document':
                return [self.toolbar_web, self.extra_web]
            if self.mutation == 'extra-control':
                return [self.toolbar_web, self.allow]
            if self.mutation == 'nested-toolbar':
                return [self.toolbar_web, self.other]
            if self.mutation == 'repeat-document':
                return [self.toolbar_web, self.toolbar_web]
            if self.mutation == 'changed-toolbar' and self.calls.count((ref, 'GetChildren')) > 1:
                return []
            return [self.toolbar_web]
        if ref == self.window:
            if self.mutation == 'wrong-reference':
                return [(':1.7', '/unexpected')]
            if self.mutation == 'different-child-owner':
                return [(':1.8', self.web[1])]
            if self.mutation == 'dupe-child':
                return [self.web, self.web]
            if self.mutation == 'dupe-foreign':
                return [(':1.8', self.web[1])] * 2
            if self.mutation == 'app-return':
                return [self.app]
            if self.mutation == 'dupe-app-return':
                return [self.app, self.app]
            if self.mutation == 'dupe-reread' and self.calls.count((ref, 'GetChildren')) > 1:
                return [self.web, self.web]
            if self.mutation in ('shared-opaque', 'shared-dialog', 'shared-control', 'shared-other', 'ancestor-window'):
                return [self.web, self.other, self.dialog, self.branch]
            if self.mutation == 'changed-children' and self.calls.count((ref, 'GetChildren')) > 1:
                return [self.embedded, self.web, self.dialog]
            if self.projection:
                projection = [self.toolbar, self.branch] if self.mutation != 'single-edge' else [self.toolbar]
                if self.mutation == 'third-edge':
                    projection.append(self.third)
                if self.mutation == 'sibling-toolbar':
                    projection.append(self.toolbar)
                return [self.web, *projection, *([self.dialog] if self.prompt else [])]
            bubbles = [self.other] if self.mutation in ('existing-dialog', 'another-dialog') else []
            return [self.web, self.embedded, *bubbles, *([self.dialog] if self.prompt else [])]
        if ref == self.dialog:
            if self.mutation == 'nested-dialog':
                return [self.other]
            if self.mutation == 'second-dialog':
                return [self.allow, self.deny, self.dialog]
            if self.mutation == 'unexpected-action':
                return [self.allow, self.deny, self.extra_button]
            return [self.allow, self.deny]
        assert ref in (self.allow, self.deny, self.extra_button)
        return []

    def query(self, address, owner, path, interface, method, parameters, answer, flags, timeout, cancellable):
        assert flags == 4 and 0 < timeout <= 3000 and cancellable is None
        ref = (owner, path)
        self.calls.append((ref, method))
        if owner == browser.BUS:
            assert path == browser.BUS_OBJECT and interface == browser.BUS
            assert parameters.signature == '(s)' and len(parameters.value) == 1
            name, = parameters.value
            if method == 'GetNameOwner':
                if address == self.session_address:
                    assert name == browser.ACCESS_SERVICE
                    result = ':1.1'
                else:
                    assert name == browser.REGISTRY
                    result = ':1.2'
                    if self.mutation == 'changed-registry' and self.calls.count((ref, method)) == 3:
                        result = ':1.9'
                assert answer == '(s)'
                return Variant(answer, (result,))
            assert answer == '(u)' and method in ('GetConnectionUnixUser', 'GetConnectionUnixProcessID')
            if method == 'GetConnectionUnixUser':
                return Variant(answer, (12 if self.mutation == 'wrong-uid' and name == ':1.7' else browser.VIEWER,))
            assert name == ':1.7'
            return Variant(answer, (43 if self.mutation == 'wrong-pid' or
                                    self.mutation == 'changed-pid' and self.calls.count((ref, method)) > 1 else 42,))
        if address == self.session_address:
            assert (ref, interface, method, parameters, answer) == (
                (':1.1', browser.ACCESS_OBJECT), browser.ACCESS_SERVICE, 'GetAddress', None, '(s)')
            address = 'unix:path=/tmp/foreign' if self.mutation == 'substituted-address' else self.address
            return Variant(answer, (address,))
        if method == 'GetChildren':
            assert interface == browser.ACCESSIBLE and answer == '(a(so))' and parameters is None
            value = self.children(ref)
            return Variant('(as)' if self.mutation == 'wrong-type' and ref == self.window else answer, (value,))
        roles = {self.app: 'APPLICATION', self.window: 'FRAME', self.web: 'DOCUMENT_WEB',
                 self.embedded: 'EMBEDDED', self.dialog: 'DIALOG', self.allow: 'PUSH_BUTTON', self.deny: 'PUSH_BUTTON'}
        roles[self.other] = 'PANEL' if self.mutation in (
            'shared-opaque', 'shared-dialog', 'shared-control', 'shared-other', 'ancestor-window') else 'DIALOG'
        roles[self.branch] = roles[self.third] = 'PANEL'
        roles[self.toolbar] = 'DIALOG'
        roles[self.extra_button] = 'PUSH_BUTTON'
        roles[self.toolbar_web] = roles[self.extra_web] = 'DOCUMENT_WEB'
        if self.mutation in ('unknown-role', 'invalid-role'):
            roles[self.window] = self.mutation.split('-')[0].upper()
        if method == 'GetRole':
            assert interface == browser.ACCESSIBLE and answer == '(u)' and parameters is None
            return Variant(answer, (99 if self.mutation == 'unexpected-role' and ref == self.window
                                    else int(getattr(self.Roles, roles[ref])),))
        if method == 'GetState':
            assert interface == browser.ACCESSIBLE and answer == '(au)' and parameters is None
            if self.mutation == 'service-error' and ref == self.window:
                raise RuntimeError('private diagnostic')
            states = [self.States.VISIBLE, self.States.SHOWING, self.States.ENABLED, self.States.SENSITIVE]
            if ((self.mutation == 'unverified-window' and ref == self.window)
                    or (self.mutation == 'hidden-toolbar' and ref == self.toolbar)
                    or (self.mutation == 'hidden-projection' and ref == self.branch)
                    or (self.mutation == 'hidden-toolbar-web' and ref == self.toolbar_web)):
                states.remove(self.States.SHOWING)
            if self.mutation == 'defunct' and ref == self.dialog:
                states.append(self.States.DEFUNCT)
            return Variant(answer, ([0, sum(1 << (value - 32) for value in states)],))
        if ref == self.toolbar and method == 'Get':
            assert parameters.signature == '(ss)' and parameters.value == (browser.ACCESSIBLE, 'Parent')
            assert interface == browser.PROPERTIES and answer == '(v)'
            parent = self.window
            if self.mutation == 'canonical-second':
                parent = self.branch
            elif self.mutation == 'changed-parent' and self.calls.count((ref, method)) > 1:
                parent = self.branch
            elif self.mutation == 'outside-parent':
                parent = self.third
            elif self.mutation == 'crossed-parent':
                parent = (':1.8', self.window[1])
            return Variant(answer, (Variant('(s)' if self.mutation == 'parent-type' else '(so)', parent),))
        if ref == self.toolbar_web and method == 'GetAttributeValue':
            assert interface == browser.DOCUMENT and answer == '(s)' and parameters.signature == '(s)'
            name, = parameters.value
            assert name in ('URI', 'Title')
            package = ('full' if self.package == 'reader' else 'reader') if self.mutation == 'wrong-package' else self.package
            value = browser.EXTENSION + browser.PACKAGES[package][1] if name == 'URI' else 'Kareero Companion'
            if self.mutation == 'missing-uri' and name == 'URI':
                value = ''
            if self.mutation == 'spoofed-title' and name == 'Title':
                value += ' copied'
            if self.mutation == 'changed-uri' and name == 'URI' and self.calls.count((ref, method)) > 2:
                value += '?changed'
            if self.mutation == 'background-page' and name == 'URI':
                value = 'about:blank'
            return Variant('(u)' if self.mutation == 'attribute-type' else answer, (value,))
        if ref == self.other:
            if method == 'GetInterfaces':
                return Variant(answer, ([browser.ACCESSIBLE],))
            assert method == 'Get' and parameters.value == (browser.ACCESSIBLE, 'Name')
            return Variant(answer, (Variant('s', 'Toolbar'),))
        assert ref in (self.dialog, self.allow, self.deny, self.extra_button)
        text = 'Read data on ' + ('example.invalid' if self.mutation == 'wrong-site' else 'careers.example.invalid')
        if method == 'GetInterfaces':
            assert ref == self.dialog and interface == browser.ACCESSIBLE and answer == '(as)' and parameters is None
            return Variant(answer, ([browser.ACCESSIBLE, browser.TEXT],))
        if method == 'Get':
            assert interface == browser.PROPERTIES and answer == '(v)' and parameters.signature == '(ss)'
            if parameters.value == (browser.TEXT, 'CharacterCount'):
                assert ref == self.dialog
                return Variant(answer, (Variant('u' if self.mutation == 'wrong-length-type' else 'i', len(text)),))
            assert parameters.value == (browser.ACCESSIBLE, 'Name')
            name = {self.dialog: '', self.allow: 'Allow', self.deny: 'Cancel', self.extra_button: 'Later'}[ref]
            if self.mutation == 'wrong-name' and ref == self.deny:
                name = 'Allow'
            return Variant(answer, (Variant('u' if self.mutation == 'wrong-variant' else 's', name),))
        assert (ref, method, interface, parameters.signature, parameters.value, answer) == (
            self.dialog, 'GetText', browser.TEXT, '(ii)', (0, len(text)), '(s)')
        return Variant(answer, (text,))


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

    def test_exact_combined_probe_creates_no_children_or_mappings_after_unshare(self):
        from unittest.mock import patch
        masks = ((False, browser.CLONE_NEWUSER),
                 (True, browser.CLONE_NEWUSER | browser.CLONE_NEWPID | browser.CLONE_NEWNET))
        for combined, expected in masks:
            with self.subTest(combined=combined), patch.object(browser.ctypes, 'CDLL') as libc, \
                 patch.object(browser.os, 'fork', return_value=0) as fork, \
                 patch.object(browser.os, 'waitpid') as wait, \
                 patch.object(browser.os, '_exit', side_effect=SystemExit) as exit_child:
                libc.return_value.unshare.return_value = 0
                with self.assertRaises(SystemExit):
                    browser.namespace_probe(combined=combined)
                libc.return_value.unshare.assert_called_once_with(expected)
                exit_child.assert_called_once_with(0)
                fork.assert_called_once_with()
                wait.assert_not_called()

    def test_combined_refusal_never_launches_the_browser(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        profile = Mock()
        profile.resolve.return_value = profile
        profile.stat.return_value = SimpleNamespace(st_uid=61002)
        profile.iterdir.return_value = [SimpleNamespace(name='NativeMessagingHosts')]
        for status, expected in ((10 << 8, 'combined-namespace-denied'), (11 << 8, 'combined-namespace-unavailable'),
                                 (12 << 8, 'combined-namespace-probe'), (9, 'combined-namespace-probe')):
            with (self.subTest(expected=expected), patch.object(browser, 'PROFILE', profile),
                  patch.object(browser, 'isolated_env', return_value={}),
                  patch.object(browser, 'markers', return_value=set()), patch.object(browser, 'launch_resources'),
                  patch.object(browser.os, 'geteuid', return_value=61002), patch.object(browser.ctypes, 'CDLL'),
                  patch.object(browser.os, 'fork', side_effect=[123, 124]),
                  patch.object(browser.os, 'waitpid', side_effect=[(123, 0), (124, status)]) as wait,
                  patch.object(browser, 'launch') as launch):
                with self.assertRaisesRegex(browser.BrowserFailure, '^' + expected + '$'):
                    browser.visit('full', 'changed', Mock(), Mock())
                self.assertEqual(wait.call_count, 2)
                launch.assert_not_called()

    def test_combined_deadline_reaps_the_same_disposable_child(self):
        from unittest.mock import patch
        with (patch.object(browser.ctypes, 'CDLL'), patch.object(browser.os, 'fork', return_value=124),
              patch.object(browser.os, 'waitpid', side_effect=[(0, 0), (124, 9)]) as wait,
              patch.object(browser.os, 'kill') as kill, patch.object(browser.time, 'monotonic', side_effect=[0, 4])):
            with self.assertRaisesRegex(browser.BrowserFailure, '^combined-namespace-probe$'):
                browser.namespace_probe(combined=True)
            kill.assert_called_once_with(124, browser.signal.SIGKILL)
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
        for failure, expected in (('first', 'first-response-unreadable-output'),
                                  ('exit', 'process-exit-unreadable-output'),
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
                    if failure == 'inventory' and method == 'Target.getTargets':
                        raise browser.BrowserFailure('private')
                    return {}
                client.request.side_effect = request
                client.deadline = 100
                toolbar = SimpleNamespace(client=client, targets=browser.Targets('full'), pid=42)
                alive = browser.BrowserFailure('process-exit') if failure == 'exit' else None
                with patch.object(browser, 'process_alive', side_effect=alive), \
                     patch.object(browser.time, 'monotonic', return_value=0), \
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
             patch.object(browser.os, 'close') as close, patch.object(browser.os, 'listdir', return_value=[]), \
             patch.object(browser, 'diagnostic_buffer', return_value=14), \
             patch.object(browser.os, 'posix_spawn', side_effect=OSError('private spawn')) as spawn:
            with self.assertRaisesRegex(browser.BrowserFailure, '^process-spawn$'):
                browser.launch({}, object(), 10)
            spawn.assert_called_once()
            self.assertEqual(spawn.call_args.args, (browser.CHROME, (
                browser.CHROME, '--remote-debugging-pipe', '--user-data-dir=/visit/profile',
                '--load-extension=/visit/extension', '--disable-extensions-except=/visit/extension',
                '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
                '--disable-component-update', '--disable-sync', '--disable-default-apps',
                '--disable-component-extensions-with-background-pages', '--force-renderer-accessibility',
                '--lang=en-US', '--window-size=960,700', 'about:blank'), {}))
            actions = spawn.call_args.kwargs['file_actions']
            self.assertIn((browser.os.POSIX_SPAWN_DUP2, 14, 2), actions)
            close.assert_any_call(14)


class EarlyDiagnosticTests(unittest.TestCase):
    def test_only_complete_unambiguous_stock_startup_messages_receive_a_class(self):
        prefix = b'[81:81:1122/150210.994932:ERROR:process/start.cc:113] '
        bare_loader = (b'/tools/chrome-linux64/chrome: error while loading shared libraries: libnss3.so: '
                       b'cannot open shared object file: No such file or directory')
        examples = {
            'loader': bare_loader,
            'apparmor': prefix + b'AppArmor denied creation of the user namespace.',
            'sandbox': prefix + b'No usable sandbox! Generic guidance can mention AppArmor.',
            'namespace': prefix + b'Failed to move to new namespace: PID namespaces supported: Operation not permitted (1)',
            'crashpad': b'chrome_crashpad_handler: --database is required',
            'proc': prefix + b'readlink(/proc/self/exe): Invalid argument (22)',
            'display': prefix + b'Missing X server or $DISPLAY',
            'profile': prefix + b'Failed to create /visit/profile/SingletonLock: Permission denied',
            'thread': prefix + b'pthread_create: Resource temporarily unavailable (11)',
            'ipc': prefix + b'Failed to connect to the bus: Failed to connect to socket /closed/private',
            'permission': prefix + b'open /private/synthetic: Permission denied',
            'pipes': prefix + b'Remote debugging pipe file descriptors are not open.',
            'format': b'/tools/chrome-linux64/chrome: lib.so: invalid ELF header',
        }
        for kind, raw in examples.items():
            with self.subTest(kind=kind):
                self.assertEqual(browser.diagnostic_class(raw + b'\n'), kind)
                self.assertEqual(browser.diagnostic_class(raw + b'\n' + raw + b'\n'), kind)
                self.assertEqual(browser.diagnostic_class(raw), 'unconfirmed')
        self.assertIsNone(browser.diagnostic_class(b''))
        for data in (bare_loader + b'\n' + examples['display'] + b'\n',
                     bare_loader + b'\n' + b'private unrelated output\n',
                     b'private URL with phrase Missing X server or $DISPLAY\n', b'\xff\n',
                     b'\n', b'x' * browser.STDERR_LIMIT + b'\n'):
            self.assertEqual(browser.diagnostic_class(data), 'unconfirmed')

    def test_fatal_fallback_uses_only_one_complete_reviewed_chromium_record(self):
        prefix = b'[81:81:1122/150210.994932:FATAL:'
        zygote = prefix + b'content/browser/zygote_host/zygote_host_impl_linux.cc:113] Check failed.\n'
        sandbox = prefix + b'namespace_sandbox.cc(46)] Check failed: . : Operation not permitted (1)\n'
        launcher = prefix + b'base/process/launch_posix.cc:97] Check failed: ret == 0.\n'
        for record, kind in ((zygote, 'zygote'), (sandbox, 'sandbox'), (launcher, 'launcher')):
            with self.subTest(kind=kind):
                self.assertEqual(browser.diagnostic_class(record), 'fatal-' + kind)
                self.assertIn('chrome-stderr-fatal-' + kind, browser.FAILURE_STAGES)
        recognized = prefix + b'zygote_host_impl_linux.cc:113] No usable sandbox!\n'
        self.assertEqual(browser.diagnostic_class(recognized), 'sandbox')
        for refused in (
            zygote[:-1], zygote + zygote, zygote + sandbox, zygote + b'private unrelated output\n',
            b'No usable sandbox!\n' + zygote, zygote.replace(b':FATAL:', b':ERROR:'),
            zygote.replace(b'zygote_host_impl_linux.cc', b'unknown.cc'),
            zygote.replace(b'content/browser', b'private/user/content/browser'),
            zygote.replace(b'Check failed.', b'Check failed: private@example.invalid'),
            zygote.replace(b'Check failed.', b'Check failed. Additional private data'),
            zygote.replace(b':113]', b':abc]'),
        ):
            with self.subTest(refused=refused):
                self.assertEqual(browser.diagnostic_class(refused), 'unconfirmed')

    def test_complete_unattributed_records_do_not_claim_a_diagnostic(self):
        from unittest.mock import patch
        fatal = b'[27:12:1111/130200.000000:FATAL:zygote_host_impl_linux.cc:113] Check failed.\n'
        unknown = b'Unrecognized startup message\n'
        for data, expected in (
            (unknown, 'unclassified'), (fatal + unknown, 'unclassified'),
            (fatal * 2, 'unclassified'), (unknown + fatal[:-1], 'unconfirmed'),
            (unknown + b'\x00\n', 'unconfirmed'), (unknown + b'\n', 'unconfirmed'),
            (unknown * 161, 'unconfirmed'), (b'x' * 2049 + b'\n', 'unconfirmed'),
        ):
            with self.subTest(length=len(data), category=expected), \
                 patch.object(browser.os, 'lseek', return_value=len(data)), \
                 patch.object(browser.os, 'pread', return_value=data):
                self.assertEqual(browser.read_diagnostic(19), expected)
        with patch.object(browser.os, 'lseek', side_effect=OSError('unavailable')):
            self.assertEqual(browser.read_diagnostic(19), 'unconfirmed')
        labels = {stage + '-' + label for stage in browser.EARLY_EXITS for label in browser.EARLY_OUTPUT.values()}
        self.assertTrue(labels.issubset(browser.FAILURE_STAGES))
        self.assertTrue(all(len(item.encode('ascii')) + 1 <= 64 for item in labels))
        self.assertFalse(labels.intersection(browser.STAGES))

    def test_fixed_size_buffer_and_changes_during_read_fail_closed(self):
        from unittest.mock import patch
        raw = b'No usable sandbox!\n'
        for size in (-1, browser.STDERR_LIMIT):
            with self.subTest(size=size), patch.object(browser.os, 'lseek', return_value=size), \
                 patch.object(browser.os, 'pread') as read:
                self.assertEqual(browser.read_diagnostic(19), 'unconfirmed')
                read.assert_not_called()
        for end, data, expected in ((len(raw), raw, 'sandbox'), (len(raw) + 1, raw, 'unconfirmed'),
                                    (len(raw), raw[:-1], 'unconfirmed')):
            with self.subTest(end=end, data=data), patch.object(browser.os, 'lseek', side_effect=[len(raw), end]), \
                 patch.object(browser.os, 'pread', return_value=data) as read:
                self.assertEqual(browser.read_diagnostic(19), expected)
                read.assert_called_once_with(19, len(raw), 0)

    def test_memfd_shape_is_preallocated_sealed_and_retired_on_failed_preparation(self):
        from unittest.mock import patch
        seals = browser.fcntl.F_SEAL_GROW | browser.fcntl.F_SEAL_SHRINK | browser.fcntl.F_SEAL_SEAL
        for found in (seals, 0):
            with self.subTest(found=found), patch.object(browser.os, 'memfd_create', return_value=8) as create, \
                 patch.object(browser.os, 'ftruncate') as allocate, patch.object(browser.os, 'close') as close, \
                 patch.object(browser.fcntl, 'fcntl', side_effect=[0, found]) as seal:
                if found:
                    self.assertEqual(browser.diagnostic_buffer(), 8)
                    close.assert_not_called()
                else:
                    with self.assertRaises(browser.BrowserFailure):
                        browser.diagnostic_buffer()
                    close.assert_called_once_with(8)
                create.assert_called_once_with('chrome-stderr', browser.os.MFD_CLOEXEC | browser.os.MFD_ALLOW_SEALING)
                allocate.assert_called_once_with(8, browser.STDERR_LIMIT)
                seal.assert_any_call(8, browser.fcntl.F_ADD_SEALS, seals)

    def test_real_anonymous_descriptor_cannot_grow_or_shrink(self):
        descriptor = browser.diagnostic_buffer()
        try:
            self.assertEqual(browser.os.fstat(descriptor).st_size, browser.STDERR_LIMIT)
            self.assertFalse(browser.os.get_inheritable(descriptor))
            self.assertIsNone(browser.read_diagnostic(descriptor))
            for length in (0, browser.STDERR_LIMIT + 1):
                with self.assertRaises(OSError):
                    browser.os.ftruncate(descriptor, length)
            raw = b'Remote debugging pipe file descriptors are not open.\n'
            self.assertEqual(browser.os.write(descriptor, raw), len(raw))
            self.assertEqual(browser.read_diagnostic(descriptor), 'pipes')
            browser.os.lseek(descriptor, browser.STDERR_LIMIT, browser.os.SEEK_SET)
            with self.assertRaises(OSError):
                browser.os.write(descriptor, b'x')
            self.assertEqual(browser.read_diagnostic(descriptor), 'unconfirmed')
        finally:
            browser.os.close(descriptor)

    def test_first_reply_success_and_post_reply_exit_never_sample_diagnostics(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        version = {'product': 'Chrome/159.0.8154.112'}
        for fail in (None, browser.ProcessExit(SimpleNamespace(si_code=browser.os.CLD_KILLED,
                                                                 si_status=browser.signal.SIGKILL))):
            with self.subTest(fail=fail), patch.object(browser, 'process_alive', side_effect=[None, fail]), \
                 patch.object(browser, 'read_diagnostic') as read:
                client = Mock(diagnostics=11)
                client.request.return_value = version
                if fail is None:
                    self.assertEqual(browser.first_browser_reply(client, 21), version)
                else:
                    with self.assertRaisesRegex(browser.BrowserFailure, '^process-exit$'):
                        browser.first_browser_reply(client, 21)
                read.assert_not_called()
                client.close_diagnostics.assert_called_once_with()

    def test_first_reply_failures_emit_only_fixed_reason_and_never_request_again(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        trap = browser.ProcessExit(SimpleNamespace(si_code=browser.os.CLD_DUMPED, si_status=browser.signal.SIGTRAP))
        for failure, alive, diagnostic, expected in (
            (browser.ReplyFailure('empty'), [None, None], None, 'first-response-empty-no-output'),
            (browser.ReplyFailure('malformed'), [None, None], None, 'first-response-malformed-no-output'),
            (browser.ReplyFailure('timeout'), [None, None], None, 'first-response-timeout-no-output'),
            (OSError('private'), [None, None], 'unconfirmed', 'first-response-unreadable-output'),
            (OSError('private'), [None, trap], 'unconfirmed', 'process-exit-trap-unreadable-output'),
            (OSError('private'), [trap], 'unclassified', 'process-exit-trap-unclassified-output'),
            (OSError('private'), [None, trap], None, 'process-exit-trap-no-output'),
            (browser.ReplyFailure('timeout'), [None, None], 'unconfirmed', 'first-response-timeout-unreadable-output'),
            (browser.ReplyFailure('empty'), [None, None], 'unclassified', 'first-response-empty-unclassified-output'),
            (OSError('private'), [trap], 'proc', 'chrome-stderr-proc'),
            (OSError('private'), [trap], 'fatal-zygote', 'chrome-stderr-fatal-zygote'),
        ):
            with self.subTest(expected=expected), patch.object(browser, 'process_alive', side_effect=alive), \
                 patch.object(browser, 'read_diagnostic', return_value=diagnostic) as read:
                client = Mock(diagnostics=11)
                client.request.side_effect = failure
                with self.assertRaisesRegex(browser.BrowserFailure, '^' + expected + '$'):
                    browser.first_browser_reply(client, 21)
                read.assert_called_once_with(11)
                client.close_diagnostics.assert_called_once_with()
                self.assertEqual(client.request.call_count, int(len(alive) == 2))


class FirstToolbarDiagnosticsTests(unittest.TestCase):
    def toolbar(self):
        from unittest.mock import Mock
        client = Mock(deadline=100)
        client.request.return_value = {}
        targets = Mock(blank_context='context', worker_seen='w')
        toolbar = browser.Toolbar(client, targets, 'full', 'changed', {}, 42)
        toolbar.live_targets = Mock(return_value={'worker': 'w'})
        toolbar.attach = Mock(return_value='session')
        toolbar.frame = Mock(return_value=('frame', 'epoch'))
        return toolbar

    def test_worker_first_boundaries_and_original_failure_survives_failed_detach(self):
        from unittest.mock import patch
        cases = ('discovery', 'attach', 'read', 'release', 'validation', 'inventory', 'read-and-release')
        for case in cases:
            toolbar = self.toolbar()
            if case == 'discovery': toolbar.live_targets.return_value = {}
            if case == 'attach': toolbar.attach.side_effect = ValueError('private')
            if case in ('release', 'read-and-release'): toolbar.client.request.side_effect = ValueError('private')
            if case == 'inventory': toolbar.live_targets.side_effect = [{'worker': 'w'}, ValueError('private')]
            evidence = [False, [[1, 2]], []] if case != 'validation' else [True, [[1, 2]], []]
            failure = ValueError('private') if case in ('read', 'read-and-release') else None
            label = {'discovery': 'first-worker-discovery', 'attach': 'first-worker-attach',
                     'read': 'first-worker-read', 'read-and-release': 'first-worker-read',
                     'release': 'first-worker-release', 'validation': 'first-worker-validation',
                     'inventory': 'first-worker-inventory'}[case]
            def wait(predicate, *_): return predicate()
            with (self.subTest(case=case), patch.object(browser, 'wait_for', side_effect=wait),
                  patch.object(browser, 'evaluate', side_effect=failure, return_value=evidence),
                  self.assertRaisesRegex(browser.BrowserFailure, '^' + label + '$')):
                toolbar.guard_no_grant()
            if case in ('read', 'read-and-release', 'release', 'validation', 'inventory'):
                toolbar.client.request.assert_called_once_with('Target.detachFromTarget', {'sessionId': 'session'})

    def test_first_action_boundaries_and_order_without_extra_calls(self):
        from unittest.mock import patch
        for case in ('inventory', 'worker-discovery', 'worker-attach', 'call', 'release', 'target', 'attach', 'frame', 'success'):
            toolbar = self.toolbar()
            toolbar.live_targets.side_effect = [{'worker': 'w'}, {'worker': 'w'}, {'worker': 'w', 'popup': 'p'}]
            if case == 'inventory': toolbar.live_targets.side_effect = [{'worker': 'w', 'popup': 'p'}]
            if case == 'worker-discovery': toolbar.live_targets.side_effect = [{'worker': 'w'}, {}]
            if case == 'worker-attach': toolbar.attach.side_effect = ValueError('private')
            if case == 'release': toolbar.client.request.side_effect = ValueError('private')
            if case == 'target': toolbar.live_targets.side_effect = [{'worker': 'w'}, {'worker': 'w'}, {'worker': 'w'}]
            if case == 'attach': toolbar.attach.side_effect = ['session', ValueError('private')]
            if case == 'frame': toolbar.frame.side_effect = ValueError('private')
            def wait(predicate, *_): return predicate()
            label = ('action-eval-nontrue' if case == 'call' else
                     'first-action-worker-release' if case == 'release' else 'first-action-' + case)
            with (self.subTest(case=case), patch.object(browser, 'wait_for', side_effect=wait),
                  patch.object(browser, 'evaluate', return_value=case != 'call') as evaluate):
                if case == 'success':
                    toolbar.open()
                    self.assertEqual(toolbar.popup_id, 'p')
                    self.assertEqual(toolbar.attach.call_args_list[0].args, ('w',))
                    self.assertEqual(toolbar.attach.call_args_list[1].args, ('p',))
                    toolbar.client.request.assert_called_once_with('Target.detachFromTarget', {'sessionId': 'session'})
                    evaluate.assert_called_once()
                else:
                    with self.assertRaisesRegex(browser.BrowserFailure, '^' + label + '$'):
                        toolbar.open()

    def test_first_snapshot_is_the_existing_status_read_and_later_reads_keep_old_behavior(self):
        from unittest.mock import Mock, patch
        toolbar = self.toolbar()
        toolbar.snapshot = Mock(side_effect=ValueError('private'))
        with patch.object(browser, 'wait_for', side_effect=lambda predicate, *_: predicate()):
            with self.assertRaisesRegex(browser.BrowserFailure, '^first-action-snapshot$'):
                toolbar.wait_status({''})
            toolbar.first_diagnostic = False
            with self.assertRaises(ValueError):
                toolbar.wait_status({''})
        self.assertEqual(toolbar.snapshot.call_count, 2)

    def test_worker_operation_failures_are_closed_and_preserve_first_failure(self):
        from unittest.mock import patch
        for operation in ('tabs-query', 'permissions-contains', 'permissions-get-all'):
            toolbar = self.toolbar()
            toolbar.client.request.side_effect = ValueError('failed release')
            with (self.subTest(operation=operation),
                  patch.object(browser, 'wait_for', side_effect=lambda predicate, *_: predicate()),
                  patch.object(browser, 'evaluate', return_value=operation) as evaluate,
                  self.assertRaisesRegex(browser.BrowserFailure, '^worker-eval-' + operation + '$')):
                toolbar.guard_no_grant()
            evaluate.assert_called_once()
            self.assertIn('worker-eval-' + operation, browser.FAILURE_STAGES)
            self.assertIsNone(toolbar.tab)

    def test_first_query_closed_labels_and_later_unrecognized_values(self):
        from unittest.mock import patch
        for label in browser.FIRST_WORKER_OPERATIONS:
            for first in (True, False):
                toolbar = self.toolbar()
                toolbar.first_diagnostic = first
                with (self.subTest(label=label, first=first),
                      patch.object(browser, 'wait_for', side_effect=lambda predicate, *_: predicate()),
                      patch.object(browser, 'evaluate', return_value=label) as evaluate,
                      self.assertRaises(browser.BrowserFailure) as failure):
                    toolbar.guard_no_grant()
                self.assertEqual(str(failure.exception), ('worker-eval-' + label) if first else 'browser-guard')
                expression = evaluate.call_args.args[2]
                if first:
                    self.assertIn('Reflect.apply(query, api, [{}])', expression)
                    self.assertEqual(expression.count('Reflect.apply(query, api, [{}])'), 1)
                else:
                    self.assertIn('chrome.tabs.query({})', expression)
                self.assertIsNone(toolbar.tab)
        self.assertNotIn('worker-eval-unrecognized', browser.FAILURE_STAGES)

    def test_first_query_expression_preserves_receiver_and_one_call(self):
        import json
        import subprocess
        from unittest.mock import patch
        toolbar = self.toolbar()
        with (patch.object(browser, 'wait_for', side_effect=lambda predicate, *_: predicate()),
              patch.object(browser, 'evaluate', return_value=[False, [[1, 2]], []]) as evaluate):
            toolbar.guard_no_grant()
        expression = evaluate.call_args.args[2]
        # Isolated in-memory JavaScript stubs only: no browser or host access.
        script = r"""
const fs = require('fs'); const expression = fs.readFileSync(0, 'utf8');
(async () => {
  const results = [];
  for (const mode of ['missing', 'accessor', 'lookup', 'noncallable', 'sync', 'reject', 'success']) {
    let calls = 0, correct = true;
    const tabs = {query: function(arg) {
      calls++; correct = correct && this === tabs && arguments.length === 1 &&
        JSON.stringify(arg) === '{}';
      if (mode === 'sync') throw new Error('private');
      if (mode === 'reject') return Promise.reject(new Error('private'));
      return Promise.resolve([{id: 1, windowId: 2}]);
    }};
    if (mode === 'noncallable') tabs.query = 4;
    if (mode === 'lookup') Object.defineProperty(tabs, 'query', {get() { throw new Error('private'); }});
    const chrome = {runtime: {id:'ecmebohahpppjkdmbelpjhgjajogncjk',
      onMessage: {hasListeners() { return true; }}, onConnect: {hasListeners() { return true; }}},
      tabs: mode === 'missing' ? undefined : tabs,
      permissions: {contains: async () => false, getAll: async () => ({origins: []})}};
    if (mode === 'accessor') Object.defineProperty(chrome, 'tabs', {get() { throw new Error('private'); }});
    const result = await eval(expression);
    results.push([result, calls, correct]);
  }
  process.stdout.write(JSON.stringify(results));
})().catch(() => { process.exitCode = 1; });
"""
        result = subprocess.run(['node', '-e', script], input=expression, text=True,
                                capture_output=True, timeout=5, check=True)
        self.assertEqual(json.loads(result.stdout), [
            ['tabs-missing', 0, True], ['tabs-accessor', 0, True], ['tabs-lookup', 0, True],
            ['tabs-not-callable', 0, True], ['tabs-invocation', 1, True], ['tabs-rejected', 1, True],
            [[False, [[1, 2]], []], 1, True]])

    def test_listener_readiness_stays_within_one_evaluation(self):
        import json
        import subprocess
        from unittest.mock import patch
        expressions = {}
        for revision in ('original', 'changed'):
            toolbar = self.toolbar()
            toolbar.revision = revision
            with (patch.object(browser, 'wait_for', side_effect=lambda predicate, *_: predicate()),
                  patch.object(browser, 'evaluate', return_value=[False, [[1, 2]], []]) as evaluate):
                toolbar.guard_no_grant()
            evaluate.assert_called_once()
            expressions[revision] = evaluate.call_args.args[2]
        self.assertNotIn('onConnect', expressions['original'])
        script = r"""
const fs = require('fs'); const expressions = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const results = [];
  for (const [revision, expression] of Object.entries(expressions))
  for (const mode of ['immediate','delayed','absent','missing-runtime','missing-listeners','bad-method','expired',
                      'bad-id','bad-result','throw','changed','clock','missing-connection',
                      'false-connection','bad-connection']) {
    let ms = 0, samples = 0, queries = 0, receiver = true, order = [];
    const performance = {now: () => mode === 'clock' ? NaN : ms};
    const setTimeout = fn => { ms += mode === 'expired' ? 1001 : 25; fn(); };
    const message = {hasListeners() { receiver &&= this === message; order.push('message');
      samples++; if (mode === 'throw') throw Error('private');
      return mode === 'bad-result' ? 1 : mode !== 'absent' && mode !== 'expired' && (mode !== 'delayed' || samples >= 3); }};
    const connection = {hasListeners() { receiver &&= this === connection; order.push('connection');
      if (mode === 'bad-connection') return 'true';
      if (mode === 'false-connection') return false;
      return mode !== 'absent' && (mode !== 'delayed' || samples >= 3); }};
    const runtime = {id: mode === 'bad-id' ? 'wrong' : 'ecmebohahpppjkdmbelpjhgjajogncjk',
      onMessage: mode === 'missing-listeners' ? undefined : mode === 'bad-method' ? {} : message};
    if (revision === 'original' && mode !== 'missing-connection') {
      Object.defineProperty(runtime, 'onConnect', {get() { throw Error('private'); }});
    } else if (revision === 'changed' && mode !== 'missing-connection') {
      runtime.onConnect = connection;
    }
    const tabs = {query(arg) { queries++; receiver &&= this === tabs && arguments.length === 1 && JSON.stringify(arg) === '{}';
      order.push('query'); return Promise.resolve([{id:1, windowId:2}]); }};
    const chrome = {runtime: mode === 'missing-runtime' ? undefined : runtime, tabs, permissions: {contains: async () => {order.push('contains'); return false;},
      getAll: async () => {order.push('all'); return {origins:[]};}}};
    if (mode === 'changed') Object.defineProperty(chrome, 'runtime', {get() {
      return samples > 0 ? {...runtime} : runtime; }});
    const result = await eval(expression);
    results.push([revision, mode, result, samples, queries, receiver, order.slice(-3)]);
  }
  process.stdout.write(JSON.stringify(results));
})().catch(() => {process.exitCode = 1;});
"""
        result = subprocess.run(['node', '-e', script], input=json.dumps(expressions), text=True,
                                capture_output=True, timeout=5, check=True)
        rows = {(revision, mode): values for revision, mode, *values in json.loads(result.stdout)}
        for revision in expressions:
            successes = [('immediate', 1), ('delayed', 3)]
            refusals = [('absent', 'ready-timeout'), ('missing-runtime', 'ready-timeout'),
                        ('missing-listeners', 'ready-timeout'), ('expired', 'ready-timeout'),
                        ('bad-method', 'ready-shape'), ('bad-id', 'ready-identity'),
                        ('bad-result', 'ready-shape'), ('throw', 'ready-accessor'),
                        ('changed', 'ready-changed'), ('clock', 'ready-clock')]
            if revision == 'original':
                successes.append(('missing-connection', 1))
            else:
                refusals.extend([('missing-connection', 'ready-timeout'), ('false-connection', 'ready-timeout'),
                                 ('bad-connection', 'ready-shape')])
            for mode, samples in successes:
                with self.subTest(revision=revision, mode=mode):
                    self.assertEqual(rows[revision, mode],
                                     [[False, [[1, 2]], []], samples, 1, True, ['query', 'contains', 'all']])
            for mode, reason in refusals:
                with self.subTest(revision=revision, mode=mode):
                    self.assertEqual(rows[revision, mode][0], reason)
                    self.assertEqual(rows[revision, mode][2], 0)
            self.assertEqual(rows[revision, 'absent'][1], 40)

    def test_unknown_revision_stops_before_worker_attachment_and_evaluation(self):
        from unittest.mock import patch
        toolbar = self.toolbar()
        toolbar.revision = 'unknown'
        with patch.object(browser, 'evaluate') as evaluate, self.assertRaises(browser.BrowserFailure):
            toolbar.guard_no_grant()
        toolbar.attach.assert_not_called()
        evaluate.assert_not_called()

    def test_focus_predicates_have_closed_stage_specific_refusals(self):
        from unittest.mock import Mock, patch
        def make():
            def box(name, visible=True):
                return {'rectangle': [0, 0, 20, 20], 'visible': visible, 'enabled': True,
                        'text': browser.LABELS[name], 'focusVisible': True}
            controls = {name: box(name, name != 'allow-origin') for name in ('approved-read','allow-origin','stop')}
            return {'url': browser.EXTENSION + browser.PACKAGES['reader'][1], 'action': True,
                    'headings': ['Kareero Companion'], 'width': 300, 'height': 300, 'epoch': 1,
                    'status': '', 'site': None, 'controls': controls, 'focused': True, 'active': 'approved-read',
                    'lines': ['Kareero Companion', browser.LABELS['approved-read'], browser.LABELS['stop']]}
        for stage in browser.FOCUS_STAGES:
            for reason in browser.FOCUS_FAILURES:
                raw = make()
                if reason == 'content': raw['headings'] = []
                if reason == 'lines': raw['lines'] = ['Kareero Companion', 'unexpected']
                if reason == 'document': raw['focused'] = False
                if reason == 'control': raw['active'] = 'foreign'
                if reason == 'enabled': raw['controls']['approved-read']['enabled'] = False
                if reason == 'ring': raw['controls']['approved-read']['focusVisible'] = False
                if reason == 'view': raw['controls']['approved-read']['rectangle'] = [500, 500, 20, 20]
                if reason in ('key', 'exhausted'): raw['active'] = ''
                toolbar = browser.Toolbar(Mock(), browser.Targets('reader'), 'reader', 'original', {}, 42)
                toolbar.snapshot = Mock(side_effect=browser.BrowserFailure('browser-guard') if reason == 'snapshot' else None,
                                        return_value=raw)
                toolbar.key = Mock(side_effect=ValueError('private') if reason == 'key' else None)
                label = f'focus-{stage}-{reason}'
                with self.subTest(stage=stage, reason=reason), self.assertRaisesRegex(browser.BrowserFailure, '^' + label + '$'):
                    toolbar.focus('approved-read', '', site=False, allow='hidden', stage=stage)
                self.assertIn(label, browser.FAILURE_STAGES)
                self.assertEqual(toolbar.key.call_count, 8 if reason == 'exhausted' else 1 if reason == 'key' else 0)
        # The existing successful focused-control path spends no additional key.
        toolbar = browser.Toolbar(Mock(), browser.Targets('reader'), 'reader', 'original', {}, 42)
        toolbar.snapshot, toolbar.key = Mock(return_value=make()), Mock()
        toolbar.focus('approved-read', '', site=False, allow='hidden', stage='initial')
        toolbar.key.assert_not_called()
        moved = make()
        moved['active'] = 'stop'
        toolbar.snapshot = Mock(return_value=moved)
        with self.assertRaisesRegex(browser.BrowserFailure, '^focus-offer-control$'):
            toolbar.focus('approved-read', '', site=False, allow='hidden', stage='offer', already_focused=True)
        toolbar.snapshot.assert_called_once_with()
        toolbar.key.assert_not_called()
        self.assertNotIn('focus-initial-private', browser.FAILURE_STAGES)
        with self.assertRaisesRegex(browser.BrowserFailure, '^focus$'):
            with browser.boundary('focus'):
                raise browser.BrowserFailure('focus-initial-private')

    def test_original_inline_lines_and_independent_geometry(self):
        def box(name, visible=True):
            return {'rectangle': [0, 0, 20, 20], 'visible': visible, 'enabled': True,
                    'text': browser.LABELS[name], 'focusVisible': True}
        controls = {name: box(name, name != 'allow-origin') for name in
                    ('attachment', 'attachment-with-receipt', 'approved-read', 'allow-origin', 'stop')}
        names = [browser.LABELS[name] for name in ('attachment', 'attachment-with-receipt', 'approved-read', 'stop')]
        raw = {'url': browser.EXTENSION + browser.PACKAGES['full'][1], 'action': True,
               'headings': ['Kareero Companion'], 'width': 300, 'height': 300, 'epoch': 1,
               'status': '', 'site': None, 'controls': controls, 'focused': True, 'active': 'approved-read', 'lines': []}
        for lines in (['Kareero Companion', *names], ['Kareero Companion', ' '.join(names)],
                      ['Kareero Companion', ' '.join(names[:2]), names[2], names[3]]):
            raw['lines'] = lines
            self.assertIs(browser.popup_view(raw, 'full', 'original', '', site=False, allow='hidden'), raw)
        for lines in (['Kareero Companion', names[1], names[0], *names[2:]],
                      ['Kareero Companion', names[0], names[1], names[2]],
                      ['Kareero Companion', *names, names[-1]],
                      ['Kareero Companion', names[0], names[1][:10], names[1][10:], *names[2:]],
                      ['Kareero Companion', ' '.join(names) + ' extra'],
                      ['Kareero Companion', names[0].replace(' ', '\t', 1), *names[1:]]):
            raw['lines'] = lines
            with self.subTest(lines=lines), self.assertRaisesRegex(browser.BrowserFailure, '^popup-lines$'):
                browser.popup_view(raw, 'full', 'original', '', site=False, allow='hidden')
        raw['lines'] = ['Kareero Companion', *names]
        raw['controls']['attachment']['rectangle'] = [float('nan'), 0, 20, 20]
        with self.assertRaisesRegex(browser.BrowserFailure, '^browser-guard$'):
            browser.popup_view(raw, 'full', 'original', '', site=False, allow='hidden')

    def test_offer_timeout_final_category_and_bounded_receipt(self):
        from unittest.mock import Mock, patch
        for status, category in ((None, 'unread'), ('', 'empty'), ('Checking the approved page…', 'checking'),
                                 ('No active Kareero browser session.', 'inactive'),
                                 ('Kareero browser session unavailable.', 'message-error'),
                                 (browser.UNCONFIRMED, 'unconfirmed'), ('private text', 'other')):
            self.assertEqual(browser.offer_status_category(status), category)
        for receipt, category in ((set(), ('none', 'absent')), ({'entered'}, ('none', 'entered')),
                                  ({'entered', 'refused'}, ('refused', 'entered')),
                                  ({'entered', 'closed'}, ('closed', 'entered')),
                                  ({'entered', 'offered'}, ('offered', 'entered')),
                                  ({'entered', 'offered', 'closed'}, ('offered-closed', 'entered')),
                                  ({'offered'}, ('conflict', 'absent')),
                                  ({'entered', 'denied'}, ('conflict', 'entered'))):
            with patch.object(browser, 'markers', return_value=receipt) as read:
                self.assertEqual(browser.offer_receipt_category(), category)
                read.assert_called_once_with(include_entry=True)
        with patch.object(browser, 'markers', side_effect=OSError('private')):
            self.assertEqual(browser.offer_receipt_category(), ('conflict', 'unknown'))
        toolbar = self.toolbar()
        toolbar.first_diagnostic = False
        toolbar.snapshot = Mock(side_effect=[{'status': ''}, {'status': 'Checking the approved page…'}, {'status': 'private'}])
        with patch.object(browser, 'wait_for', side_effect=lambda inspect, *_: [inspect() for _ in range(3)] and None):
            self.assertIsNone(toolbar.wait_status({'offer'}))
        self.assertEqual(toolbar.offer_status, 'other')
        self.assertEqual(toolbar.snapshot.call_count, 3)
        import review
        self.assertNotIn('offer-timeout-private-none', review.CHECKPOINTS)
        self.assertIn('offer-timeout-other-conflict-focused-unknown', review.CHECKPOINTS)

    def test_offer_expiry_uses_one_fixture_read_after_last_existing_snapshot(self):
        from unittest.mock import Mock, call, patch
        toolbar = Mock()
        toolbar.client = Mock(deadline=100)
        toolbar.revision = 'original'
        toolbar.initial_window.return_value = 'focused'
        def wait(choices):
            if choices == {''}:
                return ('', {})
            toolbar.offer_status = 'checking'
            return None
        toolbar.wait_status.side_effect = wait
        with (patch.object(browser, 'first_browser_reply', return_value={'product': 'Chrome/159.0.8154.112'}),
              patch.object(browser, 'confirm_startup'), patch.object(browser, 'markers', return_value={'entered', 'offered'}) as receipt,
              self.assertRaisesRegex(browser.BrowserFailure, '^offer-timeout-checking-offered$')):
            browser.journey(toolbar, Mock(), Mock())
        receipt.assert_called_once_with(include_entry=True)
        toolbar.initial_window.assert_called_once_with()
        self.assertEqual(toolbar.key.call_args_list, [call('Enter')])
        self.assertEqual(toolbar.wait_status.call_args_list, [call({''}), call({browser.ORIGINAL_OFFERED})])
        self.assertEqual(toolbar.guard_no_grant.call_count, 1)

    def test_initial_empty_status_and_changed_enabled_boundaries_stop_before_focus(self):
        from unittest.mock import Mock, patch
        for case in ('status', 'enabled'):
            toolbar = Mock()
            toolbar.client = Mock(deadline=100)
            toolbar.targets = Mock(invalid=False)
            toolbar.revision = 'changed'
            toolbar.wait_status.return_value = None if case == 'status' else ('', {})
            toolbar.snapshot.return_value = {'controls': {'approved-read': {'enabled': False}}}
            with (self.subTest(case=case), patch.object(browser, 'first_browser_reply', return_value={'product': 'Chrome/159.0.8154.112'}),
                  patch.object(browser, 'confirm_startup'), patch.object(browser, 'wait_for', side_effect=lambda predicate, *_: predicate()),
                  self.assertRaisesRegex(browser.BrowserFailure, '^first-action-' + case + '$')):
                browser.journey(toolbar, Mock(), Mock())
            toolbar.focus.assert_not_called()
            toolbar.wait_status.assert_called_once_with({''})
            self.assertEqual(toolbar.snapshot.call_count, int(case == 'enabled'))

    def test_initial_window_is_one_popup_evaluation_with_closed_results(self):
        import json
        import subprocess
        from unittest.mock import Mock, patch
        gate = browser.Targets('reader')
        gate.popup = ('popup', 'page', 'context')
        toolbar = browser.Toolbar(Mock(), gate, 'reader', 'changed', {}, 42)
        toolbar.popup_id, toolbar.popup_session, toolbar.tab = 'popup', 'session', (7, 42)
        with patch.object(browser, 'evaluate', return_value='focused') as evaluate:
            self.assertEqual(toolbar.initial_window(), 'focused')
        evaluate.assert_called_once()
        self.assertEqual(evaluate.call_args.args[1], 'session')
        expression = evaluate.call_args.args[2]
        self.assertEqual(expression.count('getLastFocused()'), 1)
        script = r"""
const fs = require('fs'); const expression = fs.readFileSync(0, 'utf8');
(async () => {
 let result = [];
 for (const mode of ['focused','unfocused','different','incognito','type','malformed','error']) {
   let calls = 0;
   const chrome = {windows: {getLastFocused() {
     calls++;
     if (mode === 'error') throw Error('private');
     return Promise.resolve({id:mode === 'different' ? 43 : 42,
       focused:mode === 'malformed' ? 'yes' : mode !== 'unfocused',
       incognito:mode === 'incognito', type:mode === 'type' ? 'popup' : 'normal'});
   }}};
   result.push([await eval(expression), calls]);
 }
 process.stdout.write(JSON.stringify(result));
})().catch(() => {process.exitCode = 1;});
"""
        result = subprocess.run(['node', '-e', script], input=expression, text=True, capture_output=True, timeout=5, check=True)
        self.assertEqual(json.loads(result.stdout), [['focused',1], ['unfocused',1], ['other',1],
            ['other',1], ['other',1], ['unavailable',1], ['unavailable',1]])
        toolbar.popup_id = 'other'
        with patch.object(browser, 'evaluate') as evaluate, self.assertRaises(browser.BrowserFailure):
            toolbar.initial_window()
        evaluate.assert_not_called()

    def test_window_timeout_vocabulary_and_forged_boundaries(self):
        import review
        for status in browser.OFFER_STATUS:
            for receipt in ('none', 'closed', 'refused', 'conflict'):
                for window in browser.WINDOW_STATES:
                    for entry in browser.ENTRY_STATES:
                        label = f'offer-timeout-{status}-{receipt}-{window}-{entry}'
                        self.assertLessEqual(len(label) + 1, 64)
                        self.assertIn(label, review.CHECKPOINTS)
        for forged in ('offer-timeout-inactive-none-focused-private',
                       'offer-timeout-message-error-none-focused-entered-extra',
                       'offer-timeout-other-offered-focused-entered'):
            self.assertNotIn(forged, review.CHECKPOINTS)

    def test_first_offer_refusals_preserve_the_first_failed_boundary(self):
        from unittest.mock import Mock, call, patch
        boundaries = ('first-open-key', 'first-offer-arrival', 'first-offer-receipt', 'first-offer-no-grant')
        for failed, label in enumerate(boundaries):
            for specific in (False, True):
                toolbar = Mock()
                toolbar.client = Mock(deadline=100)
                toolbar.revision = 'original'
                toolbar.initial_window.return_value = 'focused'
                toolbar.wait_status.return_value = ('ready', {})
                receipt = Mock(return_value={'offered'})
                calls = (toolbar.key, toolbar.wait_status, receipt, toolbar.guard_no_grant)
                expected = 'worker-eval-context' if specific else label
                error = browser.BrowserFailure(expected) if specific else ValueError('private')
                if failed in (1, 3):
                    ordinary = [('ready', {}), error] if failed == 1 else [None, error]
                    calls[failed].side_effect = ordinary
                else:
                    calls[failed].side_effect = error
                stage = Mock()
                with (self.subTest(label=label, specific=specific),
                      patch.object(browser, 'first_browser_reply', return_value={'product': 'Chrome/159.0.8154.112'}),
                      patch.object(browser, 'confirm_startup'), patch.object(browser, 'markers', receipt),
                      patch.object(browser, 'wait_for', side_effect=lambda predicate, *_: predicate()),
                      self.assertRaisesRegex(browser.BrowserFailure, '^' + expected + '$')):
                    browser.journey(toolbar, Mock(), stage)
                self.assertEqual(toolbar.key.call_args_list, [call('Enter')])
                self.assertEqual(toolbar.wait_status.call_args_list, [call({''})] +
                                 ([call({browser.ORIGINAL_OFFERED})] if failed >= 1 else []))
                self.assertEqual(receipt.call_args_list, [call(pending=True)] if failed >= 2 else [])
                self.assertEqual(toolbar.guard_no_grant.call_count, 2 if failed == 3 else 1)
                self.assertEqual(stage.call_args_list, [call('browser-ready'), call('initial')])
                self.assertIn(label, browser.FAILURE_STAGES)

    def test_first_offer_receipt_accepts_only_closed_boundaries(self):
        from pathlib import Path
        import subprocess
        import tempfile
        import review

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            failure = subprocess.CalledProcessError(126, 'isolated')
            for label in ('first-open-key', 'first-offer-arrival', 'first-offer-receipt',
                          'first-offer-no-grant', 'first-offer-private', 'first-offer-no-grant-extra'):
                (root / 'status').write_text(label + '\n', encoding='ascii')
                expected = label if label in ('first-open-key', 'first-offer-arrival', 'first-offer-receipt',
                                              'first-offer-no-grant') else 'scope'
                self.assertEqual(review.failure_boundary(root, failure), expected)


class PopupKeyTests(unittest.TestCase):
    def toolbar(self):
        from unittest.mock import Mock

        targets = browser.Targets('reader')
        targets.popup = ('popup', 'context', 'page')
        toolbar = browser.Toolbar(Mock(), targets, 'reader', 'changed', {}, 42)
        toolbar.popup_id, toolbar.popup_session = 'popup', 'session'
        return toolbar

    def test_enter_and_tab_send_exactly_two_events_on_the_confirmed_popup(self):
        from unittest.mock import call

        for key, number, down_kind, text in (
                ('Enter', 13, 'keyDown', {'text': '\r', 'unmodifiedText': '\r'}),
                ('Tab', 9, 'rawKeyDown', {})):
            toolbar = self.toolbar()
            toolbar.key(key)
            shared = {'key': key, 'code': key, 'windowsVirtualKeyCode': number,
                      'nativeVirtualKeyCode': number, 'modifiers': 0, 'autoRepeat': False}
            self.assertEqual(toolbar.client.request.call_args_list, [
                call('Input.dispatchKeyEvent', {'type': down_kind, **shared, **text}, session='session'),
                call('Input.dispatchKeyEvent', {'type': 'keyUp', **shared}, session='session')])

    def test_enter_refuses_an_unconfirmed_or_rebound_popup(self):
        for field in ('popup_id', 'popup_session'):
            with self.subTest(field=field):
                toolbar = self.toolbar()
                setattr(toolbar, field, None)
                with self.assertRaises(browser.BrowserFailure):
                    toolbar.key('Enter')
                toolbar.client.request.assert_not_called()
                toolbar = self.toolbar()
                toolbar.client.request.side_effect = lambda *_, **__: setattr(toolbar, field, 'replacement')
                with self.assertRaises(browser.BrowserFailure):
                    toolbar.key('Enter')
                toolbar.client.request.assert_called_once()
                self.assertEqual(toolbar.client.request.call_args.kwargs, {'session': 'session'})
        toolbar = self.toolbar()
        toolbar.targets.popup = ('another-popup', 'context', 'page')
        with self.assertRaises(browser.BrowserFailure):
            toolbar.key('Enter')
        toolbar.client.request.assert_not_called()

    def test_only_command_failure_on_release_of_a_closed_popup_can_be_tolerated(self):
        from unittest.mock import Mock

        for closed in (False, True):
            for popup_may_close in (False, True):
                toolbar = self.toolbar()
                toolbar.live_targets = Mock(return_value={} if closed else {'popup': 'popup'})
                failure = browser.CommandFailure('private')
                toolbar.client.request.side_effect = [{}, failure]
                if closed and popup_may_close:
                    toolbar.key('Enter', popup_may_close=popup_may_close)
                else:
                    with self.assertRaises(browser.CommandFailure) as observed:
                        toolbar.key('Enter', popup_may_close=popup_may_close)
                    self.assertIs(observed.exception, failure)
                self.assertEqual(toolbar.client.request.call_count, 2)
                self.assertEqual(toolbar.live_targets.call_count, int(popup_may_close))

        for responses in ([browser.CommandFailure('private')], [{}, browser.ReplyFailure('timeout')]):
            toolbar = self.toolbar()
            toolbar.live_targets = Mock(return_value={})
            toolbar.client.request.side_effect = responses
            with self.assertRaises(browser.BrowserFailure) as observed:
                toolbar.key('Enter', popup_may_close=True)
            self.assertIs(observed.exception, responses[-1])
            self.assertEqual(toolbar.client.request.call_count, len(responses))
            toolbar.live_targets.assert_not_called()


class EvaluationDiagnosticsTests(unittest.TestCase):
    def run_frames(self, phase, frames, expected=None):
        from unittest.mock import patch
        gate = browser.Targets('full')
        gate.blank = 'blank'
        with patch.object(browser.os, 'set_blocking'):
            client = browser.Pipe(5, 6, 90, gate)
        writes = []
        def write(_, packet):
            writes.append(bytes(packet))
            return len(packet)
        with (patch.object(browser.time, 'monotonic', return_value=0), patch.object(client, 'transfer'),
              patch.object(browser.os, 'write', side_effect=write), patch.object(client, 'message', side_effect=frames)):
            if expected:
                with self.assertRaisesRegex(browser.BrowserFailure, '^' + phase + '-' + expected + '$'):
                    browser.evaluate(client, 'current', 'fixed-expression', phase=phase)
            else:
                self.assertIs(browser.evaluate(client, 'current', 'fixed-expression', phase=phase), True)
        self.assertEqual(len(writes), 1)
        self.assertEqual(browser.json.loads(writes[0][:-1]), {'id': 1, 'method': 'Runtime.evaluate',
            'params': {'expression': 'fixed-expression', 'returnByValue': True, 'awaitPromise': True}, 'sessionId': 'current'})
        self.assertIsNone(client.eval_phase)

    def test_existing_request_path_classifies_both_evaluations(self):
        for phase in ('worker-eval', 'action-eval'):
            good = {'id': 1, 'sessionId': 'current', 'result': {'result': {'value': True}}}
            cases = [
                ([{'id': 1, 'sessionId': 'current', 'error': {'code': -1, 'message': 'Cannot find context with specified id'}}], 'context'),
                ([{'id': 1, 'sessionId': 'current', 'error': {'code': -1, 'message': 'private'}}], 'command'),
                ([browser.ReplyFailure('timeout')], 'timeout'), ([browser.ReplyFailure('malformed')], 'transport'),
                ([{'id': 1, 'sessionId': 'current', 'result': {'exceptionDetails': {'exception': {'description': 'private'}}}}], 'exception'),
                ([{'id': 1, 'sessionId': 'current', 'result': {'exceptionDetails': {'exception': {'description': 'Error: No current window'}}}}], 'no-window'),
                ([{'id': 1, 'sessionId': 'current', 'result': {'exceptionDetails': {'exception': {'description': 'Error: Extension context invalidated.'}}}}], 'invalid-context'),
                ([{'id': 1, 'sessionId': 'current', 'result': {'exceptionDetails': {'exception': {'description': "TypeError: Cannot read properties of undefined (reading 'query')"}}}}], 'missing-api'),
                ([{'id': 1, 'sessionId': 'other', 'result': {'result': {'value': True}}}], 'transport'),
                ([{'id': 1, 'sessionId': 'current', 'result': {'result': []}}], 'result'),
                ([{'id': 1, 'sessionId': 'current', 'result': {'result': {}}}], 'value'),
                ([{'id': 1, 'sessionId': 'current', 'result': {'result': {'value': 'x' * 65537}}}], 'oversized'),
                ([{'method': 'Target.detachedFromTarget', 'params': {'sessionId': 'current'}}, good], 'detached'),
                ([{'method': 'Target.targetDestroyed', 'params': {'targetId': 'blank'}}, good], 'target-lost'),
                ([{'method': 'Target.targetCreated', 'params': {'targetInfo': {'targetId': 'x', 'url': '', 'type': 'page'}}}, good], 'target-empty'),
                ([{'method': 'Target.targetCreated', 'params': {'targetInfo': {'targetId': 'x', 'url': 'https://example.invalid/', 'type': 'page'}}}, good], 'target-address'),
                ([{'method': 'Target.targetCreated', 'params': {'targetInfo': {'targetId': 'x', 'url': 'about:blank', 'type': 'service_worker'}}}, good], 'target-kind'),
            ]
            for frames, label in cases:
                with self.subTest(phase=phase, label=label): self.run_frames(phase, frames, label)
            self.run_frames(phase, [{'method': 'Target.detachedFromTarget', 'params': {'sessionId': 'old'}}, good])


class PopupIdentityTests(unittest.TestCase):
    blank = {'targetId': 'blank', 'url': 'about:blank', 'type': 'page', 'browserContextId': 'context'}

    def event(self, kind, target):
        return {'method': 'Target.target' + kind, 'params': {'targetInfo': target}}

    def test_worker_context_is_checked_in_the_actual_request_loop(self):
        from unittest.mock import patch
        worker = {'targetId': 'worker', 'url': browser.EXTENSION + 'browser-session.mjs', 'type': 'service_worker'}
        for scenario in ('matching', 'omitted', 'foreign-event', 'malformed-event', 'foreign-inventory',
                         'worker-first-crossed', 'worker-first-matching'):
            gate = browser.Targets('full')
            gate.startup_active = scenario.startswith('worker-first')
            actual = {**worker, 'browserContextId': 'context'}
            events = []
            if scenario == 'omitted':
                actual = worker
            elif scenario == 'foreign-event':
                events = [self.event('Created', {**worker, 'browserContextId': 'foreign'})]
            elif scenario == 'malformed-event':
                events = [self.event('Created', {**worker, 'browserContextId': None})]
            elif scenario == 'foreign-inventory':
                actual = {**worker, 'browserContextId': 'foreign'}
            elif scenario.startswith('worker-first'):
                actual = {**worker, 'browserContextId': 'foreign' if scenario.endswith('crossed') else 'context'}
                events = [self.event('Created', actual), self.event('Created', self.blank)]
            response = {'id': 1, 'result': {'targetInfos': [self.blank, actual]}}
            with patch.object(browser.os, 'set_blocking'):
                client = browser.Pipe(5, 6, 90, gate)
            with (self.subTest(scenario=scenario), patch.object(browser.time, 'monotonic', return_value=0),
                  patch.object(client, 'transfer'), patch.object(browser.os, 'write', side_effect=lambda _, data: len(data)),
                  patch.object(client, 'message', side_effect=[*events, response])):
                if scenario in ('matching', 'omitted', 'worker-first-matching'):
                    if gate.startup_active:
                        self.assertEqual(browser.initial_targets(client, gate, 5), {'blank': 'blank', 'worker': 'worker'})
                    else:
                        toolbar = browser.Toolbar(client, gate, 'full', 'changed', {}, 42)
                        self.assertEqual(toolbar.live_targets(), {'blank': 'blank', 'worker': 'worker'})
                else:
                    with self.assertRaises(browser.BrowserFailure):
                        if gate.startup_active:
                            browser.initial_targets(client, gate, 5)
                        else:
                            toolbar = browser.Toolbar(client, gate, 'full', 'changed', {}, 42)
                            toolbar.live_targets()
            self.assertEqual(client.number, 1)

    def test_crossed_worker_change_refuses_before_following_valid_reply(self):
        from unittest.mock import patch
        gate = browser.Targets('full')
        worker = {'targetId': 'worker', 'url': gate.worker_url, 'type': 'service_worker', 'browserContextId': 'context'}
        gate.verify([self.blank, worker], popup_allowed=False)
        event = self.event('InfoChanged', {**worker, 'browserContextId': 'foreign'})
        valid = {'id': 1, 'sessionId': 'current', 'result': {'result': {'value': True}}}
        with patch.object(browser.os, 'set_blocking'):
            client = browser.Pipe(5, 6, 90, gate)
        with (patch.object(browser.time, 'monotonic', return_value=0), patch.object(client, 'transfer'),
              patch.object(browser.os, 'write', side_effect=lambda _, data: len(data)),
              patch.object(client, 'message', side_effect=[event, valid]) as messages):
            with self.assertRaisesRegex(browser.BrowserFailure, '^action-eval-target-kind$'):
                browser.evaluate(client, 'current', 'fixed', phase='action-eval')
        self.assertTrue(gate.invalid)
        self.assertEqual(messages.call_count, 1)

    def test_worker_may_omit_optional_context_without_erasing_a_proven_one(self):
        gate = browser.Targets('full')
        worker = {'targetId': 'worker', 'url': gate.worker_url, 'type': 'service_worker',
                  'browserContextId': 'context'}
        gate.verify([self.blank, worker], popup_allowed=False)
        without = {key: value for key, value in worker.items() if key != 'browserContextId'}
        gate.event('Target.targetInfoChanged', {'targetInfo': without})
        self.assertFalse(gate.invalid)
        gate.event('Target.targetInfoChanged', {'targetInfo': {**worker, 'browserContextId': 'foreign'}})
        self.assertTrue(gate.invalid)

    def exercise(self, scenario, later=False, expected=None):
        from unittest.mock import patch
        gate = browser.Targets('full')
        worker = {'targetId': 'worker', 'url': gate.worker_url, 'type': 'service_worker'}
        popup = {'targetId': 'popup', 'url': gate.popup_url, 'type': 'other', 'browserContextId': 'context'}
        pending = {**popup, 'url': ''}
        previous = {**popup, 'targetId': 'previous'}
        start = [self.blank, worker]
        cases = {
            'direct': ([self.event('Created', popup)], popup),
            'pending': ([self.event('Created', pending), self.event('InfoChanged', popup)], popup),
            'inventory-only': ([], popup),
            'inventory-resolve': ([self.event('Created', pending)], {**popup, 'type': 'page'}),
            'inventory-kind-mismatch': ([self.event('Created', pending)], popup),
            'no-created': ([self.event('InfoChanged', pending)], popup),
            'empty-known': ([self.event('InfoChanged', {**self.blank, 'url': ''})], popup),
            'changed-owner': ([self.event('InfoChanged', {**worker, 'targetId': 'replaced'})], popup),
            'known-empty-change': ([self.event('Created', popup), self.event('InfoChanged', pending)], popup),
            'missing-context': ([self.event('Created', {k: v for k, v in pending.items()
                                                       if k != 'browserContextId'})], popup),
            'different-context': ([self.event('Created', {**pending, 'browserContextId': 'foreign'})], popup),
            'changed-context': ([self.event('Created', pending), self.event('InfoChanged',
                                {**popup, 'browserContextId': 'foreign'})], popup),
            'changed-identity': ([self.event('Created', pending), self.event('InfoChanged',
                                 {**popup, 'targetId': 'other'})], popup),
            'worker-owner': ([self.event('Created', {**pending, 'targetId': 'worker'})], popup),
            'missing-url': ([self.event('Created', {k: v for k, v in pending.items() if k != 'url'})], popup),
            'wrong-role': ([self.event('Created', {**pending, 'type': 'iframe'})], popup),
            'wrong-address': ([self.event('Created', pending),
                               self.event('InfoChanged', {**popup, 'url': 'chrome://settings/'})], popup),
            'opener': ([self.event('Created', {**pending, 'openerId': 'blank'})], popup),
            'parent': ([self.event('Created', {**pending, 'parentFrameId': 'frame'})], popup),
            'subtype': ([self.event('Created', {**pending, 'subtype': 'prerender'})], popup),
            'malformed': ([self.event('Created', {**pending, 'targetId': 'bad/id'})], popup),
            'second-created': ([self.event('Created', pending),
                                self.event('Created', {**popup, 'targetId': 'second'})], popup),
            'duplicate': ([self.event('Created', pending), self.event('Created', popup)], popup),
            'changed-kind': ([self.event('Created', pending),
                              self.event('InfoChanged', {**popup, 'type': 'page'})], {**popup, 'type': 'page'}),
            'kind-empty': ([self.event('Created', pending), self.event('InfoChanged',
                           {**pending, 'type': 'page'})], popup),
            'kind-reverse': ([self.event('Created', {**pending, 'type': 'page'}),
                              self.event('InfoChanged', popup)], popup),
            'kind-late': ([self.event('Created', popup), self.event('InfoChanged',
                          {**popup, 'type': 'page'})], popup),
            'kind-crossed': ([self.event('Created', pending), self.event('InfoChanged',
                             {**popup, 'type': 'page', 'browserContextId': 'foreign'})], popup),
            'kind-replaced': ([self.event('Created', pending), self.event('InfoChanged',
                              {**popup, 'type': 'page', 'targetId': 'other'})], popup),
            'kind-parent': ([self.event('Created', pending), self.event('InfoChanged',
                           {**popup, 'type': 'page', 'openerId': 'blank'})], popup),
            'kind-unsupported': ([self.event('Created', pending), self.event('InfoChanged',
                                {**popup, 'type': 'iframe'})], popup),
            'kind-twice': ([self.event('Created', pending), self.event('InfoChanged',
                           {**popup, 'type': 'page'}), self.event('InfoChanged', popup)], popup),
            'lost': ([self.event('Created', pending),
                      {'method': 'Target.targetDestroyed', 'params': {'targetId': 'popup'}}], popup),
            'reuse': ([self.event('Created', previous)], previous),
            'unresolved': ([self.event('Created', pending)], pending),
            'late-resolution': ([self.event('Created', pending)], popup),
            'crossed-inventory': ([self.event('Created', popup)], {**popup, 'targetId': 'second'}),
        }
        events, offered = cases[scenario]
        methods = []

        def replies():
            yield {'id': 1, 'result': {'targetInfos': start}}
            yield {'id': 2, 'result': {'targetInfos': start}}
            yield {'id': 3, 'result': {'sessionId': 'worker-session'}}
            yield from events
            yield {'id': 4, 'sessionId': 'worker-session', 'result': {'result': {'value': True}}}
            yield {'id': 5, 'result': {}}
            if scenario in ('inventory-resolve', 'inventory-kind-mismatch'):
                yield self.event('InfoChanged', {**popup, 'type': 'page'})
            yield {'id': 6, 'result': {'targetInfos': [*start, offered]}}
            yield {'id': 7, 'result': {'sessionId': 'popup-session'}}

        with patch.object(browser.os, 'set_blocking'):
            client = browser.Pipe(5, 6, 90, gate)
        toolbar = browser.Toolbar(client, gate, 'full', 'changed', {}, 42)
        toolbar.first_diagnostic = not later
        toolbar.popup_id = 'previous' if later else None
        if later:
            gate.used_targets.add('previous')

        def write(_, packet):
            methods.append(browser.json.loads(packet[:-1])['method'])
            return len(packet)

        positive = scenario in ('direct', 'pending', 'changed-kind', 'inventory-resolve')
        with (patch.object(browser.time, 'monotonic', return_value=0),
              patch.object(client, 'transfer'), patch.object(browser.os, 'write', side_effect=write),
              patch.object(client, 'message', side_effect=replies()),
              patch.object(browser, 'wait_for', side_effect=lambda predicate, *_: predicate()),
              patch.object(toolbar, 'frame', return_value='frame') as frame):
            if positive:
                toolbar.open()
                self.assertEqual(toolbar.popup_id, 'popup')
                frame.assert_called_once_with()
            else:
                with self.assertRaises(browser.BrowserFailure) as failure:
                    toolbar.open()
                if expected is not None:
                    self.assertEqual(str(failure.exception), expected)
                    self.assertIn(expected, browser.FAILURE_STAGES)
                frame.assert_not_called()
        self.assertIsNone(gate.opening)
        self.assertEqual(methods.count('Runtime.evaluate'), 1)
        self.assertEqual(methods.count('Target.attachToTarget'), 2 if positive else 1)
        if positive:
            self.assertEqual(methods, ['Target.getTargets', 'Target.getTargets', 'Target.attachToTarget',
                                       'Runtime.evaluate', 'Target.detachFromTarget', 'Target.getTargets',
                                       'Target.attachToTarget'])

    def test_both_opens_require_creation_and_confirmed_live_membership(self):
        for later in (False, True):
            for scenario in ('direct', 'pending', 'inventory-resolve', 'inventory-kind-mismatch',
                             'inventory-only', 'no-created', 'empty-known',
                             'missing-context', 'different-context', 'missing-url', 'wrong-role', 'wrong-address',
                             'opener', 'parent', 'subtype', 'malformed', 'second-created', 'duplicate',
                             'changed-kind', 'kind-empty', 'kind-reverse', 'kind-late', 'kind-crossed',
                             'kind-replaced', 'kind-parent', 'kind-unsupported', 'kind-twice',
                             'lost', 'unresolved', 'late-resolution', 'crossed-inventory',
                             'known-empty-change'):
                with self.subTest(later=later, scenario=scenario):
                    self.exercise(scenario, later)
        self.exercise('reuse', later=True)

    def test_first_action_event_classification_uses_the_real_pipe(self):
        cases = {
            'no-created': 'action-event-changed-order',
            'empty-known': 'action-event-changed-order',
            'changed-owner': 'action-event-changed-owner',
            'missing-context': 'action-event-created-context',
            'different-context': 'action-event-created-context',
            'changed-context': 'action-event-changed-context',
            'changed-identity': 'action-event-changed-identity',
            'worker-owner': 'action-event-created-owner',
            'missing-url': 'action-event-created-address',
            'wrong-role': 'action-event-created-shape',
            'wrong-address': 'action-event-changed-address',
            'opener': 'action-event-created-parent',
            'parent': 'action-event-created-parent',
            'malformed': 'action-event-created-identity',
            'second-created': 'action-event-created-order',
            'duplicate': 'action-event-created-order',
            'kind-empty': 'action-event-changed-kind-before-address',
            'kind-reverse': 'action-event-changed-kind-direction',
            'kind-late': 'action-event-changed-kind-after-address',
            'kind-crossed': 'action-event-changed-context',
            'kind-replaced': 'action-event-changed-identity',
            'kind-parent': 'action-event-changed-parent',
            'kind-unsupported': 'action-event-changed-unsupported-type',
            'kind-twice': 'action-event-changed-kind-direction',
            'known-empty-change': 'action-event-changed-address',
            'lost': 'action-event-destroyed-lifetime',
        }
        for scenario, expected in cases.items():
            with self.subTest(scenario=scenario):
                self.exercise(scenario, expected=expected)

    def test_valid_and_pending_events_do_not_record_a_diagnostic(self):
        gate = browser.Targets('full')
        gate.blank = 'blank'
        gate.blank_context = 'context'
        gate.worker_seen = 'worker'
        gate.arm_open('worker', 'context')
        gate.action_diagnostic = True
        popup = {'targetId': 'popup', 'url': '', 'type': 'page', 'browserContextId': 'context'}
        gate.event('Target.targetCreated', {'targetInfo': popup})
        self.assertIsNone(gate.action_failure)
        gate.event('Target.targetInfoChanged', {'targetInfo': {**popup, 'url': gate.popup_url}})
        self.assertIsNone(gate.action_failure)
        self.assertFalse(gate.invalid)

    def test_missing_original_context_stops_before_worker_acquisition(self):
        from unittest.mock import Mock
        gate = browser.Targets('full')
        client = Mock()
        unknown = {k: v for k, v in self.blank.items() if k != 'browserContextId'}
        client.request.return_value = {'targetInfos': [unknown]}
        toolbar = browser.Toolbar(client, gate, 'full', 'changed', {}, 42)
        with self.assertRaisesRegex(browser.BrowserFailure, '^first-action-inventory$'):
            toolbar.open()
        client.request.assert_called_once_with('Target.getTargets')
        self.assertIsNone(gate.opening)

    def test_closed_event_labels_reject_forged_created_transition(self):
        for reason in ('unsupported-type', 'kind-direction', 'kind-before-address', 'kind-after-address'):
            forged = 'action-event-created-' + reason
            self.assertNotIn(forged, browser.ACTION_EVENT_REASONS)
            self.assertNotIn(forged, browser.FAILURE_STAGES)
            with self.subTest(reason=reason), self.assertRaisesRegex(browser.BrowserFailure, '^first-action-call$'):
                with browser.boundary('first-action-call'):
                    raise browser.BrowserFailure(forged)
            self.assertIn('action-event-changed-' + reason, browser.FAILURE_STAGES)

    def test_confirmed_original_cannot_change_kind_after_action_closes(self):
        gate = browser.Targets('full')
        worker = {'targetId': 'worker', 'url': gate.worker_url, 'type': 'service_worker'}
        popup = {'targetId': 'popup', 'url': gate.popup_url, 'type': 'other', 'browserContextId': 'context'}
        gate.verify([self.blank, worker], popup_allowed=False)
        gate.arm_open('worker', 'context')
        gate.event('Target.targetCreated', {'targetInfo': popup})
        gate.retire_open('popup')
        gate.event('Target.targetInfoChanged', {'targetInfo': {**popup, 'type': 'page'}})
        self.assertTrue(gate.invalid)
        self.assertFalse(gate.confirmed_popup('popup'))

    def test_pending_inventory_is_not_confirmation_and_late_resolution_is_rejected(self):
        gate = browser.Targets('full')
        worker = {'targetId': 'worker', 'url': gate.worker_url, 'type': 'service_worker'}
        pending = {'targetId': 'popup', 'url': '', 'type': 'other', 'browserContextId': 'context'}
        gate.verify([self.blank, worker], popup_allowed=False)
        gate.arm_open('worker', 'context')
        gate.event('Target.targetCreated', {'targetInfo': pending})
        self.assertNotIn('popup', gate.verify([self.blank, worker, pending], popup_allowed=True))
        gate.retire_open()
        gate.event('Target.targetInfoChanged', {'targetInfo': {**pending, 'url': gate.popup_url}})
        self.assertTrue(gate.invalid)
        self.assertFalse(gate.confirmed_popup('popup'))



class StartupSandboxTests(unittest.TestCase):
    blank = {'targetId': 'blank', 'url': 'about:blank', 'type': 'page'}
    worker = {'targetId': 'worker', 'url': browser.EXTENSION + 'browser-session.mjs',
              'type': 'service_worker'}

    def test_service_arguments_require_one_exact_utility_and_subtype(self):
        good = b'chrome\0--type=utility\0--utility-sub-type=example.mojom.Reader\0'
        browser.service_arguments(good, 'example.mojom.Reader')
        for bad in (good[:-1], good + b'--type=renderer\0', good + b'--type utility\0',
                    good + b'--utility-sub-type=example.mojom.Other\0',
                    good + b'-type=renderer\0', good + b'---TYPE=renderer\0',
                    good + b'-utility-sub-type=example.mojom.Other\0',
                    good.replace(b'chrome\0', b'chrome\0--\0'), good.removeprefix(b'chrome\0'),
                    good.replace(b'--type=utility', b'--type=renderer'),
                    good.replace(b'example.mojom.Reader', b'example.mojom.Other'), good + b'\0'):
            with self.subTest(bad=bad), self.assertRaises(browser.BrowserFailure):
                browser.service_arguments(bad, 'example.mojom.Reader')

    def test_bounded_cmdline_requires_complete_terminal_nul(self):
        from unittest.mock import patch
        for parts, good in (([b'chrome\0--type=utility\0', b''], True),
                            ([b'chrome\0--type=utility', b''], False),
                            ([b'x' * 16385], False), ([b''], False)):
            with (self.subTest(good=good), patch.object(browser.time, 'monotonic', return_value=0),
                  patch.object(browser.os, 'open', return_value=8), patch.object(browser.os, 'close') as close,
                  patch.object(browser.os, 'read', side_effect=parts)):
                if good:
                    self.assertTrue(browser.read_cmdline(7, 5).endswith(b'\0'))
                else:
                    with self.assertRaises(browser.BrowserFailure):
                        browser.read_cmdline(7, 5)
                close.assert_called_once_with(8)

    def test_named_service_must_be_proved_and_never_counts_as_renderer(self):
        from unittest.mock import Mock, patch
        client = Mock()
        client.request.return_value = {'processInfo': [{'id': 30, 'type': 'example.mojom.Reader', 'cpuTime': 0}]}
        with patch.object(browser.time, 'monotonic', return_value=0), patch.object(browser, 'proc_service') as proof:
            self.assertEqual(browser.process_inventory(client, 5), ())
            proof.assert_called_once_with(30, browser.os.geteuid(), 'example.mojom.Reader', 5)
        with patch.object(browser.time, 'monotonic', return_value=0), \
             patch.object(browser, 'proc_service', side_effect=browser.BrowserFailure('startup-service-proof')):
            with self.assertRaisesRegex(browser.BrowserFailure, '^startup-service-proof$'):
                browser.process_inventory(client, 5)

    def test_service_proof_rechecks_process_executable_birth_and_arguments(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        directory = SimpleNamespace(st_dev=1, st_ino=4)
        changed = SimpleNamespace(st_dev=1, st_ino=5)
        executable = SimpleNamespace(st_dev=2, st_ino=7, st_mode=0o100755)
        other = SimpleNamespace(st_dev=2, st_ino=8, st_mode=0o100755)
        args = b'chrome\0--type=utility\0--utility-sub-type=example.mojom.Reader\0'
        for current, binaries, starts, reads, good in (
            (directory, [executable] * 4, [(100, False), (100, False)], [args, args], True),
            (changed, [executable] * 4, [(100, False), (100, False)], [args, args], False),
            (directory, [executable, executable, other, executable], [(100, False), (100, False)], [args, args], False),
            (directory, [executable] * 4, [(100, False), (101, False)], [args, args], False),
            (directory, [executable] * 4, [(100, False), (100, False)], [args, args + b'x'], False),
        ):
            with (self.subTest(good=good), patch.object(browser.time, 'monotonic', return_value=0),
                  patch.object(browser.os, 'open', return_value=7), patch.object(browser.os, 'close'),
                  patch.object(browser.os, 'fstat', return_value=directory), patch.object(browser.os, 'stat', side_effect=binaries),
                  patch.object(browser, 'current_proc', return_value=current),
                  patch.object(browser, 'read_proc', return_value=b'mock'),
                  patch.object(browser, 'proc_start', side_effect=starts),
                  patch.object(browser, 'proc_sandbox', return_value=True),
                  patch.object(browser, 'read_cmdline', side_effect=reads)):
                if good:
                    browser.proc_service(20, 61002, 'example.mojom.Reader', 5)
                else:
                    with self.assertRaisesRegex(browser.BrowserFailure, '^startup-service-proof$'):
                        browser.proc_service(20, 61002, 'example.mojom.Reader', 5)

    def invoke_with(self, targets, processes, status, *, stop=None):
        from unittest.mock import Mock, patch
        time = [0]
        inventory = iter(targets)
        snapshots = iter(processes)
        visits = []
        gate = browser.Targets('full')
        client = Mock(deadline=90)
        toolbar = Mock(client=client, targets=gate, pid=42)
        toolbar.guard_no_grant.side_effect = browser.BrowserFailure('exact-worker')

        def request(method, *args, **kwargs):
            if method == 'Browser.getVersion':
                return {'product': 'Chrome/159.0.8154.112'}
            if method == 'Target.setDiscoverTargets':
                return {}
            self.assertEqual(kwargs, {'timeout': 5, 'absolute': 5})
            visits.append(method)
            if method == 'Target.getTargets':
                offered = next(inventory)
                if callable(offered):
                    offered = offered(gate)
                return {'targetInfos': offered}
            self.assertEqual(method, 'SystemInfo.getProcessInfo')
            return {'processInfo': next(snapshots)}

        client.request.side_effect = request
        expected = stop or 'exact-worker'
        with (patch.object(browser, 'process_alive'),
              patch.object(browser, 'proc_renderer', side_effect=status) as proof,
              patch.object(browser.time, 'monotonic', side_effect=lambda: time[0]),
              patch.object(browser.time, 'sleep', side_effect=lambda delay: time.__setitem__(0, time[0] + delay)),
              self.assertRaisesRegex(browser.BrowserFailure, '^' + expected + '$')):
            browser.journey(toolbar, Mock(), Mock())
        toolbar.open.assert_not_called()
        if stop:
            toolbar.guard_no_grant.assert_not_called()
        else:
            toolbar.guard_no_grant.assert_called_once_with()
            self.assertFalse(gate.startup_active)
        return visits, proof.call_args_list

    @staticmethod
    def renderer(pid):
        return {'id': pid, 'type': 'renderer', 'cpuTime': 0}

    def test_waits_for_blank_then_two_identical_complete_samples_before_any_worker_access(self):
        blank, worker = self.blank, self.worker
        renderer = self.renderer(20)
        visits, proof = self.invoke_with([[], [worker], [blank, worker], [blank, worker], [blank, worker]],
                                         [[renderer], [renderer]], [((20, 200), True)] * 2)
        self.assertEqual(visits, ['Target.getTargets'] * 3 + ['SystemInfo.getProcessInfo',
            'Target.getTargets', 'SystemInfo.getProcessInfo', 'Target.getTargets'])
        self.assertEqual(len(proof), 2)

    def test_vanished_reused_and_late_renderer_all_restart_complete_sample_count(self):
        blank = [self.blank]
        initial, peer = self.renderer(20), self.renderer(21)
        visits, proof = self.invoke_with([blank] * 7,
            [[initial], [initial], [initial, peer], [initial, peer], [initial, peer]],
            [((20, 200), True), None, ((20, 201), True), ((21, 300), False),
             ((20, 201), True), ((21, 300), True), ((20, 201), True), ((21, 300), True)])
        self.assertEqual(visits.count('SystemInfo.getProcessInfo'), 5)
        self.assertEqual(len(proof), 8)

    def test_previously_protected_renderer_losing_bits_refuses_immediately(self):
        pids = [self.renderer(20), self.renderer(21)]
        visits, proof = self.invoke_with([[self.blank]] * 2, [pids, pids],
            [((20, 200), True), ((21, 300), True), ((20, 200), False)], stop='startup-sandbox-flags')
        self.assertEqual(visits.count('SystemInfo.getProcessInfo'), 2)
        self.assertEqual(len(proof), 3)

    def test_events_permanently_reject_missing_lost_crossed_or_early_target(self):
        good = [self.worker, self.blank]
        for offered, reason in (([{**self.blank, 'url': None}], 'startup-target-url'),
                        ([self.blank, self.blank], 'startup-target-identity'),
                        ([{**self.blank, 'url': browser.SITE}], 'startup-target-web'),
                        ([self.blank, {**self.worker, 'targetId': 'blank'}], 'startup-target-identity'),
                        ([{**self.worker, 'url': browser.EXTENSION + 'browser-session.html', 'type': 'other'}], 'startup-target-same-extension')):
            with self.subTest(offered=offered):
                self.invoke_with([offered], [], [], stop=reason)

        def destroyed(gate):
            gate.event('Target.targetDestroyed', {'targetId': 'blank'})
            return good

        def crossed(gate):
            gate.event('Target.targetInfoChanged', {'targetInfo': {**self.worker, 'targetId': 'blank'}})
            return good

        for event_target in (destroyed, crossed, [self.worker]):
            with self.subTest(event_target=event_target):
                self.invoke_with([good, event_target], [[self.renderer(20)]], [((20, 200), True)],
                                 stop='startup-target-identity')

    def test_invalid_target_interrupts_a_process_reply_before_a_later_valid_frame(self):
        from unittest.mock import patch
        gate = browser.Targets('full')
        gate.startup_active = True
        event = {'method': 'Target.targetCreated', 'params': {'targetInfo': {**self.blank, 'url': ''}}}
        valid = {'id': 1, 'result': {'processInfo': [self.renderer(20)]}}
        with patch.object(browser.os, 'set_blocking'):
            client = browser.Pipe(5, 6, 90, gate)
        with (patch.object(browser.time, 'monotonic', return_value=0),
              patch.object(client, 'transfer'), patch.object(browser.os, 'write', side_effect=lambda _, data: len(data)),
              patch.object(client, 'message', side_effect=[event, valid]) as messages,
              patch.object(browser, 'proc_service') as proof):
            with self.assertRaisesRegex(browser.BrowserFailure, '^startup-target-url$'):
                browser.process_inventory(client, 5)
            self.assertEqual(messages.call_count, 1)
            proof.assert_not_called()
            self.assertTrue(gate.invalid)

    def test_target_categories_are_closed_and_never_admit_the_unexpected_target(self):
        cases = (
            ('about:blank', 'service_worker', 'startup-target-blank-role'),
            (self.worker['url'], 'page', 'startup-target-worker-role'),
            (browser.EXTENSION + 'another.html', 'page', 'startup-target-same-extension'),
            ('chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/worker.js', 'service_worker', 'startup-target-other-extension'),
            ('chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai/index.js', 'service_worker', 'startup-target-browser-component'),
            ('chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai/index.html', 'page', 'startup-target-other-extension'),
            ('chrome://settings/', 'page', 'startup-target-browser-internal'),
            ('https://careers.example.invalid/', 'page', 'startup-target-web'),
            ('file:///private', 'page', 'startup-target-unknown'),
            ('', 'page', 'startup-target-url'),
        )
        cases += tuple(('chrome-extension://' + key + '/worker.js', 'service_worker', label)
                       for key, label in browser.COMPONENT_REFUSALS.items())
        cases += ((browser.EXTENSION[:-1] + '.invalid/worker.js', 'service_worker', 'startup-target-unknown'),
                  (browser.EXTENSION[:-1] + '@example.invalid/a', 'service_worker', 'startup-target-unknown'))
        gate = browser.Targets('full')
        gate.startup_active = True
        with self.assertRaisesRegex(browser.BrowserFailure, '^startup-target-reply$'):
            gate.startup_inventory([self.blank, self.worker, self.blank])
        for url, role, reason in cases:
            with self.subTest(reason=reason):
                gate = browser.Targets('full')
                gate.startup_active = True
                unexpected = {'targetId': 'other', 'url': url, 'type': role}
                with self.assertRaisesRegex(browser.BrowserFailure, '^' + reason + '$'):
                    gate.startup_inventory([self.blank, unexpected])
                self.assertIn(reason, browser.FAILURE_STAGES)
                gate.event('Target.targetCreated', {'targetInfo': unexpected})
                gate.event('Target.targetCreated', {'targetInfo': self.blank})
                self.assertEqual(gate.startup_failure, reason)
                with self.assertRaisesRegex(browser.BrowserFailure, '^' + reason + '$'):
                    gate.startup_inventory([self.blank, self.worker])

    def test_service_identity_cannot_supply_a_renderer_or_hide_a_duplicate(self):
        from unittest.mock import patch
        from itertools import repeat
        services = [{'id': pid, 'type': name, 'cpuTime': 0.1}
                    for pid, name in enumerate(sorted(browser.SERVICE_TYPES), start=22)]
        self.invoke_with(repeat([self.blank]), repeat(services), [], stop='startup-no-renderers')
        with_renderer = [*services, self.renderer(20)]
        _, proof = self.invoke_with([[self.blank]] * 3, [with_renderer] * 2, [((20, 200), True)] * 2)
        self.assertEqual([call.args[0] for call in proof], [20, 20])
        for extra, reason in ((self.renderer(22), 'startup-process-id'),
                              ({**self.renderer(21), 'type': 'renderer.mojom.Service'}, 'startup-service-proof')):
            with patch.object(browser, 'proc_service', side_effect=browser.BrowserFailure('startup-service-proof')) as proof:
                self.invoke_with([[self.blank]], [[*with_renderer, extra]], [], stop=reason)
                self.assertEqual(proof.call_count, int(reason == 'startup-service-proof'))

    def test_malformed_process_report_is_not_pending(self):
        good = self.renderer(20)
        for processes, reason in (([good, good], 'startup-process-id'), ([{**good, 'id': True}], 'startup-process-id'),
                          ([{**good, 'id': 0}], 'startup-process-id'),
                          ([{**good, 'type': 'conflicting type'}], 'startup-process-kind'),
                          ([{**good, 'cpuTime': float('nan')}], 'startup-process-cpu'), ([None], 'startup-process-fields')):
            with self.subTest(processes=processes):
                self.invoke_with([[self.blank]], [processes], [], stop=reason)

    def test_missing_blank_and_absent_renderers_do_not_pass_at_deadline(self):
        from itertools import repeat
        self.invoke_with(repeat([]), [], [], stop='startup-blank-missing')
        self.invoke_with(repeat([self.blank]), repeat([]), [], stop='startup-no-renderers')
        self.invoke_with(repeat([self.blank]), repeat([self.renderer(20)]), repeat(((20, 200), False)),
                         stop='startup-sandbox-flags')
        self.invoke_with(repeat([self.blank]), repeat([self.renderer(20)]), repeat(None),
                         stop='startup-renderers-changing')

    def test_exact_status_fields_and_process_birth(self):
        pid, uid = 20, 61002
        status = b'Pid:\t20\nTgid:\t20\nUid:\t61002 61002 61002 61002\nSeccomp:\t2\nNoNewPrivs:\t1\n'
        kernel = b'20 (synthetic ) name) S ' + b'0 ' * 18 + b'1234 0 0\n'
        self.assertEqual(browser.proc_start(kernel, pid), (1234, False))
        self.assertTrue(browser.proc_sandbox(status, pid, uid))
        self.assertFalse(browser.proc_sandbox(status.replace(b'Seccomp:\t2', b'Seccomp:\t1'), pid, uid))
        self.assertFalse(browser.proc_sandbox(status.replace(b'NoNewPrivs:\t1', b'NoNewPrivs:\t0'), pid, uid))
        for bad in (status + b' Seccomp:\t2\n', status + b'Seccomp:\t2\n',
                    status.replace(b'Seccomp:\t2\n', b''), status.replace(b'Tgid:\t20', b'Tgid:\t21'),
                    status.replace(b'61002 ', b'61003 ', 1), status.replace(b'NoNewPrivs:\t1', b'NoNewPrivs:\t2')):
            with self.subTest(bad=bad), self.assertRaises(browser.BrowserFailure):
                browser.proc_sandbox(bad, pid, uid)
        with self.assertRaises(browser.BrowserFailure):
            browser.proc_start(kernel, 21)

    def test_status_uses_one_held_proc_identity_for_both_birth_checks(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        old = SimpleNamespace(st_ino=4, st_dev=1)
        other = SimpleNamespace(st_ino=5, st_dev=1)
        for current, starts, expected in ((old, [(100, False), (100, False)], ((20, 100), True)),
                                          (other, [(100, False), (100, False)], None),
                                          (old, [(100, False), (101, False)], 'startup-renderer-status')):
            with (self.subTest(expected=expected), patch.object(browser.time, 'monotonic', return_value=0),
                  patch.object(browser.os, 'open', return_value=7), patch.object(browser.os, 'close') as close,
                  patch.object(browser.os, 'fstat', return_value=old),
                  patch.object(browser, 'current_proc', return_value=current),
                  patch.object(browser, 'read_proc', return_value=b'only mock reads') as read,
                  patch.object(browser, 'proc_start', side_effect=starts), patch.object(browser, 'proc_sandbox', return_value=True)):
                if type(expected) is str:
                    with self.assertRaisesRegex(browser.BrowserFailure, '^' + expected + '$'):
                        browser.proc_renderer(20, 61002, 5)
                else:
                    self.assertEqual(browser.proc_renderer(20, 61002, 5), expected)
                self.assertEqual([call.args[:2] for call in read.call_args_list],
                                 [(7, 'stat'), (7, 'status'), (7, 'stat')])
                self.assertEqual({call.args[3] for call in read.call_args_list}, {5})
                close.assert_called_once_with(7)

    def test_positive_late_reply_is_refused_under_the_same_absolute_window(self):
        from unittest.mock import Mock, patch
        client = Mock()
        with patch.object(browser.time, 'monotonic', side_effect=[4.9, 5]), \
                self.assertRaisesRegex(browser.BrowserFailure, '^startup-deadline$'):
            browser.startup_request(client, 'Target.getTargets', 5)
        client.request.assert_called_once_with('Target.getTargets', timeout=5, absolute=5)
