"""One physical Chrome action, then a passive baseline or a single cancellation."""
import os
import time

import browser
from browser import boundary, require
import receipt_frames as frames
from receipt_page import ApplicationTargets, Document
import receipt_toolbar as native

ORDER = ('', 'approved-read', 'stop', frames.ATTACH, frames.START)
# Keep this passive listener and its bounded history in a remote handle on the
# popup only. No script runs in the synthetic page.
LISTEN = """(() => {
  const events = [];
  function record(e) {
    if (events.length > 20) return;
    const valid = e.isTrusted && !e.repeat && !e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey &&
      e.target === document.activeElement && document.hasFocus() && document.visibilityState === 'visible' &&
      getSelection().isCollapsed && (e.target === document.body || e.target.matches('button')) &&
      (e.type === 'click' ? e.detail === 0 && e.button === 0 : e.code === e.key && !e.isComposing);
    events.push(valid ? [e.type,e.key || '',e.target.id] : ['invalid']);
  }
  for (const kind of ['keydown','keyup','click','pointerdown','pagehide','visibilitychange','blur','selectionchange'])
    window.addEventListener(kind, e => {
      if (kind === 'blur' && e.target !== window) return;
      if (kind === 'selectionchange' && getSelection().isCollapsed) return;
      record(e);
    }, {capture:true, passive:true});
  return events;
})()"""


def transition(revision, label, owner):
    if label == 'initial' and owner in ORDER[:-1]:
        return 'Tab', label, ORDER[ORDER.index(owner) + 1]
    require(revision == 'changed' and owner == frames.FOCUS[label])
    if label == 'initial':
        return 'Enter', 'decision', frames.ALLOW
    if label == 'decision':
        return 'Tab', 'cancel', frames.CANCEL
    require(label == 'cancel')
    return 'Enter', 'returned', frames.ATTACH


def edges(events, history, key, owner, after):
    sequence = [['keydown', key, owner]]
    if key == 'Enter':
        require((owner, after) in ((frames.START, frames.ALLOW), (frames.CANCEL, frames.ATTACH)))
        sequence.append(['click', '', owner])
    else:
        require(key == 'Tab')
    # A worker may answer either side of the physical release.
    releases = (owner, after) if key == 'Enter' and owner == frames.START else (after,)
    require(any(events == history + sequence + [['keyup', key, target]] for target in releases))


class Popup:
    def __init__(self, toolbar, document):
        self.toolbar, self.document = toolbar, document
        self.client, self.session = toolbar.client, toolbar.popup_session
        self.revision = toolbar.revision
        self.deadline = self.client.deadline
        self.window = browser.focused_window(toolbar)
        self.epoch = None
        self.history = []
        reply = self.client.request('Runtime.evaluate', {'expression': LISTEN}, session=self.session)
        require('exceptionDetails' not in reply and reply['result']['subtype'] == 'array')
        self.handle = reply['result']['objectId']
        require(type(self.handle) is str and 0 < len(self.handle) <= 256)
        self.label = 'initial'
        self.owner = self.read()['focus']
        require(self.owner in ORDER[:2])

    def events(self):
        reply = self.client.request('Runtime.callFunctionOn', {'objectId': self.handle,
            'functionDeclaration': 'function(){return this.slice()}', 'returnByValue': True}, session=self.session)
        require('exceptionDetails' not in reply)
        return reply['result']['value']

    def read(self):
        return browser.evaluate(self.client, self.session, frames.READ)

    def verify(self):
        with boundary('popup-identity'):
            t = self.toolbar
            self.document.prove(access=True)
            with boundary('negative-prompt'):
                require(browser.prompt_state(t, self.deadline) == 'absent')
            require(t.live_targets().get('popup') == t.popup_id and t.targets.confirmed_popup(t.popup_id)
                    and t.frame() == t.frame_id and browser.focused_window(t) == self.window)
            obs = self.read()
            require(self.epoch is None or obs['epoch'] == self.epoch)
            self.epoch = obs['epoch']
        with boundary('popup-edges'):
            require(self.events() == self.history)
        with boundary('popup-focus'):
            frames.validate(obs, self.revision, self.label, self.owner)
            require(time.monotonic() < self.deadline)
        return obs

    def advance(self):
        with boundary('popup-key'):
            key, label, owner = transition(self.revision, self.label, self.owner)
            before = self.verify()

            def current():
                require(self.events() == self.history and self.toolbar.frame() == self.toolbar.frame_id)
                return self.read() == before

            started = time.monotonic()
            native.press(self.toolbar, 'Return' if key == 'Enter' else 'Tab', self.window,
                         deadline=self.deadline, confirm=current)
        with boundary('popup-edges'):
            events = self.events()
            edges(events, self.history, key, self.owner, owner)
            self.history = events
        if label == 'decision':
            with boundary('popup-decision'):
                def decided():
                    obs = self.read()
                    require(obs['epoch'] == self.epoch and obs['ready'] is True and
                            obs['status'] in ('Checking the current tab…', frames.OFFER))
                    return obs['status'] == frames.OFFER
                require(browser.wait_for(decided, min(self.deadline, started + 5), 5))
                self.deadline = min(self.deadline, started + 45)
        self.label, self.owner = label, owner
        time.sleep(.15)
        self.verify()

    def capture(self, capture, step):
        with boundary('popup-visual'):
            before = self.verify()
            image = self.client.request('Page.captureScreenshot',
                {'format': 'png', 'fromSurface': True, 'captureBeyondViewport': False}, session=self.session)
            require(self.verify() == before)
            pixels = browser.checked_screenshot(image['data'], tuple(before['size']))
            frames.retain(capture, self.label, before, pixels)
            step(self.label)


