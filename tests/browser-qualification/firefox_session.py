"""Draft owned Firefox session. Outer cgroup and package custody remain mandatory."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import signal
import tempfile
import secrets
import stat
import subprocess
import sys
import time

def startup_marker(name, content):
    scope=os.environ.get('BROWSER_QUALIFICATION_SCOPE_DIR','')
    if re.fullmatch(r'/run/browser-scope-[0-9a-f]{32}',scope) is None:
        raise ValueError('scope')
    if (name,content) not in (('firefox-python-entered',b'PYTHON_ENTERED\n'),
                              ('firefox-receipt-written',b'RECEIPT_WRITTEN\n')):
        raise ValueError('marker')
    home=Path(scope)/'browser-home';info=home.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o700:
        raise ValueError('home')
    fd=os.open(home/name,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as stream:
        stream.write(content);stream.flush();item=os.fstat(stream.fileno())
        if not (stat.S_ISREG(item.st_mode) and item.st_uid==os.geteuid() and item.st_nlink==1
                and stat.S_IMODE(item.st_mode)==0o600 and item.st_size==len(content)):
            raise ValueError('marker')

if __name__=='__main__':startup_marker('firefox-python-entered',b'PYTHON_ENTERED\n')
import browser_common as common
import firefox_identity as identity
import firefox_panel_inspection as inspection

LISTING = 'http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1'
DISPLAY = ':83'
STAGES = {'PREFLIGHT','TEMPORARY_INSTALL','OWNED_LISTING','FIRST_TOOLBAR_OPEN','POINTER_READ','KEYBOARD_REOPEN_AND_READ','COMPLETE'}
FACTS = {'packageChannel':'ABOUT_DEBUGGING_TEMPORARY_XPI','initialPreview':'EMPTY_OBSERVED',
         'firstEscape':'LISTING_CONTEXT_OBSERVED','keyboardOpen':'NAMED_ACTION_AND_POPUP_OBSERVED',
         'readFocus':'NAMED_FOCUS_OBSERVED','readEnter':'NATIVE_DISPATCH_RETURNED',
         'preview':'SYNTHETIC_PROVENANCE_FIELDS_OBSERVED','secondEscape':'LISTING_CONTEXT_OBSERVED'}
REASONS = {'NONROOT_SCOPE_UNAVAILABLE','SCOPED_FILE_UNAVAILABLE','SCOPE_UNAVAILABLE','DISPLAY_SCOPE_UNAVAILABLE',
    'XPI_UNAVAILABLE','FIREFOX_IDENTITY_UNAVAILABLE','FIREFOX_IDENTITY_CHANGED','NATIVE_INPUT_UNAVAILABLE',
    'FOREGROUND_FIREFOX_UNAVAILABLE','FOREGROUND_FIREFOX_CHANGED','JOURNEY_DEADLINE','ACCESSIBILITY_TREE_UNAVAILABLE',
    'ACCESSIBILITY_BUS_UNAVAILABLE','FIREFOX_ACCESSIBILITY_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE',
    'NATIVE_GEOMETRY_UNAVAILABLE','NAMED_KEY_FOCUS_UNAVAILABLE','NAMED_ACTION_BINDING_UNAVAILABLE',
    'POPUP_DOCUMENT_FOCUS_UNAVAILABLE','ADDRESS_BAR_FOCUS_UNAVAILABLE','ADDRESS_FOCUS_MISSING','ADDRESS_FOCUS_DUPLICATE','ADDRESS_TARGET_UNAVAILABLE',
    'ADDRESS_FRAME_UNAVAILABLE','ADDRESS_GEOMETRY_UNAVAILABLE','DEBUGGING_DOCUMENT_UNAVAILABLE','DEBUG_INITIAL_MISSING','DEBUG_INITIAL_DUPLICATE','DEBUG_INITIAL_AX_UNAVAILABLE',
    'DEBUG_INITIAL_FRAME_MISMATCH','DEBUG_INITIAL_REPLACED','DEBUG_SELECTED_MISSING',
    'DEBUG_SELECTED_DUPLICATE','DEBUG_SELECTED_AX_UNAVAILABLE','DEBUG_SELECTED_FRAME_MISMATCH','DEBUG_SELECTED_REPLACED',
    'TOOLBAR_BINDING_UNAVAILABLE','NATIVE_CHOOSER_UNAVAILABLE','CHOOSER_PARENT_TITLE_UNAVAILABLE','CHOOSER_NOT_OBSERVED','CHOOSER_OWNERSHIP_UNAVAILABLE',
    'CHOOSER_FOREGROUND_UNAVAILABLE','CHOOSER_PID_UNAVAILABLE','CHOOSER_NATIVE_TITLE_UNAVAILABLE','CHOOSER_NATIVE_TYPE_UNAVAILABLE','CHOOSER_NATIVE_MODAL_UNAVAILABLE','CHOOSER_TRANSIENT_UNAVAILABLE','CHOOSER_AX_DIALOG_UNAVAILABLE','CHOOSER_AX_MODAL_UNAVAILABLE','CHOOSER_GEOMETRY_UNAVAILABLE','POST_CHOOSER_FOREGROUND_UNAVAILABLE','POST_CHOOSER_FOREIGN_WINDOW','POST_CHOOSER_AX_UNAVAILABLE','POST_CHOOSER_DOCUMENT_DUPLICATE','POST_CHOOSER_DOCUMENT_REPLACED','POST_CHOOSER_PARENT_UNAVAILABLE','POST_CHOOSER_DOCUMENT_UNAVAILABLE','POST_CHOOSER_FRAME_UNAVAILABLE','CHOOSER_X_GEOMETRY_UNAVAILABLE','CHOOSER_AX_RECT_UNAVAILABLE','CHOOSER_RECT_MISMATCH','CHOOSER_LOC_BEFORE_NO_FOCUS','CHOOSER_LOC_BEFORE_AMBIGUOUS','CHOOSER_LOC_BEFORE_ROLE','CHOOSER_LOC_BEFORE_STATE','CHOOSER_LOC_BEFORE_WITNESS','CHOOSER_LOC_BEFORE_OWNER','CHOOSER_LOC_BEFORE_GEOMETRY','CHOOSER_LOC_BEFORE_VALUE','CHOOSER_LOC_BEFORE_CHANGED','CHOOSER_LOC_BEFORE_AX','CHOOSER_LOC_AFTER_NO_FOCUS','CHOOSER_LOC_AFTER_AMBIGUOUS','CHOOSER_LOC_AFTER_ROLE','CHOOSER_LOC_AFTER_STATE','CHOOSER_LOC_AFTER_WITNESS','CHOOSER_LOC_AFTER_OWNER','CHOOSER_LOC_AFTER_GEOMETRY','CHOOSER_LOC_AFTER_VALUE','CHOOSER_LOC_AFTER_CHANGED','CHOOSER_LOC_AFTER_AX','CHOOSER_LOC_BEFORE_TEXT','CHOOSER_LOC_BEFORE_COUNT','CHOOSER_LOC_BEFORE_NONEMPTY','CHOOSER_LOC_BEFORE_SELECTION','CHOOSER_LOC_AFTER_TEXT','CHOOSER_LOC_AFTER_COUNT','CHOOSER_LOC_AFTER_READ','CHOOSER_LOC_AFTER_NATIVE_READ_UNAVAILABLE','CHOOSER_LOC_AFTER_RECHECK_TIMEOUT',
    'CHOOSER_CTRL_L_CALL_UNAVAILABLE','CHOOSER_LOCATION_WAIT_CALL_UNAVAILABLE','CHOOSER_LOCATION_RECHECK_CALL_UNAVAILABLE','CHOOSER_SELECT_ALL_CALL_UNAVAILABLE','CHOOSER_SELECTION_CHECK_CALL_UNAVAILABLE','CHOOSER_TYPE_CALL_UNAVAILABLE','CHOOSER_READBACK_CALL_UNAVAILABLE',
    'TEMPORARY_CARD_RECHECK_UNAVAILABLE',
    'CHOOSER_LOCATION_BEFORE_UNAVAILABLE','CHOOSER_LOCATION_AFTER_UNAVAILABLE','TEMPORARY_CARD_UNAVAILABLE',
    'POPUP_PREEXISTING_UNAVAILABLE','PRIMARY_ACTION_UNAVAILABLE','TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE','TOOLBAR_SOURCE_MARKER_UNAVAILABLE',
    'POINTER_HIT_UNAVAILABLE','POINTER_NATIVE_UNAVAILABLE','POINTER_AX_UNAVAILABLE','POINTER_TARGET_UNAVAILABLE','POINTER_SETTLEMENT_TIMEOUT','POINTER_PREVIEW_ONLY',
    'POINTER_XRES_UNAVAILABLE','POINTER_XRES_AMBIGUOUS','POINTER_XRES_FOREIGN','POINTER_XRES_NAMESPACE_UNAVAILABLE','POINTER_XRES_PATH_CHANGED',
    'SUPPORT_INITIAL_UNAVAILABLE','SUPPORT_INITIAL_CONFLICT','SUPPORT_FINAL_UNAVAILABLE','SUPPORT_FINAL_CONFLICT','SUPPORT_FINAL_NO_MATCH',
    'PROFILE_UUID_UNAVAILABLE','PROFILE_UUID_NOT_NEW',
    'OWNED_LISTING_UNAVAILABLE','INITIAL_POPUP_UNAVAILABLE','BROWSER_RETURN_UNAVAILABLE','PREVIEW_FIELDS_UNAVAILABLE',
    'EXPLICIT_LINUX_SCOPE_REQUIRED','DEPENDENCY_UNAVAILABLE','HOSTED_INTERACTION_UNAVAILABLE'}


def need(ok, reason):
    if not ok:
        raise common.Stop(reason)


def unique_pairs(pairs):
    output = {}
    for key, value in pairs:
        if key in output:
            raise ValueError('duplicate')
        output[key] = value
    return output


def read_file(path, uid, mode, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as leaf:
        first = os.fstat(leaf.fileno())
        need(stat.S_ISREG(first.st_mode) and first.st_uid == uid and first.st_nlink == 1
             and stat.S_IMODE(first.st_mode) == mode and 0 < first.st_size <= limit, 'SCOPED_FILE_UNAVAILABLE')
        raw = leaf.read(limit + 1)
        last = os.fstat(leaf.fileno())
        signature = lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
        need(len(raw) == first.st_size and signature(first) == signature(last) == signature(path.lstat()), 'SCOPED_FILE_UNAVAILABLE')
        return raw,signature(first)


def xpi_binding(path, uid):
    raw,signature = read_file(path,uid,0o400,131072)
    need(identity.approved_xpi(raw), 'XPI_UNAVAILABLE')
    return signature,hashlib.sha256(raw).hexdigest()


def host_absent(home):
    paths = (Path('/usr/lib/mozilla/native-messaging-hosts'),Path('/usr/lib64/mozilla/native-messaging-hosts'),
             home / '.mozilla/native-messaging-hosts')
    for path in paths:
        if os.path.realpath(path) != str(path):
            return False
        try:
            info=path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode):
            return False
        entries=list(path.iterdir())
        if len(entries)>256 or any(item.name.casefold().endswith('.json') for item in entries):
            return False
    return True


INSTALL_PROGRESS=('SELECTED_DEBUG_BOUND','CHOOSER_BOUND','XPI_TEXT_EXACT','CHOOSER_RETURN_DISPATCHED',
                  'ORIGINAL_PARENT_FOREGROUND_BOUND','TEMPORARY_CARD_BOUND')

CARD_DIAGNOSTIC_ENUMS = {
    'listPath': {'UNOBSERVED','CLEAN','FOREIGN_ID','ATTRIBUTES_UNAVAILABLE','ANCESTRY_MISMATCH','AMBIGUOUS'},
    'emptyPath': {'UNOBSERVED','CLEAN','FOREIGN_ID','ATTRIBUTES_UNAVAILABLE','ANCESTRY_MISMATCH','AMBIGUOUS'},
    'cardPath': {'UNOBSERVED','CLEAN','FOREIGN_ID','ATTRIBUTES_UNAVAILABLE','ANCESTRY_MISMATCH','AMBIGUOUS'},
    'anchorAttributes': {'UNOBSERVED','AVAILABLE','UNAVAILABLE'},
    'anchorTag': {'UNOBSERVED','UNAVAILABLE','DIV','OTHER'},
    'anchorClass': {'UNOBSERVED','UNAVAILABLE','SOURCE_CLASSES','OTHER'},
    'anchorBranch': {'UNOBSERVED','CLOSED','ATTRIBUTES_UNAVAILABLE','FOREIGN_ID'},
    'wrapper': {'UNOBSERVED','SHOWING','NOT_SHOWING','AMBIGUOUS'},
    'listTopology': {'UNOBSERVED','AMBIGUOUS','DIRECT_SHOWING','DIRECT_NOT_SHOWING','WRAPPED_SHOWING','WRAPPED_NOT_SHOWING'},
    'listMarkerRole': {'UNOBSERVED','UNAVAILABLE','LIST','OTHER'},
    'emptyTopology': {'UNOBSERVED','AMBIGUOUS','DIRECT_SHOWING','DIRECT_NOT_SHOWING','WRAPPED_SHOWING','WRAPPED_NOT_SHOWING'},
    'emptyMarkerRole': {'UNOBSERVED','UNAVAILABLE','PARAGRAPH','TEXT','STATIC','OTHER'},
    'emptyCue': {'UNOBSERVED','AMBIGUOUS','VISIBLE_FIXED'},
    'anchor': {'UNOBSERVED','UNIQUE','AMBIGUOUS'},
    'heading': {'UNOBSERVED','UNIQUE','AMBIGUOUS'},
    'pane': {'UNOBSERVED','QUALIFIED','AMBIGUOUS'},
    'list': {'UNOBSERVED','UNIQUE','AMBIGUOUS'},
    'card': {'UNOBSERVED','UNIQUE','AMBIGUOUS'},
    'extensionId': {'UNOBSERVED','LABEL_ONLY','AMBIGUOUS','MATCH','MISMATCH'},
    'location': {'UNOBSERVED','LABEL_ONLY','AMBIGUOUS','MATCH','MISMATCH'},
    'uuid': {'UNOBSERVED','LABEL_ONLY','AMBIGUOUS','VALID','MISMATCH'},
    'manifest': {'UNOBSERVED','LABEL_ONLY','AMBIGUOUS','VALUE_ASSOCIATED','MATCH','MISMATCH'},
    'installError': {'UNOBSERVED','VISIBLE','AMBIGUOUS'},
}

def project_source_body(value):
    if type(value) is not dict or set(value)!={'condition','bodyMarker','pathStatus','path'}:return None
    conditions={'CHILD_SCAN','CANDIDATE_COUNT','CANDIDATE_VISIBILITY','CANDIDATE_PARENT','CANDIDATE_ORDER','BODY_ATTRIBUTES','WRAPPER_ATTRIBUTES','WRAPPER_NAMED','HOST_TYPE','SLOT_NAME','BODY_CHAIN'}
    if type(value['condition']) is not str or value['condition'] not in conditions:return None
    if type(value['bodyMarker']) is not str or value['bodyMarker'] not in ('UNAVAILABLE','NONE','UNIQUE','MULTIPLE'):return None
    if type(value['pathStatus']) is not str or value['pathStatus'] not in ('UNAVAILABLE','TOO_DEEP','HIDDEN','ANCESTRY_MISMATCH','COMPLETE'):return None
    path=value['path']
    if type(path) is not list or len(path)>8:return None
    if value['pathStatus']!='COMPLETE':return dict(value) if not path and (value['bodyMarker']=='UNIQUE' or value['pathStatus']=='UNAVAILABLE') else None
    if value['bodyMarker']!='UNIQUE' or len(path)<2:return None
    tag_map={'ITEM':'LI','SOURCE_BODY':'DIV','MOZ_CARD':'MOZ_CARD','ARTICLE':'ARTICLE','DETAILS':'DIV','CONTENT':'DIV','SLOT':'SLOT'}
    for index,item in enumerate(path):
        if type(item) is not dict or set(item)!={'tag','role','marker','named','idOther'}:return None
        if type(item['tag']) is not str or item['tag'] not in ('LI','DIV','ARTICLE','MOZ_CARD','SLOT','OTHER'):return None
        if type(item['role']) is not str or item['role'] not in ('LIST_ITEM','PANEL','SECTION','FILLER','ARTICLE','GROUPING','STATIC','TEXT','OTHER'):return None
        if type(item['marker']) is not str or item['marker'] not in (*tag_map,'OTHER'):return None
        if type(item['named']) is not bool or type(item['idOther']) is not bool:return None
        if item['marker'] in tag_map and item['tag']!=tag_map[item['marker']]:return None
        if item['marker']=='ITEM' and index!=0:return None
        if item['marker']=='SOURCE_BODY' and index!=len(path)-1:return None
    if path[0]['marker']!='ITEM' or path[0]['role']!='LIST_ITEM' or path[-1]['marker']!='SOURCE_BODY':return None
    return {'condition':value['condition'],'bodyMarker':value['bodyMarker'],'pathStatus':value['pathStatus'],'path':[dict(item) for item in path]}


def project_card_diagnostic(value):
    if type(value) is not dict or not set(CARD_DIAGNOSTIC_ENUMS)<=set(value) or set(value)-set(CARD_DIAGNOSTIC_ENUMS)-{'sourceCardStep','sourceBody'}:return None
    if any(type(value[key]) is not str or value[key] not in choices for key,choices in CARD_DIAGNOSTIC_ENUMS.items()):return None
    if 'sourceCardStep' in value and (type(value['sourceCardStep']) is not str or value['sourceCardStep'] not in ('ANCHOR_LOOKUP','ANCHOR_TARGET','ANCHOR_ANCESTRY','LIST_LOOKUP','LIST_TARGET','LIST_ANCESTRY','ITEM','BODY','NAME','REMOVE','DETAIL','FIELD_ID','FIELD_LOCATION','FIELD_UUID','FIELD_MANIFEST','IDENTITY')):return None
    if 'sourceBody' in value and (value.get('sourceCardStep')!='BODY' or project_source_body(value['sourceBody']) is None):return None
    if value['list']!='UNIQUE' and value['card']!='UNOBSERVED':return None
    if value['card']!='UNIQUE' and any(value[key]!='UNOBSERVED' for key in ('extensionId','location','uuid','manifest')):return None
    if value['pane']!='UNOBSERVED' and value['heading']!='UNIQUE':return None
    if value['manifest'] in ('MATCH','MISMATCH') and value['uuid']!='VALID':return None
    topology=('wrapper','listTopology','listPath','listMarkerRole','emptyTopology','emptyPath','emptyMarkerRole','emptyCue')
    if value['anchor']!='UNIQUE':
        if any(value[key]!='UNOBSERVED' for key in ('anchorAttributes','anchorTag','anchorClass','anchorBranch',*topology)):return None
    else:
        if value['anchorAttributes'] not in ('AVAILABLE','UNAVAILABLE'):return None
        if value['anchorAttributes']=='UNAVAILABLE' and (value['anchorTag']!='UNOBSERVED' or value['anchorClass']!='UNOBSERVED'):return None
        if value['anchorAttributes']=='AVAILABLE' and (value['anchorTag']=='UNOBSERVED' or value['anchorClass']=='UNOBSERVED'):return None
        if value['anchorTag']!='DIV' and value['anchorBranch']!='UNOBSERVED':return None
        if value['anchorBranch']=='UNOBSERVED' and any(value[key]!='UNOBSERVED' for key in topology):return None
        if value['anchorBranch']!='UNOBSERVED' and (value['anchorAttributes']!='AVAILABLE' or value['anchorTag']!='DIV' or value['anchorClass']!='SOURCE_CLASSES'):return None
    for key,path,role in (('listTopology','listPath','listMarkerRole'),('emptyTopology','emptyPath','emptyMarkerRole')):
        if value[key] in ('UNOBSERVED','AMBIGUOUS'):
            if value[role]!='UNOBSERVED':return None
        elif value[role]=='UNOBSERVED' or value[path] not in ('CLEAN','AMBIGUOUS'):return None
        if value[path] in ('UNOBSERVED','FOREIGN_ID','ATTRIBUTES_UNAVAILABLE','ANCESTRY_MISMATCH') and value[key]!='UNOBSERVED':return None
        if value[key]=='AMBIGUOUS' and value[path]!='AMBIGUOUS':return None
        if value[key]=='WRAPPED_SHOWING' and value['wrapper']!='SHOWING':return None
        if value[key]=='WRAPPED_NOT_SHOWING' and value['wrapper'] not in ('SHOWING','NOT_SHOWING'):return None
    if value['listPath']=='AMBIGUOUS' and value['listTopology'] not in ('UNOBSERVED','AMBIGUOUS') and value['emptyPath']!='AMBIGUOUS':return None
    if value['emptyPath']=='AMBIGUOUS' and value['emptyTopology'] not in ('UNOBSERVED','AMBIGUOUS') and value['listPath']!='AMBIGUOUS':return None
    if value['list']!='UNIQUE' and value['cardPath']!='UNOBSERVED':return None
    if value['card']=='UNIQUE' and value['cardPath']!='CLEAN':return None
    if value['anchor']=='UNIQUE' and value['list']=='UNIQUE' and (value['listPath']!='CLEAN' or value['listTopology']!='DIRECT_SHOWING' or value['listMarkerRole']!='LIST' or value['emptyPath']!='UNOBSERVED'):return None
    if value['emptyCue']!='UNOBSERVED':
        if value['anchor']!='UNIQUE' or value['emptyTopology'] not in ('DIRECT_SHOWING','WRAPPED_SHOWING'):return None
        if value['emptyCue']=='VISIBLE_FIXED' and (value['emptyPath']!='CLEAN' or value['listPath']!='UNOBSERVED' or value['emptyMarkerRole'] not in ('PARAGRAPH','TEXT','STATIC')):return None
        if value['emptyCue']=='AMBIGUOUS' and (value['listPath']!='AMBIGUOUS' or value['emptyPath']!='AMBIGUOUS'):return None
    result=dict(value)
    if 'sourceBody' in result:result['sourceBody']=project_source_body(result['sourceBody'])
    return result


POPUP_STEPS=('EXTENSIONS_FOCUSED','EXTENSIONS_ACTIVATION_RETURNED','PRIMARY_FOCUSED','PRIMARY_ACTIVATION_RETURNED','POPUP_ORIGIN_BOUND','READ_FOCUSED','READ_ACTIVATION_RETURNED','ESCAPE_DISPATCHED')
POINTER_STEPS=('EXTENSIONS_BOUND','EXTENSIONS_CLICK_RETURNED','PRIMARY_BOUND','PRIMARY_CLICK_RETURNED','POPUP_ORIGIN_BOUND','INITIAL_EMPTY_OBSERVED','READ_BOUND','READ_CLICK_RETURNED','PREVIEW_OBSERVED')


def project_pointer_settlement(value,stage,reason,progress):
    # FINISHED includes exceptional exits; this is never a readiness claim.
    if (stage,reason,progress)!=('FIRST_TOOLBAR_OPEN','POINTER_SETTLEMENT_TIMEOUT','EXTENSIONS_CLICK_RETURNED') or type(value) is not dict:return None
    if value=={'phase':'CALL_ENTERED'}:return dict(value)
    if set(value) not in ({'phase','elapsed','span'},{'phase','elapsed','span','primaryStep'}):return None
    if any(type(x) is not str for x in value.values()):return None
    if value['phase'] not in ('PRE_SCOPE_RETURNED','PRIMARY_FINISHED','POST_SCOPE_RETURNED','READY_CHECK_FINISHED'):return None
    buckets=('UNDER_ONE_SECOND','ONE_TO_UNDER_THREE_SECONDS','THREE_SECONDS_OR_MORE')
    if value['elapsed'] not in buckets or value['span'] not in buckets or buckets.index(value['span'])>buckets.index(value['elapsed']):return None
    if 'primaryStep' in value and (value['phase']=='PRE_SCOPE_RETURNED' or value['primaryStep'] not in ('ACTION_LOOKUP','ANCESTRY','SOURCE','STATE','GEOMETRY','AX_NATIVE','COMPLETE')):return None
    if value['phase']=='READY_CHECK_FINISHED' and value.get('primaryStep')!='COMPLETE':return None
    return dict(value)


def project_pointer_gate(value,stage,reason,progress):
    keys={'phase','box','point','mask','topology','xres','reason'}
    if type(value) is not dict or set(value)!=keys or any(type(v) is not str for v in value.values()):return None
    phase=value['phase'];box=value['box'];point=value['point'];mask=value['mask'];topology=value['topology'];xres=value['xres'];cause=value['reason']
    if phase not in ('TARGET_BOX','AX_HIT','NATIVE_OPEN','NATIVE_CURRENT','NATIVE_TOPOLOGY','READY') or box not in ('UNAVAILABLE','INVALID','UNDERSIZE','CONTAINED','OUTSIDE') or point not in ('UNAVAILABLE','AT_TARGET','ELSEWHERE') or mask not in ('UNAVAILABLE','CLEAR','HELD') or topology not in ('UNAVAILABLE','NO_LEAF','CLIENT_LEAF','CLIENT_WITH_DEEPER_LEAF','OUTSIDE_OR_FOREIGN') or xres not in ('UNAVAILABLE','OWNED','FOREIGN','AMBIGUOUS','NAMESPACE_UNAVAILABLE','PATH_CHANGED'):return None
    if phase=='READY':
        if (box!='CONTAINED' or point not in ('AT_TARGET','ELSEWHERE') or mask!='CLEAR' or topology not in ('CLIENT_LEAF','CLIENT_WITH_DEEPER_LEAF') or xres!='OWNED' or cause!='PREMOVE_PASSED' or stage not in ('FIRST_TOOLBAR_OPEN','POINTER_READ')):return None
        return dict(value)
    reasons=('POINTER_HIT_UNAVAILABLE','POINTER_NATIVE_UNAVAILABLE','POINTER_AX_UNAVAILABLE','POINTER_TARGET_UNAVAILABLE',
             'ACCESSIBILITY_GEOMETRY_UNAVAILABLE','NATIVE_GEOMETRY_UNAVAILABLE','FOREGROUND_FIREFOX_CHANGED','OWNED_LISTING_UNAVAILABLE','FIREFOX_IDENTITY_CHANGED','UNAVAILABLE',
             'POINTER_XRES_UNAVAILABLE','POINTER_XRES_AMBIGUOUS','POINTER_XRES_FOREIGN','POINTER_XRES_NAMESPACE_UNAVAILABLE','POINTER_XRES_PATH_CHANGED')
    if stage!='FIRST_TOOLBAR_OPEN' or progress is not None or cause not in reasons:return None
    if cause!=reason and not (cause=='UNAVAILABLE' and reason=='HOSTED_INTERACTION_UNAVAILABLE'):return None
    if phase!='NATIVE_TOPOLOGY' and cause.startswith('POINTER_XRES_'):return None
    if phase!='NATIVE_TOPOLOGY' and xres!='UNAVAILABLE':return None
    if phase=='TARGET_BOX' and (point,mask,topology)!=('UNAVAILABLE','UNAVAILABLE','UNAVAILABLE'):return None
    if phase=='TARGET_BOX' and box in ('UNDERSIZE','OUTSIDE') and cause!='POINTER_HIT_UNAVAILABLE':return None
    if phase=='TARGET_BOX' and box=='INVALID' and cause not in ('POINTER_HIT_UNAVAILABLE','UNAVAILABLE'):return None
    if phase in ('AX_HIT','NATIVE_OPEN') and (box!='CONTAINED' or (point,mask,topology)!=('UNAVAILABLE','UNAVAILABLE','UNAVAILABLE')):return None
    if phase=='NATIVE_OPEN' and cause not in ('POINTER_NATIVE_UNAVAILABLE','UNAVAILABLE'):return None
    if phase=='NATIVE_CURRENT' and (box!='CONTAINED' or topology!='UNAVAILABLE' or not ((point=='UNAVAILABLE' and mask=='UNAVAILABLE') or (point in ('AT_TARGET','ELSEWHERE') and mask=='HELD' and cause=='POINTER_HIT_UNAVAILABLE'))):return None
    if phase=='NATIVE_CURRENT' and point=='UNAVAILABLE' and cause not in ('POINTER_NATIVE_UNAVAILABLE','UNAVAILABLE'):return None
    if phase=='NATIVE_TOPOLOGY':
        if box!='CONTAINED' or point not in ('AT_TARGET','ELSEWHERE') or mask!='CLEAR':return None
        if topology in ('NO_LEAF','OUTSIDE_OR_FOREIGN') and (cause!='POINTER_HIT_UNAVAILABLE' or xres!='UNAVAILABLE'):return None
        if topology=='UNAVAILABLE' and (cause not in ('POINTER_HIT_UNAVAILABLE','POINTER_NATIVE_UNAVAILABLE','UNAVAILABLE') or xres!='UNAVAILABLE'):return None
        xres_causes={'POINTER_XRES_UNAVAILABLE':'UNAVAILABLE','POINTER_XRES_AMBIGUOUS':'AMBIGUOUS','POINTER_XRES_FOREIGN':'FOREIGN','POINTER_XRES_NAMESPACE_UNAVAILABLE':'NAMESPACE_UNAVAILABLE','POINTER_XRES_PATH_CHANGED':'PATH_CHANGED'}
        if cause in xres_causes and (topology not in ('CLIENT_LEAF','CLIENT_WITH_DEEPER_LEAF') or xres!=xres_causes[cause]):return None
        if xres in ('FOREIGN','AMBIGUOUS','NAMESPACE_UNAVAILABLE','PATH_CHANGED') and xres_causes.get(cause)!=xres:return None
        if xres=='OWNED' and (topology not in ('CLIENT_LEAF','CLIENT_WITH_DEEPER_LEAF') or cause not in ('POINTER_NATIVE_UNAVAILABLE','POINTER_HIT_UNAVAILABLE','UNAVAILABLE')):return None
    return dict(value)


def project_pointer_menu(value,stage,reason,progress):
    # This is a fixed diagnostic, never a successful action or popup witness.
    if type(value) is not dict or set(value)!={'panel','stage'}:return None
    if stage!='FIRST_TOOLBAR_OPEN' or progress not in ('EXTENSIONS_CLICK_RETURNED','PRIMARY_BOUND','PRIMARY_CLICK_RETURNED'):return None
    panel=value.get('panel');target=value.get('stage')
    if panel not in ('SHOWN','UNCONFIRMED') or target not in ('ACTION_UNAVAILABLE','SCOPE_MISMATCH','SOURCE_UNAVAILABLE','STATE_UNAVAILABLE','GEOMETRY_UNAVAILABLE','AX_NATIVE_UNAVAILABLE','TARGET_REBIND_UNAVAILABLE','READY'):return None
    allowed=('POINTER_SETTLEMENT_TIMEOUT','POINTER_TARGET_UNAVAILABLE','TOOLBAR_SOURCE_MARKER_UNAVAILABLE',
             'POINTER_AX_UNAVAILABLE','POINTER_HIT_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE','NATIVE_GEOMETRY_UNAVAILABLE',
             'POINTER_NATIVE_UNAVAILABLE','POINTER_XRES_UNAVAILABLE','POINTER_XRES_NAMESPACE_UNAVAILABLE','POINTER_XRES_AMBIGUOUS','POINTER_XRES_FOREIGN','POINTER_XRES_PATH_CHANGED',
             'NATIVE_INPUT_UNAVAILABLE','JOURNEY_DEADLINE','FOREGROUND_FIREFOX_UNAVAILABLE','FOREGROUND_FIREFOX_CHANGED',
             'FIREFOX_IDENTITY_UNAVAILABLE','FIREFOX_IDENTITY_CHANGED','XPI_UNAVAILABLE','PROFILE_UUID_UNAVAILABLE','OWNED_LISTING_UNAVAILABLE','TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE','HOSTED_INTERACTION_UNAVAILABLE')
    if type(reason) is not str or reason not in allowed:return None
    if target=='READY' and panel!='UNCONFIRMED':return None
    if target!='READY' and reason not in ('POINTER_SETTLEMENT_TIMEOUT','POINTER_TARGET_UNAVAILABLE','TOOLBAR_SOURCE_MARKER_UNAVAILABLE',
            'POINTER_AX_UNAVAILABLE','POINTER_HIT_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE','NATIVE_GEOMETRY_UNAVAILABLE',
            'POINTER_NATIVE_UNAVAILABLE','POINTER_XRES_UNAVAILABLE','POINTER_XRES_NAMESPACE_UNAVAILABLE','POINTER_XRES_AMBIGUOUS','POINTER_XRES_FOREIGN','POINTER_XRES_PATH_CHANGED'):return None
    if reason=='TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE' and (progress!='PRIMARY_CLICK_RETURNED' or target!='READY'):return None
    if reason=='POINTER_SETTLEMENT_TIMEOUT' and (progress!='EXTENSIONS_CLICK_RETURNED' or target=='TARGET_REBIND_UNAVAILABLE'):return None
    if progress=='PRIMARY_CLICK_RETURNED' and target!='READY':return None
    if progress=='PRIMARY_BOUND' and target not in ('READY','AX_NATIVE_UNAVAILABLE','GEOMETRY_UNAVAILABLE','TARGET_REBIND_UNAVAILABLE'):return None
    if target=='TARGET_REBIND_UNAVAILABLE' and (progress not in ('EXTENSIONS_CLICK_RETURNED','PRIMARY_BOUND') or reason not in ('POINTER_TARGET_UNAVAILABLE','TOOLBAR_SOURCE_MARKER_UNAVAILABLE')):return None
    if target in ('ACTION_UNAVAILABLE','SCOPE_MISMATCH','SOURCE_UNAVAILABLE','STATE_UNAVAILABLE') and progress!='EXTENSIONS_CLICK_RETURNED':return None
    if reason.startswith('POINTER_XRES_') and target not in ('READY','AX_NATIVE_UNAVAILABLE'):return None
    return dict(value)


PANEL_ACTION_FAILURES = {
    'POINTER_PANEL_TREE_UNAVAILABLE', 'POINTER_PANEL_NOT_FOUND', 'POINTER_PANEL_AMBIGUOUS',
    'POINTER_PANEL_SCOPE_UNAVAILABLE', 'POINTER_PANEL_CHANGED',
    'POINTER_PRIMARY_NOT_FOUND', 'POINTER_PRIMARY_AMBIGUOUS', 'POINTER_PANEL_ACTION_TIMEOUT',
}

REASONS.update(PANEL_ACTION_FAILURES)


def pointer_progress_valid(value,stage,origin):
    if value.get('inputVariant')!='POINTER' or value.get('outcome')!='INCOMPLETE':return False
    if any(k in value for k in ('firstPopupProgress','reopenPopupProgress','keyboardMethod','keyboardProgress','keyboardRoute',*tuple(FACTS)[1:],'popupNativeWidth','popupNativeHeight')):return False
    progress=value.get('pointerProgress')
    if 'pointerProgress' in value and (type(progress) is not str or progress not in POINTER_STEPS):return False
    n=0 if progress is None else POINTER_STEPS.index(progress)+1
    if n:
        gate=project_pointer_gate(value.get('pointerGateDiagnostic'),stage,value.get('reason'),progress)
        if gate is None or gate['phase']!='READY' or gate['xres']!='OWNED':return False
    if stage in ('TEMPORARY_INSTALL','OWNED_LISTING') and n!=0:return False
    if stage=='FIRST_TOOLBAR_OPEN' and n>6:return False
    if stage=='FIRST_TOOLBAR_OPEN' and n>=4 and value.get('reason') in ('POINTER_TARGET_UNAVAILABLE','POINTER_HIT_UNAVAILABLE','POINTER_AX_UNAVAILABLE','POINTER_NATIVE_UNAVAILABLE','TOOLBAR_SOURCE_MARKER_UNAVAILABLE','POINTER_SETTLEMENT_TIMEOUT','POINTER_XRES_UNAVAILABLE','POINTER_XRES_NAMESPACE_UNAVAILABLE','POINTER_XRES_AMBIGUOUS','POINTER_XRES_FOREIGN','POINTER_XRES_PATH_CHANGED'):return False
    if value.get('reason')=='POINTER_SETTLEMENT_TIMEOUT' and (stage!='FIRST_TOOLBAR_OPEN' or progress!='EXTENSIONS_CLICK_RETURNED'):return False
    if stage=='POINTER_READ' and n<6:return False
    if stage not in ('TEMPORARY_INSTALL','OWNED_LISTING','FIRST_TOOLBAR_OPEN','POINTER_READ'):return False
    if (origin=='NAMED_POPUP_MATCH')!=(n>=5):return False
    if (value.get('pointerInitialPreview')=='EMPTY_OBSERVED')!=(n>=6):return False
    if (value.get('pointerPreview')=='SYNTHETIC_PROVENANCE_FIELDS_OBSERVED')!=(n==9):return False
    if ('pointerInitialPreview' in value and value['pointerInitialPreview']!='EMPTY_OBSERVED') or ('pointerPreview' in value and value['pointerPreview']!='SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'):return False
    if (value.get('reason')=='POINTER_PREVIEW_ONLY')!=(n==9):return False
    if stage in ('FIRST_TOOLBAR_OPEN','POINTER_READ') and value.get('reason')=='NAMED_KEY_FOCUS_UNAVAILABLE':return False
    if value.get('reason')=='INITIAL_POPUP_UNAVAILABLE' and (stage!='FIRST_TOOLBAR_OPEN' or progress!='POPUP_ORIGIN_BOUND'):return False
    if value.get('reason')=='PREVIEW_FIELDS_UNAVAILABLE' and (stage!='POINTER_READ' or progress!='READ_CLICK_RETURNED'):return False
    if value.get('reason')=='TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE' and (stage!='FIRST_TOOLBAR_OPEN' or progress!='PRIMARY_CLICK_RETURNED'):return False
    return True


def pointer_preview_qualified(value):
    if type(value) is not dict or value.get('stage')!='POINTER_READ':return False
    evidence=project_install_evidence(value,value.get('stage'))
    return (evidence is not None and evidence['after']=='ACTIVE_MATCH' and evidence['popupOrigin']=='NAMED_POPUP_MATCH'
            and value.get('stage')=='POINTER_READ' and pointer_progress_valid(value,'POINTER_READ','NAMED_POPUP_MATCH')
            and value.get('pointerProgress')=='PREVIEW_OBSERVED'
            and (gate:=project_pointer_gate(value.get('pointerGateDiagnostic'),'POINTER_READ',value.get('reason'),value.get('pointerProgress'))) is not None
            and gate['phase']=='READY' and gate['xres']=='OWNED')


def popup_progress_valid(value,stage,origin):
    first=value.get('firstPopupProgress');reopen=value.get('reopenPopupProgress')
    later=any(k in value for k in tuple(FACTS)[1:])
    reason=value.get('reason')
    if any(k in value and value[k] is None for k in ('firstPopupProgress','reopenPopupProgress')):return False
    if value.get('inputVariant')=='POINTER':return pointer_progress_valid(value,stage,origin)
    if any(k in value for k in ('pointerProgress','pointerInitialPreview','pointerPreview')):return False
    if value.get('inputVariant')!='KEYBOARD':return first is None and reopen is None and not later and origin!='NAMED_POPUP_MATCH'
    if first is not None and (type(first) is not str or first not in POPUP_STEPS or first=='READ_ACTIVATION_RETURNED'):return False
    if reopen is not None and (type(reopen) is not str or reopen not in POPUP_STEPS):return False
    if stage in ('TEMPORARY_INSTALL','OWNED_LISTING') and (first is not None or reopen is not None or origin=='NAMED_POPUP_MATCH'):return False
    if first is not None and stage not in ('FIRST_TOOLBAR_OPEN','KEYBOARD_REOPEN_AND_READ','COMPLETE'):return False
    first_bound=first in ('POPUP_ORIGIN_BOUND','READ_FOCUSED','ESCAPE_DISPATCHED')
    if (origin=='NAMED_POPUP_MATCH')!=first_bound:return False
    if value.get('initialPreview')==FACTS['initialPreview'] and first not in ('READ_FOCUSED','ESCAPE_DISPATCHED'):return False
    if first=='ESCAPE_DISPATCHED' and value.get('initialPreview')!=FACTS['initialPreview']:return False
    if value.get('firstEscape')==FACTS['firstEscape'] and first!='ESCAPE_DISPATCHED':return False
    if stage in ('KEYBOARD_REOPEN_AND_READ','COMPLETE') and (first!='ESCAPE_DISPATCHED' or value.get('firstEscape')!=FACTS['firstEscape']):return False
    if reopen is not None and (stage not in ('KEYBOARD_REOPEN_AND_READ','COMPLETE') or first!='ESCAPE_DISPATCHED' or value.get('firstEscape')!=FACTS['firstEscape']):return False
    after_popup=reopen in ('POPUP_ORIGIN_BOUND','READ_FOCUSED','READ_ACTIVATION_RETURNED','ESCAPE_DISPATCHED')
    if value.get('keyboardOpen')==FACTS['keyboardOpen'] and not after_popup:return False
    if reopen in ('READ_FOCUSED','READ_ACTIVATION_RETURNED','ESCAPE_DISPATCHED') and value.get('keyboardOpen')!=FACTS['keyboardOpen']:return False
    if value.get('readFocus')==FACTS['readFocus'] and reopen not in ('READ_FOCUSED','READ_ACTIVATION_RETURNED','ESCAPE_DISPATCHED'):return False
    if reopen in ('READ_ACTIVATION_RETURNED','ESCAPE_DISPATCHED') and value.get('readFocus')!=FACTS['readFocus']:return False
    if value.get('readEnter')==FACTS['readEnter'] and reopen not in ('READ_ACTIVATION_RETURNED','ESCAPE_DISPATCHED'):return False
    if value.get('preview')==FACTS['preview'] and (reopen not in ('READ_ACTIVATION_RETURNED','ESCAPE_DISPATCHED') or value.get('readEnter')!=FACTS['readEnter']):return False
    if reopen=='ESCAPE_DISPATCHED' and value.get('preview')!=FACTS['preview']:return False
    if value.get('secondEscape')==FACTS['secondEscape'] and reopen!='ESCAPE_DISPATCHED':return False
    if stage=='COMPLETE' and (reopen!='ESCAPE_DISPATCHED' or value.get('secondEscape')!=FACTS['secondEscape']):return False
    if reason=='INITIAL_POPUP_UNAVAILABLE' and (stage!='FIRST_TOOLBAR_OPEN' or first!='READ_FOCUSED'):return False
    if reason=='PREVIEW_FIELDS_UNAVAILABLE' and (stage!='KEYBOARD_REOPEN_AND_READ' or reopen!='READ_ACTIVATION_RETURNED' or value.get('readEnter')!=FACTS['readEnter']):return False
    if reason=='TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE' and not ((stage=='FIRST_TOOLBAR_OPEN' and first=='PRIMARY_ACTIVATION_RETURNED') or (stage=='KEYBOARD_REOPEN_AND_READ' and reopen=='PRIMARY_ACTIVATION_RETURNED')):return False
    return True


READBACK_REASONS=('CHOOSER_LOC_AFTER_NATIVE_READ_UNAVAILABLE','CHOOSER_LOC_AFTER_RECHECK_TIMEOUT')


def readback_reason_valid(value,stage):
    reason = value.get('reason')
    if type(reason) is str and reason in PANEL_ACTION_FAILURES:
        progress = value.get('pointerProgress')
        gate = project_pointer_gate(value.get('pointerGateDiagnostic'), stage, reason, progress)
        return (value.get('inputVariant') == 'POINTER' and stage == 'FIRST_TOOLBAR_OPEN'
                and progress in ('EXTENSIONS_CLICK_RETURNED', 'PRIMARY_BOUND')
                and value.get('outcome') == 'INCOMPLETE'
                and value.get('installEvidence') == {
                    'view': 'ABOUT_SUPPORT', 'before': 'ABSENT', 'after': 'ACTIVE_MATCH',
                    'popupOrigin': 'PROFILE_MAPPING_ONLY'}
                and gate is not None and gate['phase'] == 'READY')
    if value.get('reason') not in READBACK_REASONS:return True
    return (value.get('outcome')=='INCOMPLETE' and stage=='TEMPORARY_INSTALL'
            and value.get('inputVariant') in (None,'POINTER')
            and value.get('installProgress')=='CHOOSER_BOUND' and value.get('chooserProgress')=='READBACK_ENTERED'
            and value.get('installEvidence')=={'view':'ABOUT_SUPPORT','before':'ABSENT','after':'NOT_OBSERVED','popupOrigin':'UNAVAILABLE'}
            and not any(k in value for k in (*FACTS,'temporaryItem','pointerProgress','pointerMenuDiagnostic','pointerGateDiagnostic','firstPopupProgress','reopenPopupProgress','popupNativeWidth','popupNativeHeight')))


def project_install_evidence(value,stage):
    if not readback_reason_valid(value,stage):return None
    evidence=value.get('installEvidence')
    keys={'view','before','after','popupOrigin'}
    if type(evidence) is not dict or set(evidence)!=keys or any(type(v) is not str for v in evidence.values()):return None
    before=evidence['before'];after=evidence['after'];origin=evidence['popupOrigin'];progress=value.get('installProgress')
    if evidence['view']!='ABOUT_SUPPORT' or before not in ('ABSENT','CONFLICT') or after not in ('NOT_OBSERVED','NO_MATCH','CONFLICT','ACTIVE_MATCH') or origin not in ('UNAVAILABLE','PROFILE_MAPPING_ONLY','NAMED_POPUP_MATCH'):return None
    if progress is not None and (type(progress) is not str or progress not in INSTALL_PROGRESS[:-1]):return None
    if before=='CONFLICT' and (after!='NOT_OBSERVED' or progress is not None or value.get('reason')!='SUPPORT_INITIAL_CONFLICT'):return None
    reason=value.get('reason')
    if before=='ABSENT' and reason in ('SUPPORT_INITIAL_UNAVAILABLE','SUPPORT_INITIAL_CONFLICT'):return None
    if after=='ACTIVE_MATCH' and reason in ('SUPPORT_INITIAL_UNAVAILABLE','SUPPORT_INITIAL_CONFLICT','SUPPORT_FINAL_UNAVAILABLE','SUPPORT_FINAL_CONFLICT','SUPPORT_FINAL_NO_MATCH'):return None
    if after=='NOT_OBSERVED' and reason in ('SUPPORT_FINAL_NO_MATCH','SUPPORT_FINAL_CONFLICT'):return None
    item=value.get('temporaryItem')
    if item is not None and (item not in ('DIAGNOSTIC_REBOUND','UNAVAILABLE') or progress!='ORIGINAL_PARENT_FOREGROUND_BOUND'):return None
    if reason=='SUPPORT_FINAL_UNAVAILABLE' and (after!='NOT_OBSERVED' or progress!='ORIGINAL_PARENT_FOREGROUND_BOUND' or item not in ('DIAGNOSTIC_REBOUND','UNAVAILABLE')):return None
    if after!='NOT_OBSERVED' and (before!='ABSENT' or progress!='ORIGINAL_PARENT_FOREGROUND_BOUND' or item not in ('DIAGNOSTIC_REBOUND','UNAVAILABLE')):return None
    if after in ('NOT_OBSERVED','NO_MATCH','CONFLICT'):
        if value.get('outcome')!='INCOMPLETE' or stage!='TEMPORARY_INSTALL' or origin!='UNAVAILABLE' or any(k in value for k in (*FACTS,'popupNativeWidth','popupNativeHeight')):return None
        if after=='NO_MATCH' and value.get('reason')!='SUPPORT_FINAL_NO_MATCH':return None
        if after=='CONFLICT' and value.get('reason')!='SUPPORT_FINAL_CONFLICT':return None
        return dict(evidence)
    if value.get('packageChannel')!=FACTS['packageChannel'] or stage not in STAGES-{'PREFLIGHT'}:return None
    if stage!='COMPLETE' and value.get('outcome')!='INCOMPLETE':return None
    if stage=='COMPLETE' and (value.get('outcome')!='READ_PREVIEW_OBSERVED' or 'reason' in value):return None
    if not popup_progress_valid(value,stage,origin):return None
    if stage!='TEMPORARY_INSTALL' and origin=='UNAVAILABLE':return None
    if origin=='NAMED_POPUP_MATCH' and stage not in ('FIRST_TOOLBAR_OPEN','POINTER_READ','KEYBOARD_REOPEN_AND_READ','COMPLETE'):return None
    if any(k in value for k in tuple(FACTS)[1:]) and origin!='NAMED_POPUP_MATCH':return None
    missing=False
    for key,expected in FACTS.items():
        if key not in value:missing=True
        elif missing or value[key]!=expected:return None
    if stage in ('TEMPORARY_INSTALL','OWNED_LISTING') and any(k in value for k in (*tuple(FACTS)[1:],'popupNativeWidth','popupNativeHeight')):return None
    if stage=='FIRST_TOOLBAR_OPEN' and any(k in value for k in (*tuple(FACTS)[3:],'popupNativeWidth','popupNativeHeight')):return None
    if any(k in value for k in ('popupNativeWidth','popupNativeHeight')) and value.get('preview')!=FACTS['preview']:return None
    return dict(evidence)


def qualified_install_progress(value,stage):
    if 'installEvidence' in value:
        if project_install_evidence(value,stage) is None:return None
        progress=value.get('installProgress')
        return progress if type(progress) is str and progress in INSTALL_PROGRESS[:-1] else None
    progress=value.get('installProgress')
    if type(progress) is not str or progress not in INSTALL_PROGRESS[:-1]:return None
    if stage!='TEMPORARY_INSTALL' or any(key in value for key in (*FACTS,'popupNativeWidth','popupNativeHeight')):return None
    return progress

def project_driver(value):
    if (type(value) is not dict or value.get('schema') != 'firefox-popup-journey-v1'
            or type(value.get('stage')) is not str or value['stage'] not in STAGES):
        return {'outcome':'INCOMPLETE','stage':'PREFLIGHT','reason':'DRIVER_RECEIPT_UNAVAILABLE'}
    result={'outcome':'INCOMPLETE','stage':value['stage']}
    evidence=project_install_evidence(value,value['stage']) if 'installEvidence' in value else None
    if evidence is not None:
        result['installEvidence']=evidence
        if value.get('temporaryItem') in ('DIAGNOSTIC_REBOUND','UNAVAILABLE'):result['temporaryItem']=value['temporaryItem']
        if evidence['after']=='ACTIVE_MATCH' and value.get('inputVariant')=='KEYBOARD':
            result['inputVariant']='KEYBOARD'
            for key in ('firstPopupProgress','reopenPopupProgress'):
                if key in value:result[key]=value[key]
        if evidence['after']=='ACTIVE_MATCH' and value.get('inputVariant')=='POINTER':
            result['inputVariant']='POINTER'
            for key in ('pointerProgress','pointerInitialPreview','pointerPreview'):
                if key in value:result[key]=value[key]
            gate=project_pointer_gate(value.get('pointerGateDiagnostic'),value['stage'],value.get('reason'),value.get('pointerProgress'))
            if gate is not None:result['pointerGateDiagnostic']=gate
            if value.get('outcome')=='INCOMPLETE':
                menu=project_pointer_menu(value.get('pointerMenuDiagnostic'),value['stage'],value.get('reason'),value.get('pointerProgress'))
                if menu is not None:result['pointerMenuDiagnostic']=menu
                trace=project_pointer_settlement(value.get('pointerSettlementTrace'),value['stage'],value.get('reason'),value.get('pointerProgress'))
                if trace is not None:result['pointerSettlementTrace']=trace
    progress=qualified_install_progress(value,value['stage'])
    if progress is not None:result['installProgress']=progress
    if evidence is not None and evidence['after']=='ACTIVE_MATCH':
        for key, expected in FACTS.items():
            if value.get(key)==expected:result[key]=expected
    if value.get('outcome')=='READ_PREVIEW_OBSERVED' and value['stage']=='COMPLETE' and all(result.get(k)==v for k,v in FACTS.items()):
        result['outcome']='READ_PREVIEW_OBSERVED'
    else:
        reason=value.get('reason')
        result['reason']=reason if type(reason) is str and reason in REASONS and readback_reason_valid(value,value['stage']) and (reason!='POINTER_PREVIEW_ONLY' or pointer_preview_qualified(value)) else 'DRIVER_RECEIPT_UNAVAILABLE'
    chooser=value.get('chooserProgress')
    if (value.get('outcome')=='INCOMPLETE' and value['stage']=='TEMPORARY_INSTALL'
            and progress=='CHOOSER_BOUND' and type(chooser) is str and chooser in ('CTRL_L_ENTERED','CTRL_L_DISPATCHED','LOCATION_WAIT_ENTERED','LOCATION_BOUND','LOCATION_RECHECK_ENTERED','LOCATION_RECHECK_BOUND','SELECT_ALL_ENTERED','SELECT_ALL_DISPATCHED','SELECTION_CHECK_1_ENTERED','SELECTION_CHECK_1_BOUND','SELECTION_CHECK_2_ENTERED','SELECTION_CHECK_2_BOUND','TYPE_ENTERED','TYPE_DISPATCHED','READBACK_ENTERED','READBACK_BOUND')):
        result['chooserProgress']=chooser
    if (value.get('outcome')=='INCOMPLETE' and value['stage']=='TEMPORARY_INSTALL'
            and progress=='ORIGINAL_PARENT_FOREGROUND_BOUND' and (value.get('reason')=='TEMPORARY_CARD_UNAVAILABLE'
                 or (evidence is not None and evidence['after']!='ACTIVE_MATCH' and value.get('temporaryItem')=='DIAGNOSTIC_REBOUND'))):
        diagnostic=project_card_diagnostic(value.get('cardDiagnostic'))
        if diagnostic is not None:result['cardDiagnostic']=diagnostic
    for key in ('popupNativeWidth','popupNativeHeight'):
        if evidence is not None and evidence['after']=='ACTIVE_MATCH' and type(value.get(key)) is int and 0<value[key]<=8192:
            result[key]=value[key]
    return result


def config(scope, host_uid, gid):
    path=scope/'firefox-config.json'
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as leaf:
        info=os.fstat(leaf.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_uid==host_uid and info.st_gid==gid and info.st_nlink==1
             and stat.S_IMODE(info.st_mode)==0o640 and 0<info.st_size<=4096,'PACKAGE_BINDING_UNAVAILABLE')
        raw=leaf.read(4097)
    data=json.loads(raw,object_pairs_hook=unique_pairs)
    need(len(raw)==info.st_size and type(data) is dict and set(data)=={'binaryPath','sha256'}
         and type(data['binaryPath']) is str and data['binaryPath'].startswith('/usr/lib/firefox/')
         and os.path.realpath(data['binaryPath'])==data['binaryPath'] and type(data['sha256']) is str
         and re.fullmatch(r'[0-9a-f]{64}',data['sha256']) is not None,'PACKAGE_BINDING_UNAVAILABLE')
    return data


def owned_bus(home, uid):
    value=os.getenv('DBUS_SESSION_BUS_ADDRESS','')
    match=re.fullmatch(r'unix:path=([^,;]+)(?:,guid=[0-9a-fA-F]{32})?',value)
    if not match or match.group(1)!=str(home/'firefox-session-bus'):
        return False
    path=Path(match.group(1))
    try:info=path.lstat()
    except OSError:return False
    return stat.S_ISSOCK(info.st_mode) and info.st_uid==uid and os.path.realpath(path)==str(path)


SESSION_REASONS = {'ACCOUNT_UNAVAILABLE','SCOPE_UNAVAILABLE','DBUS_PATH_UNAVAILABLE','NETWORK_SCOPE_UNAVAILABLE',
    'PACKAGE_BINDING_UNAVAILABLE','SCOPED_FILE_UNAVAILABLE','XPI_UNAVAILABLE','HOST_ABSENCE_UNAVAILABLE',
    'XAUTH_UNAVAILABLE','DISPLAY_UNAVAILABLE','RELAY_LISTENER_UNAVAILABLE','FIXTURE_READER_CLEANUP_UNCONFIRMED',
    'FIXTURE_READER_DEADLINE','FIXTURE_RECEIPT_UNAVAILABLE','FIXTURE_LISTING_UNAVAILABLE','FIREFOX_PROCESS_EXITED',
    'OUTER_SCOPE_ATTESTATION_UNAVAILABLE','DRIVER_RECEIPT_UNAVAILABLE','DRIVER_DEADLINE',
    'NORMAL_CLOSE_UNCONFIRMED','FIREFOX_RECHECK_UNAVAILABLE','XPI_RECHECK_UNAVAILABLE','JOURNEY_INCOMPLETE','POINTER_LIBRARY_UNAVAILABLE','POINTER_XRES_LIBRARY_UNAVAILABLE',
    'OWNED_PROCESS_CUSTODY_UNKNOWN','OWNED_PROCESS_UNAVAILABLE','SESSION_UNAVAILABLE'}


def settle_driver_timeout(child, pidfd):
    for sig in (signal.SIGTERM,signal.SIGKILL):
        try:running=child.poll() is None
        except OSError as exc:raise common.Stop('OWNED_PROCESS_CUSTODY_UNKNOWN') from exc
        if running:
            try:signal.pidfd_send_signal(pidfd,sig)
            except OSError:pass
        try:
            child.wait(timeout=3)
            raise common.Stop('DRIVER_DEADLINE')
        except subprocess.TimeoutExpired:
            continue
        except OSError as exc:
            raise common.Stop('OWNED_PROCESS_CUSTODY_UNKNOWN') from exc
    raise common.Stop('OWNED_PROCESS_CUSTODY_UNKNOWN')


def pointer_library_available():
    try:ctypes.CDLL('libX11.so.6');return True
    except OSError:return False


def pointer_xres_library_available():
    try:ctypes.CDLL('libXRes.so.1');return True
    except OSError:return False


def pointer_driver_receipt(code,raw,projected):
    if code!=1 or type(raw) is not dict or raw.get('schema')!='firefox-popup-journey-v1' or raw.get('outcome')!='INCOMPLETE' or projected.get('outcome')!='INCOMPLETE':return False
    if any(k in raw for k in ('firstPopupProgress','reopenPopupProgress','keyboardMethod','keyboardProgress','keyboardRoute',*tuple(FACTS)[1:],'popupNativeWidth','popupNativeHeight')):return False
    variant=raw.get('inputVariant')
    return variant=='POINTER' or (variant is None and raw.get('stage')=='PREFLIGHT' and not any(k in raw for k in ('pointerProgress','pointerInitialPreview','pointerPreview')))


def inspection_result(code, raw):
    invalid = {'stage':'PREFLIGHT','outcome':'INCOMPLETE','reason':'DRIVER_RECEIPT_UNAVAILABLE'}
    if type(raw) is not dict:
        return invalid, None
    if (code == 0 and set(raw) == {'schema','journey','closeWindow'}
            and raw['schema'] == 'firefox-panel-inspection-v1'
            and type(raw['closeWindow']) is str and re.fullmatch(r'[1-9][0-9]{0,9}', raw['closeWindow'])
            and int(raw['closeWindow']) <= 0xffffffff):
        projected = inspection.driver_readback(raw['journey'])
        if projected is not None:
            return projected, raw['closeWindow']
    if (code == 1 and raw.get('schema') == 'firefox-popup-journey-v1' and raw.get('outcome') == 'INCOMPLETE'
            and raw.get('stage') in ('PREFLIGHT','TEMPORARY_INSTALL','OWNED_LISTING','PANEL_INSPECTION')
            and raw.get('reason') in (*REASONS, 'PANEL_INSPECTION_UNAVAILABLE')):
        return {'stage':raw['stage'],'outcome':'INCOMPLETE','reason':raw['reason']}, None
    return invalid, None


def normal_close(root, window, env):
    # Ask the window manager to close only the window returned by the bound driver.
    xid = int(window)
    try:
        def command(*args):
            return common.direct(list(args), env=env, timeout=3).decode('ascii').strip()
        need(root.poll() is None and command('/usr/bin/xdotool','getwindowpid',window) == str(root.pid)
             and command('/usr/bin/xdotool','getactivewindow') == window
             and command('/usr/bin/xdotool','getwindowfocus') == window, 'NORMAL_CLOSE_UNCONFIRMED')
        command('/usr/bin/wmctrl','-ic',hex(xid))
        need(root.wait(timeout=12) == 0, 'NORMAL_CLOSE_UNCONFIRMED')
        clients = command('/usr/bin/xprop','-root','_NET_CLIENT_LIST')
        matched = re.fullmatch(r'_NET_CLIENT_LIST\(WINDOW\): window id #(?: (0x[0-9a-fA-F]+(?:, 0x[0-9a-fA-F]+)*))?', clients)
        need(matched is not None and all(int(s, 16) != xid for s in (matched[1] or '').split(', ') if s),
             'NORMAL_CLOSE_UNCONFIRMED')
    except (OSError,ValueError,subprocess.SubprocessError,common.Stop):
        raise common.Stop('NORMAL_CLOSE_UNCONFIRMED') from None


def driver_argv(path,scope):
    return ['/usr/bin/python3','-B',str(scope/'firefox-code'/'firefox-journey.py'),str(path),'--variant','inspection']


def run_driver(path, scope, home, env):
    with tempfile.TemporaryFile(dir=home) as output:
        def limit_output():
            resource.setrlimit(resource.RLIMIT_FSIZE,(16384,16384))
        child=subprocess.Popen(driver_argv(path,scope),env=env,
             stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.DEVNULL,close_fds=True,preexec_fn=limit_output)
        try:
            pidfd=os.pidfd_open(child.pid)
        except OSError:
            try:child.wait(timeout=2)
            except (subprocess.TimeoutExpired,OSError):raise common.Stop('OWNED_PROCESS_CUSTODY_UNKNOWN')
            raise common.Stop('OWNED_PROCESS_UNAVAILABLE')
        try:
            try: child.wait(timeout=130)
            except subprocess.TimeoutExpired:settle_driver_timeout(child,pidfd)
            except OSError as exc:raise common.Stop('OWNED_PROCESS_CUSTODY_UNKNOWN') from exc
            need(output.tell()<=8192 and child.returncode in (0,1),'DRIVER_RECEIPT_UNAVAILABLE')
            output.seek(0)
            return child.returncode,output.read(8193)
        finally:
            try:os.close(pidfd)
            except OSError as exc:raise common.Stop('OWNED_PROCESS_CUSTODY_UNKNOWN') from exc


def write_receipt(scope, uid, facts):
    home = scope / 'browser-home'
    info = home.lstat()
    need(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o700
         and os.path.realpath(home) == str(home), 'RECEIPT_UNAVAILABLE')
    raw = json.dumps(facts,sort_keys=True,separators=(',',':')).encode('utf-8')
    need(0 < len(raw) <= 16384, 'RECEIPT_UNAVAILABLE')
    target = home / 'firefox-session-receipt.json'
    fd = os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as stream:
        stream.write(raw);stream.flush()
        info=os.fstat(stream.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_uid==uid and info.st_nlink==1
             and stat.S_IMODE(info.st_mode)==0o600 and info.st_size==len(raw),'RECEIPT_UNAVAILABLE')
    startup_marker('firefox-receipt-written',b'RECEIPT_WRITTEN\n')


def main():
    facts={'schema':'firefox-browser-session-v1','outcome':'INCOMPLETE','stage':'PREFLIGHT','cleanup':'UNKNOWN'}
    children={};root=None;scope=None;uid=None
    try:
        scope=Path(os.environ['BROWSER_QUALIFICATION_SCOPE_DIR']); uid,gid=os.geteuid(),os.getegid();host_uid=int(os.environ['BROWSER_QUALIFICATION_HOST_UID'])
        need(uid>0 and uid==int(os.environ['BROWSER_QUALIFICATION_BROWSER_UID']) and gid==int(os.environ['BROWSER_QUALIFICATION_BROWSER_GID'])
             and not (set(os.getgroups())-{gid}), 'ACCOUNT_UNAVAILABLE')
        need(re.fullmatch(r'/run/browser-scope-[0-9a-f]{32}',str(scope)) is not None,'SCOPE_UNAVAILABLE')
        home=scope/'browser-home'
        need(pointer_library_available(),'POINTER_LIBRARY_UNAVAILABLE')
        facts['pointerLibrary']='LIBX11_LOADED'
        need(pointer_xres_library_available(),'POINTER_XRES_LIBRARY_UNAVAILABLE')
        facts['pointerXresLibrary']='LIBXRES_LOADED'
        need(owned_bus(home,uid),'DBUS_PATH_UNAVAILABLE')
        facts['dbus']='OWNED_PATH_SOCKET'
        env=dict(os.environ)
        links=json.loads(common.direct(['/usr/sbin/ip','-j','link','show'],env=env))
        addresses=json.loads(common.direct(['/usr/sbin/ip','-j','address','show','dev','lo'],env=env))
        r4=json.loads(common.direct(['/usr/sbin/ip','-j','-4','route','show','table','all'],env=env))
        r6=json.loads(common.direct(['/usr/sbin/ip','-j','-6','route','show','table','all'],env=env))
        need(common.loopback_only(links,addresses,r4,r6) and not Path('/run/docker.sock').exists()
             and not Path('/var/run/docker.sock').exists(),'NETWORK_SCOPE_UNAVAILABLE')
        facts.update(network='LOOPBACK_ONLY',dockerSocket='HIDDEN')
        data=config(scope,host_uid,gid);binary=data['binaryPath'];item=Path(binary).stat()
        need(stat.S_ISREG(item.st_mode) and item.st_uid==0 and not stat.S_IMODE(item.st_mode)&0o022,'PACKAGE_BINDING_UNAVAILABLE')
        xpi=home/'approved.xpi';xpi_before=xpi_binding(xpi,uid)
        need(host_absent(home),'HOST_ABSENCE_UNAVAILABLE')
        facts.update(hostAbsent='SCOPED_DISCOVERY_EMPTY',nativeMessaging='NOT_REQUESTED')
        profile=home/'profile';profile.mkdir(mode=0o700);auth=home/'Xauthority'
        cookie=secrets.token_hex(16);old=os.umask(0o077)
        try: common.direct(['/usr/bin/xauth','-f',str(auth)],env=env,input_bytes=('add '+DISPLAY+' . '+cookie+'\n').encode())
        finally: os.umask(old)
        need(auth.stat().st_uid==uid and stat.S_IMODE(auth.stat().st_mode)==0o600,'XAUTH_UNAVAILABLE')
        env.update(DISPLAY=DISPLAY,XAUTHORITY=str(auth),HOME=str(home))
        children['xvfb']=common.start(['/usr/bin/Xvfb',DISPLAY,'-screen','0','1280x800x24','-nolisten','tcp','-auth',str(auth)],env)
        deadline=time.monotonic()+10
        while True:
            try: common.direct(['/usr/bin/xdpyinfo'],env=env,timeout=1);break
            except (common.Stop,subprocess.TimeoutExpired):
                need(time.monotonic()<deadline and children['xvfb'][0].poll() is None,'DISPLAY_UNAVAILABLE');time.sleep(.1)
        children['wm']=common.start(['/usr/bin/openbox'],env)
        children['relay']=common.start(['/usr/bin/python3','-B',str(scope/'relay.py'),'browser'],env)
        deadline=time.monotonic()+10
        while True:
            need(children['relay'][0].poll() is None and time.monotonic()<deadline,'RELAY_LISTENER_UNAVAILABLE')
            try:
                if common.owned_loopback_listener(children['relay'][0].pid,18669):break
            except (OSError,ValueError,IndexError):pass
            time.sleep(.1)
        common.run_evidence(scope,env);facts['fixture']='STOCK_HTML_MATCHED_IN_BROWSER_NAMESPACE'
        firefox_env=dict(env);firefox_env['GNOME_ACCESSIBILITY']='1'
        children['firefox']=common.start([binary,'--new-instance','--profile',str(profile),LISTING],firefox_env);root=children['firefox'][0]
        facts['accessibility']='GNOME_ACCESSIBILITY_REQUESTED'
        descriptor={'firefoxPid':root.pid,'profileDir':str(profile),'xpiPath':str(xpi),
                    'display':DISPLAY,'xauthority':str(auth),'binaryPath':binary}
        path=home/'driver-scope.json';fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as stream:json.dump(descriptor,stream,separators=(',',':'))
        deadline=time.monotonic()+25
        while not common.outer_attested(scope,host_uid,gid):
            need(root.poll() is None,'FIREFOX_PROCESS_EXITED')
            need(time.monotonic()<deadline,'OUTER_SCOPE_ATTESTATION_UNAVAILABLE');time.sleep(.1)
        facts.update(outerBinding='OWNER_SCOPE_VERIFIED',content='HOST_CONTENT_SECCOMP_2');facts['stage']='JOURNEY'
        driver_code,driver_output=run_driver(path,scope,home,env)
        raw=json.loads(driver_output,object_pairs_hook=unique_pairs)
        projected, close_window = inspection_result(driver_code, raw)
        facts['journey'] = projected
        request=home/'post-attestation-request';fd=os.open(request,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as stream:stream.write(b'POST_DRIVER\n')
        deadline=time.monotonic()+25
        while not common.outer_attested(scope,host_uid,gid,'post'):
            need(root.poll() is None,'FIREFOX_PROCESS_EXITED')
            need(time.monotonic()<deadline,'FIREFOX_RECHECK_UNAVAILABLE');time.sleep(.1)
        facts['contentAfter']='HOST_CONTENT_SECCOMP_2'
        need(xpi_binding(xpi,uid)==xpi_before,'XPI_RECHECK_UNAVAILABLE')
        need(close_window is not None, 'JOURNEY_INCOMPLETE')
        normal_close(root, close_window, env)
        facts.update(stage='HANDOFF',outcome='INSPECTION_CLEANUP_PENDING',normalClose='WM_REQUEST_EXIT_ZERO_WINDOW_ABSENT')
    except common.Stop as exc:
        reason=str(exc)
        facts['reason']=reason if reason in SESSION_REASONS else 'SESSION_UNAVAILABLE'
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        facts['reason']='SESSION_UNAVAILABLE'
    finally:
        closed=facts.get('reason')!='OWNED_PROCESS_CUSTODY_UNKNOWN'
        for role in ('firefox','relay','wm','xvfb'):
            if role in children:
                try:common.stop_owned(*children[role])
                except (OSError,subprocess.SubprocessError):closed=False
        facts['cleanup']='DIRECT_CHILDREN_JOINED' if closed else 'UNKNOWN'
    try:
        need(scope is not None and type(uid) is int and uid > 0,'RECEIPT_UNAVAILABLE')
        write_receipt(scope,uid,facts)
    except (OSError,ValueError,TypeError,common.Stop):
        return 1
    return 0 if facts['outcome']=='INSPECTION_CLEANUP_PENDING' and facts['cleanup']=='DIRECT_CHILDREN_JOINED' else 1


if __name__=='__main__':sys.exit(main())
