"""One private client damage subscription. No pixel capture or input."""
from contextlib import contextmanager
import ctypes as c
import math
import time

import browser


FAILURES = ('paint-support', 'paint-invalid', 'paint-limit', 'paint-inactive',
            'paint-unstable', 'paint-changed', 'paint-close', 'paint-geometry',
            'paint-before', 'paint-between', 'paint-after', 'paint-confirm')
MAX_EVENTS = 2048
MAX_FRAMES = 60
RAW_RECTANGLES = 0
FRAME = """new Promise(resolve => requestAnimationFrame(stamp =>
    resolve(document.visibilityState === 'visible' && document.hasFocus() &&
        window === top ? [performance.timeOrigin, stamp] : null)))"""


def _check(condition, reason='paint-invalid'):
    if not condition:
        raise browser.BrowserFailure(reason)


class _Rect(c.Structure):
    _fields_ = [('x', c.c_short), ('y', c.c_short), ('width', c.c_ushort), ('height', c.c_ushort)]


class _Notify(c.Structure):
    # XDamageNotifyEvent as translated by Xlib, not the wire structure.
    _fields_ = [('type', c.c_int), ('serial', c.c_ulong), ('send_event', c.c_int),
                ('display', c.c_void_p), ('drawable', c.c_ulong), ('damage', c.c_ulong),
                ('level', c.c_int), ('more', c.c_int), ('timestamp', c.c_ulong),
                ('area', _Rect), ('geometry', _Rect)]


class _Event(c.Union):
    _fields_ = [('notice', _Notify), ('pad', c.c_long * 24)]


_Error = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p)


class _Client:
    def __init__(self, client):
        _check(type(client) is int and 1 < client < 2**32)
        self.client = client
        self.display = self.handle = None
        self.error = False
        self.remaining = MAX_EVENTS
        self.geometry = None
        self.handler = _Error(self._fail)
        with browser.boundary('paint-support'):
            self.x = c.CDLL('libX11.so.6')
            self.damage = c.CDLL('libXdamage.so.1')
            ptr, number, xid = c.c_void_p, c.c_int, c.c_ulong
            out = c.POINTER(number)
            signatures = (
                (self.x.XOpenDisplay, ptr, c.c_char_p),
                (self.x.XCloseDisplay, number, ptr),
                (self.x.XSetErrorHandler, ptr, ptr),
                (self.x.XSync, number, ptr, number),
                (self.x.XPending, number, ptr),
                (self.x.XNextEvent, number, ptr, c.POINTER(_Event)),
                (self.damage.XDamageQueryExtension, number, ptr, out, out),
                (self.damage.XDamageQueryVersion, number, ptr, out, out),
                (self.damage.XDamageCreate, xid, ptr, xid, number),
                (self.damage.XDamageDestroy, None, ptr, xid),
            )
            for func, result, *args in signatures:
                func.argtypes, func.restype = args, result

    def _fail(self, _display, _event):
        self.error = True
        return 0

    @contextmanager
    def _guard(self):
        # The error handler is process-wide. Scope it to the synchronous
        # operations on this connection, never to the browser visit.
        previous = self.x.XSetErrorHandler(c.cast(self.handler, c.c_void_p))
        try:
            yield
        finally:
            self.x.XSetErrorHandler(previous)

    def start(self):
        with browser.boundary('paint-support'), self._guard():
            self.display = self.x.XOpenDisplay(b':87')
            _check(self.display, 'paint-support')
            event, error = c.c_int(), c.c_int()
            major, minor = c.c_int(), c.c_int()
            _check(self.damage.XDamageQueryExtension(self.display, c.byref(event), c.byref(error))
                   and 64 <= event.value < 128 and error.value > 0, 'paint-support')
            self.kind = event.value
            _check(self.damage.XDamageQueryVersion(self.display, c.byref(major), c.byref(minor))
                   and major.value == 1 and minor.value >= 0 and not self.error, 'paint-support')
            self.handle = self.damage.XDamageCreate(self.display, self.client, RAW_RECTANGLES)
            _check(self.handle and not self.error, 'paint-support')

    def _validate(self, event):
        _check(event.type == self.kind and not event.send_event and event.display == self.display
               and event.drawable == self.client and event.damage == self.handle
               and event.level == RAW_RECTANGLES and event.more in (0, 1, 128))
        area, geom = event.area, event.geometry
        _check(0 < geom.width <= 1920 and 0 < geom.height <= 1350 and area.width and area.height
               and 0 <= area.x <= geom.width-area.width and 0 <= area.y <= geom.height-area.height)
        identity = (geom.x, geom.y, geom.width, geom.height)
        _check(self.geometry is None or self.geometry == identity, 'paint-geometry')
        self.geometry = identity

    def fence(self, deadline):
        with browser.boundary('paint-invalid'), self._guard():
            _check(time.monotonic() < deadline, 'paint-limit')
            _check(self.x.XSync(self.display, 0) and not self.error)
            changed = more = False
            event = _Event()
            while True:
                _check(time.monotonic() < deadline, 'paint-limit')
                count = self.x.XPending(self.display)
                _check(count >= 0 and not self.error)
                _check(count <= self.remaining, 'paint-limit')
                if not count:
                    _check(not more)
                    return changed
                self.remaining -= 1
                _check(self.x.XNextEvent(self.display, c.byref(event)) == 0 and not self.error)
                self._validate(event.notice)
                changed, more = True, bool(event.notice.more)

    def close(self):
        if not self.display:
            return
        with browser.boundary('paint-close'), self._guard():
            display, self.display = self.display, None
            try:
                if self.handle:
                    self.damage.XDamageDestroy(display, self.handle)
                    _check(self.x.XSync(display, 0), 'paint-close')
            finally:
                _check(self.x.XCloseDisplay(display) == 0 and not self.error, 'paint-close')


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


