"""One fixed document fulfilled over the isolated browser pipe, without a network fallback."""
import base64
import time

import browser
from browser import require
from receipt_frames import ORIGIN

ADDRESS = ORIGIN + '/kareero-fixture/00000000-0000-4000-8000-000000000042/apply'
TITLE = 'Fictional application'
BODY = ('<!doctype html><html lang="en"><meta charset="utf-8"><title>' + TITLE +
        '</title><link rel="icon" href="data:,"><body>Fictional position</body></html>').encode('ascii')
POLICY = "default-src 'none'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


class ApplicationTargets(browser.Targets):
    """Keep the original page key through exactly one approved navigation."""
    def __init__(self):
        super().__init__('full')
        self.application = False
        self.intercepted = False
        self.original_worker = None
        self.original_context = None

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
        if method == 'Target.targetDestroyed' and self.original_worker:
            require(params.get('targetId') != self.original_worker)
        super().event(method, params)
        require(not self.invalid)

    def verify(self, targets, *, popup_allowed):
        seen = super().verify(targets, popup_allowed=popup_allowed)
        if self.original_worker:
            require(seen.get('worker') == self.original_worker and self.blank_context == self.original_context)
        return seen


def response(params, frame):
    request = params.get('request')
    require(type(request) is dict and request.get('method') == 'GET' and request.get('url') == ADDRESS
            and not request.get('hasPostData') and 'postData' not in request and 'urlFragment' not in request
            and params.get('resourceType') == 'Document' and params.get('frameId') == frame
            and not {'redirectedRequestId', 'responseStatusCode', 'responseErrorReason'}.intersection(params)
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
        self.loader = self.committed = None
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

    def observe(self, event):
        method, params = event['method'], event.get('params', {})
        if method.startswith('Fetch.'):
            # No request other than the one paused inside navigate may be answered.
            raise browser.BrowserFailure('fixture-network')
        if method == 'Target.detachedFromTarget':
            require(params.get('sessionId') != self.session)
        if event.get('sessionId') != self.session:
            return
        if method == 'Page.frameNavigated':
            frame = params['frame']
            require(self.targets.intercepted and self.committed is None and frame['id'] == self.frame
                    and frame['url'] == ADDRESS and not frame.get('parentId') and not frame.get('unreachableUrl')
                    and not frame.get('urlFragment') and frame['securityOrigin'] == ORIGIN)
            self.committed = frame['loaderId']
        require(method not in ('Page.frameAttached', 'Page.frameDetached', 'Page.navigatedWithinDocument',
                               'Page.javascriptDialogOpening', 'Inspector.detached', 'Inspector.targetCrashed'))

    def navigate(self):
        require(not self.targets.intercepted and not self.loader)
        self.call('Page.enable')
        self.call('Fetch.enable', {'patterns': [{'urlPattern': '*', 'requestStage': 'Request'}]})
        client = self.client
        end = min(client.deadline, time.monotonic() + 5)
        navigation = client.send('Page.navigate', {'url': ADDRESS, 'frameId': self.frame}, self.session, end)
        pending = {navigation}
        while pending:
            require(time.monotonic() < end)
            event = client.message(end)
            if 'id' in event:
                number = event['id']
                require(number in pending)
                result = browser.read_reply(event, number, self.session)
                if number == navigation:
                    require(self.targets.intercepted and not result.get('errorText') and not result.get('isDownload')
                            and result['frameId'] == self.frame and self.targets.valid_identity(result.get('loaderId'))
                            and result['loaderId'] != self.original)
                    self.loader = result['loaderId']
                else:
                    require(result == {})
                pending.remove(number)
            elif event['method'] == 'Fetch.requestPaused':
                require(event.get('sessionId') == self.session and not self.targets.intercepted)
                payload = response(event['params'], self.frame)
                self.targets.intercepted = True
                pending.add(client.send('Fetch.fulfillRequest', payload, self.session, end))
            else:
                self.observe(event)
                self.targets.event(event['method'], event.get('params', {}))
        require(time.monotonic() < end and self.targets.intercepted and self.loader)
        with browser.boundary('fixture-loaded'):
            require(browser.wait_for(self.loaded, end, 3))
            result = self.call('Page.getResourceContent', {'frameId': self.frame, 'url': ADDRESS})
            require(result.get('base64Encoded') is False and result.get('content') == BODY.decode('ascii'))
            self.prove(access=False)

    def loaded(self):
        infos = self.client.request('Target.getTargets')['targetInfos']
        self.targets.verify(infos, popup_allowed=False)
        return self.targets.application and self.committed == self.loader and any(
            t['targetId'] == self.targets.blank and t.get('title') == TITLE for t in infos)

    def prove(self, *, access):
        with browser.boundary('fixture-identity'):
            toolbar = self.toolbar
            require(self.targets.application and self.committed == self.loader and
                    self.tree(ADDRESS) == (self.frame, self.loader))
            with toolbar.worker(expected=self.targets.original_worker) as session:
                facts = browser.evaluate(self.client, session, """(async () => {
                  const tabs = await chrome.tabs.query({});
                  const permissions = await chrome.permissions.getAll();
                  const host = await chrome.windows.getLastFocused();
                  return [tabs.map(t => [t.id,t.windowId,t.active,t.incognito,t.status,t.url === ADDRESS,
                    !!t.pendingUrl,!!t.discarded]), host.id,host.type,host.incognito,
                    permissions.origins || [],permissions.permissions.includes('webRequest'),
                    await chrome.permissions.contains({permissions:['webRequest']})];
                })()""".replace('ADDRESS', repr(ADDRESS)))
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
            row[3] is False and row[4] == 'complete' and row[5] is access and row[6] is row[7] is False)
