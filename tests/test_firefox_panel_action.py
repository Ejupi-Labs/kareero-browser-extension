"""Verify the native Firefox panel action without starting a browser."""
import importlib.util
import sys
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parent / 'browser-qualification'
sys.path.insert(0, str(SOURCE))
SPEC = importlib.util.spec_from_file_location('firefox_journey', SOURCE / 'firefox-journey.py')
journey = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(journey)
NAME = journey.identity.EXTENSION_NAME


class Node:
    def __init__(self, role, name='', **attrs):
        self.role, self.name, self.attrs = role, name, attrs
        self.children, self.parent = [], None

    def add(self, node):
        node.parent = self
        self.children.append(node)
        return node

    def get_role(self):
        return self.role

    def get_attributes(self):
        return self.attrs

    def get_name(self):
        return self.name

    def get_parent(self):
        return self.parent

    def get_child_count(self):
        if self.role == 'web':
            raise AssertionError('The chrome lookup descended into a document')
        return len(self.children)

    def get_child_at_index(self, index):
        return self.children[index]


def primary_button():
    return Node('button', NAME, id='listing-preview_kareero_org-BAP',
                **{'class': 'webextension-browser-action unified-extensions-item-action-button'})


class PanelActionTests(unittest.TestCase):
    def setUp(self):
        self.driver = journey.Driver.__new__(journey.Driver)
        self.driver.expires = time.monotonic() + 100
        roles = SimpleNamespace(PANEL='panel', MENU='menu', POPUP_MENU='popup',
                                PUSH_BUTTON='button', PUSH_BUTTON_MENU='menubutton',
                                MENU_ITEM='menuitem', TOGGLE_BUTTON='toggle', DOCUMENT_WEB='web')
        self.driver.ax = SimpleNamespace(Role=roles)
        self.root = Node('app')
        self.driver.owned_panel_root = lambda: self.root
        self.driver.matches_window = lambda node, window: window == 'window'
        self.driver.bound_window = lambda: 'window'
        self.driver.shown = lambda node: True
        self.panel = self.root.add(Node('panel', id='unified-extensions-panel'))
        self.button = self.panel.add(primary_button())

    def test_selected_button_belongs_to_the_actual_panel_and_not_the_page_or_gear(self):
        self.root.add(primary_button())
        self.root.add(Node('web')).add(Node('panel', id='unified-extensions-panel')).add(primary_button())
        self.panel.add(Node('button', 'Open extension settings'))
        self.assertEqual(self.driver.wait_for_panel_action('window'), (self.panel, self.button))

    def test_same_name_without_extension_action_marker_stops(self):
        self.button.attrs['class'] = 'unified-extensions-item-menu-button'
        with self.assertRaisesRegex(journey.Stop, 'TOOLBAR_SOURCE_MARKER_UNAVAILABLE'):
            self.driver.wait_for_panel_action('window')

    def test_ambiguous_panel_and_ambiguous_action_stop(self):
        self.panel.add(primary_button())
        with self.assertRaisesRegex(journey.Stop, 'POINTER_PRIMARY_AMBIGUOUS'):
            self.driver.wait_for_panel_action('window')
        self.root.add(Node('panel', id='unified-extensions-panel'))
        with self.assertRaisesRegex(journey.Stop, 'POINTER_PANEL_AMBIGUOUS'):
            self.driver.wait_for_panel_action('window')

    def test_malformed_browser_chrome_edge_is_rejected(self):
        self.button.parent = self.root
        with self.assertRaisesRegex(journey.Stop, 'POINTER_PANEL_TREE_UNAVAILABLE'):
            self.driver.wait_for_panel_action('window')

    def test_late_action_can_appear_in_original_panel_without_another_input(self):
        self.panel.children.clear()
        now = [0.0]
        def expose(_delay):
            now[0] = 4.1
            self.panel.add(self.button)
        with patch.object(journey.time, 'monotonic', side_effect=lambda: now[0]), \
                patch.object(journey.time, 'sleep', side_effect=expose) as sleep:
            self.assertEqual(self.driver.wait_for_panel_action('window'), (self.panel, self.button))
        sleep.assert_called_once()

    def test_disappeared_or_replaced_panel_ends_wait(self):
        self.panel.children.clear()
        for replacement in [None, Node('panel', id='unified-extensions-panel')]:
            self.root.children[:] = [self.panel]
            def replace(_delay):
                self.root.children.clear()
                if replacement:
                    self.root.add(replacement).add(primary_button())
            with self.subTest(replacement=replacement), patch.object(journey.time, 'sleep', side_effect=replace):
                with self.assertRaisesRegex(journey.Stop, 'POINTER_PANEL_CHANGED'):
                    self.driver.wait_for_panel_action('window')

    def test_missing_action_times_out_with_specific_observation(self):
        self.panel.children.clear()
        now = [0.0]
        def advance(_delay):
            now[0] += 2
        with patch.object(journey.time, 'sleep', side_effect=advance), \
                patch.object(journey.time, 'monotonic', side_effect=lambda: now[0]):
            with self.assertRaisesRegex(journey.Stop, 'POINTER_PRIMARY_NOT_FOUND'):
                self.driver.wait_for_panel_action('window')

    def test_native_dispatch_requires_same_panel_and_button_even_after_last_hit(self):
        for drift in ('initial-panel', 'initial-button', 'last-panel', 'last-button', 'last-native', 'none'):
            with self.subTest(drift=drift):
                d = self.driver
                d.pid, d.start, d.expected_uuid, d.xpi_signature = 99, 'start', 'uuid', 'xpi'
                d.scope = dict(display='display', profileDir='profile', binaryPath='firefox', xpiPath='xpi')
                d.bound_profile_uuid = lambda: 'uuid'
                d.assert_pointer_listing = Mock()
                hits = []
                def target(kind, bound):
                    at_last = len(hits) == 2
                    d._last_primary_panel = object() if drift == 'initial-panel' or (at_last and drift == 'last-panel') else self.panel
                    action = object() if drift == 'initial-button' or (at_last and drift == 'last-button') else self.button
                    return (action, 'window', (1, 2, 4, 4), (0, 0, 20, 20), (), (3, 4))
                d.pointer_target = target
                gate = Mock()
                gate.before_move.return_value = ((9, 42), (3, 4))
                def after(*args):
                    hits.append(1)
                    if len(hits) == 2 and drift == 'last-native':
                        raise journey.Stop('POINTER_HIT_UNAVAILABLE')
                gate.after_move.side_effect = after
                with patch.object(journey, 'checked_xpi', return_value='xpi'), \
                        patch.object(journey, 'NativePointer', return_value=nullcontext(gate)), \
                        patch.object(journey, 'native') as native:
                    with (nullcontext() if drift == 'none' else self.assertRaises(journey.Stop)):
                        d.pointer_click('PRIMARY', panel_action=(self.panel, self.button))
                    if drift == 'none':
                        native.assert_called_once_with(['click', '1'])
                    else:
                        native.assert_not_called()

    def test_returned_click_alone_cannot_claim_named_popup(self):
        d = self.driver
        d.expected_window, d.expected_uuid, d.xpi_signature, d.popup_uri = 'window', 'uuid', 'xpi', 'extension'
        d.bound_profile_uuid = lambda: 'uuid'
        d.scope = {'xpiPath': 'xpi'}
        d.documents = lambda _uri: []
        d.pointer_click = Mock()
        d.mark_pointer_progress = Mock()
        d.await_value = Mock(side_effect=journey.Stop('TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE'))
        with patch.object(journey, 'checked_xpi', return_value='xpi'), \
                self.assertRaisesRegex(journey.Stop, 'TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE'):
            d.pointer_open_popup()
        self.assertEqual([call.args for call in d.pointer_click.call_args_list], [('EXTENSIONS',), ('PRIMARY',)])
        self.assertEqual(d.pointer_click.call_args.kwargs['panel_action'], (self.panel, self.button))
        d.mark_pointer_progress.assert_not_called()


