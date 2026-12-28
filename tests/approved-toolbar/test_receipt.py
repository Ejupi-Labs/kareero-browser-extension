"""Finite synthetic controls. Do not start a browser, a display or a host."""
import base64
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import browser
import entry_only
import observations
import packages
import receipt_frames as frames
import receipt_page as page
import receipt_toolbar as native
import receipt_visit as visit
import review
import subjects
import session


def observation(label, revision='changed'):
    nodes, controls, status = frames.expected(revision, label)
    offer = label in ('decision', 'cancel')
    details = [not offer, frames.ORIGIN if offer else '', 'ltr', 'receipt-origin receipt-scope', 1, 1, True, True]
    measured = [[name, True, True, 1, [True]] for _, name, text, shown in nodes if shown and text]
    proof = dict(popup=True, selected=False, atomic='true', scale=1, horizontal=False, vertical=False,
                 ring=True, measured=measured, details=details if revision == 'changed' else None)
    return dict(ready=True, clean=True, document=observations.EXTENSION + 'browser-session.html',
                icon=[[observations.EXTENSION + 'icons/kareero-32.png', 32, 32]], nodes=nodes,
                controls=controls, focus=frames.FOCUS[label], live=['status', 'polite'], status=status,
                epoch=222, size=[320, 500], proof=proof, ring=True)


def paused():
    return dict(requestId='interception-job-1.0', resourceType='Document', frameId='frame',
                request=dict(method='GET', url=page.ADDRESS))


