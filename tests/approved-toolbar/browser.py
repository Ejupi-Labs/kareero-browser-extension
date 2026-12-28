"""One real Chrome action visit over its anonymous debugging pipe."""

import base64
import binascii
from contextlib import contextmanager, nullcontext
import ctypes
import errno
import fcntl
from importlib.machinery import PathFinder, SourceFileLoader
from importlib.util import find_spec
import json
import math
import os
from pathlib import Path
import re
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import time
import zlib

CHROME = '/tools/chrome-linux64/chrome'
VISIT = Path('/visit')
PROFILE = VISIT / 'profile'
STATE = VISIT / 'state'
EXTENSION = 'chrome-extension://ecmebohahpppjkdmbelpjhgjajogncjk/'
SITE = 'https://careers.example.invalid'
PACKAGES = {'full': ('browser-session.mjs', 'browser-session.html'),
            'reader': ('approved-reader-worker.mjs', 'approved-reader.html')}
REVISION = {'original', 'changed'}
PENDING = 'A previous site request is unfinished. End this session before asking Kareero to open a page again.'
UNCONFIRMED = 'Site access was not confirmed. End this session, then return to Kareero to request the page again.'
OFFERED = 'Kareero needs permission to read this site.'
ORIGINAL_OFFERED = 'Kareero requests read access to ' + SITE + '.'
ENDED = 'Browser session ended.'
FRAME_LIMIT = 3 * 1024 * 1024
PNG_LIMIT = 2 * 1024 * 1024
EVENT_LIMIT = 2048
MARKERS = {'entered', 'duplicate', 'offered', 'denied', 'closed', 'refused'}
INPUT = {'Tab': ('Tab', 9), 'Enter': ('Enter', 13)}
LABELS = {'approved-read': 'Open approved page', 'allow-origin': 'Allow access to this site',
          'stop': 'End session', 'attachment': 'Attach this tab',
          'attachment-with-receipt': 'Attach and verify a Lever receipt'}
REPEATED_REFERENCES = ('root-duplicate', 'child-duplicate', 'reread-repeat', 'app-return', 'ancestor-cycle',
                       'shared-opaque', 'shared-window', 'shared-dialog', 'shared-control', 'shared-other')
TREE_REFUSALS = ('children', 'empty-window', 'tree-limit', 'node-repeat', *REPEATED_REFERENCES,
                 'node-changed', 'node-owner',
                 'node-role', 'node-invalid', 'node-unknown', 'node-state', 'node-defunct', 'window-hidden',
                 'dialog-data', 'dialog-nested', 'dialog-count', 'dialog-other')
PROMPT_RESULTS = ('present', 'absent', 'binding', 'support', 'owner', 'owner-empty', 'owner-excessive',
                  'owner-changing', 'owner-unmatched', 'owner-duplicate', 'tree', 'bus', 'registry', 'unavailable',
                  'deadline', *TREE_REFUSALS)
PROMPT_TRANSPORT_FAILURES = ('stdout', 'stderr', 'missing', 'malformed', 'unclosed', 'exit', 'interrupted')
PROMPT_FAILURES = (*PROMPT_RESULTS[2:], *PROMPT_TRANSPORT_FAILURES)
CLOSED_PROMPT_RESULTS = {'closed-present': 'present', 'closed-absent': 'absent'}
PROMPT_REPLIES = {(value + '\n').encode('ascii'): value for value in (*PROMPT_RESULTS, *CLOSED_PROMPT_RESULTS)}
PROMPT_REPLY_LIMIT = max(map(len, PROMPT_REPLIES))
PROMPT_RETIREMENT = .15
PROMPT_REFUSALS = (*(f'prompt-before-{result}' for result in ('present', *PROMPT_FAILURES)),
                   'prompt-after-missing', 'prompt-after-unverified')
STAGES = ('application-ready', 'toolbar-open', 'decision', 'cancel', 'returned', 'retired-no-entry',
          'browser-ready', 'initial', 'offered', 'prompt-witnessed', 'popup-dismissed',
          'dismissed', 'reopened', 'ended', 'no-grant', 'prompt-unverified', *PROMPT_REFUSALS,
          'refusal-unverified', 'recovery-unverified', 'offer-expired')


FIXTURE_TARGET_FAILURES = tuple(
    f'fixture-{source}-{reason}' for source in ('event', 'inventory')
    for reason in ('missing', 'empty', 'address', 'rollback', 'page-owner', 'page-type',
                   'context', 'ancestry', 'worker-lost', 'worker-owner', 'page-lost',
                   'unexpected', 'duplicate', 'unknown'))
FAILURE_STAGES = (*FIXTURE_TARGET_FAILURES, 'fixture-target-command', 'fixture-target-transport',
                  'fixture-target-timeout', 'fixture-unresolved',
                  'fixture-blank', 'fixture-fetch', 'fixture-identity', 'fixture-network',
                  'fixture-fetch-owner', 'fixture-fetch-order', 'fixture-fetch-unknown',
                  'fixture-fetch-document', 'fixture-fetch-favicon', 'fixture-fetch-resource',
                  'fixture-fetch-payload', 'fixture-fetch-fragment', 'fixture-fetch-embedded-png',
                  'fixture-fetch-data', 'fixture-fetch-application', 'fixture-fetch-same-origin',
                  'fixture-fetch-other-https',
                  'fixture-target', 'fixture-order', 'fixture-commit', 'fixture-loader', 'fixture-title',
                  'fixture-completion', 'fixture-command', 'fixture-encoding', 'fixture-bytes',
                  'native-owner', 'native-toolbar', 'native-menu', 'native-action', 'native-key',
                  'popup-binding', 'popup-identity', 'popup-key', 'popup-edges', 'popup-focus',
                  'popup-visual', 'popup-decision', 'popup-cancel', 'popup-recovery', 'native-entry',
                  'admission', 'startup', 'sandbox', 'exact-worker', 'action-target',
                  'focus', 'screenshot', 'negative-prompt', 'protocol', 'browser-retirement',
                  'resource-browser', 'resource-helper', 'resource-packs', 'resource-locale',
                  'resource-libraries', 'resource-visit', 'namespace-denied', 'namespace-unavailable',
                  'namespace-probe', 'pipe-setup', 'process-spawn', 'process-exit', 'first-response',
                  'browser-version', 'target-discovery', 'initial-inventory')

NATIVE_ROLES = ('PUSH_BUTTON', 'MENU_ITEM', 'PUSH_BUTTON_MENU', 'TOGGLE_BUTTON', 'ENTRY', 'TEXT',
                'COMBO_BOX', 'PAGE_TAB', 'RADIO_BUTTON', 'DOCUMENT_WEB', 'TOOL_BAR', 'MENU', 'DIALOG',
                'FRAME', 'WINDOW', 'OTHER')
NATIVE_STATE_FAILURES = tuple(
    f'state-{context}-{reason}' for context in ('root', 'toolbar', 'menu', 'other')
    for reason in ('malformed', 'defunct', *(f'{role}-{visibility}'
        for role in ('invalid', 'unknown', 'alert') for visibility in ('visible', 'hidden', 'hidden-focus'))))
NATIVE_REASONS = ('bus', 'deadline', 'window', 'tree', 'state', *NATIVE_STATE_FAILURES, 'hidden', 'repeat', 'dialog',
                  'document-count', 'title', 'uri', 'extent', 'focus-count', 'menu-identity',
                  'title-read', 'uri-read', 'extent-read', 'state-read',
                  'action-identity', 'revisited', 'exhausted', 'changed', 'infobar-changed',
                  *('focus-' + role.lower().replace('_', '-') for role in NATIVE_ROLES))
FAILURE_STAGES += tuple(f'native-{phase}-{reason}' for phase in ('initial', 'traverse', 'menu')
                        for reason in NATIVE_REASONS)
FAILURE_STAGES += tuple('native-initial-alert-' + reason for reason in
                        ('focused', 'modal', 'focusable', 'match', 'empty', 'different', 'read-failed'))
FAILURE_STAGES += tuple('native-initial-infobar-' + reason for reason in
                        ('testing', 'automation', 'missing', 'text', 'control', 'ownership', 'bounds', 'unreadable'))
INFOBAR_CHILDREN = ('group', 'label', 'link', 'close')
INFOBAR_FIELDS = ('not-showing', 'not-visible', 'invalid', 'defunct', 'busy', 'stale', 'truncated',
                  'state-binding', 'parent', 'children', 'structure')
INFOBAR_FAILURES = (
    'child-role-read', 'child-role-malformed', 'child-role-binding', 'owner-call', 'window-call',
    'leaf-repeat', 'leaf-branch', 'leaf-name', 'leaf-interfaces-read', 'leaf-interfaces-invalid',
    *(f'{kind}-{field}' for kind in ('alert', *INFOBAR_CHILDREN) for field in INFOBAR_FIELDS),
    *(f'{kind}-{field}' for kind in INFOBAR_CHILDREN for field in
      ('state-read', 'state-malformed', 'name-read', 'name-malformed')))
FAILURE_STAGES += tuple('native-initial-infobar-' + reason for reason in INFOBAR_FAILURES)
FAILURE_STAGES += tuple('native-initial-infobar-control-' + reason for reason in
                        ('alert', 'image', 'link', 'other', 'active', 'focusable', 'label-children',
                         'button-children', 'duplicate-close', 'different-close', 'link-children'))

STDERR_LIMIT = 32 * 1024
STDERR_CLASSES = ('loader', 'apparmor', 'sandbox', 'namespace', 'crashpad', 'proc', 'display', 'profile',
                  'thread', 'ipc', 'permission', 'pipes', 'format', 'unconfirmed')
EXIT_SIGNALS = {signal.SIGABRT: 'abort', signal.SIGTRAP: 'trap', signal.SIGSEGV: 'segmentation',
                signal.SIGTERM: 'terminated', signal.SIGKILL: 'killed'}
FAILURE_STAGES += (*(f'chrome-stderr-{name}' for name in STDERR_CLASSES),
                   *(f'process-exit-{name}' for name in (*EXIT_SIGNALS.values(), 'other-signal')),
                   'first-response-empty', 'first-response-malformed', 'first-response-timeout',
                   'combined-namespace-denied', 'combined-namespace-unavailable', 'combined-namespace-probe')


EARLY_OUTPUT = {None: 'no-output', 'unconfirmed': 'unreadable-output', 'unclassified': 'unclassified-output'}
EARLY_EXITS = tuple(stage for stage in FAILURE_STAGES
                    if stage in ('first-response', 'process-exit')
                    or stage.startswith(('first-response-', 'process-exit-')))
FAILURE_STAGES += tuple(f'{stage}-{condition}' for stage in EARLY_EXITS for condition in EARLY_OUTPUT.values())

STARTUP_SECONDS = 5
FAILURE_STAGES += ('startup-blank-missing', 'startup-target-rejected', 'startup-process-inventory',
                   'startup-no-renderers', 'startup-renderers-changing', 'startup-renderer-status',
                   'startup-sandbox-flags', 'startup-deadline')
FAILURE_STAGES += ('startup-target-reply', 'startup-target-url', 'startup-target-kind', 'startup-target-identity',
                   'startup-process-reply', 'startup-process-fields', 'startup-process-id',
                   'startup-process-kind', 'startup-process-cpu', 'startup-service-proof')
FAILURE_STAGES += ('startup-target-blank-role', 'startup-target-worker-role', 'startup-target-same-extension',
                   'startup-target-other-extension', 'startup-target-browser-internal', 'startup-target-web',
                   'startup-target-unknown', 'startup-target-browser-component')
FAILURE_STAGES += ('first-worker-discovery', 'first-worker-attach', 'first-worker-read', 'first-worker-release',
                   'first-worker-validation', 'first-worker-inventory', 'first-action-inventory',
                   'first-action-worker-discovery', 'first-action-worker-attach', 'first-action-call',
                   'first-action-worker-release', 'first-action-target', 'first-action-attach',
                   'first-action-frame', 'first-action-snapshot', 'first-action-status', 'first-action-enabled')
EVAL_CLASSES = ('command', 'context', 'transport', 'timeout', 'detached', 'target-empty', 'target-address',
                'target-kind', 'target-lost', 'exception', 'missing-api', 'invalid-context', 'no-window',
                'result', 'value', 'oversized', 'nontrue')
FAILURE_STAGES += tuple(f'{phase}-{kind}' for phase in ('worker-eval', 'action-eval') for kind in EVAL_CLASSES)
WORKER_OPERATIONS = ('tabs-query', 'permissions-contains', 'permissions-get-all')
FIRST_WORKER_OPERATIONS = ('tabs-missing', 'tabs-not-callable', 'tabs-sync', 'tabs-rejected',
                           'tabs-accessor', 'tabs-lookup', 'tabs-invocation', 'ready-timeout', 'ready-identity',
                           'ready-shape', 'ready-accessor', 'ready-changed', 'ready-clock')
FAILURE_STAGES += tuple('worker-eval-' + operation for operation in WORKER_OPERATIONS + FIRST_WORKER_OPERATIONS)
ACTION_EVENT_REASONS = tuple(f'action-event-{event}-{reason}'
    for event in ('created', 'changed')
    for reason in ('shape', 'parent', 'context', 'identity', 'lifetime', 'address', 'order', 'owner'))
ACTION_EVENT_REASONS += tuple(f'action-event-changed-{reason}' for reason in
    ('unsupported-type', 'kind-direction', 'kind-before-address', 'kind-after-address'))
ACTION_EVENT_REASONS += ('action-event-destroyed-lifetime',)
FAILURE_STAGES += ACTION_EVENT_REASONS
FOCUS_STAGES = ('initial', 'offer', 'return', 'end')
FOCUS_FAILURES = ('snapshot', 'content', 'document', 'control', 'enabled', 'ring', 'view', 'key', 'exhausted', 'lines')
FAILURE_STAGES += tuple(f'focus-{stage}-{failure}' for stage in FOCUS_STAGES for failure in FOCUS_FAILURES)
FAILURE_STAGES += ('first-open-key', 'first-offer-arrival', 'first-offer-receipt', 'first-offer-no-grant', 'popup-lines')
OFFER_STATUS = ('empty', 'checking', 'unavailable', 'inactive', 'message-error', 'unconfirmed', 'other', 'unread')
OFFER_RECEIPT = ('none', 'refused', 'closed', 'offered', 'offered-closed', 'conflict')
FAILURE_STAGES += tuple(f'offer-timeout-{status}-{receipt}' for status in OFFER_STATUS for receipt in ('offered', 'offered-closed'))
WINDOW_STATES = ('focused', 'unfocused', 'other', 'unavailable')
ENTRY_STATES = ('entered', 'absent', 'unknown')
FAILURE_STAGES += tuple(f'offer-timeout-{status}-{receipt}-{window}-{entry}' for status in OFFER_STATUS
    for receipt in ('none', 'closed', 'refused', 'conflict') for window in WINDOW_STATES for entry in ENTRY_STATES)

