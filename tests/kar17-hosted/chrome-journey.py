#!/usr/bin/env python3
"""Candidate native Chrome test step for the dedicated owned Linux display."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

CHROME = '/opt/google/chrome/chrome'
XDO = '/usr/bin/xdotool'
XPROP = '/usr/bin/xprop'
XWININFO = '/usr/bin/xwininfo'
FOLDER_TITLE = 'Select the extension directory.'
PREF_COMMIT_WAIT_SECONDS = 20  # Chromium's default delayed commit interval is 10 seconds.
EXTENSION = 'Kareero Listing Preview'
# Chromium 158's primary menu action appends one exact site-access phrase.
EXTENSION_MENU_NAMES = frozenset({EXTENSION, EXTENSION + ', No access needed',
    EXTENSION + ', Ask on every visit. Select to change site permissions',
    EXTENSION + ', Always on this site. Select to change site permissions',
    EXTENSION + ', Always on all sites. Select to change site permissions'})
TOOLBAR_NAMES = frozenset({EXTENSION, EXTENSION + '\nWants access to this site',
    EXTENSION + '\nHas access to this site'})
LISTING = 'http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1'
TITLE = 'Kareero Fixture — Synthetic Research Associate'
EXCERPT = 'Synthetic vacancy for the local Kareero recruitment fixture.'
MANIFEST_SHA = '8c4d8aa3a375e9d289aa7ae0a847f8cfe0eec0e7e3849b0e50bcd8cd944caad0'
PROFILE_KEYS = frozenset({'chromePid', 'profileDir', 'extensionDir', 'display', 'xauthority'})
MAX_NODES = 3200
UTC_READ = re.compile(r'20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z \(UTC\)\Z')


PREVIEW_STATUS = {
    'Reading this listing…': 'READING',
    'Listing ready to review.': 'READY',
    'Kareero couldn’t read this tab. Keep viewing the page, or reopen the browser action on a supported listing and try again.': 'INACCESSIBLE',
    'Open a supported Odoo job listing, then try again.': 'UNSUPPORTED',
    'This listing couldn’t be verified. Open it from the Odoo jobs list and try again.': 'UNVERIFIABLE',
    'The page changed. Open the listing you want and read it again.': 'CHANGED',
    'Couldn’t read this listing right now. Try again.': 'UNAVAILABLE',
    'Reading took too long. Try again.': 'TIMEOUT',
}
PREVIEW_FIELDS = {'title': TITLE, 'excerpt': EXCERPT, 'listingUrl': LISTING,
    'source': 'Odoo Recruitment · Job 1', 'employer': 'Employer not identified on this listing.',
    'readAtLabel': 'Read at'}


def preview_observation(displayed):
    """Classify exact displayed names without exposing the names or other text."""
    statuses = {code for text, code in PREVIEW_STATUS.items() if text in displayed}
    result = {'binding': 'MATCHED', 'status': next(iter(statuses)) if len(statuses) == 1
              else ('MULTIPLE' if statuses else 'NONE_OBSERVED')}
    result.update({key: 'OBSERVED' if value in displayed else 'NOT_OBSERVED'
                   for key, value in PREVIEW_FIELDS.items()})
    result['timestamp'] = 'OBSERVED' if any(UTC_READ.fullmatch(item) for item in displayed) else 'NOT_OBSERVED'
    return result


def classify_scroll_movement(before, after):
    if before is None or after is None:return 'UNAVAILABLE'
    node,rect,viewport,client=before; node2,rect2,viewport2,client2=after
    if node!=node2 or viewport!=viewport2 or client!=client2 or (rect[0],rect[2],rect[3])!=(rect2[0],rect2[2],rect2[3]):return 'UNAVAILABLE'
    return 'MOVED' if rect[1]!=rect2[1] else 'UNCHANGED'


def unavailable_preview_observation():
    return {'binding': 'UNAVAILABLE', 'status': 'NOT_SAMPLED',
            **{key: 'NOT_SAMPLED' for key in (*PREVIEW_FIELDS, 'timestamp')}}


class Stop(Exception):
    pass


def need(condition, reason):
    if not condition:
        raise Stop(reason)


def read_owned(path, limit, *, private=False):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as leaf:
        file = os.fstat(leaf.fileno())
        need(stat.S_ISREG(file.st_mode) and file.st_nlink == 1 and file.st_uid == os.geteuid()
             and 0 < file.st_size <= limit and
             (not private or stat.S_IMODE(file.st_mode) == 0o600), 'SCOPED_FILE_UNAVAILABLE')
        body = leaf.read(limit + 1)
    need(len(body) == file.st_size, 'SCOPED_FILE_UNAVAILABLE')
    return body


def checked_scope(path):
    need(os.geteuid() > 0 and Path(path).is_absolute(), 'NONROOT_SCOPE_UNAVAILABLE')
    scope = json.loads(read_owned(path, 4096, private=True))
    need(type(scope) is dict and scope.keys() == PROFILE_KEYS and
         type(scope['chromePid']) is int and scope['chromePid'] > 0, 'SCOPE_UNAVAILABLE')
    for key in ('profileDir', 'extensionDir', 'xauthority'):
        value = scope[key]
        need(type(value) is str and Path(value).is_absolute() and os.path.realpath(value) == value,
             'SCOPE_UNAVAILABLE')
    need(type(scope['display']) is str and re.fullmatch(r':[0-9]{1,4}', scope['display']) and
         os.getenv('DISPLAY') == scope['display'] and os.getenv('XAUTHORITY') == scope['xauthority']
         and bool(os.getenv('DBUS_SESSION_BUS_ADDRESS')), 'DISPLAY_SCOPE_UNAVAILABLE')
    for key in ('profileDir', 'extensionDir'):
        folder = Path(scope[key]).lstat()
        need(stat.S_ISDIR(folder.st_mode) and folder.st_uid == os.geteuid(), 'SCOPE_UNAVAILABLE')
    read_owned(scope['xauthority'], 4096, private=True)
    manifest = read_owned(Path(scope['extensionDir']) / 'manifest.json', 16384)
    need(hashlib.sha256(manifest).hexdigest() == MANIFEST_SHA, 'INSTALLED_INPUT_UNAVAILABLE')
    return scope


def native(args, *, seconds=2, executable=XDO):
    child = subprocess.run([executable, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           check=False, timeout=seconds)
    need(child.returncode == 0 and len(child.stdout) <= 1024, 'NATIVE_INPUT_UNAVAILABLE')
    return child.stdout.decode('utf-8', 'strict').strip()


def client_geometry(window):
    """Bind the exact viewable client through C-locale X11 geometry."""
    need(type(window) is str and window.isascii() and window.isdecimal() and int(window)>0,'POINTER_GEOMETRY_UNAVAILABLE')
    try:
        child=subprocess.run([XWININFO,'-id',window],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=False,timeout=2,env={**os.environ,'LC_ALL':'C'})
        need(child.returncode==0 and len(child.stdout)<=8192,'POINTER_GEOMETRY_UNAVAILABLE')
        output=child.stdout.decode('utf-8','strict')
    except (OSError,UnicodeError,subprocess.TimeoutExpired) as exc:raise Stop('POINTER_GEOMETRY_UNAVAILABLE') from exc
    ids=re.findall(r'^xwininfo: Window id: (0x[0-9a-fA-F]{1,16})(?=\s|$)',output,re.MULTILINE)
    need(len(ids)==1 and int(ids[0],16)==int(window),'POINTER_GEOMETRY_UNAVAILABLE')
    values=[]
    for key in ('Absolute upper-left X','Absolute upper-left Y','Width','Height','Border width'):
        hits=re.findall(r'^\s*'+re.escape(key)+r':\s*(-?[0-9]{1,6})\s*$',output,re.MULTILINE)
        need(len(hits)==1,'POINTER_GEOMETRY_UNAVAILABLE');values.append(int(hits[0]))
    x,y,width,height,border=values
    visible=re.findall(r'^\s*Map State:\s*(\S+)\s*$',output,re.MULTILINE)
    need(visible==['IsViewable'] and 0<=border<=256 and 0<=x+border<=8192 and 0<=y+border<=8192
         and 0<width<=8192 and 0<height<=8192,'POINTER_GEOMETRY_UNAVAILABLE')
    return x+border,y+border,width,height


def is_folder_transient(parent, properties):
    lines = properties.splitlines()
    if len(lines) != 2 or lines[1] != '_NET_WM_WINDOW_TYPE = _NET_WM_WINDOW_TYPE_DIALOG':
        return False
    transient = re.fullmatch(r'WM_TRANSIENT_FOR: window id # (0x[0-9a-fA-F]{1,8})', lines[0])
    return transient is not None and int(transient[1], 16) == int(parent)


def process_start(pid, profile):
    proc = Path('/proc') / str(pid)
    need(os.readlink(proc / 'exe') == CHROME and proc.stat().st_uid == os.geteuid(), 'CHROME_IDENTITY_UNAVAILABLE')
    arguments = (proc / 'cmdline').read_bytes().split(b'\0')
    need(os.fsencode('--user-data-dir=' + profile) in arguments and
         not any(value in arguments for value in (b'--no-sandbox', b'--disable-setuid-sandbox',
                                                   b'--disable-seccomp-filter-sandbox')),
         'CHROME_IDENTITY_UNAVAILABLE')
    fields = (proc / 'stat').read_text(encoding='ascii').rsplit(')', 1)[1].split()
    need(len(fields) > 19 and fields[0] != 'Z', 'CHROME_IDENTITY_UNAVAILABLE')
    return fields[19]


class MenuFocusEvents:
    """Bounded private AT-SPI focus stream; it never attributes an event to a key."""
    LIMIT = 128

    def __init__(self, ax, application, primary, pid, context):
        self.ax, self.application, self.primary, self.pid, self.context = ax, application, primary, pid, context
        self.armed = False
        self.target = False
        self.failure = None
        self.count = 0
        self.listener = None
        try:
            self.listener = ax.EventListener.new(self.on_event, None)
            if not self.listener or not self.listener.register_with_app('object:state-changed:focused', None, application):
                self.failure = 'LISTENER_UNAVAILABLE'
        except Exception:
            self.failure = 'LISTENER_UNAVAILABLE'

    def on_event(self, event, *_args):
        self.count += 1
        if self.count > self.LIMIT:
            self.failure = 'OVERRUN'; return
        if not self.armed or self.failure:
            return
        try:
            if (event.type != 'object:state-changed:focused' or event.source is None
                    or event.source.get_process_id() != self.pid or event.detail1 not in (0, 1)):
                self.failure = 'FOREIGN_OR_UNKNOWN'; return
            if event.source == self.primary:
                if event.detail1 == 1:
                    self.target = True
                elif self.target:
                    self.failure = 'CONFLICT'
            elif self.target and event.detail1 == 1:
                self.failure = 'CONFLICT'
        except Exception:
            self.failure = 'FOREIGN_OR_UNKNOWN'

    def drain(self):
        if not self.listener or self.failure:
            return False
        try:
            for _ in range(self.LIMIT + 1):
                if not self.context.pending():
                    return not self.failure
                self.context.iteration(False)
            self.failure = 'OVERRUN'
        except Exception:
            self.failure = 'LISTENER_UNAVAILABLE'
        return False

    def arm(self):
        if not self.drain(): return False
        self.count = 0
        self.armed = True
        return True

    def close(self):
        if not self.listener:
            return True
        try:
            ok = self.listener.deregister('object:state-changed:focused')
        except Exception:
            ok = False
        self.listener = None
        if not ok:
            self.failure = 'CLEANUP_UNCONFIRMED'
        return bool(ok)


def classify_incoming_path(path, incoming, node, control, popup, listing):
    # Nearest among these two captured bound markers only; other documents are not sampled.
    try:
        forward = tuple(reversed(incoming))
        upward = tuple(path)
        def nearest_known(sequence):
            markers = []
            for label, document in (('POPUP', popup), ('LISTING', listing)):
                if document is None:
                    continue
                indices = [i for i, item in enumerate(sequence) if item == document]
                if len(indices) > 1:
                    return None
                if indices:
                    markers.append((indices[0], label))
            if not markers:
                return None
            markers.sort()
            if len(markers) > 1 and markers[0][0] == markers[1][0]:
                return None
            return markers[0]
        subject = 'READ_TARGET' if node == control else 'OTHER_FOCUSED'
        left, right = nearest_known(upward), nearest_known(forward)
        if left is None or right is None or left[1] != right[1]:
            return {'subject': subject, 'document': 'UNKNOWN', 'divergence': 'UNKNOWN'}
        a, label = left
        b, _ = right
        same_local = len(upward[:a + 1]) == len(forward[:b + 1]) and all(
            x == y for x, y in zip(upward[:a + 1], forward[:b + 1]))
        return {'subject': subject, 'document': label,
                'divergence': 'ABOVE_DOCUMENT' if same_local else 'LOCAL_CHAIN'}
    except Exception:
        return None


class Driver:
    def __init__(self, scope, atspi):
        self.scope = scope
        self.ax = atspi
        self.pid = scope['chromePid']
        self.start = process_start(self.pid, scope['profileDir'])
        self.expires = time.monotonic() + 70
        self.popup_uri = None
        self.application = None

    def bound_window(self):
        need(process_start(self.pid, self.scope['profileDir']) == self.start, 'CHROME_IDENTITY_CHANGED')
        need(time.monotonic() < self.expires, 'JOURNEY_DEADLINE')
        window = native(['getwindowfocus'])
        need(window.isascii() and window.isdecimal() and int(window) > 0 and
             native(['getwindowpid', window]) == str(self.pid), 'FOREGROUND_CHROME_UNAVAILABLE')
        return window

    def key(self, key, *, window=None, deadline=None, pre_dispatch=None):
        actual = self.bound_window()
        need(window is None or actual == window, 'FOREGROUND_CHROME_CHANGED')
        if pre_dispatch is not None:pre_dispatch()
        if deadline is None:
            native(['key', '--clearmodifiers', key])
        else:
            remaining=deadline-time.monotonic()
            need(remaining>0,'PREVIEW_SCROLL_UNAVAILABLE')
            native(['key', '--clearmodifiers', key],seconds=min(2,remaining))

    def type_text(self, text, *, window=None):
        actual = self.bound_window()
        need(window is None or actual == window, 'FOREGROUND_CHROME_CHANGED')
        native(['type', '--clearmodifiers', '--', text], seconds=5)

    def shown(self, node):
        return node.get_state_set().contains(self.ax.StateType.SHOWING)

    def nodes(self, root):
        pending = [root]
        total = 0
        while pending:
            need(time.monotonic() < self.expires, 'JOURNEY_DEADLINE')
            node = pending.pop()
            total += 1
            count = node.get_child_count()
            need(total <= MAX_NODES and 0 <= count <= 512, 'ACCESSIBILITY_TREE_UNAVAILABLE')
            yield node
            pending.extend(child for index in reversed(range(count))
                           if (child := node.get_child_at_index(index)) is not None)

    def roots(self, *, allow_absent=False):
        desktop = self.ax.get_desktop(0)
        need(desktop is not None and 0 <= desktop.get_child_count() <= 40, 'ACCESSIBILITY_BUS_UNAVAILABLE')
        owned = [app for index in range(desktop.get_child_count())
                 if (app := desktop.get_child_at_index(index)) is not None and app.get_process_id() == self.pid]
        if self.application is not None:
            # A native dialog can add another same-process application to the
            # registry. Never replace the originally bound browser application.
            owned = [app for app in owned if app == self.application]
        need(len(owned) <= 1, 'CHROME_ACCESSIBILITY_AMBIGUOUS')
        if allow_absent and not owned:
            return None
        need(len(owned) == 1, 'CHROME_ACCESSIBILITY_UNAVAILABLE')
        owned[0].clear_cache()
        return owned[0]

    def await_owned_accessibility(self):
        window = self.bound_window()
        application = self.await_value(lambda: self.roots(allow_absent=True),
                                       'CHROME_ACCESSIBILITY_UNAVAILABLE', seconds=8)
        need(self.bound_window() == window, 'FOREGROUND_CHROME_CHANGED')
        self.application = application
        return application

    def native_rect(self, node):
        item = node.get_component_iface()
        need(item is not None, 'ACCESSIBILITY_GEOMETRY_UNAVAILABLE')
        rect = item.get_extents(self.ax.CoordType.SCREEN)
        need(0 <= rect.x <= 8192 and 0 <= rect.y <= 8192 and 0 < rect.width <= 8192
             and 0 < rect.height <= 8192, 'ACCESSIBILITY_GEOMETRY_UNAVAILABLE')
        return rect

    def matching(self, names, roles, root=None):
        return [node for node in self.nodes(self.roots() if root is None else root)
                if self.shown(node) and node.get_role() in roles and node.get_name() in names]

    def selected(self, names, roles):
        found = [node for node in self.matching(names, roles)
                 if node.get_state_set().contains(self.ax.StateType.FOCUSED)]
        return found[0] if len(found) == 1 else None

    def await_value(self, outcome, reason, seconds=4):
        deadline = time.monotonic() + seconds
        while True:
            result = outcome()
            if result:
                return result
            need(time.monotonic() < deadline, reason)
            time.sleep(.15)

    def focus(self, names, roles, *, document=None, step='Tab', attempts=22):
        for index in range(attempts + 1):
            window = self.bound_window()
            found = self.selected(names, roles)
            if (found is not None and self.bound_window() == window and
                    (document is None or self.document_ancestor(found) == document)):
                return found, window
            if index < attempts:
                self.key(step)
                time.sleep(.10)
        raise Stop('NAMED_KEY_FOCUS_UNAVAILABLE')

    def click_install(self, names, roles):
        found = self.await_value(lambda: self.matching(names, roles), 'INSTALL_CONTROL_UNAVAILABLE')
        need(len(found) == 1, 'INSTALL_CONTROL_AMBIGUOUS')
        window = self.bound_window()
        rect = self.native_rect(found[0])
        need(self.bound_window() == window, 'FOREGROUND_CHROME_CHANGED')
        native(['mousemove', '--sync', str(rect.x + rect.width // 2), str(rect.y + rect.height // 2), 'click', '1'])
        return window

    def owned_folder_chooser(self, parent):
        try:
            window = self.bound_window()
            if window == parent or native(['getwindowname', window]) != FOLDER_TITLE:
                return None
            properties = native(['-notype', '-id', window, 'WM_TRANSIENT_FOR', '_NET_WM_WINDOW_TYPE'],
                                executable=XPROP)
            if is_folder_transient(parent, properties) and self.bound_window() == window:
                return window
        except Stop as exc:
            if str(exc) != 'FOREGROUND_CHROME_UNAVAILABLE':
                raise
        return None

    def goto(self, url):
        self.key('ctrl+l')
        self.await_value(lambda: self.selected({'Address and search bar'}, {self.ax.Role.ENTRY, self.ax.Role.TEXT}),
                         'ADDRESS_BAR_FOCUS_UNAVAILABLE')
        self.type_text(url)
        self.key('Return')

    def folder_read(self, args, deadline, *, executable=XDO):
        remaining=deadline-time.monotonic()
        if remaining<=0:return None
        try:return native(args,executable=executable,seconds=min(1,remaining))
        except Stop as exc:
            if str(exc)!='NATIVE_INPUT_UNAVAILABLE':raise
        except (OSError,UnicodeError,subprocess.SubprocessError):pass
        return None

    def folder_focus(self, allowed, deadline):
        """Classify unavailable reads separately from positive conflicting ownership."""
        def identity():
            try:current=process_start(self.pid,self.scope['profileDir'])
            except Stop:raise
            except (OSError,ValueError,IndexError,UnicodeError):raise Stop('CHROME_IDENTITY_UNAVAILABLE')
            need(current==self.start,'CHROME_IDENTITY_CHANGED')
        def number(value):
            return int(value) if type(value) is str and value.isascii() and value.isdecimal() and int(value)>0 else None
        identity()
        first=number(self.folder_read(['getwindowfocus'],deadline))
        if first is None:return None
        need(str(first) in allowed,'FOLDER_FOREIGN_WINDOW')
        owner=number(self.folder_read(['getwindowpid',str(first)],deadline))
        if owner is None:return None
        need(owner==self.pid,'FOLDER_FOREIGN_OWNER')
        second=number(self.folder_read(['getwindowfocus'],deadline))
        if second is None:return None
        need(str(second) in allowed,'FOLDER_FOREIGN_WINDOW')
        owner_after=number(self.folder_read(['getwindowpid',str(second)],deadline))
        if owner_after is None:return None
        need(owner_after==self.pid,'FOLDER_FOREIGN_OWNER')
        identity()
        if second!=first or time.monotonic()>deadline:return None
        return str(first)

    def rebind_folder_chooser(self, parent, chooser, *, seconds=2):
        """Retry only unavailable reads; never repeat an input dispatch."""
        deadline=min(self.expires,time.monotonic()+seconds)
        while time.monotonic()<deadline:
            current=self.folder_focus((chooser,),deadline)
            if current is not None:
                title=self.folder_read(['getwindowname',chooser],deadline)
                if title:
                    need(title==FOLDER_TITLE,'FOLDER_CHOOSER_BINDING_CHANGED')
                    props=self.folder_read(['-notype','-id',chooser,'WM_TRANSIENT_FOR','_NET_WM_WINDOW_TYPE'],deadline,executable=XPROP)
                    if props:
                        lines=props.splitlines()
                        valid=(len(lines)==2 and re.fullmatch(r'WM_TRANSIENT_FOR: window id # 0x[0-9a-fA-F]{1,8}',lines[0])
                               and re.fullmatch(r'_NET_WM_WINDOW_TYPE = _NET_WM_WINDOW_TYPE_[A-Z_]+',lines[1]))
                        if valid:
                            need(is_folder_transient(parent,props),'FOLDER_CHOOSER_BINDING_CHANGED')
                            if self.folder_focus((chooser,),deadline)==chooser:return
            remaining=deadline-time.monotonic()
            if remaining>0:time.sleep(min(.1,remaining))
        need(time.monotonic()<self.expires,'JOURNEY_DEADLINE')
        raise Stop('FOLDER_REBIND_UNAVAILABLE')

    def parent_returned(self, parent, chooser):
        deadline=min(self.expires,time.monotonic()+1)
        window=self.folder_focus((parent,chooser),deadline)
        return window==parent

    def post_install_parent(self, parent, *, seconds=3):
        """Rebind the original parent using read-only X11 queries only."""
        need(type(parent) is str and parent.isascii() and parent.isdecimal() and int(parent)>0,
             'POST_INSTALL_PARENT_UNAVAILABLE')
        need(time.monotonic()<self.expires,'JOURNEY_DEADLINE')
        deadline=min(self.expires,time.monotonic()+seconds)
        def identity():
            try:current=process_start(self.pid,self.scope['profileDir'])
            except Stop:raise
            except (OSError,ValueError,IndexError,UnicodeError):raise Stop('CHROME_IDENTITY_UNAVAILABLE')
            need(current==self.start,'CHROME_IDENTITY_CHANGED')
        def query(args):
            remaining=deadline-time.monotonic()
            if remaining<=0:return None
            try:return native(args,seconds=min(1.0,remaining))
            except Stop as exc:
                if str(exc)!='NATIVE_INPUT_UNAVAILABLE':raise
            except (OSError,UnicodeError,subprocess.SubprocessError):pass
            return None
        def number(value):
            return int(value) if type(value) is str and value.isascii() and value.isdecimal() and int(value)>0 else None
        while time.monotonic()<deadline:
            need(time.monotonic()<self.expires,'JOURNEY_DEADLINE')
            identity()
            first=number(query(['getwindowfocus']))
            if first is not None and first!=int(parent):raise Stop('POST_INSTALL_FOREIGN_WINDOW')
            if first is not None:
                owner=number(query(['getwindowpid',str(first)]))
                if owner is not None and owner!=self.pid:raise Stop('POST_INSTALL_FOREIGN_OWNER')
                if owner is not None:
                    second=number(query(['getwindowfocus']))
                    if second is not None and second!=int(parent):raise Stop('POST_INSTALL_FOREIGN_WINDOW')
                    if second is not None:
                        owner_after=number(query(['getwindowpid',str(second)]))
                        if owner_after is not None and owner_after!=self.pid:raise Stop('POST_INSTALL_FOREIGN_OWNER')
                        if owner_after is not None:
                            identity()
                            if time.monotonic()<=deadline:return
            remaining=deadline-time.monotonic()
            if remaining>0:time.sleep(min(.1,remaining))
        need(time.monotonic()<self.expires,'JOURNEY_DEADLINE')
        raise Stop('POST_INSTALL_PARENT_UNAVAILABLE')

    def installed_id(self):
        identifiers = set()
        for filename in ('Preferences', 'Secure Preferences'):
            source = Path(self.scope['profileDir']) / 'Default' / filename
            if source.is_file():
                values = json.loads(read_owned(source, 2 * 1024 * 1024)).get('extensions', {}).get('settings', {})
                if isinstance(values, dict):
                    for key, item in values.items():
                        if (isinstance(key, str) and re.fullmatch(r'[a-p]{32}', key) and isinstance(item, dict)
                                and item.get('path') == self.scope['extensionDir']):
                            identifiers.add(key)
        need(len(identifiers) <= 1, 'INSTALLED_ID_AMBIGUOUS')
        return next(iter(identifiers), None)

    def install(self, facts):
        self.goto('chrome://extensions/')
        need(self.installed_id() is None, 'PREEXISTING_EXTENSION_UNAVAILABLE')
        toggle_roles = {self.ax.Role.TOGGLE_BUTTON, self.ax.Role.CHECK_BOX}
        if switch := getattr(self.ax.Role, 'SWITCH', None):
            toggle_roles.add(switch)
        toggle = self.await_value(lambda: self.matching({'Developer mode'}, toggle_roles),
                                  'DEVELOPER_MODE_CONTROL_UNAVAILABLE')
        need(len(toggle) == 1, 'INSTALL_CONTROL_AMBIGUOUS')
        if not toggle[0].get_state_set().contains(self.ax.StateType.CHECKED):
            self.click_install({'Developer mode'}, toggle_roles)
        parent = self.click_install({'Load unpacked'}, {self.ax.Role.PUSH_BUTTON})
        chooser = self.await_value(lambda: self.owned_folder_chooser(parent), 'FOLDER_CHOOSER_UNAVAILABLE', seconds=8)
        facts['nativeFolderChooser'] = 'SAME_CHROME_X11_TRANSIENT_OBSERVED'
        facts['folderStep']='CHOOSER_BOUND'
        self.rebind_folder_chooser(parent,chooser)
        facts['folderStep']='LOCATION_ATTEMPTED'
        self.key('ctrl+l', window=chooser)
        facts['folderStep']='LOCATION_RETURNED'
        time.sleep(.2)
        self.rebind_folder_chooser(parent,chooser)
        facts['folderStep']='SELECT_ATTEMPTED'
        self.key('ctrl+a', window=chooser)
        facts['folderStep']='SELECT_RETURNED'
        self.rebind_folder_chooser(parent,chooser)
        facts['folderStep']='TEXT_ATTEMPTED'
        self.type_text(self.scope['extensionDir'], window=chooser)
        facts['folderStep']='TEXT_RETURNED'
        time.sleep(.2)
        self.rebind_folder_chooser(parent,chooser)
        facts['folderStep']='RETURN_ATTEMPTED'
        self.key('Return', window=chooser)
        facts['folderStep']='RETURN_RETURNED'
        facts['folderStep']='PARENT_WAIT'
        self.await_value(lambda: self.parent_returned(parent,chooser), 'FOLDER_PARENT_RETURN_UNAVAILABLE', seconds=6)
        facts['nativeFolderResult'] = 'CHROME_PARENT_FOREGROUND_OBSERVED'
        facts['folderStep']='PARENT_CONFIRMED'
        identifier = self.await_value(self.installed_id, 'INSTALLED_ID_UNAVAILABLE', seconds=PREF_COMMIT_WAIT_SECONDS)
        facts['installIdObservation'] = 'PROFILE_PATH_ID_OBSERVED'
        self.post_install_parent(parent)
        return identifier

    def ancestors(self, node):
        for _ in range(20):
            if node is None:
                return
            yield node
            node = node.get_parent()

    def document_ancestor(self, node):
        return next((parent for parent in self.ancestors(node)
                     if parent.get_role() == self.ax.Role.DOCUMENT_WEB), None)

    def shown_documents(self, uri):
        found = []
        for node in self.nodes(self.roots()):
            if node.get_role() == self.ax.Role.DOCUMENT_WEB and self.shown(node):
                # Chromium's Aura Linux document adapter exposes the runtime URI.
                document = node.get_document_iface()
                if document is not None and document.get_document_attribute_value('URI') == uri:
                    found.append(node)
        return found

    def matches_window(self, node, window, *, allow_alert=False, diagnostic=False):
        try:geometry = native(['getwindowgeometry', '--shell', window])
        except Stop as exc:
            if diagnostic and str(exc)=='NATIVE_INPUT_UNAVAILABLE':raise Stop('MENU_NATIVE_GEOMETRY_UNAVAILABLE')
            raise
        except (OSError,UnicodeError,subprocess.SubprocessError):
            if diagnostic:raise Stop('MENU_NATIVE_GEOMETRY_UNAVAILABLE')
            raise
        fields = {}
        for line in geometry.splitlines():
            if match := re.fullmatch(r'(WINDOW|X|Y|WIDTH|HEIGHT|SCREEN)=(-?[0-9]+)', line):
                fields[match[1]] = int(match[2])
        need(set(fields) == {'WINDOW', 'X', 'Y', 'WIDTH', 'HEIGHT', 'SCREEN'} and
             fields['WINDOW'] == int(window), 'NATIVE_GEOMETRY_UNAVAILABLE')
        roles = {self.ax.Role.FRAME, self.ax.Role.WINDOW, self.ax.Role.DIALOG}
        if allow_alert: roles.add(self.ax.Role.ALERT)
        geometry_unavailable=False
        for parent in self.ancestors(node):
            if (parent.get_role() not in roles or not self.shown(parent) or
                    not parent.get_state_set().contains(self.ax.StateType.ACTIVE)):
                continue
            try:
                rect = self.native_rect(parent)
            except Stop as exc:
                if diagnostic and str(exc)=='ACCESSIBILITY_GEOMETRY_UNAVAILABLE':geometry_unavailable=True
                continue
            if (abs(rect.x - fields['X']) <= 2 and abs(rect.y - fields['Y']) <= 2 and
                    abs(rect.width - fields['WIDTH']) <= 2 and abs(rect.height - fields['HEIGHT']) <= 2):
                return True
        if diagnostic and geometry_unavailable:raise Stop('MENU_AX_GEOMETRY_UNAVAILABLE')
        return False

    def showing_bound_document(self, uri):
        window = self.bound_window()
        documents = self.shown_documents(uri)
        if len(documents) != 1 or not self.matches_window(documents[0], window):
            return None
        return (documents[0], window) if self.bound_window() == window else None

    def activate_selected(self, captured, names, roles, *, document=None, extension_menu=False):
        previous, window = captured
        need(self.bound_window() == window, 'FOREGROUND_CHROME_CHANGED')
        node = self.selected(names, roles)
        need(node is not None and node == previous and self.matches_window(node, window),
             'NAMED_ACTION_BINDING_UNAVAILABLE')
        if document is not None:
            current = self.showing_bound_document(self.popup_uri)
            need(current == (document, window) and self.document_ancestor(node) == document,
                 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        if extension_menu:
            need(self.is_extensions_menu_action(node, window), 'NAMED_ACTION_BINDING_UNAVAILABLE')
        self.key('Return', window=window)

    def is_extensions_menu_action(self, node, window):
        # The browser-owned dialog/menu and its manage button distinguish the
        # primary action from page content and from secondary extension controls.
        if (self.bound_window() != window or self.document_ancestor(node) is not None
                or node.get_role() != self.ax.Role.PUSH_BUTTON or node.get_name() not in EXTENSION_MENU_NAMES
                or not self.matches_window(node, window)):
            return False
        for parent in self.ancestors(node):
            if parent.get_role() not in (self.ax.Role.DIALOG, self.ax.Role.MENU) or not self.shown(parent):
                continue
            manage = self.matching({'Manage extensions', 'Manage Extensions'}, {self.ax.Role.PUSH_BUTTON}, root=parent)
            if (len(manage) == 1 and self.document_ancestor(manage[0]) is None
                    and self.matches_window(manage[0], window) and self.bound_window() == window):
                return True
        return False

    def menu_snapshot(self):
        """Brief passive observation after Return, before menu traversal."""
        deadline=min(time.monotonic()+1.2,self.expires-.25)
        while True:
            sample=self._menu_sample()
            if sample['menu']=='MULTIPLE' or (sample['menu']=='ONE' and sample['primary'] in ('ONE','MULTIPLE')):return sample
            remaining=deadline-time.monotonic()
            if remaining<=0:return sample
            time.sleep(min(.15,remaining))

    def _menu_path(self, node):
        path=[]
        try:
            while node is not None and len(path)<20:
                if any(node==prior for prior in path):return None
                path.append(node);node=node.get_parent()
        except Stop:raise
        except Exception:return None
        return path if node is None else None

    def _menu_sample(self):
        window=self.bound_window();self.menu_binding=None
        base={'phase':'AFTER_MENU_RETURN_BEFORE_TRAVERSAL','menu':'ZERO','primary':'NOT_SAMPLED',
              'sameWindow':'NOT_SAMPLED','focus':'NOT_SAMPLED'}
        def stop_issue(code):
            base.update(menu='MULTIPLE',primary='NOT_SAMPLED',sameWindow='NOT_SAMPLED',focus='NOT_SAMPLED',issue=code)
            if self.bound_window()!=window:raise Stop('FOREGROUND_CHROME_CHANGED')
            return base
        try:
            candidates=[]
            for node in self.nodes(self.roots()):
                if node.get_role() not in (self.ax.Role.DIALOG,self.ax.Role.MENU,self.ax.Role.ALERT) or not self.shown(node):
                    continue
                path=self._menu_path(node)
                if path is None:return stop_issue('MENU_PARENT_UNAVAILABLE')
                if any(parent.get_role()==self.ax.Role.DOCUMENT_WEB for parent in path):continue
                manage=self.matching({'Manage extensions','Manage Extensions'},{self.ax.Role.PUSH_BUTTON},root=node)
                if not manage:continue
                if len(manage)!=1:
                    return stop_issue('MANAGE_DISTINCT' if any(item!=manage[0] for item in manage[1:]) else 'MANAGE_DUPLICATE_NODE')
                sentinel_path=self._menu_path(manage[0])
                if sentinel_path is None:return stop_issue('MENU_PARENT_UNAVAILABLE')
                if any(parent.get_role()==self.ax.Role.DOCUMENT_WEB for parent in sentinel_path):return stop_issue('MANAGE_DOCUMENT')
                if not self.matches_window(manage[0],window,allow_alert=True,diagnostic=True):return stop_issue('MANAGE_WINDOW_UNMATCHED')
                aliases=[prior for prior in candidates if node==prior[0]]
                if aliases:
                    if (len(aliases)!=1 or aliases[0][1]!=manage[0] or len(aliases[0][2])!=len(path)
                            or any(previous!=current for previous,current in zip(aliases[0][2],path))):
                        return stop_issue('MENU_DUPLICATE_CHANGED')
                    if self.bound_window()!=window:raise Stop('FOREGROUND_CHROME_CHANGED')
                    continue
                candidates.append((node,manage[0],path))
            if self.bound_window()!=window:raise Stop('FOREGROUND_CHROME_CHANGED')
            if not candidates:return base
            if any(candidate[1]!=candidates[0][1] for candidate in candidates):return stop_issue('MANAGE_DISTINCT')
            if any(not (a[0] in b[2] or b[0] in a[2]) for i,a in enumerate(candidates) for b in candidates[i+1:]):
                return stop_issue('MENU_NON_CHAIN')
            base['menu']='ONE'
            broad=min(candidates,key=lambda candidate:len(candidate[2]))
            primary=self.matching(EXTENSION_MENU_NAMES,{self.ax.Role.PUSH_BUTTON},root=broad[0])
            base['primary']='ONE' if len(primary)==1 else ('MULTIPLE' if len(primary)>1 else 'ZERO')
            if len(primary)>1:base['issue']='PRIMARY_MULTIPLE'
            if len(primary)==1:
                path=self._menu_path(primary[0]); sentinel_path=self._menu_path(candidates[0][1])
                if path is None or sentinel_path is None:return stop_issue('PRIMARY_PARENT_UNAVAILABLE')
                if any(parent.get_role()==self.ax.Role.DOCUMENT_WEB for parent in path):return stop_issue('PRIMARY_DOCUMENT')
                eligible=[candidate for candidate in candidates if candidate[0] in path and candidate[0] in sentinel_path]
                if not eligible:return stop_issue('PRIMARY_OUTSIDE_CHAIN')
                narrow=max(eligible,key=lambda candidate:len(candidate[2]))
                matches=self.matches_window(primary[0],window,allow_alert=True,diagnostic=True)
                base['sameWindow']='MATCHED' if matches else 'NOT_MATCHED'
                base['focus']='FOCUSED' if primary[0].get_state_set().contains(self.ax.StateType.FOCUSED) else 'NOT_FOCUSED'
                if matches:self.menu_binding=(narrow[0],narrow[1],primary[0],window)
                else:base['issue']='PRIMARY_WINDOW_UNMATCHED'
            if self.bound_window()!=window:raise Stop('FOREGROUND_CHROME_CHANGED')
            return base
        except Stop as exc:
            if str(exc) not in ('NATIVE_GEOMETRY_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE',
                                'MENU_NATIVE_GEOMETRY_UNAVAILABLE','MENU_AX_GEOMETRY_UNAVAILABLE'):
                raise
            if self.bound_window()!=window:raise Stop('FOREGROUND_CHROME_CHANGED')
            return {'phase':'AFTER_MENU_RETURN_BEFORE_TRAVERSAL','menu':'UNAVAILABLE','primary':'NOT_SAMPLED',
                    'sameWindow':'NOT_SAMPLED','focus':'NOT_SAMPLED','issue':'GEOMETRY_UNAVAILABLE'}

    def keyboard_listing_sample(self,window):
        expected=getattr(self,'keyboard_listing',None)
        if type(expected) is not tuple or len(expected)!=3 or expected[1]!=window:return 'UNAVAILABLE'
        try:
            found=self.showing_bound_document(LISTING)
            if found is None:return 'UNAVAILABLE'
            if found!=(expected[0],window):return 'CHANGED'
            headings=self.matching({TITLE},{self.ax.Role.HEADING},root=expected[0])
            if len(headings)!=1:return 'UNAVAILABLE'
            if headings[0]!=expected[2]:return 'CHANGED'
            if self.bound_window()!=window:raise Stop('FOREGROUND_CHROME_CHANGED')
            return 'MATCHED'
        except Stop:raise
        except Exception:return 'UNAVAILABLE'

    def menu_focused_identity(self,binding):
        """Classify only focused aliases of the already bound primary."""
        menu,sentinel,primary,window=binding
        self.keyboard_focus_conflict=None
        def conflict(issue):self.keyboard_focus_conflict=issue;return 'CONFLICT'
        try:
            if self.bound_window()!=window:raise Stop('FOREGROUND_CHROME_CHANGED')
            path=self._menu_path(primary)
            if path is None:return 'UNAVAILABLE'
            if menu not in path:return conflict('PRIMARY_ANCESTRY_MISMATCH')
            focused=[node for node in self.nodes(self.roots()) if self.shown(node)
                     and node.get_state_set().contains(self.ax.StateType.FOCUSED)]
            if not focused:return 'ZERO'
            for node in focused:
                if node!=primary:
                    other_path=self._menu_path(node)
                    if other_path is None:return conflict('OTHER_FOCUS_PATH_UNAVAILABLE')
                    if self.document_ancestor(node) is not None:return conflict('OTHER_FOCUS_DOCUMENT')
                    return conflict('OTHER_FOCUS_SAME_MENU' if menu in other_path else 'OTHER_FOCUS_OUTSIDE_MENU')
                current=self._menu_path(node)
                if current is None:return 'UNAVAILABLE'
                if len(current)!=len(path) or any(a!=b for a,b in zip(current,path)):return conflict('ALIAS_PATH_CHANGED')
                if self.document_ancestor(node) is not None:return conflict('PRIMARY_DOCUMENT')
                if not self.matches_window(node,window,allow_alert=True,diagnostic=True):return conflict('PRIMARY_WINDOW_MISMATCH')
            if self.bound_window()!=window:raise Stop('FOREGROUND_CHROME_CHANGED')
            return 'ALIASES' if len(focused)>1 else 'ONE'
        except Stop as exc:
            if str(exc) in ('NATIVE_GEOMETRY_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE',
                            'MENU_NATIVE_GEOMETRY_UNAVAILABLE','MENU_AX_GEOMETRY_UNAVAILABLE'):
                return 'UNAVAILABLE'
            raise
        except Exception:return 'UNAVAILABLE'

    def listing_competing_focus(self, binding):
        """Accept only the primary plus focus nodes on the captured listing path."""
        menu, _sentinel, primary, window = binding
        listing = getattr(self, 'keyboard_listing', None)
        if type(listing) is not tuple or len(listing) != 3 or listing[1] != window:
            return False
        try:
            if self.bound_window() != window: return False
            focused = [node for node in self.nodes(self.roots()) if self.shown(node)
                       and node.get_state_set().contains(self.ax.StateType.FOCUSED)]
            if not any(node == primary for node in focused): return False
            others = [node for node in focused if node != primary]
            if not others: return False
            primary_path = self._menu_path(primary)
            if primary_path is None or menu not in primary_path or self.document_ancestor(primary) is not None:
                return False
            for node in focused:
                if node == primary:
                    path = self._menu_path(node)
                    if path is None or len(path) != len(primary_path) or any(a != b for a,b in zip(path,primary_path)):
                        return False
            if not self.matches_window(primary, window, allow_alert=True, diagnostic=True): return False
            for node in others:
                path = self._menu_path(node)
                if path is None or self.document_ancestor(node) != listing[0]: return False
                indices = [i for i, ancestor in enumerate(path) if ancestor == listing[0]]
                if len(indices) != 1: return False
                for child, parent in zip(path[:indices[0]], path[1:indices[0] + 1]):
                    count = parent.get_child_count()
                    if not 0 <= count <= 512: return False
                    if sum(parent.get_child_at_index(i) == child for i in range(count)) != 1: return False
            return self.bound_window() == window
        except Stop: raise
        except Exception: return False

    def focus_menu_action(self, binding, *, attempts=6, facts=None, visit='FIRST'):
        facts = {} if facts is None else facts
        witness = None
        if binding is not None and getattr(self, 'application', None) is not None:
            try:
                from gi.repository import GLib
                witness = MenuFocusEvents(self.ax, self.application, binding[2], self.pid,
                                          GLib.MainContext.default())
                if witness.failure: facts['keyboardFocusEvent'] = witness.failure
            except Exception:
                facts['keyboardFocusEvent'] = 'LISTENER_UNAVAILABLE'
        try:
            return self._focus_menu_action(binding, attempts=attempts, facts=facts, visit=visit, witness=witness)
        finally:
            if witness is not None and not witness.close():
                facts['keyboardFocusEvent'] = 'CLEANUP_UNCONFIRMED'
                raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')

    def _focus_menu_action(self, binding, *, attempts=6, facts=None, visit='FIRST', witness=None):
        """Resample unavailable bindings without repeating any dispatched input."""
        facts={} if facts is None else facts
        returned=0;deadline=min(self.expires,time.monotonic()+8)
        def mark(phase,result):facts['keyboardTraversal']={'visit':visit,'phase':phase,'result':result,'downReturned':returned}
        if binding is None:mark('SAMPLE','UNAVAILABLE');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
        menu,sentinel,primary,window=binding
        def sample():
            while time.monotonic()<deadline:
                mark('SAMPLE','CHECKING')
                try:foreground=self.folder_focus((window,),deadline)
                except Stop as exc:
                    if str(exc) in ('FOLDER_FOREIGN_WINDOW','FOLDER_FOREIGN_OWNER','CHROME_IDENTITY_CHANGED'):
                        mark('SAMPLE','CHANGED')
                    raise
                if foreground is None:
                    mark('SAMPLE','UNAVAILABLE');time.sleep(.1);continue
                try:snapshot=self._menu_sample()
                except Stop as exc:
                    if str(exc) in ('FOREGROUND_CHROME_CHANGED','CHROME_IDENTITY_CHANGED'):
                        mark('SAMPLE','CHANGED');raise
                    if str(exc)=='FOREGROUND_CHROME_UNAVAILABLE':
                        mark('SAMPLE','UNAVAILABLE');raise
                    if str(exc) not in ('NATIVE_INPUT_UNAVAILABLE','CHROME_ACCESSIBILITY_UNAVAILABLE'):
                        raise
                    mark('SAMPLE','UNAVAILABLE');time.sleep(.1);continue
                if snapshot.get('menu')=='MULTIPLE' or snapshot.get('primary')=='MULTIPLE':
                    mark('SAMPLE','AMBIGUOUS');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                if (snapshot.get('menu')=='ONE' and snapshot.get('primary')=='ONE' and snapshot.get('sameWindow')=='NOT_MATCHED'):
                    mark('SAMPLE','CHANGED');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                if (snapshot.get('menu')=='ONE' and snapshot.get('primary')=='ONE' and snapshot.get('sameWindow')=='MATCHED'):
                    if self.menu_binding!=binding:
                        mark('SAMPLE','CHANGED');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                    return snapshot
                mark('SAMPLE','UNAVAILABLE');time.sleep(.1)
            mark('SAMPLE','TIMEOUT');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
        def stop_conflict():
            issue=getattr(self,'keyboard_focus_conflict',None)
            confirm=min(self.expires,time.monotonic()+4)
            try:
                if (issue and self.folder_focus((window,),confirm)==window and self.keyboard_listing_sample(window)=='MATCHED'):
                    snapshot=self._menu_sample()
                    if (self.menu_binding==binding and snapshot.get('menu')=='ONE' and snapshot.get('primary')=='ONE'
                            and snapshot.get('sameWindow')=='MATCHED' and snapshot.get('focus')=='FOCUSED'
                            and self.menu_focused_identity(binding)=='CONFLICT' and self.keyboard_focus_conflict==issue
                            and self.keyboard_listing_sample(window)=='MATCHED' and self.folder_focus((window,),confirm)==window
                            and time.monotonic()<confirm):
                        facts['keyboardFocusConflict']=issue
            except Stop as exc:
                if str(exc)=='JOURNEY_DEADLINE':mark('FOCUS','TIMEOUT');raise
                if str(exc) in ('FOLDER_FOREIGN_WINDOW','FOLDER_FOREIGN_OWNER','FOREGROUND_CHROME_CHANGED','CHROME_IDENTITY_CHANGED'):
                    mark('FOCUS','CHANGED');raise
            except Exception:pass
            mark('FOCUS','CHANGED');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
        def focused_match():
            if witness is not None and witness.armed and not witness.drain():
                facts['keyboardFocusEvent'] = witness.failure or 'LISTENER_UNAVAILABLE'
                return 'CONFLICT'
            match = self.menu_focused_identity(binding)
            if match != 'CONFLICT' or witness is None or not witness.armed:
                if witness is not None and witness.target and match != 'CONFLICT':
                    facts['keyboardFocusEvent'] = 'TARGET_OBSERVED'
                return match
            if not witness.drain():
                facts['keyboardFocusEvent'] = witness.failure or 'LISTENER_UNAVAILABLE'
                return match
            if not witness.target:
                facts['keyboardFocusEvent'] = 'ARMED_NO_TARGET'
                return 'PENDING_EVENT' if self.listing_competing_focus(binding) else match
            if not self.listing_competing_focus(binding):
                facts['keyboardFocusEvent'] = 'COMPETING_FOCUS_UNQUALIFIED'
                return match
            facts['keyboardFocusEvent'] = 'LISTING_EVENT_QUALIFIED'
            self.keyboard_focus_conflict = None
            return 'LISTING_EVENT'
        while True:
            snapshot=sample()
            mark('LISTING','CHECKING')
            try:listing=self.keyboard_listing_sample(window)
            except Stop as exc:
                if str(exc) in ('FOREGROUND_CHROME_CHANGED','CHROME_IDENTITY_CHANGED'):mark('LISTING','CHANGED')
                raise
            if listing=='CHANGED':mark('LISTING','CHANGED');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
            if listing!='MATCHED':
                mark('LISTING','UNAVAILABLE')
                if time.monotonic()>=deadline:mark('LISTING','TIMEOUT');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                time.sleep(.1);continue
            snapshot=sample()
            mark('FOCUS','CHECKING')
            if snapshot['focus']=='FOCUSED':
                while True:
                    mark('FOCUS','CHECKING');match=focused_match();facts['keyboardFocusMatch']=match
                    if match=='CONFLICT':stop_conflict()
                    if match in ('ONE','ALIASES','LISTING_EVENT'):
                        mark('LISTING','CHECKING')
                        try:listing=self.keyboard_listing_sample(window)
                        except Stop as exc:
                            if str(exc) in ('FOREGROUND_CHROME_CHANGED','CHROME_IDENTITY_CHANGED'):mark('LISTING','CHANGED')
                            raise
                        if listing=='CHANGED':mark('LISTING','CHANGED');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                        if listing=='MATCHED':
                            again=sample()
                            if again['focus']!='FOCUSED':mark('FOCUS','CHANGED');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                            mark('FOCUS','CHECKING');match=focused_match();facts['keyboardFocusMatch']=match
                            if match=='CONFLICT':stop_conflict()
                            if match in ('ONE','ALIASES','LISTING_EVENT') and time.monotonic()<deadline:
                                def event_guard():
                                    if (not witness.drain() or not witness.target
                                            or self.keyboard_listing_sample(window) != 'MATCHED'
                                            or sample().get('focus') != 'FOCUSED'
                                            or focused_match() != 'LISTING_EVENT' or not witness.drain()):
                                        facts['keyboardFocusEvent']=witness.failure or 'COMPETING_FOCUS_UNQUALIFIED'
                                        mark('FOCUS','CHANGED');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                                    if time.monotonic() >= deadline:
                                        mark('FOCUS','TIMEOUT');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                                    if self.bound_window() != window:
                                        mark('FOCUS','CHANGED');raise Stop('FOREGROUND_CHROME_CHANGED')
                                    if time.monotonic() >= deadline:
                                        mark('FOCUS','TIMEOUT');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                                if self.bound_window()!=window:mark('FOCUS','CHANGED');raise Stop('FOREGROUND_CHROME_CHANGED')
                                mark('ACTION','ENTERED')
                                if match=='LISTING_EVENT': self.key('Return',window=window,pre_dispatch=event_guard)
                                else: self.key('Return',window=window)
                                mark('ACTION','RETURNED')
                                return
                    if time.monotonic()>=deadline:mark('FOCUS','TIMEOUT');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                    time.sleep(.1);again=sample()
                    if again['focus']!='FOCUSED':mark('FOCUS','CHANGED');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
            if snapshot['focus']!='NOT_FOCUSED':mark('FOCUS','UNAVAILABLE');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
            mark('FOCUS','NOT_FOCUSED')
            if witness is not None and not witness.armed and not witness.failure:
                if (witness.drain() and self.keyboard_listing_sample(window)=='MATCHED'
                        and sample().get('focus')=='NOT_FOCUSED' and witness.arm()):
                    facts['keyboardFocusEvent']='ARMED_NO_TARGET'
                else:
                    facts['keyboardFocusEvent']=witness.failure or 'PREARM_UNAVAILABLE'
            if witness is not None and witness.armed:
                if not witness.drain():
                    facts['keyboardFocusEvent']=witness.failure or 'LISTENER_UNAVAILABLE'
                    mark('FOCUS','CHANGED');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                if witness.target:
                    facts['keyboardFocusEvent']='TARGET_OBSERVED'
                    if time.monotonic()>=deadline:
                        mark('FOCUS','TIMEOUT');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
                    time.sleep(.1);continue
            if returned>=attempts:raise Stop('NAMED_KEY_FOCUS_UNAVAILABLE')
            if time.monotonic()>=deadline:mark('FOCUS','TIMEOUT');raise Stop('NAMED_ACTION_BINDING_UNAVAILABLE')
            mark('DOWN','ENTERED');self.key('Down',window=window);returned+=1;mark('DOWN','RETURNED');time.sleep(.10)

    def visible_text(self, root):
        return {node.get_name().strip() for node in self.nodes(root) if self.shown(node) and node.get_name()}

    def pin_toolbar(self, identifier, facts):
        """Use the owned extension details control; do not mutate profile state directly."""
        need(type(identifier) is str and re.fullmatch(r'[a-p]{32}',identifier), 'PIN_DETAILS_UNAVAILABLE')
        uri='chrome://extensions/?id='+identifier
        self.goto(uri)
        bound=self.await_value(lambda:self.showing_bound_document(uri),'PIN_DETAILS_UNAVAILABLE',seconds=8)
        document,window=bound
        roles={self.ax.Role.TOGGLE_BUTTON,self.ax.Role.CHECK_BOX}
        if switch:=getattr(self.ax.Role,'SWITCH',None):roles.add(switch)
        def target(*, waiting=False):
            need(self.showing_bound_document(uri)==bound and self.bound_window()==window,'PIN_DETAILS_CHANGED')
            headings=self.matching({EXTENSION},{self.ax.Role.HEADING},root=document)
            if not headings and waiting:return None
            need(len(headings)==1,'PIN_EXTENSION_UNAVAILABLE')
            controls=self.matching({'Pin to toolbar'},roles,root=document)
            if not controls and waiting:return None
            need(len(controls)==1,'PIN_CONTROL_UNAVAILABLE')
            node=controls[0]
            need(self.document_ancestor(node)==document and self.matches_window(node,window), 'PIN_CONTROL_UNAVAILABLE')
            state=node.get_state_set()
            need(state.contains(self.ax.StateType.ENABLED) and state.contains(self.ax.StateType.SENSITIVE)
                 and state.contains(self.ax.StateType.CHECKABLE), 'PIN_CONTROL_UNAVAILABLE')
            return node
        control=self.await_value(lambda:target(waiting=True),'PIN_CONTROL_UNAVAILABLE',seconds=5)
        was_checked=control.get_state_set().contains(self.ax.StateType.CHECKED)
        facts['toolbarPinBefore']='CHECKED' if was_checked else 'UNCHECKED'
        if not was_checked:
            for i in range(41):
                current=target()
                need(current==control,'PIN_CONTROL_CHANGED')
                if current.get_state_set().contains(self.ax.StateType.FOCUSED):break
                need(i<40,'PIN_FOCUS_UNAVAILABLE')
                self.key('Tab',window=window);time.sleep(.1)
            need(target()==control and self.selected({'Pin to toolbar'},roles)==control
                 and control.get_state_set().contains(self.ax.StateType.FOCUSED), 'PIN_CONTROL_CHANGED')
            self.key('space',window=window)
            facts['toolbarPinAction']='NATIVE_DISPATCH_RETURNED'
            def checked():
                current=target()
                need(current==control,'PIN_CONTROL_CHANGED')
                return current.get_state_set().contains(self.ax.StateType.CHECKED)
            self.await_value(checked,'PIN_NOT_CONFIRMED',seconds=5)
        need(target()==control and control.get_state_set().contains(self.ax.StateType.CHECKED),'PIN_NOT_CONFIRMED')
        facts['toolbarPinAfter']='CHECKED'
        facts['toolbarSetup']='DETAILS_PIN_OBSERVED'

    def open_popup(self, facts):
        facts['toolbarStep'] = 'TOOLBAR_ENTRY_FOCUS'
        self.key('F10')
        roles = {self.ax.Role.PUSH_BUTTON, self.ax.Role.PUSH_BUTTON_MENU, self.ax.Role.MENU_ITEM, self.ax.Role.TOGGLE_BUTTON}
        names = TOOLBAR_NAMES
        entry = self.focus(names, roles, step='shift+Tab', attempts=12)
        node,window=entry
        def toolbar_bound():
            return (self.bound_window()==window and self.document_ancestor(node) is None
                    and self.selected(names,roles)==node and self.matches_window(node,window)
                    and any(parent.get_role()==self.ax.Role.TOOL_BAR and self.shown(parent)
                            for parent in self.ancestors(node)))
        need(toolbar_bound() and toolbar_bound(), 'PINNED_TOOLBAR_BINDING_UNAVAILABLE')
        self.activate_selected(entry, names, roles)
        facts['toolbarStep'] = 'POPUP_DOCUMENT_BINDING'
        return self.await_value(lambda: self.showing_bound_document(self.popup_uri),
                                'TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE')

    def open_unpinned_popup(self, facts, progress):
        facts.pop('keyboardTraversal',None)
        facts.pop('keyboardFocusMatch',None)
        facts.pop('keyboardFocusConflict',None)
        facts.pop('keyboardFocusEvent',None)
        facts['toolbarStep'] = 'TOOLBAR_ENTRY_FOCUS'
        self.key('F10')
        roles = {self.ax.Role.PUSH_BUTTON, self.ax.Role.PUSH_BUTTON_MENU, self.ax.Role.MENU_ITEM, self.ax.Role.TOGGLE_BUTTON}
        names = {'Extensions'}
        entry = self.focus(names, roles, step='shift+Tab', attempts=12)
        was_menu = entry[0].get_name() == 'Extensions'
        node,window=entry
        need(was_menu and self.document_ancestor(node) is None and self.matches_window(node,window)
             and any(parent.get_role()==self.ax.Role.TOOL_BAR and self.shown(parent) for parent in self.ancestors(node))
             and self.selected(names,roles)==node and self.bound_window()==window,'NAMED_ACTION_BINDING_UNAVAILABLE')
        self.activate_selected(entry, names, roles)
        facts['keyboardProgress'].append(progress + '_MENU_RETURNED')
        if was_menu:
            facts['toolbarStep'] = 'EXTENSIONS_MENU_ACTION_FOCUS'
            facts['menuSnapshot'] = self.menu_snapshot()
            self.focus_menu_action(self.menu_binding,facts=facts,visit=progress)
            facts['keyboardProgress'].append(progress + '_ACTION_RETURNED')
        facts['toolbarStep'] = 'POPUP_DOCUMENT_BINDING'
        self.pointer_parent_window=window
        popup=self.await_value(self.pointer_popup_document,'TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE')
        facts['keyboardProgress'].append(progress + '_POPUP_BOUND')
        return popup

    def pointer_click(self, node, container, window, recheck):
        """One click only after stable same-node native and AT-SPI witnesses."""
        def witnessed():
            need(recheck() and self.bound_window()==window and self.shown(node),'POINTER_TARGET_CHANGED')
            state=node.get_state_set()
            need(state.contains(self.ax.StateType.ENABLED) and state.contains(self.ax.StateType.SENSITIVE), 'POINTER_TARGET_DISABLED')
            rect=self.native_rect(node)
            client_x,client_y,client_width,client_height=client_geometry(window)
            need(client_x<=rect.x and client_y<=rect.y and rect.x+rect.width<=client_x+client_width
                 and rect.y+rect.height<=client_y+client_height,'POINTER_TARGET_OUTSIDE_CLIENT')
            x,y=rect.x+rect.width//2,rect.y+rect.height//2
            try:
                iface=container.get_component_iface()
                hit=iface.get_accessible_at_point(x,y,self.ax.CoordType.SCREEN) if iface is not None else None
            except Exception as exc:raise Stop('POINTER_HIT_TEST_UNAVAILABLE') from exc
            if hit!=node and hit is not None:
                safe_roles={role for name in ('LABEL','STATIC','IMAGE','ICON') if (role:=getattr(self.ax.Role,name,None)) is not None}
                state=hit.get_state_set()
                need(self.shown(hit) and hit.get_role() in safe_roles and not state.contains(self.ax.StateType.FOCUSABLE)
                     and not state.contains(self.ax.StateType.EDITABLE) and any(parent==node for parent in self.ancestors(hit)),
                     'POINTER_HIT_TEST_UNAVAILABLE')
            else:need(hit==node,'POINTER_HIT_TEST_UNAVAILABLE')
            need(recheck() and self.bound_window()==window,'POINTER_TARGET_CHANGED')
            return rect.x,rect.y,rect.width,rect.height,x,y
        before=witnessed()
        native(['mousemove','--sync',str(before[4]),str(before[5])])
        need(witnessed()==before,'POINTER_TARGET_CHANGED')
        position=native(['getmouselocation','--shell']);coords={}
        for line in position.splitlines():
            if match:=re.fullmatch(r'(X|Y)=(-?[0-9]+)',line):coords[match[1]]=int(match[2])
        need(coords=={'X':before[4],'Y':before[5]},'POINTER_POSITION_UNAVAILABLE')
        need(witnessed()==before,'POINTER_TARGET_CHANGED')
        native(['click','1'])

    def pointer_popup_sample(self, parent_window):
        """One read-only, owned sample; values are fixed non-identifying classes."""
        obs={'foreground':'UNAVAILABLE','document':'UNAVAILABLE','other':'UNAVAILABLE','missingUri':'UNAVAILABLE',
             'ancestor':'NOT_SAMPLED','geometry':'NOT_SAMPLED'}
        try:window=self.bound_window()
        except Stop as exc:
            if str(exc) not in ('FOREGROUND_CHROME_UNAVAILABLE','NATIVE_INPUT_UNAVAILABLE'):raise
            return None,obs
        obs['foreground']='SAME' if window==parent_window else 'DIFFERENT'
        try:
            def scan_documents():
                documents=[];other=False;missing=False
                for node in self.nodes(self.roots()):
                    if node.get_role()!=self.ax.Role.DOCUMENT_WEB or not self.shown(node):continue
                    interface=node.get_document_iface()
                    value=interface.get_document_attribute_value('URI') if interface is not None else None
                    if not isinstance(value,str) or not value:missing=True
                    elif value==self.popup_uri:
                        path=self._menu_path(node)
                        if path is None:raise ValueError('document path unavailable')
                        aliases=[prior for prior in documents if prior[0]==node]
                        if aliases:
                            previous=aliases[0][1]
                            if len(aliases)!=1 or len(previous)!=len(path) or any(a!=b for a,b in zip(previous,path)):
                                raise ValueError('document path changed')
                        else:documents.append((node,path))
                    else:other=True
                return documents,other,missing
            documents,other,missing=scan_documents()
            obs['document']='ZERO' if not documents else ('ONE' if len(documents)==1 else 'MULTIPLE')
            obs['other']='SOME' if other else 'NONE';obs['missingUri']='SOME' if missing else 'NONE'
            if len(documents)!=1 or missing:
                need(self.bound_window()==window,'FOREGROUND_CHROME_CHANGED')
                return None,obs
            document,document_path=documents[0];active=[];alert=False
            for ancestor in self.ancestors(document):
                if not self.shown(ancestor) or not ancestor.get_state_set().contains(self.ax.StateType.ACTIVE):continue
                role=ancestor.get_role()
                if role in (self.ax.Role.FRAME,self.ax.Role.WINDOW,self.ax.Role.DIALOG):active.append(ancestor)
                elif role==self.ax.Role.ALERT:alert=True
            if not active:
                obs['ancestor']='ALERT_ONLY' if alert else 'NONE_ACTIVE'
                need(self.bound_window()==window,'FOREGROUND_CHROME_CHANGED')
                return None,obs
            obs['ancestor']='ACTIVE_WINDOW'
            try:
                client=client_geometry(window);rects=[]
                for ancestor in active:
                    r=self.native_rect(ancestor);rects.append((r.x,r.y,r.width,r.height))
            except Stop as exc:
                if str(exc) not in ('POINTER_GEOMETRY_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE'):raise
                need(self.bound_window()==window,'FOREGROUND_CHROME_CHANGED')
                obs['geometry']='UNAVAILABLE';return None,obs
            matching=[(ancestor,rect) for ancestor,rect in zip(active,rects) if all(abs(a-b)<=2 for a,b in zip(rect,client))]
            obs['geometry']='MATCHED' if matching else 'NOT_MATCHED'
            if not matching:
                need(self.bound_window()==window,'FOREGROUND_CHROME_CHANGED')
                return None,obs
            rebound,_,missing_after=scan_documents()
            need(self.bound_window()==window,'FOREGROUND_CHROME_CHANGED')
            if (missing_after or len(rebound)!=1 or rebound[0][0]!=document or len(rebound[0][1])!=len(document_path)
                    or any(a!=b for a,b in zip(rebound[0][1],document_path))):
                obs.update(document='UNAVAILABLE',other='UNAVAILABLE',missingUri='UNAVAILABLE',ancestor='NOT_SAMPLED',geometry='NOT_SAMPLED')
                return None,obs
            ancestor,previous=matching[0]
            try:
                r=self.native_rect(ancestor)
                stable=(self.shown(ancestor) and ancestor.get_state_set().contains(self.ax.StateType.ACTIVE)
                        and any(node==ancestor for node in self.ancestors(document))
                        and (r.x,r.y,r.width,r.height)==previous and client_geometry(window)==client)
            except Stop as exc:
                if str(exc) not in ('POINTER_GEOMETRY_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE'):raise
                stable=False
            need(self.bound_window()==window,'FOREGROUND_CHROME_CHANGED')
            if not stable:
                obs['geometry']='UNAVAILABLE'
                return None,obs
            return (document,window),obs
        except Stop:raise
        except Exception:
            try:current=self.bound_window()
            except Stop as exc:
                if str(exc) not in ('FOREGROUND_CHROME_UNAVAILABLE','NATIVE_INPUT_UNAVAILABLE'):raise
                obs['foreground']='UNAVAILABLE'
            else:need(current==window,'FOREGROUND_CHROME_CHANGED')
            obs.update(document='UNAVAILABLE',other='UNAVAILABLE',missingUri='UNAVAILABLE',ancestor='NOT_SAMPLED',geometry='NOT_SAMPLED')
            return None,obs

    def pointer_popup_document(self):
        bound,_=self.pointer_popup_sample(self.pointer_parent_window)
        return bound

    def pointer_open_popup(self, facts):
        """Open the stock Extensions surface, then click a uniquely bound primary."""
        self.key('F10')
        roles={self.ax.Role.PUSH_BUTTON,self.ax.Role.PUSH_BUTTON_MENU,self.ax.Role.MENU_ITEM,self.ax.Role.TOGGLE_BUTTON}
        entry=self.focus({'Extensions'},roles,step='shift+Tab',attempts=12)
        node,window=entry
        need(self.document_ancestor(node) is None and self.matches_window(node,window)
             and any(parent.get_role()==self.ax.Role.TOOL_BAR and self.shown(parent) for parent in self.ancestors(node))
             and self.selected({'Extensions'},roles)==node and self.bound_window()==window,'POINTER_MENU_TRIGGER_UNAVAILABLE')
        self.activate_selected(entry,{'Extensions'},roles)
        facts['pointerMenuTrigger']='OWNED_EXTENSIONS_RETURN_DISPATCHED'
        facts['menuSnapshot']=self.menu_snapshot()
        binding=self.menu_binding
        need(binding is not None and facts['menuSnapshot']['menu']=='ONE' and facts['menuSnapshot']['primary']=='ONE'
             and facts['menuSnapshot']['sameWindow']=='MATCHED','POINTER_PRIMARY_UNAVAILABLE')
        menu,sentinel,primary,window=binding
        def same():
            snapshot=self._menu_sample()
            return (self.menu_binding==binding and snapshot['menu']=='ONE' and snapshot['primary']=='ONE'
                    and snapshot['sameWindow']=='MATCHED')
        self.pointer_click(primary,menu,window,same)
        facts['pointerMenuPrimary']='OWNED_MENU_PRIMARY_CLICK_RETURNED'
        self.pointer_parent_window=window
        deadline=min(self.expires,time.monotonic()+4)
        while True:
            bound,observation=self.pointer_popup_sample(window)
            facts['popupObservation']=observation
            if bound is not None:break
            need(time.monotonic()<deadline,'TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE')
            time.sleep(min(.15,max(0,deadline-time.monotonic())))
        facts['pointerPopup']='INSTALLED_POPUP_BOUND'
        return bound

    def pointer_read(self, bound):
        document,window=bound
        def unique():
            if self.pointer_popup_document()!=bound or self.bound_window()!=window:return None
            found=self.matching({'Read this listing'},{self.ax.Role.PUSH_BUTTON},root=document)
            return found[0] if len(found)==1 and self.document_ancestor(found[0])==document else None
        node=unique()
        need(node is not None,'POINTER_READ_UNAVAILABLE')
        self.pointer_click(node,document,window,lambda:unique()==node)

    def visible_excerpt(self, bound):
        """Classify only the exact shown excerpt in the bound native popup."""
        document, window = bound
        observation = {'heading':'UNOBSERVED', 'paragraph':'UNOBSERVED',
                       'geometry':'NOT_SAMPLED', 'content':'NOT_SAMPLED'}
        try:
            need(self.pointer_popup_document() == bound and self.bound_window() == window, 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            viewport = self.native_rect(document)
            cx,cy,cw,ch = client_geometry(window)
            def contained(rect, outer):
                x,y,w,h=outer
                return (x <= rect.x and y <= rect.y and rect.x+rect.width <= x+w
                        and rect.y+rect.height <= y+h)
            need(contained(viewport,(cx,cy,cw,ch)), 'PREVIEW_SCROLL_UNAVAILABLE')
            outer=(viewport.x,viewport.y,viewport.width,viewport.height)
            def excerpt_rect(node):
                component=node.get_component_iface()
                need(component is not None, 'ACCESSIBILITY_GEOMETRY_UNAVAILABLE')
                rect=component.get_extents(self.ax.CoordType.SCREEN)
                need(-8192<=rect.x<=8192 and -8192<=rect.y<=8192 and 0<rect.width<=8192
                     and 0<rect.height<=8192, 'ACCESSIBILITY_GEOMETRY_UNAVAILABLE')
                return rect
            nodes=list(self.nodes(document))
            headings=[];paragraphs=[]
            for node in nodes:
                if self.shown(node) and node.get_role()==self.ax.Role.HEADING and node.get_name()=='Listing excerpt':
                    if contained(excerpt_rect(node),outer) and not any(node==prior for prior in headings):headings.append(node)
                attrs=node.get_attributes()
                if (type(attrs) is dict and attrs.get('id')=='excerpt' and attrs.get('tag')=='p'
                        and node.get_role()==self.ax.Role.PARAGRAPH and not any(node==prior for prior in paragraphs)):paragraphs.append(node)
            observation['heading']='OBSERVED' if len(headings)==1 else 'AMBIGUOUS' if len(headings)>1 else 'UNOBSERVED'
            if not paragraphs:return observation
            if len(paragraphs)!=1:
                observation['paragraph']='AMBIGUOUS';return observation
            paragraph=paragraphs[0]
            if not self.shown(paragraph):
                observation['paragraph']='NOT_SHOWING';return observation
            observation['paragraph']='SHOWING'
            rect=excerpt_rect(paragraph)
            if not contained(rect,outer):
                observation['geometry']='CLIPPED';return observation
            # Every showing ancestor must contain the entire paragraph: a child
            # rectangle alone cannot prove text is inside an intermediate clip.
            parent=paragraph.get_parent(); chain=[]
            while parent is not None and parent!=document:
                need(len(chain)<64 and self.shown(parent), 'PREVIEW_SCROLL_UNAVAILABLE')
                parent_rect=excerpt_rect(parent)
                if not contained(rect,(parent_rect.x,parent_rect.y,parent_rect.width,parent_rect.height)):
                    observation['geometry']='CLIPPED';return observation
                chain.append((parent,(parent_rect.x,parent_rect.y,parent_rect.width,parent_rect.height)))
                parent=parent.get_parent()
            need(parent==document,'PREVIEW_SCROLL_UNAVAILABLE')
            observation['geometry']='CONTAINED'
            value=None
            try:
                count=self.ax.Text.get_character_count(paragraph)
                if type(count) is int and 0 <= count <= 1000:
                    candidate='' if count==0 else self.ax.Text.get_text(paragraph,0,count)
                    if isinstance(candidate,str) and len(candidate)==count:value=candidate
            except Exception:pass
            if not isinstance(value,str):
                leaves=[]; seen=[]; supported={getattr(self.ax.Role,k) for k in ('STATIC','TEXT','LABEL') if hasattr(self.ax.Role,k)}
                for node in self.nodes(paragraph):
                    if node==paragraph or node.get_child_count()!=0:continue
                    if not self.shown(node) or node.get_role() not in supported:
                        leaves=[];break
                    if any(node==prior for prior in seen):
                        leaves=[];break
                    seen.append(node)
                    if not contained(excerpt_rect(node),outer) or not contained(excerpt_rect(node),(rect.x,rect.y,rect.width,rect.height)):
                        leaves=[];break
                    name=node.get_name()
                    if not isinstance(name,str) or len(name)>1000:
                        leaves=[];break
                    leaves.append(name)
                if leaves and sum(map(len,leaves))<=1000:value=''.join(leaves)
            if value is None:observation['content']='UNAVAILABLE'
            elif value==EXCERPT:observation['content']='EXACT_MATCH'
            elif value=='No excerpt was available on this listing.':observation['content']='EMPTY_FALLBACK'
            elif value=='':observation['content']='EMPTY'
            else:observation['content']='MISMATCH'
            again=excerpt_rect(paragraph); viewport_after=self.native_rect(document)
            same_chain=True; current=paragraph.get_parent()
            for previous,extent in chain:
                if current!=previous or not self.shown(current):same_chain=False;break
                current_rect=excerpt_rect(current)
                if (current_rect.x,current_rect.y,current_rect.width,current_rect.height)!=extent:same_chain=False;break
                current=current.get_parent()
            attrs_after=paragraph.get_attributes()
            need(self.shown(paragraph) and paragraph.get_role()==self.ax.Role.PARAGRAPH and type(attrs_after) is dict
                 and attrs_after.get('id')=='excerpt' and attrs_after.get('tag')=='p' and same_chain and current==document
                 and (viewport.x,viewport.y,viewport.width,viewport.height)==(viewport_after.x,viewport_after.y,viewport_after.width,viewport_after.height)
                 and client_geometry(window)==(cx,cy,cw,ch)
                 and (rect.x,rect.y,rect.width,rect.height)==(again.x,again.y,again.width,again.height)
                 and self.pointer_popup_document()==bound and self.bound_window()==window, 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            return observation
        except Stop as exc:
            if str(exc) not in ('PREVIEW_SCROLL_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE','POINTER_GEOMETRY_UNAVAILABLE'):raise
            return {'heading':'UNAVAILABLE','paragraph':'UNAVAILABLE','geometry':'NOT_SAMPLED','content':'NOT_SAMPLED'}
        except Exception:return {'heading':'UNAVAILABLE','paragraph':'UNAVAILABLE','geometry':'NOT_SAMPLED','content':'NOT_SAMPLED'}

    def scroll_marker(self, bound):
        """Measure a fixed popup heading without exporting coordinates or text."""
        document,window=bound
        try:
            if self.pointer_popup_document()!=bound or self.bound_window()!=window:return None
            found=[]
            for node in self.nodes(document):
                attributes=node.get_attributes()
                if (type(attributes) is dict and attributes.get('id')=='page-title' and attributes.get('tag')=='h1'
                        and node.get_role()==self.ax.Role.HEADING and node.get_name()=='Listing preview'
                        and not any(node==prior for prior in found)):found.append(node)
            if len(found)!=1:return None
            item=found[0];component=item.get_component_iface()
            if component is None:return None
            rect=component.get_extents(self.ax.CoordType.SCREEN)
            if not (-8192<=rect.x<=8192 and -8192<=rect.y<=8192 and 0<rect.width<=8192 and 0<rect.height<=8192):return None
            viewport=self.native_rect(document);client=client_geometry(window)
            if self.pointer_popup_document()!=bound or self.bound_window()!=window:return None
            return (item,(rect.x,rect.y,rect.width,rect.height),
                    (viewport.x,viewport.y,viewport.width,viewport.height),client)
        except Stop as exc:
            if str(exc) in ('PREVIEW_SCROLL_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE','POINTER_GEOMETRY_UNAVAILABLE') :return None
            raise
        except Exception:return None

    def scroll_focused_popup(self, bound, ready, facts):
        """One Page Down after one owned-surface scan and a narrow final recheck."""
        document,window=bound;self.key_scope_facts=facts
        deadline=min(self.expires,time.monotonic()+8)
        facts['previewScrollPhase']='KEY_FOCUS_BINDING'
        phase='OWNER'
        def mark(result):facts['keyScope']={'phase':phase,'result':result}
        def guard():
            if time.monotonic()>=deadline:
                mark('TIMEOUT');raise Stop('PREVIEW_SCROLL_UNAVAILABLE')
        def require(condition):
            if not condition:
                mark('TIMEOUT' if time.monotonic()>=deadline else 'UNAVAILABLE')
                raise Stop('PREVIEW_SCROLL_UNAVAILABLE')
        def unique(nodes):
            found=[]
            for node in nodes:
                if not any(node==prior for prior in found):found.append(node)
            return found
        try:
            mark('CHECKING');guard();require(self.folder_focus((window,),deadline)==window)
            listing=getattr(self,'scroll_listing',None)
            phase='LISTING';mark('CHECKING')
            require(type(listing) is tuple and len(listing)==2 and listing[1]==window)
            phase='POPUP';mark('CHECKING');guard()
            nodes=list(self.nodes(self.roots()));documents=[]
            for node in nodes:
                if node.get_role()!=self.ax.Role.DOCUMENT_WEB or not self.shown(node):continue
                interface=node.get_document_iface()
                uri=interface.get_document_attribute_value('URI') if interface is not None else None
                require(isinstance(uri,str) and bool(uri))
                if (node==document and uri!=self.popup_uri) or (node==listing[0] and uri!=LISTING):
                    mark('CHANGED');raise Stop('POST_KEY_BINDING_CHANGED')
                if uri in (LISTING,self.popup_uri):
                    path=self._menu_path(node);require(path is not None)
                    duplicates=[item for item in documents if item[0]==node]
                    if duplicates:
                        prior=duplicates[0]
                        require(len(duplicates)==1 and prior[1]==uri and len(prior[2])==len(path)
                                and all(a==b for a,b in zip(prior[2],path)))
                    else:documents.append((node,uri,path))
            popup_docs=[item for item in documents if item[1]==self.popup_uri]
            listing_docs=[item for item in documents if item[1]==LISTING]
            if len(popup_docs)>1 or (len(popup_docs)==1 and popup_docs[0][0]!=document):
                mark('CHANGED');raise Stop('POST_KEY_BINDING_CHANGED')
            require(len(popup_docs)==1)
            phase='LISTING';mark('CHECKING')
            if len(listing_docs)>1 or (len(listing_docs)==1 and listing_docs[0][0]!=listing[0]):
                mark('CHANGED');raise Stop('POST_KEY_BINDING_CHANGED')
            require(len(listing_docs)==1)
            headings=unique(node for node in nodes if self.shown(node) and node.get_role()==self.ax.Role.HEADING
                            and node.get_name()==TITLE and self.document_ancestor(node)==listing[0])
            require(len(headings)==1)
            phase='FOCUS';mark('CHECKING');guard()
            inside=[node for node in nodes if self.document_ancestor(node)==document]
            focused=unique(node for node in inside if self.shown(node) and node.get_state_set().contains(self.ax.StateType.FOCUSED))
            statuses=unique(node for node in inside if self.shown(node) and node.get_name()=='Listing ready to review.')
            require(len(focused)==1 and len(statuses)==1)
            node=focused[0];status=statuses[0]
            def safe_target():
                state=node.get_state_set()
                is_document=node==document and node.get_role()==self.ax.Role.DOCUMENT_WEB
                is_button=(node.get_role()==self.ax.Role.PUSH_BUTTON and node.get_name()=='Read this listing'
                           and self.document_ancestor(node)==document)
                return (self.shown(node) and state.contains(self.ax.StateType.FOCUSED)
                        and state.contains(self.ax.StateType.ENABLED) and state.contains(self.ax.StateType.SENSITIVE)
                        and not state.contains(self.ax.StateType.EDITABLE) and (is_document or is_button))
            require(safe_target())
            phase='GEOMETRY';mark('CHECKING');guard()
            client=client_geometry(window);popup_rect=self.native_rect(document)
            popup=(popup_rect.x,popup_rect.y,popup_rect.width,popup_rect.height)
            cx,cy,cw,ch=client
            require(cx<=popup[0] and cy<=popup[1] and popup[0]+popup[2]<=cx+cw and popup[1]+popup[3]<=cy+ch)
            roles={self.ax.Role.FRAME,self.ax.Role.WINDOW,self.ax.Role.DIALOG}
            active=[]
            for ancestor in self.ancestors(document):
                if self.shown(ancestor) and ancestor.get_role() in roles and ancestor.get_state_set().contains(self.ax.StateType.ACTIVE):
                    rect=self.native_rect(ancestor)
                    if all(abs(a-b)<=2 for a,b in zip((rect.x,rect.y,rect.width,rect.height),client)):active.append(ancestor)
            require(bool(active))
            baseline=(listing[0],headings[0],popup,client)
            phase='REBIND';mark('CHECKING');guard()
            require(self.folder_focus((window,),deadline)==window)
            popup_iface=document.get_document_iface();listing_iface=listing[0].get_document_iface()
            popup_uri=popup_iface.get_document_attribute_value('URI') if popup_iface is not None else None
            listing_uri=listing_iface.get_document_attribute_value('URI') if listing_iface is not None else None
            require(isinstance(popup_uri,str) and bool(popup_uri) and isinstance(listing_uri,str) and bool(listing_uri))
            if popup_uri!=self.popup_uri or listing_uri!=LISTING:
                mark('CHANGED');raise Stop('POST_KEY_BINDING_CHANGED')
            require(popup_iface is not None and listing_iface is not None
                    and self.shown(document) and self.shown(listing[0]) and self.shown(headings[0])
                    and headings[0].get_name()==TITLE and self.document_ancestor(headings[0])==listing[0]
                    and self.shown(status) and status.get_name()=='Listing ready to review.'
                    and self.document_ancestor(status)==document and safe_target())
            popup_again=self.native_rect(document)
            require((popup_again.x,popup_again.y,popup_again.width,popup_again.height)==popup
                    and client_geometry(window)==client and self.folder_focus((window,),deadline)==window)
            def final_focus():
                nonlocal phase
                phase='FOCUS';mark('CHECKING');guard()
                keyboard_guard=getattr(self,'keyboard_scroll_guard',None)
                if keyboard_guard is not None:require(keyboard_guard())
                require(safe_target() and self.shown(status) and status.get_name()=='Listing ready to review.'
                        and self.document_ancestor(status)==document
                        and popup_iface.get_document_attribute_value('URI')==self.popup_uri
                        and listing_iface.get_document_attribute_value('URI')==LISTING
                        and self.shown(listing[0]) and self.shown(headings[0])
                        and headings[0].get_name()==TITLE and self.document_ancestor(headings[0])==listing[0])
                guard();phase='COMPLETE';mark('MATCHED')
            final_focus()
        except Stop as exc:
            if str(exc) in ('FOLDER_FOREIGN_WINDOW','FOLDER_FOREIGN_OWNER','CHROME_IDENTITY_CHANGED'):
                mark('CHANGED');raise Stop('POST_KEY_BINDING_CHANGED') from exc
            raise
        except Exception as exc:
            mark('TIMEOUT' if time.monotonic()>=deadline else 'UNAVAILABLE')
            raise Stop('PREVIEW_SCROLL_UNAVAILABLE') from exc
        facts['previewScrollPhase']='KEY_DISPATCH_ATTEMPTED'
        self.key('Page_Down',window=window,deadline=deadline,pre_dispatch=final_focus)
        facts['previewScrollPhase']='KEY_DISPATCH_RETURNED'
        facts['previewKeyScroll']='NATIVE_PAGE_DOWN_RETURNED'
        self.key_scroll_context=(bound,baseline,node)
        return self.rebind_key_scroll(facts)

    def key_scroll_scope(self,bound,deadline):
        """Rejoin the exact owner, popup and listing with popup/client geometry."""
        document,window=bound
        facts=getattr(self,'key_scope_facts',None)
        phase='OWNER'
        def mark(result):
            if facts is not None:facts['keyScope']={'phase':phase,'result':result}
        def available():
            if time.monotonic()<deadline:return True
            mark('TIMEOUT');return False
        def missing():
            mark('TIMEOUT' if time.monotonic()>=deadline else 'UNAVAILABLE')
            return None
        try:
            mark('CHECKING')
            if not available() or self.folder_focus((window,),deadline)!=window:return missing()
            phase='POPUP';mark('CHECKING')
            if not available():return None
            current=self.pointer_popup_document()
            if current is None:return missing()
            need(current==bound,'POST_KEY_BINDING_CHANGED')
            keyboard_guard=getattr(self,'keyboard_scroll_guard',None)
            if keyboard_guard is not None and not keyboard_guard():return missing()
            phase='LISTING';mark('CHECKING')
            if not available():return None
            listing=getattr(self,'scroll_listing',None)
            if type(listing) is not tuple or len(listing)!=2 or listing[1]!=window:return missing()
            found=[]
            for candidate in self.shown_documents(LISTING):
                if not any(candidate==prior for prior in found):found.append(candidate)
            if not found:return missing()
            need(len(found)==1 and found[0]==listing[0], 'POST_KEY_BINDING_CHANGED')
            headings=self.matching({TITLE},{self.ax.Role.HEADING},root=listing[0])
            if not headings:return missing()
            need(len(headings)==1,'POST_KEY_BINDING_CHANGED')
            phase='GEOMETRY';mark('CHECKING')
            if not available():return None
            popup_rect=self.native_rect(document);client=client_geometry(window)
            popup=(popup_rect.x,popup_rect.y,popup_rect.width,popup_rect.height)
            phase='REBIND';mark('CHECKING')
            if not available():return None
            current=self.pointer_popup_document()
            if current is None or self.folder_focus((window,),deadline)!=window:return missing()
            need(current==bound,'POST_KEY_BINDING_CHANGED')
            if not available():return None
            found_after=[]
            for candidate in self.shown_documents(LISTING):
                if not any(candidate==prior for prior in found_after):found_after.append(candidate)
            if not found_after:return missing()
            need(len(found_after)==1 and found_after[0]==listing[0],'POST_KEY_BINDING_CHANGED')
            headings_after=self.matching({TITLE},{self.ax.Role.HEADING},root=listing[0])
            if not headings_after:return missing()
            need(len(headings_after)==1 and headings_after[0]==headings[0],'POST_KEY_BINDING_CHANGED')
            if not available():return None
            again_popup=self.native_rect(document)
            need((again_popup.x,again_popup.y,again_popup.width,again_popup.height)==popup
                 and client_geometry(window)==client,'POST_KEY_BINDING_CHANGED')
            if not available():return None
            phase='COMPLETE';mark('MATCHED')
            return (listing[0],headings[0],popup,client)
        except Stop as exc:
            if str(exc)=='JOURNEY_DEADLINE':mark('TIMEOUT');raise
            if str(exc) in ('FOLDER_FOREIGN_WINDOW','FOLDER_FOREIGN_OWNER','CHROME_IDENTITY_CHANGED','FOREGROUND_CHROME_CHANGED','CHROME_ACCESSIBILITY_AMBIGUOUS','POST_KEY_BINDING_CHANGED'):
                mark('CHANGED');raise Stop('POST_KEY_BINDING_CHANGED') from exc
            if str(exc) in ('NATIVE_INPUT_UNAVAILABLE','FOREGROUND_CHROME_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE','POINTER_GEOMETRY_UNAVAILABLE','CHROME_IDENTITY_UNAVAILABLE'):
                return missing()
            raise
        except Exception:return missing()

    def rebind_key_scroll(self,facts,*,seconds=8):
        """No input: classify the retained popup and its original focus separately."""
        bound,baseline,original=self.key_scroll_context;document,_=bound
        deadline=min(self.expires,time.monotonic()+seconds)
        facts['previewScrollPhase']='POST_KEY_BINDING'
        facts['postKeyBinding']='UNAVAILABLE';facts['postKeyFocus']='NOT_SAMPLED'
        def changed(observed,comparison):
            facts['postKeyBinding']='CHANGED';facts['postKeyFocus']='NOT_SAMPLED'
            if (type(baseline) is tuple and type(observed) is tuple
                    and len(baseline)==len(observed)==4 and baseline[0]==observed[0]):
                facts['postKeyDrift']={'comparison':comparison,
                    'heading':'MATCHED' if baseline[1]==observed[1] else 'CHANGED',
                    'popupGeometry':'MATCHED' if baseline[2]==observed[2] else 'CHANGED',
                    'clientGeometry':'MATCHED' if baseline[3]==observed[3] else 'CHANGED'}
            raise Stop('POST_KEY_BINDING_CHANGED')
        while time.monotonic()<deadline:
            try:current=self.key_scroll_scope(bound,deadline)
            except Stop as exc:
                if str(exc)=='POST_KEY_BINDING_CHANGED':
                    facts['postKeyBinding']='CHANGED';raise
                raise
            if current is None:
                time.sleep(min(.1,max(0,deadline-time.monotonic())));continue
            if current!=baseline:
                changed(current,'FIRST')
            facts['postKeyBinding']='MATCHED';focused=[]
            try:
                for node in self.nodes(document):
                    if node.get_state_set().contains(self.ax.StateType.FOCUSED) and not any(node==prior for prior in focused):focused.append(node)
                if len(focused)>1:classification='AMBIGUOUS'
                elif not focused:classification='UNAVAILABLE'
                elif focused[0]!=original:classification='DIFFERENT'
                else:
                    state=original.get_state_set()
                    valid=(not state.contains(self.ax.StateType.EDITABLE) and state.contains(self.ax.StateType.ENABLED)
                           and state.contains(self.ax.StateType.SENSITIVE))
                    same_document=(original==document and original.get_role()==self.ax.Role.DOCUMENT_WEB)
                    same_button=(original.get_role()==self.ax.Role.PUSH_BUTTON and original.get_name()=='Read this listing'
                                 and self.document_ancestor(original)==document)
                    classification=('SAME_SHOWING' if self.shown(original) else 'SAME_NOT_SHOWING') if valid and (same_document or same_button) else 'DIFFERENT'
            except Stop as exc:
                if str(exc)=='JOURNEY_DEADLINE':raise
                classification='UNAVAILABLE'
            except Exception:classification='UNAVAILABLE'
            try:after=self.key_scroll_scope(bound,deadline)
            except Stop as exc:
                if str(exc)=='POST_KEY_BINDING_CHANGED':facts['postKeyBinding']='CHANGED'
                raise
            if after is None:
                facts['postKeyBinding']='UNAVAILABLE';facts['postKeyFocus']='NOT_SAMPLED'
                time.sleep(min(.1,max(0,deadline-time.monotonic())));continue
            if after!=baseline:
                changed(after,'SECOND')
            facts['postKeyFocus']=classification
            if classification!='UNAVAILABLE':return classification
            time.sleep(min(.1,max(0,deadline-time.monotonic())))
        if facts['postKeyBinding']!='MATCHED':raise Stop('POST_KEY_BINDING_UNAVAILABLE')
        return 'UNAVAILABLE'

    def scroll_owned_popup(self, bound, ready, facts):
        """One wheel step in the same bound popup after a positive component hit."""
        document, window = bound
        def witness():
            if hasattr(self,'key_scroll_context'):
                need(self.rebind_key_scroll(facts,seconds=8) in ('SAME_SHOWING','SAME_NOT_SHOWING'), 'POST_KEY_FOCUS_UNAVAILABLE')
            facts['previewScrollPhase']='TARGET_BINDING'
            need(self.pointer_popup_document() == bound and self.bound_window() == window and ready(), 'PREVIEW_SCROLL_UNAVAILABLE')
            facts['previewScrollPhase']='GEOMETRY'
            rect = self.native_rect(document)
            x, y, w, h = rect.x, rect.y, rect.width, rect.height
            cx, cy, cw, ch = client_geometry(window)
            need(cx <= x and cy <= y and x+w <= cx+cw and y+h <= cy+ch and w >= 8 and h >= 8, 'PREVIEW_SCROLL_UNAVAILABLE')
            px, py = x+w//2, y+h//2
            facts['previewScrollPhase']='HIT_TEST'
            component = document.get_component_iface()
            hit = component.get_accessible_at_point(px, py, self.ax.CoordType.SCREEN) if component else None
            need(hit is not None and (hit == document or self.document_ancestor(hit) == document), 'PREVIEW_SCROLL_UNAVAILABLE')
            need(self.pointer_popup_document() == bound and self.bound_window() == window, 'PREVIEW_SCROLL_UNAVAILABLE')
            return (x,y,w,h,px,py,hit)
        def io(args):
            try:return native(args)
            except subprocess.TimeoutExpired as exc:
                facts['previewScrollFailure']='NATIVE_TIMEOUT';raise Stop('PREVIEW_SCROLL_UNAVAILABLE') from exc
            except OSError as exc:
                facts['previewScrollFailure']='NATIVE_OS_ERROR';raise Stop('PREVIEW_SCROLL_UNAVAILABLE') from exc
            except Stop as exc:
                facts['previewScrollFailure']='NATIVE_COMMAND_UNAVAILABLE';raise Stop('PREVIEW_SCROLL_UNAVAILABLE') from exc
            except (UnicodeError, ValueError) as exc:
                facts['previewScrollFailure']='POSITION_UNAVAILABLE';raise Stop('PREVIEW_SCROLL_UNAVAILABLE') from exc
        def position():
            text=io(['getmouselocation','--shell']); values={}
            for line in text.splitlines():
                if match:=re.fullmatch(r'(X|Y|SCREEN)=(-?[0-9]+)',line):
                    key=match[1]
                    if key in values:
                        facts['previewScrollFailure']='POSITION_UNAVAILABLE';raise Stop('PREVIEW_SCROLL_UNAVAILABLE')
                    values[key]=int(match[2])
            if set(values)!={'X','Y','SCREEN'} or values['SCREEN']!=0:
                facts['previewScrollFailure']='POSITION_UNAVAILABLE';raise Stop('PREVIEW_SCROLL_UNAVAILABLE')
            return values['X'],values['Y']
        before = witness()
        facts['previewScrollPhase']='POSITION_INITIAL'
        current=position();target=(before[4],before[5])
        if current==target:
            facts['previewPointer']='ALREADY_AT_TARGET'
        else:
            facts['previewScrollPhase']='MOVE_ATTEMPTED'
            io(['mousemove',str(target[0]),str(target[1])])
            facts['previewScrollPhase']='MOVE_RETURNED'
            deadline=min(self.expires,time.monotonic()+2)
            while True:
                need(witness()==before, 'PREVIEW_SCROLL_UNAVAILABLE')
                facts['previewScrollPhase']='POSITION_WAIT'
                if position()==target:break
                if time.monotonic()>=deadline:
                    facts['previewScrollFailure']='POSITION_NOT_CONFIRMED';raise Stop('PREVIEW_SCROLL_UNAVAILABLE')
                time.sleep(.05)
            facts['previewPointer']='MOVED_TO_TARGET'
        need(witness() == before, 'PREVIEW_SCROLL_UNAVAILABLE')
        facts['previewScrollPhase']='POINTER_POSITION'
        if position()!=target:
            facts['previewScrollFailure']='POSITION_NOT_CONFIRMED';raise Stop('PREVIEW_SCROLL_UNAVAILABLE')
        need(witness()==before,'PREVIEW_SCROLL_UNAVAILABLE')
        facts['previewScrollPhase']='DISPATCH_ATTEMPTED'
        io(['click','5'])
        facts['previewScrollPhase']='DISPATCH_RETURNED'

    def listing_title(self):
        bound = self.showing_bound_document(LISTING)
        return bound is not None and self.matching({TITLE}, {self.ax.Role.HEADING}, root=bound[0])

    def focus_read(self, bound):
        popup, window = bound
        names, roles = {'Read this listing'}, {self.ax.Role.PUSH_BUTTON}
        captured = self.focus(names, roles, document=popup)
        control, focused_window = captured
        need(self.showing_bound_document(self.popup_uri) == bound and self.bound_window() == window == focused_window and
             self.selected(names, roles) == control and self.document_ancestor(control) == popup,
             'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        return captured

    def captured_listing_during_popup(self,bound):
        """Rejoin the captured listing and parent while the popup owns focus."""
        popup,window=bound;listing=getattr(self,'keyboard_listing',None)
        if type(listing) is not tuple or len(listing)!=3:return False
        document,parent,heading=listing
        try:
            if (self.bound_window()!=window or self.pointer_popup_document()!=bound
                    or native(['getwindowpid',parent])!=str(self.pid)):return False
            documents=[]
            for node in self.shown_documents(LISTING):
                path=self._menu_path(node)
                if path is None:return False
                aliases=[item for item in documents if item[0]==node]
                if aliases:
                    if len(aliases)!=1 or len(path)!=len(aliases[0][1]) or any(a!=b for a,b in zip(path,aliases[0][1])):return False
                else:documents.append((node,path))
            if len(documents)!=1 or documents[0][0]!=document:return False
            headings=[]
            for node in self.matching({TITLE},{self.ax.Role.HEADING},root=document):
                if not any(node==prior for prior in headings):headings.append(node)
            if len(headings)!=1 or headings[0]!=heading:return False
            return self.bound_window()==window and self.pointer_popup_document()==bound and native(['getwindowpid',parent])==str(self.pid)
        except Stop:raise
        except Exception:return False

    def unpinned_read_sample(self,bound):
        """Classify the exact popup-local Read and currently focused AX nodes."""
        def mark(phase):
            probe=getattr(self,'_read_probe',None)
            if type(probe) is dict:probe['lastPhase']=phase
        def path_need(condition,issue):
            mark('FOCUS_PATH')
            if not condition:
                probe=getattr(self,'_read_probe',None)
                if type(probe) is dict:probe['pathIssue']=issue
                raise Stop('POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        mark('INITIAL_SCOPE')
        popup,window=bound
        need(self.bound_window()==window and self.pointer_popup_document()==bound
             and self.captured_listing_during_popup(bound),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        result={'candidate':'ZERO','state':'NOT_SAMPLED','focus':'NOT_SAMPLED'}
        focus_snapshot=None
        def finish(control,current):
            if focus_snapshot is not None:
                mark('FOCUS_RECHECK')
                again=focus_records()
                mark('FOCUS_RECHECK')
                need(len(again)==len(focus_snapshot) and all(
                    sum(record[0]==other[0] and record[1:]==other[1:] for other in again)==1
                    for record in focus_snapshot),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            mark('SCOPE_RECHECK')
            need(self.pointer_popup_document()==bound and self.captured_listing_during_popup(bound)
                 and self.bound_window()==window,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            if focus_snapshot is not None:
                mark('TARGET_RECHECK')
                need(target_witness()==target_signature and self.bound_window()==window,
                     'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            return result,control,current
        def unique_records(nodes):
            found=[]
            for node in nodes:
                path=self._menu_path(node)
                need(path is not None,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                aliases=[item for item in found if node==item[0]]
                if aliases:
                    need(len(aliases)==1 and len(path)==len(aliases[0][1])
                         and all(a==b for a,b in zip(path,aliases[0][1])),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                else:found.append((node,path))
            return [(node,tuple(path)) for node,path in found]
        def strict_nodes(root):
            pending=[(root,(root,))];total=0
            while pending:
                mark('FOCUS_ENUMERATION')
                need(time.monotonic()<self.expires,'JOURNEY_DEADLINE')
                node,incoming=pending.pop();total+=1
                need(node is not None and total<=MAX_NODES,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                count=node.get_child_count()
                need(type(count) is int and 0<=count<=512,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                children=[node.get_child_at_index(i) for i in range(count)]
                need(all(child is not None for child in children),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                need(all(not any(child==ancestor for ancestor in incoming) for child in children),
                     'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                yield node,incoming
                pending.extend((child,incoming+(child,)) for child in reversed(children))
        allowed_interfaces={'Accessible','Action','Application','Collection','Component','Document',
                            'EditableText','Hypertext','Hyperlink','Image','Selection','Table','TableCell','Text','Value'}
        def valid_interfaces(value):
            return (isinstance(value,(list,tuple)) and 3<=len(value)<=len(allowed_interfaces)
                    and all(type(item) is str and item in allowed_interfaces for item in value)
                    and len(set(value))==len(value) and {'Accessible','Component','Action'}<=set(value))
        def focus_records():
            mark('FOCUS_ENUMERATION')
            nodes=[];target_paths=[]
            for node,incoming in strict_nodes(self.roots()):
                mark('FOCUS_ENUMERATION')
                states=node.get_state_set()
                focused=states.contains(self.ax.StateType.FOCUSED)
                if node!=control and not focused:continue
                mark('FOCUS_PATH')
                path=self._menu_path(node)
                path_need(path is not None,'UPWARD_PATH_UNAVAILABLE')
                path_need(len(path)>=len(incoming),'UPWARD_PATH_SHORT')
                same_incoming = all(a==b for a,b in zip(path,reversed(incoming)))
                if not same_incoming:
                    probe = getattr(self, '_read_probe', None)
                    saved = getattr(self, 'keyboard_listing', None)
                    listing = saved[0] if type(saved) is tuple and len(saved) == 3 else None
                    detail = classify_incoming_path(path, incoming, node, control, popup, listing)
                    if type(probe) is dict and detail is not None:
                        probe['pathDetail'] = detail
                path_need(same_incoming,'INCOMING_PATH_MISMATCH')
                path=tuple(path)
                if node==control:
                    if target_paths:path_need(path==target_paths[0],'TARGET_ALIAS_CHANGED')
                    else:target_paths.append(path)
                if not focused:continue
                aliases=[item for item in nodes if node==item[0]]
                if aliases:path_need(len(aliases)==1 and path==aliases[0][1] and incoming==aliases[0][2],
                                     'FOCUS_ALIAS_CHANGED')
                else:nodes.append((node,path,incoming))
            mark('FOCUS_PATH')
            path_need(len(target_paths)==1,'TARGET_NOT_ENUMERATED')
            path_need(target_paths[0]==target_signature[0],'TARGET_PATH_CHANGED')
            records=[]
            mark('FOCUS_STATE')
            for node,path,_ in nodes:
                roles=tuple(item.get_role() for item in path)
                document=next((item for item,role in zip(path,roles) if role==self.ax.Role.DOCUMENT_WEB),None)
                for child,parent in zip(path,path[1:]):
                    if child==document:break
                    count=parent.get_child_count()
                    path_need(0<=count<=512,'MEMBERSHIP_UNAVAILABLE')
                    path_need(sum(parent.get_child_at_index(i)==child for i in range(count))==1,
                              'MEMBERSHIP_MISMATCH')
                mark('FOCUS_STATE')
                try:
                    interfaces=node.get_interfaces()
                    if valid_interfaces(interfaces):
                        interfaces=tuple(sorted(interfaces))
                        count=self.ax.Action.get_n_actions(node)
                        if type(count) is not int or not 0<=count<=64:count=None
                    else:interfaces=None;count=None
                    states=node.get_state_set()
                    need(states.contains(self.ax.StateType.FOCUSED),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                    editable=states.contains(self.ax.StateType.EDITABLE)
                    showing=states.contains(self.ax.StateType.SHOWING)
                except Stop:raise
                except Exception:interfaces=None;count=None;editable=None;showing=None
                records.append((node,path,document,interfaces,count,editable,roles,showing))
            return records
        mark('TARGET_SEARCH')
        targets=[node for node,_ in unique_records(node for node in self.nodes(popup) if self.shown(node)
                 and node.get_role()==self.ax.Role.PUSH_BUTTON and node.get_name()=='Read this listing')]
        result['candidate']='ONE' if len(targets)==1 else ('MULTIPLE' if targets else 'ZERO')
        if len(targets)!=1:return finish(None,None)
        mark('TARGET_IDENTITY')
        control=targets[0];state=control.get_state_set()
        if self.document_ancestor(control)!=popup or not self.matches_window(control,window,allow_alert=True,diagnostic=True):
            result['state']='UNAVAILABLE';return finish(None,None)
        attributes=control.get_attributes()
        if type(attributes) is not dict or attributes.get('id')!='read' or attributes.get('tag')!='button':
            result['state']='MARKER_UNAVAILABLE';return finish(None,None)
        enabled=state.contains(self.ax.StateType.ENABLED) and state.contains(self.ax.StateType.SENSITIVE)
        result['state']='ENABLED' if enabled else 'DISABLED'
        if not enabled:return finish(None,None)
        mark('TARGET_GEOMETRY')
        target_rect=self.native_rect(control);popup_rect=self.native_rect(popup);client=client_geometry(window)
        x,y,w,h=target_rect.x,target_rect.y,target_rect.width,target_rect.height
        px,py,pw,ph=popup_rect.x,popup_rect.y,popup_rect.width,popup_rect.height
        cx,cy,cw,ch=client
        if not (px<=x and py<=y and x+w<=px+pw and y+h<=py+ph and cx<=px and cy<=py and px+pw<=cx+cw and py+ph<=cy+ch):
            result['state']='GEOMETRY_UNAVAILABLE';return finish(None,None)
        def target_witness():
            path=self._menu_path(control)
            need(path is not None and any(item==popup for item in path),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            roles=tuple(item.get_role() for item in path)
            document=next((item for item,role in zip(path,roles) if role==self.ax.Role.DOCUMENT_WEB),None)
            current_state=control.get_state_set();current_attrs=control.get_attributes()
            need(document==popup and roles[0]==self.ax.Role.PUSH_BUTTON and control.get_name()=='Read this listing'
                 and type(current_attrs) is dict and current_attrs.get('id')=='read' and current_attrs.get('tag')=='button'
                 and current_state.contains(self.ax.StateType.SHOWING)
                 and current_state.contains(self.ax.StateType.ENABLED) and current_state.contains(self.ax.StateType.SENSITIVE)
                 and self.matches_window(control,window,allow_alert=True,diagnostic=True),
                 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            rect=self.native_rect(control);surface=self.native_rect(popup);owner=client_geometry(window)
            a=(rect.x,rect.y,rect.width,rect.height);b=(surface.x,surface.y,surface.width,surface.height)
            need(b[0]<=a[0] and b[1]<=a[1] and a[0]+a[2]<=b[0]+b[2] and a[1]+a[3]<=b[1]+b[3]
                 and owner[0]<=b[0] and owner[1]<=b[1] and b[0]+b[2]<=owner[0]+owner[2]
                 and b[1]+b[3]<=owner[1]+owner[3],'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            return (tuple(path),roles,a,b,owner,current_state.contains(self.ax.StateType.FOCUSED))
        mark('TARGET_BINDING')
        target_signature=target_witness()
        focus_snapshot=focus_records()
        mark('FOCUS_STATE')
        need(any(record[0]==control for record in focus_snapshot)==target_signature[5],
             'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        if not focus_snapshot:result['focus']='NONE';return finish(control,None)
        need(all(record[7] is True for record in focus_snapshot),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        outside=[record for record in focus_snapshot if record[2]!=popup]
        inside=[record for record in focus_snapshot if record[2]==popup]
        outside_paths=[]
        if outside:
            captured=getattr(self,'keyboard_listing',None)
            listing=captured[0] if type(captured) is tuple and len(captured)==3 else None
            scopes=[];actions=[]
            for node,path,document,interfaces,count,editable,roles,_ in outside:
                outside_paths.append((node,path))
                if listing is not None and document==listing:scopes.append('LISTING')
                elif document is None and self.matches_window(node,window,allow_alert=True,diagnostic=True):
                    scopes.append('CHROME')
                else:scopes.append('UNKNOWN')
                if interfaces is None or count is None or editable is None:
                    actions.append('UNKNOWN');continue
                if editable or 'EditableText' in interfaces:
                    actions.append('ACTION');continue
                structural={getattr(self.ax.Role,name) for name in
                            ('DOCUMENT_WEB','PANEL','SECTION','FILLER','GROUPING','SCROLL_PANE','VIEWPORT','LABEL','PARAGRAPH')
                            if hasattr(self.ax.Role,name)}
                actions.append('NO_ACTION' if count==0 and roles[0] in structural else
                               ('ACTION' if count>0 else 'UNKNOWN'))
            scope=('UNKNOWN' if 'UNKNOWN' in scopes else
                   ('MIXED' if len(set(scopes))>1 else scopes[0]))
            action=('UNKNOWN' if 'UNKNOWN' in actions else ('ACTION' if 'ACTION' in actions else 'NO_ACTION'))
            result.update(outsideScope=scope,outsideAction=action,popupFocus='PRESENT' if inside else 'NONE')
            if not (scope=='LISTING' and action=='NO_ACTION' and len(outside)==1 and
                    outside[0][0]==listing and inside):
                result['focus']='OUTSIDE';return finish(control,None)
        paths=[]
        for node,path,_,interfaces,count,editable,_,_ in inside:
            need(interfaces is not None and count is not None and editable is not None,
                 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            if editable or 'EditableText' in interfaces:
                result['focus']='POPUP_CONFLICT';return finish(control,None)
            paths.append((node,path))
        paths.sort(key=lambda item:len(item[1]),reverse=True)
        if any(not any(node==ancestor for ancestor in paths[0][1]) for node,_ in paths):
            result['focus']='POPUP_CONFLICT';return finish(control,None)
        structural={getattr(self.ax.Role,name) for name in
                    ('DOCUMENT_WEB','PANEL','SECTION','FILLER','GROUPING','SCROLL_PANE','VIEWPORT','LABEL','PARAGRAPH')
                    if hasattr(self.ax.Role,name)}
        nonstructural=[]
        for node,_ in paths:
            role=next(record[6][0] for record in inside if record[0]==node)
            if role not in structural:
                nonstructural.append(node);continue
            count=next(record[4] for record in inside if record[0]==node)
            if count:nonstructural.append(node)
        if len(nonstructural)>1 or (nonstructural and nonstructural[0]!=paths[0][0]
                                   and nonstructural[0]!=control):
            result['focus']='POPUP_CONFLICT';return finish(control,None)
        target=any(node==control for node,_ in paths)
        if target and any(node!=control for node in nonstructural):
            result['focus']='POPUP_CONFLICT';return finish(control,None)
        result['focus']=('TARGET' if len(paths)==1 else 'TARGET_CHAIN') if target else (
                         'OTHER_POPUP' if len(paths)==1 else 'OTHER_POPUP_CHAIN')
        if outside:result['focus']='LISTING_POPUP_SAFE'
        return finish(control,tuple(focus_snapshot))

    def focus_unpinned_read(self, bound, facts):
        popup,window=bound;returned=0;outside_tab=False
        def observe(phase):
            probe={'lastPhase':'INITIAL_SCOPE'};self._read_probe=probe
            try:sample,control,current=self.unpinned_read_sample(bound)
            except Stop as error:
                if (str(error)=='POPUP_DOCUMENT_FOCUS_UNAVAILABLE' and returned==0
                        and 'readFocusDiagnostic' not in facts):facts['readSampleProbe']=dict(probe)
                raise
            finally:self._read_probe=None
            facts['readFocusDiagnostic']={'phase':phase,'tabReturned':returned,**sample}
            return sample,control,current
        for index in range(23):
            sample,control,current=observe('SAMPLE')
            if sample['candidate']!='ONE' or sample['state']!='ENABLED':break
            if sample['focus'] in ('TARGET','TARGET_CHAIN'):
                again,other,focused=observe('SAMPLE')
                need(again==sample and other==control and focused==current,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                facts['readFocusDiagnostic']['phase']='TARGET_FOCUSED'
                return control,window
            if sample['focus']=='LISTING_POPUP_SAFE':
                if outside_tab or returned:break
            elif sample['focus'] not in ('OTHER_POPUP','OTHER_POPUP_CHAIN') or index>=22 or outside_tab:break
            def guard():
                again,other,focused=observe('SAMPLE')
                need(again==sample and other==control and focused==current,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                facts['readFocusDiagnostic']['phase']='TAB_ENTERED'
            self.key('Tab',window=window,pre_dispatch=guard)
            if sample['focus']=='LISTING_POPUP_SAFE':outside_tab=True
            returned+=1
            facts['readFocusDiagnostic']['phase']='TAB_RETURNED';facts['readFocusDiagnostic']['tabReturned']=returned
            time.sleep(.10)
        raise Stop('NAMED_KEY_FOCUS_UNAVAILABLE')

    def activate_unpinned_read(self, captured, bound, facts):
        control,window=captured
        initial_focus=None
        def guard():
            nonlocal initial_focus
            sample,current,focused=self.unpinned_read_sample(bound)
            need(sample['candidate']=='ONE' and sample['state']=='ENABLED'
                 and sample['focus'] in ('TARGET','TARGET_CHAIN') and current==control
                 and focused is not None and any(record[0]==control for record in focused),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            need(initial_focus is None or focused==initial_focus,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            initial_focus=focused
            facts['readFocusDiagnostic'].update(phase='RETURN_ENTERED',**sample)
        guard();self.key('Return',window=window,pre_dispatch=guard)
        facts['readFocusDiagnostic']['phase']='RETURN_RETURNED'

    def listing_returned(self):
        return not self.shown_documents(self.popup_uri) and self.listing_title()


def run(scope, ax, facts):
    driver = Driver(scope, ax)
    driver.await_owned_accessibility()
    facts['browserAccessibility'] = 'OWNED_APPLICATION_OBSERVED'
    facts['stage'] = 'LOAD_UNPACKED'
    identifier = driver.install(facts)
    driver.popup_uri = 'chrome-extension://' + identifier + '/popup.html'
    # This fixture ID is scoped to the run; the outer receipt may omit it.
    facts['installedExtensionId'] = identifier
    facts['packageChannel'] = 'DEVELOPER_LOAD_UNPACKED'
    driver.pin_toolbar(identifier, facts)
    facts['stage'] = 'OWNED_LISTING'
    driver.goto(LISTING)
    driver.await_value(driver.listing_title, 'OWNED_LISTING_UNAVAILABLE')
    facts['stage'] = 'FIRST_TOOLBAR_OPEN'
    first = driver.open_popup(facts)
    facts['toolbarStep'] = 'POPUP_READ_FOCUS'
    driver.focus_read(first)
    initial = driver.visible_text(first[0])
    need('Listing preview' in initial and TITLE not in initial and EXCERPT not in initial,
         'INITIAL_POPUP_UNAVAILABLE')
    facts['initialPreview'] = 'EMPTY_OBSERVED'
    need(driver.showing_bound_document(driver.popup_uri) == first, 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
    driver.key('Escape', window=first[1])
    driver.await_value(driver.listing_returned, 'BROWSER_RETURN_UNAVAILABLE')
    facts['firstEscape'] = 'LISTING_CONTEXT_OBSERVED'
    facts['stage'] = 'KEYBOARD_REOPEN_AND_READ'
    active = driver.open_popup(facts)
    facts['keyboardOpen'] = 'NAMED_ACTION_AND_POPUP_OBSERVED'
    facts['toolbarStep'] = 'POPUP_READ_FOCUS'
    control = driver.focus_read(active)
    facts['readFocus'] = 'NAMED_FOCUS_OBSERVED'
    driver.activate_selected(control, {'Read this listing'}, {ax.Role.PUSH_BUTTON}, document=active[0])
    facts['readEnter'] = 'NATIVE_DISPATCH_RETURNED'
    required = {TITLE, EXCERPT, LISTING, 'Odoo Recruitment · Job 1', 'Employer not identified on this listing.', 'Read at'}

    def observed_preview():
        if driver.showing_bound_document(driver.popup_uri) != active:
            return None
        displayed = driver.visible_text(active[0])
        if required <= displayed and any(UTC_READ.fullmatch(item) for item in displayed):
            return driver.showing_bound_document(driver.popup_uri) == active
        return None

    driver.await_value(observed_preview, 'PREVIEW_FIELDS_UNAVAILABLE', seconds=8)
    facts['preview'] = 'SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'
    extent = driver.native_rect(active[0])
    facts['popupNativeWidth'] = extent.width
    facts['popupNativeHeight'] = extent.height
    driver.key('Escape', window=active[1])
    driver.await_value(driver.listing_returned, 'BROWSER_RETURN_UNAVAILABLE')
    facts['secondEscape'] = 'LISTING_CONTEXT_OBSERVED'
    facts['stage'] = 'COMPLETE'
    facts['outcome'] = 'READ_PREVIEW_OBSERVED'


def run_unpinned_keyboard(scope, ax, facts):
    driver = Driver(scope, ax)
    driver.await_owned_accessibility()
    facts['browserAccessibility'] = 'OWNED_APPLICATION_OBSERVED'
    facts['stage'] = 'LOAD_UNPACKED'
    identifier = driver.install(facts)
    driver.popup_uri = 'chrome-extension://' + identifier + '/popup.html'
    # This fixture ID is scoped to the run; the outer receipt may omit it.
    facts['installedExtensionId'] = identifier
    facts['packageChannel'] = 'DEVELOPER_LOAD_UNPACKED'
    facts['stage'] = 'OWNED_LISTING'
    driver.goto(LISTING)
    driver.await_value(driver.listing_title, 'OWNED_LISTING_UNAVAILABLE')
    listing=driver.showing_bound_document(LISTING)
    need(listing is not None,'OWNED_LISTING_UNAVAILABLE')
    headings=driver.matching({TITLE},{ax.Role.HEADING},root=listing[0])
    need(len(headings)==1,'OWNED_LISTING_UNAVAILABLE')
    driver.keyboard_listing=(listing[0],listing[1],headings[0])
    driver.scroll_listing=listing
    facts['stage'] = 'FIRST_TOOLBAR_OPEN'
    facts['keyboardMethod']='UNPINNED_EXTENSIONS_MENU';facts['keyboardProgress']=[]
    first = driver.open_unpinned_popup(facts,'FIRST')
    initial = driver.visible_text(first[0])
    need('Listing preview' in initial and TITLE not in initial and EXCERPT not in initial,
         'INITIAL_POPUP_UNAVAILABLE')
    facts['initialPreview'] = 'EMPTY_OBSERVED'
    facts['keyboardProgress'].append('FIRST_EMPTY_OBSERVED')
    need(driver.pointer_popup_document() == first, 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
    driver.key('Escape', window=first[1])
    facts['keyboardProgress'].append('FIRST_ESCAPE_RETURNED')
    driver.await_value(driver.listing_returned, 'BROWSER_RETURN_UNAVAILABLE')
    facts['firstEscape'] = 'LISTING_CONTEXT_OBSERVED'
    facts['keyboardProgress'].append('FIRST_LISTING_REBOUND')
    facts['stage'] = 'KEYBOARD_REOPEN_AND_READ'
    active = driver.open_unpinned_popup(facts,'SECOND')
    driver.scroll_listing=(listing[0],active[1])
    driver.keyboard_scroll_guard=lambda:driver.captured_listing_during_popup(active)
    facts['keyboardOpen'] = 'NAMED_ACTION_AND_POPUP_OBSERVED'
    facts['keyboardRoute'] = 'EXTENSIONS_MENU_TWICE'
    facts['toolbarStep'] = 'POPUP_READ_FOCUS'
    control = driver.focus_unpinned_read(active,facts)
    facts['readFocus'] = 'NAMED_FOCUS_OBSERVED'
    facts['keyboardProgress'].append('READ_FOCUS_OBSERVED')
    driver.activate_unpinned_read(control,active,facts)
    facts['readEnter'] = 'NATIVE_DISPATCH_RETURNED'
    facts['keyboardProgress'].append('READ_ENTER_RETURNED')
    accumulated=set();preview_state={'ready':False}
    fields=(*PREVIEW_FIELDS,'timestamp')
    def observed_preview():
        need(driver.pointer_popup_document()==active,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        displayed=driver.visible_text(active[0]);excerpt=driver.visible_excerpt(active)
        need(driver.pointer_popup_document()==active,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        observation=preview_observation(displayed)
        observation['excerpt']='OBSERVED' if excerpt['content']=='EXACT_MATCH' else 'NOT_OBSERVED'
        facts['keyboardPreviewObservation']=observation;facts['keyboardExcerptObservation']=excerpt
        status=observation['status']
        if status in ('INACCESSIBLE','UNSUPPORTED','UNVERIFIABLE','CHANGED','UNAVAILABLE','TIMEOUT','MULTIPLE') or (preview_state['ready'] and status=='READING'):
            raise Stop('PREVIEW_FIELDS_UNAVAILABLE')
        if status=='READY':preview_state['ready']=True;facts['keyboardPreviewReady']='READY_OBSERVED'
        if preview_state['ready'] and excerpt['content'] in ('EMPTY_FALLBACK','EMPTY','MISMATCH'):
            raise Stop('PREVIEW_FIELDS_UNAVAILABLE')
        if preview_state['ready'] and status in ('READY','NONE_OBSERVED'):
            if 'baseline' in preview_state:
                accumulated.clear();accumulated.update(preview_state['baseline'])
            accumulated.update(key for key in fields if observation[key]=='OBSERVED')
            facts['keyboardPreviewCumulative']={key:'OBSERVED' if key in accumulated else 'NOT_OBSERVED' for key in fields}
            if excerpt['content']=='EXACT_MATCH':facts['keyboardExcerptEvidence']=dict(excerpt)
        return preview_state['ready'] and len(accumulated)==len(fields) and excerpt['content']=='EXACT_MATCH'
    def preview_or_ready():
        if observed_preview():return 'COMPLETE'
        return 'READY' if facts.get('keyboardPreviewObservation',{}).get('status')=='READY' else None
    outcome=driver.await_value(preview_or_ready,'PREVIEW_FIELDS_UNAVAILABLE',seconds=11)
    if outcome=='READY':
        facts['keyboardPreviewBefore']=dict(facts['keyboardPreviewObservation'])
        preview_state['baseline']=set(accumulated)
        scroll_facts={}
        focus=driver.scroll_focused_popup(active,None,scroll_facts)
        binding=scroll_facts.get('postKeyBinding');sampled_focus=scroll_facts.get('postKeyFocus')
        if (scroll_facts.get('previewKeyScroll')=='NATIVE_PAGE_DOWN_RETURNED'
                and scroll_facts.get('keyScope')=={'phase':'COMPLETE','result':'MATCHED'}
                and binding=='MATCHED' and sampled_focus in ('SAME_SHOWING','SAME_NOT_SHOWING')):
            facts['keyboardScrollEvidence']={'dispatch':'RETURNED','binding':binding,'focus':sampled_focus}
        need(focus in ('SAME_SHOWING','SAME_NOT_SHOWING') and 'keyboardScrollEvidence' in facts,'PREVIEW_FIELDS_UNAVAILABLE')
        driver.await_value(observed_preview,'PREVIEW_FIELDS_UNAVAILABLE',seconds=2)
        need(driver.rebind_key_scroll(scroll_facts) in ('SAME_SHOWING','SAME_NOT_SHOWING')
             and scroll_facts.get('postKeyBinding')=='MATCHED','PREVIEW_FIELDS_UNAVAILABLE')
        facts['keyboardPreviewMode']='PAGE_DOWN'
    else:facts['keyboardPreviewMode']='NO_SCROLL'
    facts['preview'] = 'SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'
    facts['keyboardProgress'].append('PREVIEW_OBSERVED')
    extent = driver.native_rect(active[0])
    facts['popupNativeWidth'] = extent.width
    facts['popupNativeHeight'] = extent.height
    def final_preview_scope():
        need(driver.captured_listing_during_popup(active) and observed_preview()
             and driver.captured_listing_during_popup(active),'PREVIEW_FIELDS_UNAVAILABLE')
    driver.key('Escape', window=active[1],pre_dispatch=final_preview_scope)
    facts['keyboardProgress'].append('SECOND_ESCAPE_RETURNED')
    driver.await_value(driver.listing_returned, 'BROWSER_RETURN_UNAVAILABLE')
    facts['secondEscape'] = 'LISTING_CONTEXT_OBSERVED'
    facts['keyboardProgress'].append('SECOND_LISTING_REBOUND')
    facts['stage'] = 'COMPLETE'
    facts['outcome'] = 'MENU_KEYBOARD_READ_PREVIEW_OBSERVED'


def run_pointer(scope, ax, facts):
    driver=Driver(scope,ax)
    driver.await_owned_accessibility();facts['browserAccessibility']='OWNED_APPLICATION_OBSERVED'
    facts['stage']='LOAD_UNPACKED'
    identifier=driver.install(facts)
    driver.popup_uri='chrome-extension://'+identifier+'/popup.html'
    facts['installedExtensionId']=identifier;facts['packageChannel']='DEVELOPER_LOAD_UNPACKED'
    facts['stage']='OWNED_LISTING';driver.goto(LISTING)
    driver.await_value(driver.listing_title,'OWNED_LISTING_UNAVAILABLE')
    # The optional key-scroll route can use only this already qualified listing.
    try:driver.scroll_listing=driver.showing_bound_document(LISTING)
    except (Stop,AttributeError):driver.scroll_listing=None
    facts['stage']='FIRST_TOOLBAR_OPEN';popup=driver.pointer_open_popup(facts)
    facts['stage']='POINTER_READ_PREVIEW'
    initial=driver.visible_text(popup[0])
    need('Listing preview' in initial and TITLE not in initial and EXCERPT not in initial,'INITIAL_POPUP_UNAVAILABLE')
    facts['pointerInitial']='EMPTY_OBSERVED'
    driver.pointer_read(popup);facts['pointerRead']='OWNED_READ_CLICK_RETURNED'
    try:
        if driver.pointer_popup_document() == popup:
            extent = driver.native_rect(popup[0])
            if driver.pointer_popup_document() == popup:
                facts['popupNativeWidth']=extent.width;facts['popupNativeHeight']=extent.height
    except Stop as exc:
        if str(exc) != 'ACCESSIBILITY_GEOMETRY_UNAVAILABLE':raise
    required={TITLE,EXCERPT,LISTING,'Odoo Recruitment · Job 1','Employer not identified on this listing.','Read at'}
    accumulated = set()
    preview_state = {'ready': False, 'scrolls': 0}
    def preview():
        observed_popup=driver.pointer_popup_document()
        if observed_popup!=popup:
            facts['previewObservation']=unavailable_preview_observation()
            if observed_popup is not None:raise Stop('POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            return None
        displayed=driver.visible_text(popup[0])
        excerpt_observation=driver.visible_excerpt(popup)
        observed_popup=driver.pointer_popup_document()
        if observed_popup!=popup:
            facts['previewObservation']=unavailable_preview_observation()
            if observed_popup is not None:raise Stop('POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            return None
        facts['excerptObservation']=excerpt_observation
        facts['previewObservation']=preview_observation(displayed)
        facts['previewObservation']['excerpt']='OBSERVED' if excerpt_observation['content']=='EXACT_MATCH' else 'NOT_OBSERVED'
        status = facts['previewObservation']['status']
        if status in ('INACCESSIBLE','UNSUPPORTED','UNVERIFIABLE','CHANGED','UNAVAILABLE','TIMEOUT','MULTIPLE') or (preview_state['ready'] and status == 'READING'):
            raise Stop('PREVIEW_FIELDS_UNAVAILABLE')
        if status == 'READY':
            preview_state['ready'] = True;facts['previewReady']='READY_OBSERVED'
        if preview_state['ready'] and excerpt_observation['content']=='EXACT_MATCH':
            facts['excerptEvidence']='PARAGRAPH_EXACT_MATCH'
            facts['excerptMatchObservation']=excerpt_observation.copy()
        if preview_state['ready'] and excerpt_observation['content'] in ('EMPTY_FALLBACK','EMPTY','MISMATCH'):
            raise Stop('PREVIEW_FIELDS_UNAVAILABLE')
        if preview_state['ready'] and status in ('READY','NONE_OBSERVED'):
            accumulated.update(key for key in (*PREVIEW_FIELDS,'timestamp') if facts['previewObservation'][key]=='OBSERVED')
            if preview_state['scrolls']:
                facts['previewCumulative'] = {key: 'OBSERVED' if key in accumulated else 'NOT_OBSERVED' for key in (*PREVIEW_FIELDS,'timestamp')}
        return (preview_state['ready'] and (((required-{EXCERPT})<=displayed and excerpt_observation['content']=='EXACT_MATCH' and any(UTC_READ.fullmatch(item) for item in displayed)) or
                (preview_state['scrolls'] > 0 and len(accumulated)==len(PREVIEW_FIELDS)+1)))
    def preview_or_ready():
        if preview():return 'COMPLETE'
        return 'READY' if facts.get('previewObservation',{}).get('status')=='READY' else None
    try:
        if driver.await_value(preview_or_ready,'PREVIEW_FIELDS_UNAVAILABLE',seconds=11)=='READY':
            raise Stop('PREVIEW_FIELDS_UNAVAILABLE')
    except Stop as exc:
        if (str(exc) != 'PREVIEW_FIELDS_UNAVAILABLE' or facts.get('previewObservation',{}).get('status') != 'READY'
                or facts.get('excerptObservation',{}).get('content') in ('EMPTY_FALLBACK','EMPTY','MISMATCH')):raise
        facts['previewBeforeScroll'] = facts['previewObservation'].copy()
        facts['excerptBeforeScroll'] = facts['excerptObservation'].copy()
        def passive_stop():
            initial_focus=facts.get('postKeyFocus')
            try:
                if preview():facts['pointerPreview']='SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'
            finally:
                driver.rebind_key_scroll(facts)
                if initial_focus in ('DIFFERENT','AMBIGUOUS','UNAVAILABLE'):facts['postKeyFocus']=initial_focus
                if 'previewObservation' in facts:facts['previewAfterScroll']=facts['previewObservation'].copy()
                if 'excerptObservation' in facts:facts['excerptAfterScroll']=facts['excerptObservation'].copy()
            raise Stop('POST_KEY_FOCUS_UNAVAILABLE')
        # Attempt one bound Page Down as soon as the exact ready state appears,
        # before any wheel input can move the focused control out of view.
        facts['previewScrollAttempt']=1;preview_state['keyboardUsed']=True
        marker_before=driver.scroll_marker(popup)
        try:focus=driver.scroll_focused_popup(popup,None,facts)
        except Stop as key_error:
            if str(key_error)!='PREVIEW_SCROLL_UNAVAILABLE':raise
            facts['previewScrollFailure']='KEY_FOCUS_UNAVAILABLE'
            raise Stop('PREVIEW_FIELDS_UNAVAILABLE') from key_error
        facts['previewScroll']='NATIVE_KEY_STEP_RETURNED'
        facts.setdefault('previewScrollMethods',[]).append('FOCUSED_PAGE_DOWN')
        preview_state['scrolls']+=1
        facts['previewScrollPhase']='MOVEMENT_OBSERVATION'
        marker_after=driver.scroll_marker(popup)
        facts.setdefault('previewScrollMovement',[]).append(classify_scroll_movement(marker_before,marker_after))
        facts['previewScrollPhase']='POST_OBSERVATION'
        if focus not in ('SAME_SHOWING','SAME_NOT_SHOWING'):passive_stop()
        try:
            driver.await_value(preview,'PREVIEW_FIELDS_UNAVAILABLE',seconds=1)
            facts['previewAfterScroll']=facts['previewObservation'].copy()
            facts['excerptAfterScroll']=facts['excerptObservation'].copy()
            scroll_complete=True
        except Stop as poll_error:
            if str(poll_error)!='PREVIEW_FIELDS_UNAVAILABLE':raise
            facts['previewAfterScroll']=facts['previewObservation'].copy()
            facts['excerptAfterScroll']=facts['excerptObservation'].copy()
            if (facts['previewObservation'].get('status') not in ('READY','NONE_OBSERVED')
                    or facts.get('excerptObservation',{}).get('content') in ('EMPTY_FALLBACK','EMPTY','MISMATCH')):raise
            scroll_complete=False
        for index in range(1,4) if not scroll_complete else ():
            if preview_state.get('keyboardUsed',False):
                focus=driver.rebind_key_scroll(facts)
                if focus not in ('SAME_SHOWING','SAME_NOT_SHOWING'):passive_stop()
            facts['previewScrollAttempt']=index+1
            facts.pop('previewPointer',None);facts.pop('previewScrollFailure',None)
            def ready():
                if driver.pointer_popup_document() != popup:return False
                observed = preview_observation(driver.visible_text(popup[0]))
                current_excerpt=driver.visible_excerpt(popup)
                return (preview_state['ready'] and observed['status'] in ('READY','NONE_OBSERVED')
                        and current_excerpt['content'] not in ('EMPTY_FALLBACK','EMPTY','MISMATCH')
                        and driver.pointer_popup_document() == popup)
            marker_before=driver.scroll_marker(popup)
            method='POINTER_WHEEL'
            try:
                driver.scroll_owned_popup(popup, ready, facts)
            except Stop as scroll_error:
                if str(scroll_error) != 'PREVIEW_SCROLL_UNAVAILABLE':raise
                # The sole fallback is before any second wheel dispatch, after a
                # positive position read, with a freshly joined safe focus.
                if (preview_state['scrolls']>0 and facts.get('previewScrollPhase')=='HIT_TEST'
                        and facts.get('previewPointer') in ('ALREADY_AT_TARGET','MOVED_TO_TARGET')
                        and 'previewScrollFailure' not in facts and not preview_state.get('keyboardUsed',False)):
                    method='FOCUSED_PAGE_DOWN';preview_state['keyboardUsed']=True
                    try:focus=driver.scroll_focused_popup(popup,ready,facts)
                    except Stop as key_error:
                        if str(key_error)!='PREVIEW_SCROLL_UNAVAILABLE':raise
                        facts['previewScrollFailure']='KEY_FOCUS_UNAVAILABLE'
                        raise Stop('PREVIEW_FIELDS_UNAVAILABLE') from key_error
                else:
                    if preview_state['scrolls']==0:facts['previewScroll'] = 'BOUND_STEP_UNAVAILABLE'
                    raise Stop('PREVIEW_FIELDS_UNAVAILABLE') from scroll_error
            facts['previewScroll'] = 'NATIVE_STEP_RETURNED' if method=='POINTER_WHEEL' else 'NATIVE_KEY_STEP_RETURNED'
            facts.setdefault('previewScrollMethods',[]).append(method)
            preview_state['scrolls'] += 1
            facts['previewScrollPhase']='MOVEMENT_OBSERVATION'
            marker_after=driver.scroll_marker(popup)
            facts.setdefault('previewScrollMovement',[]).append(classify_scroll_movement(marker_before,marker_after))
            facts['previewScrollPhase']='POST_OBSERVATION'
            if method=='FOCUSED_PAGE_DOWN' and focus not in ('SAME_SHOWING','SAME_NOT_SHOWING'):passive_stop()
            try:
                driver.await_value(preview,'PREVIEW_FIELDS_UNAVAILABLE',seconds=1)
                facts['previewAfterScroll'] = facts['previewObservation'].copy()
                facts['excerptAfterScroll'] = facts['excerptObservation'].copy()
                break
            except Stop as poll_error:
                if str(poll_error) != 'PREVIEW_FIELDS_UNAVAILABLE':raise
                facts['previewAfterScroll'] = facts['previewObservation'].copy()
                facts['excerptAfterScroll'] = facts['excerptObservation'].copy()
                if (facts['previewObservation'].get('status') not in ('READY','NONE_OBSERVED')
                        or facts.get('excerptObservation',{}).get('content') in ('EMPTY_FALLBACK','EMPTY','MISMATCH')):raise
        else:
            if not scroll_complete:raise Stop('PREVIEW_FIELDS_UNAVAILABLE')
    facts['pointerPreview']='SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'
    if preview_state.get('keyboardUsed',False):
        if driver.rebind_key_scroll(facts) not in ('SAME_SHOWING','SAME_NOT_SHOWING'):
            raise Stop('POST_KEY_FOCUS_UNAVAILABLE')
    extent=driver.native_rect(popup[0]);facts['popupNativeWidth']=extent.width;facts['popupNativeHeight']=extent.height
    need(driver.pointer_popup_document()==popup,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
    if preview_state.get('keyboardUsed',False):
        if driver.rebind_key_scroll(facts) not in ('SAME_SHOWING','SAME_NOT_SHOWING'):
            raise Stop('POST_KEY_FOCUS_UNAVAILABLE')
    driver.key('Escape',window=popup[1]);driver.await_value(driver.listing_returned,'BROWSER_RETURN_UNAVAILABLE')
    facts['pointerEscape']='LISTING_CONTEXT_OBSERVED'
    facts['stage']='COMPLETE';facts['outcome']='POINTER_READ_PREVIEW_OBSERVED'


def startup_surface(driver):
    """Read an already focused owned window without dispatching input."""
    try:
        window = driver.bound_window()
        observed = bool(driver.listing_title())
        if driver.bound_window() != window:
            return 'OWNED_SURFACE_UNAVAILABLE'
        return 'OWNED_LISTING_OBSERVED' if observed else 'OWNED_WINDOW_LISTING_NOT_CONFIRMED'
    except Stop:
        return 'OWNED_SURFACE_UNAVAILABLE'


def accessibility():
    import gi
    gi.require_version('Atspi', '2.0')
    from gi.repository import Atspi
    need(Atspi.init() in (0, 1), 'ACCESSIBILITY_BUS_UNAVAILABLE')
    Atspi.set_timeout(700, 1200)
    return Atspi


def main(argv):
    if len(argv) == 2 and argv[0] == '--observe-startup':
        surface = 'OWNED_SURFACE_UNAVAILABLE'
        try:
            need(sys.platform == 'linux', 'EXPLICIT_LINUX_SCOPE_REQUIRED')
            scope = checked_scope(argv[1])
            surface = startup_surface(Driver(scope, accessibility()))
        except (Exception, KeyboardInterrupt):
            pass
        print(json.dumps({'schema': 'kar17-chrome-startup-observation-v1', 'surface': surface}, sort_keys=True))
        return 0
    facts = {'schema': 'kar17-chrome-journey-v1', 'outcome': 'INCOMPLETE', 'stage': 'PREFLIGHT',
             'compact': 'NOT_MEASURED', 'cssViewport': 'NOT_MEASURED', 'paintedFocus': 'NOT_MEASURED',
             'unsupported': 'NOT_RUN', 'denial': 'NOT_RUN'}
    try:
        need(len(argv) == 1 and sys.platform == 'linux', 'EXPLICIT_LINUX_SCOPE_REQUIRED')
        scope = checked_scope(argv[0])
        run_unpinned_keyboard(scope, accessibility(), facts)
    except Stop as exc:
        facts['reason'] = str(exc)
    except (Exception, KeyboardInterrupt):
        facts['reason'] = 'HOSTED_INTERACTION_UNAVAILABLE'
    print(json.dumps(facts, sort_keys=True, separators=(',', ':')))
    return 0 if facts['outcome'] in ('READ_PREVIEW_OBSERVED','POINTER_READ_PREVIEW_OBSERVED','MENU_KEYBOARD_READ_PREVIEW_OBSERVED') else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
