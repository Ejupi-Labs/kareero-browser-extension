"""Read-only, bounded native ownership checks around the action's display samples."""
import ctypes as c
from dataclasses import dataclass
import select
import struct
import time

import browser


FAILURES = ('native-absent', 'native-unmapped', 'native-ambiguous', 'native-unowned',
            'native-covered', 'native-changed', 'native-invalid', 'native-limit', 'native-bounds')
SCREEN = (0, 0, 1920, 1350)
MAX_WINDOWS = 384


def _check(condition, reason='native-invalid'):
    if not condition:
        raise browser.BrowserFailure(reason)


@dataclass(frozen=True)
class _Node:
    parent: int
    bounds: tuple
    visible: bool
    unmanaged: bool
    pid: int = 0
    transient: int = 0
    leader: int = 0
    border: int = 0


@dataclass(frozen=True)
class _Tree:
    root: int
    focused: int
    client: int
    # Insertion order is the server's bottom-to-top order within each parent.
    nodes: dict

    def branch(self, node):
        path = []
        while node != self.root:
            _check(node in self.nodes and node not in path, 'native-unowned')
            path.append(node)
            node = self.nodes[node].parent
        _check(path, 'native-unowned')
        return tuple(reversed(path))


@dataclass(frozen=True)
class _Presentation:
    path: tuple
    client: _Node
    focus: tuple

    @property
    def bounds(self):
        return self.client.bounds


def _contains(outer, inner):
    return (outer[0] <= inner[0] < inner[2] <= outer[2]
            and outer[1] <= inner[1] < inner[3] <= outer[3])


def _overlaps(a, b):
    return a[0] < b[2] and a[1] < b[3] and b[0] < a[2] and b[1] < a[3]


def _clear(bounds, other):
    x, y, right, bottom = other.bounds
    border = other.border
    _check(not _overlaps((x-border, y-border, right+border, bottom+border),
                         bounds), 'native-covered')


def _unobscured(popup, other):
    _clear(popup.bounds, other)


@dataclass(frozen=True)
class _Embedded:
    root: int
    bounds: tuple
    focus: tuple
    leader: object
    stack: tuple
    covers: tuple

    def require_clear(self, bounds):
        # Only the exact display matcher supplies the action's physical edges.
        _check(type(bounds) is tuple and len(bounds) == 4
               and all(type(value) is int for value in bounds)
               and _contains(self.bounds, bounds), 'native-bounds')
        for node in self.covers:
            _clear(bounds, node)


def _embedded_owner(tree, pid):
    owner = tree.client
    path = tree.branch(owner)
    focus = tree.branch(tree.focused)
    main = tree.nodes[owner]
    _check(owner in focus and main.pid == pid > 0 and not main.transient, 'native-unowned')
    _check(all(tree.nodes[key].visible for key in path), 'native-unmapped')
    _check(_contains(SCREEN, main.bounds)
           and all(_contains(tree.nodes[key].bounds, main.bounds) for key in path), 'native-bounds')
    leader = tree.nodes.get(main.leader)
    if main.leader:
        _check(leader is not None and leader.pid in (0, pid), 'native-unowned')
    for key in focus[len(path):]:
        child = tree.nodes[key]
        _check(child.pid in (0, pid) and not child.transient
               and child.leader in (0, main.leader), 'native-unowned')

    # Preserve sibling order, including the window manager's framing layers.
    # Neither a matching PID nor a missing PID proves a child belongs to Aura.
    stack = tuple((key, node) for key, node in tree.nodes.items() if node.visible)
    covers = [node for key, node in stack if key != owner and owner in tree.branch(key)]
    for member in path:
        above = False
        for key, node in stack:
            if key == member:
                above = True
            elif above and node.parent == tree.nodes[member].parent:
                covers.append(node)
    return _Embedded(tree.root, main.bounds, tuple((key, tree.nodes[key]) for key in focus),
                     leader, stack, tuple(covers))


