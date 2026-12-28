"""Read the native Chrome toolbar before issuing any gesture in the private display."""
from collections import namedtuple
import ctypes
import os
from pathlib import Path
import time
from types import SimpleNamespace

import browser
from browser import require
from receipt_page import ADDRESS, TITLE

EXTENSION_NAMES = ('Kareero Companion', 'Kareero browser session')
BUTTONS = ('PUSH_BUTTON', 'MENU_ITEM')
TRAVERSAL = (*BUTTONS, 'PUSH_BUTTON_MENU', 'TOGGLE_BUTTON', 'ENTRY', 'TEXT', 'COMBO_BOX', 'PAGE_TAB', 'RADIO_BUTTON')
MENU = 'Extensions'
LIMIT = 16
# Chrome for Testing, English resource 11681 for the required browser build.
TESTING_NOTICE = ('Chrome for Testing v159.0.8154.112 is only for automated testing. '
                  'For regular browsing, use a standard version of Chrome that updates automatically.')
INFOBARS = ('Infobar Container', 'Infobar')
PASSIVE_INTERFACES = (browser.ACCESSIBLE, 'org.a11y.atspi.Component', 'org.a11y.atspi.Collection')
AUTOMATION_NOTICE = 'Chrome is being controlled by automated test software'
Notice = namedtuple('Notice', 'path alert name flags nodes')


def stage(menu, initial=False):
    return 'native-initial-' if initial else 'native-menu-' if menu else 'native-traverse-'


def guard(prefix, condition, reason):
    if not condition:
        require(reason in browser.NATIVE_REASONS)
        raise browser.BrowserFailure(prefix + reason)


def focus_reason(row):
    role = row['role'] if row['role'] in browser.NATIVE_ROLES else 'OTHER'
    return 'focus-' + role.lower().replace('_', '-')


def action_name(name):
    # Chrome can append a separate access description to its action name.
    parts = name.split('\n')
    return parts[0] in EXTENSION_NAMES and parts[1:] in ([], ['Has access to this site'],
            ['Wants access to this site'], ['Can read and change site data'])