def open_action(toolbar, document):
    targets, client = toolbar.targets, toolbar.client
    confirmed = None
    try:
        native.invoke(toolbar, document)
        with boundary('popup-binding'):
            target = browser.wait_for(lambda: toolbar.live_targets().get('popup'), client.deadline, 5)
            require(target and targets.confirmed_popup(target))
            confirmed = target
    finally:
        targets.retire_open(confirmed)
    with boundary('popup-binding'):
        toolbar.popup_id = confirmed
        toolbar.popup_session = toolbar.attach(confirmed)
        toolbar.frame_id = toolbar.frame()
        require(targets.confirmed_popup(confirmed))
        ready = """document.readyState === 'complete' && document.hasFocus() &&
          document.visibilityState === 'visible' && document.fonts.status === 'loaded' &&
          document.querySelector('#approved-read').getAttribute('aria-disabled') === 'false'"""
        require(browser.wait_for(lambda: browser.evaluate(client, toolbar.popup_session, ready), client.deadline, 5))
        document.prove(access=True)
        return Popup(toolbar, document)


def journey(toolbar, capture, step):
    client, targets = toolbar.client, toolbar.targets
    version = browser.first_browser_reply(client, toolbar.pid)
    with boundary('browser-version'):
        require(version.get('product') == 'Chrome/159.0.8154.112')
    targets.startup_active = True
    with boundary('target-discovery'):
        client.request('Target.setDiscoverTargets', {'discover': True})
    browser.confirm_startup(client, targets)
    toolbar.guard_no_grant()
    toolbar.first_diagnostic = False
    step('browser-ready')
    with boundary('fixture-blank'):
        document = Document(toolbar)
    with boundary('fixture-fetch'):
        document.navigate()
    step('application-ready')
    popup = open_action(toolbar, document)
    step('toolbar-open')
    while popup.owner != frames.START:
        popup.advance()
    popup.capture(capture, step)
    if toolbar.revision == 'changed':
        for name in ('popup-decision', 'popup-cancel', 'popup-recovery'):
            with boundary(name):
                popup.advance()
                popup.capture(capture, step)
    popup.verify()


def visit(revision, capture, step, accessibility):
    with boundary('admission'):
        environment = browser.isolated_env()
        profile = browser.PROFILE
        require(revision in browser.REVISION and capture.revision == revision and capture.package == 'full')
        require(browser.markers(include_entry=True) == set() and profile.resolve(strict=True) == profile and
                profile.is_dir() and profile.stat().st_uid == os.geteuid()
                and {entry.name for entry in profile.iterdir()} == {'NativeMessagingHosts'})
    browser.launch_resources(receipt=True)
    browser.namespace_probe()
    browser.namespace_probe(combined=True)
    targets = ApplicationTargets()
    with boundary('startup'):
        pid, client = browser.launch(environment, targets, time.monotonic() + 85)
    try:
        with boundary('protocol'):
            toolbar = browser.Toolbar(client, targets, 'full', revision, environment, pid)
            toolbar.accessibility = accessibility
            journey(toolbar, capture, step)
    finally:
        with boundary('browser-retirement'):
            browser.retire(pid, client)
    with boundary('native-entry'):
        require(not browser.markers(include_entry=True))
    return all(frame['contextInside'] for frame in capture.frames.values())
