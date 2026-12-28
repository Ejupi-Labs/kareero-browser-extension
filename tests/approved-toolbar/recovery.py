"""One foreground action visit. No consent prompt, navigation or page instrumentation."""
from contextlib import ExitStack, closing
from hashlib import sha256
import json
import base64
import os
import struct
import time

import browser
from browser import boundary, require
import frames
from frames import OPEN, STOP
import keyboard
import paint
import presentation

STAGES = ('browser-ready', 'initial', 'checking', 'dismissed', 'reopened', 'confirmed', 'ended', 'retired')
HELD = {'entered','hello'}
LIVE = HELD | {'probe','live'}
CLOSED = LIVE | {'closed'}


def witness(expected, wait=False):
    def observe():
        value = browser.markers(pending=wait, include_entry=True)
        require(value <= expected)
        return value == expected
    if wait:
        require(browser.wait_for(observe, time.monotonic()+3, 3))
    require(browser.markers(include_entry=True) == expected)


def live_probe():
    witness(HELD)
    with (browser.STATE/'probe').open('xb') as request:
        os.fchmod(request.fileno(),0o600)
        request.write(b'probe\n')
    witness(LIVE, True)


def require_action_view(toolbar):
    with boundary('popup-original-window'):
        window = toolbar.tab[1]
        require(type(window) is int and 0 <= window < 2**31)
        matches = browser.evaluate(toolbar.client, toolbar.popup_session, f"""(() => {{
          const views = chrome.extension.getViews({{type: 'popup', windowId: {window}}});
          return views.length === 1 && views[0] === window;
        }})()""")
        require(matches is True)


def clock():
    return time.monotonic_ns() // 1000


