"""Synthetic stacking and wire records. Never connect to a display."""
from dataclasses import replace
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import browser
import presentation as p


PID = 700
ROOT = 20
OWNER = 30
LEADER = 32
ACTION = 40
AREA = (800, 82, 1180, 480)
MAIN = p._Node(29, (300, 30, 1260, 830), True, False, PID, leader=LEADER)
POPUP = p._Node(ROOT, AREA, True, True, PID, OWNER, LEADER)


def original():
    return p._Tree(ROOT, OWNER, OWNER, {
        LEADER: p._Node(ROOT, (0, 0, 1, 1), False, True),
        29: p._Node(ROOT, (298, 4, 1262, 832), True, False),
        OWNER: MAIN,
    })


def opened(popup=POPUP):
    tree = original()
    tree.nodes[ACTION] = popup
    return tree


class OwnershipTests(unittest.TestCase):
    def refusal(self, reason, tree, prior=None):
        with self.assertRaisesRegex(browser.BrowserFailure, '^native-' + reason + '$'):
            p._choose(prior or original(), tree, PID)

    def test_exact_transient_and_verified_unmanaged_client(self):
        for popup in (POPUP, replace(POPUP, transient=0), replace(POPUP, leader=0)):
            tree = opened(popup)
            self.assertEqual(p._choose(original(), tree, PID).bounds, AREA)
        # A managed client can have its own focus and a frame above the browser.
        tree = original()
        tree.nodes[39] = p._Node(ROOT, (796, 80, 1184, 484), True, False)
        tree.nodes[ACTION] = replace(POPUP, parent=39, unmanaged=False)
        tree = replace(tree, client=ACTION, focused=ACTION)
        self.assertEqual(p._choose(original(), tree, PID).path, (39, ACTION))
        tree.nodes[41] = p._Node(39, (802, 80, 810, 83), True, False)
        self.refusal('covered', tree)

    def test_absence_hidden_reused_or_competing_windows(self):
        self.refusal('absent', original())
        self.refusal('unmapped', opened(replace(POPUP, visible=False)))
        self.refusal('absent', opened(), opened())
        self.assertEqual(p._choose(opened(replace(POPUP, visible=False)), opened(), PID).bounds, AREA)
        tree = opened()
        tree.nodes[45] = replace(POPUP, pid=999)
        self.refusal('ambiguous', tree)
        tree.nodes[45] = replace(POPUP, parent=ACTION)
        self.refusal('ambiguous', tree)
        tree.nodes[45] = p._Node(ACTION, (800, 82, 801, 83), True, False)
        self.refusal('covered', tree)
        tree.nodes[45] = replace(tree.nodes[45], bounds=(800, 81, 801, 82))
        self.assertEqual(p._choose(original(), tree, PID).bounds, AREA)
        tree.nodes[45] = replace(tree.nodes[45], border=1)
        self.refusal('covered', tree)

    def test_presentation_refuses_new_unowned_child_on_second_sample(self):
        toolbar = SimpleNamespace(pid=PID, environment={}, client=SimpleNamespace(deadline=float('inf')))
        tree = opened()
        tree.nodes[45] = p._Node(ACTION, (1179, 479, 1180, 480), True, False)
        focus = [b'30\n', b'30\n', b'_NET_WM_PID(CARDINAL) = 700\n', b'30\n']
        with patch.object(browser, 'desktop_command', side_effect=focus*3), patch.object(p, '_Reader') as reader:
            reader.return_value.read.side_effect = [original(), opened(), tree]
            prior = p.baseline(toolbar)
            first = p.present(toolbar, prior)
            self.assertEqual(first.bounds, AREA)
            with self.assertRaisesRegex(browser.BrowserFailure, '^native-covered$'):
                p.present(toolbar, prior, first)
            self.assertEqual([call.args for call in reader.return_value.read.call_args_list], [(OWNER, OWNER)]*3)

    def test_conflicting_or_missing_ownership_is_never_a_fallback(self):
        for change in (dict(pid=0), dict(pid=999), dict(transient=LEADER), dict(leader=OWNER),
                       dict(transient=0, leader=0), dict(transient=0, unmanaged=False)):
            self.refusal('unowned', opened(replace(POPUP, **change)))
        tree = opened(replace(POPUP, transient=0))
        self.refusal('unowned', replace(tree, client=ACTION, focused=ACTION))
        self.refusal('unowned', replace(tree, focused=LEADER))
        tree.nodes[LEADER] = replace(tree.nodes[LEADER], pid=999)
        self.refusal('unowned', tree)
        tree = opened()
        tree.nodes[OWNER] = replace(MAIN, bounds=AREA)
        self.refusal('changed', tree)
        self.refusal('changed', replace(opened(), root=100))

    def test_root_stacking_bounds_and_one_pixel_border(self):
        self.refusal('bounds', opened(replace(POPUP, bounds=(800, 82, 1921, 480))))
        tree = opened()
        tree.nodes[29] = tree.nodes.pop(29)
        self.refusal('covered', tree)
        prior = original()
        cover = p._Node(ROOT, (1180, 82, 1200, 90), True, False)
        prior.nodes[60] = cover
        tree = opened()
        tree.nodes[60] = cover
        self.assertEqual(p._choose(prior, tree, PID).bounds, AREA)
        tree.nodes[60] = replace(cover, border=1)
        self.refusal('covered', tree, prior)

    def test_samples_must_keep_popup_and_focus(self):
        toolbar = SimpleNamespace(pid=PID)
        prior, tree = original(), opened()
        swapped = original()
        swapped.nodes[42] = POPUP
        for other in (swapped, replace(tree, client=ACTION, focused=ACTION),
                      opened(replace(POPUP, bounds=(801, 82, 1181, 480)))):
            with patch.object(p, '_observe', side_effect=[prior, tree, tree, other]):
                start = p.baseline(toolbar)
                native = p.present(toolbar, start)
                self.assertEqual(p.present(toolbar, start, native), native)
                with self.assertRaisesRegex(browser.BrowserFailure, '^native-changed$'):
                    p.present(toolbar, start, native)