# Only a refusal category. These fixed Chromium component identifiers
# confer no access and do not stand in for our original worker.
# See extensions/common/constants.h and chrome/common/extensions/extension_constants.h.
COMPONENT_REFUSALS = {
    'mhjfbmdgcfjbbpaeojofohoefgiehjai': 'startup-target-browser-component',
    'admccjkmockfdflocgggjfgdacdodkdf': 'startup-target-browser-assistant',
    'kfgdcmdikpmgdjhgfpbfgkomboamacbb': 'startup-target-browser-speech',
    'gjjabgpgjpampikjhjpfhneeoapjbjaf': 'startup-target-browser-speech-update',
    'kabpfonokkamggpgbldambnmkliehlbh': 'startup-target-browser-search',
    'hejfefaejbacaldempbfhnjlknekjbja': 'startup-target-browser-new-tab',
    'glbjnfimcajjenihimblfaponejbkoph': 'startup-target-browser-context',
}
FAILURE_STAGES += tuple(name for name in COMPONENT_REFUSALS.values() if name not in FAILURE_STAGES)


class BrowserFailure(Exception):
    """The driver can expose only a fixed failure category."""


class CommandFailure(BrowserFailure):
    pass


class ReplyFailure(BrowserFailure):
    def __init__(self, kind):
        super().__init__('browser-protocol')
        self.kind = kind


class ProcessExit(BrowserFailure):
    def __init__(self, result):
        super().__init__('process-exit')
        self.kind = None
        if getattr(result, 'si_code', None) in (os.CLD_KILLED, os.CLD_DUMPED):
            self.kind = EXIT_SIGNALS.get(getattr(result, 'si_status', None), 'other-signal')


def require(condition):
    if not condition:
        raise BrowserFailure('browser-guard')


@contextmanager
def boundary(label):
    require(label in FAILURE_STAGES)
    try:
        yield
    except Exception as error:
        if isinstance(error, BrowserFailure) and str(error) in FAILURE_STAGES:
            raise
        raise BrowserFailure(label) from None


def unique_keys(items):
    result = {}
    for key, value in items:
        require(key not in result)
        result[key] = value
    return result


def decode_message(raw):
    try:
        require(0 < len(raw) <= FRAME_LIMIT)
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_keys,
                           parse_constant=lambda _: require(False))
        require(type(value) is dict)
        return value
    except (ValueError, UnicodeError, RecursionError):
        raise BrowserFailure('browser-protocol') from None


def read_reply(frame, number, session):
    keys = {'id', 'sessionId'} if session is not None else {'id'}
    require(type(frame.get('id')) is int and frame['id'] == number
            and frame.get('sessionId') == session)
    if set(frame) == keys | {'error'}:
        raise CommandFailure('browser-command')
    require(set(frame) == keys | {'result'} and type(frame['result']) is dict)
    return frame['result']


class Targets:
    def __init__(self, package):
        require(package in PACKAGES)
        worker, popup = PACKAGES[package]
        self.worker_url, self.popup_url = EXTENSION + worker, EXTENSION + popup
        self.blank = None
        self.blank_context = None
        self.observed_blank_context = None
        self.worker_context = None
        self.worker_seen = None
        self.opening = None
        self.popup = None
        self.destroyed_popup = None
        self.pending = False
        self.used_targets = set()
        self.invalid = False
        self.startup_failure = None
        self.startup_active = False
        self.startup_worker = None
        self.startup_identities = {}
        self.startup_destroyed = set()
        self.action_diagnostic = False
        self.action_failure = None

    def arm_open(self, worker, context):
        require(not self.invalid and self.opening is None and self.popup is None
                and self.valid_identity(worker) and worker == self.worker_seen
                and self.valid_identity(context) and context == self.blank_context)
        self.opening = (worker, context)

    def retire_open(self, confirmed=None):
        self.opening = None
        if self.popup is not None and not self.confirmed_popup(confirmed):
            self.invalid = True
            self.popup, self.pending = None, False

    def confirmed_popup(self, identifier):
        return not self.invalid and not self.pending and self.popup is not None and self.popup[0] == identifier

    @staticmethod
    def valid_identity(value):
        return type(value) is str and re.fullmatch(r'[A-Za-z0-9._-]{1,128}', value) is not None

    def remember(self, identifier):
        require(identifier in self.used_targets or len(self.used_targets) < 128)
        self.used_targets.add(identifier)

    def remember_context(self, kind, target):
        if kind not in ('blank', 'worker') or 'browserContextId' not in target:
            return
        context = target['browserContextId']
        if not self.valid_identity(context):
            if kind == 'worker' or self.worker_context is not None:
                raise BrowserFailure('startup-target-identity' if self.startup_active else 'browser-target')
            return
        if kind == 'worker':
            if ((self.worker_context is not None and context != self.worker_context)
                    or (self.observed_blank_context is not None and context != self.observed_blank_context)):
                raise BrowserFailure('startup-target-identity' if self.startup_active else 'browser-target')
            self.worker_context = context
        else:
            if self.worker_context is not None and context != self.worker_context:
                raise BrowserFailure('startup-target-identity' if self.startup_active else 'browser-target')
            self.observed_blank_context = context

    def event_check(self, condition, method, reason):
        if not condition and self.action_diagnostic and self.action_failure is None:
            event = {'Target.targetCreated': 'created', 'Target.targetInfoChanged': 'changed'}.get(method)
            if event is not None:
                label = f'action-event-{event}-{reason}'
                if label in ACTION_EVENT_REASONS:
                    self.action_failure = label
        require(condition)

    def popup_shape(self, target, method=None):
        identifier, kind, context = (target.get(key) for key in ('targetId', 'type', 'browserContextId'))
        self.event_check(self.valid_identity(identifier), method, 'identity')
        self.event_check(kind in ('page', 'other'), method,
                         'unsupported-type' if method == 'Target.targetInfoChanged' else 'shape')
        self.event_check(self.valid_identity(context), method, 'context')
        self.event_check(not {'openerId', 'openerFrameId', 'parentFrameId', 'parentId', 'subtype'}.intersection(target), method, 'parent')
        self.event_check(target.get('canAccessOpener', False) is False, method, 'parent')
        return identifier, kind, context

    def popup_event(self, method, target):
        shape = self.popup_shape(target, method)
        url = target.get('url')
        self.event_check(type(url) is str and url in ('', self.popup_url), method, 'address')
        if self.popup is None:
            self.event_check(self.opening is not None, method, 'lifetime')
            self.event_check(method == 'Target.targetCreated', method, 'order')
            self.event_check(shape[2] == self.opening[1], method, 'context')
            self.event_check(shape[0] != self.blank, method, 'owner')
            self.event_check(shape[0] != self.opening[0], method, 'owner')
            self.event_check(shape[0] not in self.startup_identities, method, 'owner')
            self.event_check(shape[0] not in self.used_targets, method, 'identity')
            self.remember(shape[0])
            self.popup, self.pending = shape, url == ''
        else:
            self.event_check(method == 'Target.targetInfoChanged', method, 'order')
            self.event_check(shape[0] == self.popup[0], method, 'identity')
            changed_kind = shape[1] != self.popup[1]
            if changed_kind:
                self.event_check(self.popup[1] == 'other' and shape[1] == 'page', method, 'kind-direction')
                self.event_check(self.pending, method, 'kind-after-address')
                self.event_check(url == self.popup_url, method, 'kind-before-address')
            self.event_check(shape[2] == self.popup[2], method, 'context')
            self.event_check(url == self.popup_url, method, 'address')
            self.event_check(not self.pending or self.opening is not None, method, 'lifetime')
            if changed_kind:
                self.event_check(self.opening is not None and self.worker_seen == self.opening[0]
                                 and self.blank is not None and self.blank_context == self.opening[1],
                                 method, 'owner')
                self.popup = shape
            self.pending = False

    def kind(self, target):
        identifier, url, kind = (target.get(key) for key in ('targetId', 'url', 'type'))
        if not self.valid_identity(identifier):
            raise BrowserFailure('startup-target-identity' if self.startup_active else 'browser-target')
        if self.startup_active and (type(url) is not str or not url):
            raise BrowserFailure('startup-target-url')
        if url == 'about:blank' and kind == 'page':
            if self.blank is not None and identifier != self.blank:
                raise BrowserFailure('startup-target-identity' if self.startup_active else 'browser-target')
            self.blank = identifier
            return 'blank'
        if url == self.worker_url and kind == 'service_worker':
            return 'worker'
        if self.startup_active:
            if url == 'about:blank':
                raise BrowserFailure('startup-target-blank-role')
            if url == self.worker_url:
                raise BrowserFailure('startup-target-worker-role')
            extension = re.fullmatch(r'chrome-extension://([a-p]{32})/[^\s\\\x00-\x1f]*', url)
            if extension:
                if url.startswith(EXTENSION):
                    raise BrowserFailure('startup-target-same-extension')
                if kind == 'service_worker' and extension[1] in COMPONENT_REFUSALS:
                    raise BrowserFailure(COMPONENT_REFUSALS[extension[1]])
                raise BrowserFailure('startup-target-other-extension')
            if re.match(r'^(?:chrome|chrome-untrusted|devtools|about):', url):
                raise BrowserFailure('startup-target-browser-internal')
            if re.match(r'^https?://', url):
                raise BrowserFailure('startup-target-web')
            raise BrowserFailure('startup-target-unknown')
        if url == self.popup_url and kind in ('page', 'other'):
            return 'popup'
        raise BrowserFailure('browser-target')

    def event(self, method, params):
        if self.invalid:
            return
        if method in ('Target.targetCreated', 'Target.targetInfoChanged'):
            try:
                self.event_check(type(params.get('targetInfo')) is dict, method, 'shape')
                target = params['targetInfo']
                url = target.get('url')
                if not self.startup_active and (url == self.popup_url or url == ''
                        or (self.popup is not None and target.get('targetId') == self.popup[0])):
                    self.popup_event(method, target)
                    return
                try:
                    kind = self.kind(target)
                except BrowserFailure:
                    if self.action_diagnostic:
                        if not self.valid_identity(target.get('targetId')):
                            reason = 'identity'
                        elif target.get('url') in (self.worker_url, 'about:blank'):
                            reason = 'shape'
                        else:
                            reason = 'address'
                        self.event_check(False, method, reason)
                    raise
                identifier = target['targetId']
                try:
                    self.remember_context(kind, target)
                except BrowserFailure:
                    if self.action_diagnostic:
                        self.event_check(False, method, 'context')
                    raise
                if self.startup_active:
                    self.remember_startup_target(kind, identifier)
                else:
                    if kind == 'blank' and target.get('browserContextId') != self.blank_context:
                        require(self.popup is None)
                        self.blank_context = None
                    if kind == 'worker' and self.worker_seen is not None:
                        require(identifier == self.worker_seen)
                    if self.opening is not None:
                        if kind == 'blank':
                            self.event_check(target.get('browserContextId') == self.opening[1], method, 'context')
                        else:
                            self.event_check(identifier == self.opening[0], method, 'owner')
                    self.remember(identifier)
            except BrowserFailure as failure:
                if self.action_diagnostic and self.action_failure is None:
                    event = 'created' if method == 'Target.targetCreated' else 'changed'
                    target = params.get('targetInfo')
                    if type(target) is not dict:
                        reason = 'shape'
                    elif not self.valid_identity(target.get('targetId')):
                        reason = 'identity'
                    elif type(target.get('url')) is not str:
                        reason = 'address'
                    elif target.get('url') in (self.worker_url, 'about:blank'):
                        reason = 'owner'
                    else:
                        reason = 'address'
                    self.action_failure = f'action-event-{event}-{reason}'
                self.invalid = True
                if self.startup_active and self.startup_failure is None:
                    self.startup_failure = str(failure) if str(failure) in FAILURE_STAGES else 'startup-target-identity'
        if method == 'Target.targetDestroyed':
            identifier = params.get('targetId')
            if (self.action_diagnostic and self.action_failure is None and self.opening is not None
                    and (identifier == self.opening[0]
                         or self.popup is not None and identifier == self.popup[0])):
                self.action_failure = 'action-event-destroyed-lifetime'
            if self.popup is not None and identifier == self.popup[0]:
                self.destroyed_popup = identifier
                if self.opening is not None:
                    self.invalid = True
                self.popup, self.pending = None, False
            if identifier == self.worker_seen:
                self.worker_seen = None
            if self.opening is not None and identifier == self.opening[0]:
                self.invalid = True
            if identifier == self.blank:
                self.invalid = True
                if self.startup_active and self.startup_failure is None:
                    self.startup_failure = 'startup-target-identity'
            if self.startup_active:
                if (type(identifier) is not str or identifier not in self.startup_identities
                        or identifier in self.startup_destroyed):
                    self.invalid = True
                    if self.startup_failure is None:
                        self.startup_failure = 'startup-target-identity'
                else:
                    self.startup_destroyed.add(identifier)
                    if identifier == self.startup_worker:
                        self.startup_worker = None

    def remember_startup_target(self, kind, identifier):
        if not (kind in ('blank', 'worker') and identifier not in self.startup_destroyed
                and self.startup_identities.get(identifier, kind) == kind):
            raise BrowserFailure('startup-target-identity')
        if kind == 'worker':
            if self.startup_worker not in (None, identifier):
                raise BrowserFailure('startup-target-identity')
            self.startup_worker = identifier
        self.startup_identities[identifier] = kind

    def startup_inventory(self, targets):
        if self.invalid:
            raise BrowserFailure(self.startup_failure or 'startup-target-identity')
        if not self.startup_active or type(targets) is not list or len(targets) > 2:
            raise BrowserFailure('startup-target-reply')
        seen = {}
        for target in targets:
            if type(target) is not dict:
                raise BrowserFailure('startup-target-reply')
            kind = self.kind(target)
            identifier = target['targetId']
            self.remember_context(kind, target)
            if kind in seen or identifier in seen.values():
                raise BrowserFailure('startup-target-identity')
            self.remember_startup_target(kind, identifier)
            seen[kind] = identifier
        if self.blank is not None and 'blank' not in seen:
            raise BrowserFailure('startup-target-identity')
        # A missing worker is not a destruction event. Do not silently
        # substitute another worker identity during this startup proof.
        return seen

    def verify(self, targets, *, popup_allowed):
        require(not self.invalid and type(targets) is list and 1 <= len(targets) <= 3)
        seen = {}
        context = None
        for target in targets:
            require(type(target) is dict)
            identifier = target.get('targetId')
            if target.get('url') == '' and self.opening is not None and self.pending:
                require(popup_allowed and self.popup_shape(target) == self.popup and 'pending' not in seen)
                seen['pending'] = identifier
                continue
            kind = self.kind(target)
            self.remember_context(kind, target)
            require(kind not in seen and identifier not in seen.values())
            if kind == 'popup':
                require(popup_allowed and not self.pending and self.popup_shape(target) == self.popup)
            else:
                self.remember(identifier)
                if kind == 'blank':
                    context = target.get('browserContextId')
            seen[kind] = identifier
        require('blank' in seen)
        if self.opening is not None:
            require(context == self.opening[1] and seen.get('worker') == self.opening[0])
            if self.popup is not None and not self.pending:
                require(seen.get('popup') == self.popup[0])
        if 'popup' in seen:
            require(context == self.popup[2])
        self.blank_context = context if self.valid_identity(context) else None
        self.worker_seen = seen.get('worker')
        seen.pop('pending', None)
        return seen