class Visit:
    def __init__(self, toolbar, appearance, folder):
        self.t, self.appearance, self.folder = toolbar, appearance, folder
        self.client, self.revision = toolbar.client, toolbar.revision
        self.deadline = self.client.deadline
        self.origin = clock()
        self.stages, self.records, self.keys = [], {}, []
        self.native = set()
        self.observed = {}
        self.owner = None
        self.targets = toolbar.live_targets(popup_allowed=False)
        require(set(self.targets) == {'worker','blank'})
        self.original = None

    def step(self, name):
        require(name == STAGES[len(self.stages)])
        self.stages.append(name)
        (self.folder/'status').write_text(name+'\n',encoding='ascii')

    def inventory(self, popup=True):
        expected = dict(self.targets)
        if popup:
            expected['popup'] = self.t.popup_id
        require(self.t.live_targets(popup_allowed=popup) == expected)

    def guard(self):
        with boundary('popup-grant'):
            self.inventory()
            self.t.guard_no_grant()
            self.inventory()
            witness(self.native)

    def await_state(self, label):
        rows, busy = frames.expected(self.revision,label)
        expected = [rows[3][2], 'true' if busy else 'false', 'false']
        def ready():
            value = browser.evaluate(self.client,self.t.popup_session,"""(() => {
              if (document.readyState!=='complete') return null;
              return [document.querySelector('#status').textContent,
                document.querySelector('#approved-read').getAttribute('aria-disabled'),
                document.querySelector('#stop').getAttribute('aria-disabled')];
            })()""")
            if value is None or value == expected:
                return value
            require(value in ([['Ending the browser session…','true','true']] if label == 'ended'
                              else [['','true','false']] if label in ('initial','reopened') else []))
            return None
        require(browser.wait_for(ready,self.deadline,5) == expected)
        self.label = label
        # The post-layout capture must describe a painted view of this same action.
        require(browser.evaluate(self.client,self.t.popup_session,
            'new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))') is True)

    def bind_popup(self, label, *, document=False):
        self.inventory(False)
        self.t.open()
        self.t.first_diagnostic = False
        self.await_state(label)
        self.inventory()
        self.window = browser.focused_window(self.t)
        raw = browser.evaluate(self.client,self.t.popup_session,frames.READ)
        self.owner = raw['active']
        self.epoch = raw['epoch']
        self.history = []
        self.handle = keyboard.attach(self.t, document=True) if document else keyboard.attach(self.t)
        if label == 'initial':
            self.original = (self.t.popup_id,self.t.frame_id,self.epoch)
        else:
            require(all(old != new for old,new in zip(self.original,(self.t.popup_id,self.t.frame_id,self.epoch))))
        self.guard()
        target = frames.FOCUS[label]
        route = ('', STOP) if label == 'reopened' and self.revision == 'changed' else ('',OPEN,STOP)
        require(self.owner in route and route.index(self.owner) <= route.index(target))
        return route, target

    def open(self, label):
        route, target = self.bind_popup(label)
        while self.owner != target:
            self.press('Tab',route[route.index(self.owner)+1])

    def probe(self):
        # This entry ends on the first observation, even on a full foreground
        # match. Do not normalize the user's actual starting focus with Tab.
        self.step('browser-ready')
        self.display = keyboard.Display()
        try:
            with boundary('first-action-status'):
                self.bind_popup('initial')
            with boundary('popup-owner'):
                require(not self.keys and not self.records and not self.native and not self.history)
                self.display.verify([], False)
                keyboard.confirm(self.t, self.handle, [])
            self.foreground(diagnostic=True)
            raise browser.BrowserFailure('screen-initial-verified')
        finally:
            self.display.close()

    def state(self, *, diagnostic=False):
        with boundary('popup-binding'):
            self.inventory()
            require(self.t.frame() == self.t.frame_id and browser.focused_window(self.t) == self.window)
            raw = browser.evaluate(self.client,self.t.popup_session,frames.READ)
            require(raw['epoch'] == self.epoch)
        with boundary('popup-content'):
            return frames.inspect(raw,self.revision,self.appearance,self.label,self.owner,diagnostic=diagnostic)

    def document_state(self):
        self.guard()
        require_action_view(self.t)
        with boundary('popup-binding'):
            require(self.label == 'initial' and self.owner in ('', OPEN))
            require((self.t.popup_id, self.t.frame(), self.epoch) == self.original)
            require(browser.focused_window(self.t) == self.window)
            raw = browser.evaluate(self.client, self.t.popup_session, frames.READ)
            require(raw['epoch'] == self.epoch)
        with boundary('popup-content'):
            data = frames.inspect(raw, self.revision, self.appearance, 'initial', self.owner,
                                  diagnostic=True, document=True)
        with boundary('popup-owner'):
            require(not self.keys and not self.records and not self.native and not self.history)
            self.display.verify([], False)
            keyboard.confirm(self.t, self.handle, [])
            witness(set())
        return data, raw

    def observe_document(self):
        # A physical comparison never authorizes input or completes the recovery visit.
        self.step('browser-ready')
        self.display = keyboard.Display()
        try:
            with boundary('popup-screen'), ExitStack() as samples:
                self.inventory(False)
                prior = presentation.baseline(self.t)
                damage = samples.enter_context(paint.observe(self.t, prior.client))
                with boundary('first-action-status'):
                    self.bind_popup('initial', document=True)
                damage.activity(self.epoch)
                data, initial = self.document_state()
                reference = presentation.embedded(self.t, prior)
                with boundary('popup-view-capture'):
                    reply = self.client.request('Page.captureScreenshot',
                        {'format':'png','fromSurface':True,'captureBeyondViewport':False},
                        session=self.t.popup_session, absolute=damage.deadline)
                    scale = frames.SCALE[self.appearance]
                    encoded = reply['data']
                    require(type(encoded) is str and 32 <= len(encoded) <= browser.FRAME_LIMIT)
                    actual = struct.unpack_from('>II',base64.b64decode(encoded[:32],validate=True),16)
                    frames.capture_size(actual, data['size'], scale)
                    edge, _ = frames.document_extent(data, scale)
                    frames.check(actual[1] == edge, 'popup-capture-edge')
                    raw = browser.checked_screenshot(encoded, actual)
                with boundary('popup-owner'):
                    require(self.document_state() == (data, initial))
                    presentation.embedded(self.t, prior, reference)
                # The reference read may itself repaint the client. No further
                # capture request can occur during the two physical observations.
                damage.settle(self.epoch)
                with boundary('popup-owner'):
                    require(self.document_state() == (data, initial))
                    native = presentation.embedded(self.t, prior, reference)
                damage.before()
                before = samples.enter_context(closing(frames.private_screen()))
                require(before.mode == 'RGB')
                damage.between()
                after = samples.enter_context(closing(frames.private_screen()))
                require(after.mode == 'RGB')
                with boundary('popup-owner'):
                    final = presentation.embedded(self.t, prior, native)
                    require(self.document_state() == (data, initial))
                damage.unchanged()
                with boundary('screenshot'):
                    reason, png = frames.document_pixels(raw, data, self.revision, self.appearance)
                    require(0 < len(png) <= browser.PNG_LIMIT)
                physical = frames.compare_display_pair(png, data, self.appearance, before, after,
                                                       client=native.bounds,
                                                       visibility=(native.require_clear, final.require_clear))
                frames.validate_display_pair(physical, native=True)
            return reason, data, png, physical
        finally:
            self.display.close()

    def foreground(self, *, diagnostic=False):
        self.guard()
        data = self.state(diagnostic=diagnostic)
        with boundary('popup-view-capture'):
            reply = self.client.request('Page.captureScreenshot',
                {'format':'png','fromSurface':False,'captureBeyondViewport':False},session=self.t.popup_session)
            scale = frames.SCALE[self.appearance]
            encoded = reply['data']
            require(type(encoded) is str and 32 <= len(encoded) <= browser.FRAME_LIMIT)
            actual = struct.unpack_from('>II',base64.b64decode(encoded[:32],validate=True),16)
            frames.capture_size(actual, data['size'], scale)
            raw = browser.checked_screenshot(encoded,actual)
        with boundary('screenshot'):
            png = frames.verify_pixels(raw,data,self.appearance,diagnostic=diagnostic)
        try:
            with boundary('popup-screen'):
                if diagnostic:
                    frames.observe_screen(png, data, self.appearance)
                else:
                    frames.observe_screen(png)
        finally:
            with boundary('popup-owner'):
                if diagnostic:
                    self.display.verify([], False)
                require(self.state(diagnostic=diagnostic) == data)
                keyboard.confirm(self.t,self.handle,self.history)
                witness(self.native)
        return data,png

    def capture(self):
        require(self.owner == frames.FOCUS[self.label])
        data,png = self.foreground()
        name = self.label
        record = {'display':data,'hash':sha256(png).hexdigest(),'keys':len(self.keys),'us':clock()-self.origin}
        require(name not in self.records)
        with (self.folder/(name+'.png')).open('xb') as file:
            file.write(png)
        self.records[name] = record
        self.step(name)

    def press(self, key, after):
        require(len(self.keys)<8)
        before = self.owner
        data,png = self.foreground()
        ending = key == 'Enter' and before == STOP
        if key == 'Escape':
            require(before == OPEN and self.label == 'checking' and after == '')
            # Release the observer first so it cannot keep the popup open.
            self.client.request('Target.detachFromTarget',{'sessionId':self.t.popup_session})
            self.inventory()
            frames.observe_screen(png)
        if ending:
            with boundary('native-live'):
                live_probe()
                self.native = LIVE
                self.observed['live'] = clock()-self.origin
                require(self.state() == data)
                keyboard.confirm(self.t,self.handle,self.history)
        with boundary('native-key'):
            require(browser.focused_window(self.t) == self.window)
            witness(self.native)
            start = clock()
            if key == 'Enter' and before == OPEN:
                self.deadline = min(self.deadline,start/1e6+40)
            require(start/1e6 + 2 < self.deadline)
            self.display.press(key,min(self.deadline,start/1e6+2))
            released = clock()
        if key == 'Escape':
            with boundary('popup-dismissal'):
                require(browser.wait_for(lambda:'popup' not in self.t.live_targets(),self.deadline,5))
                require(self.t.targets.destroyed_popup == self.t.popup_id)
                self.inventory(False)
                witness(HELD)
        else:
            self.owner = after
            self.history += keyboard.expected(key,before,after)
            if key == 'Enter':
                if ending:
                    with boundary('native-eof'):
                        witness(CLOSED,True)
                        self.native = CLOSED
                        tick = (browser.STATE/'closed').stat().st_mtime_ns
                        require(start*1000 <= tick <= time.monotonic_ns())
                        self.observed['eof'] = tick//1000-self.origin
                    self.await_state('ended')
                else:
                    with boundary('native-entry'):
                        witness(HELD,True)
                        self.native = HELD
                        self.observed['hello'] = clock()-self.origin
                    self.await_state('checking')
            with boundary('popup-edges'):
                self.state()
                keyboard.confirm(self.t,self.handle,self.history)
            self.guard()
        require(time.monotonic()<self.deadline)
        self.keys.append([key,before,after,start-self.origin,released-self.origin])

    def drive(self):
        self.step('browser-ready')
        self.display = keyboard.Display()
        try:
            with boundary('first-action-status'):
                self.open('initial')
            self.capture()
            self.press('Enter',OPEN)
            self.capture()
            self.press('Escape','')
            self.step('dismissed')
            with boundary('popup-recovery'):
                self.open('reopened')
            self.capture()
            with boundary('popup-ended'):
                self.press('Enter',STOP)
                self.confirmed = clock()-self.origin
                self.step('confirmed')
                self.deadline = self.client.deadline
                self.press('Reverse',OPEN)
                self.capture()
        finally:
            self.display.close()


    def report(self, reason):
        captured = list(self.records)
        count = self.records[captured[-1]]['keys'] if captured else 0
        native = None
        if reason is None:
            native = {**self.observed, 'entries':1, 'grants':0, 'messages':1}
        return {'native':native,'appearance':self.appearance,'revision':self.revision,'stages':self.stages,
                'frames':self.records,'keys':self.keys[:count], 'failure':reason,
                'complete':reason is None, 'confirmedUs':self.confirmed if 'confirmed' in self.stages else None}


