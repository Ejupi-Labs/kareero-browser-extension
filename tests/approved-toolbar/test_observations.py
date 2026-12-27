"""Deterministic popup-observation controls; no browser is launched."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import observations as subject

URL = 'chrome-extension://ecmebohahpppjkdmbelpjhgjajogncjk/'
SITE = 'https://careers.example.invalid'


def changed(label, epoch=10):
    messages = {'initial': '', 'offered': 'Kareero needs permission to read this site.',
                'dismissed': 'Site access was not confirmed. End this session, then return to Kareero to request the page again.',
                'reopened': 'Site access was not confirmed. End this session, then return to Kareero to request the page again.',
                'ended': 'Browser session ended.'}
    active = label in ('offered', 'dismissed')
    nodes = [['h1', '', 'Kareero Companion', True],
             ['p', '', 'Open the page you approved in Kareero.', True],
             ['button', 'approved-read', 'Open approved page', True],
             ['p', 'status', messages[label], True],
             ['p', 'requested-site', SITE if active else '', active],
             ['button', 'allow-origin', 'Allow access to this site', active],
             ['button', 'stop', 'End session', True]]
    enabled_open = label in ('initial', 'ended')
    controls = [['approved-read', 0 if enabled_open else -1, False, 'false' if enabled_open else 'true']]
    if active:
        controls.append(['allow-origin', 0 if label == 'offered' else -1, False,
                         'false' if label == 'offered' else 'true'])
    controls.append(['stop', 0, False, 'false'])
    focus = {'initial': 'approved-read', 'offered': 'allow-origin', 'dismissed': 'stop',
             'reopened': 'stop', 'ended': 'approved-read'}[label]
    return {'document': URL + 'approved-reader.html', 'epoch': epoch, 'ready': True, 'clean': True,
            'icon': [[URL + 'icons/kareero-32.png', 32, 32]], 'status': messages[label],
            'live': ['status', 'polite'], 'nodes': nodes, 'controls': controls, 'focus': focus, 'ring': True,
            'boxes': [[5, 5 + i * 22, 160, 20] for i, node in enumerate(nodes) if node[3]],
            'size': [352, 389], 'content': [352, 200], 'offset': [0, 0]}


def original(label):
    offered = label == 'offered'
    message = 'Kareero requests read access to ' + SITE + '.' if offered else ''
    nodes = [['h1', '', 'Kareero Companion', True],
             ['button', 'approved-read', 'Open approved page', True],
             ['button', 'allow-origin', 'Allow access to this site', offered],
             ['button', 'stop', 'End session', True], ['p', 'status', message, True]]
    controls = [['approved-read', 0, False, None]]
    if offered:
        controls.append(['allow-origin', 0, False, None])
    controls.append(['stop', 0, False, None])
    return {'document': URL + 'approved-reader.html', 'epoch': 1, 'ready': True, 'clean': True,
            'icon': [], 'status': message, 'live': ['status', 'polite'], 'nodes': nodes, 'controls': controls,
            'focus': 'allow-origin' if offered else 'approved-read', 'ring': True,
            'boxes': [[5, 5 + i * 22, 160, 20] for i, node in enumerate(nodes) if node[3]],
            'size': [352, 389], 'content': [352, 160], 'offset': [0, 0]}


class ObservationTests(unittest.TestCase):
    def test_exact_original_and_changed_states(self):
        for label in ('initial', 'offered'):
            self.assertEqual(subject.verify(original(label), 'reader', 'original', label)['width'], 352)
        for label in ('initial', 'offered', 'dismissed', 'reopened', 'ended'):
            self.assertEqual(subject.verify(changed(label), 'reader', 'changed', label)['height'], 389)

    def test_full_package_includes_both_attachment_controls(self):
        value = changed('offered')
        value['document'] = URL + 'browser-session.html'
        value['nodes'].extend([['h2', 'attach-title', 'Use the current tab', True],
                               ['button', 'attachment', 'Attach this tab', True],
                               ['button', 'attachment-with-receipt', 'Attach and verify a Lever receipt', True]])
        value['controls'].extend([['attachment', -1, False, 'true'],
                                  ['attachment-with-receipt', -1, False, 'true']])
        value['boxes'].extend([[5, 210, 160, 20], [5, 232, 160, 20], [5, 254, 160, 20]])
        subject.verify(value, 'full', 'changed', 'offered')

    def test_unexpected_content_origin_focus_and_package_rejected(self):
        checks = [lambda x: x.update(clean=False), lambda x: x.update(ready=False),
                  lambda x: x.update(document=URL + 'browser-session.html'),
                  lambda x: x.update(focus='stop'),
                  lambda x: x['nodes'].append(['p', '', 'Unexpected private text', True]),
                  lambda x: x['nodes'][4].__setitem__(2, 'https://other.example.invalid'),
                  lambda x: x['nodes'][5].__setitem__(3, False)]
        for mutate in checks:
            observation = changed('offered')
            mutate(observation)
            with self.subTest(mutation=mutate), self.assertRaises((ValueError, KeyError)):
                subject.verify(observation, 'reader', 'changed', 'offered')
        with self.assertRaises(ValueError):
            subject.verify(changed('offered'), 'full', 'changed', 'offered')

    def test_capture_requires_stable_document_and_never_writes_refusal(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(subject.time, 'sleep'), \
             patch.object(subject.pixels, 'sanitize', return_value=b'safe'):
            capture = subject.Capture('reader', 'changed', folder)
            first = changed('initial')
            capture('initial', lambda _: copy.deepcopy(first), lambda: b'synthetic')
            self.assertEqual((Path(folder) / 'initial.png').read_bytes(), b'safe')
            second = changed('offered')
            drift = copy.deepcopy(second)
            drift['boxes'][0][0] += 1
            values = iter([second, second, drift])
            with self.assertRaises(ValueError):
                capture('offered', lambda _: next(values), lambda: b'synthetic')
            self.assertFalse((Path(folder) / 'offered.png').exists())
            self.assertEqual(list(capture.frames), ['initial'])

    def test_popup_reopen_requires_new_epoch_and_dismissed_keeps_old(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(subject.time, 'sleep'), \
             patch.object(subject.pixels, 'sanitize', return_value=b'safe'):
            capture = subject.Capture('reader', 'changed', folder)
            for label in ('initial', 'offered', 'dismissed'):
                value = changed(label)
                capture(label, lambda _, v=value: copy.deepcopy(v), lambda: b'synthetic')
            same = changed('reopened')
            with self.assertRaises(ValueError):
                capture('reopened', lambda _: copy.deepcopy(same), lambda: b'synthetic')
            self.assertFalse((Path(folder) / 'reopened.png').exists())
            fresh = changed('reopened', epoch=11)
            capture('reopened', lambda _: copy.deepcopy(fresh), lambda: b'synthetic')
            self.assertEqual(capture.epoch, 11)


if __name__ == '__main__':
    unittest.main()