class ReceiptComparison(unittest.TestCase):
    def test_only_the_selected_full_subject_can_have_the_attachment_module(self):
        leaf = 'browser-session-attachment.mjs'
        self.assertEqual(packages.runtime_members('full', True), packages.FULL | {leaf})
        self.assertNotIn(leaf, packages.runtime_members('full', False))
        self.assertNotIn(leaf, packages.runtime_members('reader', False))
        with self.assertRaises(ValueError):
            packages.runtime_members('reader', True)
        self.assertEqual(list(subjects.RECEIPT_HEADS.values()), [
            '8820c821cd01cfad3d84a678dcf8a5521927833d', '87238bf8303f692b851c71dbeb8618397d12b0a8'])
        self.assertFalse(subjects.allowed('src/browser-session-attachment.mjs'))

    def test_changed_source_members_or_key_stop_before_use(self):
        proof = dict.fromkeys(('archive', 'manifest', 'membership'), 'a' * 64)
        for substituted in ('manifest.json', 'browser-session.html', 'browser-session-attachment.mjs'):
            def prepare(source, destination, kind, *, attachment):
                self.assertEqual((kind, attachment), ('full', True))
                destination.mkdir()
                (destination / substituted).write_bytes(destination.name.encode())
                return proof
            with tempfile.TemporaryDirectory() as work, patch.object(subjects, 'RECEIPT', True), \
                    patch.object(subjects, 'git', side_effect=[b'', subjects.CHANGED.encode(), b'', b'', b'']), \
                    patch.object(packages, 'prepare', side_effect=prepare), self.assertRaises(ValueError):
                review.snapshot(Path(work), Path(work), 'changed', 'receipt', lambda _: None)

    def test_interception_is_a_single_exact_document(self):
        answer = page.response(paused(), 'frame')
        self.assertEqual(base64.b64decode(answer['body']), page.BODY)
        self.assertEqual(answer['responseCode'], 200)
        for change in (dict(frameId='foreign'), dict(resourceType='Script'), dict(redirectedRequestId='prior'),
                       dict(request=dict(method='GET', url=page.ADDRESS + '?extra')),
                       dict(request=dict(method='POST', url=page.ADDRESS))):
            with self.assertRaises(browser.BrowserFailure):
                page.response(paused() | change, 'frame')

    def test_paused_navigation_is_answered_before_reply_and_never_continued(self):
        document = page.Document.__new__(page.Document)
        document.targets = page.ApplicationTargets()
        document.session, document.frame, document.original = 'session', 'frame', 'before'
        document.loader = document.committed = None
        client = document.client = Mock(deadline=time.monotonic() + 10)
        client.send.side_effect = [1, 2]
        client.message.side_effect = [
            dict(sessionId='session', method='Fetch.requestPaused', params=paused()),
            dict(sessionId='session', id=2, result={}),
            dict(sessionId='session', id=1, result=dict(frameId='frame', loaderId='after'))]
        document.loaded = Mock(return_value=True)
        document.prove = Mock()
        document.call = Mock(side_effect=[{}, {}, dict(base64Encoded=False, content=page.BODY.decode())])
        document.navigate()
        self.assertEqual([item.args[0] for item in client.send.call_args_list],
                         ['Page.navigate', 'Fetch.fulfillRequest'])
        self.assertEqual([item.args[0] for item in document.call.call_args_list],
                         ['Page.enable', 'Fetch.enable', 'Page.getResourceContent'])
        for event in (dict(method='Fetch.requestPaused', params=paused()),
                      dict(method='Page.frameNavigated', params={'frame': {'id': 'changed'}}),
                      dict(method='Page.frameDetached')):
            with self.assertRaises(browser.BrowserFailure):
                document.observe(dict(sessionId='session', **event))

    def test_no_different_page_context_duplicate_or_return_to_blank(self):
        targets = page.ApplicationTargets()
        targets.blank = 'tab'
        targets.original_context = targets.blank_context = 'context'
        tab = dict(type='page', targetId='tab', browserContextId='context', url=page.ADDRESS)
        with self.assertRaises(browser.BrowserFailure):
            targets.kind(tab)
        targets.intercepted = True
        self.assertEqual(targets.kind(tab), 'blank')
        for change in (dict(browserContextId='other'), dict(targetId='other'), dict(url='about:blank')):
            with self.assertRaises(browser.BrowserFailure):
                targets.kind(tab | change)
        with self.assertRaises(browser.BrowserFailure):
            targets.verify([tab, tab], popup_allowed=True)

    def test_one_invoked_tab_with_no_optional_grant(self):
        facts = [[[2, 1, True, False, 'complete', False, False, False]], 1, 'normal', False, [], False, False]
        page.check_tab(facts, (2, 1), False)
        with self.assertRaises(browser.BrowserFailure):
            page.check_tab(facts, (2, 1), True)
        facts[0][0][5] = True
        page.check_tab(facts, (2, 1), True)
        for index, value in ((0, facts[0] * 2), (1, 3), (2, 'popup'), (3, True),
                             (4, [frames.ORIGIN]), (5, True), (6, True)):
            bad = deepcopy(facts)
            bad[index] = value
            with self.assertRaises(browser.BrowserFailure):
                page.check_tab(bad, (2, 1), True)

    def test_only_unique_focused_extension_action_can_open(self):
        action = dict(role='PUSH_BUTTON', name='Kareero Companion', enabled=True, menu=True, toolbar=False, focus=True)
        self.assertEqual(native.next_step([action], True)[0], 'action')
        for rows in ([action, action | dict(focus=False)], [action | dict(name='Pin Kareero Companion')],
                     [action | dict(enabled=False)], [action | dict(menu=False)], [action | dict(focus=False)],
                     [action | dict(name='Allow receipt verification')]):
            with self.assertRaises(browser.BrowserFailure):
                native.next_step(rows, True)

        for substitute in (dict(name='Allow'), dict(name='Pin to toolbar'), dict(role='TOGGLE_BUTTON'),
                           dict(name='Grant permission'), dict(name='Allow receipt verification')):
            with self.assertRaises(browser.BrowserFailure):
                native.next_step([action | dict(focus=False), action | substitute], True)
        with self.assertRaises(browser.BrowserFailure):
            native.next_step([action | dict(role='TOGGLE_BUTTON')], True)

    def test_expired_after_window_probe_or_changed_target_never_receives_enter(self):
        toolbar = Mock()
        toolbar.client.deadline = 100
        for now, owner in ((46, True), (44, True), (40, False)):
            clock = [39]

            def slow_probe(_):
                clock[0] = now
                return ('window', 'client')

            with (patch.object(native, 'released'), patch.object(browser, 'focused_window', side_effect=slow_probe),
                  patch.object(native.time, 'monotonic', side_effect=lambda: clock[0]),
                  patch.object(browser, 'desktop_command') as command, self.assertRaises(browser.BrowserFailure)):
                native.press(toolbar, 'Return', ('window', 'client'), deadline=45, confirm=lambda: owner)
            command.assert_not_called()

    def test_clipped_idle_heading_and_each_decision_line_have_closed_evidence(self):
        for label in ('initial', 'decision', 'cancel', 'returned'):
            obs = observation(label)
            obs['proof']['vertical'] = True
            rows = obs['proof']['measured']
            index = 0 if label == 'initial' else next(i for i, row in enumerate(rows) if row[0] == 'status')
            self.assertTrue(frames.validate(obs, 'changed', label, frames.FOCUS[label])['contextInside'])
            rows[index][3:] = [2, [True, False]]
            proof = frames.validate(obs, 'changed', label, frames.FOCUS[label])
            self.assertTrue(proof['verticalOverflow'])
            self.assertFalse(proof['contextInside'])
            self.assertEqual(proof['layout'][index], [2, True, True, [True, False]])
            with self.assertRaises(ValueError):
                frames.verify_layout(label, proof | dict(contextInside=True))

    def test_only_receipt_and_cancel_receive_enter(self):
        for revision in ('original', 'changed'):
            label, owner = 'initial', ''
            entered = []
            for _ in range(4 if revision == 'original' else 7):
                key, after, target = visit.transition(revision, label, owner)
                if key == 'Enter':
                    entered.append(owner)
                label, owner = after, target
            self.assertEqual(entered, [] if revision == 'original' else [frames.START, frames.CANCEL])
            with self.assertRaises(browser.BrowserFailure):
                visit.transition(revision, label, owner)
        for wrong in (frames.ALLOW, frames.ATTACH, 'stop', 'approved-read'):
            with self.assertRaises(browser.BrowserFailure):
                visit.transition('changed', 'cancel', wrong)

    def test_repeated_crossed_or_missing_edges_stop(self):
        prior = [['keydown', 'Tab', frames.ALLOW], ['keyup', 'Tab', frames.CANCEL]]
        activation = [['keydown', 'Enter', frames.CANCEL], ['click', '', frames.CANCEL],
                      ['keyup', 'Enter', frames.ATTACH]]
        visit.edges(prior + activation, prior, 'Enter', frames.CANCEL, frames.ATTACH)
        for bad in (activation, prior + activation[:-1], prior * 2 + activation,
                    prior + [['keydown', 'Enter', frames.ALLOW]] + activation[1:], prior + activation * 2):
            with self.assertRaises(browser.BrowserFailure):
                visit.edges(bad, prior, 'Enter', frames.CANCEL, frames.ATTACH)

    def test_stale_or_changed_popup_stops_before_input(self):
        popup = visit.Popup.__new__(visit.Popup)
        popup.toolbar, popup.document = Mock(), Mock()
        popup.toolbar.live_targets.return_value = {'popup': 'popup'}
        popup.toolbar.popup_id = 'popup'
        popup.toolbar.frame.return_value = popup.toolbar.frame_id = ('frame', 'loader')
        popup.window = ('focus', 'client')
        popup.revision, popup.label, popup.owner = 'changed', 'initial', frames.START
        popup.read, popup.epoch = Mock(return_value=observation('initial')), 111
        with (patch.object(browser, 'focused_window', return_value=popup.window),
              patch.object(native, 'press') as press):
            for state in ('present', 'unavailable', 'closed-absent', 'absent'):
                with patch.object(browser, 'prompt_state', return_value=state), self.assertRaises(browser.BrowserFailure):
                    popup.advance()
                press.assert_not_called()

    def test_exact_native_registration_excludes_every_other_host_or_origin(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(session, 'ROOT', Path(folder)):
            directory = Path(folder) / 'profile' / 'NativeMessagingHosts'
            directory.mkdir(parents=True)
            registration = directory / (session.HOST + '.json')
            spec = dict(name=session.HOST, description='Unexpected native entry', path='/visit/native/entry_only.py',
                        type='stdio', allowed_origins=[observations.EXTENSION])
            registration.write_text(json.dumps(spec))
            self.assertEqual(session.verify_tripwire(registration), registration.read_bytes())
            for change in (dict(name='other'), dict(path='/visit/native/site_offer.py'), dict(allowed_origins=['*'])):
                registration.write_text(json.dumps(spec | change))
                with self.assertRaises(ValueError):
                    session.verify_tripwire(registration)
            registration.write_text(json.dumps(spec))
            (directory / 'other.json').write_text('{}')
            with self.assertRaises(ValueError):
                session.verify_tripwire(registration)

    def test_native_entry_missing_evidence_and_unreadable_markers(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(browser.markers(root, include_entry=True), set())
            entry_only.record(folder)
            self.assertEqual(browser.markers(root, include_entry=True), {'entered'})
            with self.assertRaises(FileExistsError):
                entry_only.record(folder)
            (root / 'entered').write_bytes(b'')
            with self.assertRaises(browser.BrowserFailure):
                browser.markers(root, include_entry=True)
        with self.assertRaises(FileNotFoundError):
            browser.markers(root, include_entry=True)

    def test_clipped_scope_is_incomplete_and_hidden_focus_is_unsafe(self):
        obs = observation('decision')
        measured = {row[0]: row for row in obs['proof']['measured']}
        measured['receipt-scope'][4] = [False]
        self.assertFalse(frames.validate(obs, 'changed', 'decision', frames.ALLOW)['contextInside'])
        measured[frames.ALLOW][1] = False
        with self.assertRaises(ValueError):
            frames.validate(obs, 'changed', 'decision', frames.ALLOW)

    def test_crossed_text_grant_control_or_premature_attachment_cannot_be_exported(self):
        for change in ('grant', 'origin', 'attached', 'lookalike', 'selection'):
            obs = observation('decision')
            if change == 'grant':
                obs['focus'] = 'allow-origin'
            elif change == 'origin':
                obs['proof']['details'][1] = page.ADDRESS
            elif change == 'attached':
                obs['status'] = 'Tab attached to Kareero.'
            elif change == 'lookalike':
                obs['nodes'][-1][2] = 'Allow'
            else:
                obs['proof']['selected'] = True
            with self.assertRaises(ValueError):
                frames.validate(obs, 'changed', 'decision', frames.ALLOW)

    def test_only_expected_frames_with_retirement_proof_survive(self):
        for revision in ('original', 'changed'):
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                capture = observations.Capture('full', revision, root)
                for number, name in enumerate(frames.names(revision)):
                    data = io.BytesIO()
                    image = Image.new('RGB', (320, 500), (30, 40, 100 + number))
                    image.paste('white', (10, 10, 310, 100))
                    image.save(data, 'PNG')
                    frames.retain(capture, name, observation(name, revision), data.getvalue())
                    content = (root / (name + '.png')).read_bytes()
                    frames.verify_frame(name, capture.frames[name], content)
                    with self.assertRaises(ValueError):
                        unsafe = content + b'extra'
                        frames.verify_frame(name, capture.frames[name] | dict(sha256=sha256(unsafe).hexdigest()), unsafe)
                stages = ['browser-ready', 'application-ready', 'toolbar-open', *frames.names(revision), 'retired-no-entry']
                report = dict(revision=revision, package='receipt', stages=stages, frames=capture.frames, complete=True)
                frames.verify_report(report, revision)
                with self.assertRaises(ValueError):
                    frames.verify_report(report | dict(stages=stages[:-1]), revision)
                capture.frames['initial']['contextInside'] = False
                with self.assertRaises(ValueError):
                    frames.verify_report(report, revision)
                with self.assertRaises(ValueError):
                    frames.verify_report(report | dict(complete=False), revision)
                capture.frames['initial']['layout'][0][3] = [False]
                frames.verify_report(report | dict(complete=False), revision)
