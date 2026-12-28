"""Inert controls for the read-only evidence and the held synthetic greeting."""
import base64
import copy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

import browser
import frames
import held_reader
import keyboard
import paint
import presentation
import recovery

OPEN, STOP = frames.OPEN, frames.STOP


def display(label, revision='changed'):
    rows, busy = frames.expected(revision,label)
    boxes = []
    top = 14
    for tag,key,text in rows:
        height = 44 if tag == 'button' else 24 if text else 0
        box = [18,top,334,top+height]
        lines = [[20*64,(top+3)*64,260*64,(top+19)*64]] if text else []
        boxes.append([[n*64 for n in box],lines])
        top += height+14
    bottom = top+4
    return {'size':[352,bottom], 'boxes':boxes,'contrast':[520]*8,'ring':True,
            'viewport':{'height':bottom,'scrollHeight':bottom,'bottom':bottom,'controlBottom':bottom-18,
                        'padding':'18px','empty':True,'clear':True},
            'focus':frames.FOCUS[label],'controls':frames.controls(busy)}


def report(revision='changed'):
    keys = [['Tab','',OPEN],['Enter',OPEN,OPEN],['Escape',OPEN,'']]
    if revision == 'original':
        keys.extend([['Tab','',OPEN],['Tab',OPEN,STOP]])
    else:
        keys.append(['Tab','',STOP])
    keys.extend([['Enter',STOP,STOP],['Reverse',STOP,OPEN]])
    records = {}
    for name,count in zip(frames.FOCUS,(1,2,len(keys)-2,len(keys))):
        records[name] = {'keys':count,'display':display(name,revision),'hash':'a'*64,'us':count*100+10}
    return {'native':{'entries':1,'messages':1,'grants':0,'hello':204,
                      'live':(len(keys)-2)*100+30,'eof':(len(keys)-1)*100+7},
            'stages':list(recovery.STAGES), 'revision':revision, 'appearance':'light',
            'frames':records, 'keys':[[*key,i*100-20,i*100] for i,key in enumerate(keys,1)],
            'complete':True,'failure':None,'confirmedUs':(len(keys)-1)*100+15}