class Pipe:
    def __init__(self, reader, writer, deadline, targets):
        self.reader, self.writer = reader, writer
        self.deadline, self.targets = deadline, targets
        self.buffer = bytearray()
        self.number = 0
        self.messages = 0
        self.diagnostics = None
        self.eval_phase = None
        self.observer = None
        os.set_blocking(reader, False)
        os.set_blocking(writer, False)

    def transfer(self, fd, writing, deadline):
        remaining = min(self.deadline, deadline) - time.monotonic()
        if remaining <= 0:
            raise ReplyFailure('timeout')
        read, write, _ = select.select([] if writing else [fd], [fd] if writing else [], [], remaining)
        if not (write if writing else read):
            raise ReplyFailure('timeout')

    def message(self, deadline):
        while b'\0' not in self.buffer:
            self.transfer(self.reader, False, deadline)
            part = os.read(self.reader, 65536)
            if not part:
                raise ReplyFailure('malformed' if self.buffer else 'empty')
            self.buffer.extend(part)
            if len(self.buffer) > FRAME_LIMIT + 65536:
                raise ReplyFailure('malformed')
        end = self.buffer.index(0)
        self.messages += 1
        if not 0 < end <= FRAME_LIMIT or self.messages > EVENT_LIMIT:
            raise ReplyFailure('malformed')
        try:
            result = decode_message(bytes(self.buffer[:end]))
        except BrowserFailure:
            raise ReplyFailure('malformed') from None
        del self.buffer[:end + 1]
        return result

    def send(self, method, params, session, deadline):
        self.number += 1
        payload = {'id': self.number, 'method': method, 'params': params or {}}
        if session is not None:
            payload['sessionId'] = session
        packet = json.dumps(payload, separators=(',', ':'), allow_nan=False).encode() + b'\0'
        require(len(packet) <= 32768)
        while packet:
            self.transfer(self.writer, True, deadline)
            written = os.write(self.writer, packet)
            require(written > 0)
            packet = packet[written:]
        return self.number

    def request(self, method, params=None, *, session=None, timeout=4, absolute=None):
        deadline = time.monotonic() + timeout
        if absolute is not None:
            deadline = min(deadline, absolute)
        self.send(method, params, session, deadline)
        while True:
            if absolute is not None and time.monotonic() >= deadline:
                raise ReplyFailure('timeout')
            frame = self.message(deadline)
            if absolute is not None and time.monotonic() >= deadline:
                raise ReplyFailure('timeout')
            if 'id' in frame:
                if self.eval_phase and self.targets.invalid:
                    raise BrowserFailure((self.targets.action_failure if self.eval_phase == 'action-eval' else None)
                                         or self.eval_phase + '-target-kind')
                if self.eval_phase and set(frame) == {'id', 'sessionId', 'error'}:
                    error = frame.get('error')
                    if (type(frame.get('id')) is int and frame['id'] == self.number and frame.get('sessionId') == session
                            and type(error) is dict and type(error.get('code')) is int and type(error.get('message')) is str):
                        kind = 'context' if error['message'] in ('Cannot find context with specified id',
                                'Execution context was destroyed.') else 'command'
                        raise BrowserFailure(self.eval_phase + '-' + kind)
                try:
                    result = read_reply(frame, self.number, session)
                except CommandFailure:
                    raise
                except BrowserFailure:
                    raise ReplyFailure('malformed') from None
                require(not self.targets.invalid)
                return result
            if type(frame.get('method')) is not str or type(frame.get('params', {})) is not dict:
                raise ReplyFailure('malformed')
            if self.observer is not None:
                self.observer(frame)
            self.targets.event(frame['method'], frame.get('params', {}))
            if self.eval_phase:
                method, params = frame['method'], frame.get('params', {})
                if self.targets.invalid:
                    if self.eval_phase == 'action-eval' and self.targets.action_failure:
                        raise BrowserFailure(self.targets.action_failure)
                    target = params.get('targetInfo')
                    url = target.get('url') if type(target) is dict else None
                    if method == 'Target.targetDestroyed' and params.get('targetId') == self.targets.blank:
                        kind = 'target-lost'
                    elif type(target) is dict and (type(url) is not str or not url):
                        kind = 'target-empty'
                    elif type(url) is str and url not in ('about:blank', self.targets.worker_url, self.targets.popup_url):
                        kind = 'target-address'
                    else:
                        kind = 'target-kind'
                    raise BrowserFailure(self.eval_phase + '-' + kind)
                if method == 'Target.detachedFromTarget' and params.get('sessionId') == session:
                    raise BrowserFailure(self.eval_phase + '-detached')
            if self.targets.opening is not None:
                require(not self.targets.invalid)
                require(session is None or frame['method'] != 'Target.detachedFromTarget'
                        or frame.get('params', {}).get('sessionId') != session)
            if self.targets.startup_active and self.targets.invalid:
                raise BrowserFailure(self.targets.startup_failure or 'startup-target-rejected')

    def close_diagnostics(self):
        fd = self.diagnostics
        self.diagnostics = None
        if fd is not None:
            os.close(fd)

    def close(self):
        try:
            os.close(self.reader)
            os.close(self.writer)
        finally:
            self.close_diagnostics()


def isolated_env():
    require(os.uname().machine == 'x86_64' and os.getuid() == os.geteuid()
            and os.geteuid() > 0 and os.getgid() == os.getegid())
    status = Path('/proc/self/status').read_text(encoding='ascii').splitlines()
    for name in ('CapEff:', 'CapPrm:'):
        values = [line.split()[1] for line in status if line.startswith(name)]
        require(len(values) == 1 and int(values[0], 16) == 0)
    require(socket.if_nameindex() == [(1, 'lo')])
    routes = Path('/proc/net/route').read_text(encoding='ascii').splitlines()
    require(not routes or (len(routes) == 1 and routes[0].split()[:3] == ['Iface', 'Destination', 'Gateway']))
    expected = {'HOME': '/visit/home', 'DISPLAY': ':87', 'XAUTHORITY': '/visit/xauthority',
                'XDG_RUNTIME_DIR': '/visit/run', 'XDG_CONFIG_HOME': '/visit/home/.config',
                'XDG_CACHE_HOME': '/visit/home/.cache', 'KAREERO_FIXTURE_EXTENSION_ORIGIN': EXTENSION}
    require(all(os.environ.get(key) == value for key, value in expected.items()))
    bus = os.environ.get('DBUS_SESSION_BUS_ADDRESS', '')
    require(re.fullmatch(r'unix:(?:path=/tmp/|path=/visit/|abstract=/tmp/|abstract=/visit/)[A-Za-z0-9._/-]{1,160}'
                         r'(?:,guid=[a-f0-9]{32})?', bus))
    return {**expected, 'DBUS_SESSION_BUS_ADDRESS': bus, 'PATH': '/usr/bin:/bin',
            'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8', 'ACCESSIBILITY_ENABLED': '1'}


def launch_resources(*, receipt=False):
    groups = (
        ('resource-browser', ('/tools/chrome-linux64/chrome',), True),
        ('resource-helper', ('/tools/chrome-linux64/chrome_crashpad_handler',), True),
        ('resource-packs', ('/tools/chrome-linux64/chrome_100_percent.pak',
                            '/tools/chrome-linux64/chrome_200_percent.pak',
                            '/tools/chrome-linux64/resources.pak', '/tools/chrome-linux64/icudtl.dat',
                            '/tools/chrome-linux64/v8_context_snapshot.bin'), False),
        ('resource-locale', ('/tools/chrome-linux64/locales/en-US.pak',), False),
        ('resource-libraries', ('/tools/chrome-linux64/libEGL.so', '/tools/chrome-linux64/libGLESv2.so',
                                '/tools/chrome-linux64/libvk_swiftshader.so',
                                '/tools/chrome-linux64/vk_swiftshader_icd.json',
                                '/tools/chrome-linux64/libvulkan.so.1'), False),
        ('resource-visit', ('/visit/extension/manifest.json',
                            '/visit/native/entry_only.py' if receipt else '/visit/native/site_offer.py',
                            '/visit/xauthority'), False),
    )
    for label, paths, executable in groups:
        with boundary(label):
            for name in paths:
                path = Path(name)
                info = path.lstat()
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 512 * 1024 * 1024
                        and os.access(path, os.R_OK | (os.X_OK if executable else 0)))
    with boundary('resource-visit'):
        for directory in (PROFILE, STATE, VISIT / 'home', VISIT / 'run', VISIT / 'result'):
            info = directory.lstat()
            require(stat.S_ISDIR(info.st_mode) and (directory == VISIT / 'result' or info.st_uid == os.geteuid())
                    and os.access(directory, os.R_OK | os.W_OK | os.X_OK))


CLONE_NEWUSER = 0x10000000
CLONE_NEWPID = 0x20000000
CLONE_NEWNET = 0x40000000


def namespace_probe(*, combined=False):
    """Test namespace creation once in an ordinary child without mappings or descendants."""
    prefix = 'combined-namespace' if combined else 'namespace'
    flags = CLONE_NEWUSER | CLONE_NEWPID | CLONE_NEWNET if combined else CLONE_NEWUSER
    with boundary(prefix + '-probe'):
        libc = ctypes.CDLL(None, use_errno=True)
        pid = os.fork()
        if pid == 0:
            try:
                # NEWPID only assigns a namespace for future children. This
                # child performs no further operation and exits directly.
                result = libc.unshare(flags)
                code = 0 if result == 0 else (10 if ctypes.get_errno() in (errno.EPERM, errno.EACCES)
                                              else 11 if ctypes.get_errno() in (errno.ENOSYS, errno.EINVAL) else 12)
            except BaseException:
                code = 12
            os._exit(code)
        deadline = time.monotonic() + 3
        reaped = False
        try:
            while True:
                waited, status = os.waitpid(pid, os.WNOHANG)
                if waited == pid:
                    reaped = True
                    break
                if time.monotonic() >= deadline:
                    raise BrowserFailure(prefix + '-probe')
                time.sleep(.025)
        finally:
            if not reaped:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass
        require(os.WIFEXITED(status))
        code = os.WEXITSTATUS(status)
        if code == 10:
            raise BrowserFailure(prefix + '-denied')
        if code == 11:
            raise BrowserFailure(prefix + '-unavailable')
        require(code == 0)


def process_alive(pid):
    # WNOWAIT preserves the exit status for retire(), including on an early exit.
    result = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    if result is not None:
        raise ProcessExit(result)


LOG_PREFIX = re.compile(rb'\[[0-9]+:[0-9]+:[0-9/.:]+:(?:ERROR|FATAL|WARNING):[a-zA-Z0-9_./():-]+\] ')
DIAGNOSTICS = (
    ('loader', rb'(?:/tools/chrome-linux64/)?chrome: error while loading shared libraries: '
               rb'[A-Za-z0-9_.+-]+: (?:cannot open shared object file|failed to map segment from shared object): '
               rb'(?:No such file or directory|Permission denied|Operation not permitted)'),
    ('apparmor', rb'(?:AppArmor denied (?:creation of )?(?:the )?user namespace|AppArmor: (?:Permission denied|Operation not permitted))\.?'),
    ('sandbox', rb'No usable sandbox!(?: [ -~]*)?|The SUID sandbox helper binary was found, but is not configured correctly\.[ -~]*'),
    ('namespace', rb'Failed to move to new namespace: [ -~]+: (?:Operation not permitted|Permission denied|Invalid argument)'
                  rb'(?: \([0-9]+\))?|(?:unshare|clone|clone3)(?:\(\))? failed: (?:Operation not permitted|Permission denied|Invalid argument)'
                  rb'(?: \([0-9]+\))?'),
    ('crashpad', rb'chrome_crashpad_handler: --database is required'
                 rb'|(?:Unable|Failed) to (?:start|launch) (?:the )?(?:crashpad|crash handler)[ -~]*'),
    ('proc', rb'(?:readlink(?:at)?|ReadSymbolicLink|read link) ?(?:\()?["\x27]?/proc/(?:self|thread-self)/exe["\x27]?\)?'
             rb'(?::| failed:) (?:No such file or directory|Invalid argument|Permission denied)(?: \([0-9]+\))?'
             rb'|(?:Failed|Unable) to read(?:link)? /proc/(?:self|thread-self)/exe(?:: [ -~]+)?'),
    ('display', rb'Missing X server or \$DISPLAY|The platform failed to initialize\.\s*Exiting\.'
                rb'|(?:Failed to connect to|Cannot open) (?:the )?(?:X server|X display|display)(?::? [ -~]+)?'),
    ('profile', rb'(?:Failed to create|Cannot create) (?:the )?(?:profile directory|user data directory|a ProcessSingleton)[ -~]*'
                rb'|Failed to (?:create|open) [ -~]*/Singleton(?:Lock|Socket|Cookie): [ -~]+'),
    ('thread', rb'(?:pthread_create|Thread creation)(?::| failed:) (?:Resource temporarily unavailable|Operation not permitted)'
               rb'(?: \([0-9]+\))?'),
    ('ipc', rb'Failed to (?:initialize|create) (?:Mojo|IPC)(?: [ -~]+)?'
            rb'|Failed to connect to the bus: (?:Failed to connect to socket|Could not parse server address)[ -~]*'),
    ('permission', rb'(?:Permission denied|Operation not permitted)(?: \([0-9]+\))?'
                   rb'|(?:open|access|execve)(?:\([ -~]+\)| [ -~]+): (?:Permission denied|Operation not permitted)(?: \([0-9]+\))?'),
    ('pipes', rb'Remote debugging pipe file descriptors are not open\.?'
              rb'|Failed to (?:read|write|open) (?:the )?(?:DevTools|remote debugging) pipe[ -~]*'),
    ('format', rb'(?:/tools/chrome-linux64/)?chrome: (?:cannot execute binary file: Exec format error|Exec format error)'
               rb'|(?:/tools/chrome-linux64/)?chrome: [A-Za-z0-9_.+/-]+: (?:invalid ELF header|wrong ELF class: ELFCLASS(?:32|64))'),
)


FATAL_MODULES = {
    b'content/browser/zygote_host/zygote_host_impl_linux.cc': 'zygote',
    b'sandbox/linux/services/credentials.cc': 'sandbox',
    b'sandbox/linux/services/namespace_sandbox.cc': 'sandbox',
    b'sandbox/policy/linux/sandbox_linux.cc': 'sandbox',
    b'base/process/launch_posix.cc': 'launcher',
    b'base/process/launch_linux.cc': 'launcher',
    b'chrome/common/chrome_paths.cc': 'runtime',
    b'ui/ozone/platform/x11/ozone_platform_x11.cc': 'display',
    b'chrome/browser/process_singleton_posix.cc': 'profile',
    b'base/threading/platform_thread_posix.cc': 'thread',
    b'components/crash/core/app/crashpad_linux.cc': 'crashpad',
}
# The two stock source-location forms carry the same exact module identity.
FATAL_MODULES |= {path.rsplit(b'/', 1)[-1]: category for path, category in FATAL_MODULES.items()}
FAILURE_STAGES += tuple('chrome-stderr-fatal-' + name for name in sorted(set(FATAL_MODULES.values())))
FATAL_HEADER = re.compile(rb'\[[0-9]{1,10}:[0-9]{1,10}:[0-9]{4}/[0-9]{6}\.[0-9]{6}:FATAL:'
                          rb'([A-Za-z0-9_/]+\.cc)(?::[1-9][0-9]{0,5}|\([1-9][0-9]{0,5}\))\] (.+)')
FATAL_CHECK = re.compile(
    rb'(?:Check failed\.|Check failed: (?:\.|false\.|result == 0\.|ret == 0\.|rv == 0\.)'
    rb'(?:  ?:[ ](?:Operation not permitted \(1\)|Permission denied \(13\)|Invalid argument \(22\)|'
    rb'No such file or directory \(2\)|Resource temporarily unavailable \(11\)|Function not implemented \(38\)))?)'
)