def run(appearance,revision,folder):
    with boundary('admission'):
        require(revision in browser.REVISION and appearance in frames.SCALE)
        environment = browser.isolated_env()
        witness(set())
        profile = browser.PROFILE
        require(profile.resolve(strict=True) == profile and profile.stat().st_uid == os.geteuid()
                and {item.name for item in profile.iterdir()} == {'NativeMessagingHosts'})
    browser.launch_resources()
    browser.namespace_probe()
    browser.namespace_probe(combined=True)
    targets = browser.Targets('full')
    deadline = time.monotonic()+85
    with boundary('popup-preflight'):
        frames.preflight()
        display = keyboard.Display()
        try:
            display.verify([], False)
        finally:
            display.close()
    with boundary('startup'):
        require(time.monotonic() < deadline)
        pid,client = browser.launch(environment,targets,deadline,appearance)
    failure = document = None
    try:
        with boundary('browser-version'):
            require(browser.first_browser_reply(client,pid).get('product') == 'Chrome/159.0.8154.112')
        targets.startup_active = True
        with boundary('target-discovery'):
            client.request('Target.setDiscoverTargets',{'discover':True})
        browser.confirm_startup(client,targets)
        t = browser.Toolbar(client,targets,'full',revision,environment,pid)
        t.guard_no_grant()
        visit = Visit(t,appearance,folder)
        try:
            with boundary('protocol'):
                document = visit.observe_document()
                failure = document[0]
        except browser.BrowserFailure as error:
            failure = str(error) if str(error) in browser.FAILURE_STAGES else 'protocol'
    finally:
        with boundary('browser-retirement'):
            browser.retire(pid,client)
    return retired_document(visit, failure, document)