class WireTests(unittest.TestCase):
    def test_only_exact_cardinal_or_absence(self):
        reader = object.__new__(p._Reader)
        reader.query = Mock(return_value=bytes(32))
        self.assertEqual(reader.property(OWNER, 5, 6), 0)
        data = bytearray(36)
        data[1] = 32
        struct.pack_into('=III', data, 8, 6, 0, 1)
        struct.pack_into('=I', data, 32, PID)
        reader.query.return_value = data
        self.assertEqual(reader.property(OWNER, 5, 6), PID)
        for offset, value in ((1, 8), (8, 33), (12, 4), (16, 2), (32, 0)):
            bad = bytearray(data)
            struct.pack_into('=I', bad, offset, value)
            reader.query.return_value = bad
            with self.assertRaisesRegex(browser.BrowserFailure, '^native-invalid$'):
                reader.property(OWNER, 5, 6)

    def test_tree_coordinates_and_resource_retirement(self):
        reader = object.__new__(p._Reader)
        reader.x = Mock()
        reader.x.xcb_connection_has_error.return_value = 0
        reader.x.xcb_get_file_descriptor.return_value = 8
        reader.focus = Mock(return_value=OWNER)
        reader.deadline = float('inf')
        reader.geometry = lambda key: {ROOT: (ROOT, 0, 0, 1920, 1350, 0),
                                       29: (ROOT, 297, 3, 964, 828, 1),
                                       OWNER: (ROOT, 2, 26, 960, 800, 0)}[key]
        reader.atom = lambda name: 90
        reader.property = lambda key, atom, kind: PID if key == OWNER and kind == 6 else 0
        def query(method, key):
            if method == 'get_window_attributes':
                value = bytearray(44)
                struct.pack_into('=H', value, 12, 1)
                value[26] = 2
                return value
            self.assertEqual(method, 'query_tree')
            parent, children = {ROOT: (0, [29]), 29: (ROOT, [OWNER]), OWNER: (29, [])}[key]
            value = bytearray(32+4*len(children))
            struct.pack_into('=IIH', value, 8, ROOT, parent, len(children))
            for i, child in enumerate(children):
                struct.pack_into('=I', value, 32+4*i, child)
            return value
        reader.query = query
        self.assertEqual(reader.read(OWNER, OWNER).nodes[OWNER].bounds, MAIN.bounds)
        reader.query = Mock(return_value=bytes(32))
        with self.assertRaisesRegex(browser.BrowserFailure, '^native-invalid$'):
            reader.read(OWNER, OWNER)
        self.assertEqual(reader.x.xcb_disconnect.call_count, 2)

    def test_no_query_after_budget_or_deadline(self):
        reader = object.__new__(p._Reader)
        for reader.left, reader.deadline in ((0, float('inf')), (1, 0)):
            with self.assertRaisesRegex(browser.BrowserFailure, '^native-limit$'):
                reader.query('get_input_focus')


if __name__ == '__main__':
    unittest.main()