def fatal_source(rows):
    if len(rows) != 1:
        return 'unconfirmed'
    match = FATAL_HEADER.fullmatch(rows[0])
    if not match or not FATAL_CHECK.fullmatch(match[2]):
        return 'unconfirmed'
    category = FATAL_MODULES.get(match[1])
    return 'fatal-' + category if category else 'unconfirmed'


def complete_lines(data):
    if not 0 < len(data) < STDERR_LIMIT or not data.endswith(b'\n'):
        return False
    rows = data[:-1].split(b'\n')
    return len(rows) <= 160 and all(
        0 < len(row) <= 2048 and all(32 <= value <= 126 for value in row) for row in rows
    )


def diagnostic_class(data):
    if not data:
        return None
    if not complete_lines(data):
        return 'unconfirmed'
    rows = data[:-1].split(b'\n')
    classes = set()
    for row in rows:
        message = LOG_PREFIX.sub(b'', row, count=1)
        matched = {kind for kind, pattern in DIAGNOSTICS if re.fullmatch(pattern, message)}
        if not matched:
            return fatal_source(rows)
        classes.update(matched)
    return next(iter(classes)) if len(classes) == 1 else 'unconfirmed'


def diagnostic_buffer():
    fd = os.memfd_create('chrome-stderr', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    try:
        # Keep the source away from the child-side stdio/DevTools targets.
        if fd < 5:
            moved = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 10)
            os.close(fd)
            fd = moved
        os.ftruncate(fd, STDERR_LIMIT)
        seals = fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, seals)
        require(fcntl.fcntl(fd, fcntl.F_GET_SEALS) == seals)
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_diagnostic(fd):
    try:
        size = os.lseek(fd, 0, os.SEEK_CUR)
        if not 0 <= size < STDERR_LIMIT:
            return 'unconfirmed'
        data = os.pread(fd, size, 0) if size else b''
        if len(data) != size or os.lseek(fd, 0, os.SEEK_CUR) != size:
            return 'unconfirmed'
        category = diagnostic_class(data)
        if category == 'unconfirmed' and complete_lines(data):
            return 'unclassified'
        return category
    except OSError:
        return 'unconfirmed'


def launch(environment, targets, deadline):
    descriptors = []
    pid = None

    def pipe():
        raw = os.pipe2(os.O_CLOEXEC)
        try:
            result = []
            for descriptor in raw:
                moved = fcntl.fcntl(descriptor, fcntl.F_DUPFD_CLOEXEC, 10)
                descriptors.append(moved)
                result.append(moved)
            return result
        finally:
            for descriptor in raw:
                os.close(descriptor)

    try:
        with boundary('pipe-setup'):
            inbound, command = pipe()
            reply, outbound = pipe()
            diagnostics = diagnostic_buffer()
            descriptors.append(diagnostics)
        flags = ('--remote-debugging-pipe', '--user-data-dir=/visit/profile',
                 '--load-extension=/visit/extension', '--disable-extensions-except=/visit/extension',
                 '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
                 '--disable-component-update', '--disable-sync', '--disable-default-apps',
                 '--disable-component-extensions-with-background-pages',
                 '--force-renderer-accessibility', '--lang=en-US', '--window-size=960,700', 'about:blank')
        with boundary('pipe-setup'):
            actions = [(os.POSIX_SPAWN_OPEN, fd, '/dev/null', mode, 0)
                       for fd, mode in ((0, os.O_RDONLY), (1, os.O_WRONLY))]
            actions += [(os.POSIX_SPAWN_DUP2, diagnostics, 2), (os.POSIX_SPAWN_DUP2, inbound, 3), (os.POSIX_SPAWN_DUP2, outbound, 4)]
            if hasattr(os, 'POSIX_SPAWN_CLOSEFROM'):
                actions.append((os.POSIX_SPAWN_CLOSEFROM, 5))
            else:
                opened = [int(name) for name in os.listdir('/proc/self/fd') if name.isdecimal()]
                require(len(opened) <= 512)
                for fd in opened:
                    if fd < 5:
                        continue
                    try:
                        inherited = os.get_inheritable(fd)
                    except OSError:
                        continue  # The completed listing can include its own retired descriptor.
                    if inherited:
                        actions.append((os.POSIX_SPAWN_CLOSE, fd))
        with boundary('process-spawn'):
            pid = os.posix_spawn(CHROME, (CHROME, *flags), environment, file_actions=actions, setsid=True)
        with boundary('pipe-setup'):
            client = Pipe(reply, command, deadline, targets)
            client.diagnostics = diagnostics
        descriptors.remove(reply)
        descriptors.remove(command)
        descriptors.remove(diagnostics)
        return pid, client
    except BaseException:
        if pid is not None:
            retire(pid, None)
        raise
    finally:
        for fd in descriptors:
            os.close(fd)


def retire(pid, client):
    if client is not None:
        try:
            client.request('Browser.close', timeout=1)
        except (BrowserFailure, OSError):
            pass
        finally:
            client.close()
    reaped = False
    for wait, effect in ((3, None), (2, signal.SIGTERM), (2, signal.SIGKILL)):
        if effect is not None:
            try:
                os.killpg(pid, effect)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if not reaped:
                reaped = os.waitpid(pid, os.WNOHANG)[0] == pid
            try:
                os.killpg(pid, 0)
            except ProcessLookupError:
                if reaped:
                    return
            time.sleep(.025)
    raise BrowserFailure('browser-retirement')


def markers(root=STATE, *, pending=False, include_entry=False):
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
            and info.st_mode & 0o077 == 0 and root.resolve() == root)
    found = {name.name for name in root.iterdir()}
    require(found <= MARKERS and 'duplicate' not in found)
    incomplete = set()
    for name in found:
        path = root / name
        raw = (name + '\n').encode('ascii')
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        except OSError:
            raise BrowserFailure('browser-marker') from None
        try:
            member = os.fstat(fd)
            require(stat.S_ISREG(member.st_mode) and member.st_uid == os.geteuid()
                    and stat.S_IMODE(member.st_mode) == 0o600 and member.st_nlink == 1)
            if pending and member.st_size == 0:
                incomplete.add(name)
            else:
                require(member.st_size == len(raw) and os.read(fd, len(raw) + 1) == raw)
            current = path.lstat()
            require((member.st_dev, member.st_ino) == (current.st_dev, current.st_ino))
        finally:
            os.close(fd)
    complete = found - incomplete
    require(not (complete & {'offered', 'denied', 'closed', 'refused'}) or 'entered' in complete)
    return complete if include_entry else complete - {'entered'}


def recovery_status(status, evidence):
    if status == PENDING and evidence == {'offered'}:
        return 'permission-pending'
    if status == UNCONFIRMED and evidence == {'offered', 'denied'}:
        return 'access-unconfirmed'
    raise BrowserFailure('browser-recovery')


