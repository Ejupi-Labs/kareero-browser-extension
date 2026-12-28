"""One fixed document fulfilled over the isolated browser pipe, without a network fallback."""
import base64
import math
import re
import time

import browser
from browser import require
from receipt_frames import ORIGIN

ADDRESS = ORIGIN + '/kareero-fixture/00000000-0000-4000-8000-000000000042/apply'
TITLE = 'Fictional application'
BODY = ('<!doctype html><html lang="en"><meta charset="utf-8"><title>' + TITLE +
        '</title><link rel="icon" href="data:image/png;base64,'
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
        '"><body>Fictional position</body></html>').encode('ascii')
POLICY = "default-src 'none'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
EMBEDDED_PNG = BODY.split(b'<link rel="icon" href="', 1)[1].split(b'"', 1)[0].decode('ascii')

# Distinguish withheld access from disclosure of any other address. Never
# invoke an accessor or send its value out of the extension worker.
TAB_FACTS = """(async () => {
  function address(t) {
    const field = Object.getOwnPropertyDescriptor(t, 'url');
    if (!field) return 'url' in t ? 'invalid' : 'absent';
    return Object.hasOwn(field, 'value') && field.value === ADDRESS ? 'exact' : 'invalid';
  }
  const tabs = await chrome.tabs.query({});
  const rows = tabs.map(t => [t.id,t.windowId,t.active,t.incognito,t.status,address(t),
    !!t.pendingUrl,!!t.discarded]);
  const permissions = await chrome.permissions.getAll();
  const host = await chrome.windows.getLastFocused();
  return [rows,host.id,host.type,host.incognito,
    permissions.origins || [],permissions.permissions.includes('webRequest'),
    await chrome.permissions.contains({permissions:['webRequest']})];
})()""".replace('ADDRESS', repr(ADDRESS))


class ApplicationTargets(browser.Targets):
    """Keep the original page key through exactly one approved navigation."""
    def __init__(self):
        super().__init__('full')
        self.application = False
        self.intercepted = False
        self.original_worker = None
        self.original_context = None
        self.observing_navigation = False

    def rejected_target(self, target):
        # Called only after the original guard has refused. Do not call kind()
        # again, mutate ownership, or expose any part of the observed target.
        if type(target) is not dict:
            return 'unknown'
        identifier, url = target.get('targetId'), target.get('url')
        if type(url) is not str:
            return 'missing'
        if not url:
            return 'empty'
        if identifier == self.blank:
            if target.get('type') != 'page':
                return 'page-type'
            if target.get('browserContextId') != self.original_context:
                return 'context'
            if target.get('canAccessOpener', False) is not False or {
                    'openerId', 'parentId', 'subtype', 'openerFrameId', 'parentFrameId'}.intersection(target):
                return 'ancestry'
            if url == 'about:blank':
                return 'rollback' if self.application else None
            if url != ADDRESS or not self.intercepted:
                return 'address'
        elif identifier == self.original_worker:
            if target.get('type') != 'service_worker' or url != self.worker_url:
                return 'worker-owner'
            if target.get('browserContextId', self.original_context) != self.original_context:
                return 'context'
        elif url == self.worker_url:
            return 'worker-owner'
        elif target.get('type') == 'page' and url in ('about:blank', ADDRESS):
            return 'page-owner'
        else:
            return 'unexpected'
        return None

    def rejected_inventory(self, infos):
        if type(infos) is not list or len(infos) > 3:
            return 'unexpected'
        seen = set()
        for target in infos:
            reason = self.rejected_target(target)
            if reason:
                return reason
            identifier = target['targetId']
            if identifier in seen:
                return 'duplicate'
            seen.add(identifier)
        if self.blank not in seen:
            return 'page-lost'
        return 'worker-lost' if self.original_worker not in seen else 'unknown'

    def kind(self, target):
        if self.original_context and target.get('targetId') == self.blank:
            require(target.get('type') == 'page' and target.get('browserContextId') == self.original_context
                    and target.get('canAccessOpener', False) is False
                    and not {'openerId', 'parentId', 'subtype', 'openerFrameId', 'parentFrameId'}.intersection(target))
            if target.get('url') == ADDRESS:
                require(self.intercepted)
                self.application = True
                return 'blank'
            require(not self.application)
        if self.original_worker and target.get('url') == self.worker_url:
            require(target.get('targetId') == self.original_worker)
        return super().kind(target)

    def event(self, method, params):
        try:
            if method == 'Target.targetDestroyed' and self.original_worker:
                require(params.get('targetId') != self.original_worker)
            super().event(method, params)
            require(not self.invalid)
        except browser.BrowserFailure as failure:
            if not self.observing_navigation or str(failure) in browser.FAILURE_STAGES:
                raise
            reason = None
            if method == 'Target.targetDestroyed':
                if params.get('targetId') == self.original_worker:
                    reason = 'worker-lost'
                elif params.get('targetId') == self.blank:
                    reason = 'page-lost'
            elif method in ('Target.targetCreated', 'Target.targetInfoChanged'):
                reason = self.rejected_target(params.get('targetInfo'))
            raise browser.BrowserFailure('fixture-event-' + (reason or 'unknown')) from None

    def verify(self, targets, *, popup_allowed):
        seen = super().verify(targets, popup_allowed=popup_allowed)
        if self.original_worker:
            require(seen.get('worker') == self.original_worker and self.blank_context == self.original_context)
        return seen


