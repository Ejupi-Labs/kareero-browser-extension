"""Finite synthetic controls. Do not start a browser, a display or a host."""
import base64
from copy import deepcopy
from enum import IntEnum
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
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
    return dict(requestId='interception-job-1.0', networkId='network', resourceType='Document', frameId='frame',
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

    def test_only_one_literal_png_icon_and_unchanged_policy(self):
        answer = page.response(paused(), 'frame')
        self.assertEqual(answer['responseHeaders'], [
            {'name': 'Content-Type', 'value': 'text/html;charset=UTF-8'},
            {'name': 'Content-Security-Policy', 'value':
             "default-src 'none'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}])
        body = base64.b64decode(answer['body'], validate=True)
        prefix, icon = body.split(b'<link rel="icon" href="data:image/png;base64,')
        encoded, suffix = icon.split(b'">')
        self.assertEqual(prefix, b'<!doctype html><html lang="en"><meta charset="utf-8"><title>Fictional application</title>')
        self.assertEqual(suffix, b'<body>Fictional position</body></html>')
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            self.assertEqual((image.format, image.size), ('PNG', (1, 1)))
            image.verify()
        with Image.open(io.BytesIO(raw)) as image:
            image.load()

    def navigate(self, fault=None, *, rejected=None):
        # Exercise the real pipe dispatcher, event observer, polling and body
        # comparison. Only pipe transport, elapsed time and later UI are inert.
        targets = page.ApplicationTargets()
        tab = dict(type='page', targetId='tab', browserContextId='context', url='about:blank')
        worker = dict(type='service_worker', targetId='worker', url=targets.worker_url)
        known = targets.verify([tab, worker], popup_allowed=False)
        toolbar = Mock(targets=targets)
        toolbar.live_targets.return_value = known
        toolbar.attach.return_value = 'session'
        pipe = toolbar.client = browser.Pipe.__new__(browser.Pipe)
        pipe.deadline, pipe.number, pipe.targets = 10, 0, targets
        pipe.observer = pipe.eval_phase = None
        clock = [0.]
        events, calls = [], []
        self.calls = calls
        self.proof = Mock()
        frame = dict(id='frame', loaderId='after', url=page.ADDRESS, securityOrigin=page.ORIGIN)
        if fault == 'document':
            frame['url'] += '?changed'
        commit = dict(sessionId='session', method='Page.frameNavigated', params=dict(frame=frame))
        load = dict(sessionId='session', method='Page.loadEventFired', params=dict(timestamp=1))
        if fault == 'foreign':
            load['sessionId'] = 'another'
        stop = dict(sessionId='session', method='Page.frameStoppedLoading', params=dict(frameId='frame'))
        owner = dict(requestId='network', loaderId='after', frameId='frame', type='Document')
        sent = dict(sessionId='session', method='Network.requestWillBeSent',
                    params=dict(**owner, documentURL=page.ADDRESS, request=paused()['request']))
        pause = dict(sessionId='session', method='Fetch.requestPaused', params=paused())
        received = dict(sessionId='session', method='Network.responseReceived',
                        params=dict(**owner, response=dict(url=page.ADDRESS, status=200, mimeType='text/html')))
        finished = dict(sessionId='session', method='Network.loadingFinished', params=dict(requestId='network'))
        chunk = dict(sessionId='session', method='Network.dataReceived',
                     params=dict(requestId='network', timestamp=1, dataLength=len(page.BODY), encodedDataLength=0))
        if fault == 'network-pause':
            pause['params']['networkId'] = 'another'
        if fault == 'network-session':
            sent['sessionId'] = 'another'
        if fault == 'network-frame':
            sent['params']['frameId'] = 'another'
        if fault == 'network-get':
            sent['params']['request']['method'] = 'POST'
        if fault == 'network-redirect':
            sent['params']['redirectResponse'] = {}
        if fault == 'network-loader':
            sent['params']['loaderId'] = received['params']['loaderId'] = 'another'
        if fault == 'response-loader':
            received['params']['loaderId'] = 'another'
        if fault == 'response-id':
            received['params']['requestId'] = 'another'
        if fault == 'response-status':
            received['params']['response']['status'] = 302
        if fault == 'response-type':
            received['params']['response']['mimeType'] = 'image/png'
        if fault == 'response-url':
            received['params']['response']['url'] += '?different'
        if fault == 'finish-id':
            finished['params']['requestId'] = 'another'
        if fault == 'failed':
            finished['method'] = 'Network.loadingFailed'
        blank = tab
        tab = blank | dict(url=page.ADDRESS, title=page.TITLE)
        changed = dict(method='Target.targetInfoChanged', params=dict(targetInfo=tab))
        invalid = {
            'empty': tab | dict(url=''),
            'missing': {k: v for k, v in tab.items() if k != 'url'},
            'address': tab | dict(url='https://invalid.invalid/'),
            'page': tab | dict(targetId='different'),
            'type': tab | dict(type='other'),
            'context': tab | dict(browserContextId='crossed'),
            'parent': tab | dict(parentId='other'),
            'opener': tab | dict(canAccessOpener=True),
            'worker': worker | dict(targetId='other'),
            'extra': dict(type='other', targetId='extra', url='about:blank'),
        }

        def send(method, params, session_id, deadline):
            pipe.number += 1
            calls.append(method)
            answer = dict(id=pipe.number, result={})
            if session_id is not None:
                answer['sessionId'] = session_id
            if method == 'Page.getFrameTree':
                answer['result'] = dict(frameTree=dict(frame=dict(id='frame', loaderId='before', url='about:blank')))
            elif method == 'Page.navigate':
                self.assertEqual(params, dict(url=page.ADDRESS, frameId='frame'))
                if fault == 'fetch-first':
                    events.append(rejected)
                if fault in ('pause-first', 'missing-request', 'duplicate-pause'):
                    events.append(pause)
                if fault != 'missing-request':
                    if fault == 'duplicate-pause':
                        events.append(pause)
                    events.append(sent)
                if fault not in ('pause-first', 'missing-request', 'duplicate-pause', 'missing-pause'):
                    events.append(pause)
                return pipe.number
            elif method == 'Fetch.fulfillRequest':
                self.assertEqual(params, page.response(paused(), 'frame'))
                navigation = dict(sessionId='session', id=pipe.number-1,
                                  result=dict(frameId='frame', loaderId='wrong' if fault == 'loader' else 'after'))
                if fault == 'navigation-first':
                    events.append(navigation)
                elif fault != 'lost-fulfill':
                    events.append(answer)
                if fault == 'fetch-navigation':
                    events.append(rejected)
                if fault == 'duplicate-request':
                    events.append(sent)
                if fault != 'missing-response':
                    events.append(received)
                if fault == 'duplicate-response':
                    events.append(received)
                if fault in ('short-total', 'split-chunks'):
                    chunk['params']['dataLength'] = 1
                if fault == 'conflicting-data':
                    chunk['params']['data'] = base64.b64encode(b'wrong').decode('ascii')
                events.append(chunk)
                if fault == 'split-chunks':
                    events.append(chunk | dict(params=chunk['params'] | dict(
                        timestamp=2, dataLength=len(page.BODY) - 1, encodedDataLength=7)))
                if fault == 'duplicate-chunk':
                    events.append(chunk)
                if fault not in ('missing-finish', 'finish-last'):
                    events.append(finished)
                if fault == 'duplicate-finish':
                    events.append(finished)
                if fault == 'stale':
                    events.append(load)
                if fault == 'early-empty':
                    events.append(dict(method='Target.targetInfoChanged', params=dict(targetInfo=invalid['empty'])))
                if fault != 'missing-commit':
                    events.append(commit)
                if fault not in ('navigation-first', 'lost-navigation'):
                    events.append(navigation)
                if fault == 'between-empty':
                    events.append(dict(method='Target.targetInfoChanged', params=dict(targetInfo=invalid['empty'])))
                if fault == 'early-title':
                    events.append(changed)
                if fault == 'replacement':
                    events.append(commit)
                if fault not in ('missing-commit', 'missing-load'):
                    events.append(load)
                    if fault == 'duplicate':
                        events.append(load)
                    if fault != 'missing-stop':
                        events.append(stop if fault != 'frame' else stop | dict(params=dict(frameId='other')))
                if fault == 'navigation-first':
                    events.append(answer)
                if fault == 'finish-last':
                    events.append(finished)
                return pipe.number
            elif method == 'Target.getTargets':
                self.assertFalse(events, 'requested inventory before completing navigation')
                self.assertLessEqual(deadline, 3)
                if fault == 'fetch-inventory':
                    events.append(rejected)
                if calls.count(method) == 1 and fault != 'unresolved':
                    if fault in ('event-lost', 'event-page-lost'):
                        lost = 'worker' if fault == 'event-lost' else 'tab'
                        events.append(dict(method='Target.targetDestroyed', params=dict(targetId=lost)))
                    elif fault == 'event-rollback':
                        events.extend([changed, dict(method='Target.targetInfoChanged', params=dict(targetInfo=blank))])
                    elif fault and fault.startswith('event-'):
                        events.append(dict(method='Target.targetInfoChanged',
                                           params=dict(targetInfo=invalid[fault[6:]])))
                    else:
                        events.append(changed)
                answer['result'] = dict(targetInfos=[worker, tab if fault != 'title' else tab | dict(title='Other')])
                if fault == 'targets':
                    answer['result']['targetInfos'].append(tab)
                elif fault in ('rollback', 'unresolved'):
                    answer['result']['targetInfos'] = [worker, blank]
                elif fault == 'missing-worker':
                    answer['result']['targetInfos'] = [tab]
                elif fault == 'missing-page':
                    answer['result']['targetInfos'] = [worker]
                elif fault and fault.startswith('inventory-'):
                    name = fault[10:]
                    answer['result']['targetInfos'] = ([tab, invalid[name]] if name == 'worker'
                                                       else [worker, invalid[name]])
                elif fault == 'target-command':
                    del answer['result']
                    answer['error'] = dict(code=-1, message='private')
                elif fault in ('timeout', 'malformed', 'empty'):
                    events.append(browser.ReplyFailure(fault))
            elif method == 'Network.getResponseBody':
                self.assertEqual((session_id, params), ('session', dict(requestId='network')))
                self.assertEqual(calls.count('Target.getTargets'), 1)
                self.assertLessEqual(deadline, 5)
                answer['result'] = dict(base64Encoded=fault == 'encoding',
                                        body='changed' if fault == 'bytes' else page.BODY.decode())
                if fault == 'ambiguous':
                    answer['result']['content'] = page.BODY.decode()
                if fault == 'late-request':
                    events.append(sent)
                if fault == 'command':
                    del answer['result']
                    answer['error'] = dict(code=-1, message='private')
                if fault == 'late-load':
                    events.append(load)
            else:
                self.assertIn(method, ('Page.enable', 'Network.enable', 'Fetch.enable'))
                self.assertEqual(session_id, 'session')
            events.append(answer)
            return pipe.number

        pipe.send = send

        def message(deadline):
            if not events:
                self.assertIn(fault, ('missing-commit', 'missing-load', 'missing-stop', 'lost-navigation', 'lost-fulfill',
                                      'missing-request', 'missing-pause', 'missing-finish'))
                self.assertEqual(deadline, 5 if fault.startswith('lost-') or fault in
                                 ('missing-request', 'missing-pause') else 3)
                clock[0] = deadline
                raise browser.ReplyFailure('timeout')
            event = events.pop(0)
            if isinstance(event, Exception):
                raise event
            return event

        pipe.message = message
        with patch.object(time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(time, 'sleep', side_effect=lambda delay: clock.__setitem__(0, clock[0] + delay)):
            document = page.Document(toolbar)
            document.prove = self.proof
            with browser.boundary('fixture-fetch'):
                document.navigate()
        return document

    def test_paused_navigation_is_answered_before_reply_and_never_continued(self):
        for ordering in (None, 'navigation-first', 'early-title', 'pause-first', 'finish-last', 'split-chunks'):
            with self.subTest(ordering=ordering):
                document = self.navigate(ordering)
                self.assertEqual(self.calls, ['Page.getFrameTree', 'Page.enable', 'Network.enable', 'Fetch.enable',
                                             'Page.navigate', 'Fetch.fulfillRequest', 'Target.getTargets',
                                             'Network.getResponseBody'])
                self.proof.assert_called_once_with(access=False)
        for event in (dict(method='Fetch.requestPaused', params=paused()),
                      dict(method='Page.frameNavigated', params={'frame': {'id': 'changed'}}),
                      dict(method='Page.frameDetached')):
            with self.assertRaises(browser.BrowserFailure):
                document.observe(dict(sessionId='session', **event))

    def test_network_identity_and_completed_html_are_required_before_readback(self):
        early = ('network-pause', 'network-session', 'network-frame', 'network-get', 'network-redirect',
                 'missing-request', 'missing-pause', 'duplicate-pause')
        late = ('ambiguous', 'late-request')
        labels = {'network-loader': 'loader', 'duplicate-pause': 'fetch-order',
                  'missing-pause': 'fetch', 'ambiguous': 'encoding'}
        for fault in (*early, *late, 'network-loader', 'duplicate-request', 'duplicate-response',
                      'duplicate-finish', 'duplicate-chunk', 'missing-response', 'missing-finish',
                      'short-total', 'conflicting-data', 'response-loader', 'response-id',
                      'response-url', 'response-type', 'response-status', 'finish-id', 'failed'):
            with self.subTest(fault=fault):
                with self.assertRaises(browser.BrowserFailure) as refusal:
                    self.navigate(fault)
                self.assertEqual(str(refusal.exception), 'fixture-' + labels.get(fault, 'network'))
                self.assertEqual(self.calls.count('Page.navigate'), 1)
                self.assertEqual(self.calls.count('Fetch.fulfillRequest'), int(fault not in early))
                self.assertEqual(self.calls.count('Target.getTargets'), int(fault in late))
                self.assertEqual(self.calls.count('Network.getResponseBody'), int(fault in late))
                self.proof.assert_not_called()

    def test_no_response_for_a_body_or_response_metadata_in_the_first_pause(self):
        for change in (dict(responseHeaders=[]), dict(responseStatusText='OK'), dict(networkId=''),
                       dict(networkId=None), dict(networkId='invalid id'),
                       dict(request=paused()['request'] | dict(postDataEntries=[])),
                       dict(request=paused()['request'] | dict(hasPostData=0))):
            signal = dict(sessionId='session', method='Fetch.requestPaused', params=paused() | change)
            with self.subTest(change=change):
                with self.assertRaises(browser.BrowserFailure):
                    self.navigate('fetch-first', rejected=signal)
                self.assertEqual(self.calls, ['Page.getFrameTree', 'Page.enable', 'Network.enable', 'Fetch.enable',
                                             'Page.navigate'])
                self.proof.assert_not_called()

    def test_no_second_fetch_is_answered_or_followed_by_another_command(self):
        icon = dict(method='GET', url=page.ORIGIN + '/favicon.ico')
        pause = paused() | dict(requestId='second', resourceType='Other', request=icon)
        event = dict(sessionId='session', method='Fetch.requestPaused', params=pause)
        cases = [
            ('favicon', event), ('owner', event | dict(sessionId='another')),
            ('unknown', event | dict(method='Fetch.authRequired')),
            ('order', event | dict(params=paused())),
            ('document', event | dict(params=paused() | dict(requestId='second'))),
        ]
        for label, change in (
                ('owner', dict(frameId='another')), ('order', dict(responseStatusCode=200)),
                ('order', dict(redirectedRequestId='prior')), ('unknown', dict(requestId=None)),
                ('unknown', dict(request=None)), ('unknown', dict(resourceType='private')),
                ('unknown', dict(frameId='')), ('document', dict(resourceType='Document'))):
            cases.append((label, event | dict(params=pause | change)))
        png = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
        for label, kind, change in (
                ('embedded-png', 'Other', dict(url=png)), ('embedded-png', 'Image', dict(url=png, hasPostData=False)),
                ('resource', 'Script', dict(url=png)), ('unknown', 'Invalid', dict(url=png)),
                ('data', 'Image', dict(url=png[:-1])), ('data', 'Other', dict(url=png + '?extra')),
                ('data', 'Image', dict(url='data:,')), ('fragment', 'Image', dict(url=png + '#x')),
                ('fragment', 'Other', dict(urlFragment='#x')), ('fragment', 'Other', dict(url=page.ADDRESS, urlFragment='')),
                ('application', 'Fetch', dict(url=page.ADDRESS)),
                ('same-origin', 'Other', dict(url=page.ADDRESS + '?extra')),
                ('same-origin', 'Other', dict(url=icon['url'] + '?extra')),
                ('same-origin', 'Image', dict(url=page.ORIGIN + '/other/favicon.ico')),
                ('same-origin', 'Other', dict(url=page.ORIGIN + ':443/favicon.ico')),
                ('other-https', 'Other', dict(url='https://invalid.invalid/favicon.ico')),
                ('other-https', 'Other', dict(url=page.ORIGIN + '.invalid/favicon.ico')),
                ('other-https', 'Other', dict(url=page.ORIGIN + ':8443/favicon.ico')),
                ('resource', 'Other', dict(url=page.ORIGIN + '@invalid.invalid/favicon.ico')),
                ('resource', 'Other', dict(url=page.ORIGIN + ':bad/favicon.ico')),
                ('resource', 'Other', dict(url='http://jobs.lever.co/favicon.ico')),
                ('unknown', 'Other', dict(url=None)), ('unknown', 'Other', dict(method=False)),
                ('payload', 'Other', dict(method='POST')), ('payload', 'Image', dict(url=png, method='HEAD')),
                ('payload', 'Image', dict(url=png, hasPostData=True)), ('payload', 'Other', dict(hasPostData=0)),
                ('payload', 'Other', dict(url=page.ADDRESS, postData='')),
                ('payload', 'Image', dict(url=png, postDataEntries=[]))):
            cases.append((label, event | dict(params=pause | dict(resourceType=kind, request=icon | change))))
        for phase in ('fetch-first', 'fetch-navigation', 'fetch-inventory'):
            for index, (reason, signal) in enumerate(cases if phase != 'fetch-first' else [('order', event)]):
                with self.subTest(phase=phase, index=index):
                    with self.assertRaises(browser.BrowserFailure) as refusal:
                        self.navigate(phase, rejected=signal)
                    marker = 'fixture-fetch-' + reason
                    self.assertEqual(str(refusal.exception), marker)
                    self.assertIn(marker, browser.FAILURE_STAGES)
                    self.assertIn(marker, review.CHECKPOINTS)
                    expected = ['Page.getFrameTree', 'Page.enable', 'Network.enable', 'Fetch.enable', 'Page.navigate']
                    if phase != 'fetch-first':
                        expected.append('Fetch.fulfillRequest')
                    if phase == 'fetch-inventory':
                        expected.append('Target.getTargets')
                    self.assertEqual(self.calls, expected)
                    self.proof.assert_not_called()

    def test_failed_load_never_replaces_the_document_or_repeats_readback(self):
        for fault, label in (('stale', 'order'), ('duplicate', 'order'), ('frame', 'order'),
                             ('document', 'order'), ('foreign', 'order'),
                             ('replacement', 'order'), ('missing-commit', 'commit'), ('loader', 'loader'),
                             ('missing-load', 'completion'), ('missing-stop', 'completion'), ('title', 'title'),
                             ('lost-navigation', 'fetch'), ('lost-fulfill', 'fetch'),
                             ('targets', 'inventory-duplicate'), ('bytes', 'bytes'), ('command', 'command'),
                             ('encoding', 'encoding'), ('late-load', 'order')):
            with self.subTest(fault=fault):
                with self.assertRaises(browser.BrowserFailure) as refusal:
                    self.navigate(fault)
                self.assertEqual(str(refusal.exception), 'fixture-' + label)
                self.assertIn(str(refusal.exception), browser.FAILURE_STAGES)
                self.assertEqual(self.calls.count('Page.navigate'), 1)
                self.assertEqual(self.calls.count('Fetch.fulfillRequest'), 1)
                if fault != 'late-load' and label in ('fetch', 'order', 'commit', 'loader', 'completion'):
                    self.assertNotIn('Target.getTargets', self.calls)
                read = fault in ('bytes', 'encoding', 'command', 'late-load')
                self.assertEqual(self.calls.count('Network.getResponseBody'), int(read))
                self.proof.assert_not_called()

    def test_target_refusal_reports_only_the_first_observed_guard(self):
        cases = {'rollback': 'inventory-rollback', 'unresolved': 'unresolved', 'early-empty': 'event-empty',
                 'between-empty': 'event-empty',
                 'event-page-lost': 'event-page-lost', 'event-rollback': 'event-rollback',
                 'event-lost': 'event-worker-lost', 'missing-worker': 'inventory-worker-lost',
                 'missing-page': 'inventory-page-lost', 'target-command': 'target-command',
                 'timeout': 'target-timeout', 'empty': 'target-transport', 'malformed': 'target-transport'}
        for origin in ('event', 'inventory'):
            for name, label in (('empty', 'empty'), ('missing', 'missing'), ('address', 'address'),
                                ('page', 'page-owner'), ('type', 'page-type'), ('context', 'context'),
                                ('parent', 'ancestry'), ('opener', 'ancestry'), ('worker', 'worker-owner'),
                                ('extra', 'unexpected')):
                cases[origin + '-' + name] = origin + '-' + label
        for fault, label in cases.items():
            with self.subTest(fault=fault):
                with self.assertRaises(browser.BrowserFailure) as refusal:
                    self.navigate(fault)
                marker = 'fixture-' + label
                self.assertEqual(str(refusal.exception), marker)
                self.assertIn(marker, browser.FAILURE_STAGES)
                self.assertIn(marker, review.CHECKPOINTS)
                self.assertLess(len(marker), 64)
                self.assertEqual(self.calls.count('Page.navigate'), 1)
                self.assertEqual(self.calls.count('Fetch.fulfillRequest'), 1)
                early = fault in ('early-empty', 'between-empty')
                if fault != 'unresolved':
                    self.assertEqual(self.calls.count('Target.getTargets'), 0 if early else 1)
                self.assertEqual(self.calls[-1], 'Fetch.fulfillRequest' if early else 'Target.getTargets')
                self.proof.assert_not_called()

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

    def test_worker_distinguishes_absence_from_every_other_disclosure(self):
        script = """
const exact = JSON.parse(require('fs').readFileSync(0, 'utf8'));
(async () => {
  const results = [];
  let reads = 0;
  for (const tab of [{}, {url: exact}, {url: exact + '?other'}, {url: ''}, {url: undefined},
                     {get url() { reads++; return undefined; }}, Object.create({url: exact}), {url: null}]) {
    Object.assign(tab, {id: 2, windowId: 1, active: true, incognito: false, status: 'complete'});
    const chrome = {
      tabs: {query: async () => [tab]},
      permissions: {getAll: async () => ({origins: [], permissions: []}), contains: async () => false},
      windows: {getLastFocused: async () => ({id: 1, type: 'normal', incognito: false})}
    };
    results.push(await (""" + page.TAB_FACTS + """));
  }
  process.stdout.write(JSON.stringify([reads, results]));
})().catch(() => { process.exitCode = 1; });
"""
        result = subprocess.run(['node', '-e', script], input=json.dumps(page.ADDRESS),
                                text=True, capture_output=True, timeout=5, check=True)
        reads, rows = json.loads(result.stdout)
        self.assertEqual(reads, 0)
        self.assertEqual([facts[0][0][5] for facts in rows], ['absent', 'exact'] + ['invalid'] * 6)
        for index, facts in enumerate(rows):
            for access in (False, True):
                if index == int(access):
                    page.check_tab(facts, (2, 1), access)
                else:
                    with self.assertRaises(browser.BrowserFailure):
                        page.check_tab(facts, (2, 1), access)

    def test_one_invoked_tab_with_no_optional_grant(self):
        facts = [[[2, 1, True, False, 'complete', 'absent', False, False]], 1, 'normal', False, [], False, False]
        page.check_tab(facts, (2, 1), False)
        with self.assertRaises(browser.BrowserFailure):
            page.check_tab(facts, (2, 1), True)
        for state in (True, False, None, 'unknown'):
            facts[0][0][5] = state
            for access in (True, False):
                with self.assertRaises(browser.BrowserFailure):
                    page.check_tab(facts, (2, 1), access)
        facts[0][0][5] = 'exact'
        page.check_tab(facts, (2, 1), True)
        for index, value in ((0, facts[0] * 2), (1, 3), (2, 'popup'), (3, True),
                             (4, [frames.ORIGIN]), (5, True), (6, True)):
            bad = deepcopy(facts)
            bad[index] = value
            with self.assertRaises(browser.BrowserFailure):
                page.check_tab(bad, (2, 1), True)

    def test_native_samples_refuse_at_the_first_closed_boundary(self):
        roles = IntEnum('Role', 'DOCUMENT_WEB TOOL_BAR PUSH_BUTTON DIALOG PRIVATE')
        states = IntEnum('State', 'SHOWING VISIBLE ENABLED SENSITIVE FOCUSED DEFUNCT')
        app, doc, bar, button = [('app', part) for part in ('root', 'document', 'bar', 'button')]
        for fault, reason in (
                ('none', None), ('title', 'initial-title'), ('uri', 'initial-uri'),
                ('title-read', 'initial-title-read'), ('uri-read', 'initial-uri-read'),
                ('box', 'initial-extent'), ('name', 'initial-focus-document-web'),
                ('bus', 'initial-bus'), ('window', 'initial-window'), ('missing', 'initial-document-count'),
                ('dialog', 'initial-dialog'), ('hidden', 'initial-hidden'), ('dead', 'initial-state-root-defunct'),
                ('repeated', 'initial-repeat'), ('foreign', 'initial-tree'), ('both', 'initial-focus-count'),
                ('unknown', 'traverse-focus-other'), ('still', 'traverse-focus-document-web')):
            reader = object.__new__(native.Native)
            reader.atspi = Mock(Role=roles, StateType=states)
            reader.app, reader.toolbar, reader.session, reader.bus = app, Mock(), Mock(), Mock()
            reader.toolbar.client.deadline = 100
            reader.owners = Mock(side_effect=browser.PromptSampleFailure('private') if fault == 'bus' else None)
            children = {app: [doc, bar], bar: [button], button: []}
            if fault == 'missing':
                children[app] = [bar]
            if fault == 'repeated':
                children[app].append(doc)
            if fault == 'foreign':
                children[app].append(('other', 'private'))
            reader.bus.children.side_effect = lambda item, *args, **kw: children[item]

            def accessible(item, method, answer, params=None, *args, **kw):
                if method == 'GetRole':
                    return {doc: roles.DOCUMENT_WEB, bar: roles.TOOL_BAR,
                            button: {'dialog': roles.DIALOG, 'unknown': roles.PRIVATE}.get(
                                fault, roles.PUSH_BUTTON)}[item]
                if method == 'GetState':
                    flags = {states.SHOWING, states.VISIBLE, states.ENABLED, states.SENSITIVE}
                    if item == (button if fault == 'unknown' else doc) or fault == 'both' and item == button:
                        flags.add(states.FOCUSED)
                    if fault == 'hidden':
                        flags.remove(states.VISIBLE)
                    if fault == 'dead':
                        flags.add(states.DEFUNCT)
                    return [sum(1 << flag for flag in flags), 0]
                if method == 'GetAttributeValue':
                    if fault == kw['reason']:
                        raise browser.PromptSampleFailure(kw['reason'])
                    if params[1][0] == 'Title':
                        return 'private' if fault == 'title' else page.TITLE
                    return 'private' if fault == 'uri' else page.ADDRESS
                if method == 'GetExtents':
                    return (-1 if fault == 'box' else 1, 1, 10, 10)
                self.assertEqual(method, 'Get')
                return page.TITLE if item == doc and fault != 'name' else 'private'

            reader.bus.accessible.side_effect = accessible
            with self.subTest(fault=fault), patch.object(browser, 'focused_window',
                    side_effect=[1, 2 if fault == 'window' else 1]):
                if not reason:
                    self.assertEqual(reader.read(initial=True)[0], 'toolbar')
                    continue
                marker = 'native-' + reason
                with self.assertRaises(browser.BrowserFailure) as refusal:
                    reader.read(initial=reason.startswith('initial'))
                self.assertEqual(str(refusal.exception), marker)
                self.assertIn(marker, browser.FAILURE_STAGES)
                self.assertLess(len(marker), 64)
                with patch.object(review, 'read', return_value=(marker + '\n').encode()):
                    self.assertEqual(review.failure_boundary(Path('.'), ValueError()), marker)

    def test_refused_native_states_stop_before_any_node_details_or_key(self):
        roles = IntEnum('Role', 'INVALID UNKNOWN ALERT FRAME TOOL_BAR DIALOG PUSH_BUTTON')
        states = IntEnum('State', dict(SHOWING=1, VISIBLE=2, FOCUSED=3, DEFUNCT=35))
        app, parent, node = [('app', part) for part in ('root', 'parent', 'node')]
        samples = [(roles.PUSH_BUTTON, flags, 'malformed') for flags in (
            None, (6, 0), [], [6], [6, 0, 0], [False, 0], [6, -1], [6, 2**32], [6, 'private'])]
        samples.append((roles.UNKNOWN, [6, 8], 'defunct'))
        for role in (roles.INVALID, roles.UNKNOWN, roles.ALERT):
            for word, visibility in ((6, 'visible'), (14, 'visible'), (0, 'hidden'), (2, 'hidden'), (4, 'hidden'),
                                     (8, 'hidden-focus'), (10, 'hidden-focus'), (12, 'hidden-focus')):
                samples.append((role, [word, 0], role.name.lower() + '-' + visibility))
        for context, ancestor in (('root', None), ('toolbar', roles.TOOL_BAR),
                                  ('menu', roles.DIALOG), ('other', roles.FRAME)):
            for role, flags, reason in samples:
                reader = object.__new__(native.Native)
                reader.atspi = Mock(Role=roles, StateType=states)
                reader.app, reader.toolbar, reader.session, reader.bus = app, Mock(), Mock(), Mock()
                reader.toolbar.client.deadline = 100
                reader.owners = Mock()
                reader.bus.children.side_effect = lambda item, *args, **kw: (
                    [parent] if item == app and ancestor else [node])

                def accessible(item, method, *args, **kw):
                    if item == node:
                        return {'GetRole': role, 'GetState': flags}[method]
                    return {'GetRole': ancestor, 'GetState': [6, 0], 'Get': native.MENU}[method]

                reader.bus.accessible.side_effect = accessible
                phase = {'root': 'initial', 'menu': 'menu'}.get(context, 'traverse')
                marker = f'native-{phase}-state-{context}-{reason}'
                with (self.subTest(marker=marker, flags=flags), patch.object(native, 'Native', return_value=reader),
                      patch.object(browser, 'focused_window', return_value=1),
                      patch.object(native, 'press') as press, self.assertRaises(browser.BrowserFailure) as refusal):
                    if phase == 'initial':
                        native.invoke(reader.toolbar, Mock())
                    else:
                        reader.read(menu=phase == 'menu')
                self.assertEqual(str(refusal.exception), marker)
                self.assertIn(marker, browser.FAILURE_STAGES)
                self.assertIn(marker, review.CHECKPOINTS)
                self.assertLess(len(marker), 64)
                self.assertEqual([call.args[1] for call in reader.bus.accessible.call_args_list
                                  if call.args[0] == node], ['GetRole', 'GetState'])
                self.assertNotIn(node, [call.args[0] for call in reader.bus.children.call_args_list])
                press.assert_not_called()

    def test_only_the_passive_initial_alert_gets_one_name_read_and_always_stops(self):
        roles = IntEnum('Role', 'FRAME TOOL_BAR ALERT')
        states = IntEnum('State', dict(SHOWING=1, VISIBLE=2, FOCUSED=3, FOCUSABLE=4, MODAL=32, DEFUNCT=35))
        app, frame, alert = [('app', part) for part in ('root', 'parent', 'alert')]
        exact = ('Chrome for Testing v159.0.8154.112 is only for automated testing. '
                 'For regular browsing, use a standard version of Chrome that updates automatically.')
        for context, flags, notice, reason in (
                ('first', [6, 0], exact, 'alert-match'),
                ('first', [6, 0], exact[:-1], 'alert-different'),
                ('first', [6, 0], exact.replace('112', '113'), 'alert-different'),
                ('first', [6, 0], exact + ' ', 'alert-different'),
                ('first', [6, 0], '', 'alert-empty'),
                ('first', [6, 0], None, 'alert-read-failed'),
                ('first', [6, 0], browser.PromptSampleFailure('private'), 'alert-read-failed'),
                ('first', [6, 0], browser.PromptSampleFailure('deadline'), 'deadline'),
                ('first', [30, 1], exact, 'alert-focused'),
                ('first', [22, 1], exact, 'alert-modal'),
                ('first', [22, 0], exact, 'alert-focusable'),
                ('first', [30, 9], exact, 'state-other-defunct'),
                ('first', [6, False], exact, 'state-other-malformed'),
                ('first', [4, 0], exact, 'state-other-alert-hidden'),
                ('first', [10, 0], exact, 'state-other-alert-hidden-focus'),
                ('toolbar', [6, 0], exact, 'state-toolbar-alert-visible'),
                ('confirm', [6, 0], exact, 'state-other-alert-visible'),
                ('foreign', [6, 0], exact, 'tree'),
                ('unowned', [6, 0], exact, 'bus')):
            reader = object.__new__(native.Native)
            reader.atspi = Mock(Role=roles, StateType=states)
            reader.app, reader.toolbar, reader.session, reader.bus = app, Mock(), Mock(), Mock()
            reader.toolbar.client.deadline = 11
            reader.owners = Mock(side_effect=browser.PromptSampleFailure('owner') if context == 'unowned' else None)
            child = ('foreign', 'alert') if context == 'foreign' else alert
            reader.bus.children.side_effect = lambda item, *args, **kw: {app: [frame], frame: [child]}[item]

            def accessible(item, method, *args, **kwargs):
                if item == frame:
                    return {'GetRole': roles.TOOL_BAR if context == 'toolbar' else roles.FRAME,
                            'GetState': [6, 0]}[method]
                if method != 'Get':
                    return {'GetRole': roles.ALERT, 'GetState': flags}[method]
                self.assertEqual((item, args, kwargs), (alert, ('(v)', ('(ss)', (browser.ACCESSIBLE, 'Name')),
                                 browser.PROPERTIES), {'inner': 's'}))
                self.assertEqual(reader.bus.deadline, 11)
                if isinstance(notice, Exception):
                    raise notice
                return notice

            reader.bus.accessible.side_effect = accessible
            document = Mock()
            marker = 'native-initial-' + reason
            with (self.subTest(marker=marker, context=context), patch.object(native, 'Native', return_value=reader),
                  patch.object(native.time, 'monotonic', return_value=10),
                  patch.object(browser, 'focused_window', return_value=1),
                  patch.object(native, 'press') as press, self.assertRaises(browser.BrowserFailure) as refusal):
                if context == 'confirm':
                    reader.read(initial=True, confirming=True)
                else:
                    native.invoke(reader.toolbar, document)
            self.assertEqual(str(refusal.exception), marker)
            self.assertIn(marker, browser.FAILURE_STAGES)
            self.assertLess(len(marker), 64)
            with patch.object(review, 'read', return_value=(marker + '\n').encode()):
                self.assertEqual(review.failure_boundary(Path('.'), ValueError()), marker)
            self.assertEqual([call.args[1] for call in reader.bus.accessible.call_args_list if call.args[0] == child],
                             [] if context in ('unowned', 'foreign') else ['GetRole', 'GetState'] +
                             (['Get'] if context == 'first' and flags == [6, 0] and type(flags[1]) is int else []))
            self.assertNotIn(child, [call.args[0] for call in reader.bus.children.call_args_list])
            document.prove.assert_not_called()
            press.assert_not_called()
        self.assertNotIn('native-traverse-alert-match', review.CHECKPOINTS)
        self.assertNotIn('native-initial-alert-private', review.CHECKPOINTS)

    def test_announcement_refusals_remain_closed_across_both_readers(self):
        prefix = 'native-initial-infobar-'
        for reason in ('unreadable', *browser.INFOBAR_FAILURES):
            marker = prefix + reason
            with self.subTest(reason=reason), patch.object(review, 'read', return_value=(marker+'\n').encode()):
                self.assertEqual(session.browser.FAILURE_STAGES.count(marker), 1)
                self.assertLess(len(marker), 64)
                self.assertEqual(review.failure_boundary(Path('.'), ValueError()), marker)
        for reason in ('private', 'alert-name-read', 'child-state-read', 'label-state-extra'):
            self.assertNotIn(prefix+reason, session.browser.FAILURE_STAGES)
            self.assertNotIn(prefix+reason, review.CHECKPOINTS)

    def test_exact_native_infobar_is_evidence_only_and_never_admits_input(self):
        roles = IntEnum('Role', 'FRAME ALERT PANEL GROUPING FILLER LABEL STATIC PUSH_BUTTON DOCUMENT_WEB MENU ENTRY IMAGE LINK')
        states = IntEnum('State', 'SHOWING VISIBLE FOCUSED FOCUSABLE MODAL DEFUNCT ACTIVE EDITABLE PRESSED CHECKED '
                         'EXPANDED SELECTED INVALID BUSY HAS_POPUP STALE TRUNCATED ARMED')
        app, frame, alert, group, label, close, extra = [
            (':1.7', '/' + part) for part in ('root', 'parent', 'alert', 'group', 'label', 'close', 'extra')]
        exact = ('Chrome for Testing v159.0.8154.112 is only for automated testing. '
                 'For regular browsing, use a standard version of Chrome that updates automatically.')
        automation = 'Chrome is being controlled by automated test software'
        for case, reason in (
                ('testing', 'testing'), ('automation', 'automation'), ('empty', 'missing'),
                ('mixed', 'text'), ('duplicate', 'text'), ('truncated', 'text'), ('suffix', 'text'),
                ('named-group', 'text'), ('missing', 'missing'), ('wrong-close', 'control-different-close'),
                ('two-close', 'control-duplicate-close'), ('focused', 'control-active'), ('pressed', 'control-active'),
                ('focusable-label', 'control-focusable'), ('editable', 'control-active'), ('modal', 'control-active'),
                ('popup', 'control-active'), ('busy', 'label-busy'), ('clipped', 'label-truncated'),
                ('label-child', 'control-label-children'), ('button-child', 'control-button-children'),
                ('foreign', 'ownership'), ('repeat', 'ownership'), ('detached', 'ownership'),
                ('reparented', 'ownership'), ('owner', 'ownership'), ('window', 'ownership'),
                ('hidden', 'label-not-showing'), ('invisible', 'label-not-visible'),
                ('defunct', 'label-defunct'), ('invalid', 'label-invalid'), ('stale', 'label-stale'),
                ('bad-state', 'label-state-malformed'), ('state-denied', 'label-state-read'),
                ('role-denied', 'child-role-read'), ('bad-role', 'child-role-malformed'),
                ('role-binding', 'child-role-binding'), ('state-binding', 'alert-state-binding'),
                ('parent-denied', 'label-parent'), ('children-denied', 'label-children'),
                ('structure', 'label-structure'), ('owner-denied', 'owner-call'), ('window-denied', 'window-call'),
                ('name-failure', 'label-name-read'), ('bad-name', 'label-name-malformed'),
                ('depth', 'bounds'), ('width', 'bounds'),
                ('DOCUMENT_WEB', 'control-other'), ('ALERT', 'control-alert'), ('MENU', 'control-other'),
                ('ENTRY', 'control-other'), ('LINK', 'control-link'), ('IMAGE', 'control-image'),
                ('timeout', 'deadline'), ('late-window', 'deadline'), ('confirm', 'confirm'), ('other', 'other')):
            reader = object.__new__(native.Native)
            reader.atspi = Mock(Role=roles, StateType=states)
            reader.app, reader.toolbar, reader.session, reader.bus = app, Mock(), Mock(), Mock()
            reader.toolbar.client.deadline = 40
            if case == 'role-binding':
                reader.atspi.Role = IntEnum('Role', {r.name: r.value for r in roles if r != roles.FILLER})
            if case == 'state-binding':
                reader.atspi.StateType = IntEnum('State', {s.name: s.value for s in states if s != states.STALE})
            failures = {'owner': browser.PromptSampleFailure('owner'), 'owner-denied': browser.BrowserFailure('private')}
            reader.owners = Mock(side_effect=[None, failures.get(case)])
            kinds = {frame: roles.FRAME, alert: roles.ALERT, group: roles.PANEL, close: roles.PUSH_BUTTON,
                     label: roles.STATIC if case == 'automation' else roles.LABEL, extra: roles.LABEL}
            tree = {app: [frame], frame: [alert], alert: [group], group: [close, label]}
            parents = {alert: frame, group: alert, label: group, close: group, extra: group}
            names = {alert: 'Infobar' if case == 'automation' else 'Infobar Container', group: '',
                     label: automation if case == 'automation' else exact, close: 'Close', extra: automation}
            if case in ('mixed', 'duplicate', 'two-close'):
                tree[group].insert(0, extra)
                if case == 'duplicate':
                    names[extra] = exact
                if case == 'two-close':
                    names[extra], kinds[extra] = 'Close', roles.PUSH_BUTTON
            if case in ('DOCUMENT_WEB', 'ALERT', 'MENU', 'ENTRY', 'LINK', 'IMAGE'):
                kinds[label] = roles[case]
            if case in ('label-child', 'button-child'):
                tree[label if case == 'label-child' else close] = [extra]
            if case == 'empty':
                tree[alert] = []
            if case == 'missing':
                tree[group] = [close]
            if case == 'truncated':
                names[label] = exact[:-1]
            if case == 'suffix':
                names[label] += ' '
            if case == 'named-group':
                names[group] = 'Unrelated'
            if case == 'wrong-close':
                names[close] = 'Allow'
            if case == 'detached':
                parents[alert] = app
            if case == 'reparented':
                parents[label] = alert
            if case == 'foreign':
                tree[group] = [(':1.8', '/label')]
            if case == 'repeat':
                tree[group] = [alert]
            if case == 'width':
                tree[alert] = [(':1.7', '/child' + str(i)) for i in range(12)]
            if case == 'depth':
                kinds[label] = kinds[extra] = roles.GROUPING
                names[label] = names[extra] = ''
                tree[label], tree[extra], parents[extra] = [extra], [close], label

            def accessible(node, method, *args, **kwargs):
                if node == label:
                    if (case, method) in (('role-denied', 'GetRole'), ('state-denied', 'GetState'),
                                          ('parent-denied', 'Get')):
                        raise browser.PromptSampleFailure('private')
                    if case == 'bad-role' and method == 'GetRole':
                        return True
                if method == 'GetRole':
                    return int(kinds[node])
                if method == 'GetState':
                    if node == close:
                        return [{'focused': 30, 'pressed': 534}.get(case, 22), 0]
                    if node == label:
                        if case in ('invalid', 'stale'):
                            return [6 | (1 << states[case.upper()]), 0]
                        if case == 'invisible':
                            return [2, 0]
                        if case in ('popup', 'busy', 'clipped'):
                            bit = {'popup': states.HAS_POPUP, 'busy': states.BUSY, 'clipped': states.TRUNCATED}[case]
                            return [6 | (1 << bit), 0]
                        return {'hidden': [4, 0], 'defunct': [70, 0], 'bad-state': [6, False],
                                'focusable-label': [22, 0], 'editable': [262, 0], 'modal': [38, 0]}.get(case, [6, 0])
                    return [6, 0]
                field = args[1][1][1]
                if field == 'Parent':
                    return parents[node]
                if node == label and case in ('timeout', 'name-failure'):
                    raise browser.PromptSampleFailure('deadline' if case == 'timeout' else 'private')
                if node == label and case == 'bad-name':
                    return None
                return names[node]

            def children(node, *args, **kwargs):
                if node == label and case == 'children-denied':
                    raise browser.PromptSampleFailure('children')
                if node == label and case == 'structure':
                    return None
                return tree.get(node, [])

            reader.bus.accessible.side_effect = accessible
            reader.bus.children.side_effect = children
            document = Mock()
            marker = {'deadline': 'native-initial-deadline', 'confirm': 'native-initial-state-other-alert-visible',
                      'other': 'native-traverse-state-other-alert-visible'}.get(reason, 'native-initial-infobar-' + reason)
            with (self.subTest(case=case), patch.object(native, 'Native', return_value=reader),
                  patch.object(native.time, 'monotonic', return_value=10) as clock,
                  patch.object(browser, 'focused_window') as focus,
                  patch.object(native, 'press') as press, self.assertRaises(browser.BrowserFailure) as refusal):
                def window(toolbar):
                    if toolbar is not reader.toolbar:
                        self.assertEqual(toolbar.client.deadline, 13)
                        if case == 'late-window':
                            clock.return_value = 13
                        if case == 'window-denied':
                            raise browser.BrowserFailure('private')
                        if case == 'window':
                            return 2
                    return 1
                focus.side_effect = window
                if case in ('confirm', 'other'):
                    reader.read(initial=case == 'confirm', confirming=case == 'confirm')
                else:
                    native.invoke(reader.toolbar, document)
            self.assertEqual(str(refusal.exception), marker, case)
            self.assertIn(marker, browser.FAILURE_STAGES)
            self.assertLess(len(marker), 64)
            with patch.object(review, 'read', return_value=(marker + '\n').encode()):
                self.assertEqual(review.failure_boundary(Path('.'), ValueError()), marker)
            if case in ('testing', 'automation', 'window-denied', 'owner-denied'):
                self.assertEqual(reader.owners.call_count, 2)
                self.assertEqual(focus.call_count, 1 if case == 'owner-denied' else 2)
            if case == 'state-binding':
                self.assertEqual(reader.bus.method_calls[-1].args[0], alert)
                self.assertNotIn(alert, [call.args[0] for call in reader.bus.children.call_args_list])
            if reason.startswith(('control-', 'child-', 'label-')):
                # The first failing observation must be the final read.
                refused = (group if case == 'role-binding' else extra if case == 'two-close' else
                           close if case in ('focused', 'pressed', 'wrong-close', 'button-child') else label)
                reads = []
                for method, args, _ in reader.bus.method_calls:
                    if args[0] != refused:
                        continue
                    if method == 'accessible':
                        method = args[3][1][1] if args[1] == 'Get' else args[1]
                    reads.append(method)
                expected = ['GetRole']
                if reason in ('control-active', 'control-focusable', 'control-link') or reason.endswith(('-children', '-close')):
                    expected.append('GetState')
                if reason.endswith(('-children', '-close', '-link')):
                    expected.extend(['Parent', 'children'])
                if reason.endswith(('-close', '-link')):
                    expected.append('Name')
                if reason.startswith('label-'):
                    expected = ['GetRole', 'GetState']
                    if case in ('parent-denied', 'children-denied', 'structure', 'bad-name', 'name-failure'):
                        expected.append('Parent')
                    if case in ('children-denied', 'structure', 'bad-name', 'name-failure'):
                        expected.append('children')
                    if case in ('bad-name', 'name-failure'):
                        expected.append('Name')
                self.assertEqual(reads, expected)
                self.assertEqual(reader.bus.method_calls[-1].args[0], refused)
                self.assertEqual(reader.owners.call_count, 1)
                self.assertEqual(focus.call_count, 1)
            if case in ('other', 'confirm', 'detached'):
                self.assertNotIn(alert, [call.args[0] for call in reader.bus.children.call_args_list])
            if case in ('DOCUMENT_WEB', 'ALERT', 'MENU', 'ENTRY', 'hidden', 'editable', 'modal', 'defunct'):
                self.assertNotIn(label, [call.args[0] for call in reader.bus.children.call_args_list])
                self.assertNotIn('Get', [call.args[1] for call in reader.bus.accessible.call_args_list
                                         if call.args[0] == label])
            self.assertTrue(all(call.args[0][0] == app[0] for call in reader.bus.accessible.call_args_list))
            document.prove.assert_not_called()
            press.assert_not_called()

    def test_testing_notice_never_becomes_a_target_and_must_survive_each_confirmation(self):
        roles = IntEnum('Role', 'FRAME ALERT PANEL GROUPING FILLER LABEL STATIC PUSH_BUTTON DOCUMENT_WEB MENU '
                        'LINK TOOL_BAR DIALOG MENU_ITEM')
        states = IntEnum('State', 'SHOWING VISIBLE FOCUSED FOCUSABLE MODAL DEFUNCT ACTIVE EDITABLE PRESSED CHECKED '
                         'EXPANDED SELECTED INVALID BUSY HAS_POPUP STALE TRUNCATED ARMED ENABLED SENSITIVE')
        app, frame, doc, bar, extensions, menu, action, alert, group, label, close, link, other = [
            (':1.7', '/' + part) for part in 'root frame doc bar extensions menu action alert group label close link other'.split()]
        leaf, replacement = (':1.7', '/leaf'), (':1.7', '/replacement')
        accessible_name = browser.ACCESSIBLE
        passive = [accessible_name, 'org.a11y.atspi.Component', 'org.a11y.atspi.Collection']
        inventories = {
            'leaf-empty': [], 'leaf-missing': passive[1:], 'leaf-long': [*passive, accessible_name],
            'leaf-duplicate': [accessible_name, accessible_name], 'leaf-tuple': tuple(passive),
            'leaf-malformed': [accessible_name, 1], 'leaf-unknown': [accessible_name, 'unknown'],
            **{'leaf-' + role: [accessible_name, 'org.a11y.atspi.' + role]
               for role in ('Action', 'Text', 'EditableText')},
        }
        for case, when, reason in (
                ('stable', 0, None), ('no-close', 1, None), ('absent', 1, None),
                ('leaf-panel', 1, None), ('leaf-grouping', 1, None), ('leaf-filler', 1, None),
                ('leaf-parent', 1, 'infobar-ownership'), ('leaf-branch', 1, 'infobar-leaf-branch'),
                ('leaf-ancestor', 1, 'infobar-leaf-branch'), ('leaf-name', 1, 'infobar-leaf-name'),
                ('leaf-double', 1, 'infobar-leaf-repeat'), ('leaf-hidden', 1, 'infobar-group-not-visible'),
                ('leaf-label', 1, 'infobar-label-not-showing'), ('leaf-button', 1, 'infobar-close-not-showing'),
                ('leaf-no-notice', 1, 'infobar-missing'), ('leaf-no-link', 1, 'infobar-testing'),
                ('leaf-no-state', 1, 'infobar-group-state-read'), ('leaf-bad-state', 1, 'infobar-group-state-malformed'),
                ('leaf-denied', 1, 'infobar-leaf-interfaces-read'), ('leaf-late', 1, 'deadline'),
                *((case, 1, 'infobar-leaf-interfaces-invalid') for case in inventories),
                *((('leaf-' + flag), 1, 'infobar-group-' + flag.lower())
                  for flag in ('STALE', 'INVALID', 'DEFUNCT', 'BUSY', 'TRUNCATED')),
                ('leaf-FOCUSABLE', 1, 'infobar-control-focusable'),
                *(('leaf-' + flag, 1, 'infobar-control-active') for flag in
                  ('MODAL', 'FOCUSED', 'EDITABLE', 'ACTIVE', 'PRESSED', 'CHECKED', 'EXPANDED',
                   'SELECTED', 'HAS_POPUP', 'ARMED')),
                *(('leaf-gone', n, 'infobar-changed') for n in range(2, 7)),
                ('leaf-substitute', 2, 'infobar-changed'), ('leaf-reorder', 2, 'infobar-changed'),
                ('leaf-showing', 2, 'infobar-changed'), ('leaf-role', 2, 'infobar-changed'),
                ('leaf-moved', 2, 'infobar-changed'), ('leaf-denied', 6, 'infobar-changed'),
                ('link-denied', 1, 'infobar-link-state-read'),
                *(('link-denied', sample_number, 'infobar-changed') for sample_number in range(2, 7)),
                ('automation', 1, 'infobar-automation'), ('wrong-link', 1, 'infobar-control-link'),
                ('two-links', 1, 'infobar-control-link'), ('link-child', 1, 'infobar-control-link-children'),
                ('reuse', 1, 'repeat'), ('second-alert', 1, 'state-other-alert-visible'),
                ('wrong-link', 2, 'infobar-changed'), ('missing', 2, 'infobar-changed'),
                ('appeared', 2, 'state-other-alert-visible'), ('new-link', 2, 'infobar-changed'),
                ('wrong-parent', 2, 'infobar-changed'), ('move', 2, 'infobar-changed'),
                ('order', 2, 'infobar-changed'), ('role', 2, 'infobar-changed'),
                ('wrapper', 2, 'infobar-changed'), ('label', 2, 'infobar-changed'),
                ('flags', 2, 'infobar-changed'), ('hidden', 2, 'infobar-changed'),
                ('missing', 3, 'infobar-changed'), ('transfer', 3, 'infobar-changed'),
                ('order', 4, 'infobar-changed'),
                ('missing', 5, 'infobar-changed'), ('wrong-link', 6, 'infobar-changed'),
                *((flag, 2, 'infobar-changed') for flag in
                  ('FOCUSED', 'SELECTED', 'ACTIVE', 'EDITABLE', 'ARMED', 'EXPANDED'))):
            reader = object.__new__(native.Native)
            reader.atspi = Mock(Role=roles, StateType=states)
            reader.app, reader.toolbar, reader.session, reader.bus = app, Mock(), Mock(), Mock()
            reader.toolbar.client.deadline = 100
            reader.owners = Mock()
            kinds = {frame: roles.FRAME, doc: roles.DOCUMENT_WEB, bar: roles.TOOL_BAR, extensions: roles.PUSH_BUTTON,
                     menu: roles.DIALOG, action: roles.MENU_ITEM, alert: roles.ALERT, group: roles.PANEL,
                     label: roles.STATIC, close: roles.PUSH_BUTTON, link: roles.LINK, other: roles.LINK}
            parents = {alert: frame, group: alert, label: group, link: group, close: group, other: group, menu: frame}
            names = {doc: page.TITLE, extensions: 'Extensions', menu: 'Extensions', action: 'Kareero Companion',
                     alert: 'Infobar Container', group: 'Infobar', label: native.TESTING_NOTICE, close: 'Close',
                     link: 'Download Chrome', other: 'Download Chrome'}
            tree = {app: [frame], frame: [alert, doc, bar], alert: [group], group: [label, link, close],
                    bar: [extensions], menu: [action]}
            sample = 0
            interface_reads = []
            if case.startswith('leaf-'):
                tree[group].append(leaf)
                for node in (leaf, replacement):
                    kinds[node], parents[node], names[node] = roles.PANEL, group, ''
            if case in ('appeared', 'absent'):
                tree[frame].remove(alert)

            def children(node, maximum, **kwargs):
                nonlocal sample
                if node == app:
                    sample += 1
                    if sample == 5:
                        tree[frame].append(menu)
                    if sample == when:
                        if case == 'leaf-gone':
                            tree[group].remove(leaf)
                        elif case == 'leaf-substitute':
                            tree[group][-1] = replacement
                        elif case == 'leaf-moved':
                            tree[group].remove(leaf)
                            tree[alert].append(leaf)
                            parents[leaf] = alert
                        elif case == 'leaf-double':
                            tree[group].append(replacement)
                        elif case == 'leaf-branch':
                            tree[leaf] = [replacement]
                        elif case == 'leaf-name':
                            names[leaf] = 'Infobar'
                        elif case == 'leaf-parent':
                            parents[leaf] = alert
                        elif case in ('leaf-role', 'leaf-filler'):
                            kinds[leaf] = roles.FILLER
                        elif case == 'leaf-grouping':
                            kinds[leaf] = roles.GROUPING
                        elif case == 'leaf-label':
                            kinds[leaf] = roles.STATIC
                        elif case == 'leaf-button':
                            kinds[leaf] = roles.PUSH_BUTTON
                        elif case == 'leaf-no-notice':
                            tree[group].remove(label)
                        elif case == 'leaf-no-link':
                            tree[group].remove(link)
                        elif case == 'appeared':
                            tree[frame].insert(0, alert)
                        elif case == 'missing':
                            tree[frame].remove(alert)
                        elif case == 'transfer':
                            tree[frame][0] = link
                            kinds[link] = roles.DOCUMENT_WEB
                        elif case == 'no-close':
                            tree[group].remove(close)
                        elif case == 'wrong-link':
                            names[link] += ' '
                        elif case == 'automation':
                            names[label] = native.AUTOMATION_NOTICE
                        elif case == 'two-links':
                            tree[group].append(other)
                        elif case == 'link-child':
                            tree[link] = [other]
                        elif case == 'reuse':
                            tree[bar].append(link)
                        elif case == 'second-alert':
                            kinds[other] = roles.ALERT
                            tree[frame].append(other)
                        elif case == 'new-link':
                            tree[group][1] = other
                        elif case == 'wrong-parent':
                            parents[link] = alert
                        elif case == 'move':
                            parents[link] = alert
                            tree[group].remove(link)
                            tree[alert].append(link)
                        elif case == 'order':
                            tree[group].reverse()
                        elif case == 'role':
                            kinds[label] = roles.LABEL
                        elif case == 'wrapper':
                            names[alert] = 'Infobar'
                        elif case == 'label':
                            names[label] += ' '
                return tree.get(node, [])

            def accessible(node, method, answer, params=None, *args, **kwargs):
                if method == 'GetInterfaces':
                    interface_reads.append((sample, node, answer))
                    if sample == when and case == 'leaf-denied':
                        raise browser.PromptSampleFailure('tree')
                    if case == 'leaf-late':
                        reader.bus.deadline = 10
                    if sample == when and case == 'leaf-reorder':
                        return passive[::-1]
                    if case == 'leaf-filler':
                        return [accessible_name]
                    return inventories.get(case, passive)
                if method == 'GetRole':
                    return int(kinds[node])
                if method == 'GetState':
                    flags = {states.SHOWING, states.VISIBLE, states.ENABLED, states.SENSITIVE}
                    if node == group and case == 'leaf-ancestor':
                        flags.remove(states.SHOWING)
                    if node in (leaf, replacement):
                        if case != 'leaf-showing' or sample != when:
                            flags.remove(states.SHOWING)
                        if case == 'leaf-no-state':
                            raise browser.PromptSampleFailure('state-read')
                        if case == 'leaf-bad-state':
                            return [True, 0]
                        if case == 'leaf-hidden':
                            flags.remove(states.VISIBLE)
                        if case[5:] in states.__members__:
                            flags.add(states[case[5:]])
                    if node == (doc if sample <= 2 else extensions if sample <= 4 else action):
                        flags.add(states.FOCUSED)
                    if node in (link, other, close):
                        flags.add(states.FOCUSABLE)
                    if sample == when and node == link:
                        if case == 'link-denied':
                            raise browser.PromptSampleFailure('state-read')
                        if case in states.__members__:
                            flags.add(states[case])
                        if case == 'flags':
                            flags.remove(states.FOCUSABLE)
                        if case == 'hidden':
                            flags.remove(states.SHOWING)
                    return [sum(1 << flag for flag in flags), 0]
                if method == 'GetAttributeValue' and node == doc:
                    return page.TITLE if params[1][0] == 'Title' else page.ADDRESS
                if method == 'GetExtents' and node in (doc, extensions, action):
                    return (1, 1, 10, 10)
                self.assertEqual(method, 'Get')
                self.assertIn(params[1][1], ('Parent', 'Name'))
                return parents[node] if params[1][1] == 'Parent' else names[node]

            reader.bus.accessible.side_effect = accessible
            reader.bus.children.side_effect = children
            with (self.subTest(case=case, when=when), patch.object(native, 'Native', return_value=reader),
                  patch.object(native.time, 'monotonic', return_value=10), patch.object(native.time, 'sleep'),
                  patch.object(native, 'released'), patch.object(browser, 'focused_window', return_value=1),
                  patch.object(browser, 'desktop_command', return_value=b'') as command,
                  patch.object(native, 'next_step', wraps=native.next_step) as step):
                if reason:
                    with self.assertRaises(browser.BrowserFailure) as refusal:
                        native.invoke(reader.toolbar, Mock())
                    marker = native.stage(when >= 5, when <= 2) + reason
                    self.assertEqual(str(refusal.exception), marker)
                    self.assertIn(marker, review.CHECKPOINTS)
                    self.assertEqual(sample, when)
                    if case == 'link-denied':
                        self.assertEqual(reader.bus.method_calls[-1].args[:2], (link, 'GetState'))
                else:
                    native.invoke(reader.toolbar, Mock())
                    self.assertEqual(sample, 6)
                keys = ['alt+shift+t', 'Return', 'Return']
                self.assertEqual([call.args[0][-1] for call in command.call_args_list],
                                 keys[:(when - 1) // 2] if reason else keys)
                if not case.startswith('leaf-'):
                    self.assertFalse(interface_reads)
                elif not reason:
                    self.assertEqual(interface_reads, [(n, leaf, '(as)') for n in range(1, 7)])
                elif when == 1 and case not in inventories and case not in (
                        'leaf-denied', 'leaf-late', 'leaf-no-notice', 'leaf-no-link', 'leaf-double'):
                    self.assertFalse(interface_reads)
                if case in inventories or case in ('leaf-denied', 'leaf-late'):
                    self.assertEqual(reader.bus.method_calls[-1].args[:2], (leaf, 'GetInterfaces'))
                for call in step.call_args_list:
                    self.assertTrue(all(row['identity'] in (doc, extensions, action) for row in call.args[0]))

    def test_no_native_input_after_competing_or_exhausted_sample(self):
        toolbar = Mock()
        toolbar.client.deadline = 100
        start = ('toolbar', {'identity': 1}, 'window')
        other = ('advance', {'identity': 2}, 'window')
        exhausted = [item for i in range(native.LIMIT) for item in
                     [('toolbar' if i == 0 else 'advance', {'identity': i}, 'window')] * 2]
        for samples, reason, keys in (
                ([start, other], 'initial-changed', []),
                ([start, start, start], 'traverse-revisited', ['alt+shift+t']),
                ([start, start, other, start], 'traverse-changed', ['alt+shift+t']),
                (exhausted, 'traverse-exhausted', ['alt+shift+t'] + ['Tab'] * (native.LIMIT - 2))):
            with (self.subTest(reason=reason), patch.object(native, 'Native') as reader,
                  patch.object(native.time, 'monotonic', return_value=0), patch.object(native.time, 'sleep'),
                  patch.object(native, 'released'), patch.object(browser, 'focused_window', return_value='window'),
                  patch.object(browser, 'desktop_command', return_value=b'') as command):
                reader.return_value.read.side_effect = samples
                with self.assertRaises(browser.BrowserFailure) as refusal:
                    native.invoke(toolbar, Mock())
                self.assertEqual(str(refusal.exception), 'native-' + reason)
                self.assertEqual([call.args[0][-1] for call in command.call_args_list], keys)
                toolbar.targets.arm_open.assert_not_called()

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
        menu = action | dict(menu=False, toolbar=True, name='Extensions')
        for rows, opened, reason in (([menu, menu | dict(focus=False)], False, 'traverse-menu-identity'),
                                     ([action, action | dict(focus=False)], True, 'menu-action-identity')):
            with self.assertRaises(browser.BrowserFailure) as refusal:
                native.next_step(rows, opened)
            self.assertEqual(str(refusal.exception), 'native-' + reason)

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