def checked_screenshot(value, viewport):
    try:
        require(type(value) is str and 0 < len(value) <= (PNG_LIMIT * 4 + 2) // 3 + 4)
        raw = base64.b64decode(value, validate=True)
        require(24 <= len(raw) <= PNG_LIMIT and raw[:16] == b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR')
        size = struct.unpack_from('>II', raw, 16)
        require(size == viewport and all(0 < dimension <= 1024 for dimension in size))
        current = 8
        has_pixels = False
        for _ in range(4096):
            require(current + 12 <= len(raw))
            length, kind = struct.unpack_from('>I4s', raw, current)
            end = current + 12 + length
            require(end <= len(raw)
                    and zlib.crc32(raw[current + 4:end - 4]) == struct.unpack_from('>I', raw, end - 4)[0])
            if kind == b'IDAT' and length:
                has_pixels = True
            if kind == b'IEND':
                require(has_pixels and length == 0 and end == len(raw))
                return raw
            require(kind != b'IHDR' or current == 8)
            current = end
        require(False)
    except (ValueError, binascii.Error):
        raise BrowserFailure('browser-image') from None


def wait_for(predicate, deadline, span):
    limit = min(deadline, time.monotonic() + span)
    while time.monotonic() < limit:
        answer = predicate()
        if answer:
            require(time.monotonic() < limit)
            return answer
        time.sleep(.025)
    return None


def evaluate(client, session, expression, phase=None):
    if phase is not None:
        require(phase in ('worker-eval', 'action-eval'))
        client.eval_phase = phase
    try:
        reply = client.request('Runtime.evaluate', {'expression': expression, 'returnByValue': True,
                                                   'awaitPromise': True}, session=session)
    except ReplyFailure as failure:
        if phase:
            raise BrowserFailure(phase + ('-timeout' if failure.kind == 'timeout' else '-transport')) from None
        raise
    except (OSError, ValueError):
        if phase:
            raise BrowserFailure(phase + '-transport') from None
        raise
    finally:
        if phase:
            client.eval_phase = None
    if phase:
        if type(reply) is not dict:
            raise BrowserFailure(phase + '-result')
        if 'exceptionDetails' in reply:
            details = reply['exceptionDetails']
            exception = details.get('exception') if type(details) is dict else None
            description = exception.get('description') if type(exception) is dict else None
            classes = {
                "TypeError: Cannot read properties of undefined (reading 'query')": 'missing-api',
                "TypeError: Cannot read properties of undefined (reading 'openPopup')": 'missing-api',
                'Error: Extension context invalidated.': 'invalid-context',
                'Error: No current window': 'no-window',
            }
            kind = classes.get(description, 'exception') if type(description) is str else 'exception'
            raise BrowserFailure(phase + '-' + kind)
        if type(reply.get('result')) is not dict:
            raise BrowserFailure(phase + '-result')
        if 'value' not in reply['result']:
            raise BrowserFailure(phase + '-value')
        if len(json.dumps(reply['result']['value'], ensure_ascii=True)) > 65536:
            raise BrowserFailure(phase + '-oversized')
    require('exceptionDetails' not in reply and type(reply.get('result')) is dict)
    result = reply['result']
    require('value' in result and len(json.dumps(result['value'], ensure_ascii=True)) <= 65536)
    return result['value']


SNAPSHOT = """(() => {
  const box = e => {
    const b = e.getBoundingClientRect();
    const s = getComputedStyle(e);
    return {rectangle: [b.x, b.y, b.width, b.height],
      visible: !e.hidden && s.display !== 'none' && s.visibility === 'visible' && b.width > 0 && b.height > 0,
      enabled: !e.disabled && e.getAttribute('aria-disabled') !== 'true',
      text: e.textContent.trim(), focusVisible: e.matches(':focus-visible')};
  };
  const ids = ['approved-read', 'allow-origin', 'stop', 'attachment', 'attachment-with-receipt'];
  const controls = Object.fromEntries(ids.filter(id => document.getElementById(id))
    .map(id => [id, box(document.getElementById(id))]));
  const site = document.getElementById('requested-site');
  return {
    url: location.href,
    action: chrome.extension.getViews({type:'popup'}).includes(window),
    headings: [...document.querySelectorAll('h1')].map(e => e.textContent.trim()),
    width: innerWidth, height: innerHeight, epoch: performance.timeOrigin,
    status: document.getElementById('status').textContent.trim(),
    site: site && box(site), controls,
    focused: document.hasFocus(),
    active: document.activeElement?.id || '',
    lines: document.body.innerText.trim().split(/\\n+/).map(s => s.trim()).filter(Boolean)
  };
})()"""


def popup_view(raw, package, revision, status, *, site, allow, active=None):
    require(type(raw) is dict and set(raw) == {'url', 'action', 'headings', 'width', 'height', 'epoch',
                                             'status', 'site', 'controls', 'focused', 'active', 'lines'})
    require(raw['url'] == EXTENSION + PACKAGES[package][1] and raw['action'] is True
            and raw['headings'] == ['Kareero Companion'] and raw['status'] == status
            and all(type(raw[name]) is int and 0 < raw[name] <= 1024 for name in ('width', 'height'))
            and type(raw['epoch']) in (int, float) and math.isfinite(raw['epoch']) and raw['epoch'] > 0
            and type(raw['focused']) is bool and type(raw['active']) is str)
    expected = {'approved-read', 'allow-origin', 'stop'}
    if package == 'full':
        expected |= {'attachment', 'attachment-with-receipt'}
    require(type(raw['controls']) is dict and set(raw['controls']) == expected)

    def geometry(value):
        require(type(value) is dict and set(value) == {'rectangle', 'visible', 'enabled', 'text', 'focusVisible'}
                and type(value['rectangle']) is list and len(value['rectangle']) == 4
                and all(type(number) in (int, float) and math.isfinite(number) and abs(number) <= 4096
                        for number in value['rectangle'])
                and all(type(value[name]) is bool for name in ('visible', 'enabled', 'focusVisible'))
                and type(value['text']) is str)

    controls = raw['controls']
    for name in expected:
        value = controls[name]
        geometry(value)
        require(value['text'] == LABELS[name])
        if name != 'allow-origin':
            require(value['visible'])
    if allow == 'hidden':
        require(not controls['allow-origin']['visible'])
    else:
        require(controls['allow-origin']['visible'] and controls['allow-origin']['enabled'] == (allow == 'enabled'))
    if raw['site'] is not None:
        geometry(raw['site'])
    if site:
        require(raw['site'] is not None and raw['site']['visible'] and raw['site']['text'] == SITE)
    else:
        require(raw['site'] is None or (not raw['site']['visible'] and raw['site']['text'] == ''))
    observed = raw['lines']
    if revision == 'original':
        names = (['attachment', 'attachment-with-receipt'] if package == 'full' else []) + ['approved-read', 'allow-origin', 'stop']
        labels = [LABELS[name] for name in names if controls[name]['visible']]
        tail = ([status] if status else []) + ([SITE] if site else [])
        valid = (type(observed) is list and all(type(line) is str and line and line == line.strip() for line in observed)
                 and observed[:1] == ['Kareero Companion'] and (not tail or observed[-len(tail):] == tail))
        body = observed[1:len(observed) - len(tail) if tail else None] if valid else []
        offset = 0
        for line in body:
            remaining = line
            while remaining and offset < len(labels):
                label = labels[offset]
                if not remaining.startswith(label):
                    break
                remaining = remaining[len(label):]
                offset += 1
                if remaining:
                    if not remaining.startswith(' '):
                        break
                    remaining = remaining.lstrip(' ')
                    if not remaining:
                        break
            if remaining:
                valid = False
                break
        if not valid or offset != len(labels):
            raise BrowserFailure('popup-lines')
    else:
        lines = {'Kareero Companion', *(LABELS[name] for name, value in controls.items() if value['visible'])}
        lines.add('Open the page you approved in Kareero.')
        if package == 'full':
            lines.add('Use the current tab')
        if status:
            lines.add(status)
        if site:
            lines.add(SITE)
        if not (type(observed) is list and all(type(line) is str for line in observed)
                and len(observed) == len(lines) and set(observed) == lines):
            raise BrowserFailure('popup-lines')
    if active is not None:
        require(raw['focused'] and raw['active'] == active and controls[active]['focusVisible'])
        x, y, width, height = controls[active]['rectangle']
        require(x < raw['width'] and x + width > 0 and y < raw['height'] and y + height > 0)
    return raw


class Toolbar:
    def __init__(self, client, targets, package, revision, environment, pid):
        self.client, self.targets = client, targets
        self.package, self.revision = package, revision
        self.environment, self.pid = environment, pid
        self.tab = None
        self.popup_id = None
        self.popup_session = None
        self.frame_id = None
        self.epoch = None
        self.first_diagnostic = True
        self.offer_status = 'unread'

    def live_targets(self, popup_allowed=True, *, absolute=None):
        if absolute is None:
            reply = self.client.request('Target.getTargets')
        else:
            reply = self.client.request('Target.getTargets', absolute=absolute)
        return self.targets.verify(reply.get('targetInfos'), popup_allowed=popup_allowed)

    @contextmanager
    def worker(self, *, action=False, expected=None):
        prefix = 'first-action-worker' if action else 'first-worker'
        diagnostic = self.first_diagnostic
        with boundary('exact-worker'):
            with boundary(prefix + '-discovery' if diagnostic else 'exact-worker'):
                target = wait_for(lambda: self.live_targets().get('worker'), self.client.deadline, 8)
                require(target is not None and (expected is None or target == expected))
            with boundary(prefix + '-attach' if diagnostic else 'exact-worker'):
                session = self.attach(target)
        try:
            yield session
        except BaseException:
            try:
                self.client.request('Target.detachFromTarget', {'sessionId': session})
            except Exception:
                pass
            raise
        else:
            with boundary(prefix + '-release' if diagnostic else 'exact-worker'):
                self.client.request('Target.detachFromTarget', {'sessionId': session})

    def attach(self, identifier):
        reply = self.client.request('Target.attachToTarget', {'targetId': identifier, 'flatten': True})
        session = reply.get('sessionId')
        require(type(session) is str and re.fullmatch(r'[A-Za-z0-9._-]{1,128}', session))
        return session

    def guard_no_grant(self):
        require(type(self.revision) is str and self.revision in REVISION)
        listeners = ('onMessage', 'onConnect') if self.revision == 'changed' else ('onMessage',)
        with self.worker() as session:
            with boundary('first-worker-read') if self.first_diagnostic else nullcontext():
                query = ("""let api, query, pending;
              try { api = chrome.tabs; } catch { return 'tabs-accessor'; }
              if (api == null) return 'tabs-missing';
              try { query = api.query; } catch { return 'tabs-lookup'; }
              if (typeof query !== 'function') return 'tabs-not-callable';
              try { pending = Reflect.apply(query, api, [{}]); } catch { return 'tabs-invocation'; }
              try { tabs = await pending; } catch { return 'tabs-rejected'; }"""
                         if self.first_diagnostic else
                         "try { tabs = await chrome.tabs.query({}); } catch { return 'tabs-query'; }")
                readiness = """const listeners = LISTENERS.map(name => ({
                name, receiver: null, method: null, registered: false,
              }));
              let bound = null, seenId = false;
              let initial, last;
              try { initial = last = performance.now(); } catch { return 'ready-clock'; }
              if (typeof initial !== 'number' || !Number.isFinite(initial)) return 'ready-clock';
              let ready = false;
              for (let count = 0; count < 40; count++) {
                let runtime, id, now;
                try {
                  now = performance.now();
                  if (typeof now !== 'number' || !Number.isFinite(now) || now < last) return 'ready-clock';
                  last = now;
                  if (now - initial > 1000) return 'ready-timeout';
                  runtime = typeof chrome === 'undefined' ? undefined : chrome.runtime;
                  if (runtime == null && bound !== null) return 'ready-changed';
                  if (runtime != null) {
                    if (typeof runtime !== 'object') return 'ready-shape';
                    if (bound !== null && runtime !== bound) return 'ready-changed';
                    bound = runtime;
                    id = runtime.id;
                    if (id == null && seenId) return 'ready-changed';
                    if (id != null && typeof id !== 'string') return 'ready-shape';
                    if (id != null && id !== 'ecmebohahpppjkdmbelpjhgjajogncjk') return 'ready-identity';
                    if (id != null) seenId = true;
                    const receivers = listeners.map(listener => runtime[listener.name]);
                    if (listeners.some((listener, index) =>
                        listener.receiver !== null && receivers[index] !== listener.receiver)) return 'ready-changed';
                    for (const [index, listener] of listeners.entries()) {
                      const receiver = receivers[index];
                      if (receiver == null) continue;
                      if (typeof receiver !== 'object') return 'ready-shape';
                      listener.receiver = receiver;
                      const method = receiver.hasListeners;
                      if (typeof method !== 'function') return 'ready-shape';
                      if (listener.method !== null && method !== listener.method) return 'ready-changed';
                      listener.method = method;
                      const registered = Reflect.apply(method, receiver, []);
                      if (typeof registered !== 'boolean') return 'ready-shape';
                      if (listener.registered && !registered) return 'ready-changed';
                      listener.registered = registered;
                    }
                    if (id != null && listeners.every(listener => listener.registered)) {
                      if (chrome.runtime !== bound || bound.id !== id ||
                          listeners.some(listener => bound[listener.name] !== listener.receiver) ||
                          listeners.some(listener => listener.receiver.hasListeners !== listener.method))
                        return 'ready-changed';
                      now = performance.now();
                      if (typeof now !== 'number' || !Number.isFinite(now) || now < last) return 'ready-clock';
                      if (now - initial > 1000) return 'ready-timeout';
                      ready = true; break;
                    }
                  }
                } catch { return 'ready-accessor'; }
                if (count === 39) break;
                await new Promise(resolve => setTimeout(resolve, 25));
              }
              if (!ready) return 'ready-timeout';"""
                readiness = readiness.replace('LISTENERS', json.dumps(listeners), 1) if self.first_diagnostic else ''
                evidence = evaluate(self.client, session, f"""(async () => {{
              let tabs, grant, permissions;
              {readiness}
              {query}
              try {{ grant = await chrome.permissions.contains({{origins:[{json.dumps(SITE + '/*')}]}}); }}
              catch {{ return 'permissions-contains'; }}
              try {{ permissions = await chrome.permissions.getAll(); }} catch {{ return 'permissions-get-all'; }}
              return [grant, tabs.map(t => [t.id, t.windowId]), permissions.origins || []];
            }})()""", phase='worker-eval' if self.first_diagnostic else None)
                if type(evidence) is str and (evidence in WORKER_OPERATIONS
                        or self.first_diagnostic and evidence in FIRST_WORKER_OPERATIONS):
                    raise BrowserFailure('worker-eval-' + evidence)
        with boundary('first-worker-validation') if self.first_diagnostic else nullcontext():
            require(type(evidence) is list and len(evidence) == 3 and evidence[0] is False and evidence[2] == []
                    and type(evidence[1]) is list and len(evidence[1]) == 1
                    and type(evidence[1][0]) is list and len(evidence[1][0]) == 2
                    and all(type(value) is int and value >= 0 for value in evidence[1][0]))
            tab = tuple(evidence[1][0])
            require(self.tab is None or tab == self.tab)
            self.tab = tab
        with boundary('first-worker-inventory') if self.first_diagnostic else nullcontext():
            self.live_targets()

    def initial_window(self):
        require(type(self.tab) is tuple and len(self.tab) == 2 and type(self.tab[1]) is int and self.tab[1] >= 0
                and Targets.valid_identity(self.popup_session) and self.targets.confirmed_popup(self.popup_id))
        expression = """(async () => {
          try {
            const w = await chrome.windows.getLastFocused();
            if (!w || !Number.isInteger(w.id) || typeof w.focused !== 'boolean' ||
                typeof w.incognito !== 'boolean' || typeof w.type !== 'string') return 'unavailable';
            if (w.id !== WINDOW_ID || w.incognito || w.type !== 'normal') return 'other';
            return w.focused ? 'focused' : 'unfocused';
          } catch { return 'unavailable'; }
        })()""".replace('WINDOW_ID', str(self.tab[1]), 1)
        result = evaluate(self.client, self.popup_session, expression)
        return result if type(result) is str and result in WINDOW_STATES else 'unavailable'

    def open(self):
        with boundary('action-target'):
            with boundary('first-action-inventory' if self.first_diagnostic else 'action-target'):
                original = self.live_targets(popup_allowed=False)
                require('popup' not in original)
                context = self.targets.blank_context
                require(self.targets.valid_identity(context))
            confirmed = None
            try:
                with self.worker(action=True, expected=original.get('worker')) as session:
                    with boundary('first-action-call' if self.first_diagnostic else 'action-target'):
                        self.targets.arm_open(self.targets.worker_seen, context)
                        self.targets.action_diagnostic = self.first_diagnostic
                        try:
                            result = evaluate(self.client, session,
                                              '(async () => { await chrome.action.openPopup(); return true; })()',
                                              phase='action-eval' if self.first_diagnostic else None)
                        finally:
                            self.targets.action_diagnostic = False
                        if self.first_diagnostic and result is not True:
                            raise BrowserFailure('action-eval-nontrue')
                        require(result is True)
                with boundary('first-action-target' if self.first_diagnostic else 'action-target'):
                    target = wait_for(lambda: self.live_targets().get('popup'), self.client.deadline, 5)
                    require(target is not None and target != self.popup_id and self.targets.confirmed_popup(target))
                    confirmed = target
            finally:
                self.targets.action_diagnostic = False
                self.targets.retire_open(confirmed)
            self.popup_id = confirmed
            with boundary('first-action-attach' if self.first_diagnostic else 'action-target'):
                self.popup_session = self.attach(confirmed)
                require(self.targets.confirmed_popup(confirmed))
            with boundary('first-action-frame' if self.first_diagnostic else 'action-target'):
                self.frame_id = self.frame()
            self.epoch = None

    def frame(self):
        tree = self.client.request('Page.getFrameTree', session=self.popup_session).get('frameTree')
        require(type(tree) is dict and not tree.get('childFrames') and type(tree.get('frame')) is dict)
        frame = tree['frame']
        require(frame.get('url') == self.targets.popup_url and not frame.get('parentId')
                and all(type(frame.get(key)) is str and frame[key] for key in ('id', 'loaderId')))
        return frame['id'], frame['loaderId']

    def snapshot(self):
        require(self.live_targets().get('popup') == self.popup_id and self.frame() == self.frame_id)
        evidence = evaluate(self.client, self.popup_session, SNAPSHOT)
        require(type(evidence) is dict and evidence.get('action') is True
                and (self.epoch is None or evidence.get('epoch') == self.epoch))
        self.epoch = evidence.get('epoch')
        return evidence

    def key(self, key, *, popup_may_close=False):
        code, number = INPUT[key]
        session, target = self.popup_session, self.popup_id
        if key == 'Enter':
            require(Targets.valid_identity(session) and Targets.valid_identity(target)
                    and self.targets.confirmed_popup(target))
        for kind in ('keyDown' if key == 'Enter' else 'rawKeyDown', 'keyUp'):
            require(self.popup_session == session and self.popup_id == target)
            event = {
                'type': kind, 'key': key, 'code': code, 'windowsVirtualKeyCode': number,
                'nativeVirtualKeyCode': number, 'modifiers': 0, 'autoRepeat': False,
            }
            if kind == 'keyDown':
                event.update(text='\r', unmodifiedText='\r')
            try:
                self.client.request('Input.dispatchKeyEvent', event, session=session)
            except CommandFailure:
                if not (popup_may_close and kind == 'keyUp' and 'popup' not in self.live_targets()):
                    raise

    def focus(self, target, status, *, site, allow, stage, already_focused=False):
        require(stage in FOCUS_STAGES)
        def stop(reason):
            raise BrowserFailure(f'focus-{stage}-{reason}')
        with boundary('focus'):
            for count in range(9):
                try:
                    raw = self.snapshot()
                except BrowserFailure as error:
                    if str(error) in FAILURE_STAGES and str(error) != 'browser-guard':
                        raise
                    stop('snapshot')
                except Exception:
                    stop('snapshot')
                try:
                    view = popup_view(raw, self.package, self.revision, status, site=site, allow=allow)
                except BrowserFailure as error:
                    stop('lines' if str(error) == 'popup-lines' else 'content')
                except Exception:
                    stop('content')
                if not view['focused']:
                    stop('document')
                if view['active'] not in ('', *view['controls']) or target not in view['controls']:
                    stop('control')
                if not view['controls'][target]['enabled']:
                    stop('enabled')
                if view['active'] == target:
                    if not view['controls'][target]['focusVisible']:
                        stop('ring')
                    x, y, width, height = view['controls'][target]['rectangle']
                    if not (x < view['width'] and x + width > 0 and y < view['height'] and y + height > 0):
                        stop('view')
                    return view
                if already_focused:
                    stop('control')
                if count >= 8:
                    stop('exhausted')
                try:
                    self.key('Tab')
                except BrowserFailure as error:
                    if str(error) in FAILURE_STAGES and str(error) != 'browser-guard':
                        raise
                    stop('key')
                except Exception:
                    stop('key')
            stop('exhausted')

    def observe(self, capture, label, status, *, site, allow, active=None):
        with boundary('screenshot'):
            def current():
                return popup_view(self.snapshot(), self.package, self.revision, status, site=site, allow=allow, active=active)

            start = current()
            taken = False

            def run_expression(expression):
                require(type(expression) is str and 0 < len(expression) <= 16384)
                require(current() == start)
                value = evaluate(self.client, self.popup_session, expression)
                require(current() == start)
                return value

            def screenshot():
                nonlocal taken
                require(not taken and current() == start)
                taken = True
                response = self.client.request('Page.captureScreenshot',
                                               {'format': 'png', 'fromSurface': True, 'captureBeyondViewport': False},
                                               session=self.popup_session)
                value = checked_screenshot(response.get('data'), (start['width'], start['height']))
                require(current() == start)
                return value

            capture(label, run_expression, screenshot)
            require(taken and current() == start)

    def wait_status(self, choices, span=5):
        def inspect():
            with boundary('first-action-snapshot') if self.first_diagnostic else nullcontext():
                view = self.snapshot()
            self.offer_status = offer_status_category(view.get('status'))
            return (view['status'], view) if view.get('status') in choices else None
        return wait_for(inspect, self.client.deadline, span)


def offer_status_category(value):
    if type(value) is not str:
        return 'unread'
    if value == '':
        return 'empty'
    if value == 'Checking the approved page…':
        return 'checking'
    if value == 'No active Kareero browser session.':
        return 'inactive'
    if value == 'Kareero browser session unavailable.':
        return 'message-error'
    if value == 'Kareero could not confirm the browser session. Choose End session before trying again.':
        return 'unavailable'
    if value in (UNCONFIRMED, PENDING):
        return 'unconfirmed'
    return 'other'


def offer_receipt_category():
    try:
        found = markers(include_entry=True)
    except (BrowserFailure, OSError, ValueError):
        return 'conflict', 'unknown'
    entry = 'entered' if 'entered' in found else 'absent'
    found = found - {'entered'}
    if found and entry != 'entered':
        return 'conflict', entry
    receipt = {frozenset(): 'none', frozenset({'refused'}): 'refused', frozenset({'closed'}): 'closed',
               frozenset({'offered'}): 'offered', frozenset({'offered', 'closed'}): 'offered-closed'}.get(
                   frozenset(found), 'conflict')
    return receipt, entry


def startup_time(deadline):
    if time.monotonic() >= deadline:
        raise BrowserFailure('startup-deadline')


def startup_request(client, method, deadline):
    startup_time(deadline)
    try:
        value = client.request(method, timeout=STARTUP_SECONDS, absolute=deadline)
    except ReplyFailure as failure:
        if failure.kind == 'timeout':
            raise BrowserFailure('startup-deadline') from None
        raise
    startup_time(deadline)
    return value


def initial_targets(client, targets, deadline):
    with boundary('initial-inventory'):
        try:
            response = startup_request(client, 'Target.getTargets', deadline)
        except BrowserFailure as failure:
            if targets.invalid or isinstance(failure, ReplyFailure):
                raise BrowserFailure(targets.startup_failure or 'startup-target-reply') from None
            raise
        with boundary('startup-target-rejected'):
            if type(response) is not dict or set(response) != {'targetInfos'}:
                raise BrowserFailure('startup-target-reply')
            return targets.startup_inventory(response['targetInfos'])


PROCESS_TYPES = frozenset(('browser', 'renderer', 'gpu', 'utility', 'zygote', 'sandbox helper',
                           'plugin', 'broker', 'other'))
# Chromium labels utility children with the exact Mojo interface in the
# process inventory. These fixed non-renderer services never count as proof.
SERVICE_TYPES = frozenset(('network.mojom.NetworkService', 'storage.mojom.StorageService',
                           'audio.mojom.AudioService', 'data_decoder.mojom.DataDecoderService'))
MAX_PID = (1 << 31) - 1
STATUS_FIELDS = frozenset((b'Pid', b'Tgid', b'Uid', b'Seccomp', b'NoNewPrivs'))
PROCESS_STATES = frozenset(bytes((state,)) for state in b'RSDZTtXxKWPI')


def process_inventory(client, deadline):
    with boundary('startup-process-inventory'):
        response = startup_request(client, 'SystemInfo.getProcessInfo', deadline)
        if type(response) is not dict or set(response) != {'processInfo'}:
            raise BrowserFailure('startup-process-reply')
        processes = response['processInfo']
        if type(processes) is not list or len(processes) > 48:
            raise BrowserFailure('startup-process-reply')
        seen, renderers = set(), []
        for item in processes:
            if type(item) is not dict or set(item) != {'id', 'type', 'cpuTime'}:
                raise BrowserFailure('startup-process-fields')
            pid, kind, cpu = item['id'], item['type'], item['cpuTime']
            if type(pid) is not int or not 1 < pid <= MAX_PID or pid in seen:
                raise BrowserFailure('startup-process-id')
            if type(cpu) not in (int, float) or not 0 <= cpu <= 10**12:
                raise BrowserFailure('startup-process-cpu')
            if type(kind) is not str:
                raise BrowserFailure('startup-process-kind')
            if kind.lower() not in PROCESS_TYPES and kind not in SERVICE_TYPES:
                if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,47}(?:\.[A-Za-z][A-Za-z0-9_]{0,47}){1,4}', kind) is None or '.mojom.' not in kind or len(kind) > 160:
                    raise BrowserFailure('startup-process-kind')
                proc_service(pid, os.geteuid(), kind, deadline)
            seen.add(pid)
            if kind.lower() == 'renderer':
                renderers.append(pid)
        return tuple(sorted(renderers))


def read_proc(directory, name, maximum, deadline):
    startup_time(deadline)
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
    try:
        result = bytearray()
        while len(result) <= maximum:
            startup_time(deadline)
            data = os.read(descriptor, maximum + 1 - len(result))
            startup_time(deadline)
            if not data:
                require(result.endswith(b'\n') and b'\0' not in result)
                return bytes(result)
            result.extend(data)
        raise BrowserFailure('startup-renderer-status')
    finally:
        os.close(descriptor)


def proc_start(data, pid):
    prefix = f'{pid} ('.encode('ascii')
    require(data.startswith(prefix) and data.endswith(b'\n'))
    end = data.rfind(b') ')
    require(end > len(prefix))
    fields = data[end + 2:-1].split()
    require(len(fields) >= 20 and fields[0] in PROCESS_STATES
            and re.fullmatch(rb'[1-9][0-9]{0,19}', fields[19]) is not None)
    start = int(fields[19])
    require(start < 1 << 64)
    return start, fields[0] in (b'Z', b'X', b'x')


def proc_sandbox(data, pid, uid):
    found = {}
    for line in data.splitlines():
        key, separator, value = line.partition(b':')
        if key.strip() in STATUS_FIELDS:
            require(separator and key in STATUS_FIELDS and key not in found)
            found[key] = value.split()
    require(found.keys() == STATUS_FIELDS)
    expected_pid, expected_uid = str(pid).encode(), str(uid).encode()
    require(found[b'Pid'] == found[b'Tgid'] == [expected_pid] and found[b'Uid'] == [expected_uid] * 4
            and found[b'Seccomp'] in ([b'0'], [b'1'], [b'2']) and found[b'NoNewPrivs'] in ([b'0'], [b'1']))
    return found[b'Seccomp'] == [b'2'] and found[b'NoNewPrivs'] == [b'1']


def current_proc(path, deadline):
    startup_time(deadline)
    try:
        info = os.stat(path, follow_symlinks=False)
    except (FileNotFoundError, ProcessLookupError):
        info = None
    startup_time(deadline)
    return info


def proc_renderer(pid, uid, deadline):
    path = f'/proc/{pid}'
    with boundary('startup-renderer-status'):
        startup_time(deadline)
        try:
            directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except (FileNotFoundError, ProcessLookupError):
            startup_time(deadline)
            return None
        try:
            identity = os.fstat(directory)
            try:
                first, dead = proc_start(read_proc(directory, 'stat', 4096, deadline), pid)
                status = read_proc(directory, 'status', 16384, deadline)
                last, exited = proc_start(read_proc(directory, 'stat', 4096, deadline), pid)
            except (FileNotFoundError, ProcessLookupError):
                current = current_proc(path, deadline)
                if current is None or not os.path.samestat(identity, current):
                    return None
                raise BrowserFailure('startup-renderer-status') from None
            current = current_proc(path, deadline)
            if current is None or not os.path.samestat(identity, current):
                return None
            require(first == last)
            sandbox = proc_sandbox(status, pid, uid)
            return None if dead or exited else ((pid, first), sandbox)
        finally:
            os.close(directory)


def read_cmdline(directory, deadline):
    startup_time(deadline)
    descriptor = os.open('cmdline', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
    try:
        value = bytearray()
        while len(value) <= 16384:
            startup_time(deadline)
            part = os.read(descriptor, 16385 - len(value))
            startup_time(deadline)
            if not part:
                require(value and value.endswith(b'\0') and len(value) <= 16384)
                return bytes(value)
            value.extend(part)
        raise BrowserFailure('startup-service-proof')
    finally:
        os.close(descriptor)


def service_arguments(data, service):
    require(type(data) is bytes and 0 < len(data) <= 16384 and data.endswith(b'\0'))
    args = data[:-1].split(b'\0')
    require(all(args) and len(args) <= 256 and not args[0].startswith(b'-') and b'--' not in args)
    # A single dash, an extra dash or an alternate spelling cannot hide a competing switch.
    def switches(prefix):
        return [item for item in args[1:] if item.startswith(b'-') and item.lstrip(b'-').lower().startswith(prefix)]

    kinds = switches(b'type')
    subtypes = switches(b'utility-sub-type')
    require(kinds == [b'--type=utility'] and subtypes == [b'--utility-sub-type=' + service.encode('ascii')])


def proc_service(pid, uid, service, deadline):
    """Prove this named service in its held private process directory; retain no arguments."""
    path = f'/proc/{pid}'
    with boundary('startup-service-proof'):
        startup_time(deadline)
        directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            original = os.fstat(directory)
            executable = os.stat(CHROME)
            require(stat.S_ISREG(executable.st_mode))
            first, dead = proc_start(read_proc(directory, 'stat', 4096, deadline), pid)
            proc_sandbox(read_proc(directory, 'status', 16384, deadline), pid, uid)
            before = os.stat('exe', dir_fd=directory)
            first_args = read_cmdline(directory, deadline)
            last_args = read_cmdline(directory, deadline)
            after = os.stat('exe', dir_fd=directory)
            executable_after = os.stat(CHROME)
            proc_sandbox(read_proc(directory, 'status', 16384, deadline), pid, uid)
            last, exited = proc_start(read_proc(directory, 'stat', 4096, deadline), pid)
            current = current_proc(path, deadline)
            require(current is not None and os.path.samestat(original, current)
                    and os.path.samestat(executable, before) and os.path.samestat(executable, after)
                    and os.path.samestat(executable, executable_after)
                    and first == last and not dead and not exited and first_args == last_args)
            service_arguments(first_args, service)
            startup_time(deadline)
        finally:
            os.close(directory)


def confirm_startup(client, targets):
    deadline = min(client.deadline, time.monotonic() + STARTUP_SECONDS)
    uid = os.geteuid()
    known_sandboxed = set()
    prior = None
    pending = 'startup-blank-missing'
    while time.monotonic() < deadline:
        inventory = initial_targets(client, targets, deadline)
        if 'blank' in inventory:
            pids = process_inventory(client, deadline)
            renderers = []
            pending = 'startup-no-renderers' if not pids else 'startup-renderers-changing'
            for pid in pids:
                row = proc_renderer(pid, uid, deadline)
                if row is None:
                    continue
                identity, sandbox = row
                if not sandbox:
                    if identity in known_sandboxed:
                        raise BrowserFailure('startup-sandbox-flags')
                    pending = 'startup-sandbox-flags'
                else:
                    known_sandboxed.add(identity)
                    renderers.append(identity)
            sample = (inventory, tuple(renderers)) if renderers and len(renderers) == len(pids) else None
            if sample is not None and sample == prior:
                final = initial_targets(client, targets, deadline)
                if final == inventory:
                    startup_time(deadline)
                    targets.startup_active = False
                    return
                sample = None
            prior = sample
        else:
            prior = None
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(.025, remaining))
    raise BrowserFailure(pending)


def desktop_command(command, environment, client, limit=2):
    timeout = min(limit, client.deadline - time.monotonic())
    require(timeout > 0)
    result = subprocess.run(command, env=environment, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=timeout, check=True)
    require(not result.stderr and len(result.stdout) <= 256)
    return result.stdout


def focused_window(toolbar):
    display = toolbar.environment
    client = toolbar.client
    def number(arguments):
        raw = desktop_command(('/usr/bin/xdotool', 'getwindowfocus', *arguments), display, client)
        require(re.fullmatch(rb'[1-9][0-9]{0,9}\n', raw))
        return raw.strip().decode('ascii')

    focused = number(('-f',))
    # xdotool's ordinary form climbs only the focused window's parent
    # chain to the window-manager client. Keep both identities.
    client_window = number(())
    owner = desktop_command(('/usr/bin/xprop', '-id', client_window, '_NET_WM_PID'), display, client)
    require(owner == f'_NET_WM_PID(CARDINAL) = {toolbar.pid}\n'.encode() and number(('-f',)) == focused)
    return focused, client_window



def collect_prompt_reply(child, response, deadline):
    channels = {response: 'result', child.stdout.fileno(): 'stdout', child.stderr.fileno(): 'stderr'}
    waiting = select.poll()
    for fd in channels:
        waiting.register(fd, select.POLLIN)
    reply = bytearray()
    while channels:
        delay = deadline - time.monotonic()
        if delay <= 0:
            return 'unclosed' if child.poll() is not None else 'deadline'
        for fd, state in waiting.poll(math.ceil(delay * 1000)):
            if time.monotonic() >= deadline:
                return 'unclosed' if child.poll() is not None else 'deadline'
            if state & (select.POLLERR | select.POLLNVAL):
                return 'unavailable'
            channel = channels[fd]
            if channel != 'result':
                if os.read(fd, 1):
                    return channel
                waiting.unregister(fd)
                del channels[fd]
                continue
            data = os.read(fd, PROMPT_REPLY_LIMIT + 1 - len(reply))
            if data:
                reply.extend(data)
                if len(reply) > PROMPT_REPLY_LIMIT:
                    return 'malformed'
            else:
                waiting.unregister(fd)
                del channels[fd]
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return 'deadline'
    exit_status = child.wait(timeout=remaining)
    if time.monotonic() >= deadline:
        return 'deadline'
    if exit_status:
        return 'interrupted' if exit_status < 0 else 'exit'
    if not reply:
        return 'missing'
    return PROMPT_REPLIES.get(bytes(reply), 'malformed')


def run_prompt_observer(command, environment, deadline):
    # Reserve time to kill and reap only this child if the wire deadline expires.
    wire_deadline = deadline - PROMPT_RETIREMENT
    if time.monotonic() >= wire_deadline:
        return 'deadline'
    response, writer = os.pipe2(os.O_CLOEXEC)
    child = None
    try:
        try:
            child = subprocess.Popen((*command, str(writer)), env=environment, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(writer,))
        finally:
            os.close(writer)
        try:
            return collect_prompt_reply(child, response, wire_deadline)
        except subprocess.TimeoutExpired:
            return 'deadline'
    finally:
        os.close(response)
        if child is not None:
            child.stdout.close()
            child.stderr.close()
            if child.poll() is None:
                child.kill()
                try:
                    child.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    raise BrowserFailure('browser-retirement') from None


def prompt_state(toolbar, deadline=None, *, after_enter=False):
    if deadline is None:
        deadline = toolbar.client.deadline
    end = min(deadline, toolbar.client.deadline, time.monotonic() + 3)
    try:
        session_id, address, access_id = toolbar.accessibility
        validated = ACCESS_ADDRESS.fullmatch(address)
        if (validated is None or not socket_witness(session_id) or not socket_witness(access_id)
                or session_id == access_id):
            return 'bus'
    except (AttributeError, TypeError, ValueError):
        return 'bus'
    if type(toolbar.package) is not str or toolbar.package not in PACKAGES:
        return 'unavailable'
    environment = {**toolbar.environment, 'KAREERO_PRIVATE_ACCESSIBILITY_GUID': validated[1] or ''}
    arguments = (*session_id, *access_id, int((end - PROMPT_RETIREMENT) * 1_000_000_000))
    try:
        # Only an exact target inventory plus the existing distinguished
        # target's destruction can prove the toolbar closed after Enter.
        def popup_binding():
            try:
                live = toolbar.live_targets(absolute=end)
            except BrowserFailure as error:
                if str(error) == 'browser-retirement':
                    raise
                return None
            if live.get('popup') == toolbar.popup_id and toolbar.targets.confirmed_popup(toolbar.popup_id):
                return 'open'
            if ('popup' not in live and toolbar.targets.popup is None and not toolbar.targets.invalid
                    and Targets.valid_identity(toolbar.popup_id) and toolbar.targets.destroyed_popup == toolbar.popup_id):
                return 'closed'
            return None

        prior = popup_binding() if after_enter else None
        if after_enter and prior is None:
            return 'unavailable'
        verdict = run_prompt_observer(('/usr/bin/python3', '-ISB', str(Path(__file__).resolve()),
                                       '--observe-native-prompt', toolbar.package, str(toolbar.pid), *map(str, arguments)),
                                      environment, end)
        if verdict not in ('present', 'absent', *CLOSED_PROMPT_RESULTS):
            return verdict
        if not after_enter:
            return verdict if verdict in ('present', 'absent') else 'dialog-other'
        if time.monotonic() >= end or popup_binding() != prior or time.monotonic() >= end:
            return 'unavailable'
        if verdict in CLOSED_PROMPT_RESULTS:
            return CLOSED_PROMPT_RESULTS[verdict] if prior == 'closed' else 'dialog-other'
        return verdict if prior == 'open' else 'dialog-other'
    except OSError:
        return 'unavailable'


def confirm_permission_prompt(toolbar):
    before = prompt_state(toolbar)
    if before != 'absent':
        return 'prompt-before-' + before
    toolbar.focus('allow-origin', OFFERED, site=True, allow='enabled', stage='offer', already_focused=True)
    require(markers() == {'offered'})
    toolbar.key('Enter', popup_may_close=True)
    outcome = wait_for_prompt(toolbar, 'present', 8)
    if outcome == 'present':
        return None
    return 'prompt-after-missing' if outcome == 'absent' else 'prompt-after-unverified'


def wait_for_prompt(toolbar, expected, span):
    deadline = min(toolbar.client.deadline, time.monotonic() + span)
    opposite = 'absent' if expected == 'present' else 'present'
    outcome = 'deadline'
    while time.monotonic() < deadline:
        outcome = prompt_state(toolbar, deadline, after_enter=True)
        if outcome != opposite:
            return outcome
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(.025, remaining))
    return outcome


