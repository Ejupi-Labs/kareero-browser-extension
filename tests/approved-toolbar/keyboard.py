"""Physical keys on the private X server, reconciled with trusted popup events."""
import ctypes as c
import time

import browser
from browser import require
from frames import OPEN, STOP

LISTEN = """(() => {
  const events=[];
  function observe(e) {
    if (events.length>24) return;
    if (e.type==='selectionchange' && getSelection().isCollapsed) return;
    const target=e.target;
    if (!e.isTrusted || !document.hasFocus() || document.visibilityState!=='visible' ||
        target!==document.activeElement || (target!==document.body && !target.matches('button')) ||
        e.repeat || e.isComposing || e.ctrlKey || e.altKey || e.metaKey ||
        !getSelection().isCollapsed || (e.type==='click' && (e.detail!==0 || e.button!==0))) {
      events.push(['invalid']); return;
    }
    events.push([e.type,e.key||'',e.code||'',target.id,!!e.shiftKey]);
  }
  for(const kind of ['keydown','keyup','click','focusin','pointerdown','pagehide','visibilitychange','selectionchange'])
    window.addEventListener(kind,observe,{capture:true,passive:true});
  window.addEventListener('blur',()=>events.push(['invalid']),{once:true,passive:true});
  return events;
})()"""


def expected(key, before, after):
    if key == 'Enter':
        require(before == after and before in (OPEN, STOP))
        return [['keydown',key,key,before,False], ['click','','',before,False], ['keyup',key,key,after,False]]
    reverse = key == 'Reverse'
    require((reverse and (before,after) == (STOP,OPEN)) or
            (key == 'Tab' and (before,after) in (('',OPEN),('',STOP),(OPEN,STOP))))
    events = [['keydown','Tab','Tab',before,reverse], ['focusin','','',after,False],
              ['keyup','Tab','Tab',after,reverse]]
    if reverse:
        return [['keydown','Shift','ShiftLeft',before,True], *events, ['keyup','Shift','ShiftLeft',after,False]]
    return events


def attach(t, *, document=False):
    expression = LISTEN
    if document:
        expression = """(() => {
          const events = """ + LISTEN + """;
          for (const kind of ['pointermove','pointerup','wheel','scroll','input','beforeinput','contextmenu'])
            window.addEventListener(kind,()=>events.push(['invalid']),{capture:true,passive:true,once:true});
          return events;
        })()"""
    reply = t.client.request('Runtime.evaluate', {'expression': expression}, session=t.popup_session)
    require('exceptionDetails' not in reply and reply['result']['subtype'] == 'array')
    handle = reply['result']['objectId']
    require(type(handle) is str and 0 < len(handle) <= 256)
    return handle


def confirm(t, handle, events):
    reply = t.client.request('Runtime.callFunctionOn', {'objectId': handle,
        'functionDeclaration':'function(){return this.slice()}','returnByValue':True}, session=t.popup_session)
    require('exceptionDetails' not in reply and reply['result']['value'] == events)


class Display:
    """Observe the keymap after every edge, including the release after Escape."""
    def __init__(self):
        self.x = c.CDLL('libX11.so.6')
        self.test = c.CDLL('libXtst.so.6')
        self.x.XOpenDisplay.argtypes = [c.c_char_p]
        self.x.XOpenDisplay.restype = c.c_void_p
        self.x.XDefaultRootWindow.argtypes = [c.c_void_p]
        self.x.XDefaultRootWindow.restype = c.c_ulong
        self.x.XCloseDisplay.argtypes = [c.c_void_p]
        self.x.XQueryKeymap.argtypes = [c.c_void_p,c.c_void_p]
        self.x.XQueryPointer.argtypes = [c.c_void_p,c.c_ulong] + [c.c_void_p]*7
        self.x.XKeysymToKeycode.argtypes = [c.c_void_p,c.c_ulong]
        self.x.XKeysymToKeycode.restype = c.c_ubyte
        self.test.XTestFakeKeyEvent.argtypes = [c.c_void_p,c.c_uint,c.c_int,c.c_ulong]
        self.display = self.x.XOpenDisplay(b':87')
        require(self.display)

    def verify(self, codes, shift):
        bits = c.create_string_buffer(32)
        values = [c.c_ulong() for _ in range(2)] + [c.c_int() for _ in range(5)]
        require(self.x.XQueryKeymap(self.display,bits))
        with browser.boundary('screen-pointer'):
            require(self.x.XQueryPointer(self.display, self.x.XDefaultRootWindow(self.display),
                                         *(c.byref(item) for item in values)))
            require((values[2].value, values[3].value) == (960, 675))
        require(int.from_bytes(bits.raw,'little') == sum(1 << key for key in codes)
                and values[-1].value == int(shift))

    def press(self, key, deadline):
        codes = [self.x.XKeysymToKeycode(self.display,value) for value in
                 {'Escape':[0xff1b],'Enter':[0xff0d],'Tab':[0xff09],'Reverse':[0xffe1,0xff09]}[key]]
        require(len(set(codes)) == len(codes) and all(8 <= code <= 255 for code in codes))
        self.verify([],False)
        held = []
        try:
            for code in codes:
                require(time.monotonic() < deadline)
                require(self.test.XTestFakeKeyEvent(self.display,code,1,0))
                held.append(code)
                self.verify(held,key=='Reverse')
            while held:
                require(self.test.XTestFakeKeyEvent(self.display,held[-1],0,0))
                held.pop()
                self.verify(held,key=='Reverse' and bool(held))
            require(time.monotonic() < deadline)
        finally:
            for code in reversed(held):
                self.test.XTestFakeKeyEvent(self.display,code,0,0)
            self.verify([],False)

    def close(self):
        self.x.XCloseDisplay(self.display)