def _choose(prior, tree, pid):
    owner = prior.client
    main = prior.nodes[owner]
    _check(tree.root == prior.root and tree.nodes.get(owner) == main
           and tree.branch(owner) == prior.branch(owner), 'native-changed')
    _check(main.visible and main.pid == pid and pid > 0, 'native-unowned')
    layers = [key for key, node in tree.nodes.items() if node.parent == tree.root and node.visible]
    fresh = [key for key in layers if key not in prior.nodes or not prior.nodes[key].visible]
    if not fresh:
        hidden = any(not node.visible and node.pid == pid and key not in prior.nodes
                     for key, node in tree.nodes.items())
        raise browser.BrowserFailure('native-unmapped' if hidden else 'native-absent')
    _check(len(fresh) == 1, 'native-ambiguous')
    layer = fresh[0]
    clients = [key for key, node in tree.nodes.items() if node.pid and tree.branch(key)[0] == layer]
    _check(clients, 'native-unowned')
    _check(len(clients) == 1, 'native-ambiguous')
    key, = clients
    _check(not any(other != key and node.pid and node.visible
                   and (other not in prior.nodes or not prior.nodes[other].visible)
                   for other, node in tree.nodes.items()), 'native-ambiguous')
    popup = tree.nodes[key]
    path = tree.branch(key)
    _check(popup.visible and all(tree.nodes[x].visible for x in path), 'native-unmapped')
    _check(key not in prior.nodes or not prior.nodes[key].visible, 'native-changed')
    _check(popup.pid == pid and key != owner and tree.client in (key, owner), 'native-unowned')
    _check(tree.client in tree.branch(tree.focused), 'native-unowned')
    if popup.leader:
        _check(popup.leader in tree.nodes and tree.nodes[popup.leader].pid in (0, pid)
               and (not main.leader or main.leader == popup.leader), 'native-unowned')
    if popup.transient:
        _check(popup.transient == owner, 'native-unowned')
    else:
        _check(key == layer and popup.unmanaged and popup.leader == main.leader != 0
               and prior.nodes.get(main.leader) == tree.nodes[main.leader]
               and tree.client == owner and tree.focused == prior.focused, 'native-unowned')
    _check(_contains(SCREEN, popup.bounds), 'native-bounds')
    _check(layers.index(tree.branch(owner)[0]) < layers.index(layer), 'native-covered')
    # Even an unnamed child without a client PID stacks above its parent.
    for other, child in tree.nodes.items():
        if child.visible and other != key and key in tree.branch(other):
            _unobscured(popup, child)
    for member in path:
        node = tree.nodes[member]
        _check(_contains(node.bounds, popup.bounds), 'native-bounds')
        above = False
        for other, sibling in tree.nodes.items():
            if other == member:
                above = True
            elif above and sibling.parent == node.parent and sibling.visible:
                _unobscured(popup, sibling)
    return _Presentation(path, popup, (tree.focused, tree.client))


# Use checked core XCB requests. No names, window contents, events or input.
class _Cookie(c.Structure):
    _fields_ = [('sequence', c.c_uint)]


