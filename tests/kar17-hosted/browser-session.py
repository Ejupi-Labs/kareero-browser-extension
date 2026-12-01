#!/usr/bin/env python3
"""Draft dedicated-UID browser session, invoked only in the private namespace.

Outer ownership, verified package extraction, namespace custody and final
same-UID process-zero evidence are mandatory and are not established here.
"""
import json
import hashlib
import os
from pathlib import Path
import re
import secrets
import select
import signal
import stat
import subprocess
import sys
import threading
import time

CHROME = '/opt/google/chrome/chrome'
DISPLAY = ':83'
STARTUP_MESSAGES = {
    b'zygote_host_impl_linux.cc': (
        (b'No usable sandbox!', 'SANDBOX_START_ERROR'),
        (b'Failed to receive boot message from zygote', 'ZYGOTE_HANDSHAKE_ERROR'),
        (b'Failed to receive hello message from zygote', 'ZYGOTE_HANDSHAKE_ERROR'),
        (b'Zygote process exited prematurely with exit code', 'ZYGOTE_HANDSHAKE_ERROR'),
    ),
    b'ozone_platform_x11.cc': ((b'Missing X server or $DISPLAY', 'X11_START_ERROR'),),
    b'process_singleton_posix.cc': ((b'Failed to create ', 'PROFILE_SINGLETON_ERROR'),),
}
CHROME_LOG_LINE = re.compile(
    rb'\[[0-9]+:[0-9]+:[0-9/.]+:(?:ERROR|FATAL):(?:[A-Za-z0-9_.-]+/){0,12}'
    rb'([A-Za-z0-9_.-]+)(?::[0-9]+|\([0-9]+\))\] (.*)'
)
MAX_LOG_LINE = 4096
ROLES = ('xvfb', 'wm', 'relay', 'chrome')
STAGES = frozenset({'PREFLIGHT', 'LOAD_UNPACKED', 'OWNED_LISTING', 'FIRST_TOOLBAR_OPEN',
                    'KEYBOARD_REOPEN_AND_READ', 'POINTER_READ_PREVIEW', 'COMPLETE'})
MANIFEST_SHA = '8c4d8aa3a375e9d289aa7ae0a847f8cfe0eec0e7e3849b0e50bcd8cd944caad0'
REASONS = frozenset({'NONROOT_SCOPE_UNAVAILABLE', 'SCOPE_UNAVAILABLE', 'DISPLAY_SCOPE_UNAVAILABLE',
    'SCOPED_FILE_UNAVAILABLE', 'INSTALLED_INPUT_UNAVAILABLE', 'NATIVE_INPUT_UNAVAILABLE',
    'CHROME_IDENTITY_UNAVAILABLE', 'CHROME_IDENTITY_CHANGED', 'JOURNEY_DEADLINE',
    'FOREGROUND_CHROME_UNAVAILABLE', 'ACCESSIBILITY_TREE_UNAVAILABLE', 'ACCESSIBILITY_BUS_UNAVAILABLE',
    'CHROME_ACCESSIBILITY_UNAVAILABLE', 'CHROME_ACCESSIBILITY_AMBIGUOUS', 'ACCESSIBILITY_GEOMETRY_UNAVAILABLE',
    'POST_KEY_BINDING_CHANGED', 'POST_KEY_BINDING_UNAVAILABLE', 'POST_KEY_FOCUS_UNAVAILABLE',
    'NAMED_KEY_FOCUS_UNAVAILABLE', 'INSTALL_CONTROL_UNAVAILABLE', 'INSTALL_CONTROL_AMBIGUOUS',
    'ADDRESS_BAR_FOCUS_UNAVAILABLE', 'DEVELOPER_MODE_CONTROL_UNAVAILABLE', 'FOLDER_CHOOSER_UNAVAILABLE',
    'FOLDER_CHOOSER_BINDING_CHANGED', 'FOLDER_FOREIGN_WINDOW','FOLDER_FOREIGN_OWNER','FOLDER_REBIND_UNAVAILABLE', 'FOLDER_PARENT_RETURN_UNAVAILABLE', 'POST_INSTALL_PARENT_UNAVAILABLE', 'POST_INSTALL_FOREIGN_WINDOW', 'POST_INSTALL_FOREIGN_OWNER', 'PIN_DETAILS_UNAVAILABLE', 'PIN_DETAILS_CHANGED', 'PIN_EXTENSION_UNAVAILABLE', 'PIN_CONTROL_UNAVAILABLE', 'PIN_CONTROL_CHANGED', 'PIN_FOCUS_UNAVAILABLE', 'PIN_NOT_CONFIRMED', 'PINNED_TOOLBAR_BINDING_UNAVAILABLE', 'PREEXISTING_EXTENSION_UNAVAILABLE', 'INSTALLED_ID_AMBIGUOUS', 'INSTALLED_ID_UNAVAILABLE',
    'TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE', 'OWNED_LISTING_UNAVAILABLE', 'INITIAL_POPUP_UNAVAILABLE',
    'EXPLICIT_LINUX_SCOPE_REQUIRED', 'FOREGROUND_CHROME_CHANGED', 'NAMED_ACTION_BINDING_UNAVAILABLE',
    'NATIVE_GEOMETRY_UNAVAILABLE', 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE',
    'POINTER_TARGET_CHANGED','POINTER_POSITION_UNAVAILABLE','POINTER_TARGET_DISABLED','POINTER_GEOMETRY_UNAVAILABLE','POINTER_TARGET_OUTSIDE_CLIENT','POINTER_HIT_TEST_UNAVAILABLE','POINTER_MENU_TRIGGER_UNAVAILABLE','POINTER_PRIMARY_UNAVAILABLE','POINTER_READ_UNAVAILABLE',
    'BROWSER_RETURN_UNAVAILABLE', 'PREVIEW_FIELDS_UNAVAILABLE', 'HOSTED_INTERACTION_UNAVAILABLE'})


POINTER_FACTS = {'pointerMenuTrigger': 'OWNED_EXTENSIONS_RETURN_DISPATCHED', 'pointerMenuPrimary': 'OWNED_MENU_PRIMARY_CLICK_RETURNED', 'pointerPopup': 'INSTALLED_POPUP_BOUND', 'pointerInitial': 'EMPTY_OBSERVED', 'pointerRead': 'OWNED_READ_CLICK_RETURNED', 'pointerPreview': 'SYNTHETIC_PROVENANCE_FIELDS_OBSERVED', 'pointerEscape': 'LISTING_CONTEXT_OBSERVED'}

class Stop(Exception):
    pass


def need(condition, reason):
    if not condition:
        raise Stop(reason)


def direct(command, *, env, timeout=5, input_bytes=None):
    result = subprocess.run(command, input=input_bytes, env=env, stdin=subprocess.DEVNULL if input_bytes is None else None,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout, check=False)
    need(result.returncode == 0 and len(result.stdout) <= 65536, 'SCOPED_COMMAND_UNAVAILABLE')
    return result.stdout


def loopback_only(links, addresses, routes4, routes6):
    assigned = {(x.get('local'), x.get('prefixlen')) for item in addresses for x in item.get('addr_info', [])}
    return (len(links) == 1 and links[0].get('ifname') == 'lo' and 'UP' in links[0].get('flags', [])
            and len(addresses) == 1 and addresses[0].get('ifname') == 'lo'
            and ('127.0.0.1', 8) in assigned and ('::1', 128) in assigned
            and all(route.get('dev') == 'lo' for route in [*routes4, *routes6]))


def native_host_absent(manifest_bytes, directories):
    if hashlib.sha256(manifest_bytes).hexdigest() != MANIFEST_SHA:
        return False
    try:
        manifest = json.loads(manifest_bytes)
    except (ValueError, UnicodeError):
        return False
    if not isinstance(manifest, dict):
        return False
    permissions, optional = manifest.get('permissions'), manifest.get('optional_permissions', [])
    if (not isinstance(permissions, list) or not all(isinstance(item, str) for item in permissions)
            or len(permissions) != 2 or set(permissions) != {'activeTab', 'scripting'}
            or not isinstance(optional, list) or 'nativeMessaging' in optional):
        return False
    for path in directories:
        if os.path.realpath(path) != str(path):
            return False
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return False
        if not stat.S_ISDIR(info.st_mode):
            return False
        try:
            entries = list(path.iterdir())
        except OSError:
            return False
        if len(entries) > 256 or any(item.name.casefold().endswith('.json') for item in entries):
            return False
    return True


