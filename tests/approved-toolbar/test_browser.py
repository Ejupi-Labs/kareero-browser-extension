"""Offline controls for the toolbar harness, with no browser or desktop."""
import base64
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

import browser


class BrowserTests(unittest.TestCase):
    def test_exact_reopened_worker_read_and_distinct_grant_refusals(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, patch

        owners = {'blank':'blank','worker':'worker','popup':'new'}
        valid = [False, [[4,7]], []]
        for value, reason in (
                (valid, None), ('tab-shape','reopen-tab-shape'),
                ([False,[],[]],'reopen-tab-shape'), ([False,[[4,7],[6,7]],[]],'reopen-tab-shape'),
                ([False,[[True,7]],[]],'reopen-tab-shape'), ([False,[[4,-1]],[]],'reopen-tab-shape'),
                ([False,[[4,8]],[]],'reopen-tab-identity'), ([True,[[5,7]],[]],'reopen-tab-identity'),
                (False,'reopen-permission-shape'), ([None,[[4,7]],None],'reopen-permission-shape'),
                ([0,[[4,7]],[]],'reopen-permission-shape'), ([1,[[4,7]],[]],'reopen-permission-shape'),
                ([False,[[4,7]],[None]],'reopen-permission-shape'),
                ([False,[[4,7]],{}],'reopen-permission-shape'),
                ([True,[[4,7]],[]],'reopen-web-request'),
                ([True,[[4,7]],['present']],'reopen-web-request'),
                ([False,[[4,7]],['present']],'reopen-origin'),
                ('permissions-get-all','worker-eval-permissions-get-all')):
            t = browser.Toolbar(Mock(),None,'full','changed',{},1)
            t.tab, t.popup_id, t.first_diagnostic = (4,7), 'new', False
            with self.subTest(reason=reason), patch.object(t,'live_targets',return_value=owners) as targets, \
                    patch.object(t,'worker',return_value=nullcontext('session')) as worker, \
                    patch.object(browser,'evaluate',return_value=value) as read:
                if reason:
                    with self.assertRaisesRegex(browser.BrowserFailure, '^'+reason+'$'):
                        t.guard_no_grant(reopened=owners)
                    targets.assert_not_called()
                else:
                    t.guard_no_grant(reopened=owners)
                    targets.assert_called_once_with()
                worker.assert_called_once_with(expected='worker')
                read.assert_called_once()
                expression = read.call_args.args[2]
                for operation in ('chrome.tabs.query(', 'chrome.permissions.contains(', 'chrome.permissions.getAll('):
                    self.assertEqual(expression.count(operation),1)
                self.assertIn("grant || permissions.permissions.includes('webRequest')",expression)
                self.assertNotIn('permissions.request',expression)
                self.assertEqual(t.tab,(4,7))

    def test_worker_must_keep_the_existing_tab_and_inventory_on_reopening(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, patch

        owners = {'blank':'blank','worker':'worker','popup':'new'}
        t = browser.Toolbar(Mock(),None,'full','original',{},1)
        t.popup_id, t.first_diagnostic = 'new',False
        with patch.object(t,'live_targets',return_value=dict(owners,worker='replacement')), \
                patch.object(t,'worker',return_value=nullcontext('session')), \
                patch.object(browser,'evaluate',return_value=[False,[[4,7]],[]]) as read:
            with self.assertRaisesRegex(browser.BrowserFailure,'^reopen-inventory-before$'):
                t.guard_no_grant(reopened=dict(owners,popup='old'))
            read.assert_not_called()
            with self.assertRaisesRegex(browser.BrowserFailure,'^reopen-tab-identity$'):
                t.guard_no_grant(reopened=owners)
            t.tab = (4,7)
            with self.assertRaisesRegex(browser.BrowserFailure,'^reopen-inventory-after$'):
                t.guard_no_grant(reopened=owners)
        for reason in browser.REOPEN_FAILURES:
            self.assertEqual(browser.FAILURE_STAGES.count(reason),1)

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
                        [worker, {**blank, 'url': 'https://careers.example.invalid'}, popup],
                        [worker, blank, {**popup, 'url': browser.EXTENSION + 'approved-reader.html'}],
                        [worker, blank, popup, {**popup, 'targetId': 'extra'}]):
            with self.subTest(altered=altered), self.assertRaises(browser.BrowserFailure):
                gate.verify(altered, popup_allowed=True)
        with self.assertRaises(browser.BrowserFailure):
            gate.verify([worker, blank, popup], popup_allowed=False)
        gate.event('Target.targetInfoChanged', {'targetInfo': {**blank, 'url': 'https://careers.example.invalid'}})
        with self.assertRaises(browser.BrowserFailure):
            gate.verify([worker, blank], popup_allowed=False)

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