def retired_document(visit, failure, document):
    with boundary('browser-retirement'):
        markers = browser.markers(include_entry=True)
        require(time.monotonic() < visit.client.deadline)
        require(not markers and failure is not None)
        require(not visit.keys and not visit.native and not visit.observed and not visit.records)
    report = visit.report(failure)
    if document is not None:
        _, data, png, physical = document
        report['frames'] = {'initial': {'display':data, 'hash':sha256(png).hexdigest(), 'physical':physical}}
    validate_document(report, visit.appearance, visit.revision)
    if document is not None:
        with (visit.folder/'initial.png').open('xb') as file:
            file.write(png)
    return report


def number(value):
    return type(value) is int and 0 <= value <= 85_000_000


def validate(report,appearance,revision):
    require(set(report) == {'native','revision','appearance','complete','failure','stages','frames','keys','confirmedUs'})
    require(report['revision'] == revision and report['appearance'] == appearance)
    stages = report['stages']
    require(type(stages) is list and stages == list(STAGES[:len(stages)]))
    require(report['complete'] is (len(stages)==len(STAGES)))
    require(report['failure'] is None if report['complete'] else report['failure'] in browser.FAILURE_STAGES)
    keys = report['keys']
    require(type(keys) is list and len(keys)<=8)
    previous = 0
    for key,before,after,down,up in keys:
        require(number(down) and number(up) and previous < down < up < down+2_000_000)
        previous = up
    seen = [label for label in frames.FOCUS if label in stages]
    require(set(report['frames'])==set(seen))
    consumed = previous = 0
    for name in seen:
        record = report['frames'][name]
        require(set(record)=={'display','hash','keys','us'})
        frames.layout(record['display'],revision,appearance,name,frames.FOCUS[name])
        at = record['keys']
        require(number(at) and consumed <= at <= len(keys) and number(record['us']) and record['us']>previous)
        part = keys[consumed:at]
        require(all(previous < down < up < record['us'] for _,_,_,down,up in part))
        actions = [item[:3] for item in part]
        if name == 'initial':
            require(actions in ([],[['Tab','',OPEN]]))
        elif name == 'checking':
            require(actions == [['Enter',OPEN,OPEN]])
            start = part[0][3]
        elif name == 'reopened':
            require(actions[:1] == [['Escape',OPEN,'']])
            options = [[],[['Tab','',STOP]]] if revision == 'changed' else [
                [],[['Tab',OPEN,STOP]],[['Tab','',OPEN],['Tab',OPEN,STOP]]]
            require(actions[1:] in options)
        else:
            require(actions == [['Enter',STOP,STOP],['Reverse',STOP,OPEN]])
            require(number(report['confirmedUs']) and part[0][4] < report['confirmedUs'] < part[1][3])
        consumed,previous = at,record['us']
    require(consumed==len(keys))
    native = report['native']
    if report['complete']:
        require(type(native) is dict and set(native) == {'entries','grants','messages','hello','live','eof'}
                and all(number(n) for n in native.values()))
        require((native['entries'],native['grants'],native['messages']) == (1,0,1))
        require(start < native['hello'] < report['frames']['checking']['us'])
        require(number(report['confirmedUs']) and report['frames']['reopened']['us']
                < native['live'] < keys[-2][3] <= native['eof'] < report['confirmedUs'])
    else:
        require(native is None)
    if 'confirmed' in stages:
        require(number(report['confirmedUs']) and
                report['frames']['reopened']['us'] < report['confirmedUs'] < start+40_000_000)
    else:
        require(report['confirmedUs'] is None)