class _Observation:
    def __init__(self, toolbar, source, deadline):
        self.toolbar, self.source, self.deadline = toolbar, source, deadline
        self.phase = 'opened'
        self.session = self.epoch = self.previous = None
        self.remaining = MAX_FRAMES

    def _begin(self, phase):
        expected, self.phase = self.phase, 'refused'
        _check(expected == phase)
        _check(time.monotonic() < self.deadline, 'paint-limit')
        if self.session is not None:
            _check(self.toolbar.popup_session == self.session)

    def _frame(self):
        _check(self.remaining > 0, 'paint-limit')
        self.remaining -= 1
        _check(self.toolbar.popup_session == self.session)
        _check(time.monotonic() < self.deadline, 'paint-limit')
        reply = self.toolbar.client.request('Runtime.evaluate',
            {'expression': FRAME, 'returnByValue': True, 'awaitPromise': True},
            session=self.session, absolute=self.deadline)
        _check(time.monotonic() < self.deadline, 'paint-limit')
        _check(self.toolbar.popup_session == self.session and type(reply) is dict and set(reply) == {'result'})
        result = reply['result']
        _check(type(result) is dict and result.get('type') == 'object'
               and result.get('subtype', 'array') == 'array'
               and not {'objectId', 'unserializableValue', 'deepSerializedValue'} & result.keys())
        value = result.get('value')
        _check(type(value) is list and len(value) == 2 and _number(value[0]) and value[0] == self.epoch
               and _number(value[1]) and value[1] >= 0 and (self.previous is None or value[1] > self.previous))
        self.previous = value[1]

    def activity(self, epoch):
        with browser.boundary('paint-invalid'):
            self._begin('opened')
            self.session, self.epoch = self.toolbar.popup_session, epoch
            _check(type(self.session) is str and self.session and _number(epoch) and epoch > 0)
            # Only post-open activity preceding the sole reference can qualify.
            # Reserve four clean callbacks and the one between the samples.
            while not self.source.fence(self.deadline):
                _check(self.remaining > 5, 'paint-inactive')
                self._frame()
            self.phase = 'reference'

    def settle(self, epoch):
        with browser.boundary('paint-invalid'):
            self._begin('reference')
            _check(_number(epoch) and epoch == self.epoch)
            self.source.fence(self.deadline)  # Drain reference activity, still checking geometry.
            clean_frames = 0
            while self.remaining > 1:
                self._frame()
                changed = self.source.fence(self.deadline)
                # Damage can follow the animation timestamp but precede its
                # fence. Only the next clean callback establishes a boundary.
                clean_frames = 0 if changed else clean_frames + 1
                if clean_frames == 4:
                    self.phase = 'settled'
                    return
            raise browser.BrowserFailure('paint-unstable')

    def before(self):
        self._begin('settled')
        _check(not self.source.fence(self.deadline), 'paint-before')
        self.phase = 'first'

    def between(self):
        with browser.boundary('paint-invalid'):
            self._begin('first')
            self._frame()
            _check(not self.source.fence(self.deadline), 'paint-between')
            self.phase = 'second'

    def unchanged(self):
        self._begin('second')
        _check(not self.source.fence(self.deadline), 'paint-after')
        self.phase = 'checked'

    def confirm(self):
        # A key may follow the completed pair only while that same client
        # remains quiet, including the final inspection after detaching.
        self._begin('checked')
        _check(not self.source.fence(self.deadline), 'paint-confirm')
        self.phase = 'checked'


@contextmanager
def observe(toolbar, client):
    source = _Client(client)
    try:
        source.start()
        deadline = min(toolbar.client.deadline, time.monotonic()+2)
        source.fence(deadline)  # Drain the initial exposure before opening.
        observation = _Observation(toolbar, source, deadline)
        yield observation
        _check(observation.phase == 'checked')
    finally:
        source.close()