class _Reader:
    def __init__(self, deadline):
        self.deadline = deadline
        self.left = 2400
        self.x = c.CDLL('libxcb.so.1')
        self.free = c.CDLL(None).free
        self.free.argtypes, self.free.restype = [c.c_void_p], None
        ptr, integer, word = c.c_void_p, c.c_int, c.c_uint32
        signatures = {
            'connect': (ptr, c.c_char_p, c.POINTER(integer)),
            'disconnect': (None, ptr), 'connection_has_error': (integer, ptr),
            'get_file_descriptor': (integer, ptr), 'flush': (integer, ptr),
            'poll_for_reply': (integer, ptr, word, c.POINTER(ptr), c.POINTER(ptr)),
            'get_input_focus': (_Cookie, ptr), 'query_tree': (_Cookie, ptr, word),
            'get_geometry': (_Cookie, ptr, word), 'get_window_attributes': (_Cookie, ptr, word),
            'intern_atom': (_Cookie, ptr, c.c_uint8, c.c_uint16, c.c_char_p),
            'get_property': (_Cookie, ptr, c.c_uint8, word, word, word, word, word),
        }
        for name, (result, *args) in signatures.items():
            function = getattr(self.x, 'xcb_' + name)
            function.argtypes, function.restype = args, result

    def query(self, method, *args):
        self.left -= 1
        _check(self.left >= 0 and time.monotonic() < self.deadline, 'native-limit')
        cookie = getattr(self.x, 'xcb_' + method)(self.conn, *args)
        _check(cookie.sequence and self.x.xcb_flush(self.conn) > 0)
        reply, error = c.c_void_p(), c.c_void_p()
        try:
            while not self.x.xcb_poll_for_reply(self.conn, cookie.sequence, c.byref(reply), c.byref(error)):
                _check(not self.x.xcb_connection_has_error(self.conn))
                remaining = self.deadline - time.monotonic()
                _check(remaining > 0 and select.select([self.fd], [], [], remaining)[0], 'native-limit')
            _check(reply.value and not error.value)
            head = c.string_at(reply, 32)
            kind, _, sequence, length = struct.unpack_from('=BBHI', head)
            _check(kind == 1 and sequence == cookie.sequence & 65535)
            _check(length <= MAX_WINDOWS, 'native-limit')
            return c.string_at(reply, 32 + 4*length)
        finally:
            self.free(reply)
            self.free(error)

    def atom(self, name):
        reply = self.query('intern_atom', 1, len(name), name)
        _check(len(reply) == 32)
        return struct.unpack_from('=I', reply, 8)[0]

    def property(self, key, atom, expected):
        if not atom:
            return 0
        # AnyPropertyType distinguishes genuine absence from a conflicting type.
        reply = self.query('get_property', 0, key, atom, 0, 0, 1)
        kind, remaining, count = struct.unpack_from('=III', reply, 8)
        if not kind:
            _check(len(reply) == 32 and reply[1] == remaining == count == 0)
            return 0
        _check(kind == expected and reply[1] == 32 and not remaining and count == 1 and len(reply) == 36)
        value = struct.unpack_from('=I', reply, 32)[0]
        _check(value > 0)
        return value

    def geometry(self, key):
        data = self.query('get_geometry', key)
        _check(len(data) == 32)
        return struct.unpack_from('=IhhHHH', data, 8)

    def focus(self):
        data = self.query('get_input_focus')
        _check(len(data) == 32)
        return struct.unpack_from('=I', data, 8)[0]

    def read(self, focused, client):
        number = c.c_int()
        self.conn = self.x.xcb_connect(b':87', c.byref(number))
        _check(self.conn)
        try:
            _check(number.value == 0 and not self.x.xcb_connection_has_error(self.conn))
            self.fd = self.x.xcb_get_file_descriptor(self.conn)
            _check(self.fd >= 0)
            _check(self.focus() == focused, 'native-changed')
            root = self.geometry(client)[0]
            _check(root > 1 and self.geometry(root) == (root, *SCREEN, 0), 'native-bounds')
            pid_atom = self.atom(b'_NET_WM_PID')
            leader_atom = self.atom(b'WM_CLIENT_LEADER')
            _check(pid_atom)
            nodes = {}

            def walk(parent, ancestor, dx, dy, depth):
                _check(depth <= 12, 'native-limit')
                reply = self.query('query_tree', parent)
                actual, above, count = struct.unpack_from('=IIH', reply, 8)
                _check(actual == root and above == ancestor and len(reply) == 32+4*count)
                for key in struct.unpack_from(f'={count}I', reply, 32):
                    _check(len(nodes) < MAX_WINDOWS, 'native-limit')
                    _check(key > 1 and key != root and key not in nodes)
                    attrs = self.query('get_window_attributes', key)
                    _check(len(attrs) == 44 and attrs[26] <= 2 and attrs[27] <= 1)
                    kind = struct.unpack_from('=H', attrs, 12)[0]
                    _check(kind in (1, 2))
                    screen, x, y, width, height, border = self.geometry(key)
                    _check(screen == root and width and height)
                    left, top = dx+x+border, dy+y+border
                    bounds = (left, top, left+width, top+height)
                    pid = self.property(key, pid_atom, 6)  # CARDINAL
                    leader = self.property(key, leader_atom, 33) if pid else 0  # WINDOW
                    transient = self.property(key, 68, 33) if pid else 0  # WM_TRANSIENT_FOR
                    nodes[key] = _Node(parent, bounds, kind == 1 and attrs[26] == 2,
                                       bool(attrs[27]), pid, transient, leader, border)
                    walk(key, parent, left, top, depth+1)
            walk(root, 0, 0, 0, 0)
            _check(self.focus() == focused, 'native-changed')
            _check(time.monotonic() < self.deadline, 'native-limit')
            tree = _Tree(root, focused, client, nodes)
            _check(client in tree.branch(focused) and nodes[client].visible, 'native-unowned')
            return tree
        finally:
            self.x.xcb_disconnect(self.conn)


def _observe(toolbar):
    with browser.boundary('native-invalid'):
        end = min(toolbar.client.deadline, time.monotonic()+2)
        focused, client = browser.focused_window(toolbar)
        tree = _Reader(end).read(int(focused), int(client))
        _check(tree.nodes[tree.client].pid == toolbar.pid, 'native-unowned')
        return tree


def baseline(toolbar):
    tree = _observe(toolbar)
    _embedded_owner(tree, toolbar.pid)
    return tree


def embedded(toolbar, prior, previous=None):
    # This route is selected before opening. Never fall back from _choose.
    tree = _observe(toolbar)
    _check((tree.root, tree.client, tree.focused) == (prior.root, prior.client, prior.focused),
           'native-changed')
    _check(not any(node.parent == tree.root and node.visible
                   and (key not in prior.nodes or not prior.nodes[key].visible)
                   for key, node in tree.nodes.items()), 'native-ambiguous')
    observed = _embedded_owner(tree, toolbar.pid)
    _check(observed == _embedded_owner(prior, toolbar.pid)
           and (previous is None or observed == previous), 'native-changed')
    return observed


def present(toolbar, prior, previous=None):
    observed = _choose(prior, _observe(toolbar), toolbar.pid)
    _check(previous is None or observed == previous, 'native-changed')
    return observed