def validate_probe(report, appearance, revision):
    validate(report, appearance, revision)
    require(report['stages'] == ['browser-ready'] and report['frames'] == {} and report['keys'] == []
            and report['native'] is None and report['confirmedUs'] is None and not report['complete'])
    require(report['failure'] not in ('native-key', 'native-entry', 'native-live', 'native-eof',
                                      'popup-dismissal', 'popup-recovery', 'popup-ended'))


def validate_document(report, appearance, revision):
    if report['failure'] not in frames.DOCUMENT_STOPS:
        validate_probe(report, appearance, revision)
        return
    require(set(report) == {'native','revision','appearance','complete','failure','stages','frames','keys','confirmedUs'})
    require(revision in browser.REVISION and appearance in frames.SCALE and
            report['revision'] == revision and report['appearance'] == appearance)
    require(report['complete'] is False and report['stages'] == ['browser-ready'] and report['keys'] == []
            and report['native'] is None and report['confirmedUs'] is None)
    require(type(report['frames']) is dict and set(report['frames']) == {'initial'})
    record = report['frames']['initial']
    require(type(record) is dict and set(record) == {'display','hash','physical'})
    frames.validate_display_pair(record['physical'], native=True)
    digest = record['hash']
    require(type(digest) is str and len(digest) == 64 and all(n in '0123456789abcdef' for n in digest))
    data = record['display']
    _, reason = frames.layout(data, revision, appearance, 'initial', data['focus'],
                              diagnostic=True, document=True)
    require(report['failure'] == reason)


def visit_output(folder,appearance,revision,read):
    report = json.loads(read(folder/'visit.json',32768),object_pairs_hook=browser.unique_keys)
    validate_document(report,appearance,revision)
    status = report['failure'] or 'retired'
    require(read(folder/'status',128)==(status+'\n').encode())
    images = {}
    for name,record in report['frames'].items():
        filename = name+'.png'
        png = read(folder/filename,browser.PNG_LIMIT)
        require(frames.document_pixels(png,record['display'],revision,appearance) == (report['failure'], png))
        require(sha256(png).hexdigest()==record['hash'])
        images[filename] = png
    require({item.name for item in folder.iterdir()}=={'status','visit.json',*images})
    return report,images