def check_get(request):
    require(type(request) is dict and request.get('method') == 'GET' and request.get('url') == ADDRESS
            and request.get('hasPostData', False) is False
            and not {'postData', 'postDataEntries', 'urlFragment'}.intersection(request))


def response(params, frame):
    check_get(params.get('request'))
    require(params.get('resourceType') == 'Document' and params.get('frameId') == frame
            and browser.Targets.valid_identity(params.get('networkId'))
            and not {'redirectedRequestId', 'responseStatusCode', 'responseErrorReason',
                     'responseStatusText', 'responseHeaders'}.intersection(params)
            and browser.Targets.valid_identity(params.get('requestId')))
    return {'requestId': params['requestId'], 'responseCode': 200, 'responseHeaders': [
        {'name': 'Content-Type', 'value': 'text/html;charset=UTF-8'},
        {'name': 'Content-Security-Policy', 'value': POLICY}],
        'body': base64.b64encode(BODY).decode('ascii')}


class Document:
    def __init__(self, toolbar):
        self.toolbar = toolbar
        self.client, self.targets = toolbar.client, toolbar.targets
        targets = self.targets
        known = toolbar.live_targets(popup_allowed=False)
        require(set(known) == {'blank', 'worker'} and targets.valid_identity(targets.blank_context))
        targets.original_worker = known['worker']
        targets.original_context = targets.blank_context
        self.session = toolbar.attach(known['blank'])
        self.frame, self.original = self.tree('about:blank')
        self.interception = None
        self.request_id = self.request_loader = None
        self.responded = self.finished = False
        self.chunks = set()
        self.loader = self.committed = None
        self.completed = self.stopped = self.readback = False
        self.missing = 'fixture-unresolved'
        self.client.observer = self.observe

    def call(self, method, params=None):
        return self.client.request(method, params, session=self.session)

    def tree(self, address):
        tree = self.call('Page.getFrameTree')['frameTree']
        frame = tree['frame']
        require(not tree.get('childFrames') and not frame.get('parentId') and frame['url'] == address
                and not frame.get('unreachableUrl') and not frame.get('urlFragment')
                and all(browser.Targets.valid_identity(frame.get(key)) for key in ('id', 'loaderId')))
        return frame['id'], frame['loaderId']

    def rejected_fetch(self, event):
        # Diagnostics only. A second pause is never answered, even for an icon.
        params = event.get('params')
        if event.get('method') != 'Fetch.requestPaused' or type(params) is not dict:
            return 'unknown'
        session, frame = event.get('sessionId'), params.get('frameId')
        if not all(browser.Targets.valid_identity(value) for value in (session, frame, params.get('requestId'))):
            return 'unknown'
        if session != self.session or frame != self.frame:
            return 'owner'
        if (self.interception is None or params['requestId'] == self.interception or
                {'redirectedRequestId', 'responseStatusCode', 'responseErrorReason',
                 'responseStatusText', 'responseHeaders'}.intersection(params)):
            return 'order'
        request, kind = params.get('request'), params.get('resourceType')
        if type(request) is not dict or not all(type(request.get(k)) is str and request[k] for k in ('url', 'method')):
            return 'unknown'
        if kind == 'Document':
            return 'document'
        if kind not in ('Stylesheet', 'Image', 'Media', 'Font', 'Script', 'TextTrack', 'XHR', 'Fetch',
                        'Prefetch', 'EventSource', 'WebSocket', 'Manifest', 'SignedExchange', 'Ping',
                        'CSPViolationReport', 'Preflight', 'FedCM', 'Other'):
            return 'unknown'
        if (request['method'] != 'GET' or request.get('hasPostData', False) is not False
                or {'postData', 'postDataEntries'}.intersection(request)):
            return 'payload'
        url = request['url']
        if 'urlFragment' in request or '#' in url:
            return 'fragment'
        if url == ORIGIN + '/favicon.ico':
            return 'favicon'
        if url == EMBEDDED_PNG:
            return 'embedded-png' if kind in ('Image', 'Other') else 'resource'
        if url.startswith('data:'):
            return 'data'
        if url == ADDRESS:
            return 'application'
        # Classify ordinary HTTPS authorities only. Do not repair ambiguous
        # input, follow a reference or retain any portion of the address.
        if url.startswith('https://') and '\\' not in url and url.isascii() and url.isprintable() and ' ' not in url:
            authority = url[8:].partition('/')[0].partition('?')[0]
            host, separator, port = authority.partition(':')
            if (0 < len(host) <= 253 and all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                                           for label in host.split('.'))
                    and (not separator or (port.isdecimal() and len(port) <= 5 and int(port) <= 65535))):
                if 'https://' + host.lower() == ORIGIN and (not separator or int(port) == 443):
                    return 'same-origin'
                return 'other-https'
        return 'resource'

    def network(self, event):
        method, params = event['method'], event['params']
        require(event.get('sessionId') == self.session)
        if method == 'Network.policyUpdated' and not params:
            return
        require(self.targets.observing_navigation and not self.finished)
        identifier = params.get('requestId')
        require(self.targets.valid_identity(identifier))
        if method == 'Network.requestWillBeSent':
            require(self.request_id is None and params['frameId'] == self.frame
                    and params['type'] == 'Document' and params['documentURL'] == ADDRESS
                    and 'redirectResponse' not in params and params.get('redirectHasExtraInfo', False) is False)
            check_get(params['request'])
            self.request_id = identifier
            self.request_loader = self.check_loader(params['loaderId'], None)
            return
        require(self.targets.intercepted and identifier == self.request_id)
        if method == 'Network.responseReceived':
            reply = params['response']
            require(not self.responded and params['frameId'] == self.frame and params['type'] == 'Document'
                    and params['loaderId'] == self.request_loader and reply['url'] == ADDRESS
                    and type(reply['status']) is int and reply['status'] == 200 and reply['mimeType'] == 'text/html'
                    and all(reply.get(flag, False) is False for flag in
                            ('fromDiskCache', 'fromServiceWorker', 'fromPrefetchCache')))
            self.responded = True
        elif method == 'Network.dataReceived':
            # Several chunks are possible. They cannot establish body equality.
            stamp, size, encoded = params['timestamp'], params['dataLength'], params['encodedDataLength']
            require(self.responded and 'data' not in params
                    and type(stamp) in (float, int) and math.isfinite(stamp) and stamp > 0
                    and type(size) is int and 0 <= size <= len(BODY) and type(encoded) is int and encoded >= 0
                    and len(self.chunks) <= len(BODY) and (stamp, size, encoded) not in self.chunks
                    and sum(item[1] for item in self.chunks) + size <= len(BODY))
            self.chunks.add((stamp, size, encoded))
        else:
            require(method == 'Network.loadingFinished' and self.responded
                    and (not self.chunks or sum(item[1] for item in self.chunks) == len(BODY)))
            self.finished = True

    def observe(self, event):
        method, params = event['method'], event.get('params', {})
        if method.startswith('Network.'):
            with browser.boundary('fixture-network'):
                self.network(event)
            return
        if method.startswith('Fetch.'):
            # No request other than the one paused inside navigate may be answered.
            raise browser.BrowserFailure('fixture-fetch-' + self.rejected_fetch(event))
        with browser.boundary('fixture-order'):
            if method == 'Target.detachedFromTarget':
                require(params.get('sessionId') != self.session)
            if event.get('sessionId') != self.session:
                require(self.readback or not method.startswith('Page.'))
                return
            if method == 'Page.frameNavigated':
                frame = params['frame']
                require(self.targets.intercepted and self.committed is None and frame['id'] == self.frame
                        and frame['url'] == ADDRESS and not frame.get('parentId') and not frame.get('unreachableUrl')
                        and not frame.get('urlFragment') and frame['securityOrigin'] == ORIGIN)
                self.committed = self.check_loader(frame.get('loaderId'), self.loader)
                self.check_loader(self.committed, self.request_loader)
            elif method == 'Page.frameStartedLoading':
                require(params['frameId'] == self.frame and self.committed is None)
            elif method == 'Page.loadEventFired':
                # This signal has no frame ID. Require the same page session,
                # its sole commit and the matching top-level stop as well.
                stamp = params.get('timestamp')
                require(self.committed and not self.completed and type(stamp) in (float, int)
                        and math.isfinite(stamp) and stamp > 0)
                self.completed = True
            elif method == 'Page.frameStoppedLoading':
                require(self.completed and not self.stopped and params['frameId'] == self.frame)
                self.stopped = True
            require(method not in ('Page.frameAttached', 'Page.frameDetached', 'Page.navigatedWithinDocument',
                                   'Page.javascriptDialogOpening', 'Inspector.detached', 'Inspector.targetCrashed'))

    def check_loader(self, loader, expected):
        with browser.boundary('fixture-loader'):
            require(self.targets.valid_identity(loader) and loader != self.original
                    and (expected is None or expected == loader))
            return loader

    def navigate(self):
        require(not self.targets.intercepted and not self.loader)
        self.call('Page.enable')
        with browser.boundary('fixture-network'):
            require(self.call('Network.enable') == {})
        self.call('Fetch.enable', {'patterns': [{'urlPattern': '*', 'requestStage': 'Request'}]})
        client = self.client
        self.targets.observing_navigation = True
        end = min(client.deadline, time.monotonic() + 5)
        navigation = client.send('Page.navigate', {'url': ADDRESS, 'frameId': self.frame}, self.session, end)
        pending = {navigation}
        payload = network_id = None
        # A navigation reply need not mean that Chrome has committed the
        # page. Spend the original polling budget observing that same pipe.
        poll_end = end
        while pending or not self.stopped or not self.finished:
            try:
                if time.monotonic() >= poll_end:
                    raise browser.ReplyFailure('timeout')
                event = client.message(poll_end)
                if time.monotonic() >= poll_end:
                    raise browser.ReplyFailure('timeout')
            except browser.ReplyFailure as failure:
                if failure.kind == 'timeout' and (not self.request_id or self.stopped and not self.finished):
                    raise browser.BrowserFailure('fixture-network') from None
                if failure.kind != 'timeout' or pending:
                    raise
                raise browser.BrowserFailure('fixture-commit' if not self.committed else 'fixture-completion') from None
            if 'id' in event:
                number = event['id']
                require(number in pending)
                result = browser.read_reply(event, number, self.session)
                if number == navigation:
                    with browser.boundary('fixture-order'):
                        require(self.targets.intercepted and not result.get('errorText')
                                and not result.get('isDownload') and result['frameId'] == self.frame)
                    self.loader = self.check_loader(result.get('loaderId'), self.committed)
                    self.check_loader(self.loader, self.request_loader)
                else:
                    require(result == {})
                pending.remove(number)
                if not pending:
                    poll_end = min(end, time.monotonic() + 3)
            elif event['method'] == 'Fetch.requestPaused':
                try:
                    require(event.get('sessionId') == self.session and self.interception is None)
                    require(type(event.get('params')) is dict)
                    payload = response(event['params'], self.frame)
                except browser.BrowserFailure:
                    raise browser.BrowserFailure('fixture-fetch-' + self.rejected_fetch(event)) from None
                self.interception = payload['requestId']
                network_id = event['params']['networkId']
            else:
                require(type(event['method']) is str and type(event.get('params', {})) is dict)
                self.observe(event)
                with browser.boundary('fixture-target'):
                    self.targets.event(event['method'], event.get('params', {}))
            if payload is not None and self.request_id is not None:
                with browser.boundary('fixture-network'):
                    require(network_id == self.request_id)
                self.targets.intercepted = True
                pending.add(client.send('Fetch.fulfillRequest', payload, self.session, end))
                payload = None
        require(time.monotonic() < end and self.targets.intercepted and self.loader)
        if not browser.wait_for(lambda: self.loaded(poll_end), poll_end, 3):
            raise browser.BrowserFailure(self.missing)
        self.targets.observing_navigation = False
        with browser.boundary('fixture-command'):
            require(time.monotonic() < end and not self.readback)
            result = client.request('Network.getResponseBody', {'requestId': self.request_id},
                                    session=self.session, absolute=end)
            require(time.monotonic() < end)
        with browser.boundary('fixture-encoding'):
            require(result.keys() == {'body', 'base64Encoded'} and result['base64Encoded'] is False
                    and type(result['body']) is str)
        with browser.boundary('fixture-bytes'):
            require(result['body'] == BODY.decode('ascii'))
        self.readback = True
        self.prove(access=False)

    def loaded(self, deadline):
        with browser.boundary('fixture-target-transport'):
            try:
                reply = self.client.request('Target.getTargets', absolute=deadline)
            except browser.ReplyFailure as failure:
                if failure.kind == 'timeout':
                    raise browser.BrowserFailure('fixture-target-timeout') from None
                raise
            except browser.CommandFailure:
                raise browser.BrowserFailure('fixture-target-command') from None
        with browser.boundary('fixture-inventory-unknown'):
            infos = reply['targetInfos']
            try:
                self.targets.verify(infos, popup_allowed=False)
            except browser.BrowserFailure as failure:
                if str(failure) in browser.FAILURE_STAGES:
                    raise
                raise browser.BrowserFailure('fixture-inventory-' + self.targets.rejected_inventory(infos)) from None
            tab = next(t for t in infos if t['targetId'] == self.targets.blank)
        if not self.targets.application:
            self.missing = 'fixture-unresolved'
        elif self.committed is None:
            self.missing = 'fixture-commit'
        elif tab.get('title') != TITLE:
            self.missing = 'fixture-title'
        elif not self.stopped:
            self.missing = 'fixture-completion'
        else:
            return True
        return False

    def prove(self, *, access):
        with browser.boundary('fixture-identity'):
            toolbar = self.toolbar
            require(self.targets.application and self.committed == self.loader and
                    self.tree(ADDRESS) == (self.frame, self.loader))
            with toolbar.worker(expected=self.targets.original_worker) as session:
                facts = browser.evaluate(self.client, session, TAB_FACTS)
            check_tab(facts, toolbar.tab, access)
            require(toolbar.live_targets().get('blank') == self.targets.blank)
        with browser.boundary('native-entry'):
            require(browser.markers(include_entry=True) == set())


def check_tab(facts, tab, access):
    require(type(facts) is list and len(facts) == 7 and facts[1] == tab[1] and type(facts[1]) is int
            and facts[2] == 'normal' and facts[3] is False and facts[4] == [] and facts[5] is facts[6] is False)
    rows = facts[0]
    require(type(rows) is list and len(rows) == 1 and type(rows[0]) is list and len(rows[0]) == 8)
    row = rows[0]
    require(tuple(row[:2]) == tab and all(type(value) is int for value in row[:2]) and row[2] is True and
            row[3] is False and row[4] == 'complete' and type(access) is bool
            and row[5] == ('exact' if access else 'absent') and row[6] is row[7] is False)
