"""Read the native Chrome toolbar before issuing any gesture in the private display."""
import ctypes
import os
from pathlib import Path
import time

import browser
from browser import require
from receipt_page import ADDRESS, TITLE

EXTENSION_NAMES = ('Kareero Companion', 'Kareero browser session')
BUTTONS = ('PUSH_BUTTON', 'MENU_ITEM')
TRAVERSAL = (*BUTTONS, 'PUSH_BUTTON_MENU', 'TOGGLE_BUTTON', 'ENTRY', 'TEXT', 'COMBO_BOX', 'PAGE_TAB', 'RADIO_BUTTON')
MENU = 'Extensions'
LIMIT = 16


def action_name(name):
    # Chrome can append a separate access description to its action name.
    parts = name.split('\n')
    return parts[0] in EXTENSION_NAMES and parts[1:] in ([], ['Has access to this site'],
            ['Wants access to this site'], ['Can read and change site data'])


def next_step(rows, menu):
    """Only the focused Extensions or Kareero action may ever receive Enter."""
    matches = [row for row in rows if row['focus']]
    require(len(matches) == 1)
    target, = matches
    require(target['enabled'] and target['role'] in TRAVERSAL and target['name'])
    actions = [row for row in rows if action_name(row['name'])]
    menus = [row for row in rows if row['role'] in ('PUSH_BUTTON', 'PUSH_BUTTON_MENU') and row['name'] == MENU]
    require(len(actions) <= 1 and len(menus) <= 1 and all(row['role'] in BUTTONS for row in actions))
    if menu:
        require(len(actions) == 1 and actions[0]['menu'] and target['menu'])
        require(target == actions[0] or (target['role'] in BUTTONS and
                target['name'] in ('Close', 'Manage extensions', 'Manage Extensions')))
    else:
        require(target['toolbar'] and not target['menu'])
    if actions and target == actions[0]:
        return 'action', target
    if not menu and menus and target == menus[0]:
        return 'extensions', target
    require(target['role'] != 'TOGGLE_BUTTON' and not any(word in target['name'].lower() for word in
            ('kareero', 'pin ', 'allow', 'permission', 'grant', 'deny', 'access')))
    return 'advance', target


def released():
    # A key action must begin and end with all keys physically released.
    lib = ctypes.CDLL('libX11.so.6')
    lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    lib.XOpenDisplay.restype = ctypes.c_void_p
    lib.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    display = lib.XOpenDisplay(b':87')
    require(display)
    try:
        bits = ctypes.create_string_buffer(32)
        require(lib.XQueryKeymap(display, bits) and not any(bits.raw))
    finally:
        lib.XCloseDisplay(display)


def press(toolbar, key, window, *, deadline, confirm):
    with browser.boundary('native-key'):
        require(key in ('alt+shift+t', 'Tab', 'Return'))
        released()
        require(browser.focused_window(toolbar) == window)
        # Re-read the owner after every potentially slow native probe. Reserve
        # the full command timeout before the product can refocus Attach.
        require(confirm() is True)
        require(time.monotonic() + 2.25 < min(deadline, toolbar.client.deadline))
        require(browser.desktop_command(('/usr/bin/xdotool', 'key', '--delay', '36', key),
                                         toolbar.environment, toolbar.client, limit=2) == b'')
        released()