def escape_owned(toolbar, prompt):
    # Check X ownership before and after the independent native sample.
    window = focused_window(toolbar)
    require(prompt_state(toolbar, after_enter=prompt == 'present') == prompt and focused_window(toolbar) == window)
    desktop_command(('/usr/bin/xdotool', 'key', 'Escape'), toolbar.environment, toolbar.client)


def dialog_has_offer(dialog):
    site = re.compile(r'(?<![A-Za-z0-9./@:-])(?:https://)?careers\.example\.invalid(?![A-Za-z0-9._:/-])')
    deny = {"Don't allow", "Don’t allow", "Cancel"}
    return (len(dialog['buttons']) == 2 and dialog['buttons'].count('Allow') == 1
            and any(name in deny for name in dialog['buttons'])
            and any(site.search(text) for text in dialog['text']))


GI_DIRECTORY = Path('/usr/lib/python3/dist-packages')
VIEWER = 61002
SESSION_SOCKET = Path('/visit/run/session-bus')
ACCESS_SOCKET = Path('/visit/run/at-spi/bus_87')
SESSION_ADDRESS = re.compile(r'unix:path=/visit/run/session-bus(?:,guid=[a-f0-9]{32})?')
ACCESS_ADDRESS = re.compile(r'unix:path=/visit/run/at-spi/bus_87(?:,guid=([a-f0-9]{32}))?')
BUS = 'org.freedesktop.DBus'
BUS_OBJECT = '/org/freedesktop/DBus'
PROPERTIES = BUS + '.Properties'
ACCESS_SERVICE = 'org.a11y.Bus'
ACCESS_OBJECT = '/org/a11y/bus'
REGISTRY = 'org.a11y.atspi.Registry'
ACCESSIBLE = 'org.a11y.atspi.Accessible'
TEXT = 'org.a11y.atspi.Text'
DOCUMENT = 'org.a11y.atspi.Document'
ROOT_OBJECT = '/org/a11y/atspi/accessible/root'
UNIQUE_NAME = re.compile(r':[0-9]{1,10}\.[0-9]{1,10}')
OBJECT_PATH = re.compile(r'/org/a11y/atspi/accessible(?:/[A-Za-z0-9_]{1,80}){1,8}')


