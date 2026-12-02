"""Passive inspection uses the ordinary install and one Extensions click."""
import copy
import json
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_firefox_panel_action import Node, journey
import firefox_hosted as hosted
import firefox_panel_inspection as inspection
import firefox_session as session


class Accessible(Node):
    def __init__(self, role, name='', states=('SHOWING','ENABLED','SENSITIVE'), **attrs):
        super().__init__(role, name, **attrs)
        self.states = states

    def get_state_set(self):
        return SimpleNamespace(contains=lambda state: state in self.states)


class PanelInspectionTests(unittest.TestCase):
    def setUp(self):
        self.open = False
        self.actions = []
        self.root = Accessible('APPLICATION')
        self.panel = self.root.add(Accessible('PANEL', id='unified-extensions-panel'))
        self.toolbar = self.root.add(Accessible('TOOL_BAR', id='nav-bar'))
        self.item = self.panel.add(Accessible('GROUP', id=inspection.WIDGET))
        self.primary = self.item.add(Accessible(
            'PUSH_BUTTON', inspection.NAME + '\nRun for this visit only',
            states=('SHOWING','ENABLED','SENSITIVE','FOCUSED'), id=inspection.BUTTON,
            **{'class':'unified-extensions-item-action-button webextension-browser-action'}))
        self.item.add(Accessible('LABEL',inspection.NAME))
        self.item.add(Accessible('PUSH_BUTTON',inspection.MENU))
        foreign = self.panel.add(Accessible('GROUP'))
        foreign.add(Accessible('LABEL','Can always read and change data on this site'))
        foreign.add(Accessible('LABEL','PRIVATE OTHER LABEL'))
        self.root.add(Accessible('DOCUMENT_WEB')).add(Accessible('PUSH_BUTTON',inspection.NAME,id=inspection.BUTTON))
        self.driver = journey.Driver.__new__(journey.Driver)
        d = self.driver
        d.ax = SimpleNamespace(Role=SimpleNamespace(**{key:key for key in (*inspection.ROLES,'TOOL_BAR','PANEL','DOCUMENT_WEB')}),
                               StateType=SimpleNamespace(**{key:key for key in ('SHOWING','SENSITIVE','ENABLED','FOCUSED')}))
        d.expected_window='42'; d.expected_uuid='fixture-uuid'; d.scope={'xpiPath':Path('approved.xpi')}
        d.xpi_signature='fixed'; d.expires=time.monotonic()+15
        d.goto=Mock(); d.listing_returned=lambda: True
        d.documents=lambda url: []; d.bound_window=lambda:'42'
        d.bound_profile_uuid=lambda:d.expected_uuid
        d.bind_pointer_listing=Mock(); d.assert_pointer_listing=Mock()
        d.matches_window=lambda node,window: window=='42'; d.owned_panel_root=lambda:self.root
        d.document_ancestor=lambda node:None
        d.shown=lambda node: 'SHOWING' in node.states and (node!=self.panel or self.open)
        d.recheck_source_anchored_card=Mock()
        def install():
            d.inventory_evidence(dict(inspection.INSTALL))
            return d.expected_uuid
        d.install=install
        def click(kind):
            self.assertEqual(kind,'EXTENSIONS')
            self.assertFalse(self.open)
            self.actions.append(kind); self.open=True
            d.pointer_gate_evidence({'phase':'READY','box':'CONTAINED','point':'ELSEWHERE','mask':'CLEAR',
                                     'topology':'CLIENT_WITH_DEEPER_LEAF','xres':'OWNED','reason':'PREMOVE_PASSED'})
            d.mark_pointer_progress('EXTENSIONS_CLICK_RETURNED')
        def key(kind, window):
            self.assertEqual((kind,window),('Escape','42'))
            self.actions.append(kind); self.open=False
        d.pointer_click=click; d.key=key

    def produce(self):
        facts = {}
        with patch.object(journey,'checked_xpi',return_value='fixed'):
            journey.run({},self.driver.ax,facts,driver_type=lambda *_:self.driver,variant='inspection')
        return facts

    def test_actual_entrypoint_only_accepts_the_panel_inspection_ref(self):
        env={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'Ejupi-Labs/kareero-browser-extension',
             'GITHUB_RUN_ATTEMPT':'1','GITHUB_EVENT_NAME':'push','GITHUB_REF':'refs/heads/verify/firefox-panel-inspection','GITHUB_SHA':'a'*40}
        self.assertTrue(hosted.inspection_trigger(['--inspect-panel'],env))
        self.assertFalse(hosted.inspection_trigger(['--run-owned'],env))
        without_attempt = dict(env)
        del without_attempt['GITHUB_RUN_ATTEMPT']
        self.assertFalse(hosted.inspection_trigger(['--inspect-panel'],without_attempt))
        for attempt in ('0','01','2','',1):
            self.assertFalse(hosted.inspection_trigger(['--inspect-panel'],dict(env,GITHUB_RUN_ATTEMPT=attempt)))
        for key,value in [('GITHUB_REF','refs/heads/verify/firefox-listing-preview'),('GITHUB_REF',env['GITHUB_REF']+'-other'),
                          ('GITHUB_REF','refs/tags/verify/firefox-panel-inspection'),('GITHUB_EVENT_NAME','pull_request'),
                          ('GITHUB_SHA','0'*39),('GITHUB_REPOSITORY','another/fork')]:
            self.assertFalse(hosted.inspection_trigger(['--inspect-panel'],dict(env,**{key:value})))
        self.assertEqual(session.driver_argv(Path('descriptor'),Path('scope'))[-2:],['--variant','inspection'])
        hosted.pinned_inputs()

    def test_real_install_matches_the_firefox_command_before_entering_chooser(self):
        driver = journey.Driver.__new__(journey.Driver)
        driver.ax = SimpleNamespace(Role=SimpleNamespace(LINK='link', PUSH_BUTTON='button'))
        driver.bound_window = lambda: '42'
        driver.goto = Mock()
        driver.support_inventory = lambda: 'ABSENT'
        driver.bound_profile_uuid = Mock(side_effect=journey.Stop('PROFILE_UUID_UNAVAILABLE'))
        doc = object()
        driver.debugging_checked = lambda phase: ('about:debugging',(doc,'42'))
        expected = 'Load Temporary Add-on\u2026'
        commands = []
        def check(names, roles, document, document_uri, debug_phase):
            self.assertEqual(document,doc)
            self.assertEqual(document_uri,'about:debugging')
            self.assertEqual(names,{'This Firefox'} if debug_phase=='INITIAL' else {expected})
            self.assertIn('button',roles)
        def focus(names,roles,**bound):
            check(names,roles,**bound)
            return next(iter(names)),'42'
        def activate(control,names,roles,**bound):
            check(names,roles,**bound)
            self.assertEqual(control,(next(iter(names)),'42'))
            commands.append(control[0])
        driver.focus,driver.activate=focus,activate
        driver.wait_owned_chooser=Mock(side_effect=journey.Stop('CHOOSER_BOUND_FOR_TEST'))
        with patch.object(journey,'native',return_value='Firefox'):
            with self.assertRaisesRegex(journey.Stop,'CHOOSER_BOUND_FOR_TEST'):
                driver.install()
        driver.wait_owned_chooser.assert_called_once_with('42','Firefox')
        self.assertEqual(commands,['This Firefox',expected])
        self.assertEqual(journey.TITLE, 'Kareero Fixture \u2014 Synthetic Research Associate')

    def test_scoped_name_role_site_focus_and_one_passive_open(self):
        result = self.produce()
        self.assertEqual(self.actions,['EXTENSIONS','Escape'])
        self.assertEqual(result['closeWindow'],'42')
        observed, window = session.inspection_result(0,result)
        self.assertEqual(window,'42')
        sample=observed['sample']; row=sample['panel']
        self.assertEqual(row['actionDetail'],{'role':'PUSH_BUTTON','name':'TITLE_AND_SITE_MESSAGE',
                         'id':True,'classes':True,'showing':True,'enabled':True,'sensitive':True,'focused':True})
        self.assertEqual(row['showingTitle'],'ONE'); self.assertEqual(row['showingManagement'],'ONE')
        self.assertEqual(row['site'],['RUN_THIS_VISIT'])
        self.assertEqual(sample['toolbar']['action'],'NONE')
        self.assertNotIn('PRIVATE',json.dumps(result))
        self.assertNotIn('Can always',json.dumps(result))

    def test_complete_absence_and_toolbar_placement_are_distinct(self):
        self.panel.children.remove(self.item); self.toolbar.add(self.item)
        result=self.produce()
        sample=result['journey']['sample']
        self.assertEqual(sample['panel']['action'],'NONE')
        self.assertEqual(sample['toolbar']['action'],'ONE')
        self.assertNotIn('actionDetail',sample['panel'])

    def test_multiple_candidates_have_no_single_detail(self):
        self.panel.add(Accessible('LABEL','unrelated',id=inspection.BUTTON))
        sample=self.produce()['journey']['sample']['panel']
        self.assertEqual(sample['action'],'MULTIPLE'); self.assertNotIn('actionDetail',sample)

    def test_partial_or_malformed_traversal_is_never_absence(self):
        click = self.driver.pointer_click
        def corrupt_after_open(kind):
            click(kind)
            self.primary.parent = self.toolbar
        self.driver.pointer_click = corrupt_after_open
        with self.assertRaisesRegex(journey.Stop,'POINTER_PANEL_TREE_UNAVAILABLE'):
            self.produce()
        self.assertEqual(self.actions,['EXTENSIONS'])

    def test_preexisting_panel_gets_zero_clicks(self):
        self.open=True
        with self.assertRaisesRegex(journey.Stop,'PANEL_INSPECTION_UNAVAILABLE'):
            self.produce()
        self.assertFalse(self.actions)

    def test_missing_install_identity_and_pointer_cannot_promote(self):
        result=self.produce()
        for key in ('installEvidence','pointerGateDiagnostic','pointerProgress','return','sample'):
            broken=copy.deepcopy(result)
            del broken['journey'][key]
            self.assertIsNone(session.inspection_result(0,broken)[1],key)
        for key,value in [('pointerProgress','PRIMARY_CLICK_RETURNED'),('inputVariant','POINTER'),('readEnter','OBSERVED')]:
            broken=copy.deepcopy(result); broken['journey'][key]=value
            self.assertIsNone(session.inspection_result(0,broken)[1],key)
        broken=copy.deepcopy(result); broken['journey']['sample']['panel']['privateText']='never allowed'
        self.assertIsNone(session.inspection_result(0,broken)[1])
        self.assertIsNone(session.inspection_result(1,result)[1])

    def test_outer_reader_requires_observation_sandbox_and_normal_close(self):
        obs,win=session.inspection_result(0,self.produce())
        receipt=dict(hosted.SESSION_BINDINGS,schema='firefox-browser-session-v1',outcome='INSPECTION_CLEANUP_PENDING',
                     stage='HANDOFF',journey=obs)
        correct=hosted.project_inspection_session(receipt)
        self.assertEqual(correct['journey'],obs)
        self.assertNotIn('closeWindow',correct)
        self.assertEqual(correct['outcome'],'PANEL_INSPECTED_PENDING_OUTER_CUSTODY')
        for key in (*hosted.SESSION_BINDINGS,'stage','journey'):
            broken=dict(receipt);del broken[key]
            self.assertNotIn('journey',hosted.project_inspection_session(broken),key)
        broken=copy.deepcopy(receipt);del broken['journey']['sample']['panel']['action']
        self.assertNotIn('journey',hosted.project_inspection_session(broken))
        self.assertNotIn('journey',hosted.project_inspection_session(dict(receipt,reason='UNAVAILABLE')))

    def test_outer_completion_depends_on_actual_scope_handback(self):
        raw = self.produce()
        observation, _ = session.inspection_result(0, raw)
        inner = dict(hosted.SESSION_BINDINGS, schema='firefox-browser-session-v1', outcome='INSPECTION_CLEANUP_PENDING',
                     stage='HANDOFF', journey=observation)
        facts = dict(stage='POSTFLIGHT', session=hosted.project_inspection_session(inner),
                     firefoxScope='PRE_AND_POST_MATCHED', package='APPROVED_XPI',codeCustody='EXACT_BEFORE_AFTER',
                     sessionDiagnostic={'markers':{k:'PRESENT' for k in ('daemonEntered','daemonExec','pythonEntered','receiptWritten')},'receipt':'VALID'},
                     firefoxPackage='EXACT_DEB_EXECUTABLE_BOUND',firefoxArchive='EXACT_DEB_REINSTALLED',wrapperStage='DBUS_START',
                     wrapperExit='EXIT_ZERO',privateForwarding='ALREADY_DISABLED',
                     familySettlement={'outcome':'SETTLED','cgroup':'EMPTY','uid':'UID_EMPTY'},cgroupCleanup='CLOSED',
                     browserCleanup='CGROUP_AND_UID_EMPTY',xpiCustody='EXACT_PACKAGE_BEFORE_AFTER',hostForwarding='UNCHANGED',
                     relayCleanup='JOINED',scopeCleanup='CLOSED',accountCleanup='REMOVED',workCleanup='CLOSED',fixtureCleanup='CLOSED')
        flags = [True]*5
        self.assertTrue(hosted.complete_custody(facts,*flags,inspect_panel=True))
        self.assertFalse(hosted.complete_custody(facts,*flags))
        for index in range(len(flags)):
            incomplete=flags.copy();incomplete[index]=False
            self.assertFalse(hosted.complete_custody(facts,*incomplete,inspect_panel=True),index)
        for key in ('familySettlement','scopeCleanup','xpiCustody','codeCustody','fixtureCleanup'):
            missing = dict(facts);missing.pop(key,None)
            self.assertFalse(hosted.complete_custody(missing,*flags,inspect_panel=True),key)
        missing=copy.deepcopy(facts);del missing['session']['journey']['pointerGateDiagnostic']
        self.assertFalse(hosted.complete_custody(missing,*flags,inspect_panel=True))

    def test_missing_subject_name_and_missing_navbar_are_classified_explicitly(self):
        self.primary.name=None
        self.toolbar.attrs.clear()
        observed=self.produce()['journey']['sample']
        self.assertEqual(observed['toolbar'],'NOT_FOUND')
        self.assertEqual(observed['panel']['actionDetail']['name'],'UNAVAILABLE')

    def test_legacy_or_forged_action_receipts_cannot_satisfy_inspection(self):
        raw=self.produce()
        for key,value in [('closeWindow','-42'),('closeWindow',str(2**32)),('schema','firefox-popup-journey-v1')]:
            self.assertIsNone(session.inspection_result(0,dict(raw,**{key:value}))[1])
        for edit in ({'showingTitle':'NONE'},{'showingManagement':'NONE','markedManagement':'ONE'},
                     {'action':'NONE'}, {'actionDetail':{'private':'other'}}, {'site':['raw unrelated data']}):
            broken=copy.deepcopy(raw);broken['journey']['sample']['panel'].update(edit)
            self.assertIsNone(session.inspection_result(0,broken)[1])

    def test_normal_close_bound_to_original_live_window_and_direct_exit(self):
        child=Mock(pid=313);child.poll.return_value=None;child.wait.return_value=0
        with patch.object(session.common,'direct',side_effect=[b'313',b'42',b'42',b'',b'_NET_CLIENT_LIST(WINDOW): window id # ']) as command:
            session.normal_close(child,'42',{})
        self.assertEqual(command.call_args_list[3].args[0],['/usr/bin/wmctrl','-ic','0x2a'])
        for values in ([b'312'],[b'313',b'999'],[b'313',b'42',b'999']):
            with patch.object(session.common,'direct',side_effect=values) as command:
                with self.assertRaisesRegex(session.common.Stop,'NORMAL_CLOSE_UNCONFIRMED'):
                    session.normal_close(child,'42',{})
                self.assertLess(command.call_count,4)
        for readback in [b'unknown',b'_NET_CLIENT_LIST(WINDOW): window id # 0x2a']:
            with patch.object(session.common,'direct',side_effect=[b'313',b'42',b'42',b'',readback]):
                with self.assertRaisesRegex(session.common.Stop,'NORMAL_CLOSE_UNCONFIRMED'):
                    session.normal_close(child,'42',{})
        child.wait.return_value=-15
        with patch.object(session.common,'direct',side_effect=[b'313',b'42',b'42',b'']):
            with self.assertRaisesRegex(session.common.Stop,'NORMAL_CLOSE_UNCONFIRMED'):
                session.normal_close(child,'42',{})