class Native:
    def __init__(self, toolbar):
        import gi
        require(Path(gi.__file__).resolve() == browser.GI_DIRECTORY / 'gi' / '__init__.py')
        gi.require_version('Atspi', '2.0')
        gi.require_version('Gio', '2.0')
        from gi.repository import Atspi, Gio, GLib
        self.toolbar, self.atspi = toolbar, Atspi
        self.sockets = toolbar.accessibility
        self.socket_check()
        deadline = min(toolbar.client.deadline, time.monotonic() + 3)
        self.session = browser.PromptBus(Gio, GLib, os.environ['DBUS_SESSION_BUS_ADDRESS'], deadline)
        self.service = browser.private_accessibility_address(self.session, self.sockets[1])
        self.bus = browser.PromptBus(Gio, GLib, self.sockets[1], deadline)
        self.registry = self.bus.owner(browser.REGISTRY, 'registry')
        self.root = (self.registry, browser.ROOT_OBJECT)
        self.roots = self.bus.children(self.root, 32, reason='owner')
        self.app, = (item for item in self.roots
                     if self.bus.identity(item[0], 'GetConnectionUnixProcessID', 'owner') == toolbar.pid)
        self.owners()

    def socket_check(self):
        require(browser.private_socket(browser.SESSION_SOCKET) == self.sockets[0] and
                browser.private_socket(browser.ACCESS_SOCKET) == self.sockets[2])

    def owners(self):
        self.socket_check()
        require(browser.private_accessibility_address(self.session, self.sockets[1]) == self.service)
        bus = self.bus
        require(bus.owner(browser.REGISTRY, 'registry') == self.registry
                and bus.identity(self.registry, 'GetConnectionUnixUser', 'owner') == browser.VIEWER
                and bus.children(self.root, 32, reason='owner') == self.roots
                and bus.identity(self.app[0], 'GetConnectionUnixProcessID', 'owner') == self.toolbar.pid
                and bus.identity(self.app[0], 'GetConnectionUnixUser', 'owner') == browser.VIEWER)

    def read(self, *, menu=False, initial=False):
        bus = self.bus
        self.session.deadline = bus.deadline = min(self.toolbar.client.deadline, time.monotonic() + 3)
        self.owners()
        state = self.atspi.StateType
        rows, dialogs, documents = [], set(), []
        seen, parents = {}, {}
        window = browser.focused_window(self.toolbar)

        def visit(item, path, toolbar=False, bubble=False):
            browser.require_native_child(item, self.app)
            require(item not in path and len(path) <= 24 and len(seen) < 480)
            roles = self.atspi.Role
            observed = roles(bus.accessible(item, 'GetRole', '(u)'))
            role = next((name for name in (*TRAVERSAL, 'DOCUMENT_WEB', 'TOOL_BAR', 'MENU', 'DIALOG',
                                          'INVALID', 'UNKNOWN', 'ALERT', 'FRAME', 'WINDOW')
                         if observed == getattr(roles, name, None)), 'OTHER')
            flags = bus.accessible(item, 'GetState', '(au)')
            require(len(flags) == 2 and role not in ('INVALID', 'UNKNOWN', 'ALERT'))

            def has(flag):
                return bool(flags[int(flag) // 32] & (1 << (int(flag) % 32)))

            require(not has(state.DEFUNCT))
            if item in seen:
                require(role == 'DIALOG' and item in dialogs and seen[item] == (role, flags)
                        and not bubble and len(parents[item]) == 1 and path[-1] not in parents[item])
                parents[item].append(path[-1])
                return
            seen[item] = (role, flags)
            parents[item] = [path[-1]]
            if not has(state.SHOWING) or not has(state.VISIBLE):
                require(not has(state.FOCUSED) and role != 'DIALOG')
                return
            toolbar |= role == 'TOOL_BAR'
            if role in ('DIALOG', 'MENU'):
                require(menu and not bubble and not dialogs)
                title = bus.accessible(item, 'Get', '(v)', ('(ss)', (browser.ACCESSIBLE, 'Name')),
                                       browser.PROPERTIES, inner='s')
                require(title == MENU)
                dialogs.add(item)
                bubble = True
            if role == 'DOCUMENT_WEB':
                require(not bubble)
                title = bus.accessible(item, 'GetAttributeValue', '(s)', ('(s)', ('Title',)), browser.DOCUMENT)
                uri = bus.accessible(item, 'GetAttributeValue', '(s)', ('(s)', ('URI',)), browser.DOCUMENT)
                require(title == TITLE and uri == ADDRESS)
                documents.append(item)
            if role in TRAVERSAL or has(state.FOCUSED) or role == 'DOCUMENT_WEB':
                name = bus.accessible(item, 'Get', '(v)', ('(ss)', (browser.ACCESSIBLE, 'Name')),
                                      browser.PROPERTIES, inner='s')
                require(type(name) is str and len(name) <= 512)
                row = dict(identity=item, role=role, name=name, focus=has(state.FOCUSED),
                           enabled=has(state.ENABLED) and has(state.SENSITIVE), toolbar=toolbar, menu=bubble)
                if row['focus'] or role == 'DOCUMENT_WEB':
                    box = bus.accessible(item, 'GetExtents', '((iiii))', ('(u)', (0,)),
                                         'org.a11y.atspi.Component')
                    x, y, width, height = box
                    require(0 <= x < x + width <= 1280 and 0 <= y < y + height <= 900)
                    row['box'] = box
                rows.append(row)
            if role != 'DOCUMENT_WEB':
                for child in bus.children(item, 100, app=self.app):
                    visit(child, (*path, item), toolbar, bubble)

        for root in bus.children(self.app, 16, app=self.app):
            visit(root, (self.app,))
        for dialog in dialogs:
            canonical = bus.accessible(dialog, 'Get', '(v)', ('(ss)', (browser.ACCESSIBLE, 'Parent')),
                                       browser.PROPERTIES, inner='(so)')
            require(canonical in parents[dialog])
        require(len(documents) == 1 and bool(dialogs) == menu)
        self.owners()
        require(window == browser.focused_window(self.toolbar))
        if initial:
            focused, = (row for row in rows if row['focus'])
            require(focused['enabled'] and (
                (focused['identity'] == documents[0] and focused['name'] == TITLE) or
                (focused['toolbar'] and focused['role'] in ('ENTRY', 'TEXT', 'COMBO_BOX')
                 and focused['name'] == 'Address and search bar')))
            return 'toolbar', focused, window
        step, row = next_step(rows, menu)
        return step, row, window


def invoke(toolbar, document):
    with browser.boundary('native-owner'):
        native = Native(toolbar)
    menu, visited = False, set()
    for index in range(LIMIT):
        with browser.boundary('native-menu' if menu else 'native-toolbar'):
            sample = native.read(menu=menu, initial=index == 0)
            step, row, window = sample
            require(row['identity'] not in visited)
            visited.add(row['identity'])
            document.prove(access=False)
            def issue(key):
                press(toolbar, key, window, deadline=toolbar.client.deadline,
                      confirm=lambda: native.read(menu=menu, initial=index == 0) == sample)

            if step == 'action':
                targets = toolbar.targets
                targets.arm_open(targets.original_worker, targets.original_context)
                issue('Return')
                return
            require(index + 1 < LIMIT)
            if step == 'extensions':
                require(not menu)
                issue('Return')
                menu = True
            else:
                issue('alt+shift+t' if step == 'toolbar' else 'Tab')
            time.sleep(.15)
    raise browser.BrowserFailure('native-action')