class EvidenceTests(unittest.TestCase):
    def test_exact_recovery_including_the_disabled_start_and_busy_tab_order(self):
        for revision in ('original','changed'):
            proof = report(revision)
            recovery.validate(proof,'light',revision)
            other = 'changed' if revision == 'original' else 'original'
            proof['frames']['reopened']['display'] = display('reopened',other)
            with self.assertRaises(browser.BrowserFailure):
                recovery.validate(proof,'light',revision)

    def test_lost_or_substituted_and_incomplete_evidence(self):
        for mutate in (
                lambda r:r['stages'].pop(),
                lambda r:r['native'].update(eof=460),
                lambda r:r['native'].update(entries=2),
                lambda r:r['native'].update(grants=1),
                lambda r:r.update(confirmedUs=40_001_000),
                lambda r:r.update(failure='untrusted'),
                lambda r:r['keys'][4].__setitem__(1,OPEN),
                lambda r:r['keys'][5].__setitem__(0,'Tab'),
                lambda r:r['frames']['checking'].update(keys=1),
                lambda r:r['frames']['ended']['display'].update(ring=False),
                lambda r:r['frames']['reopened']['display'].update(focus=OPEN),
                lambda r:r['frames']['initial']['display']['controls'][0].__setitem__(2,True),
                lambda r:r['frames']['initial']['display']['boxes'][2][0].__setitem__(2,400*64),
                lambda r:r['frames']['initial']['display']['contrast'].__setitem__(0,449)):
            proof = report()
            mutate(proof)
            with self.assertRaises(browser.BrowserFailure):
                recovery.validate(proof,'light','changed')

    def test_only_a_closed_failure_with_a_verified_prefix(self):
        proof = report()
        proof.update(native=None, stages=proof['stages'][:3], complete=False, failure='popup-dismissal',
                     keys=proof['keys'][:2],confirmedUs=None)
        del proof['frames']['reopened'],proof['frames']['ended']
        recovery.validate(proof,'light','changed')
        proof['failure']='private'
        with self.assertRaises(browser.BrowserFailure):
            recovery.validate(proof,'light','changed')

    def test_no_other_surface_can_cover_or_duplicate_the_foreground(self):
        popup = Image.new('RGB',(352,320),'white')
        draw = ImageDraw.Draw(popup)
        for i in range(32):
            draw.line((i+15,20,i+15,75),fill=(i,30,50))
        screen = Image.new('RGB',(900,600),'black')
        screen.paste(popup,(45,70))
        frames.foreground(popup,screen)
        # Keep the repetitive header as a regression and add distinct action rows.
        draw.text((64,28),'Kareero Companion',fill='black')
        for y,label in ((90,'Open approved page'),(166,'End session'),(230,'Attach this tab')):
            draw.rectangle((18,y,334,y+44),outline='black')
            draw.text((76,y+12),label,fill='black')
        screen.paste(popup,(45,70))
        frames.foreground(popup,screen)
        covered = screen.copy()
        point = (200, 350)
        original = screen.getpixel(point)
        covered.putpixel(point, tuple(255 - channel for channel in original))
        self.assertNotEqual(covered.getpixel(point), original)
        with self.assertRaisesRegex(browser.BrowserFailure, '^screen-interior$'):
            frames.foreground(popup,covered)
        screen.paste(popup,(450,70))
        with self.assertRaisesRegex(browser.BrowserFailure, '^screen-duplicate$'):
            frames.foreground(popup,screen)

    def test_only_a_complete_unique_match_clear_of_center_at_either_scale(self):
        for width, height in ((352, 320), (528, 480)):
            popup = Image.new('RGB', (width, height), 'white')
            draw = ImageDraw.Draw(popup)
            for x in range(32):
                draw.line((x+15,20,x+15,75), fill=(x,30,50))
            screen = Image.new('RGB', (width+64, height+64), 'black')
            screen.paste(popup, (20, 30))
            self.assertEqual(frames.foreground(popup, screen), (20, 30, width+20, height+30))
            frames.clear_center((961, 400, 961+width, 400+height))
            frames.clear_center((960-width, 400, 960, 400+height))
            for left, top in ((960, 675), (960-width+1, 675-height+1), (840, 420)):
                with self.assertRaisesRegex(browser.BrowserFailure, '^screen-pointer$'):
                    frames.clear_center((left, top, left+width, top+height))

    def test_moved_pointer_stops_before_a_physical_edge(self):
        display = object.__new__(keyboard.Display)
        display.x, display.test, display.display = Mock(), Mock(), 123
        display.x.XKeysymToKeycode.return_value = 36
        def pointer(_display, _root, _parent, _child, x, y, *_unused):
            x._obj.value = 961
            y._obj.value = 675
            return 1
        display.x.XQueryPointer.side_effect = pointer
        with self.assertRaisesRegex(browser.BrowserFailure, '^screen-pointer$'):
            display.press('Enter', float('inf'))
        display.test.XTestFakeKeyEvent.assert_not_called()

    def test_preflight_has_no_capture_fallback(self):
        with patch.object(frames.Image.core, 'HAVE_XCB', False, create=True):
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-xcb$'):
                frames.preflight()
        for size, reason in ((None, 'screen-capture'), ((1920, 1300), 'screen-dimensions'),
                             ((1920, 1350), None)):
            screen = Mock(size=size, mode='RGB')
            screen.__enter__ = Mock(return_value=screen)
            screen.__exit__ = Mock(return_value=False)
            grab = Mock(return_value=screen, side_effect=OSError if size is None else None)
            with patch.object(frames, 'screen_reader', return_value=grab):
                if reason:
                    with self.assertRaisesRegex(browser.BrowserFailure, '^'+reason+'$'):
                        frames.preflight()
                else:
                    frames.preflight()
                    screen.load.assert_called_once_with()
                grab.assert_called_once_with(xdisplay=':87')

    def test_exhausted_search_never_authorizes_input(self):
        popup = Image.new('RGB', (180, 80), 'white')
        draw = ImageDraw.Draw(popup)
        for x in range(32):
            draw.line((x+15,0,x+15,79), fill=(x,30,50))
        screen = Image.new('RGB', (180, 200), 'white')
        for top in (0, 80, 160):
            screen.paste(popup, (0, top))
        # Both sample rows match repeatedly but the middle differs.
        draw.line((0, 40, 179, 40), fill='white')
        with self.assertRaisesRegex(browser.BrowserFailure, '^screen-search-limit$'):
            frames.foreground(popup, screen)

    def test_distinguish_the_furthest_exact_foreground_match_without_any_fallback(self):
        self.assertEqual(browser.RASTER, ('--force-color-profile=srgb', '--disable-lcd-text'))
        for width, height in ((352,320),(528,480)):
            image = Image.new('RGB',(width,height),'white')
            screen = Image.new('RGB',(900,600),'black')
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-no-candidate$'):
                frames.foreground(image,screen)
            for x in range(32):
                image.putpixel((15+x,45),(x,30,50))
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-no-row$'):
                frames.foreground(image,screen)
            sample = image.crop((0,45,width,46))
            screen.paste(sample,(20,0))
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-no-placement$'):
                frames.foreground(image,screen)
            screen.paste(sample,(20,75))
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-no-probes$'):
                frames.foreground(image,screen)
            screen.paste(image,(20,30))
            screen.putpixel((50,140),(255,255,254))
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-interior$'):
                frames.foreground(image,screen)

    def test_report_refuses_another_identity_or_covered_control(self):
        data = display('reopened')
        rows,_ = frames.expected('changed','reopened')
        raw = {'ready':True,'focused':True,'fits':[True]*6,'hover':False,
               'scale':1,'dark':False,'active':STOP,'epoch':10,'size':data['size'],'viewport':data['viewport'],
               'controls':data['controls'],'ring':[True]*4+['rgb(21, 78, 117)'],
               'measured':[[*row,*box,True,'rgb(0, 0, 0)','rgb(255, 255, 255)',True,True]
                           for row,box in zip(rows,data['boxes'])]}
        frames.inspect(raw,'changed','light','reopened',STOP)
        frames.inspect({**raw,'scale':1.5,'dark':True,'ring':[True]*4+['rgb(137, 200, 242)']},
                       'changed','dark','reopened',STOP)
        for name, reasons in (('fits', browser.ROOT_FIT), ('ring', browser.FOCUS_RING)):
            for index, reason in enumerate(reasons):
                changed = copy.deepcopy(raw)
                changed[name][index] = False
                with self.assertRaisesRegex(browser.BrowserFailure, '^'+reason+'$'):
                    frames.inspect(changed,'changed','light','reopened',STOP)
        for index, reason in enumerate(browser.CONTROL_FIELDS):
            changed = copy.deepcopy(raw)
            changed['controls'][0][index] = [STOP,0,True,'false'][index]
            with self.assertRaisesRegex(browser.BrowserFailure, '^'+reason+'$'):
                frames.inspect(changed,'changed','light','reopened',STOP)
        for change, reason in (({'ready':False}, 'popup-content'), ({'scale':1.5}, 'popup-scale'),
                               ({'dark':True}, 'popup-theme'), ({'active':OPEN}, 'popup-focus'),
                               ({'ring':''}, 'popup-focus'), ({'focused':False}, 'popup-focus'),
                               ({'ring':[True]*4+['']}, 'popup-ring-color'),
                               ({'hover':True}, 'popup-hover'), ({'fits':False}, 'popup-geometry')):
            with self.assertRaisesRegex(browser.BrowserFailure, '^'+reason+'$'), browser.boundary('popup-content'):
                frames.inspect({**raw,**change},'changed','light','reopened',STOP)
        for field,value,reason in ((2,'different','popup-content'),(5,False,'popup-hit'),
                                   (8,False,'popup-box-hit'),(9,False,'popup-line-hit')):
            changed = copy.deepcopy(raw)
            changed['measured'][4][field] = value
            with self.assertRaisesRegex(browser.BrowserFailure, '^'+reason+'$'), browser.boundary('popup-content'):
                frames.inspect(changed,'changed','light','reopened',STOP)

    def test_distinct_geometry_failures_in_shared_receipt_checks(self):
        for reason, mutate in (
                ('viewport-width', lambda d:d.update(size=[351,440])),
                ('viewport-height', lambda d:d.update(size=[352,601])),
                ('box-bounds', lambda d:d['boxes'][0][0].__setitem__(0,0)),
                ('box-size', lambda d:d['boxes'][2][0].__setitem__(3,d['boxes'][2][0][3]-1)),
                ('box-order', lambda d:d['boxes'][1][0].__setitem__(1,10*64)),
                ('box-overlap', lambda d:d['boxes'][1][0].__setitem__(1,32*64)),
                ('empty-status', lambda d:d['boxes'][3][0].__setitem__(3,d['boxes'][3][0][3]+1)),
                ('line-count', lambda d:d['boxes'][0][1].clear()),
                ('line-bounds', lambda d:d['boxes'][0][1][0].__setitem__(0,0)),
                ('line-order', lambda d:d['boxes'][0][1].append(d['boxes'][0][1][0]))):
            proof = report()
            mutate(proof['frames']['initial']['display'])
            with self.assertRaisesRegex(browser.BrowserFailure, '^popup-'+reason+'$'):
                recovery.validate(proof,'light','changed')

    def test_only_empty_padding_can_cross_a_css_boundary_on_the_same_device_pixel(self):
        data = display('initial')
        # A 379.5 CSS pixel surface in a 569 physical pixel viewport.
        data['size'][1] = 379
        data['viewport'].update(height=569/1.5,scrollHeight=380,bottom=379.5,controlBottom=361.5)
        data['boxes'][-1][0][3] = int(361.5*64)
        self.assertEqual(frames.viewport_edge(data,1.5),569)
        frames.layout(data,'changed','dark','initial',OPEN)
        rows,_ = frames.expected('changed','initial')
        raw = {'ready':True,'focused':True,'fits':[True]*6,'hover':False,
               'scale':1.5,'dark':True,'active':OPEN,'epoch':10,'size':data['size'],
               'viewport':data['viewport'],'controls':data['controls'],'ring':[True]*4+['rgb(137, 200, 242)'],
               'measured':[[*row,*box,True,'rgb(0, 0, 0)','rgb(255, 255, 255)',True,True]
                           for row,box in zip(rows,data['boxes'])]}
        live = frames.inspect(raw,'changed','dark','initial',OPEN)
        self.assertEqual(live['viewport'],data['viewport'])
        with self.assertRaisesRegex(browser.BrowserFailure, '^popup-scroll-height$'):
            frames.layout(data,'changed','light','initial',OPEN)
        for change,reason in (
                ({'scrollHeight':381},'scroll-height'),({'clear':False},'overflow'),
                ({'height':379},'viewport-rounding'),({'height':379.5},'viewport-rounding'),
                ({'bottom':379.5-1/64},'viewport-rounding'),
                ({'bottom':379.671875},'overflow'),({'bottom':380},'overflow'),
                ({'padding':'17px'},'padding'),({'empty':False},'padding')):
            bad = copy.deepcopy(raw)
            bad['viewport'].update(change)
            if 'bottom' in change:
                bad['viewport']['controlBottom'] = change['bottom']-18
                bad['measured'][-1][3][3] = int((change['bottom']-18)*64)
            saved = copy.deepcopy(live)
            saved.update(viewport=bad['viewport'],boxes=[row[3:5] for row in bad['measured']])
            with self.subTest(change=change):
                with self.assertRaisesRegex(browser.BrowserFailure, '^popup-'+reason+'$'):
                    frames.inspect(bad,'changed','dark','initial',OPEN)
                with self.assertRaisesRegex(browser.BrowserFailure, '^popup-'+reason+'$'):
                    frames.layout(saved,'changed','dark','initial',OPEN)
        with self.assertRaisesRegex(browser.BrowserFailure, '^popup-overflow$'):
            frames.verify_pixels(bytes(16)+struct.pack('>II',528,568),live,'dark')

    def test_exact_viewport_edge_even_when_both_css_heights_match(self):
        for root, bottom, pixels in ((379,378.75,569),(379,378.5,568),(380,379.5,569)):
            data = display('initial')
            data['size'][1] = 379
            data['viewport'].update(height=pixels/1.5,scrollHeight=root,bottom=bottom,controlBottom=bottom-18)
            data['boxes'][-1][0][3] = int((bottom-18)*64)
            frames.layout(data,'changed','dark','initial',OPEN)
            self.assertEqual(frames.viewport_edge(data,1.5),pixels)
            for other in (pixels-1,pixels+1):
                with self.subTest(root=root,pixels=pixels,other=other), \
                        self.assertRaisesRegex(browser.BrowserFailure, '^popup-(capture-height|overflow)$'):
                    frames.verify_pixels(bytes(16)+struct.pack('>II',528,other),data,'dark')

    def test_view_capture_has_no_alternative_or_second_attempt(self):
        visit = object.__new__(recovery.Visit)
        visit.keys,visit.owner,visit.display = [],OPEN,Mock()
        visit.t, visit.client, visit.appearance = Mock(popup_session='action'), Mock(), 'light'
        visit.guard, visit.state = Mock(), Mock(return_value=display('initial'))
        visit.client.request.side_effect = ValueError()
        with self.assertRaisesRegex(browser.BrowserFailure, '^popup-view-capture$'):
            visit.press('Enter',OPEN)
        visit.client.request.assert_called_once_with('Page.captureScreenshot',
            {'format':'png','fromSurface':False,'captureBeyondViewport':False},session='action')
        visit.display.press.assert_not_called()

    def test_substituted_native_owner_stops_before_view_capture_or_input(self):
        visit = object.__new__(recovery.Visit)
        visit.keys,visit.owner,visit.display = [],OPEN,Mock()
        visit.t, visit.client = Mock(frame_id='same'), Mock()
        visit.t.frame.return_value = 'same'
        visit.guard, visit.inventory, visit.window = Mock(), Mock(), ('focused','client')
        with patch.object(browser,'focused_window',return_value=('other','client')), \
                self.assertRaisesRegex(browser.BrowserFailure, '^popup-binding$'):
            visit.press('Enter',OPEN)
        visit.client.request.assert_not_called()
        visit.display.press.assert_not_called()

    def test_exact_painted_lines_and_both_ring_edges_use_physical_pixels(self):
        data = display('initial')
        for appearance, scale in frames.SCALE.items():
            width, height = (round(n*scale) for n in data['size'])
            for size, reason in (((width+1,height),'width'),((width,height+1),'height')):
                with self.assertRaisesRegex(browser.BrowserFailure, '^popup-capture-'+reason+'$'):
                    frames.capture_size(size,data['size'],scale)
            image = Image.new('RGB',(width,height),'white')

            def verify():
                buffer = BytesIO()
                image.save(buffer,format='PNG')
                return frames.verify_pixels(buffer.getvalue(),data,appearance)

            image.putpixel((10,10),(0,0,0))
            with self.assertRaisesRegex(browser.BrowserFailure, '^popup-text-paint$'):
                verify()
            for _, lines in data['boxes']:
                for x,y,_,_ in lines:
                    image.putpixel((round(x*scale/64)+1,round(y*scale/64)+1),(0,0,0))
            left, top, right, bottom = [n*scale/64 for n in data['boxes'][2][0]]
            for edge,y in (('top',top-3.5*scale),('bottom',bottom+3.5*scale)):
                with self.assertRaisesRegex(browser.BrowserFailure, '^popup-ring-'+edge+'$'):
                    verify()
                color = (137,200,242) if appearance == 'dark' else (21,78,117)
                image.putpixel((round((left+right)/2),round(y)),color)
            self.assertTrue(verify())

    def test_previous_owner_cannot_be_substituted_or_reactivated(self):
        self.assertEqual(len(keyboard.expected('Reverse',STOP,OPEN)),5)
        for key,before,after in (('Reverse',OPEN,STOP),('Tab',STOP,OPEN),('Enter',OPEN,STOP)):
            with self.assertRaises(browser.BrowserFailure):
                keyboard.expected(key,before,after)
        t = Mock()
        history = keyboard.expected('Reverse',STOP,OPEN)
        for crossed in (history[:-1], [*history,['click','','',OPEN,False]], [['invalid']], history[::-1]):
            t.client.request.return_value = {'result':{'value':crossed}}
            with self.assertRaises(browser.BrowserFailure):
                keyboard.confirm(t,'handle',history)

    def test_grants_and_changed_tabs_stop_the_worker_probe(self):
        for value in ([True,[[4,7]],[]],[False,[[4,7]],['https://example.invalid/*']],
                      [False,[[4,8]],[]],[False,[[4,7],[5,7]],[]],False):
            t = browser.Toolbar(Mock(),None,'full','changed',{},1)
            t.tab = (4,7)
            from contextlib import nullcontext
            with patch.object(t,'worker',return_value=nullcontext('session')), patch.object(browser,'evaluate',return_value=value):
                with self.assertRaises(browser.BrowserFailure):
                    t.guard_no_grant()

    def test_disabled_or_missing_owner_stops_before_input(self):
        visit = object.__new__(recovery.Visit)
        visit.keys,visit.owner,visit.display = [],OPEN,Mock()
        visit.foreground = Mock(side_effect=browser.BrowserFailure('popup-screen'))
        with self.assertRaises(browser.BrowserFailure):
            visit.press('Enter',OPEN)
        visit.display.press.assert_not_called()


