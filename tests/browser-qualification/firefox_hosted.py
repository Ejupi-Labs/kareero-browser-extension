"""Draft separate Firefox hosted controller; no work occurs on import."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import time

import firefox_identity
import firefox_panel_inspection as inspection
import firefox_runtime

BASE=Path(__file__).parent
SPEC=importlib.util.spec_from_file_location('hosted_browser_common',BASE/'hosted.py')
common=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(common)

FIREFOX_DEB_URL='https://launchpadlibrarian.net/885963225/firefox_161.0+build1-0ubuntu0.24.04.1~mt1_arm64.deb'
FIREFOX_DEB_SHA='7f3c1519d30a670baa742e3999b5080703accc78e1ac3c8742988eb197e87126'
FIREFOX_DEB_SIZE=83581930
FIREFOX_BINARY_SHA='ee95398ca1cf435822b5a8e92a04108320f849dc1a1d9b6275c1f2c0f4d17a70'
FIREFOX_BINARY_SIZE=549384

XPI_SHA=firefox_identity.XPI_SHA256
STAGES={'PREFLIGHT','TEMPORARY_INSTALL','OWNED_LISTING','FIRST_TOOLBAR_OPEN','POINTER_READ','KEYBOARD_REOPEN_AND_READ','COMPLETE'}
FACTS={'packageChannel':'ABOUT_DEBUGGING_TEMPORARY_XPI','initialPreview':'EMPTY_OBSERVED',
       'firstEscape':'LISTING_CONTEXT_OBSERVED','keyboardOpen':'NAMED_ACTION_AND_POPUP_OBSERVED',
       'readFocus':'NAMED_FOCUS_OBSERVED','readEnter':'NATIVE_DISPATCH_RETURNED',
       'preview':'SYNTHETIC_PROVENANCE_FIELDS_OBSERVED','secondEscape':'LISTING_CONTEXT_OBSERVED'}
SESSION_REASONS={'ACCOUNT_UNAVAILABLE','SCOPE_UNAVAILABLE','DBUS_PATH_UNAVAILABLE','NETWORK_SCOPE_UNAVAILABLE',
 'PACKAGE_BINDING_UNAVAILABLE','SCOPED_FILE_UNAVAILABLE','XPI_UNAVAILABLE','HOST_ABSENCE_UNAVAILABLE',
 'XAUTH_UNAVAILABLE','DISPLAY_UNAVAILABLE','RELAY_LISTENER_UNAVAILABLE','FIXTURE_READER_CLEANUP_UNCONFIRMED',
 'FIXTURE_READER_DEADLINE','FIXTURE_RECEIPT_UNAVAILABLE','FIXTURE_LISTING_UNAVAILABLE','FIREFOX_PROCESS_EXITED',
 'OUTER_SCOPE_ATTESTATION_UNAVAILABLE','DRIVER_RECEIPT_UNAVAILABLE','DRIVER_DEADLINE',
 'NORMAL_CLOSE_UNCONFIRMED','FIREFOX_RECHECK_UNAVAILABLE','XPI_RECHECK_UNAVAILABLE','JOURNEY_INCOMPLETE','POINTER_LIBRARY_UNAVAILABLE','POINTER_XRES_LIBRARY_UNAVAILABLE',
 'OWNED_PROCESS_CUSTODY_UNKNOWN','OWNED_PROCESS_UNAVAILABLE','SESSION_UNAVAILABLE'}
DRIVER_REASONS={'NONROOT_SCOPE_UNAVAILABLE','SCOPED_FILE_UNAVAILABLE','SCOPE_UNAVAILABLE','DISPLAY_SCOPE_UNAVAILABLE',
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
 'EXPLICIT_LINUX_SCOPE_REQUIRED','DEPENDENCY_UNAVAILABLE','HOSTED_INTERACTION_UNAVAILABLE','DRIVER_RECEIPT_UNAVAILABLE'}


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

DRIVER_REASONS.update(PANEL_ACTION_FAILURES)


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

SESSION_BINDINGS = {
    'dbus':'OWNED_PATH_SOCKET', 'accessibility':'GNOME_ACCESSIBILITY_REQUESTED','network':'LOOPBACK_ONLY',
    'dockerSocket':'HIDDEN','fixture':'STOCK_HTML_MATCHED_IN_BROWSER_NAMESPACE','hostAbsent':'SCOPED_DISCOVERY_EMPTY',
    'nativeMessaging':'NOT_REQUESTED','outerBinding':'OWNER_SCOPE_VERIFIED','content':'HOST_CONTENT_SECCOMP_2',
    'contentAfter':'HOST_CONTENT_SECCOMP_2','cleanup':'DIRECT_CHILDREN_JOINED','pointerLibrary':'LIBX11_LOADED',
    'pointerXresLibrary':'LIBXRES_LOADED','normalClose':'WM_REQUEST_EXIT_ZERO_WINDOW_ABSENT',
}


def project_inspection_session(value):
    out = {'outcome':'INCOMPLETE'}
    if type(value) is not dict or value.get('schema') != 'firefox-browser-session-v1':
        return out
    for key, expected in SESSION_BINDINGS.items():
        if value.get(key) == expected:
            out[key] = expected
    if value.get('stage') in ('PREFLIGHT','JOURNEY','HANDOFF'):
        out['sessionStage'] = value['stage']
    if type(value.get('reason')) is str and value['reason'] in SESSION_REASONS:
        out['sessionReason'] = value['reason']
    journey = value.get('journey')
    readback = inspection.driver_readback(journey)
    if (set(value) == {*SESSION_BINDINGS,'schema','stage','outcome','journey'}
            and value['outcome'] == 'INSPECTION_CLEANUP_PENDING' and value['stage'] == 'HANDOFF'
            and all(out.get(k) == v for k,v in SESSION_BINDINGS.items()) and readback is not None):
        out.update(outcome='PANEL_INSPECTED_PENDING_OUTER_CUSTODY',journey=readback)
    elif (type(journey) is dict and journey.get('outcome') == 'INCOMPLETE'
          and type(journey.get('reason')) is str and journey['reason'] in (*DRIVER_REASONS,'PANEL_INSPECTION_UNAVAILABLE','DRIVER_RECEIPT_UNAVAILABLE')
          and journey.get('stage') in ('PREFLIGHT','TEMPORARY_INSTALL','OWNED_LISTING','PANEL_INSPECTION')):
        out.update(driverStage=journey['stage'],driverReason=journey['reason'])
    return out


def project_session(value):
    out={'outcome':'INCOMPLETE','stage':'PREFLIGHT'}
    if type(value) is not dict or value.get('schema')!='firefox-browser-session-v1':
        return out
    if type(value.get('stage')) is str and value['stage'] in ('PREFLIGHT','JOURNEY','HANDOFF'):
        out['sessionStage']=value['stage']
    if type(value.get('reason')) is str and value['reason'] in SESSION_REASONS:
        out['sessionReason']=value['reason']
    expected={'dbus':'OWNED_PATH_SOCKET','accessibility':'GNOME_ACCESSIBILITY_REQUESTED','network':'LOOPBACK_ONLY','dockerSocket':'HIDDEN',
              'fixture':'STOCK_HTML_MATCHED_IN_BROWSER_NAMESPACE','hostAbsent':'SCOPED_DISCOVERY_EMPTY',
              'nativeMessaging':'NOT_REQUESTED','outerBinding':'OWNER_SCOPE_VERIFIED',
              'content':'HOST_CONTENT_SECCOMP_2','contentAfter':'HOST_CONTENT_SECCOMP_2',
              'cleanup':'DIRECT_CHILDREN_JOINED'}
    for key,item in expected.items():
        if value.get(key)==item:out[key]=item
    if value.get('pointerLibrary')=='LIBX11_LOADED':out['pointerLibrary']='LIBX11_LOADED'
    if value.get('pointerXresLibrary')=='LIBXRES_LOADED':out['pointerXresLibrary']='LIBXRES_LOADED'
    driver=value.get('journey') if type(value.get('journey')) is dict else {}
    if type(driver.get('stage')) is str and driver['stage'] in STAGES:out['stage']=driver['stage']
    if driver.get('inputVariant') not in (None,'POINTER'):return out
    if type(driver.get('reason')) is str and driver['reason'] in DRIVER_REASONS and readback_reason_valid(driver,out.get('stage')) and (driver['reason']!='POINTER_PREVIEW_ONLY' or pointer_preview_qualified(driver)):out['driverReason']=driver['reason']
    evidence=project_install_evidence(driver,out['stage']) if 'installEvidence' in driver else None
    if evidence is not None:
        out['installEvidence']=evidence
        if driver.get('temporaryItem') in ('DIAGNOSTIC_REBOUND','UNAVAILABLE'):out['temporaryItem']=driver['temporaryItem']
        if evidence['after']=='ACTIVE_MATCH' and driver.get('inputVariant')=='KEYBOARD':
            out['inputVariant']='KEYBOARD'
            for key in ('firstPopupProgress','reopenPopupProgress'):
                if key in driver:out[key]=driver[key]
        if evidence['after']=='ACTIVE_MATCH' and driver.get('inputVariant')=='POINTER':
            out['inputVariant']='POINTER'
            for key in ('pointerProgress','pointerInitialPreview','pointerPreview'):
                if key in driver:out[key]=driver[key]
            gate=project_pointer_gate(driver.get('pointerGateDiagnostic'),out['stage'],driver.get('reason'),driver.get('pointerProgress'))
            if gate is not None:out['pointerGateDiagnostic']=gate
            if driver.get('outcome')=='INCOMPLETE':
                menu=project_pointer_menu(driver.get('pointerMenuDiagnostic'),out['stage'],driver.get('reason'),driver.get('pointerProgress'))
                if menu is not None:out['pointerMenuDiagnostic']=menu
                trace=project_pointer_settlement(driver.get('pointerSettlementTrace'),out['stage'],driver.get('reason'),driver.get('pointerProgress'))
                if trace is not None:out['pointerSettlementTrace']=trace
    progress=qualified_install_progress(driver,out['stage'])
    if progress is not None:out['installProgress']=progress
    chooser=driver.get('chooserProgress')
    if (driver.get('outcome')=='INCOMPLETE' and out['stage']=='TEMPORARY_INSTALL'
            and progress=='CHOOSER_BOUND' and type(chooser) is str and chooser in ('CTRL_L_ENTERED','CTRL_L_DISPATCHED','LOCATION_WAIT_ENTERED','LOCATION_BOUND','LOCATION_RECHECK_ENTERED','LOCATION_RECHECK_BOUND','SELECT_ALL_ENTERED','SELECT_ALL_DISPATCHED','SELECTION_CHECK_1_ENTERED','SELECTION_CHECK_1_BOUND','SELECTION_CHECK_2_ENTERED','SELECTION_CHECK_2_BOUND','TYPE_ENTERED','TYPE_DISPATCHED','READBACK_ENTERED','READBACK_BOUND')):
        out['chooserProgress']=chooser
    if (driver.get('outcome')=='INCOMPLETE' and out['stage']=='TEMPORARY_INSTALL'
            and progress=='ORIGINAL_PARENT_FOREGROUND_BOUND' and (driver.get('reason')=='TEMPORARY_CARD_UNAVAILABLE'
                 or (evidence is not None and evidence['after']!='ACTIVE_MATCH' and driver.get('temporaryItem')=='DIAGNOSTIC_REBOUND'))):
        diagnostic=project_card_diagnostic(driver.get('cardDiagnostic'))
        if diagnostic is not None:out['cardDiagnostic']=diagnostic
    if evidence is not None and evidence['after']=='ACTIVE_MATCH':
        for key,item in FACTS.items():
            if driver.get(key)==item:out[key]=item
        for key in ('popupNativeWidth','popupNativeHeight'):
            if type(driver.get(key)) is int and 0<driver[key]<=8192:out[key]=driver[key]
    if (value.get('outcome')=='POINTER_PREVIEW_CLEANUP_PENDING' and pointer_preview_qualified(driver)
            and set(expected)<=out.keys() and out.get('pointerLibrary')=='LIBX11_LOADED'
            and out.get('pointerXresLibrary')=='LIBXRES_LOADED'):
        out['outcome']='POINTER_OBSERVED_PENDING_OUTER_CUSTODY'
    return out


def scope_result(code, result, phase, previous):
    if (code!=0 or phase not in ('pre','post') or type(result) is not dict
            or set(result)!={'outcome','binding'} or result['outcome']!='FIREFOX_SCOPE_MATCHED'
            or type(result['binding']) is not str or re.fullmatch(r'[0-9a-f]{64}',result['binding']) is None):
        return 'UNAVAILABLE'
    if phase=='post' and result['binding']!=previous:return 'CHANGED'
    return 'MATCHED'


def xpi_result(result):
    return (result['binding'] if type(result) is dict and set(result)=={'outcome','binding'}
            and result['outcome']=='XPI_BOUND' and type(result['binding']) is str
            and re.fullmatch(r'[0-9a-f]{64}',result['binding']) else None)


def prepare_public_source(work):
    source=work/'public-source'
    common.run(['/usr/bin/git','clone','--no-checkout',common.PUBLIC_REPO,str(source)],'PUBLIC_SOURCE_UNAVAILABLE',timeout=180)
    common.run(['/usr/bin/git','-C',str(source),'fetch','--depth=1','origin',common.PUBLIC_COMMIT],'PUBLIC_SOURCE_UNAVAILABLE',timeout=180)
    common.run(['/usr/bin/git','-C',str(source),'-c','core.hooksPath=/dev/null','checkout','--detach',common.PUBLIC_COMMIT],
               'PUBLIC_SOURCE_UNAVAILABLE',timeout=30)
    head=common.run(['/usr/bin/git','-C',str(source),'rev-parse','HEAD'],'PUBLIC_SOURCE_UNAVAILABLE',output=True).strip()
    status=common.run(['/usr/bin/git','-C',str(source),'status','--porcelain','--untracked-files=all'],
                      'PUBLIC_SOURCE_UNAVAILABLE',output=True)
    common.need(head==common.PUBLIC_COMMIT.encode() and not status,'PUBLIC_SOURCE_MISMATCH')
    output=work/'packages';output.mkdir(mode=0o700)
    common.run(['/usr/bin/pwsh','-NoLogo','-NoProfile','-File',str(source/'tools/package.ps1'),
                '-OutputDirectory',str(output)],'PACKAGE_BUILD_UNAVAILABLE',timeout=60)
    raw=common.run([sys.executable,'-I','-B',str(BASE/'package-evidence.py'),'firefox'],
                   'PACKAGE_EVIDENCE_UNAVAILABLE',cwd=output,output=True)
    result=json.loads(raw)
    common.need(type(result) is dict and result.get('outcome')=='APPROVED_ARCHIVE' and result.get('engine')=='firefox'
                and result.get('sha256')==XPI_SHA,'PACKAGE_EVIDENCE_MISMATCH')
    archive=(output/'approved-kareero-firefox.xpi').read_bytes()
    common.need(firefox_identity.approved_xpi(archive),'PACKAGE_EVIDENCE_MISMATCH')
    return archive

# Pinned by the final carrier; this draft cannot run until exact review.
PINS={
    'hosted.py': 'f193c75ca3c0b80d8c0b63866ab04f7924ff99fa40fd0f01bfae86ff88a558d6',
    'scope-probe.py': 'd1e29d3135b73e528fe0a72e24f2197e2eb731317770a0d9e8fc85cd6dd64b2e',
    'browser_common.py': '29ed4551dbdd19699aace0674fb7fe5d638e58e0ab55f46c5a45db7b28cd44cb',
    'fixture-owner.py': '650ae0cd5007f25dc12e5a39a7c2c4b129ed72b341a320a071f0f365dc167f24',
    'fixture.compose.yml': '24b61f6e3caa3822396b98bbbf1f8ef103a5a54b75b0663075d6b4e3e55f0bfb',
    'fixture-gateway.conf': 'e1ebe3486349bb8b14272e56b9cc0a918d1e042ddb03dbeb0acf4451fc0a3b15',
    'fixture-bootstrap.sql': '7fab5f1d54574129ea4cca174c2ab11b174c74e913e57de27a1c790eeb600ff2',
    'fixture-seed.py': '2f3bba3762795bfb22b02dc1eba8a516ec298a26357f7ed0364129e48d77bfd3',
    'fixture-config.py': '69323d8fe07d4e1fb5e4c0640e3636a6ed72a94ef5790bed3884c448c77b1f5c',
    'relay.py': '79b8225990a2332b79085ab97cef8a2905740748027096cfee503fcd1e85c871',
    'fixture-evidence.py': 'f87feded69133651473f61ee9115fd2b0a9f50e7a896bdf7d9a6338f161bfbda',
    'package-evidence.py': 'cc4f07f1578937dea0d20a86d890025d3bfae4d407e37c60e9a47a1bf21c144b',
    'netns-forward.py': 'c4defb4b7cb37fe654381cc56d1b3d23268071342c1bb50ccc8b76423bb265eb',
    'firefox-cgroup-launch.sh': '2bbe99c9be3a657e2fa45be666409d269349556f71fe3ffdf64699d2af41f4ff',
    'firefox-browser-namespace.sh': 'b815218ed40bfc3d7171ebc1ced576bfac961a1f7888e6a9d92f9d8903c81251',
    'firefox-dbus-daemon.sh': 'e77924a2ea8e6e177c3472bedec5a9a46560f5cf54d1a4fa0dbb3beed980dd7f',
    'firefox_session.py': 'e66d7b5c8b760406145cf949fd4375d2888ff48bd109b929139a4ab7035681f7',
    'firefox-journey.py': 'c9881529fcad687521f7056576879c8e6e0fe370b469326ba1088287b2d048cd',
    'firefox_identity.py': 'fedad0b7f555c40cf95f013bc4a1b0e8a29a24e7b2092a24553293f937a3576b',
    'firefox_panel_inspection.py': 'd8c6d1b3f7d02729bc8ecc8470429940c66ec1fd7085050c18cee6e9aa775495',
    'firefox_runtime.py': '7dddff8b23fb7819bb544ebc57de6dcce1b3e1445e33db70db8578a8a7248d61',
    'firefox_scope_probe.py': '60237ebf22ca8b37414e63137582356ae6f4ab7c9e75706cacce3e8127b103e9',
}


def pinned_inputs():
    common.need(bool(PINS),'SOURCE_PIN_MISMATCH')
    for name,digest in PINS.items():
        path=BASE/name;item=path.lstat()
        common.need(stat.S_ISREG(item.st_mode) and not path.is_symlink() and common.file_hash(path)==digest,
                    'SOURCE_PIN_MISMATCH')


def root_call(token,uid,operation):
    raw=common.run(['/usr/bin/python3','-B',str(BASE/'firefox_scope_probe.py'),operation,token,str(uid)],
                   'FIREFOX_SCOPE_UNAVAILABLE',privileged=True,output=True,timeout=15)
    return json.loads(raw)


def write_config(scope,gid,package):
    target=scope/'firefox-config.json'
    data={'binaryPath':package['binaryPath'],'sha256':package['sha256']}
    fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o640)
    with os.fdopen(fd,'wb') as stream:stream.write(json.dumps(data,separators=(',',':')).encode())
    os.chmod(target,0o640);info=target.lstat()
    common.need(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_gid==gid and info.st_nlink==1,
                'PACKAGE_BINDING_UNAVAILABLE',unknown=True)


def _archive_identity(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as leaf:
        info=os.fstat(leaf.fileno())
        common.need(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and info.st_nlink==1
                    and info.st_size==FIREFOX_DEB_SIZE and not stat.S_IMODE(info.st_mode)&0o022,
                    'FIREFOX_ARCHIVE_MISMATCH')
        digest=hashlib.sha256()
        while chunk:=leaf.read(1024*1024):digest.update(chunk)
        after=os.fstat(leaf.fileno()); current=path.lstat()
        identify=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
        common.need(identify(info)==identify(after)==identify(current) and digest.hexdigest()==FIREFOX_DEB_SHA,
                    'FIREFOX_ARCHIVE_MISMATCH')
        return identify(info)


def archive_identity(path):
    try:return _archive_identity(path)
    except (OSError,ValueError):raise common.Stop('FIREFOX_ARCHIVE_MISMATCH')


def archive_download_attempt(payload):
    # The build's immutable Launchpad file URL is the final HTTPS response.
    # Write package bytes to the private file and only curl's three-digit status to stderr.
    args = ['/usr/bin/curl','--disable','--silent','--fail','--noproxy','*','--proto','=https',
            '--connect-timeout','15','--max-time','480','--max-filesize',str(FIREFOX_DEB_SIZE),
            '--write-out','%{stderr}%{http_code}','--output','-',FIREFOX_DEB_URL]
    try:
        response = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=payload, stderr=subprocess.PIPE,
                                  check=False, timeout=485)
    except subprocess.TimeoutExpired:
        return {'http':'UNAVAILABLE','transfer':'DEADLINE'}, True
    except OSError:
        return {'http':'UNAVAILABLE','transfer':'LOCAL_ERROR'}, False
    status = response.stderr if re.fullmatch(rb'[1-5][0-9]{2}',response.stderr) else None
    http = status.decode('ascii') if status else 'UNAVAILABLE'
    codes = {0:'RETURNED',6:'RESOLVE_FAILED',7:'CONNECT_FAILED',18:'INCOMPLETE',22:'HTTP_ERROR',
             28:'TIMED_OUT',35:'TLS_FAILED',56:'RECEIVE_FAILED',60:'TLS_FAILED',63:'TOO_LARGE'}
    transfer = codes.get(response.returncode,'FAILED')
    retry = (transfer == 'HTTP_ERROR' and http in ('408','500','502','503','504')
             or (http in ('UNAVAILABLE','200') and transfer in
                 ('RESOLVE_FAILED','CONNECT_FAILED','INCOMPLETE','TIMED_OUT','RECEIVE_FAILED')))
    return {'http':http,'transfer':transfer}, retry


def download_firefox(path, attempts):
    # A failed GET may be repeated once before installation. Never retry bad bytes,
    # an unexpected destination/status, or any install or browser operation.
    for index in range(2):
        try:
            with path.open('xb') as payload:
                observation, retry = archive_download_attempt(payload)
        except FileExistsError:
            raise common.Stop('FIREFOX_ARCHIVE_MISMATCH') from None
        attempts.append(observation)
        if observation == {'http':'200','transfer':'RETURNED'}:
            return archive_identity(path)
        if not retry or index:
            break
        path.unlink()
        time.sleep(1)
    raise common.Stop('FIREFOX_DOWNLOAD_UNAVAILABLE')


def require_installed_firefox():
    current=common.run(['/usr/bin/dpkg-query','-W','-f=${db:Status-Abbrev}|${Version}|${Architecture}','firefox'],
                       'FIREFOX_EXISTING_PACKAGE_UNAVAILABLE',output=True)
    common.need(current==('ii |'+firefox_runtime.EXPECTED_VERSION+'|arm64').encode(),
                'FIREFOX_EXISTING_PACKAGE_MISMATCH')


def reinstall_guard(package, version, architecture, digest, witness, uid, gid):
    # APT v1 passes one archive path per line while it holds the package-manager lock.
    # A skipped transaction invokes no unpack hook. Create the witness as the runner.
    query = shlex.join(['/usr/bin/dpkg-query','-W','-f=${db:Status-Abbrev}|${Version}|${Architecture}',package])
    record = shlex.join(['/usr/bin/setpriv','--reuid',str(uid),'--regid',str(gid),'--clear-groups',
                         '--no-new-privs','--','/usr/bin/mkdir','-m','0700','--',str(witness)])
    expected = shlex.quote('ii |' + version + '|' + architecture)
    expected_hash = shlex.quote(digest + '  -')
    return ('set -eu; IFS= read -r archive; if IFS= read -r extra; then exit 1; fi; '
            f'test "$({query})" = {expected}; '
            f'test "$(/usr/bin/sha256sum < "$archive")" = {expected_hash}; exec {record}')


def reinstall_existing_firefox(deb):
    witness = deb.parent / 'firefox-reinstall-selected'
    common.need(not os.path.lexists(witness), 'FIREFOX_INSTALL_UNAVAILABLE')
    hook = reinstall_guard('firefox',firefox_runtime.EXPECTED_VERSION,'arm64',FIREFOX_DEB_SHA,
                           witness,os.geteuid(), os.getegid())
    require_installed_firefox()
    common.run(['/usr/bin/env','DEBIAN_FRONTEND=noninteractive','/usr/bin/apt-get','-y','--reinstall',
                '--only-upgrade','--no-remove','--no-install-recommends','-o','DPkg::Pre-Install-Pkgs::='+hook,
                'install',str(deb)], 'FIREFOX_INSTALL_UNAVAILABLE',privileged=True,timeout=600)
    require_installed_firefox()
    try:
        info = witness.lstat()
        common.need(stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode)==0o700
                    and info.st_uid==os.geteuid() and info.st_gid==os.getegid(),'FIREFOX_INSTALL_UNAVAILABLE')
    except OSError:
        raise common.Stop('FIREFOX_INSTALL_UNAVAILABLE') from None


def install_pinned_firefox(work, attempts=None):
    require_installed_firefox()
    deb=work/'firefox-arm64.deb'
    common.need(not os.path.lexists(deb),'FIREFOX_ARCHIVE_MISMATCH')
    identity=download_firefox(deb, [] if attempts is None else attempts)
    for field,expected in (('Package','firefox'),('Version',firefox_runtime.EXPECTED_VERSION),('Architecture','arm64')):
        got=common.run(['/usr/bin/dpkg-deb','-f',str(deb),field],'FIREFOX_ARCHIVE_MISMATCH',output=True)
        common.need(got==expected.encode()+b'\n','FIREFOX_ARCHIVE_MISMATCH')
    unpacked=work/'firefox-unpacked';unpacked.mkdir(mode=0o700)
    common.run(['/usr/bin/dpkg-deb','-x',str(deb),str(unpacked)],'FIREFOX_ARCHIVE_MISMATCH',timeout=60)
    try:
        extracted=(unpacked/'usr/lib/firefox/firefox').resolve(strict=True)
        common.need(extracted.is_relative_to(unpacked.resolve(strict=True)) and extracted.is_file(),
                    'FIREFOX_ARCHIVE_MISMATCH')
        item=extracted.lstat()
    except (OSError,ValueError):raise common.Stop('FIREFOX_ARCHIVE_MISMATCH')
    common.need(stat.S_ISREG(item.st_mode) and item.st_uid==os.geteuid() and item.st_nlink==1
                and not stat.S_IMODE(item.st_mode)&0o022 and item.st_size==FIREFOX_BINARY_SIZE,
                'FIREFOX_ARCHIVE_MISMATCH')
    extracted_identity=(item.st_dev,item.st_ino,item.st_size,item.st_mtime_ns,item.st_ctime_ns)
    binary_sha=common.file_hash(extracted)
    common.need(binary_sha==FIREFOX_BINARY_SHA,'FIREFOX_ARCHIVE_MISMATCH')
    common.need(archive_identity(deb)==identity,'FIREFOX_ARCHIVE_MISMATCH')
    common.run(['/usr/bin/env','DEBIAN_FRONTEND=noninteractive','/usr/bin/apt-get','-qq','update'],
               'APT_UNAVAILABLE',privileged=True,timeout=420)
    reinstall_existing_firefox(deb)
    common.run(['/usr/bin/env','DEBIAN_FRONTEND=noninteractive','/usr/bin/apt-get','-y','--no-install-recommends',
                'install','xvfb','xauth','x11-utils','xdotool','wmctrl','openbox','python3-gi','gir1.2-atspi-2.0',
                'at-spi2-core','dbus-x11','iproute2','libx11-6','libxres1'],'APT_UNAVAILABLE',privileged=True,timeout=600)
    common.need(archive_identity(deb)==identity,'FIREFOX_ARCHIVE_MISMATCH')
    try:final=extracted.lstat()
    except OSError:raise common.Stop('FIREFOX_ARCHIVE_MISMATCH')
    common.need(stat.S_ISREG(final.st_mode) and not extracted.is_symlink()
                and (final.st_dev,final.st_ino,final.st_size,final.st_mtime_ns,final.st_ctime_ns)==extracted_identity
                and common.file_hash(extracted)==binary_sha,'FIREFOX_ARCHIVE_MISMATCH')
    return binary_sha


def inspect_bound_package(facts,binary):
    try:
        return firefox_runtime.inspect_package(binary)
    except firefox_runtime.PackageUnavailable as exc:
        if exc.stage in firefox_runtime.PACKAGE_STAGES:
            facts['packageCheck']=exc.stage
        else:
            facts['packageCheck']='UNKNOWN'
        raise common.Stop('FIREFOX_PACKAGE_UNAVAILABLE')
    except (OSError,ValueError,subprocess.SubprocessError):
        facts['packageCheck']='UNKNOWN'
        raise common.Stop('FIREFOX_PACKAGE_UNAVAILABLE')


CODE_LEAVES=('browser_common.py','firefox_identity.py','firefox_panel_inspection.py','firefox_session.py','firefox-journey.py')


def code_inventory(scope,gid):
    root=scope/'firefox-code';info=root.lstat()
    common.need(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and info.st_gid==gid
                and stat.S_IMODE(info.st_mode)==0o750 and set(os.listdir(root))==set(CODE_LEAVES),
                'FIREFOX_CODE_CUSTODY_UNAVAILABLE')
    inventory=[(info.st_dev,info.st_ino,info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode))]
    for name in CODE_LEAVES:
        path=root/name;fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as leaf:
            first=os.fstat(leaf.fileno())
            common.need(stat.S_ISREG(first.st_mode) and first.st_uid==os.geteuid() and first.st_gid==gid
                        and first.st_nlink==1 and stat.S_IMODE(first.st_mode)==0o640 and 0<first.st_size<=1048576,
                        'FIREFOX_CODE_CUSTODY_UNAVAILABLE')
            digest=hashlib.sha256()
            while chunk:=leaf.read(65536):digest.update(chunk)
            last=os.fstat(leaf.fileno());current=path.lstat()
            key=lambda x:(x.st_dev,x.st_ino,x.st_uid,x.st_gid,x.st_size,x.st_mtime_ns,x.st_ctime_ns,stat.S_IMODE(x.st_mode))
            common.need(key(first)==key(last)==key(current) and digest.hexdigest()==PINS[name],
                        'FIREFOX_CODE_CUSTODY_UNAVAILABLE')
            inventory.append(key(first))
    final=root.lstat()
    common.need((final.st_dev,final.st_ino,final.st_uid,final.st_gid,stat.S_IMODE(final.st_mode))==inventory[0]
                and set(os.listdir(root))==set(CODE_LEAVES),'FIREFOX_CODE_CUSTODY_UNAVAILABLE')
    return tuple(inventory)


def project_diagnostic(value):
    keys={'daemonEntered','daemonExec','pythonEntered','receiptWritten'}
    if (type(value) is not dict or set(value)!={'outcome','markers','receipt'} or value['outcome']!='DIAGNOSTIC_READ'
            or type(value['markers']) is not dict or set(value['markers'])!=keys
            or any(type(value['markers'][key]) is not str or value['markers'][key] not in ('PRESENT','MISSING','INVALID') for key in keys)
            or type(value['receipt']) is not str or value['receipt'] not in ('VALID','MISSING','INVALID')):
        return None
    return {'markers':dict(value['markers']),'receipt':value['receipt']}


def cgroup_sample(path,identity):
    """Read only the owned cgroup's bounded populated state, preserving uncertainty."""
    try:
        before=path.lstat()
        if not stat.S_ISDIR(before.st_mode) or (before.st_dev,before.st_ino)!=identity:
            return 'IDENTITY_CHANGED'
        fd=os.open(path/'cgroup.events',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as leaf:raw=leaf.read(4097)
        after=path.lstat()
        if not stat.S_ISDIR(after.st_mode) or (after.st_dev,after.st_ino)!=identity:
            return 'IDENTITY_CHANGED'
        if len(raw)>4096:return 'UNAVAILABLE'
        rows=[line.split() for line in raw.splitlines()]
        if any(len(row)!=2 for row in rows):return 'UNAVAILABLE'
        populated=[row[1] for row in rows if row[0]==b'populated']
        if populated==[b'0']:return 'EMPTY'
        if populated==[b'1']:return 'POPULATED'
    except (OSError,ValueError):pass
    return 'UNAVAILABLE'


def bounded_uid_sample(uid,timeout):
    try:
        code,output=common.run(['/usr/bin/python3','-B',str(BASE/'scope-probe.py'),'--uid-empty',str(uid)],
                               'UID_SCAN_UNAVAILABLE',privileged=True,output=True,timeout=timeout,
                               accepted=(0,1,2),with_status=True)
        data=json.loads(output);expected={0:'UID_EMPTY',1:'UID_PRESENT',2:'UID_SCAN_UNAVAILABLE'}
        if type(data) is dict and data=={'outcome':expected[code]}:return expected[code]
    except (common.Stop,ValueError,UnicodeError,KeyError,TypeError):pass
    return 'UID_SCAN_UNAVAILABLE'


def settle_family(path,identity,uid,*,seconds=20):
    """Resample without signals; each UID scan fits inside the remaining budget."""
    deadline=time.monotonic()+seconds
    last={'outcome':'TIMED_OUT','cgroup':'NOT_SAMPLED','uid':'NOT_SAMPLED'}
    while True:
        last['uid']='NOT_SAMPLED'
        first=cgroup_sample(path,identity);last['cgroup']=first
        if first=='IDENTITY_CHANGED':last['outcome']='IDENTITY_CHANGED';return last
        if first=='UNAVAILABLE':last['outcome']='UNAVAILABLE'
        elif first=='POPULATED':last['outcome']='TIMED_OUT'
        elif first=='EMPTY':
            remaining=deadline-time.monotonic()
            # Reserve seven seconds for the privileged helper's bounded cleanup.
            if remaining<15:return last
            last['uid']=bounded_uid_sample(uid,min(15,remaining-7))
            after=cgroup_sample(path,identity);last['cgroup']=after
            if after=='IDENTITY_CHANGED':last['outcome']='IDENTITY_CHANGED';return last
            if after=='UNAVAILABLE' or last['uid']=='UID_SCAN_UNAVAILABLE':last['outcome']='UNAVAILABLE'
            elif after=='EMPTY' and last['uid']=='UID_EMPTY' and time.monotonic()<=deadline:
                last['outcome']='SETTLED';return last
            else:last['outcome']='TIMED_OUT'
        else:
            last['cgroup']='UNAVAILABLE';last['outcome']='UNAVAILABLE'
        remaining=deadline-time.monotonic()
        if remaining<=0:return last
        time.sleep(min(.2,remaining))


def pointer_custody_ok(session):
    return (session.get('inputVariant')=='POINTER' and session.get('stage')=='POINTER_READ'
            and session.get('driverReason')=='POINTER_PREVIEW_ONLY' and session.get('pointerLibrary')=='LIBX11_LOADED'
            and session.get('pointerXresLibrary')=='LIBXRES_LOADED'
            and (gate:=project_pointer_gate(session.get('pointerGateDiagnostic'),'POINTER_READ',session.get('driverReason'),session.get('pointerProgress'))) is not None
            and gate['phase']=='READY' and gate['xres']=='OWNED'
            and session.get('installEvidence')=={'view':'ABOUT_SUPPORT','before':'ABSENT','after':'ACTIVE_MATCH','popupOrigin':'NAMED_POPUP_MATCH'}
            and session.get('packageChannel')=='ABOUT_DEBUGGING_TEMPORARY_XPI'
            and session.get('pointerProgress')=='PREVIEW_OBSERVED' and session.get('pointerInitialPreview')=='EMPTY_OBSERVED'
            and session.get('pointerPreview')=='SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'
            and not any(k in session for k in ('firstPopupProgress','reopenPopupProgress','keyboardMethod','keyboardProgress','keyboardRoute',*tuple(FACTS)[1:],'popupNativeWidth','popupNativeHeight')))


def complete_custody(facts, session_terminal, scope_joined, scope_rechecked, browser_closed, fixture_closed, *, inspect_panel=False):
    session = facts.get('session')
    return (facts.get('stage')=='POSTFLIGHT' and type(session) is dict
            and ((inspect_panel and facts.get('fixtureCleanup') == 'CLOSED' and session.get('outcome') == 'PANEL_INSPECTED_PENDING_OUTER_CUSTODY'
                  and all(session.get(k) == v for k,v in SESSION_BINDINGS.items())
                  and inspection.driver_readback(session.get('journey')) is not None)
                 or (not inspect_panel and session.get('outcome') == 'POINTER_OBSERVED_PENDING_OUTER_CUSTODY'
                     and pointer_custody_ok(session)))
            and facts.get('firefoxScope')=='PRE_AND_POST_MATCHED' and facts.get('package')=='APPROVED_XPI'
            and facts.get('codeCustody')=='EXACT_BEFORE_AFTER'
            and facts.get('sessionDiagnostic')=={'markers':{k:'PRESENT' for k in ('daemonEntered','daemonExec','pythonEntered','receiptWritten')},'receipt':'VALID'}
            and facts.get('firefoxPackage')=='EXACT_DEB_EXECUTABLE_BOUND' and facts.get('firefoxArchive')=='EXACT_DEB_REINSTALLED' and facts.get('wrapperStage')=='DBUS_START'
            and facts.get('wrapperExit')=='EXIT_ZERO' and facts.get('privateForwarding') in ('ALREADY_DISABLED','CHANGED_TO_DISABLED')
            and facts.get('familySettlement')=={'outcome':'SETTLED','cgroup':'EMPTY','uid':'UID_EMPTY'}
            and session_terminal and scope_joined and scope_rechecked
            and browser_closed and fixture_closed and facts.get('cgroupCleanup')=='CLOSED'
            and facts.get('browserCleanup')=='CGROUP_AND_UID_EMPTY' and facts.get('xpiCustody')=='EXACT_PACKAGE_BEFORE_AFTER'
            and facts.get('hostForwarding')=='UNCHANGED' and facts.get('relayCleanup')=='JOINED'
            and facts.get('scopeCleanup')=='CLOSED' and facts.get('accountCleanup')=='REMOVED'
            and facts.get('workCleanup')=='CLOSED')


def settle_trace_custody(facts,session_terminal,scope_joined,scope_rechecked,browser_closed,fixture_closed):
    """Publish the optional trace only after the actual terminal owner handback."""
    session=facts.get('session')
    if type(session) is not dict or 'pointerSettlementTrace' not in session:return
    good=(session_terminal and scope_joined and scope_rechecked and browser_closed and fixture_closed
          and facts.get('outcome')=='INCOMPLETE' and facts.get('reason')=='FIREFOX_JOURNEY_INCOMPLETE'
          and facts.get('wrapperStage')=='DBUS_START' and facts.get('wrapperExit')=='EXIT_ONE'
          and facts.get('privateForwarding') in ('ALREADY_DISABLED','CHANGED_TO_DISABLED')
          and facts.get('sessionDiagnostic')=={'markers':{k:'PRESENT' for k in ('daemonEntered','daemonExec','pythonEntered','receiptWritten')},'receipt':'VALID'}
          and facts.get('firefoxScope')=='PRE_AND_POST_MATCHED' and facts.get('package')=='APPROVED_XPI'
          and facts.get('codeCustody')=='EXACT_BEFORE_AFTER' and facts.get('xpiCustody')=='EXACT_PACKAGE_BEFORE_AFTER'
          and facts.get('firefoxPackage')=='EXACT_DEB_EXECUTABLE_BOUND' and facts.get('firefoxArchive')=='EXACT_DEB_REINSTALLED'
          and facts.get('familySettlement')=={'outcome':'SETTLED','cgroup':'EMPTY','uid':'UID_EMPTY'}
          and facts.get('browserCleanup')=='CGROUP_AND_UID_EMPTY' and facts.get('cgroupCleanup')=='CLOSED'
          and facts.get('hostForwarding')=='UNCHANGED' and facts.get('relayCleanup')=='JOINED'
          and facts.get('scopeCleanup')=='CLOSED' and facts.get('accountCleanup')=='REMOVED' and facts.get('workCleanup')=='CLOSED' and facts.get('fixtureCleanup')=='CLOSED'
          and session.get('outcome')=='INCOMPLETE' and session.get('sessionStage')=='JOURNEY' and session.get('sessionReason')=='JOURNEY_INCOMPLETE'
          and session.get('inputVariant')=='POINTER' and session.get('fixture')=='STOCK_HTML_MATCHED_IN_BROWSER_NAMESPACE'
          and project_pointer_settlement(session.get('pointerSettlementTrace'),session.get('stage'),session.get('driverReason'),session.get('pointerProgress')) is not None
          and session.get('outerBinding')=='OWNER_SCOPE_VERIFIED' and session.get('content')=='HOST_CONTENT_SECCOMP_2'
          and session.get('contentAfter')=='HOST_CONTENT_SECCOMP_2' and session.get('cleanup')=='DIRECT_CHILDREN_JOINED')
    if not good:session.pop('pointerSettlementTrace',None)


def inspection_trigger(args, env):
    return (args == ['--inspect-panel'] and env.get('GITHUB_ACTIONS') == 'true'
            and env.get('GITHUB_REPOSITORY') == 'Ejupi-Labs/kareero-browser-extension'
            and env.get('GITHUB_EVENT_NAME') == 'push' and env.get('GITHUB_RUN_ATTEMPT') == '1'
            and env.get('GITHUB_REF') == 'refs/heads/verify/firefox-panel-inspection'
            and re.fullmatch(r'[0-9a-f]{40}', env.get('GITHUB_SHA','')) is not None)


def main(args):
    import grp
    import pwd
    import platform
    import secrets
    import shutil
    import tempfile
    import time
    facts={'schema':'isolated-firefox-verification-v1','outcome':'INCOMPLETE','stage':'PREFLIGHT',
           'fixtureCleanup':'NOT_STARTED','browserCleanup':'NOT_STARTED','chrome':'NOT_RUN'}
    fixture=fixture_module=relay=relay_fd=None
    work=scope=cgroup=None
    uid=gid=None;account=None;account_attempted=False
    host_network_before=None;session_terminal=scope_joined=scope_rechecked=browser_closed=fixture_closed=False
    scope_binding=deferred_failure=None
    try:
        common.need(sys.platform=='linux' and platform.machine() in ('aarch64','arm64') and os.geteuid()>0
                    and inspection_trigger(args, os.environ), 'HOST_SCOPE_UNAVAILABLE')
        head=common.run(['/usr/bin/git','-C',str(BASE),'rev-parse','HEAD'],'HOST_SOURCE_UNAVAILABLE',output=True).strip()
        clean=common.run(['/usr/bin/git','-C',str(BASE),'status','--porcelain','--untracked-files=all'],
                         'HOST_SOURCE_UNAVAILABLE',output=True)
        common.need(head==os.environ['GITHUB_SHA'].encode() and not clean,'HOST_SOURCE_MISMATCH')
        facts['sourceCommit']=os.environ['GITHUB_SHA'];pinned_inputs()
        parent=Path(os.environ['RUNNER_TEMP']).resolve(strict=True);info=parent.stat()
        common.need(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid(),'RUNNER_TEMP_UNAVAILABLE')
        work=Path(tempfile.mkdtemp(prefix='firefox-verifier-work-',dir=parent));os.chmod(work,0o700)
        work_identity=(work.stat().st_dev,work.stat().st_ino)
        facts['stage']='PUBLIC_PACKAGE';archive=prepare_public_source(work);facts['package']='APPROVED_XPI'
        facts['stage']='FIREFOX_PACKAGE'
        facts['archiveRequests']=[]
        archive_binary_sha=install_pinned_firefox(work,facts['archiveRequests']);facts['firefoxArchive']='EXACT_DEB_REINSTALLED'
        binary=os.path.realpath('/usr/lib/firefox/firefox')
        package=inspect_bound_package(facts,binary)
        common.need(type(package.get('version')) is str and re.fullmatch(r'[0-9][A-Za-z0-9.+:~_-]{0,80}',package['version'])
                    and package.get('architecture')=='arm64' and type(package.get('sha256')) is str
                    and re.fullmatch(r'[0-9a-f]{64}',package['sha256']) is not None
                    and package['sha256']==archive_binary_sha,'FIREFOX_PACKAGE_UNAVAILABLE')
        facts.update(firefoxPackage='EXACT_DEB_EXECUTABLE_BOUND',firefoxVersion=package['version'],
                     architecture='arm64',firefoxSha256=package['sha256'],xpiSha256=XPI_SHA,
                     packageVerification=package['packageVerification'],localeVerification=package['localeVerification'])
        package_after=inspect_bound_package(facts,binary)
        common.need(package_after==package,'FIREFOX_PACKAGE_CHANGED')
        spec=importlib.util.spec_from_file_location('fixture_owner',BASE/'fixture-owner.py')
        fixture_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture_module)
        facts['stage']='FRESH_FIXTURE';fixture=fixture_module.FixtureOwner(parent);fixture.start()
        if fixture.role_observation=='APP_TCP_READ_MATCHED':facts['fixtureRole']='APP_TCP_READ_MATCHED'
        if fixture.sql_read_observation=='POSTGRES_UID_SQL_READ_MATCHED':facts['fixtureSqlRead']='POSTGRES_UID_SQL_READ_MATCHED'
        facts['fixture']='OWNED_PRIVATE_GATEWAY_MATCHED'
        common.need(common.gateway_reachable(fixture.inventory['gatewayEndpoint']),'FIXTURE_GATEWAY_REACHABILITY_UNAVAILABLE')
        common.need(fixture.snapshot()==fixture.inventory,'FIXTURE_REBIND_UNAVAILABLE')
        facts['gatewayReachability']='HOST_TCP_CONNECTED';token=secrets.token_hex(16);account='preview'+token[:16]
        try:pwd.getpwnam(account);raise common.Stop('ACCOUNT_CONFLICT')
        except KeyError:pass
        try:grp.getgrnam(account);raise common.Stop('ACCOUNT_CONFLICT')
        except KeyError:pass
        facts['stage']='DEDICATED_ACCOUNT';selected=common.select_unused_uid();account_attempted=True
        common.run(['/usr/sbin/useradd','--system','--uid',str(selected),'--no-create-home','--shell','/usr/sbin/nologin',
                    '--user-group',account],'ACCOUNT_SETUP_UNAVAILABLE',privileged=True,timeout=20)
        record=pwd.getpwnam(account)
        common.need(record.pw_uid==selected and pwd.getpwuid(selected).pw_name==account,'ACCOUNT_SETUP_UNAVAILABLE',unknown=True)
        uid,gid=record.pw_uid,record.pw_gid
        common.need(uid>0 and gid>0 and uid!=os.geteuid() and grp.getgrnam(account).gr_gid==gid,
                    'ACCOUNT_SETUP_UNAVAILABLE',unknown=True)
        common.need(not any(account in group.gr_mem and group.gr_gid!=gid for group in grp.getgrall()),
                    'ACCOUNT_GROUP_CONFLICT',unknown=True)
        state=common.uid_result(uid);facts['accountUidScan']=state
        common.need(state=='UID_EMPTY','ACCOUNT_UID_CONFLICT' if state=='UID_PRESENT' else 'ACCOUNT_UID_SCAN_UNAVAILABLE',unknown=True)
        scope=Path('/run')/('browser-scope-'+token);common.need(not os.path.lexists(scope),'SCOPE_CONFLICT')
        common.run(['/usr/bin/install','-d','-o',str(os.geteuid()),'-g',str(gid),'-m','2710',str(scope)],
                   'SCOPE_SETUP_UNAVAILABLE',privileged=True,timeout=15)
        info=scope.lstat();common.need(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and info.st_gid==gid
                    and stat.S_IMODE(info.st_mode)==0o2710,'SCOPE_SETUP_UNAVAILABLE',unknown=True)
        scope_identity=(info.st_dev,info.st_ino)
        leaves=('relay.py','fixture-evidence.py','netns-forward.py','scope-probe.py',
                'firefox-cgroup-launch.sh','firefox-browser-namespace.sh','firefox-dbus-daemon.sh',
                'firefox_runtime.py','firefox_scope_probe.py')
        for leaf in leaves:
            target=scope/leaf;fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o644)
            with os.fdopen(fd,'wb') as stream:stream.write((BASE/leaf).read_bytes())
            os.chmod(target,0o755 if leaf=='firefox-dbus-daemon.sh' else 0o644)
            common.need(common.file_hash(target)==PINS[leaf],'SCOPE_SOURCE_MISMATCH')
        code=scope/'firefox-code'
        common.run(['/usr/bin/install','-d','-o',str(os.geteuid()),'-g',str(gid),'-m','00750',str(code)],
                   'FIREFOX_CODE_CUSTODY_UNAVAILABLE',privileged=True,timeout=15)
        for leaf in CODE_LEAVES:
            common.run(['/usr/bin/install','-o',str(os.geteuid()),'-g',str(gid),'-m','00640',str(BASE/leaf),str(code/leaf)],
                       'FIREFOX_CODE_CUSTODY_UNAVAILABLE',privileged=True,timeout=15)
        code_before=code_inventory(scope,gid)
        home=scope/'browser-home'
        common.run(['/usr/bin/install','-d','-o',str(uid),'-g',str(gid),'-m','00700',str(home)],
                   'SCOPE_SETUP_UNAVAILABLE',privileged=True,timeout=15)
        temp=work/'approved.xpi';temp.write_bytes(archive)
        common.run(['/usr/bin/install','-o',str(uid),'-g',str(gid),'-m','0400',str(temp),str(home/'approved.xpi')],
                   'SCOPE_SETUP_UNAVAILABLE',privileged=True,timeout=15)
        write_config(scope,gid,package);xpi_before=xpi_result(root_call(token,uid,'--xpi'))
        common.need(xpi_before is not None,'XPI_CUSTODY_UNAVAILABLE')
        cgroup=Path('/sys/fs/cgroup')/('browser-qualification-'+token)
        common.need(Path('/sys/fs/cgroup/cgroup.controllers').is_file() and not os.path.lexists(cgroup),'CGROUP_UNAVAILABLE')
        common.run(['/usr/bin/mkdir',str(cgroup)],'CGROUP_UNAVAILABLE',privileged=True,timeout=15)
        info=cgroup.lstat();common.need(stat.S_ISDIR(info.st_mode) and info.st_uid==0,'CGROUP_UNAVAILABLE',unknown=True)
        cgroup_identity=(info.st_dev,info.st_ino);common.need(common.cgroup_empty(cgroup,cgroup_identity),'CGROUP_UNAVAILABLE',unknown=True)
        relay_env={'PATH':'/usr/bin:/bin','BROWSER_QUALIFICATION_SCOPE_DIR':str(scope),'BROWSER_QUALIFICATION_HOST_UID':str(os.geteuid()),
                   'BROWSER_QUALIFICATION_BROWSER_UID':str(uid),'BROWSER_QUALIFICATION_BROWSER_GID':str(gid),
                   'BROWSER_QUALIFICATION_GATEWAY_IPV4':fixture.inventory['gatewayEndpoint']['address']}
        relay=subprocess.Popen([sys.executable,'-B',str(scope/'relay.py'),'host'],env=relay_env,stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True)
        relay_fd=os.pidfd_open(relay.pid);deadline=time.monotonic()+10
        while True:
            common.need(relay.poll() is None and time.monotonic()<deadline,'HOST_RELAY_UNAVAILABLE')
            try:
                info=(scope/'ingress.sock').lstat()
                if stat.S_ISSOCK(info.st_mode) and info.st_uid==os.geteuid() and info.st_gid==gid and stat.S_IMODE(info.st_mode)==0o620:
                    relay_identity=(info.st_dev,info.st_ino);break
            except FileNotFoundError:pass
            time.sleep(.1)
        common.need(fixture.snapshot()==fixture.inventory,'FIXTURE_REBIND_UNAVAILABLE');facts['stage']='BROWSER_SESSION'
        try:host_network_before=common.host_network_state()
        except (OSError,ValueError,UnicodeError):raise common.Stop('HOST_NETWORK_UNAVAILABLE',unknown=True)
        host_net=str(host_network_before[0])+':'+str(host_network_before[1])
        with tempfile.TemporaryFile(dir=work) as output:
            proc=subprocess.Popen(['/usr/bin/sudo','-n','/bin/bash',str(scope/'firefox-cgroup-launch.sh'),token,str(scope),account,host_net],
                                  stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.DEVNULL,close_fds=True)
            facts['browserCleanup']='ATTEMPTED_UNCONFIRMED';deadline=time.monotonic()+270
            while proc.poll() is None:
                if time.monotonic()>=deadline:
                    common.need(cgroup.lstat().st_ino==cgroup_identity[1],'CGROUP_IDENTITY_UNAVAILABLE',unknown=True)
                    common.run(['/usr/bin/tee',str(cgroup/'cgroup.kill')],'CGROUP_CLEANUP_UNAVAILABLE',
                               input_bytes=b'1\n',privileged=True,timeout=10)
                    try:proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:raise common.Stop('SESSION_TERMINAL_UNKNOWN',unknown=True)
                    raise common.Stop('SESSION_DEADLINE')
                if not scope_rechecked and deferred_failure is None:
                    phase='post' if scope_joined else 'pre'
                    try:
                        code,raw=common.run(['/usr/bin/python3','-B',str(BASE/'firefox_scope_probe.py'),token,str(uid),phase],
                                 'FIREFOX_SCOPE_UNAVAILABLE',privileged=True,output=True,timeout=15,accepted=(0,2),with_status=True)
                        result=json.loads(raw);state=scope_result(code,result,phase,scope_binding)
                        if state=='CHANGED':deferred_failure='SCOPE_BINDING_CHANGED'
                        elif state=='MATCHED':
                            facts.pop('contentObservation',None)
                            deferred_failure=common.preinput_gate(fixture,fixture_module.FixtureUnavailable,
                                                 lambda:common.write_attestation(scope,gid,phase))
                            if deferred_failure is None:
                                if phase=='pre':scope_binding=result['binding'];scope_joined=True;facts['firefoxScope']='PRE_MATCHED'
                                else:scope_rechecked=True;facts['firefoxScope']='PRE_AND_POST_MATCHED'
                        elif code==2 and type(result) is dict and result=={'outcome':'UNAVAILABLE','reason':'FIREFOX_CONTENT_NOT_OBSERVED'}:
                            facts['contentObservation']='NOT_OBSERVED'
                    except common.Stop as exc:
                        if exc.unknown:raise
                    except (ValueError,UnicodeError):pass
                time.sleep(.25)
            session_terminal=True;facts['wrapperExit']=common.wrapper_exit(proc.returncode);output.seek(0)
            stage,wrapper_error,_,forwarding=common.parse_wrapper_output(output.read(65537));facts['wrapperStage']=stage
            if forwarding is not None:facts['privateForwarding']=forwarding
            common.need(stage=='DBUS_START' and wrapper_error=='SESSION_RECEIPT_MISSING'
                        and forwarding in ('ALREADY_DISABLED','CHANGED_TO_DISABLED'), 'WRAPPER_OUTPUT_UNAVAILABLE')
        settlement=settle_family(cgroup,cgroup_identity,uid);facts['familySettlement']=settlement
        common.need(settlement['outcome']=='SETTLED','BROWSER_FAMILY_UNAVAILABLE',unknown=True)
        browser_closed=True;facts['browserCleanup']='CGROUP_AND_UID_EMPTY'
        try:
            common.need(code_inventory(scope,gid)==code_before,'FIREFOX_CODE_CUSTODY_UNAVAILABLE')
            facts['codeCustody']='EXACT_BEFORE_AFTER'
        except (OSError,ValueError):raise common.Stop('FIREFOX_CODE_CUSTODY_UNAVAILABLE')
        try:diagnostic=project_diagnostic(root_call(token,uid,'--diagnostic'))
        except (common.Stop,ValueError,UnicodeError):diagnostic=None
        facts['sessionDiagnostic']=diagnostic if diagnostic is not None else 'UNAVAILABLE'
        try:response=root_call(token,uid,'--receipt')
        except (common.Stop,ValueError,UnicodeError):raise common.Stop('DBUS_OR_SESSION_RECEIPT_UNAVAILABLE')
        common.need(type(response) is dict and set(response)=={'outcome','receipt'} and response['outcome']=='RECEIPT_READ',
                    'SESSION_RECEIPT_UNAVAILABLE')
        projected=project_inspection_session(response['receipt']);facts['session']=projected
        common.need((proc.returncode==0)==(projected['outcome']=='PANEL_INSPECTED_PENDING_OUTER_CUSTODY'),'SESSION_RECEIPT_UNAVAILABLE')
        common.need(xpi_result(root_call(token,uid,'--xpi'))==xpi_before,'XPI_CUSTODY_UNAVAILABLE')
        facts['xpiCustody']='EXACT_PACKAGE_BEFORE_AFTER'
        package_after=inspect_bound_package(facts,binary)
        common.need(package_after==package,'FIREFOX_PACKAGE_CHANGED')
        if deferred_failure is not None:raise common.Stop(deferred_failure)
        common.need(projected['outcome']=='PANEL_INSPECTED_PENDING_OUTER_CUSTODY','FIREFOX_JOURNEY_INCOMPLETE')
        common.need(scope_joined and scope_rechecked,'FIREFOX_SCOPE_UNAVAILABLE')
        common.need(relay.poll() is None and (scope/'ingress.sock').lstat().st_ino==relay_identity[1],'HOST_RELAY_UNAVAILABLE')
        common.need(fixture.snapshot()==fixture.inventory,'FIXTURE_REBIND_UNAVAILABLE');facts['stage']='POSTFLIGHT'
    except common.Stop as exc:facts['reason']=deferred_failure or exc.stage
    except Exception as exc:
        facts['reason']=deferred_failure or (exc.stage if fixture_module is not None and isinstance(exc,fixture_module.FixtureUnavailable)
                                             and exc.stage in common.FIXTURE_REASONS else 'OWNED_SCOPE_UNAVAILABLE')
    finally:
        if host_network_before is not None:
            try:facts['hostForwarding']='UNCHANGED' if common.host_network_state()==host_network_before else 'CHANGED'
            except (OSError,ValueError,UnicodeError):facts['hostForwarding']='UNAVAILABLE'
            if facts['hostForwarding']!='UNCHANGED' and 'reason' not in facts:facts['reason']='HOST_FORWARDING_UNCONFIRMED'
        if fixture is not None:
            if fixture.role_observation=='APP_TCP_READ_MATCHED':facts['fixtureRole']='APP_TCP_READ_MATCHED'
            if fixture.sql_read_observation=='POSTGRES_UID_SQL_READ_MATCHED':facts['fixtureSqlRead']='POSTGRES_UID_SQL_READ_MATCHED'
            if fixture.db_observation is not None:facts['fixtureDatabase']=common.public_database(fixture.db_observation)
        if cgroup is not None:
            try:
                if common.cgroup_empty(cgroup,cgroup_identity):
                    common.run(['/usr/bin/rmdir',str(cgroup)],'CGROUP_CLEANUP_UNAVAILABLE',privileged=True,timeout=10);facts['cgroupCleanup']='CLOSED'
                else:facts['cgroupCleanup']='UNKNOWN';facts['browserCleanup']='UNKNOWN'
            except Exception:facts['cgroupCleanup']='UNKNOWN';facts['browserCleanup']='UNKNOWN'
        if relay is not None:
            try:
                import signal
                common.need(cgroup is None or facts.get('cgroupCleanup')=='CLOSED','RELAY_CLEANUP_UNAVAILABLE',unknown=True)
                common.need(relay_fd is not None,'RELAY_CLEANUP_UNAVAILABLE',unknown=True)
                if relay.poll() is None:signal.pidfd_send_signal(relay_fd,signal.SIGTERM)
                relay.wait(timeout=5);os.close(relay_fd);facts['relayCleanup']='JOINED'
            except Exception:facts['relayCleanup']='UNKNOWN'
        if fixture is not None:
            try:
                common.need(cgroup is None or facts.get('cgroupCleanup')=='CLOSED','FIXTURE_CLEANUP_UNAVAILABLE',unknown=True)
                common.need(relay is None or facts.get('relayCleanup')=='JOINED','FIXTURE_CLEANUP_UNAVAILABLE',unknown=True)
                closed=fixture.close();common.need(closed in ('FIXTURE_CLOSED','FIXTURE_RECOVERY_CLOSED'),'FIXTURE_CLEANUP_UNAVAILABLE',unknown=True)
                fixture_closed=closed=='FIXTURE_CLOSED';facts['fixtureCleanup']='CLOSED' if fixture_closed else 'RECOVERY_CLOSED'
            except Exception:facts['fixtureCleanup']='UNKNOWN'
        if scope is not None and uid is not None:
            try:
                common.need(cgroup is None or facts.get('cgroupCleanup')=='CLOSED','SCOPE_CLEANUP_UNAVAILABLE',unknown=True)
                common.need(relay is None or facts.get('relayCleanup')=='JOINED','SCOPE_CLEANUP_UNAVAILABLE',unknown=True)
                current=scope.lstat();common.need((current.st_dev,current.st_ino)==scope_identity and common.uid_empty(uid),
                                                   'SCOPE_CLEANUP_UNAVAILABLE',unknown=True)
                common.run(['/usr/bin/rm','-rf','--one-file-system','--',str(scope)],'SCOPE_CLEANUP_UNAVAILABLE',privileged=True,timeout=20)
                common.need(not os.path.lexists(scope),'SCOPE_CLEANUP_UNAVAILABLE',unknown=True);facts['scopeCleanup']='CLOSED'
            except Exception:facts['scopeCleanup']='UNKNOWN'
        if account is not None and uid is not None:
            try:
                common.need(scope is None or facts.get('scopeCleanup')=='CLOSED','ACCOUNT_CLEANUP_UNAVAILABLE',unknown=True)
                current=pwd.getpwnam(account);common.need(current.pw_uid==uid and current.pw_gid==gid and common.uid_empty(uid),
                                                          'ACCOUNT_CLEANUP_UNAVAILABLE',unknown=True)
                common.run(['/usr/sbin/userdel',account],'ACCOUNT_CLEANUP_UNAVAILABLE',privileged=True,timeout=15)
                try:current_group=grp.getgrnam(account)
                except KeyError:current_group=None
                if current_group is not None:
                    common.need(current_group.gr_gid==gid and not current_group.gr_mem,'ACCOUNT_CLEANUP_UNAVAILABLE',unknown=True)
                    common.run(['/usr/sbin/groupdel',account],'ACCOUNT_CLEANUP_UNAVAILABLE',privileged=True,timeout=15)
                try:pwd.getpwnam(account);raise common.Stop('ACCOUNT_CLEANUP_UNAVAILABLE',unknown=True)
                except KeyError:pass
                facts['accountCleanup']='REMOVED'
            except Exception:facts['accountCleanup']='UNKNOWN'
        elif account_attempted:facts['accountCleanup']='UNKNOWN'
        if fixture is None and facts.get('stage')=='FRESH_FIXTURE':facts['fixtureCleanup']='UNKNOWN'
        if work is not None:
            try:
                common.need(cgroup is None or facts.get('cgroupCleanup')=='CLOSED','WORK_CLEANUP_UNAVAILABLE',unknown=True)
                current=work.lstat();common.need((current.st_dev,current.st_ino)==work_identity and work.parent==parent,'WORK_CLEANUP_UNAVAILABLE')
                shutil.rmtree(work)
            except Exception:facts['workCleanup']='UNKNOWN'
            else:facts['workCleanup']='CLOSED'
    settle_trace_custody(facts,session_terminal,scope_joined,scope_rechecked,browser_closed,fixture_closed)
    if complete_custody(facts,session_terminal,scope_joined,scope_rechecked,browser_closed,fixture_closed,inspect_panel=True):
        facts['outcome']='FIREFOX_EXTENSIONS_PANEL_INSPECTED'
    elif 'session' in facts:
        facts['session'].pop('journey',None)
    print(json.dumps(facts,sort_keys=True,separators=(',',':')))
    return 0 if facts['outcome']=='FIREFOX_EXTENSIONS_PANEL_INSPECTED' else 1


if __name__=='__main__':sys.exit(main(sys.argv[1:]))