def native_atspi():
    # Keep isolated imports from the same immutable system package; neither
    # importing enums nor reading Gio initializes libatspi's cached desktop.
    expected = GI_DIRECTORY / 'gi' / '__init__.py'
    try:
        spec = PathFinder.find_spec('gi', [str(GI_DIRECTORY)])
        if ('gi' in sys.modules or str(GI_DIRECTORY) in sys.path or spec is None
                or type(spec.loader) is not SourceFileLoader or spec.origin != str(expected)
                or list(spec.submodule_search_locations or ()) != [str(expected.parent)]
                or expected.resolve(strict=True) != expected or not expected.is_file()
                or expected.stat().st_uid != 0 or expected.stat().st_mode & 0o022):
            return None, 'binding'
        sys.path.append(str(GI_DIRECTORY))
        resolved = find_spec('gi')
        if (resolved is None or type(resolved.loader) is not SourceFileLoader or resolved.origin != str(expected)
                or list(resolved.submodule_search_locations or ()) != [str(expected.parent)]):
            return None, 'binding'
        import gi
    except (ImportError, OSError, RuntimeError, ValueError):
        return None, 'binding'
    try:
        gi.require_version('Atspi', '2.0')
        gi.require_version('Gio', '2.0')
        from gi.repository import Atspi, Gio, GLib
        return (Atspi, Gio, GLib), None
    except Exception:
        return None, 'support'


class PromptSampleFailure(Exception):
    pass


def sample_require(condition, reason):
    if not condition:
        raise PromptSampleFailure(reason)


def socket_witness(value):
    return (type(value) is tuple and len(value) == 2 and type(value[0]) is int and type(value[1]) is int
            and 0 <= value[0] < 2**64 and 0 < value[1] < 2**64)


def private_socket(path):
    parent = path.parent.lstat()
    node = path.lstat()
    sample_require(stat.S_ISDIR(parent.st_mode) and parent.st_uid == VIEWER and stat.S_IMODE(parent.st_mode) == 0o700
                   and stat.S_ISSOCK(node.st_mode) and node.st_uid == VIEWER and path.resolve(strict=True) == path, 'bus')
    return node.st_dev, node.st_ino


class PromptBus:
    def __init__(self, gio, glib, address, deadline):
        self.gio, self.glib, self.deadline = gio, glib, deadline
        flags = gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        self.connection = gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        self.connection.set_exit_on_close(False)

    def call(self, destination, path, interface, method, parameters, answer, reason, *, inner=None):
        remaining = self.deadline - time.monotonic()
        sample_require(remaining > 0, 'deadline')
        try:
            arguments = self.glib.Variant(*parameters) if parameters is not None else None
            value = self.connection.call_sync(destination, path, interface, method, arguments,
                                              self.glib.VariantType.new(answer), self.gio.DBusCallFlags.NO_AUTO_START,
                                              max(1, int(remaining * 1000)), None)
            sample_require(time.monotonic() < self.deadline, 'deadline')
            sample_require(value.get_type_string() == answer and value.n_children() == 1
                           and value.get_size() <= 16_384, reason)
            child = value.get_child_value(0)
            if inner is not None:
                sample_require(child.get_type_string() == 'v', reason)
                child = child.get_variant()
                sample_require(child.get_type_string() == inner, reason)
            return child.unpack()
        except PromptSampleFailure:
            raise
        except Exception:
            sample_require(time.monotonic() < self.deadline, 'deadline')
            raise PromptSampleFailure(reason) from None

    def owner(self, name, reason):
        result = self.call(BUS, BUS_OBJECT, BUS, 'GetNameOwner', ('(s)', (name,)), '(s)', reason)
        sample_require(type(result) is str and UNIQUE_NAME.fullmatch(result) is not None, reason)
        return result

    def identity(self, owner, method, reason):
        sample_require(type(owner) is str and UNIQUE_NAME.fullmatch(owner) is not None, reason)
        value = self.call(BUS, BUS_OBJECT, BUS, method, ('(s)', (owner,)), '(u)', reason)
        sample_require(type(value) is int and 0 <= value <= 2**32 - 1, reason)
        return value

    def accessible(self, reference, method, answer, parameters=None, interface=ACCESSIBLE, *, inner=None, reason='tree'):
        destination, path = reference
        sample_require(UNIQUE_NAME.fullmatch(destination) is not None and OBJECT_PATH.fullmatch(path) is not None
                       and len(path) <= 180, reason)
        return self.call(destination, path, interface, method, parameters, answer, reason, inner=inner)

    def children(self, reference, maximum, *, reason='children', app=None, duplicate='node-repeat'):
        value = self.accessible(reference, 'GetChildren', '(a(so))', reason=reason)
        sample_require(type(value) is list, reason)
        sample_require(len(value) <= maximum, 'owner-excessive' if reason == 'owner' else 'tree-limit')
        result = []
        for item in value:
            sample_require(type(item) is tuple and len(item) == 2 and all(type(field) is str for field in item)
                           and UNIQUE_NAME.fullmatch(item[0]) is not None and OBJECT_PATH.fullmatch(item[1]) is not None
                           and len(item[1]) <= 180, reason)
            result.append(item)
        if len(set(result)) != len(result):
            if reason == 'owner':
                raise PromptSampleFailure('owner-duplicate')
            seen = set()
            for item in result:
                if item in seen:
                    if app is not None:
                        require_native_child(item, app)
                    raise PromptSampleFailure(duplicate)
                seen.add(item)
        return tuple(result)


def private_accessibility_address(session, address):
    owner = session.owner(ACCESS_SERVICE, 'bus')
    sample_require(session.identity(owner, 'GetConnectionUnixUser', 'bus') == VIEWER, 'bus')
    observed = session.call(owner, ACCESS_OBJECT, ACCESS_SERVICE, 'GetAddress', None, '(s)', 'bus')
    sample_require(type(observed) is str and observed == address, 'bus')
    return owner


def require_native_child(reference, app):
    sample_require(reference[0] == app[0], 'node-owner')
    sample_require(reference != app, 'app-return')