def next_step(rows, menu):
    """Only the focused Extensions or Kareero action may ever receive Enter."""
    prefix = stage(menu)
    matches = [row for row in rows if row['focus']]
    guard(prefix, len(matches) == 1, 'focus-count')
    target, = matches
    guard(prefix, target['enabled'] and target['role'] in TRAVERSAL and target['name'], focus_reason(target))
    actions = [row for row in rows if action_name(row['name'])]
    menus = [row for row in rows if row['role'] in ('PUSH_BUTTON', 'PUSH_BUTTON_MENU') and row['name'] == MENU]
    guard(prefix, len(actions) <= 1, 'action-identity')
    guard(prefix, len(menus) <= 1, 'menu-identity')
    guard(prefix, all(row['role'] in BUTTONS for row in actions), 'action-identity')
    if menu:
        guard(prefix, len(actions) == 1 and actions[0]['menu'], 'action-identity')
        guard(prefix, target['menu'] and (target == actions[0] or (target['role'] in BUTTONS and
              target['name'] in ('Close', 'Manage extensions', 'Manage Extensions'))), focus_reason(target))
    else:
        guard(prefix, target['toolbar'] and not target['menu'], focus_reason(target))
    if actions and target == actions[0]:
        return 'action', target
    if not menu and menus and target == menus[0]:
        return 'extensions', target
    guard(prefix, target['role'] != 'TOGGLE_BUTTON' and not any(word in target['name'].lower() for word in
          ('kareero', 'pin ', 'allow', 'permission', 'grant', 'deny', 'access')), focus_reason(target))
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

    def read(self, *, menu=False, initial=False, confirming=False):
        prefix = stage(menu, initial)
        with browser.boundary(prefix + 'tree'):
            try:
                return self._read(menu, initial, prefix, confirming)
            except browser.PromptSampleFailure as error:
                reason = error.args[0] if error.args else None
                if reason in ('node-repeat', 'app-return'):
                    reason = 'repeat'
                elif reason in ('node-owner', 'children', 'tree-limit'):
                    reason = 'tree'
                elif reason not in ('deadline', 'tree', 'state-read', 'title-read', 'uri-read', 'extent-read'):
                    reason = 'bus'
                raise browser.BrowserFailure(prefix + reason) from None

    def _infobar(self, alert, path, wrapper, flags, seen, window):
        """Return the ordered native evidence or a closed refusal. Never produce a toolbar row."""
        bus, states, roles = self.bus, self.atspi.StateType, self.atspi.Role
        checked = browser.sample_require
        pending = [(alert, path[-1], 1)]
        wrapper_flags = tuple(flags)
        ceiling = min(480, len(seen) + 12)
        seen[alert] = None
        evidence = []
        message, close, download = None, False, False
        leaf_seen = False

        def prop(node, field, kind):
            return bus.accessible(node, 'Get', '(v)', ('(ss)', (browser.ACCESSIBLE, field)),
                                  browser.PROPERTIES, inner=kind)

        # Only the observation already in progress may supply a diagnosis.
        # Keep the actual role, flags, native exceptions and names private.
        fault = 'alert-structure'
        try:
            while pending:
                checked(time.monotonic() < bus.deadline, 'deadline')
                node, owner, level = pending.pop()
                if node != alert:
                    fault = 'child-role-read'
                    role = bus.accessible(node, 'GetRole', '(u)')
                    if type(role) is not int:
                        return 'child-role-malformed'
                    fault = 'child-role-binding'
                    if role in (roles.PANEL, roles.GROUPING, roles.FILLER):
                        kind = 'group'
                    elif role in (roles.LABEL, roles.STATIC):
                        kind = 'label'
                    elif role == roles.PUSH_BUTTON:
                        kind = 'close'
                    elif role == roles.LINK:
                        kind = 'link'
                    else:
                        return {roles.ALERT: 'control-alert', roles.IMAGE: 'control-image'}.get(role, 'control-other')
                    part = kind
                    fault = part + '-state-read'
                    flags = bus.accessible(node, 'GetState', '(au)', reason='state-read')
                    if not (type(flags) is list and len(flags) == 2 and
                            all(type(word) is int and 0 <= word < 2**32 for word in flags)):
                        return part + '-state-malformed'
                else:
                    part = 'alert'
                    role, kind = int(roles.ALERT), 'group'

                def has(flag):
                    return bool(flags[int(flag) // 32] & (1 << (int(flag) % 32)))

                fault = part + '-state-binding'
                leaf = not has(states.SHOWING)
                if leaf:
                    if part != 'group':
                        return part + '-not-showing'
                    if leaf_seen:
                        return 'leaf-repeat'
                if not has(states.VISIBLE):
                    return part + '-not-visible'
                for flag, reason in ((states.INVALID, 'invalid'), (states.DEFUNCT, 'defunct'),
                                     (states.BUSY, 'busy'), (states.STALE, 'stale'),
                                     (states.TRUNCATED, 'truncated')):
                    if has(flag):
                        return part + '-' + reason
                if any(has(flag) for flag in (states.MODAL, states.FOCUSED, states.EDITABLE,
                       states.ACTIVE, states.PRESSED, states.CHECKED, states.EXPANDED, states.SELECTED,
                       states.HAS_POPUP, states.ARMED)):
                    return 'control-active'
                if kind not in ('close', 'link') and has(states.FOCUSABLE):
                    return 'control-focusable'
                fault = part + '-parent'
                checked(prop(node, 'Parent', '(so)') == owner, 'parent')
                room = ceiling - len(seen)
                fault = part + '-children'
                children = bus.children(node, room, app=self.app)
                fault = part + '-structure'
                checked(len(children) <= room and (not children or (level < 4 and len(path) + level <= 24)), 'tree-limit')
                if leaf and children:
                    return 'leaf-branch'
                if kind != 'group' and children:
                    if kind == 'link':
                        return 'control-link-children'
                    return 'control-label-children' if kind == 'label' else 'control-button-children'
                for child in children:
                    browser.require_native_child(child, self.app)
                    checked(child not in seen, 'parent')
                    seen[child] = None
                    pending.append((child, node, level + 1))
                if node == alert:
                    name = wrapper
                    checked(type(name) is str, 'structure')
                else:
                    fault = part + '-name-read'
                    name = prop(node, 'Name', 's')
                    if type(name) is not str:
                        return part + '-name-malformed'
                    fault = part + '-structure'
                interfaces = ()
                if leaf:
                    if name != '':
                        return 'leaf-name'
                    checked(time.monotonic() < bus.deadline, 'deadline')
                    fault = 'leaf-interfaces-read'
                    inventory = bus.accessible(node, 'GetInterfaces', '(as)')
                    checked(time.monotonic() < bus.deadline, 'deadline')
                    if not (type(inventory) is list and 1 <= len(inventory) <= len(PASSIVE_INTERFACES)
                            and all(type(item) is str and item in PASSIVE_INTERFACES for item in inventory)
                            and browser.ACCESSIBLE in inventory and len(set(inventory)) == len(inventory)):
                        return 'leaf-interfaces-invalid'
                    interfaces = tuple(inventory)
                    leaf_seen = True
                    fault = 'group-structure'
                evidence.append((node, owner, role, name, tuple(flags), tuple(children), interfaces))
                if kind == 'group':
                    checked(not name or name in INFOBARS, 'text')
                elif kind == 'link':
                    if download or name != 'Download Chrome':
                        return 'control-link'
                    download = True
                elif kind == 'close':
                    if close:
                        return 'control-duplicate-close'
                    if name != 'Close':
                        return 'control-different-close'
                    close = True
                else:
                    checked(message is None and name in (TESTING_NOTICE, AUTOMATION_NOTICE), 'text')
                    message = 'testing' if name == TESTING_NOTICE else 'automation'

            fault = 'owner-call'
            self.owners()
            checked(time.monotonic() < bus.deadline, 'deadline')
            # Limit even the existing window identity probes to this same sample.
            fault = 'window-call'
            sample = SimpleNamespace(client=bus, environment=self.toolbar.environment, pid=self.toolbar.pid)
            checked(browser.focused_window(sample) == window, 'parent')
            checked(time.monotonic() < bus.deadline, 'deadline')
            if message != 'testing' or not download:
                return message or 'missing'
            return Notice(path, alert, wrapper, wrapper_flags, tuple(evidence))
        except browser.PromptSampleFailure as error:
            reason = error.args[0] if error.args else None
            if reason == 'deadline':
                raise
            if reason == 'tree-limit':
                return 'bounds'
            if reason in ('parent', 'node-owner', 'app-return', 'node-repeat', 'owner', 'registry'):
                return 'ownership'
            return reason if reason in ('control', 'text') else fault
        except Exception:
            checked(time.monotonic() < bus.deadline, 'deadline')
            return fault

    def _read(self, menu, initial, prefix, confirming):
        bus = self.bus
        self.session.deadline = bus.deadline = min(self.toolbar.client.deadline, time.monotonic() + 3)
        with browser.boundary(prefix + 'bus'):
            self.owners()
        state = self.atspi.StateType
        rows, dialogs, documents = [], set(), []
        seen, parents = {}, {}
        first = initial and not confirming and not hasattr(self, '_notice')
        expected = getattr(self, '_notice', None)
        protected = {node[0] for node in expected.nodes} if expected else set()
        notice = None
        with browser.boundary(prefix + 'window'):
            window = browser.focused_window(self.toolbar)

        def visit(item, path, toolbar=False, bubble=False):
            nonlocal notice
            browser.require_native_child(item, self.app)
            guard(prefix, item not in path and (item not in seen or seen[item] is not None), 'repeat')
            guard(prefix, len(path) <= 24 and len(seen) < 480, 'tree')
            roles = self.atspi.Role
            observed = roles(bus.accessible(item, 'GetRole', '(u)'))
            role = next((name for name in (*TRAVERSAL, 'DOCUMENT_WEB', 'TOOL_BAR', 'MENU', 'DIALOG',
                                          'INVALID', 'UNKNOWN', 'ALERT', 'FRAME', 'WINDOW')
                         if observed == getattr(roles, name, None)), 'OTHER')
            # A former notice node must never be treated as a document or key target.
            if item in protected:
                guard(prefix, item == expected.alert and role == 'ALERT', 'infobar-changed')
            flags = bus.accessible(item, 'GetState', '(au)', reason='state-read')
            context = 'menu' if bubble else 'toolbar' if toolbar else 'root' if len(path) == 1 else 'other'
            reason = 'state-' + context + '-'
            guard(prefix, type(flags) is list and len(flags) == 2 and
                  all(type(word) is int and 0 <= word < 2**32 for word in flags), reason + 'malformed')

            def has(flag):
                return bool(flags[int(flag) // 32] & (1 << (int(flag) % 32)))

            guard(prefix, not has(state.DEFUNCT), reason + 'defunct')
            if role in ('INVALID', 'UNKNOWN', 'ALERT'):
                visibility = ('visible' if has(state.SHOWING) and has(state.VISIBLE)
                              else 'hidden-focus' if has(state.FOCUSED) else 'hidden')
                if ((first or expected is not None) and notice is None and context == 'other' and item not in seen
                        and role == 'ALERT' and visibility == 'visible'):
                    if not first:
                        guard(prefix, path == expected.path and item == expected.alert and tuple(flags) == expected.flags,
                              'infobar-changed')
                    if has(state.FOCUSED):
                        raise browser.BrowserFailure('native-initial-alert-focused')
                    if has(state.MODAL):
                        raise browser.BrowserFailure('native-initial-alert-modal')
                    if has(state.FOCUSABLE):
                        raise browser.BrowserFailure('native-initial-alert-focusable')
                    try:
                        name = bus.accessible(item, 'Get', '(v)', ('(ss)', (browser.ACCESSIBLE, 'Name')),
                                              browser.PROPERTIES, inner='s')
                    except browser.PromptSampleFailure as error:
                        if error.args == ('deadline',):
                            raise
                        guard(prefix, first, 'infobar-changed')
                        raise browser.BrowserFailure('native-initial-alert-read-failed') from None
                    guard(prefix, first or (type(name) is str and name == expected.name), 'infobar-changed')
                    if type(name) is not str:
                        raise browser.BrowserFailure('native-initial-alert-read-failed')
                    if name in INFOBARS:
                        notice = self._infobar(item, path, name, flags, seen, window)
                        guard(prefix, first or notice == expected, 'infobar-changed')
                        if isinstance(notice, str):
                            raise browser.BrowserFailure('native-initial-infobar-' + notice)
                        return
                    result = 'match' if name == TESTING_NOTICE else 'different' if name else 'empty'
                    raise browser.BrowserFailure('native-initial-alert-' + result)
                guard(prefix, False, reason + role.lower() + '-' + visibility)
            if item in seen:
                guard(prefix, role == 'DIALOG' and item in dialogs and seen[item] == (role, flags)
                      and not bubble and len(parents[item]) == 1 and path[-1] not in parents[item], 'repeat')
                parents[item].append(path[-1])
                return
            seen[item] = (role, flags)
            parents[item] = [path[-1]]
            if not has(state.SHOWING) or not has(state.VISIBLE):
                guard(prefix, not has(state.FOCUSED) and role != 'DIALOG', 'hidden')
                return
            toolbar |= role == 'TOOL_BAR'
            if role in ('DIALOG', 'MENU'):
                guard(prefix, menu and not bubble and not dialogs, 'dialog')
                title = bus.accessible(item, 'Get', '(v)', ('(ss)', (browser.ACCESSIBLE, 'Name')),
                                       browser.PROPERTIES, inner='s')
                guard(prefix, title == MENU, 'menu-identity')
                dialogs.add(item)
                bubble = True
            if role == 'DOCUMENT_WEB':
                guard(prefix, not bubble, 'dialog')
                title = bus.accessible(item, 'GetAttributeValue', '(s)', ('(s)', ('Title',)),
                                       browser.DOCUMENT, reason='title-read')
                uri = bus.accessible(item, 'GetAttributeValue', '(s)', ('(s)', ('URI',)),
                                     browser.DOCUMENT, reason='uri-read')
                guard(prefix, title == TITLE, 'title')
                guard(prefix, uri == ADDRESS, 'uri')
                documents.append(item)
            if role in TRAVERSAL or has(state.FOCUSED) or role == 'DOCUMENT_WEB':
                name = bus.accessible(item, 'Get', '(v)', ('(ss)', (browser.ACCESSIBLE, 'Name')),
                                      browser.PROPERTIES, inner='s')
                guard(prefix, type(name) is str and len(name) <= 512, 'tree')
                row = dict(identity=item, role=role, name=name, focus=has(state.FOCUSED),
                           enabled=has(state.ENABLED) and has(state.SENSITIVE), toolbar=toolbar, menu=bubble)
                if row['focus'] or role == 'DOCUMENT_WEB':
                    box = bus.accessible(item, 'GetExtents', '((iiii))', ('(u)', (0,)),
                                         'org.a11y.atspi.Component', reason='extent-read')
                    with browser.boundary(prefix + 'extent'):
                        x, y, width, height = box
                        require(0 <= x < x + width <= 1280 and 0 <= y < y + height <= 900)
                    row['box'] = box
                rows.append(row)
            if role != 'DOCUMENT_WEB':
                for child in bus.children(item, 100, app=self.app):
                    visit(child, (*path, item), toolbar, bubble)

        for root in bus.children(self.app, 16, app=self.app):
            visit(root, (self.app,))
        guard(prefix, first or notice == expected, 'infobar-changed')
        for dialog in dialogs:
            canonical = bus.accessible(dialog, 'Get', '(v)', ('(ss)', (browser.ACCESSIBLE, 'Parent')),
                                       browser.PROPERTIES, inner='(so)')
            guard(prefix, canonical in parents[dialog], 'dialog')
        guard(prefix, len(documents) == 1, 'document-count')
        guard(prefix, bool(dialogs) == menu, 'menu-identity')
        with browser.boundary(prefix + 'bus'):
            self.owners()
        with browser.boundary(prefix + 'window'):
            require(window == browser.focused_window(self.toolbar))
        if initial:
            matches = [row for row in rows if row['focus']]
            guard(prefix, len(matches) == 1, 'focus-count')
            focused, = matches
            guard(prefix, focused['enabled'] and (
                (focused['identity'] == documents[0] and focused['name'] == TITLE) or
                (focused['toolbar'] and focused['role'] in ('ENTRY', 'TEXT', 'COMBO_BOX')
                 and focused['name'] == 'Address and search bar')), focus_reason(focused))
            if first:
                self._notice = notice
            return 'toolbar', focused, window
        step, row = next_step(rows, menu)
        return step, row, window


def invoke(toolbar, document):
    with browser.boundary('native-owner'):
        native = Native(toolbar)
    menu, visited = False, set()
    for index in range(LIMIT):
        prefix = stage(menu, index == 0)
        with browser.boundary('native-menu' if menu else 'native-toolbar'):
            sample = native.read(menu=menu, initial=index == 0)
            step, row, window = sample
            guard(prefix, row['identity'] not in visited, 'revisited')
            visited.add(row['identity'])
            document.prove(access=False)

            def confirm():
                guard(prefix, native.read(menu=menu, initial=index == 0, confirming=True) == sample, 'changed')
                return True

            def issue(key):
                press(toolbar, key, window, deadline=toolbar.client.deadline,
                      confirm=confirm)

            if step == 'action':
                targets = toolbar.targets
                targets.arm_open(targets.original_worker, targets.original_context)
                issue('Return')
                return
            guard(prefix, index + 1 < LIMIT, 'exhausted')
            if step == 'extensions':
                require(not menu)
                issue('Return')
                menu = True
            else:
                issue('alt+shift+t' if step == 'toolbar' else 'Tab')
            time.sleep(.15)
    raise browser.BrowserFailure('native-action')
