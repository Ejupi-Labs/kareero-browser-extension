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
    return Node('button', NAME + ' Permission needed to read and change data', id='listing-preview_kareero_org-BAP',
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
        self.driver.assert_pointer_listing = Mock()
        self.driver.shown = lambda node: True
        self.panel = self.root.add(Node('panel', id='unified-extensions-panel'))
        self.button = self.panel.add(primary_button())

    def test_site_message_uses_the_entire_composite_name(self):
        self.button.name = NAME + '\nPermission needed to read and change data'
        self.assertIs(self.driver.find_primary_in_panel(self.panel),self.button)
        for label in (NAME, 'Open menu for ' + NAME, NAME + ' Run for this visit only',
                      NAME + ' Can always read and change data on this site',
                      NAME + ' Permission needed to read and change data elsewhere',
                      'Another ' + self.button.name):
            with self.subTest(label=label):
                self.button.name = label
                with self.assertRaisesRegex(journey.Stop,'POINTER_PRIMARY_NOT_FOUND'):
                    self.driver.find_primary_in_panel(self.panel)

    def test_same_id_requires_the_measured_button_role_and_source_classes(self):
        self.button.role='menuitem'
        with self.assertRaisesRegex(journey.Stop,'POINTER_PRIMARY_NOT_FOUND'):
            self.driver.find_primary_in_panel(self.panel)
        self.button.role='button'
        for classes in ('webextension-browser-action', 'unified-extensions-item-action-button',
                        'webextension-browser-action unified-extensions-item-action-button unified-extensions-item-menu-button'):
            with self.subTest(classes=classes):
                self.button.attrs['class']=classes
                with self.assertRaisesRegex(journey.Stop,'TOOLBAR_SOURCE_MARKER_UNAVAILABLE'):
                    self.driver.wait_for_panel_action('window')
        self.button.attrs['id']='other-BAP'
        self.button.attrs['class']='webextension-browser-action unified-extensions-item-action-button'
        with self.assertRaisesRegex(journey.Stop,'TOOLBAR_SOURCE_MARKER_UNAVAILABLE'):
            self.driver.wait_for_panel_action('window')

    def test_wrong_id_same_name_or_same_id_wrong_site_is_ambiguous(self):
        original=self.button.name
        for other in (Node('button', original, id='other-BAP'),
                      Node('button', 'Other site state', id=self.button.attrs['id'])):
            with self.subTest(other=other.name):
                self.panel.add(other)
                with self.assertRaisesRegex(journey.Stop,'POINTER_PRIMARY_AMBIGUOUS'):
                    self.driver.find_primary_in_panel(self.panel)
                self.panel.children.remove(other)

    def test_hover_message_is_limited_to_the_button_already_under_the_verified_pointer(self):
        button=self.driver.find_primary_in_panel(self.panel)
        button.name=NAME + ' Run for this visit only'
        with self.assertRaisesRegex(journey.Stop,'POINTER_PRIMARY_NOT_FOUND'):
            self.driver.find_primary_in_panel(self.panel, object())
        self.assertIs(self.driver.find_primary_in_panel(self.panel,button),button)
        button.name=NAME + ' Can read and change data for this visit'
        with self.assertRaisesRegex(journey.Stop,'POINTER_PRIMARY_NOT_FOUND'):
            self.driver.find_primary_in_panel(self.panel,button)

    def test_final_click_survives_only_the_owned_buttons_documented_hover_name(self):
        d=self.driver
        d.expected_window,d.expected_uuid,d.xpi_signature='window','uuid','xpi'
        d.scope={'xpiPath':'xpi','profileDir':'profile','display':':83','binaryPath':'firefox'}
        d.pid,d.start=123,'bound-start'
        d.bound_profile_uuid=lambda: 'uuid'
        d.assert_pointer_listing=Mock()
        def target(kind, bound, *, hovered_action=None):
            self.assertEqual(kind,'PRIMARY')
            action = d.find_primary_in_panel(self.panel,hovered_action)
            d.chrome_source(action,True)
            d._last_primary_panel=self.panel
            return action,'window',(1,2,4,4),(0,0,20,20),(self.panel,),(3,4)
        d.pointer_target=target
        for state in ('Run for this visit only','Permission needed to read and change data','Can always read and change data on this site'):
            with self.subTest(state=state):
                self.button.name=NAME+' Permission needed to read and change data'
                panel_action=d.wait_for_panel_action('window')
                gate=Mock()
                gate.before_move.return_value=((9,42),(3,4))
                gate.after_move.side_effect=lambda *args: setattr(self.button,'name',NAME+' '+state)
                allowed=state != 'Can always read and change data on this site'
                with patch.object(journey,'checked_xpi',return_value='xpi'), \
                     patch.object(journey,'NativePointer',return_value=nullcontext(gate)), patch.object(journey,'native') as native:
                    with (nullcontext() if allowed else self.assertRaises(journey.Stop)):
                        d.pointer_click('PRIMARY',panel_action=panel_action,deadline=d.expires)
                    if allowed:
                        native.assert_called_once_with(['click','1'])
                    else:
                        native.assert_not_called()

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

    def test_retry_after_the_deadline_cannot_reach_another_lookup(self):
        self.panel.children.clear()
        now = [0.0]
        def advance(_delay):
            now[0] += 2
        with patch.object(journey.time, 'sleep', side_effect=advance), \
                patch.object(journey.time, 'monotonic', side_effect=lambda: now[0]):
            with self.assertRaisesRegex(journey.Stop, 'POINTER_PANEL_ACTION_TIMEOUT'):
                self.driver.wait_for_panel_action('window')

    def test_lost_listing_during_panel_wait_stops_before_another_lookup_or_input(self):
        d = self.driver
        d.expected_window, d.expected_uuid, d.popup_uri = 'window', 'uuid', 'extension'
        d.scope, d.xpi_signature = {'xpiPath': 'xpi'}, 'xpi'
        d.documents = lambda _uri: []
        d.bound_profile_uuid = lambda: 'uuid'
        d.pointer_click = Mock()
        d.find_primary_panel = Mock(return_value=self.panel)
        d.find_primary_in_panel = Mock(side_effect=journey.Stop('POINTER_PRIMARY_NOT_FOUND'))
        d.assert_pointer_listing.side_effect = [None, journey.Stop('OWNED_LISTING_UNAVAILABLE')]
        with patch.object(journey, 'checked_xpi', return_value='xpi'), patch.object(journey.time, 'sleep'), \
                self.assertRaisesRegex(journey.Stop, 'OWNED_LISTING_UNAVAILABLE'):
            d.pointer_open_popup()
        d.find_primary_panel.assert_called_once_with('window')
        d.find_primary_in_panel.assert_called_once_with(self.panel)
        d.pointer_click.assert_called_once_with('EXTENSIONS')

    def test_native_dispatch_requires_same_panel_and_button_even_after_last_hit(self):
        for drift in ('initial-panel', 'initial-button', 'last-panel', 'last-button', 'last-native', 'none'):
            with self.subTest(drift=drift):
                d = self.driver
                d.pid, d.start, d.expected_uuid, d.xpi_signature = 99, 'start', 'uuid', 'xpi'
                d.scope = dict(display='display', profileDir='profile', binaryPath='firefox', xpiPath='xpi')
                d.bound_profile_uuid = lambda: 'uuid'
                d.assert_pointer_listing = Mock()
                hits = []
                def target(kind, bound, *, hovered_action=None):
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
                        d.pointer_click('PRIMARY', panel_action=(self.panel, self.button), deadline=d.expires)
                    if drift == 'none':
                        native.assert_called_once_with(['click', '1'])
                    else:
                        native.assert_not_called()

    def test_slow_panel_observation_never_reaches_primary_input(self):
        for slow_step in ('listing', 'panel', 'action', 'source', 'final-window', 'exception', 'after-retry'):
            with self.subTest(slow_step=slow_step):
                d = self.driver
                now = [0.0]
                d.expected_window, d.expected_uuid = 'window', 'uuid'
                d.scope, d.xpi_signature, d.popup_uri = {'xpiPath': 'xpi'}, 'xpi', 'extension'
                d.bound_profile_uuid = lambda: 'uuid'
                d.documents = lambda _uri: []
                d.pointer_click = Mock()
                d.await_value = Mock()
                d.assert_pointer_listing = lambda: now.__setitem__(0, 8.0) if slow_step == 'listing' else None
                def panel(_window):
                    if slow_step == 'panel':
                        now[0] = 8.0
                    return self.panel
                def action(_panel):
                    if slow_step in ('action', 'exception'):
                        now[0] = 8.0
                    if slow_step == 'exception' or (slow_step == 'after-retry' and now[0] == 0):
                        raise journey.Stop('POINTER_PRIMARY_NOT_FOUND')
                    return self.button
                def source(*_args):
                    if slow_step == 'source':
                        now[0] = 8.0
                def foreground():
                    if slow_step == 'final-window' and d.chrome_source.called:
                        now[0] = 8.0
                    return 'window'
                d.find_primary_panel = panel
                d.find_primary_in_panel = action
                d.chrome_source = Mock(side_effect=source)
                d.bound_window = foreground
                with patch.object(journey, 'checked_xpi', return_value='xpi'), \
                        patch.object(journey.time, 'monotonic', side_effect=lambda: now[0]), \
                        patch.object(journey.time, 'sleep', side_effect=lambda _: now.__setitem__(0, 8.05)):
                    reason = 'POINTER_PRIMARY_NOT_FOUND' if slow_step == 'exception' else 'POINTER_PANEL_ACTION_TIMEOUT'
                    with self.assertRaisesRegex(journey.Stop, reason):
                        d.pointer_open_popup()
                d.pointer_click.assert_called_once_with('EXTENSIONS')
                d.await_value.assert_not_called()

    def test_native_coordinate_and_receiver_remain_bound_after_the_final_accessible_rejoin(self):
        for change in ('coordinate', 'receiver', 'expired', 'expired-on-last-native', 'expired-before-move',
                       'foreground-on-last-native', 'receiver-on-final-foreground', 'coordinate-on-final-foreground', 'stable'):
            with self.subTest(change=change):
                d = self.driver
                d.expected_window, d.expected_uuid, d.popup_uri = '42', 'uuid', 'extension'
                d.pid, d.start, d.xpi_signature = 99, 'start', 'xpi'
                d.scope = dict(display='display', profileDir='profile', binaryPath='firefox', xpiPath='xpi')
                d.documents = lambda _uri: []
                d.bound_profile_uuid = lambda: 'uuid'
                d.assert_pointer_listing = Mock()
                d.find_primary_panel = lambda _: self.panel
                d.find_primary_in_panel = lambda _: self.button
                d.await_value = Mock(return_value='exact popup')
                d.popup = lambda: 'exact popup'
                path = (9, 42, 63)
                point, clock, current_path, moves = [(3, 4)], [0.0], [path], []
                foreground = ['42']
                gate = journey.NativePointer.__new__(journey.NativePointer)
                gate.window, gate.diagnostic = 42, None
                gate.pointer = lambda: (*point[0], current_path[0][0])
                gate.raw_path = lambda x, y: current_path[0]
                gate.verify_owners = Mock()
                real_after_move = gate.after_move
                def after_move(*args):
                    real_after_move(*args)
                    if second_native_check.call_count == 3:
                        if change == 'expired-on-last-native':
                            clock[0] = 8.0
                        elif change == 'foreground-on-last-native':
                            foreground[0] = '84'
                second_native_check = Mock(side_effect=after_move)
                gate.after_move = second_native_check
                def bound_window():
                    if second_native_check.call_count == 3:
                        if change == 'receiver-on-final-foreground':
                            current_path[0] = (9, 42, 64)
                        elif change == 'coordinate-on-final-foreground':
                            point[0] = (2, 4)
                    return foreground[0]
                d.bound_window = bound_window
                snapshot = (self.button, '42', (1, 2, 4, 4), (0, 0, 20, 20), (self.button,), (3, 4))

                def target(kind, bound, *, hovered_action=None):
                    d._last_primary_panel = self.panel
                    if change == 'expired-before-move':
                        clock[0] = 8.0
                    if second_native_check.call_count == 2:
                        if change == 'coordinate':
                            point[0] = (2, 4)
                        elif change == 'receiver':
                            current_path[0] = (9, 42, 64)
                        elif change == 'expired':
                            clock[0] = 8.0
                    return snapshot

                d.pointer_target = target
                real_click = journey.Driver.pointer_click.__get__(d)
                def click(kind, **kwargs):
                    if kind == 'EXTENSIONS':
                        moves.append(kind)
                    else:
                        real_click(kind, **kwargs)
                d.pointer_click = click
                with patch.object(journey, 'checked_xpi', return_value='xpi'), \
                        patch.object(journey.time, 'monotonic', side_effect=lambda: clock[0]), \
                        patch.object(journey, 'NativePointer', return_value=nullcontext(gate)), \
                        patch.object(journey, 'native') as native:
                    with (nullcontext() if change == 'stable' else self.assertRaises(journey.Stop)):
                        d.pointer_open_popup()
                    self.assertEqual(moves, ['EXTENSIONS'])
                    if change == 'stable':
                        native.assert_called_once_with(['click', '1'])
                    else:
                        native.assert_not_called()
                        d.await_value.assert_not_called()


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


class TransientPanelTests(unittest.TestCase):
    def setUp(self):
        self.pointer = journey.NativePointer.__new__(journey.NativePointer)
        self.pointer.window = 42
        self.pointer.raw_path = Mock(return_value=(75, 76))
        self.pointer.root_transients = Mock(return_value={75, 81})
        self.pointer.popup_bounds = lambda: (120, 110, 150, 100)
        self.pointer.verify_owners = Mock()

    def test_only_exact_visible_owned_panel_geometry_can_join_the_named_control(self):
        for drift in ('none', 'missing-parent', 'gear-overlay', 'tooltip', 'wrong-bounds', 'foreign-owner'):
            with self.subTest(drift=drift):
                self.pointer.root_transients.return_value = {81} if drift == 'missing-parent' else {75, 81}
                def geometry(window, *, allow_unmapped=False):
                    if window == '81' and allow_unmapped and drift != 'gear-overlay':
                        return None
                    return (121, 110, 150, 100) if drift == 'wrong-bounds' else (120, 110, 150, 100)
                self.pointer.verify_owners.reset_mock()
                self.pointer.verify_owners.side_effect = journey.Stop('POINTER_XRES_FOREIGN') if drift == 'foreign-owner' else None
                atom = '_NET_WM_WINDOW_TYPE_TOOLTIP' if drift == 'tooltip' else '_NET_WM_WINDOW_TYPE_UTILITY'
                with patch.object(journey, 'chooser_atom_property', return_value=frozenset({atom})), \
                        patch.object(journey, 'address_client_geometry', side_effect=geometry):
                    if drift == 'none':
                        self.assertEqual(self.pointer.path(140, 130), (75, 76))
                        self.pointer.verify_owners.assert_called_once_with((75, 76), transient=True)
                    else:
                        with self.assertRaises(journey.Stop):
                            self.pointer.path(140, 130)

    def test_main_client_still_requires_the_accessible_hit_from_its_own_frame(self):
        self.pointer.raw_path.return_value = (2, 42, 93)
        self.pointer.frame_hit = Mock(side_effect=journey.Stop('POINTER_AX_UNAVAILABLE'))
        with self.assertRaisesRegex(journey.Stop, 'POINTER_AX_UNAVAILABLE'):
            self.pointer.path(140, 130)
        self.pointer.frame_hit.assert_called_once()
        self.pointer.root_transients.assert_not_called()

    def test_toolbar_click_has_no_transient_authority(self):
        self.pointer.popup_bounds = None
        with self.assertRaisesRegex(journey.Stop, 'POINTER_HIT_UNAVAILABLE'):
            self.pointer.path(140, 130)
        self.pointer.verify_owners.assert_not_called()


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