class InitialObservationTests(unittest.TestCase):
    def observe(self, revision, appearance, owner, reason, *, screen_failure=None, held=False):
        toolbar = Mock(revision=revision, popup_id='popup', frame_id='frame', popup_session='action')
        toolbar.live_targets.return_value = {'worker':1,'blank':2}
        visit = recovery.Visit(toolbar,appearance,Mock())
        visit.step = visit.inventory = visit.guard = Mock()
        visit.await_state = Mock(side_effect=lambda label: setattr(visit,'label',label))
        visit.capture, visit.press = Mock(), Mock()
        toolbar.frame.return_value = 'frame'
        data = display('initial',revision)
        data.update(focus=owner,ring=bool(owner))
        raw = {'epoch':1,'active':owner}
        scale = frames.SCALE[appearance]
        dimensions = tuple(round(n*scale) for n in data['size'])
        header = bytes(16)+struct.pack('>II',*dimensions)
        toolbar.client.request.return_value = {'data':base64.b64encode(header).decode()}
        keys = Mock()
        if held:
            keys.verify.side_effect = [None,browser.BrowserFailure('screen-pointer')]
        with patch.object(keyboard,'Display',return_value=keys), \
                patch.object(keyboard,'attach',return_value='listener'), \
                patch.object(keyboard,'confirm') as confirm, patch.object(recovery,'witness'), \
                patch.object(browser,'focused_window',return_value='window'), \
                patch.object(browser,'evaluate',return_value=raw), \
                patch.object(browser,'checked_screenshot',return_value=header), \
                patch.object(frames,'inspect',return_value=data) as inspected, \
                patch.object(frames,'verify_pixels',return_value=b'png') as pixels, \
                patch.object(frames,'observe_screen',side_effect=screen_failure) as screen, \
                self.assertRaisesRegex(browser.BrowserFailure,'^'+reason+'$'):
            visit.probe()
        keys.close.assert_called_once_with()
        toolbar.open.assert_called_once_with()
        keys.press.assert_not_called()
        visit.press.assert_not_called()
        visit.capture.assert_not_called()
        self.assertEqual((visit.records,visit.keys,visit.native,visit.observed),({},[],set(),{}))
        if owner == STOP:
            toolbar.client.request.assert_not_called()
            return
        toolbar.client.request.assert_called_once_with('Page.captureScreenshot',
            {'format':'png','fromSurface':False,'captureBeyondViewport':False},session='action')
        self.assertEqual(keys.verify.call_count,2)
        keys.verify.assert_called_with([],False)
        confirm.assert_called_with(toolbar,'listener',[])
        inspected.assert_called_with(raw,revision,appearance,'initial',owner,diagnostic=True)
        pixels.assert_called_once_with(header,data,appearance,diagnostic=True)
        screen.assert_called_once_with(b'png',data,appearance)

    def test_exact_foreground_still_refuses_at_actual_focus(self):
        for revision in ('original','changed'):
            for appearance in frames.SCALE:
                for owner in ('',OPEN):
                    self.observe(revision,appearance,owner,'screen-initial-verified')

    def test_no_retry_or_input_on_uncertain_pixels_or_changed_pointer(self):
        self.observe('original','light',STOP,'first-action-status')
        self.observe('changed','dark',OPEN,'screen-pointer',held=True)
        reason = 'screen-patch-inconsistent'
        self.observe('original','light','',reason,screen_failure=browser.BrowserFailure(reason))

    def test_only_the_empty_refusal_can_leave_the_display(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            proof = {'native':None,'revision':'changed','appearance':'light','complete':False,
                     'stages':['browser-ready'],'frames':{},'keys':[],'confirmedUs':None,
                     'failure':'screen-initial-verified'}
            def read(item, limit):
                value = item.read_bytes()
                self.assertLessEqual(len(value),limit)
                return value
            def output(value):
                (folder/'visit.json').write_text(json.dumps(value))
                (folder/'status').write_text((value['failure'] or 'retired')+'\n')
                return recovery.visit_output(folder,'light','changed',read)
            self.assertEqual(output(proof),(proof,{}))
            for invalid in (report(), {**proof,'stages':[]}, {**proof,'failure':'native-live'},
                            {**proof,'native':{}}, {**proof,'failure':'unknown'},
                            {**proof,'keys':[['Tab','',OPEN,1,2]]}, {**proof,'offset':23}):
                with self.assertRaises(browser.BrowserFailure):
                    output(invalid)
            (folder/'initial.png').write_bytes(b'forbidden')
            with self.assertRaises(browser.BrowserFailure):
                output(proof)


class DocumentObservationTests(unittest.TestCase):
    pair = {'before':'matched', 'after':'matched', 'position':'same',
            'landmarks':{'before':None,'after':None}}

    def test_native_observation_failures_have_closed_names(self):
        for reason in (*presentation.FAILURES, *paint.FAILURES, 'popup-original-window', 'screen-outside-client'):
            self.assertEqual(browser.FAILURE_STAGES.count(reason), 1)
            with self.assertRaisesRegex(browser.BrowserFailure, '^' + reason + '$'):
                with browser.boundary('popup-screen'):
                    raise browser.BrowserFailure(reason)

    def fixture(self, appearance='dark', owner='', *, overrun=False):
        scale = frames.SCALE[appearance]
        data = display('initial')
        data.update(focus=owner, ring=bool(owner))
        if overrun:
            data['size'][1] = 379
            data['viewport'].update(height=569/1.5,scrollHeight=380,bottom=380,controlBottom=362)
            data['boxes'][-1][0][3] = 362*64
        rows,_ = frames.expected('changed','initial')
        ring = 'rgb(137, 200, 242)' if appearance == 'dark' else 'rgb(21, 78, 117)'
        raw = {'ready':True,'focused':True,'fits':[True]*6,'hover':False,'viewportChecks':[True]*6,
               'scale':scale,'dark':appearance=='dark','active':owner,'epoch':10,'size':data['size'],
               'viewport':data['viewport'],'controls':data['controls'],'ring':[True]*4+[ring],
               'measured':[[*row,*box,True,'rgb(0, 0, 0)','rgb(255, 255, 255)',True,True]
                           for row,box in zip(rows,data['boxes'])]}
        size = (int(352*scale),round(data['viewport']['height']*scale))
        image = Image.new('RGB',size,'white')
        if overrun:
            image.paste((43,33,28),(0,543,size[0],size[1]))
        for _, lines in data['boxes']:
            for x,y,_,_ in lines:
                image.putpixel((round(x*scale/64)+1,round(y*scale/64)+1),(0,0,0))
        if owner:
            left, top, right, bottom = [n*scale/64 for n in data['boxes'][2][0]]
            for y in (top-3.5*scale,bottom+3.5*scale):
                image.putpixel((round((left+right)/2),round(y)),frames.rgb(ring))
        return data, raw, image

    @staticmethod
    def encoded(image):
        buf = BytesIO()
        image.save(buf,format='PNG')
        return buf.getvalue()

    def test_idle_document_has_no_foreground_or_keyboard_authority(self):
        for revision in ('original','changed'):
            for appearance in frames.SCALE:
                for owner in ('',OPEN):
                    data, raw, image = self.fixture(appearance,owner)
                    initial = frames.inspect(raw,revision,appearance,'initial',owner,diagnostic=True,document=True)
                    reason, png = frames.document_pixels(self.encoded(image),initial,revision,appearance)
                    self.assertEqual(reason,'popup-document-only')
                    self.assertEqual(initial['boxes'],data['boxes'])
                    self.assertEqual(frames.document_pixels(png,initial,revision,appearance),(reason,png))

    def test_only_the_empty_tail_is_a_reportable_overrun(self):
        data,raw,image = self.fixture(overrun=True)
        png = self.encoded(image)
        initial = frames.inspect(raw,'changed','dark','initial','',diagnostic=True,document=True)
        self.assertEqual(frames.document_pixels(png,initial,'changed','dark')[0],'popup-document-padding-overrun')
        with self.assertRaisesRegex(browser.BrowserFailure,'^popup-content-edge$'):
            frames.inspect(raw,'changed','dark','initial','',diagnostic=True)
        with self.assertRaisesRegex(browser.BrowserFailure,'^popup-overflow$'):
            frames.verify_pixels(png,initial,'dark')
        image.putpixel((300,568),(43,33,29))
        with self.assertRaisesRegex(browser.BrowserFailure,'^popup-padding$'):
            frames.document_pixels(self.encoded(image),data,'changed','dark')
        for change in ({'empty':False},{'padding':'17px'},{'scrollHeight':381},{'clear':False},{'bottom':380.001}):
            bad = copy.deepcopy(data)
            bad['viewport'].update(change)
            with self.assertRaises(browser.BrowserFailure):
                frames.document_pixels(png,bad,'changed','dark')
        data['boxes'][-1][1][0][3] = 363*64
        with self.assertRaisesRegex(browser.BrowserFailure,'^popup-line-bounds$'):
            frames.document_pixels(png,data,'changed','dark')

    def test_raw_edge_and_rounded_control_must_both_confirm_the_final_padding(self):
        data,raw,image = self.fixture(overrun=True)
        png = self.encoded(image)
        # A true 18 CSS pixel tail can start between two 1/64 grid points.
        edge = 362 + 1/256
        raw['viewport'].update(controlBottom=edge, bottom=edge+18)
        live = frames.inspect(raw,'changed','dark','initial','',diagnostic=True,document=True)
        self.assertEqual(live['viewport']['controlBottom'], edge)
        self.assertEqual(frames.document_pixels(png,live,'changed','dark')[0],
                         'popup-document-padding-overrun')
        for change in ({'controlBottom':362}, {'controlBottom':True},
                       {'controlBottom':edge+1/64, 'bottom':edge+18+1/64}):
            bad = copy.deepcopy(raw)
            bad['viewport'].update(change)
            with self.assertRaisesRegex(browser.BrowserFailure, '^popup-padding$'):
                frames.inspect(bad,'changed','dark','initial','',diagnostic=True,document=True)
            with self.assertRaisesRegex(browser.BrowserFailure, '^popup-padding$'):
                frames.document_pixels(png,dict(live,viewport=bad['viewport']),'changed','dark')

    def test_document_probe_stops_on_loss_of_ownership_grants_or_input(self):
        data,raw,image = self.fixture(overrun=True)
        for cut in ('intact','window','frame','epoch','focus','pointer','grant','native','event','layout','size'):
            with self.subTest(cut=cut), tempfile.TemporaryDirectory() as name:
                t = Mock(revision='changed',popup_id='action',popup_session='session',frame_id=('frame','loader'))
                t.live_targets.return_value = {'worker':1,'blank':2}
                folder = Path(name)
                visit = recovery.Visit(t,'dark',folder)
                visit.inventory = Mock()
                visit.await_state = Mock(side_effect=lambda label: setattr(visit,'label',label))
                visit.press, visit.foreground = Mock(), Mock()
                t.frame.side_effect = [t.frame_id] * 3 + [('other','loader') if cut=='frame' else t.frame_id]
                after = copy.deepcopy(raw)
                if cut=='epoch':
                    after['epoch'] += 1
                if cut=='focus':
                    after['active'] = OPEN
                if cut=='layout':
                    after['measured'][1][3][0] += 1
                if cut=='grant':
                    t.guard_no_grant.side_effect = [None] * 4 + [browser.BrowserFailure('popup-grant')]
                if cut=='size':
                    supplied = Image.new('RGB',(528,568),'white')
                else:
                    supplied = image
                t.client.request.return_value = {'data':base64.b64encode(self.encoded(supplied)).decode()}
                keys = Mock()
                if cut=='pointer':
                    keys.verify.side_effect = [None] * 3 + [browser.BrowserFailure('screen-pointer')]
                windows = ['window'] * 4 + ['changed' if cut=='window' else 'window']
                samples = [Image.new('RGB',(2,2)) for _ in range(2)]
                native = Mock(bounds=(100, 100, 628, 669))
                t.tab = (4, 7)
                original = Mock(client=17)
                with patch.object(keyboard,'Display',return_value=keys), \
                        patch.object(presentation,'baseline',return_value=original) as baseline, \
                        patch.object(paint,'observe') as observe, \
                        patch.object(presentation,'embedded',return_value=native) as present, \
                        patch.object(keyboard,'attach',return_value='listener') as attach, \
                        patch.object(keyboard,'confirm') as confirm, patch.object(recovery,'witness') as witness, \
                        patch.object(browser,'focused_window',side_effect=windows), \
                        patch.object(browser,'evaluate',side_effect=[raw]+[True,raw]*3+[True,after]), \
                        patch.object(frames,'private_screen',side_effect=samples) as grab, \
                        patch.object(frames,'compare_display_pair',return_value=self.pair) as compare, \
                        patch.object(frames,'observe_screen') as screen:
                    if cut=='event':
                        confirm.side_effect = [None] * 3 + [browser.BrowserFailure('popup-edges')]
                    if cut=='native':
                        witness.side_effect = [None] * 7 + [browser.BrowserFailure('native-entry')]
                    if cut=='intact':
                        reason, observed, png, pair = visit.observe_document()
                        self.assertEqual(reason,'popup-document-padding-overrun')
                        self.assertEqual(observed['boxes'],data['boxes'])
                        self.assertEqual(pair,self.pair)
                        baseline.assert_called_once_with(t)
                        self.assertEqual(present.call_count, 4)
                        self.assertEqual(present.call_args_list[0].args, (t, original))
                        present.assert_called_with(t, original, native)
                        observe.assert_called_once_with(t, 17)
                        monitor = observe.return_value.__enter__.return_value
                        monitor.activity.assert_called_once_with(raw['epoch'])
                        monitor.settle.assert_called_once_with(raw['epoch'])
                        monitor.before.assert_called_once_with()
                        monitor.between.assert_called_once_with()
                        monitor.unchanged.assert_called_once_with()
                        compare.assert_called_once_with(png,observed,'dark',*samples,client=native.bounds,
                                                        visibility=(native.require_clear,native.require_clear))
                    else:
                        with self.assertRaises(browser.BrowserFailure):
                            visit.observe_document()
                        compare.assert_not_called()
                    self.assertEqual(grab.call_count, 0 if cut=='size' else 2)
                    for sample in samples[:grab.call_count]:
                        with self.assertRaises(ValueError):
                            sample.getpixel((0,0))
                    for sample in samples[grab.call_count:]:
                        sample.close()
                    attach.assert_called_once_with(t,document=True)
                    screen.assert_not_called()
                t.open.assert_called_once_with()
                t.client.request.assert_called_once_with('Page.captureScreenshot',
                    {'format':'png','fromSurface':True,'captureBeyondViewport':False},
                    session='session',absolute=observe.return_value.__enter__.return_value.deadline)
                keys.close.assert_called_once_with()
                keys.press.assert_not_called()
                visit.foreground.assert_not_called()
                visit.press.assert_not_called()
                self.assertEqual((visit.records,visit.keys,visit.native),({},[],set()))

    def test_current_action_must_be_the_sole_popup_in_the_owned_window(self):
        t = Mock(tab=(4, 17), popup_session='session')
        with patch.object(browser, 'evaluate', return_value=True) as evaluate:
            recovery.require_action_view(t)
            client, session, expression = evaluate.call_args.args
            self.assertIs(client, t.client)
            self.assertEqual(session, t.popup_session)
            self.assertIn("getViews({type: 'popup', windowId: 17})", expression)
            self.assertIn("views.length === 1 && views[0] === window", expression)
            for refused in (False, None, 1, [], [True], 'true'):
                evaluate.return_value = refused
                with self.assertRaises(browser.BrowserFailure):
                    recovery.require_action_view(t)
            evaluate.reset_mock()
            for bad in (False, -1, 2**31, '17'):
                t.tab = (4, bad)
                with self.assertRaises(browser.BrowserFailure):
                    recovery.require_action_view(t)
            evaluate.assert_not_called()

    def test_one_capture_precedes_the_quiet_samples_and_each_exit_retires_them(self):
        data,raw,image = self.fixture(appearance='light')
        wire = self.encoded(image)
        reason,png = frames.document_pixels(wire,data,'changed','light')
        order = ['activity','original','reference','capture','captured','rebound','settle',
                 'stable','mapped','ready','before','between','after','retained','final','fence','pixels','compare']
        for cut in (*order, 'invalid', 'intact'):
            with self.subTest(cut=cut), tempfile.TemporaryDirectory() as name:
                t = Mock(revision='changed',popup_session='session')
                t.live_targets.return_value = {'worker':1,'blank':2}
                visit = recovery.Visit(t,'light',Path(name))
                visit.bind_popup = Mock()
                visit.epoch = raw['epoch']
                prior_window = Mock(client=42)
                native = Mock(bounds=(20, 20, 372, 396))
                events, samples = [], []

                owners = iter(('reference','rebound','mapped','retained'))
                readings = iter(('original','captured','stable','final'))

                def present(toolbar, prior, previous=None):
                    label = next(owners)
                    self.assertIs(toolbar, t)
                    self.assertIs(prior, prior_window)
                    self.assertIs(previous, None if label == 'reference' else native)
                    step(label)
                    return native

                def step(label):
                    events.append(label)
                    if cut == label:
                        raise OSError('private probe failed')

                def state():
                    step(next(readings))
                    return data,raw

                def grab():
                    step('after' if samples else 'before')
                    samples.append(Image.new('RGB',(2,2)))
                    return samples[-1]

                def capture(*args,**kwargs):
                    step('capture')
                    return {'data':base64.b64encode(wire).decode()}

                def pixels(*args):
                    step('pixels')
                    return reason,png

                def compare(clean,observed,appearance,before,after,*,client,visibility):
                    self.assertEqual(visibility, (native.require_clear, native.require_clear))
                    self.assertEqual(client, native.bounds)
                    step('compare')
                    self.assertIs(clean,png)
                    self.assertEqual((observed,appearance),(data,'light'))
                    for sample,expected in zip((before,after),samples,strict=True):
                        self.assertIs(sample,expected)
                        sample.load()
                    return dict(self.pair,position='unverified') if cut=='invalid' else self.pair

                visit.document_state = state
                t.client.request.side_effect = capture
                with patch.object(keyboard,'Display') as display, patch.object(frames,'private_screen',grab), \
                        patch.object(presentation,'baseline',return_value=prior_window), \
                        patch.object(presentation,'embedded',present), patch.object(paint,'observe') as observe, \
                        patch.object(frames,'document_pixels',pixels), patch.object(frames,'compare_display_pair',compare):
                    monitor = observe.return_value.__enter__.return_value
                    monitor.activity.side_effect = lambda epoch: step('activity')
                    monitor.settle.side_effect = lambda epoch: step('settle')
                    monitor.before.side_effect = lambda: step('ready')
                    monitor.between.side_effect = lambda: step('between')
                    monitor.unchanged.side_effect = lambda: step('fence')
                    if cut=='intact':
                        self.assertEqual(visit.observe_document(),('popup-document-only',data,png,self.pair))
                    else:
                        with self.assertRaises(browser.BrowserFailure):
                            visit.observe_document()
                    display.return_value.close.assert_called_once_with()
                    display.return_value.press.assert_not_called()
                    observe.return_value.__exit__.assert_called_once()
                    self.assertEqual(t.client.request.call_count, int('capture' in events))
                self.assertEqual(events,order[:order.index(cut)+1] if cut in order else order)
                for sample in samples:
                    with self.assertRaises(ValueError):
                        sample.getpixel((0,0))
                self.assertEqual(list(visit.folder.iterdir()),[visit.folder/'status'])

    def test_late_entry_or_expired_retirement_leaves_no_image(self):
        data,_,image = self.fixture(overrun=True)
        reason,png = frames.document_pixels(self.encoded(image),data,'changed','dark')
        with tempfile.TemporaryDirectory() as name, patch.object(browser,'markers') as markers, \
                patch.object(recovery.time,'monotonic',return_value=10):
            folder = Path(name)
            t = Mock(revision='changed')
            t.live_targets.return_value = {'worker':1,'blank':2}
            visit = recovery.Visit(t,'dark',folder)
            visit.stages = ['browser-ready']
            for entry, deadline in (({'entered'},11),(set(),10)):
                markers.return_value, t.client.deadline = entry, deadline
                with self.assertRaisesRegex(browser.BrowserFailure,'^browser-retirement$'):
                    recovery.retired_document(visit,reason,(reason,data,png,self.pair))
                self.assertEqual(list(folder.iterdir()),[])
            t.client.deadline = 11
            result = recovery.retired_document(visit,reason,(reason,data,png,self.pair))
            self.assertIs(result['complete'],False)
            self.assertEqual(result['frames']['initial'],{'display':data,'hash':sha256(png).hexdigest(),
                                                         'physical':self.pair})
            self.assertEqual((folder/'initial.png').read_bytes(),png)

    def test_document_receipt_rechecks_paint_class_and_exact_bytes(self):
        data,_,image = self.fixture(overrun=True)
        reason,png = frames.document_pixels(self.encoded(image),data,'changed','dark')
        proof = {'native':None,'revision':'changed','appearance':'dark','complete':False,
                 'stages':['browser-ready'],'frames':{'initial':{'display':data,'hash':sha256(png).hexdigest(),
                                                               'physical':self.pair}},
                 'keys':[],'confirmedUs':None,'failure':reason}
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            def read(path,limit):
                raw = path.read_bytes()
                self.assertLessEqual(len(raw),limit)
                return raw
            def output(value,content=png):
                (folder/'visit.json').write_text(json.dumps(value))
                (folder/'status').write_text(value['failure']+'\n')
                (folder/'initial.png').write_bytes(content)
                return recovery.visit_output(folder,'dark','changed',read)
            self.assertEqual(output(proof),(proof,{'initial.png':png}))
            for pair in (dict(self.pair,position='moved'),dict(self.pair,before='pointer',position='unverified')):
                observed = copy.deepcopy(proof)
                observed['frames']['initial']['physical'] = pair
                self.assertEqual(output(observed),(observed,{'initial.png':png}))
            for pair in (None, {}, dict(self.pair,position='unverified'),dict(self.pair,after='duplicate'),
                         {key:value for key,value in self.pair.items() if key != 'landmarks'},
                         dict(self.pair,before='unknown',position='unverified'),dict(self.pair,x=3)):
                altered = copy.deepcopy(proof)
                if pair is None:
                    del altered['frames']['initial']['physical']
                else:
                    altered['frames']['initial']['physical'] = pair
                with self.assertRaises(browser.BrowserFailure):
                    output(altered)
            with self.assertRaises(browser.BrowserFailure):
                recovery.validate(proof,'dark','changed')
            for mutation in ({'complete':True},{'frames':{}},{'keys':[['Tab','',OPEN,1,2]]},
                             {'native':{}},{'failure':'popup-document-only'},{'failure':'popup-hit'},
                             {'revision':'original'},{'appearance':'light'},{'extra':0}):
                with self.assertRaises(browser.BrowserFailure):
                    output({**proof,**mutation})
            bad = copy.deepcopy(proof)
            bad['frames']['initial']['hash'] = '0'*64
            with self.assertRaises(browser.BrowserFailure):
                output(bad)
            x,y,_,_ = data['boxes'][-1][1][0]
            image.putpixel((round(x*1.5/64)+1,round(y*1.5/64)+1),(255,255,255))
            altered = self.encoded(image)
            bad['frames']['initial']['hash'] = sha256(altered).hexdigest()
            with self.assertRaisesRegex(browser.BrowserFailure,'^popup-text-paint$'):
                output(bad,altered)


class GreetingTests(unittest.TestCase):
    def test_one_exact_greeting(self):
        self.assertTrue(held_reader.exact(held_reader.decode(json.dumps(held_reader.HELLO).encode()),held_reader.HELLO))
        for value in ({}, {'type':'hello','version':2},{**held_reader.HELLO,'version':2.0},
                      {**held_reader.HELLO,'extra':True}):
            self.assertFalse(held_reader.exact(value,held_reader.HELLO))
        with self.assertRaises(ValueError):
            held_reader.decode(b'{"type":"automatic_reader_hello","version":2,"version":2}')
        self.assertFalse(held_reader.valid_origin('chrome-extension://other/',browser.EXTENSION))

    def test_truncated_extra_and_premature_eof_are_refused(self):
        payload = json.dumps(held_reader.HELLO).encode()
        message = struct.pack('<I',len(payload))+payload
        for data in (b'',message[:-1],message,message+message,message+b'!'):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                source = root/'input'
                source.write_bytes(data)
                directory = os.open(root,os.O_DIRECTORY|os.O_RDONLY)
                try:
                    self.assertTrue(held_reader.enter(directory))
                    with source.open('rb') as stream:
                        held_reader.serve(stream.fileno(),directory,browser.EXTENSION,browser.EXTENSION)
                    self.assertTrue((root/'refused').exists())
                    self.assertFalse((root/'closed').exists())
                    self.assertFalse(held_reader.enter(directory))
                    self.assertTrue((root/'duplicate').exists())
                finally:
                    os.close(directory)

    def test_only_live_probe_then_clean_eof(self):
        with patch.object(held_reader,'read_frame',return_value=held_reader.HELLO), \
             patch.object(held_reader.select,'select',side_effect=[([],[],[]),([0],[],[])]), \
             patch.object(held_reader.os.path,'exists',return_value=True), \
             patch.object(held_reader.os,'read',return_value=b''), patch.object(held_reader,'marker') as marker:
            held_reader.serve(0,9,browser.EXTENSION,browser.EXTENSION)
            self.assertEqual([call.args[1] for call in marker.call_args_list],['hello','live','closed'])