@unittest.skipUnless(sys.platform.startswith('linux'), 'host projections use Linux account APIs')
class ReceiptTests(unittest.TestCase):
    def test_specific_lookup_outcome_survives_both_receipt_layers_without_claiming_popup(self):
        import firefox_hosted
        import firefox_session

        gate = dict(phase='READY', box='CONTAINED', point='ELSEWHERE', mask='CLEAR',
                    topology='CLIENT_WITH_DEEPER_LEAF', xres='OWNED', reason='PREMOVE_PASSED')
        raw = dict(schema='firefox-popup-journey-v1', outcome='INCOMPLETE', stage='FIRST_TOOLBAR_OPEN',
                   inputVariant='POINTER', pointerProgress='EXTENSIONS_CLICK_RETURNED',
                   pointerGateDiagnostic=gate, packageChannel='ABOUT_DEBUGGING_TEMPORARY_XPI',
                   installProgress='ORIGINAL_PARENT_FOREGROUND_BOUND', temporaryItem='DIAGNOSTIC_REBOUND',
                   installEvidence=dict(view='ABOUT_SUPPORT', before='ABSENT', after='ACTIVE_MATCH',
                                        popupOrigin='PROFILE_MAPPING_ONLY'))
        for reason in firefox_session.PANEL_ACTION_FAILURES:
            with self.subTest(reason=reason):
                inner = firefox_session.project_driver(dict(raw, reason=reason))
                outer = firefox_hosted.project_session(dict(schema='firefox-browser-session-v1',
                                                            stage='JOURNEY', journey=inner))
                self.assertEqual((inner['reason'], outer['driverReason']), (reason, reason))
                self.assertEqual(outer['pointerProgress'], 'EXTENSIONS_CLICK_RETURNED')
                self.assertEqual(outer['installEvidence']['popupOrigin'], 'PROFILE_MAPPING_ONLY')
                self.assertNotIn('pointerInitialPreview', outer)
                self.assertNotIn('pointerPreview', outer)
        for changes in [dict(inputVariant='KEYBOARD'), dict(stage='POINTER_READ'),
                        dict(pointerProgress='PRIMARY_CLICK_RETURNED'),
                        dict(installEvidence=None), dict(pointerGateDiagnostic=None)]:
            invalid = dict(raw, reason='POINTER_PANEL_CHANGED')
            invalid.update(changes)
            self.assertEqual(firefox_session.project_driver(invalid)['reason'], 'DRIVER_RECEIPT_UNAVAILABLE')
            outer = firefox_hosted.project_session(dict(schema='firefox-browser-session-v1',
                                                        stage='JOURNEY', journey=invalid))
            self.assertNotIn('driverReason', outer)


if __name__ == '__main__':
    unittest.main()