def scan_native_prompt(bus, atspi, app, package):
    states, roles = atspi.StateType, atspi.Role
    dialogs, child_lists = [], []
    active, completed = set(), {}
    opaque_roles = (roles.DOCUMENT_WEB, roles.EMBEDDED)
    window_roles = (roles.FRAME, roles.WINDOW)
    dialog_roles = (roles.DIALOG, roles.ALERT)
    control_roles = tuple(getattr(roles, name, None) for name in (
        'PUSH_BUTTON', 'TOGGLE_BUTTON', 'CHECK_BOX', 'RADIO_BUTTON', 'COMBO_BOX',
        'MENU_ITEM', 'CHECK_MENU_ITEM', 'RADIO_MENU_ITEM', 'SLIDER', 'SPIN_BUTTON',
        'ENTRY', 'PASSWORD_TEXT', 'LINK',
    ))
    shown_window = False
    toolbars, verified = {}, {}

    def native_state(reference):
        flags = bus.accessible(reference, 'GetState', '(au)', reason='node-state')
        sample_require(type(flags) is list and len(flags) == 2 and
                       all(type(flag) is int and 0 <= flag < 2**32 for flag in flags), 'node-state')
        return tuple(flags)

    def has(flags, state):
        return bool(flags[int(state) // 32] & (1 << (int(state) % 32)))

    def native_role(reference):
        role = bus.accessible(reference, 'GetRole', '(u)', reason='node-role')
        sample_require(type(role) is int, 'node-role')
        sample_require(role != roles.INVALID, 'node-invalid')
        sample_require(role != roles.UNKNOWN, 'node-unknown')
        try:
            return roles(role)
        except (ValueError, OverflowError, TypeError):
            raise PromptSampleFailure('node-role') from None

    def own_facts(reference):
        role, flags = native_role(reference), native_state(reference)
        sample_require(not has(flags, states.DEFUNCT), 'node-defunct')
        return role, flags

    def showing(flags):
        return has(flags, states.VISIBLE) and has(flags, states.SHOWING)

    def toolbar_document(reference):
        for name, expected in (('URI', EXTENSION + PACKAGES[package][1]), ('Title', 'Kareero Companion')):
            observed = bus.accessible(reference, 'GetAttributeValue', '(s)', ('(s)', (name,)),
                                      DOCUMENT, reason='dialog-data')
            sample_require(type(observed) is str and observed == expected, 'dialog-other')

    def canonical_parent(reference):
        value = bus.accessible(reference, 'Get', '(v)', ('(ss)', (ACCESSIBLE, 'Parent')),
                               PROPERTIES, inner='(so)', reason='dialog-data')
        sample_require(type(value) is tuple and len(value) == 2 and all(type(item) is str for item in value)
                       and UNIQUE_NAME.fullmatch(value[0]) is not None and OBJECT_PATH.fullmatch(value[1]) is not None
                       and len(value[1]) <= 180, 'dialog-data')
        sample_require(value[0] == app[0] and value != reference, 'node-owner')
        return value

    def read_question(dialog):
        evidence = {'buttons': [], 'text': []}
        for reference, role, flags, shown in dialog['members']:
            if not shown:
                continue
            name = bus.accessible(reference, 'Get', '(v)', ('(ss)', (ACCESSIBLE, 'Name')), PROPERTIES,
                                  inner='s', reason='dialog-data')
            sample_require(type(name) is str and len(name) <= 1024, 'dialog-data')
            if role == roles.PUSH_BUTTON:
                sample_require(has(flags, states.ENABLED) and has(flags, states.SENSITIVE), 'dialog-data')
                evidence['buttons'].append(name)
            else:
                sample_require(role not in control_roles, 'dialog-other')
                evidence['text'].append(name)
                interfaces = bus.accessible(reference, 'GetInterfaces', '(as)', reason='dialog-data')
                sample_require(type(interfaces) is list and len(interfaces) <= 32 and
                               all(type(item) is str and 0 < len(item) <= 160 for item in interfaces)
                               and len(set(interfaces)) == len(interfaces), 'dialog-data')
                if TEXT in interfaces:
                    length = bus.accessible(reference, 'Get', '(v)', ('(ss)', (TEXT, 'CharacterCount')),
                                            PROPERTIES, inner='i', reason='dialog-data')
                    sample_require(type(length) is int and 0 <= length <= 1024, 'dialog-data')
                    if length:
                        text = bus.accessible(reference, 'GetText', '(s)', ('(ii)', (0, length)), TEXT,
                                              reason='dialog-data')
                        sample_require(type(text) is str and len(text) == length, 'dialog-data')
                        evidence['text'].append(text)
        return dialog_has_offer(evidence)

    def verify_toolbar(dialog, *, reread_children):
        reference = dialog['reference']
        sample_require(canonical_parent(reference) == dialog['canonical'], 'node-changed')
        for ancestor in dict.fromkeys(ancestor for path in dialog['paths'] for ancestor in path):
            sample_require(own_facts(ancestor) == verified[ancestor], 'node-changed')
        for member, role, flags, _shown in dialog['members']:
            sample_require(own_facts(member) == (role, flags), 'node-changed')
        for document, role, flags, _shown in dialog['opaque']:
            sample_require(own_facts(document) == (role, flags), 'node-changed')
            toolbar_document(document)
        if reread_children:
            for member, expected in dialog['children']:
                current = bus.children(member, 100, app=app, duplicate='reread-repeat')
                sample_require(current == expected, 'node-changed')

    def visit(reference, path, depth, ancestors_shown=True, dialog=None):
        nonlocal shown_window
        sample_require(len(active) + len(completed) < 480 and depth <= 24, 'tree-limit')
        require_native_child(reference, app)
        parent = path[-1]
        sample_require(reference not in active, 'ancestor-cycle')
        if reference in completed:
            toolbar = toolbars.get(reference)
            if toolbar is None:
                raise PromptSampleFailure(completed[reference])
            parents = toolbar['parents']
            sample_require(dialog is None and ancestors_shown and len(parents) == 1
                           and parent != parents[0] and toolbar['canonical'] in (parents[0], parent),
                           'shared-dialog')
            toolbar['paths'].append(path)
            verify_toolbar(toolbar, reread_children=True)
            parents.append(parent)
            return

        role, flags = own_facts(reference)
        verified[reference] = (role, flags)
        shown = ancestors_shown and showing(flags)
        if role in opaque_roles:
            if dialog is not None:
                dialog['opaque'].append((reference, role, flags, shown))
            completed[reference] = 'shared-opaque'
            return
        active.add(reference)
        if shown and role in window_roles:
            shown_window = True
        own_dialog = role in dialog_roles
        if own_dialog:
            sample_require(dialog is None, 'dialog-nested')
            sample_require(all(verified[owner][0] not in window_roles or showing(verified[owner][1])
                               for owner in path), 'window-hidden')
            sample_require(shown, 'dialog-other')
            dialog = {'reference': reference, 'parents': [parent], 'paths': [path],
                      'members': [], 'opaque': [], 'children': []}
            dialogs.append(dialog)
        if dialog is not None:
            dialog['members'].append((reference, role, flags, shown))

        children = bus.children(reference, 100, app=app, duplicate='child-duplicate')
        child_lists.append((reference, children, 100))
        if dialog is not None:
            dialog['children'].append((reference, children))
        for child in children:
            visit(child, (*path, reference), depth + 1, shown, dialog)
        active.remove(reference)
        if role in window_roles:
            completed[reference] = 'shared-window'
        elif own_dialog:
            completed[reference] = 'shared-dialog'
            if dialog['opaque']:
                sample_require(len(dialog['opaque']) == 1, 'dialog-count')
                document, kind, _flags, visible = dialog['opaque'][0]
                sample_require(role == roles.DIALOG and kind == roles.DOCUMENT_WEB and visible
                               and all(kind not in control_roles for _, kind, _, _ in dialog['members']),
                               'dialog-other')
                toolbar_document(document)
                dialog['canonical'] = canonical_parent(reference)
                toolbars[reference] = dialog
        elif role in control_roles:
            completed[reference] = 'shared-control'
        else:
            completed[reference] = 'shared-other'

    app_facts = own_facts(app)
    sample_require(app_facts[0] == roles.APPLICATION, 'node-role')
    verified[app] = app_facts
    children = bus.children(app, 16, app=app, duplicate='root-duplicate')
    sample_require(bool(children), 'empty-window')
    child_lists.append((app, children, 16))
    for child in children:
        visit(child, (app,), 0)
    sample_require(shown_window, 'window-hidden')
    sample_require(len(toolbars) <= 1, 'dialog-count')
    questions = [dialog for dialog in dialogs if dialog['reference'] not in toolbars]
    sample_require(len(questions) <= 1, 'dialog-count')
    if questions:
        sample_require(read_question(questions[0]), 'dialog-other')
    for toolbar in toolbars.values():
        sample_require(toolbar['canonical'] in toolbar['parents'], 'shared-dialog')
        verify_toolbar(toolbar, reread_children=False)
    for reference, expected, maximum in child_lists:
        current = bus.children(reference, maximum, app=app, duplicate='reread-repeat')
        sample_require(current == expected, 'node-changed')
    verdict = 'present' if questions else 'absent'
    return verdict if toolbars else 'closed-' + verdict


def native_prompt(pid, session_id, access_id, deadline, package):
    """One read of the stock accessibility service on the admitted private sockets."""
    if not 0 < deadline - time.monotonic() <= 3:
        return 'deadline'
    if type(package) is not str or package not in PACKAGES:
        return 'unavailable'
    observed_session = os.environ.get('DBUS_SESSION_BUS_ADDRESS', '')
    guid = os.environ.get('KAREERO_PRIVATE_ACCESSIBILITY_GUID')
    if (os.getuid() != VIEWER or os.geteuid() != VIEWER or os.environ.get('DISPLAY') != ':87'
            or not SESSION_ADDRESS.fullmatch(observed_session) or guid is None
            or not re.fullmatch(r'(?:[a-f0-9]{32})?', guid)):
        return 'bus'
    address = 'unix:path=' + str(ACCESS_SOCKET) + (',guid=' + guid if guid else '')
    reason = 'bus'
    try:
        def sockets():
            sample_require(private_socket(SESSION_SOCKET) == session_id and private_socket(ACCESS_SOCKET) == access_id,
                           'bus')

        sockets()
        modules, failure = native_atspi()
        if failure is not None:
            return failure
        atspi, gio, glib = modules
        sample_require(time.monotonic() < deadline, 'deadline')
        session = PromptBus(gio, glib, observed_session, deadline)
        service = private_accessibility_address(session, address)
        access = PromptBus(gio, glib, address, deadline)
        reason = 'registry'
        registry = access.owner(REGISTRY, reason)
        sample_require(access.identity(registry, 'GetConnectionUnixUser', reason) == VIEWER, reason)
        root = (registry, ROOT_OBJECT)
        reason = 'tree'
        original = access.children(root, 32, reason='owner')
        sample_require(bool(original), 'owner-empty')
        matches = [item for item in original
                   if access.identity(item[0], 'GetConnectionUnixProcessID', 'owner') == pid]
        sample_require(bool(matches), 'owner-unmatched')
        sample_require(len(matches) == 1, 'owner-duplicate')
        app, = matches
        sample_require(access.identity(app[0], 'GetConnectionUnixUser', 'owner') == VIEWER, 'owner')
        verdict = scan_native_prompt(access, atspi, app, package)
        sample_require(access.children(root, 32, reason='owner') == original, 'owner-changing')
        sample_require(access.identity(app[0], 'GetConnectionUnixProcessID', 'owner') == pid and
                       access.identity(app[0], 'GetConnectionUnixUser', 'owner') == VIEWER, 'owner')
        sample_require(access.owner(REGISTRY, 'registry') == registry and
                       access.identity(registry, 'GetConnectionUnixUser', 'registry') == VIEWER, 'registry')
        sample_require(private_accessibility_address(session, address) == service, 'bus')
        sockets()
        sample_require(time.monotonic() < deadline, 'deadline')
        return verdict
    except PromptSampleFailure as error:
        return str(error)
    except Exception:
        return reason


def visit(package, revision, capture, stage, *, accessibility=None):
    """Drive one exact subject. Return True for a complete in-scope visit, False for a partial."""
    with boundary('admission'):
        require(type(package) is str and package in PACKAGES and type(revision) is str and revision in REVISION
                and callable(capture) and callable(stage))
        environment = isolated_env()
        require(markers(include_entry=True) == set())
        require(PROFILE.resolve(strict=True) == PROFILE and PROFILE.is_dir()
                and PROFILE.stat().st_uid == os.geteuid()
                and {entry.name for entry in PROFILE.iterdir()} == {'NativeMessagingHosts'})
    launch_resources()
    namespace_probe()
    namespace_probe(combined=True)
    targets = Targets(package)
    deadline = time.monotonic() + 85
    with boundary('startup'):
        pid, client = launch(environment, targets, deadline)
    try:
        with boundary('protocol'):
            toolbar = Toolbar(client, targets, package, revision, environment, pid)
            toolbar.accessibility = accessibility
            complete = journey(toolbar, capture, stage)
            if not complete:
                toolbar.guard_no_grant()
                require('refused' not in markers())
    finally:
        with boundary('browser-retirement'):
            retire(pid, client)
    require('refused' not in markers())
    return complete


def failed_first_reply(client, failure):
    diagnostic = (read_diagnostic(client.diagnostics)
                  if type(getattr(client, 'diagnostics', None)) is int else 'unconfirmed')
    if diagnostic not in EARLY_OUTPUT:
        stage = 'chrome-stderr-' + diagnostic
        require(stage in FAILURE_STAGES)
        raise BrowserFailure(stage) from None
    if isinstance(failure, ProcessExit):
        stage = 'process-exit' + ('-' + failure.kind if failure.kind else '')
    elif isinstance(failure, ReplyFailure):
        stage = 'first-response-' + failure.kind
    elif isinstance(failure, BrowserFailure) and str(failure) == 'process-exit':
        stage = 'process-exit'
    else:
        stage = 'first-response'
    require(stage in EARLY_EXITS)
    raise BrowserFailure(stage + '-' + EARLY_OUTPUT[diagnostic]) from None


def first_browser_reply(client, pid):
    with boundary('first-response'):
        try:
            try:
                process_alive(pid)
            except BrowserFailure as failure:
                failed_first_reply(client, failure)
            try:
                version = client.request('Browser.getVersion', timeout=8)
            except Exception as failure:
                try:
                    process_alive(pid)
                except BrowserFailure as exit_failure:
                    failed_first_reply(client, exit_failure)
                failed_first_reply(client, failure)
            process_alive(pid)
            return version
        finally:
            if type(getattr(client, 'diagnostics', None)) is int:
                # The child retains fd 2; no diagnostic read occurs after a verified reply.
                try:
                    client.close_diagnostics()
                except OSError:
                    pass


def journey(toolbar, capture, stage):
    client, targets = toolbar.client, toolbar.targets
    version = first_browser_reply(client, toolbar.pid)
    with boundary('browser-version'):
        require(version.get('product') == 'Chrome/159.0.8154.112')
    targets.startup_active = True
    with boundary('target-discovery'):
        try:
            client.request('Target.setDiscoverTargets', {'discover': True})
        except BrowserFailure:
            if targets.invalid:
                raise BrowserFailure(targets.startup_failure or 'startup-target-identity') from None
            raise
    confirm_startup(client, targets)
    with boundary('exact-worker'):
        toolbar.guard_no_grant()
    stage('browser-ready')

    with boundary('action-target'):
        toolbar.open()
        with boundary('first-action-status'):
            require(toolbar.wait_status({''}) is not None)
        if toolbar.revision == 'changed':
            with boundary('first-action-enabled'):
                require(wait_for(lambda: toolbar.snapshot()['controls']['approved-read']['enabled'],
                                 client.deadline, 5))
    toolbar.first_diagnostic = False
    toolbar.focus('approved-read', '', site=False, allow='hidden', stage='initial')
    toolbar.observe(capture, 'initial', '', site=False, allow='hidden', active='approved-read')
    stage('initial')

    window = toolbar.initial_window()
    require(window in WINDOW_STATES)
    with boundary('first-open-key'):
        toolbar.key('Enter')
    offered_status = ORIGINAL_OFFERED if toolbar.revision == 'original' else OFFERED
    toolbar.offer_status = 'unread'
    with boundary('first-offer-arrival'):
        if toolbar.wait_status({offered_status}) is None:
            status = toolbar.offer_status if toolbar.offer_status in OFFER_STATUS else 'unread'
            receipt, entry = offer_receipt_category()
            suffix = '' if receipt in ('offered', 'offered-closed') else f'-{window}-{entry}'
            raise BrowserFailure(f'offer-timeout-{status}-{receipt}{suffix}')
    with boundary('first-offer-receipt'):
        require(wait_for(lambda: markers(pending=True) == {'offered'}, client.deadline, 3))
    offered_at, offered_clock = time.monotonic(), time.time()

    def partial(reason):
        if (time.monotonic() - offered_at >= 55 and time.time() - offered_clock >= 55
                and markers() == {'offered'}):
            stage('offer-expired')
        else:
            stage(reason)
        return False

    separate_site = toolbar.revision == 'changed'
    with boundary('first-offer-no-grant'):
        toolbar.guard_no_grant()
    toolbar.focus('allow-origin', offered_status, site=separate_site, allow='enabled', stage='offer')
    toolbar.observe(capture, 'offered', offered_status, site=separate_site, allow='enabled', active='allow-origin')
    stage('offered')
    if toolbar.revision == 'original':
        return True

    refusal = confirm_permission_prompt(toolbar)
    if refusal is not None:
        return partial(refusal)
    stage('prompt-witnessed')
    with boundary('negative-prompt'):
        dismissed_during_prompt = 'popup' not in toolbar.live_targets()
        if not dismissed_during_prompt:
            popup_view(toolbar.snapshot(), toolbar.package, toolbar.revision,
                       'Waiting for your site access decision…', site=True, allow='disabled')
        else:
            stage('popup-dismissed')
    try:
        escape_owned(toolbar, 'present')
    except (BrowserFailure, OSError, subprocess.SubprocessError):
        return partial('refusal-unverified')
    if wait_for_prompt(toolbar, 'absent', 6) != 'absent':
        return partial('refusal-unverified')

    current = markers()
    require(current <= {'offered', 'denied', 'closed'} and 'offered' in current)
    if 'popup' in toolbar.live_targets():
        settled = toolbar.wait_status({UNCONFIRMED}, 4)
        if settled and markers() == {'offered', 'denied'}:
            active = settled[1].get('active')
            if active not in ('allow-origin', 'stop') or not settled[1].get('focused'):
                return partial('refusal-unverified')
            toolbar.observe(capture, 'dismissed', UNCONFIRMED, site=True, allow='disabled', active=active)
            stage('dismissed')
        else:
            return partial('refusal-unverified')
        view = toolbar.snapshot()
        require(view['focused'])
        # Close only this popup to check what a new action visit restores.
        escape_owned(toolbar, 'absent')
        if not wait_for(lambda: 'popup' not in toolbar.live_targets(), client.deadline, 5):
            return partial('recovery-unverified')
    elif not dismissed_during_prompt:
        stage('popup-dismissed')

    toolbar.open()
    recovered = toolbar.wait_status({PENDING, UNCONFIRMED}, 4)
    if recovered is None:
        return partial('recovery-unverified')
    status, _ = recovered
    recovery = recovery_status(status, markers())
    toolbar.guard_no_grant()
    toolbar.focus('stop', status, site=False, allow='hidden', stage='return')
    toolbar.observe(capture, 'reopened', status, site=False, allow='hidden', active='stop')
    stage('reopened')
    if recovery != 'access-unconfirmed' or prompt_state(toolbar) != 'absent':
        return partial('refusal-unverified')
    toolbar.focus('stop', status, site=False, allow='hidden', stage='return')
    toolbar.key('Enter')
    require(toolbar.wait_status({ENDED}, 4) is not None)
    require(wait_for(lambda: markers(pending=True) == {'offered', 'denied', 'closed'}, client.deadline, 4))
    toolbar.focus('approved-read', ENDED, site=False, allow='hidden', stage='end')
    toolbar.observe(capture, 'ended', ENDED, site=False, allow='hidden', active='approved-read')
    stage('ended')
    toolbar.guard_no_grant()
    require(markers() == {'offered', 'denied', 'closed'})
    stage('no-grant')
    return True


def write_prompt_reply(arguments):
    require(len(arguments) == 9 and arguments[0] == '--observe-native-prompt' and arguments[1] in PACKAGES
            and re.fullmatch(r'[1-9][0-9]{0,9}', arguments[2])
            and all(re.fullmatch(r'(?:0|[1-9][0-9]{0,19})', item) for item in arguments[3:8])
            and re.fullmatch(r'[1-9][0-9]{0,4}', arguments[8]))
    package = arguments[1]
    pid, session_dev, session_ino, access_dev, access_ino, deadline_ns, fd = map(int, arguments[2:])
    session_id, access_id = (session_dev, session_ino), (access_dev, access_ino)
    require(socket_witness(session_id) and socket_witness(access_id) and session_id != access_id)
    require(fd >= 3 and stat.S_ISFIFO(os.fstat(fd).st_mode)
            and fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_WRONLY)
    os.set_inheritable(fd, False)
    try:
        verdict = native_prompt(pid, session_id, access_id, deadline_ns / 1_000_000_000, package)
        require(verdict in (*PROMPT_RESULTS, *CLOSED_PROMPT_RESULTS))
        reply = (verdict + '\n').encode('ascii')
        require(os.write(fd, reply) == len(reply))
    finally:
        os.close(fd)


if __name__ == '__main__':
    try:
        write_prompt_reply(sys.argv[1:])
    except Exception:
        sys.exit(1)