def parse_proc_stat(text):
    rest = text.rsplit(')', 1)[1].split()
    if len(rest) < 20:
        raise ValueError('proc')
    return rest[0], int(rest[1]), rest[19]


def owned_loopback_listener(pid, port):
    base = Path('/proc') / str(pid)
    before = parse_proc_stat((base / 'stat').read_text(encoding='ascii'))
    sockets = set()
    for leaf in (base / 'fd').iterdir():
        try:
            target = os.readlink(leaf)
        except OSError:
            continue
        match = re.fullmatch(r'socket:\[(\d+)\]', target)
        if match:
            sockets.add(match.group(1))
    local = '0100007F:' + format(port, '04X')
    rows = (Path('/proc/net/tcp').read_text(encoding='ascii').splitlines())[1:]
    matches = [row.split() for row in rows if len(row.split()) > 9 and row.split()[1] == local
               and row.split()[3] == '0A' and row.split()[9] in sockets]
    return len(matches) == 1 and parse_proc_stat((base / 'stat').read_text(encoding='ascii')) == before


def run_evidence(scope, env):
    child = subprocess.Popen(['/usr/bin/python3', '-B', str(scope / 'fixture-evidence.py'), '--verify-owned-listing'],
                             env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             close_fds=True, start_new_session=True)
    try:
        output, _ = child.communicate(timeout=12)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            raise Stop('FIXTURE_READER_CLEANUP_UNCONFIRMED')
        raise Stop('FIXTURE_READER_DEADLINE')
    need(len(output) <= 1024, 'FIXTURE_RECEIPT_UNAVAILABLE')
    try:
        data = json.loads(output)
    except (ValueError, UnicodeError):
        raise Stop('FIXTURE_RECEIPT_UNAVAILABLE')
    need(child.returncode == 0 and data == {'schema': 'kar17-stock-listing-preflight-v1',
         'scope': 'LOOPBACK_SYNTHETIC_LISTING', 'outcome': 'STOCK_HTML_MATCHED'}, 'FIXTURE_LISTING_UNAVAILABLE')


def observe_chrome_startup(scope, descriptor, env):
    try:
        child = subprocess.run(['/usr/bin/python3', '-B', str(scope / 'chrome-journey.py'),
                                '--observe-startup', str(descriptor)], env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=7, check=False)
        if child.returncode != 0 or len(child.stdout) > 1024:
            return 'OWNED_SURFACE_UNAVAILABLE'
        data = json.loads(child.stdout)
        if (type(data) is dict and set(data) == {'schema', 'surface'}
                and data['schema'] == 'kar17-chrome-startup-observation-v1'
                and data['surface'] in ('OWNED_LISTING_OBSERVED', 'OWNED_WINDOW_LISTING_NOT_CONFIRMED',
                                        'OWNED_SURFACE_UNAVAILABLE')):
            return data['surface']
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        pass
    return 'OWNED_SURFACE_UNAVAILABLE'


def outer_attested(scope, host_uid, browser_gid, phase='pre'):
    try:
        fd = os.open(scope / ('outer-attestation' if phase == 'pre' else 'outer-attestation-after'), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as leaf:
            info = os.fstat(leaf.fileno())
            return (stat.S_ISREG(info.st_mode) and info.st_uid == host_uid and info.st_gid == browser_gid
                    and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o640
                    and leaf.read(64) == b'OWNER_SCOPE_VERIFIED\n')
    except OSError:
        return False


POINTER_PREVIEW_FIELDS=('previewObservation','previewReady','excerptObservation','excerptEvidence','excerptMatchObservation','previewScroll','previewBeforeScroll','previewAfterScroll','previewCumulative','previewScrollMethods','previewScrollMovement','previewScrollAttempt','previewScrollPhase','previewKeyScroll','postKeyBinding','postKeyFocus','previewPointer','previewScrollFailure','excerptBeforeScroll','excerptAfterScroll','keyScope','postKeyDrift')

KEYBOARD_READ_FIELDS=('readFocusDiagnostic','readSampleProbe','keyboardPreviewObservation','keyboardPreviewBefore','keyboardExcerptObservation','keyboardExcerptEvidence','keyboardPreviewCumulative','keyboardPreviewReady','keyboardScrollEvidence','keyboardPreviewMode',)

KEYBOARD_PROGRESS=('FIRST_MENU_RETURNED','FIRST_ACTION_RETURNED','FIRST_POPUP_BOUND','FIRST_EMPTY_OBSERVED',
                   'FIRST_ESCAPE_RETURNED','FIRST_LISTING_REBOUND','SECOND_MENU_RETURNED','SECOND_ACTION_RETURNED',
                   'SECOND_POPUP_BOUND','READ_FOCUS_OBSERVED','READ_ENTER_RETURNED','PREVIEW_OBSERVED',
                   'SECOND_ESCAPE_RETURNED','SECOND_LISTING_REBOUND')


def project_read_probe(value,progress,stage):
    probe=value.get('readSampleProbe')
    phases=('INITIAL_SCOPE','TARGET_SEARCH','TARGET_IDENTITY','TARGET_GEOMETRY','TARGET_BINDING',
            'FOCUS_ENUMERATION','FOCUS_PATH','FOCUS_STATE','FOCUS_RECHECK','SCOPE_RECHECK','TARGET_RECHECK')
    issues=('UPWARD_PATH_UNAVAILABLE','UPWARD_PATH_SHORT','INCOMING_PATH_MISMATCH','TARGET_ALIAS_CHANGED',
            'FOCUS_ALIAS_CHANGED','TARGET_NOT_ENUMERATED','TARGET_PATH_CHANGED','MEMBERSHIP_UNAVAILABLE','MEMBERSHIP_MISMATCH')
    if (value.get('outcome')!='INCOMPLETE' or stage!='KEYBOARD_REOPEN_AND_READ'
            or progress!=list(KEYBOARD_PROGRESS[:9]) or value.get('toolbarStep')!='POPUP_READ_FOCUS'
            or value.get('reason')!='POPUP_DOCUMENT_FOCUS_UNAVAILABLE' or 'readFocusDiagnostic' in value
            or type(probe) is not dict or set(probe) not in ({'lastPhase'},{'lastPhase','pathIssue'},{'lastPhase','pathIssue','pathDetail'})
            or type(probe['lastPhase']) is not str or probe['lastPhase'] not in phases):return None
    if 'pathIssue' in probe and (probe['lastPhase']!='FOCUS_PATH' or type(probe['pathIssue']) is not str or probe['pathIssue'] not in issues):return None
    if 'pathDetail' in probe:
        detail=probe['pathDetail']
        if (probe.get('pathIssue')!='INCOMING_PATH_MISMATCH' or type(detail) is not dict
                or set(detail)!={'subject','document','divergence'}
                or any(type(detail[key]) is not str for key in ('subject','document','divergence'))
                or detail['subject'] not in ('READ_TARGET','OTHER_FOCUSED')
                or detail['document'] not in ('POPUP','LISTING','UNKNOWN')
                or detail['divergence'] not in ('ABOVE_DOCUMENT','LOCAL_CHAIN','UNKNOWN')
                or ((detail['document']=='UNKNOWN') != (detail['divergence']=='UNKNOWN'))):return None
    return dict(probe)


def project_keyboard_progress(value,stage):
    progress=value.get('keyboardProgress')
    if value.get('keyboardMethod')!='UNPINNED_EXTENSIONS_MENU' or type(progress) is not list:return None
    n=len(progress)
    if n>len(KEYBOARD_PROGRESS) or progress!=list(KEYBOARD_PROGRESS[:n]):return None
    if 'readSampleProbe' in value and n>=10:return None
    if not ((stage=='FIRST_TOOLBAR_OPEN' and n<=6) or (stage=='KEYBOARD_REOPEN_AND_READ' and 6<=n<=13)
            or (stage=='COMPLETE' and n==14)):return None
    checks=((4,'initialPreview','EMPTY_OBSERVED'),(6,'firstEscape','LISTING_CONTEXT_OBSERVED'),
            (9,'keyboardOpen','NAMED_ACTION_AND_POPUP_OBSERVED'),(9,'keyboardRoute','EXTENSIONS_MENU_TWICE'),
            (10,'readFocus','NAMED_FOCUS_OBSERVED'),(11,'readEnter','NATIVE_DISPATCH_RETURNED'),
            (12,'preview','SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'),(14,'secondEscape','LISTING_CONTEXT_OBSERVED'))
    if any((value.get(k)==v)!=(n>=minimum) for minimum,k,v in checks):return None
    if any(k in value for k in (*POINTER_FACTS,*POINTER_PREVIEW_FIELDS,'toolbarSetup','toolbarPinBefore','toolbarPinAction','toolbarPinAfter')):return None
    event=value.get('keyboardFocusEvent');match=value.get('keyboardFocusMatch')
    if event is not None and (type(event) is not str or event not in ('LISTENER_UNAVAILABLE','PREARM_UNAVAILABLE','ARMED_NO_TARGET','TARGET_OBSERVED','COMPETING_FOCUS_UNQUALIFIED','LISTING_EVENT_QUALIFIED','FOREIGN_OR_UNKNOWN','OVERRUN','CONFLICT','CLEANUP_UNCONFIRMED')):return None
    if (match=='LISTING_EVENT') != (event=='LISTING_EVENT_QUALIFIED'):return None
    if match=='PENDING_EVENT' and event!='ARMED_NO_TARGET':return None
    if match in ('LISTING_EVENT','PENDING_EVENT'):
        traversal=project_keyboard_traversal(value.get('keyboardTraversal'),progress)
        if traversal is None or project_keyboard_focus(match,traversal,event) is None:return None
    preview_keys=('keyboardPreviewObservation','keyboardPreviewBefore','keyboardExcerptObservation','keyboardExcerptEvidence','keyboardPreviewCumulative','keyboardPreviewReady','keyboardScrollEvidence','keyboardPreviewMode')
    if n<11 and any(k in value for k in preview_keys):return None
    if n<12 and 'keyboardPreviewMode' in value:return None
    if n>=10 and value.get('reason')=='NAMED_KEY_FOCUS_UNAVAILABLE':return None
    if 'readFocusDiagnostic' in value and project_read_focus(value['readFocusDiagnostic'],progress,stage) is None:return None
    if n>=10 and project_read_focus(value.get('readFocusDiagnostic'),progress,stage) is None:return None
    if n>=12 and not keyboard_preview_qualified(value):return None
    return list(progress)


def project_read_focus(value,progress,stage):
    fields={'phase','tabReturned','candidate','state','focus'}
    outside_fields={'outsideScope','outsideAction','popupFocus'}
    if type(value) is not dict or set(value) not in (fields,fields|outside_fields) or type(progress) is not list:return None
    phase=value['phase'];count=value['tabReturned'];candidate=value['candidate'];state=value['state'];focus=value['focus'];n=len(progress)
    if stage not in ('KEYBOARD_REOPEN_AND_READ','COMPLETE') or n<9:return None
    if type(count) is not int or not 0<=count<=22 or phase not in ('SAMPLE','TAB_ENTERED','TAB_RETURNED','TARGET_FOCUSED','RETURN_ENTERED','RETURN_RETURNED'):return None
    if candidate not in ('ZERO','ONE','MULTIPLE') or state not in ('NOT_SAMPLED','ENABLED','DISABLED','UNAVAILABLE','GEOMETRY_UNAVAILABLE','MARKER_UNAVAILABLE') or focus not in ('NOT_SAMPLED','TARGET','TARGET_CHAIN','OTHER_POPUP','OTHER_POPUP_CHAIN','POPUP_CONFLICT','NONE','AMBIGUOUS','OUTSIDE','LISTING_POPUP_SAFE'):return None
    if outside_fields<=set(value):
        if (candidate!='ONE' or state!='ENABLED' or focus not in ('OUTSIDE','POPUP_CONFLICT','LISTING_POPUP_SAFE')
                or value['outsideScope'] not in ('LISTING','CHROME','MIXED','UNKNOWN')
                or value['outsideAction'] not in ('NO_ACTION','ACTION','UNKNOWN')
                or value['popupFocus'] not in ('PRESENT','NONE')):return None
        if value['popupFocus']=='NONE' and focus!='OUTSIDE':return None
    elif focus=='LISTING_POPUP_SAFE':return None
    if focus=='LISTING_POPUP_SAFE' and (value['outsideScope'],value['outsideAction'],value['popupFocus'])!=('LISTING','NO_ACTION','PRESENT'):return None
    if focus=='LISTING_POPUP_SAFE' and ((phase=='TAB_ENTERED' and count!=0) or (phase=='TAB_RETURNED' and count!=1)):return None
    if candidate!='ONE' and (state!='NOT_SAMPLED' or focus!='NOT_SAMPLED'):return None
    if state!='ENABLED' and focus!='NOT_SAMPLED':return None
    if phase in ('TAB_ENTERED','TAB_RETURNED') and (candidate!='ONE' or state!='ENABLED' or focus not in ('OTHER_POPUP','OTHER_POPUP_CHAIN','LISTING_POPUP_SAFE') or (phase=='TAB_RETURNED' and count==0) or (phase=='TAB_ENTERED' and count>=22)):return None
    if phase in ('TARGET_FOCUSED','RETURN_ENTERED','RETURN_RETURNED') and (candidate!='ONE' or state!='ENABLED' or focus not in ('TARGET','TARGET_CHAIN')):return None
    if (n>=11)!=(phase=='RETURN_RETURNED'):return None
    if n==10 and phase not in ('TARGET_FOCUSED','RETURN_ENTERED'):return None
    if n==9 and phase in ('TARGET_FOCUSED','RETURN_ENTERED','RETURN_RETURNED'):return None
    return dict(value)


def keyboard_preview_qualified(value):
    fields={'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
    if value.get('keyboardPreviewReady')!='READY_OBSERVED' or value.get('keyboardPreviewMode') not in ('NO_SCROLL','PAGE_DOWN'):return False
    current=project_preview_observation(value.get('keyboardPreviewObservation'))
    excerpt=project_excerpt_observation(value.get('keyboardExcerptEvidence'))
    current_excerpt=project_excerpt_observation(value.get('keyboardExcerptObservation'))
    cumulative=value.get('keyboardPreviewCumulative')
    if (current is None or current['binding']!='MATCHED' or current['status'] not in ('READY','NONE_OBSERVED') or excerpt is None or current_excerpt!=excerpt
            or current['excerpt']!='OBSERVED'
            or (excerpt['paragraph'],excerpt['geometry'],excerpt['content'])!=('SHOWING','CONTAINED','EXACT_MATCH')
            or type(cumulative) is not dict or set(cumulative)!=fields or any(cumulative[k]!='OBSERVED' for k in fields)):return False
    if any(k in value for k in ('previewPointer','previewScrollMethods','pointerRead','pointerPreview','pointerPopup')):return False
    if value['keyboardPreviewMode']=='NO_SCROLL':
        return current['status']=='READY' and all(current[k]=='OBSERVED' for k in fields) and 'keyboardScrollEvidence' not in value and 'keyboardPreviewBefore' not in value
    before=project_preview_observation(value.get('keyboardPreviewBefore'));scroll=value.get('keyboardScrollEvidence')
    return (before is not None and before['binding']=='MATCHED' and before['status']=='READY' and current['excerpt']=='OBSERVED'
            and type(scroll) is dict and set(scroll)=={'dispatch','binding','focus'}
            and scroll['dispatch']=='RETURNED' and scroll['binding']=='MATCHED' and scroll['focus'] in ('SAME_SHOWING','SAME_NOT_SHOWING')
            and all(before[k]=='OBSERVED' or current[k]=='OBSERVED' for k in fields))


def project_keyboard_traversal(value,progress):
    keys={'visit','phase','result','downReturned'}
    if type(value) is not dict or set(value)!=keys or type(progress) is not list:return None
    visit=value['visit'];phase=value['phase'];result=value['result'];count=value['downReturned']
    if visit not in ('FIRST','SECOND') or type(count) is not int or not 0<=count<=6:return None
    allowed={'SAMPLE':('CHECKING','UNAVAILABLE','TIMEOUT','CHANGED','AMBIGUOUS'),
             'LISTING':('CHECKING','UNAVAILABLE','TIMEOUT','CHANGED'),
             'FOCUS':('CHECKING','UNAVAILABLE','TIMEOUT','CHANGED','NOT_FOCUSED'),
             'DOWN':('ENTERED','RETURNED'),'ACTION':('ENTERED','RETURNED')}
    if type(phase) is not str or phase not in allowed or type(result) is not str or result not in allowed[phase]:return None
    if (visit=='FIRST' and not 1<=len(progress)<=6) or (visit=='SECOND' and len(progress)<7):return None
    if phase=='DOWN' and result=='RETURNED' and count==0:return None
    if phase=='DOWN' and result=='ENTERED' and count>=6:return None
    if (len(progress)>=(2 if visit=='FIRST' else 8)) != (phase=='ACTION' and result=='RETURNED'):return None
    return dict(value)


def project_keyboard_focus(value,traversal,event=None):
    if type(value) is not str or value not in ('ONE','ALIASES','ZERO','UNAVAILABLE','CONFLICT','LISTING_EVENT','PENDING_EVENT') or traversal is None:return None
    if value=='LISTING_EVENT' and event!='LISTING_EVENT_QUALIFIED':return None
    if value=='PENDING_EVENT' and event!='ARMED_NO_TARGET':return None
    phase=traversal['phase'];result=traversal['result']
    if value=='CONFLICT' and (phase,result)!=('FOCUS','CHANGED'):return None
    if value in ('ZERO','UNAVAILABLE','PENDING_EVENT') and (phase!='FOCUS' or result not in ('CHECKING','TIMEOUT')):return None
    if value in ('ONE','ALIASES','LISTING_EVENT') and not (phase=='ACTION' or (phase=='FOCUS' and result in ('CHECKING','TIMEOUT'))):return None
    return value


def project_post_key_drift(value):
    keys={'comparison','heading','popupGeometry','clientGeometry'}
    if type(value) is not dict or set(value)!=keys:return None
    if value['comparison'] not in ('FIRST','SECOND'):return None
    fields=('heading','popupGeometry','clientGeometry')
    if any(type(value[k]) is not str or value[k] not in ('MATCHED','CHANGED') for k in fields):return None
    if 'CHANGED' not in (value[k] for k in fields):return None
    return dict(value)


def project_excerpt_observation(value):
    if type(value) is not dict or set(value)!={'heading','paragraph','geometry','content'} or any(type(v) is not str for v in value.values()):return None
    if value['heading'] not in ('UNOBSERVED','OBSERVED','AMBIGUOUS','UNAVAILABLE'):return None
    if value['paragraph'] not in ('UNOBSERVED','AMBIGUOUS','NOT_SHOWING','SHOWING','UNAVAILABLE'):return None
    if value['geometry'] not in ('NOT_SAMPLED','CLIPPED','CONTAINED'):return None
    if value['content'] not in ('NOT_SAMPLED','UNAVAILABLE','EXACT_MATCH','EMPTY_FALLBACK','EMPTY','MISMATCH'):return None
    if value['paragraph']!='SHOWING' and (value['geometry']!='NOT_SAMPLED' or value['content']!='NOT_SAMPLED'):return None
    if value['geometry']!='CONTAINED' and value['content']!='NOT_SAMPLED':return None
    return dict(value)


def exact_excerpt_evidence(value):
    proof=project_excerpt_observation(value.get('excerptMatchObservation'))
    return (value.get('previewReady')=='READY_OBSERVED' and value.get('excerptEvidence')=='PARAGRAPH_EXACT_MATCH' and proof is not None
            and proof['paragraph']=='SHOWING' and proof['geometry']=='CONTAINED' and proof['content']=='EXACT_MATCH')


def project_preview_observation(value):
    fields = {'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
    if type(value) is not dict or set(value) != fields | {'binding','status'} or any(type(v) is not str for v in value.values()):return None
    if value['binding'] == 'UNAVAILABLE':
        if value['status'] != 'NOT_SAMPLED' or any(value[k] != 'NOT_SAMPLED' for k in fields):return None
    elif value['binding'] == 'MATCHED':
        if value['status'] not in ('READING','READY','INACCESSIBLE','UNSUPPORTED','UNVERIFIABLE','CHANGED','UNAVAILABLE','TIMEOUT','NONE_OBSERVED','MULTIPLE'):return None
        if any(value[k] not in ('OBSERVED','NOT_OBSERVED') for k in fields):return None
    else:return None
    return dict(value)


def scroll_evidence_ok(value):
    history=('previewScroll','previewBeforeScroll','previewAfterScroll','previewCumulative','previewScrollMethods','previewScrollMovement','previewScrollAttempt','previewScrollPhase','previewKeyScroll','postKeyBinding','postKeyFocus','previewPointer','previewScrollFailure','excerptBeforeScroll','excerptAfterScroll','keyScope')
    if not any(k in value for k in history):return True
    before=project_preview_observation(value.get('previewBeforeScroll'))
    after=project_preview_observation(value.get('previewAfterScroll'))
    fields={'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
    cumulative=value.get('previewCumulative')
    methods=value.get('previewScrollMethods');movement=value.get('previewScrollMovement')
    attempt=value.get('previewScrollAttempt');phase=value.get('previewScrollPhase')
    key_history=any(key in value for key in ('previewKeyScroll','postKeyBinding','postKeyFocus','keyScope'))
    before_excerpt=project_excerpt_observation(value.get('excerptBeforeScroll'))
    after_excerpt=project_excerpt_observation(value.get('excerptAfterScroll'))
    current=project_preview_observation(value.get('previewObservation'))
    methods_ok=('previewScrollFailure' not in value and type(attempt) is int and 1<=attempt<=4 and type(phase) is str
                and phase in ('POST_KEY_BINDING','POST_OBSERVATION')
                and type(methods) is list and 0<len(methods)<=4 and methods[0] in ('POINTER_WHEEL','FOCUSED_PAGE_DOWN')
                and all(type(item) is str and item in ('POINTER_WHEEL','FOCUSED_PAGE_DOWN') for item in methods)
                and len(methods)==attempt and methods.count('FOCUSED_PAGE_DOWN')<=1
                and type(movement) is list and len(movement)==len(methods)
                and all(type(item) is str and item in ('MOVED','UNCHANGED','UNAVAILABLE') for item in movement)
                and (not key_history or 'FOCUSED_PAGE_DOWN' in methods)
                and ('FOCUSED_PAGE_DOWN' not in methods or (value.get('previewKeyScroll')=='NATIVE_PAGE_DOWN_RETURNED'
                     and value.get('postKeyBinding')=='MATCHED' and value.get('postKeyFocus') in ('SAME_SHOWING','SAME_NOT_SHOWING')
                     and value.get('keyScope')=={'phase':'COMPLETE','result':'MATCHED'}))
                and ((methods[-1]=='POINTER_WHEEL' and value.get('previewScroll')=='NATIVE_STEP_RETURNED') or
                     (methods[-1]=='FOCUSED_PAGE_DOWN' and value.get('previewScroll')=='NATIVE_KEY_STEP_RETURNED'
                      and value.get('previewKeyScroll')=='NATIVE_PAGE_DOWN_RETURNED'
                      and value.get('postKeyBinding')=='MATCHED'
                      and value.get('postKeyFocus') in ('SAME_SHOWING','SAME_NOT_SHOWING'))))
    return (methods_ok and before is not None and after is not None and current is not None
            and before_excerpt is not None and after_excerpt is not None and current['binding']=='MATCHED'
            and before['binding']=='MATCHED' and before['status']=='READY'
            and after['binding']=='MATCHED' and after['status'] in ('READY','NONE_OBSERVED')
            and type(cumulative) is dict and set(cumulative)==fields
            and all(type(v) is str and v=='OBSERVED' for v in cumulative.values()))


def project_popup_observation(value):
    keys={'foreground','document','other','missingUri','ancestor','geometry'}
    if type(value) is not dict or set(value)!=keys or any(type(v) is not str for v in value.values()):return None
    if value['foreground'] not in ('SAME','DIFFERENT','UNAVAILABLE') or value['document'] not in ('ZERO','ONE','MULTIPLE','UNAVAILABLE'):return None
    if value['other'] not in ('NONE','SOME','UNAVAILABLE') or value['missingUri'] not in ('NONE','SOME','UNAVAILABLE'):return None
    if value['ancestor'] not in ('NOT_SAMPLED','NONE_ACTIVE','ALERT_ONLY','ACTIVE_WINDOW') or value['geometry'] not in ('NOT_SAMPLED','MATCHED','NOT_MATCHED','UNAVAILABLE'):return None
    if value['foreground']=='UNAVAILABLE' and (value['document'],value['other'],value['missingUri'])!=('UNAVAILABLE','UNAVAILABLE','UNAVAILABLE'):return None
    if value['document']=='UNAVAILABLE' and (value['other'],value['missingUri'])!=('UNAVAILABLE','UNAVAILABLE'):return None
    if (value['document']!='ONE' or value['missingUri']!='NONE') and (value['ancestor'],value['geometry'])!=('NOT_SAMPLED','NOT_SAMPLED'):return None
    if value['ancestor'] in ('NOT_SAMPLED','NONE_ACTIVE','ALERT_ONLY') and value['geometry']!='NOT_SAMPLED':return None
    if value['ancestor']=='ACTIVE_WINDOW' and value['geometry'] not in ('MATCHED','NOT_MATCHED','UNAVAILABLE'):return None
    return dict(value)


def project_menu_snapshot(value):
    keys={'phase','menu','primary','sameWindow','focus'}
    if type(value) is not dict or set(value) not in (keys, keys | {'issue'}):return None
    if any(type(v) is not str for v in value.values()):return None
    if value['phase']!='AFTER_MENU_RETURN_BEFORE_TRAVERSAL':return None
    menu,primary,window,focus=value['menu'],value['primary'],value['sameWindow'],value['focus']
    if menu not in ('ONE','ZERO','MULTIPLE','UNAVAILABLE'):return None
    if menu!='ONE':
        if any(value[k]!='NOT_SAMPLED' for k in ('primary','sameWindow','focus')):return None
    elif primary not in ('ONE','ZERO','MULTIPLE'):return None
    elif primary!='ONE':
        if window!='NOT_SAMPLED' or focus!='NOT_SAMPLED':return None
    elif window not in ('MATCHED','NOT_MATCHED') or focus not in ('FOCUSED','NOT_FOCUSED'):return None
    if 'issue' in value:
        issue=value['issue']
        multiple={'MANAGE_DISTINCT','MANAGE_DUPLICATE_NODE','MANAGE_DOCUMENT','MANAGE_WINDOW_UNMATCHED',
                  'MENU_PARENT_UNAVAILABLE','MENU_DUPLICATE_NODE','MENU_DUPLICATE_CHANGED','MENU_NON_CHAIN',
                  'PRIMARY_PARENT_UNAVAILABLE','PRIMARY_DOCUMENT','PRIMARY_OUTSIDE_CHAIN'}
        if not ((menu=='MULTIPLE' and issue in multiple) or
                (menu=='UNAVAILABLE' and issue=='GEOMETRY_UNAVAILABLE') or
                (menu=='ONE' and primary=='MULTIPLE' and issue=='PRIMARY_MULTIPLE') or
                (menu=='ONE' and primary=='ONE' and window=='NOT_MATCHED' and issue=='PRIMARY_WINDOW_UNMATCHED')):return None
    return dict(value)


def public_driver(result):
    """Project only bounded fixed labels; extension IDs and private paths stay local."""
    if not isinstance(result, dict) or result.get('schema') != 'kar17-chrome-journey-v1':
        return {'outcome': 'INCOMPLETE', 'stage': 'PREFLIGHT', 'reason': 'DRIVER_RECEIPT_UNAVAILABLE'}
    stage = result.get('stage')
    if stage not in STAGES:
        return {'outcome': 'INCOMPLETE', 'stage': 'PREFLIGHT', 'reason': 'DRIVER_RECEIPT_UNAVAILABLE'}
    allowed = {'browserAccessibility': 'OWNED_APPLICATION_OBSERVED',
               'nativeFolderChooser': 'SAME_CHROME_X11_TRANSIENT_OBSERVED',
               'nativeFolderResult': 'CHROME_PARENT_FOREGROUND_OBSERVED',
               'packageChannel': 'DEVELOPER_LOAD_UNPACKED', 'initialPreview': 'EMPTY_OBSERVED',
               'firstEscape': 'LISTING_CONTEXT_OBSERVED', 'keyboardOpen': 'NAMED_ACTION_AND_POPUP_OBSERVED',
               'readFocus': 'NAMED_FOCUS_OBSERVED', 'readEnter': 'NATIVE_DISPATCH_RETURNED',
               'preview': 'SYNTHETIC_PROVENANCE_FIELDS_OBSERVED',
               'secondEscape': 'LISTING_CONTEXT_OBSERVED'}
    keyboard_progress=project_keyboard_progress(result,stage)
    base=('browserAccessibility','nativeFolderChooser','nativeFolderResult','packageChannel')
    base_ok=all(result.get(k)==allowed[k] for k in base)
    unpinned=keyboard_progress is not None and base_ok
    pinned=(base_ok and not any(k in result for k in ('keyboardMethod','keyboardProgress',*POINTER_FACTS))
            and result.get('toolbarSetup')=='DETAILS_PIN_OBSERVED' and result.get('toolbarPinAfter')=='CHECKED'
            and (result.get('toolbarPinBefore')=='CHECKED' or (result.get('toolbarPinBefore')=='UNCHECKED'
                 and result.get('toolbarPinAction')=='NATIVE_DISPATCH_RETURNED')))
    output = {'outcome': 'INCOMPLETE', 'stage': stage}
    for key, value in allowed.items():
        legacy_stage=(stage in ('FIRST_TOOLBAR_OPEN','KEYBOARD_REOPEN_AND_READ','COMPLETE') if key in ('initialPreview','firstEscape')
                      else stage in ('KEYBOARD_REOPEN_AND_READ','COMPLETE'))
        if result.get(key)==value and (key in base or unpinned or (pinned and legacy_stage)):
            output[key]=value
    if unpinned:
        output['keyboardMethod']='UNPINNED_EXTENSIONS_MENU';output['keyboardProgress']=keyboard_progress
        probe=project_read_probe(result,keyboard_progress,stage)
        if probe is not None:output['readSampleProbe']=probe
        read_focus=project_read_focus(result.get('readFocusDiagnostic'),keyboard_progress,stage)
        if read_focus is not None:output['readFocusDiagnostic']=read_focus
        traversal=project_keyboard_traversal(result.get('keyboardTraversal'),keyboard_progress)
        if traversal is not None:
            output['keyboardTraversal']=traversal
            event=result.get('keyboardFocusEvent')
            focus=project_keyboard_focus(result.get('keyboardFocusMatch'),traversal,event)
            if type(event) is str and event in ('LISTENER_UNAVAILABLE','PREARM_UNAVAILABLE','ARMED_NO_TARGET','TARGET_OBSERVED',
                    'COMPETING_FOCUS_UNQUALIFIED','LISTING_EVENT_QUALIFIED','FOREIGN_OR_UNKNOWN',
                    'OVERRUN','CONFLICT','CLEANUP_UNCONFIRMED'):
                if event!='LISTING_EVENT_QUALIFIED' or focus=='LISTING_EVENT': output['keyboardFocusEvent']=event
            if focus is not None:
                output['keyboardFocusMatch']=focus
                issue=result.get('keyboardFocusConflict')
                if focus=='CONFLICT' and type(issue) is str and issue in ('PRIMARY_ANCESTRY_MISMATCH','OTHER_FOCUS_PATH_UNAVAILABLE','OTHER_FOCUS_DOCUMENT','OTHER_FOCUS_SAME_MENU','OTHER_FOCUS_OUTSIDE_MENU','ALIAS_PATH_CHANGED','PRIMARY_DOCUMENT','PRIMARY_WINDOW_MISMATCH'):
                    output['keyboardFocusConflict']=issue
    if unpinned and len(keyboard_progress)>=11 and stage in ('KEYBOARD_REOPEN_AND_READ','COMPLETE'):
        for source,target in (('keyboardPreviewObservation','keyboardPreviewObservation'),('keyboardPreviewBefore','keyboardPreviewBefore')):
            observation=project_preview_observation(result.get(source))
            if observation is not None:output[target]=observation
        for source in ('keyboardExcerptObservation','keyboardExcerptEvidence'):
            excerpt=project_excerpt_observation(result.get(source))
            if excerpt is not None:output[source]=excerpt
        cumulative=result.get('keyboardPreviewCumulative');fields={'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
        if type(cumulative) is dict and set(cumulative)==fields and all(type(v) is str and v in ('OBSERVED','NOT_OBSERVED') for v in cumulative.values()):output['keyboardPreviewCumulative']=dict(cumulative)
        if result.get('keyboardPreviewReady')=='READY_OBSERVED':output['keyboardPreviewReady']='READY_OBSERVED'
        scroll=result.get('keyboardScrollEvidence')
        if type(scroll) is dict and set(scroll)=={'dispatch','binding','focus'} and scroll.get('dispatch')=='RETURNED' and scroll.get('binding')=='MATCHED' and scroll.get('focus') in ('SAME_SHOWING','SAME_NOT_SHOWING'):output['keyboardScrollEvidence']=dict(scroll)
        if keyboard_preview_qualified(result):output['keyboardPreviewMode']=result['keyboardPreviewMode']
    pointer_keys=list(POINTER_FACTS)
    pointer_allowed=not any(k in result for k in ('keyboardMethod','keyboardProgress',*KEYBOARD_READ_FIELDS,'toolbarSetup','toolbarPinBefore','toolbarPinAction','toolbarPinAfter'))
    if pointer_allowed and stage in ('FIRST_TOOLBAR_OPEN','POINTER_READ_PREVIEW','COMPLETE'):
        for index,key in enumerate(pointer_keys):
            if stage=='FIRST_TOOLBAR_OPEN' and index>=3:break
            if result.get(key)!=POINTER_FACTS[key]:break
            output[key]=POINTER_FACTS[key]
    if result.get('outcome') == 'READ_PREVIEW_OBSERVED' and stage == 'COMPLETE' and all(output.get(k) == v for k, v in allowed.items()) and result.get('toolbarSetup')=='DETAILS_PIN_OBSERVED' and result.get('toolbarPinBefore') in ('CHECKED','UNCHECKED') and result.get('toolbarPinAfter')=='CHECKED' and (result.get('toolbarPinBefore')=='CHECKED' or result.get('toolbarPinAction')=='NATIVE_DISPATCH_RETURNED'):
        output['outcome'] = 'READ_PREVIEW_OBSERVED'
    elif (result.get('outcome')=='MENU_KEYBOARD_READ_PREVIEW_OBSERVED' and stage=='COMPLETE'
          and result.get('keyboardRoute')=='EXTENSIONS_MENU_TWICE'
          and output.get('keyboardProgress')==list(KEYBOARD_PROGRESS)
          and all(output.get(k)==v for k,v in allowed.items())
          and not any(k in result for k in POINTER_FACTS)):
        output['outcome']='MENU_KEYBOARD_READ_PREVIEW_OBSERVED'
        output['keyboardRoute']='EXTENSIONS_MENU_TWICE'
    elif (result.get('outcome')=='POINTER_READ_PREVIEW_OBSERVED' and stage=='COMPLETE'
          and all(output.get(k)==v for k,v in POINTER_FACTS.items())
          and all(output.get(k)==allowed[k] for k in ('browserAccessibility','nativeFolderChooser','nativeFolderResult','packageChannel'))
          and exact_excerpt_evidence(result)
          and scroll_evidence_ok(result)
          and not any(k in result for k in ('keyboardOpen','readFocus','readEnter','firstEscape','secondEscape'))):
        output['outcome']='POINTER_READ_PREVIEW_OBSERVED'
    else:
        reason = result.get('reason')
        output['reason'] = reason if reason in REASONS else 'DRIVER_RECEIPT_UNAVAILABLE'
    pin_before=result.get('toolbarPinBefore')
    pin_action=result.get('toolbarPinAction')
    pin_after=result.get('toolbarPinAfter')
    if (not any(k in result for k in ('keyboardMethod','keyboardProgress',*POINTER_FACTS))
            and stage in ('LOAD_UNPACKED','OWNED_LISTING','FIRST_TOOLBAR_OPEN','KEYBOARD_REOPEN_AND_READ','COMPLETE') and pin_before in ('CHECKED','UNCHECKED')):
        output['toolbarPinBefore']=pin_before
        if pin_before=='UNCHECKED' and pin_action=='NATIVE_DISPATCH_RETURNED':output['toolbarPinAction']=pin_action
        if pin_after=='CHECKED' and (pin_before=='CHECKED' or pin_action=='NATIVE_DISPATCH_RETURNED'):
            output['toolbarPinAfter']='CHECKED'
            if result.get('toolbarSetup')=='DETAILS_PIN_OBSERVED':output['toolbarSetup']='DETAILS_PIN_OBSERVED'
    if (unpinned and stage in ('KEYBOARD_REOPEN_AND_READ','COMPLETE') and result.get('keyboardRoute')=='EXTENSIONS_MENU_TWICE'
            and output.get('keyboardOpen')=='NAMED_ACTION_AND_POPUP_OBSERVED' and output.get('firstEscape')=='LISTING_CONTEXT_OBSERVED'):
        output['keyboardRoute']='EXTENSIONS_MENU_TWICE'
    if stage in ('POINTER_READ_PREVIEW','COMPLETE') and output.get('pointerRead')=='OWNED_READ_CLICK_RETURNED':
        if result.get('previewReady')=='READY_OBSERVED':output['previewReady']='READY_OBSERVED'
        excerpt=project_excerpt_observation(result.get('excerptObservation'))
        if excerpt is not None:output['excerptObservation']=excerpt
        if exact_excerpt_evidence(result):
            output['excerptEvidence']='PARAGRAPH_EXACT_MATCH'
            output['excerptMatchObservation']=project_excerpt_observation(result.get('excerptMatchObservation'))
        scope=result.get('keyScope')
        if (type(scope) is dict and set(scope)=={'phase','result'} and type(scope['phase']) is str and type(scope['result']) is str
                and scope['phase'] in ('FOCUS','OWNER','POPUP','LISTING','GEOMETRY','REBIND','COMPLETE')
                and scope['result'] in ('CHECKING','UNAVAILABLE','CHANGED','TIMEOUT','MATCHED')
                and ((scope['phase']=='COMPLETE') == (scope['result']=='MATCHED'))):
            output['keyScope']=dict(scope)
        if result.get('previewKeyScroll')=='NATIVE_PAGE_DOWN_RETURNED':
            output['previewKeyScroll']='NATIVE_PAGE_DOWN_RETURNED'
            binding=result.get('postKeyBinding');focus=result.get('postKeyFocus')
            if ((binding=='MATCHED' and focus in ('SAME_SHOWING','SAME_NOT_SHOWING','UNAVAILABLE','DIFFERENT','AMBIGUOUS'))
                    or (binding in ('UNAVAILABLE','CHANGED') and focus=='NOT_SAMPLED')):
                output['postKeyBinding']=binding;output['postKeyFocus']=focus
                if (stage=='POINTER_READ_PREVIEW' and result.get('outcome')=='INCOMPLETE'
                        and result.get('reason')=='POST_KEY_BINDING_CHANGED' and binding=='CHANGED'
                        and focus=='NOT_SAMPLED' and output.get('keyScope')=={'phase':'COMPLETE','result':'MATCHED'}):
                    drift=project_post_key_drift(result.get('postKeyDrift'))
                    if drift is not None:output['postKeyDrift']=drift
        attempt=result.get('previewScrollAttempt');phase=result.get('previewScrollPhase')
        if type(attempt) is int and 1<=attempt<=4 and phase in ('TARGET_BINDING','GEOMETRY','HIT_TEST','MOVE_ATTEMPTED','MOVE_RETURNED','POSITION_INITIAL','POSITION_WAIT','POINTER_POSITION','DISPATCH_ATTEMPTED','DISPATCH_RETURNED','KEY_FOCUS_BINDING','KEY_DISPATCH_ATTEMPTED','KEY_DISPATCH_RETURNED','POST_KEY_BINDING','MOVEMENT_OBSERVATION','POST_OBSERVATION'):
            output['previewScrollAttempt']=attempt;output['previewScrollPhase']=phase
            if result.get('previewPointer') in ('ALREADY_AT_TARGET','MOVED_TO_TARGET'):
                output['previewPointer']=result['previewPointer']
            if result.get('previewScrollFailure') in ('NATIVE_TIMEOUT','NATIVE_OS_ERROR','NATIVE_COMMAND_UNAVAILABLE','POSITION_UNAVAILABLE','POSITION_NOT_CONFIRMED','KEY_FOCUS_UNAVAILABLE'):
                output['previewScrollFailure']=result['previewScrollFailure']
            movement=result.get('previewScrollMovement')
            if (type(movement) is list and 0<len(movement)<=4 and len(movement)<=attempt
                    and all(type(item) is str and item in ('MOVED','UNCHANGED','UNAVAILABLE') for item in movement)
                    and result.get('previewScroll') in ('NATIVE_STEP_RETURNED','NATIVE_KEY_STEP_RETURNED')):
                output['previewScrollMovement']=list(movement)
            methods=result.get('previewScrollMethods')
            if (type(methods) is list and 0<len(methods)<=4 and len(methods)<=attempt
                    and all(type(item) is str and item in ('POINTER_WHEEL','FOCUSED_PAGE_DOWN') for item in methods)
                    and methods.count('FOCUSED_PAGE_DOWN')<=1):
                output['previewScrollMethods']=list(methods)
        for key in ('excerptBeforeScroll','excerptAfterScroll'):
            item=project_excerpt_observation(result.get(key))
            if item is not None and type(attempt) is int and 1<=attempt<=4:output[key]=item
    preview_observation=project_preview_observation(result.get('previewObservation'))
    if stage in ('POINTER_READ_PREVIEW','COMPLETE') and output.get('pointerRead')=='OWNED_READ_CLICK_RETURNED' and preview_observation is not None:
        output['previewObservation']=preview_observation
        before=project_preview_observation(result.get('previewBeforeScroll'))
        after=project_preview_observation(result.get('previewAfterScroll'))
        scroll=result.get('previewScroll')
        if before is not None and before['binding']=='MATCHED' and before['status']=='READY' and scroll in ('BOUND_STEP_UNAVAILABLE','NATIVE_STEP_RETURNED','NATIVE_KEY_STEP_RETURNED'):
            output['previewBeforeScroll']=before;output['previewScroll']=scroll
            if scroll in ('NATIVE_STEP_RETURNED','NATIVE_KEY_STEP_RETURNED') and after is not None:
                output['previewAfterScroll']=after
                cumulative=result.get('previewCumulative')
                fields={'title','excerpt','listingUrl','source','employer','readAtLabel','timestamp'}
                if type(cumulative) is dict and set(cumulative)==fields and all(type(v) is str and v in ('OBSERVED','NOT_OBSERVED') for v in cumulative.values()):
                    output['previewCumulative']=dict(cumulative)
    popup_observation=project_popup_observation(result.get('popupObservation'))
    if stage in ('FIRST_TOOLBAR_OPEN','POINTER_READ_PREVIEW','COMPLETE') and output.get('pointerMenuPrimary')=='OWNED_MENU_PRIMARY_CLICK_RETURNED' and popup_observation is not None:
        output['popupObservation']=popup_observation
    folder_step=result.get('folderStep')
    if (stage in ('LOAD_UNPACKED','OWNED_LISTING','FIRST_TOOLBAR_OPEN','POINTER_READ_PREVIEW','KEYBOARD_REOPEN_AND_READ','COMPLETE')
            and output.get('nativeFolderChooser')=='SAME_CHROME_X11_TRANSIENT_OBSERVED'
            and folder_step in ('CHOOSER_BOUND','LOCATION_ATTEMPTED','LOCATION_RETURNED','SELECT_ATTEMPTED','SELECT_RETURNED','TEXT_ATTEMPTED','TEXT_RETURNED','RETURN_ATTEMPTED','RETURN_RETURNED','PARENT_WAIT','PARENT_CONFIRMED')
            and (folder_step!='PARENT_CONFIRMED' or output.get('nativeFolderResult')=='CHROME_PARENT_FOREGROUND_OBSERVED')):
        output['folderStep']=folder_step
    snapshot = project_menu_snapshot(result.get('menuSnapshot'))
    if stage in ('FIRST_TOOLBAR_OPEN', 'KEYBOARD_REOPEN_AND_READ', 'POINTER_READ_PREVIEW', 'COMPLETE') and snapshot is not None:
        output['menuSnapshot'] = snapshot
    if stage in ('LOAD_UNPACKED','OWNED_LISTING','FIRST_TOOLBAR_OPEN','POINTER_READ_PREVIEW','KEYBOARD_REOPEN_AND_READ','COMPLETE') and result.get('installIdObservation') == 'PROFILE_PATH_ID_OBSERVED':
        output['installIdObservation'] = 'PROFILE_PATH_ID_OBSERVED'
    toolbar_step = result.get('toolbarStep')
    if (stage in ('FIRST_TOOLBAR_OPEN', 'KEYBOARD_REOPEN_AND_READ', 'POINTER_READ_PREVIEW', 'COMPLETE')
            and toolbar_step in ('TOOLBAR_ENTRY_FOCUS', 'EXTENSIONS_MENU_ACTION_FOCUS',
                                 'POPUP_DOCUMENT_BINDING', 'POPUP_READ_FOCUS')):
        output['toolbarStep'] = toolbar_step
    for key in ('popupNativeWidth', 'popupNativeHeight'):
        value = result.get(key)
        if type(value) is int and 0 < value <= 8192:
            output[key] = value
    return output


def startup_log_code(line):
    # The stock setuid helper writes this fixed prefix without the Chrome log header.
    if line.startswith(b'Failed to move to new namespace: '):
        return 'SANDBOX_NAMESPACE_ERROR'
    match = CHROME_LOG_LINE.fullmatch(line)
    if match:
        for prefix, code in STARTUP_MESSAGES.get(match[1], ()):
            if match[2].startswith(prefix):
                return code
    return None


def collect_startup_log(pipe, stop, observed):
    pending = b''
    skipped = False
    try:
        while not stop.is_set():
            if not select.select([pipe], [], [], .2)[0]:
                continue
            chunk = os.read(pipe.fileno(), MAX_LOG_LINE)
            if not chunk:
                observed['read'] = True
                return
            observed['read'] = True
            lines = (pending + chunk).split(b'\n')
            pending = lines.pop()
            for line in lines:
                if not skipped and len(line) <= MAX_LOG_LINE:
                    code = startup_log_code(line)
                    if code is not None:
                        observed['codes'].add(code)
                skipped = False
            if len(pending) > MAX_LOG_LINE:
                pending = b''
                skipped = True
    except (OSError, ValueError):
        observed['error'] = True


def start(command, env, *, capture_stderr=False):
    child = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE if capture_stderr else subprocess.DEVNULL, close_fds=True)
    try:
        pidfd = os.pidfd_open(child.pid)
    except OSError:
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            raise Stop('OWNED_PROCESS_CUSTODY_UNKNOWN')
        raise Stop('OWNED_PROCESS_UNAVAILABLE')
    return child, pidfd


def stop_owned(child, pidfd):
    if child.poll() is None:
        signal.pidfd_send_signal(pidfd, signal.SIGTERM)
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        signal.pidfd_send_signal(pidfd, signal.SIGKILL)
        child.wait(timeout=3)
    os.close(pidfd)


def main():
    print('KAR17_STAGE:PYTHON_START', flush=True)
    facts = {'schema': 'kar17-chrome-session-v1', 'outcome': 'INCOMPLETE', 'stage': 'PREFLIGHT',
             'cleanup': 'UNKNOWN', 'outerFamily': 'UNMEASURED'}
    children = {}
    root = None
    startup_thread = None
    startup_stop = threading.Event()
    startup_log = {'read': False, 'error': False, 'codes': set()}
    try:
        scope = Path(os.environ['KAR17_SCOPE_DIR'])
        uid, gid = os.geteuid(), os.getegid()
        need(uid > 0 and uid == int(os.environ['KAR17_BROWSER_UID']) and gid == int(os.environ['KAR17_BROWSER_GID'])
             and not (set(os.getgroups()) - {gid}), 'ACCOUNT_UNAVAILABLE')
        need(re.fullmatch(r'/run/kar17-hosted-[0-9a-f]{32}', str(scope)) is not None, 'SCOPE_UNAVAILABLE')
        need(bool(os.environ.get('DBUS_SESSION_BUS_ADDRESS')), 'DBUS_UNAVAILABLE')
        env = dict(os.environ)
        self_fd = os.pidfd_open(os.getpid())
        os.close(self_fd)
        links = json.loads(direct(['/usr/sbin/ip', '-j', 'link', 'show'], env=env))
        addresses = json.loads(direct(['/usr/sbin/ip', '-j', 'address', 'show', 'dev', 'lo'], env=env))
        r4 = json.loads(direct(['/usr/sbin/ip', '-j', '-4', 'route', 'show', 'table', 'all'], env=env))
        r6 = json.loads(direct(['/usr/sbin/ip', '-j', '-6', 'route', 'show', 'table', 'all'], env=env))
        need(loopback_only(links, addresses, r4, r6) and not Path('/run/docker.sock').exists()
             and not Path('/var/run/docker.sock').exists(), 'NETWORK_SCOPE_UNAVAILABLE')
        facts.update(network='LOOPBACK_ONLY', dockerSocket='HIDDEN')
        home, extension = scope / 'browser-home', scope / 'extension'
        for path in (home, extension):
            item = path.lstat()
            need(stat.S_ISDIR(item.st_mode) and item.st_uid == uid and os.path.realpath(path) == str(path), 'SCOPE_UNAVAILABLE')
        auth, profile = home / 'Xauthority', home / 'profile'
        profile.mkdir(mode=0o700)
        manifest_path = extension / 'manifest.json'
        with os.fdopen(os.open(manifest_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as leaf:
            item = os.fstat(leaf.fileno())
            need(stat.S_ISREG(item.st_mode) and item.st_uid == uid and item.st_nlink == 1
                 and 0 < item.st_size <= 16384, 'MANIFEST_UNAVAILABLE')
            manifest = leaf.read(16385)
        need(len(manifest) == item.st_size and native_host_absent(manifest, [
            Path('/etc/opt/chrome/native-messaging-hosts'),
            Path('/opt/google/chrome/native-messaging-hosts'),
            home / '.config/google-chrome/NativeMessagingHosts', profile / 'NativeMessagingHosts',
        ]), 'HOST_ABSENCE_UNAVAILABLE')
        facts.update(hostAbsent='SCOPED_DISCOVERY_EMPTY', nativeMessaging='NOT_REQUESTED')
        cookie = secrets.token_hex(16)
        old = os.umask(0o077)
        try:
            direct(['/usr/bin/xauth', '-f', str(auth)], env=env,
                   input_bytes=('add ' + DISPLAY + ' . ' + cookie + '\n').encode())
        finally:
            os.umask(old)
        need(stat.S_IMODE(auth.stat().st_mode) == 0o600 and auth.stat().st_uid == uid, 'XAUTH_UNAVAILABLE')
        env.update(DISPLAY=DISPLAY, XAUTHORITY=str(auth), HOME=str(home))
        children['xvfb'] = start(['/usr/bin/Xvfb', DISPLAY, '-screen', '0', '1280x800x24', '-nolisten', 'tcp', '-auth', str(auth)], env)
        deadline = time.monotonic() + 10
        while True:
            try:
                direct(['/usr/bin/xdpyinfo'], env=env, timeout=1)
                break
            except (Stop, subprocess.TimeoutExpired):
                need(time.monotonic() < deadline and children['xvfb'][0].poll() is None, 'DISPLAY_UNAVAILABLE')
                time.sleep(.1)
        children['wm'] = start(['/usr/bin/openbox'], env)
        children['relay'] = start(['/usr/bin/python3', '-B', str(scope / 'relay.py'), 'browser'], env)
        deadline = time.monotonic() + 10
        while True:
            need(children['relay'][0].poll() is None and time.monotonic() < deadline, 'RELAY_LISTENER_UNAVAILABLE')
            try:
                if owned_loopback_listener(children['relay'][0].pid, 18669):
                    break
            except (OSError, ValueError, IndexError):
                pass
            time.sleep(.1)
        run_evidence(scope, env)
        facts['fixture'] = 'STOCK_HTML_MATCHED_IN_BROWSER_NAMESPACE'
        children['chrome'] = start([CHROME, '--user-data-dir=' + str(profile), '--force-renderer-accessibility',
                                    '--no-first-run', '--ui-toolkit=gtk', '--gtk-version=4',
                                    'http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1'],
                                   {**env, 'ACCESSIBILITY_ENABLED': '1'}, capture_stderr=True)
        facts['accessibilityActivation'] = 'CHROME_AURALINUX_ENV_ENABLED'
        facts['startupMode'] = 'FIRST_RUN_FLOW_SUPPRESSED'
        facts['nativeToolkit'] = 'GTK4_REQUESTED'
        root = children['chrome'][0]
        startup_thread = threading.Thread(target=collect_startup_log, args=(root.stderr, startup_stop, startup_log), daemon=True)
        try:
            startup_thread.start()
        except RuntimeError as exc:
            raise Stop('STARTUP_LOG_CAPTURE_UNAVAILABLE') from exc
        deadline = time.monotonic() + 20
        while True:
            need(root.poll() is None, 'CHROME_PROCESS_EXITED')
            need(time.monotonic() < deadline, 'CHROME_START_UNAVAILABLE')
            try:
                if os.readlink('/proc/' + str(root.pid) + '/exe') == CHROME:
                    break
            except PermissionError:
                # The outer root observer must bind the live direct child before input.
                break
            except OSError:
                pass
            time.sleep(.2)
        facts.update(chrome='OWNED_PROCESS_OBSERVED', accessibility='FORCE_RENDERER_ACCESSIBILITY')
        descriptor = {'chromePid': root.pid, 'profileDir': str(profile), 'extensionDir': str(extension),
                      'display': DISPLAY, 'xauthority': str(auth)}
        descriptor_path = home / 'driver-scope.json'
        fd = os.open(descriptor_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(descriptor, stream, separators=(',', ':'))
        deadline = time.monotonic() + 20
        while not outer_attested(scope, int(os.environ['KAR17_HOST_UID']), gid):
            need(root.poll() is None, 'CHROME_PROCESS_EXITED')
            if time.monotonic() >= deadline:
                facts['startupSurface'] = observe_chrome_startup(scope, descriptor_path, env)
                raise Stop('OUTER_SCOPE_ATTESTATION_UNAVAILABLE')
            time.sleep(.1)
        facts.update(outerBinding='OWNER_SCOPE_VERIFIED', renderer='HOST_NESTED_PID_SECCOMP_2')
        facts['stage'] = 'JOURNEY'
        driver = subprocess.run(['/usr/bin/python3', '-B', str(scope / 'chrome-journey.py'), str(descriptor_path)],
                                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=100, check=False)
        need(len(driver.stdout) <= 8192 and driver.returncode in (0, 1), 'DRIVER_RECEIPT_UNAVAILABLE')
        projected = public_driver(json.loads(driver.stdout))
        if ((driver.returncode == 0) != (projected['outcome'] in ('READ_PREVIEW_OBSERVED','POINTER_READ_PREVIEW_OBSERVED','MENU_KEYBOARD_READ_PREVIEW_OBSERVED'))):
            projected = {'outcome': 'INCOMPLETE', 'stage': 'PREFLIGHT', 'reason': 'DRIVER_RECEIPT_UNAVAILABLE'}
        facts['journey'] = projected
        request = home / 'post-attestation-request'
        fd = os.open(request, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(b'POST_DRIVER\n')
        deadline = time.monotonic() + 20
        while not outer_attested(scope, int(os.environ['KAR17_HOST_UID']), gid, 'post'):
            need(root.poll() is None, 'CHROME_PROCESS_EXITED')
            need(time.monotonic() < deadline, 'RENDERER_RECHECK_UNAVAILABLE')
            time.sleep(.1)
        facts['rendererAfter'] = 'HOST_NESTED_PID_SECCOMP_2'
        need(projected['outcome'] in ('READ_PREVIEW_OBSERVED','POINTER_READ_PREVIEW_OBSERVED','MENU_KEYBOARD_READ_PREVIEW_OBSERVED'), 'JOURNEY_INCOMPLETE')
        facts['stage'] = 'HANDOFF'
        facts['outcome'] = 'JOURNEY_OBSERVED_CLEANUP_PENDING'
    except Stop as exc:
        facts['reason'] = str(exc)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        facts['reason'] = 'SESSION_UNAVAILABLE'
    finally:
        closed = facts.get('reason') != 'OWNED_PROCESS_CUSTODY_UNKNOWN'
        for role in reversed(ROLES):
            if role in children:
                try:
                    stop_owned(*children[role])
                except (OSError, subprocess.SubprocessError):
                    closed = False
        facts['cleanup'] = 'DIRECT_CHILDREN_JOINED' if closed else 'UNKNOWN'
        if startup_thread is not None:
            startup_stop.set()
            if startup_thread.ident is not None:
                startup_thread.join(timeout=1)
            if startup_thread.is_alive():
                facts['startupLog'] = 'OBSERVATION_UNAVAILABLE'
            else:
                root.stderr.close()
                if startup_log['error']:
                    facts['startupLog'] = 'OBSERVATION_UNAVAILABLE'
                else:
                    facts['startupLog'] = ('ALLOWLISTED_CODE_OBSERVED' if startup_log['codes'] else
                                           'NO_ALLOWLISTED_CODE_OBSERVED' if startup_log['read'] else
                                           'OBSERVATION_UNAVAILABLE')
                    if startup_log['codes']:
                        facts['startupLogCodes'] = sorted(startup_log['codes'])
    print(json.dumps(facts, sort_keys=True, separators=(',', ':')))
    return 0 if facts['outcome'] == 'JOURNEY_OBSERVED_CLEANUP_PENDING' and facts['cleanup'] == 'DIRECT_CHILDREN_JOINED' else 1


if __name__ == '__main__':
    sys.exit(main())
