"""Restrict each retained observation to the exact visible full Companion popup."""
from hashlib import sha256
import math

import observations
import pixels

START = 'attachment-with-receipt'
ALLOW = 'allow-receipt'
CANCEL = 'cancel-receipt'
ATTACH = 'attachment'
ORIGIN = 'https://jobs.lever.co'
FOCUS = {'initial': START, 'decision': ALLOW, 'cancel': CANCEL, 'returned': ATTACH}
OFFER = 'Choose whether to allow receipt verification.'
DECLINED = 'Receipt verification is off. This tab is unattached. Choose Attach this tab to continue without verification.'
SCOPE = ('Chrome gives the extension access to network requests. Kareero uses it to check a Lever receipt '
         'for this session only. Allowing access does not submit your application.')
LABELS = {'approved-read': 'Open approved page', 'stop': 'End session', ATTACH: 'Attach this tab',
          START: 'Attach and verify a Lever receipt', ALLOW: 'Allow receipt verification', CANCEL: 'Cancel attachment'}
require = observations.require


def names(revision):
    require(revision in ('original', 'changed'))
    return tuple(FOCUS) if revision == 'changed' else ('initial',)


def expected(revision, label):
    require(label in names(revision))
    offered = label in ('decision', 'cancel')
    status = OFFER if offered else DECLINED if label == 'returned' else ''
    nodes = [['h1', '', 'Kareero Companion', True], ['p', '', 'Open the page you approved in Kareero.', True],
             ['button', 'approved-read', LABELS['approved-read'], True], ['p', 'status', status, True],
             ['p', 'requested-site', '', False], ['button', 'allow-origin', 'Allow access to this site', False],
             ['button', 'stop', LABELS['stop'], True], ['h2', 'attach-title', 'Use the current tab', True],
             ['button', ATTACH, LABELS[ATTACH], True], ['button', START, LABELS[START], True]]
    if revision == 'changed':
        nodes += [['p', '', ORIGIN if offered else '', offered], ['p', 'receipt-scope', SCOPE, offered],
                  ['button', ALLOW, LABELS[ALLOW], offered], ['button', CANCEL, LABELS[CANCEL], offered]]
    controls = []
    for tag, name, _, visible in nodes:
        if tag == 'button' and visible:
            enabled = not offered or name in ('stop', ALLOW, CANCEL)
            controls.append([name, 0 if enabled else -1, False, 'false' if enabled else 'true'])
    return nodes, controls, status


# The only additional elements are the receipt explanation and its literal origin.
# Lines come from real text ranges. Keep all probes in the actual visible viewport.
READ = observations.READ.replace(
    '!leaves.includes(text.currentNode.parentElement)',
    '!leaves.includes(text.currentNode.parentElement) && text.currentNode.parentElement !== origin'
).replace('  let extra = false;', """  const origin = d.querySelector('#receipt-origin');
  let extra = false;""").replace(
    'body,main,header,img,h1,p,button,section,h2', 'body,main,header,img,h1,p,button,section,h2,div,strong'
).replace('!el.hidden &&', "!el.closest('[hidden]') &&").replace(
    '  const status =', r"""  const metrics = el => {
    const box = el.getBoundingClientRect();
    const inside = (b, m=0) => b.width > 0 && b.height > 0 && b.left >= m && b.top >= m &&
      b.right <= root.clientWidth-m && b.bottom <= root.clientHeight-m;
    const points = (b, margin) => {
      const dx = Math.min(margin, b.width/3), dy = Math.min(margin, b.height/3);
      return [b.left+dx,b.left+b.width/2,b.right-dx].every(x =>
        [b.top+dy,b.top+b.height/2,b.bottom-dy].every(y => el.contains(d.elementFromPoint(x,y))));
    };
    const range = d.createRange();
    range.selectNodeContents(el);
    const lines = [...range.getClientRects()].filter(b => b.width > 0 && b.height > 0);
    const padding = el === a ? 6 : 0;
    return [inside(box, padding), points(box, 5), lines.length,
      lines.map(b => inside(b) && points(b, 1))];
  };
  const details = d.querySelector('#receipt-details');
  const status =""").replace('    document: location.href,', r"""    proof: {
      selected: !getSelection().isCollapsed || !(a === d.body || a.matches("button")),
      popup: chrome.extension.getViews({type:'popup'}).length === 1 &&
        chrome.extension.getViews({type:'popup'})[0] === window,
      atomic: status.getAttribute('aria-atomic'),
      details: details ? [details.hidden,origin?.textContent, origin?.dir,
        d.querySelector('#allow-receipt')?.getAttribute('aria-describedby'),
        d.querySelectorAll('#receipt-origin').length,d.querySelectorAll('#receipt-scope').length,
        details.contains(origin),details.contains(d.querySelector('#receipt-scope'))] : null,
      measured: leaves.filter(el => visible(el) && el.textContent).map(el => [el.id,...metrics(el)]),
      ring: a.matches(':focus-visible') && parseFloat(getComputedStyle(a).outlineWidth) === 3 &&
        parseFloat(getComputedStyle(a).outlineOffset) === 2,
      scale: visualViewport.scale,
      horizontal: root.scrollWidth > root.clientWidth,
      vertical: root.scrollHeight > root.clientHeight
    },
    document: location.href,""")


def validate(obs, revision, label, focus):
    nodes, controls, status = expected(revision, label)
    require(type(obs) is dict and obs['ready'] is True and obs['clean'] is True and
            obs['document'] == observations.EXTENSION + 'browser-session.html' and
            obs['icon'] == [[observations.EXTENSION + 'icons/kareero-32.png', 32, 32]] and
            obs['nodes'] == nodes and obs['controls'] == controls and obs['focus'] == focus and
            obs['live'] == ['status', 'polite'] and obs['status'] == status)
    require(type(obs['epoch']) in (int, float) and math.isfinite(obs['epoch']) and obs['epoch'] > 0)
    width, height = obs['size']
    require(type(width) is int and type(height) is int and 180 <= width <= 800 and 80 <= height <= 600)
    proof = obs['proof']
    offered = label in ('decision', 'cancel')
    require(proof['popup'] is True and proof['selected'] is False and proof['atomic'] == 'true' and
            proof['scale'] == 1 and proof['horizontal'] is False and type(proof['vertical']) is bool)
    details = [not offered, ORIGIN if offered else '', 'ltr', 'receipt-origin receipt-scope', 1, 1, True, True]
    require(proof['details'] == (details if revision == 'changed' else None))
    measurements = proof['measured']
    visible = [node for node in nodes if node[3] and node[2]]
    require(len(measurements) == len(visible))
    inside = []
    for row, node in zip(measurements, visible, strict=True):
        name, box, painted, lines, text = row
        require(name == node[1] and type(lines) is int and 1 <= lines <= 25 and
                type(text) is list and len(text) == lines and
                all(type(value) is bool for value in (box, painted, *text)))
        inside.append(box and painted and all(text))
        if name == focus and node[0] == 'button':
            require(inside[-1])
    if focus:
        require(any(row[0] == focus and row[1] == 0 for row in controls) and
                obs['ring'] is True and proof['ring'] is True)
    layout = [[line_count, box, painted, text] for _, box, painted, line_count, text in measurements]
    readable = context_inside(label, visible, layout)
    return {'width': width, 'height': height, 'focus': focus, 'ring': obs['ring'],
            'focusInside': True, 'horizontalOverflow': False, 'verticalOverflow': proof['vertical'],
            'contextInside': readable, 'layout': layout}


def context_inside(label, visible, layout):
    # One row in exact visible document order for every nonempty text element.
    # Preserve ordinary scrolling separately from loss of required context.
    require(type(layout) is list and len(layout) == len(visible))
    essential = {
        'initial': {'heading', 'prompt', 'approved-read', 'stop', 'attach-title', ATTACH, START},
        'decision': {'status', 'origin', 'receipt-scope', ALLOW},
        'cancel': {'status', 'origin', 'receipt-scope', ALLOW, CANCEL},
        'returned': {'status', ATTACH},
    }[label]
    inside = set()
    for node, row in zip(visible, layout, strict=True):
        require(type(row) is list and len(row) == 4 and type(row[0]) is int and 1 <= row[0] <= 25
                and type(row[3]) is list and len(row[3]) == row[0]
                and all(type(value) is bool for value in (*row[1:3], *row[3])))
        name = node[1] or ('heading' if node[0] == 'h1' else 'origin' if node[2] == ORIGIN else 'prompt')
        if row[1] and row[2] and all(row[3]):
            inside.add(name)
    return essential <= inside


def verify_layout(label, data):
    nodes, _, _ = expected('changed', label)
    visible = [node for node in nodes if node[3] and node[2]]
    require(data['contextInside'] is context_inside(label, visible, data['layout']))
    index, = (i for i, node in enumerate(visible) if node[1] == FOCUS[label])
    row = data['layout'][index]
    require(row[1] and row[2] and all(row[3]))


def retain(capture, label, observed, data):
    require(tuple(capture.frames) == names(capture.revision)[:len(capture.frames)]
            and names(capture.revision)[len(capture.frames)] == label)
    geometry = validate(observed, capture.revision, label, FOCUS[label])
    safe = pixels.sanitize(data, geometry['width'], geometry['height'])
    digest = sha256(safe).hexdigest()
    require(not any(item['sha256'] == digest for item in capture.frames.values()))
    with (capture.folder / (label + '.png')).open('xb') as target:
        target.write(safe)
    capture.frames[label] = {**geometry, 'sha256': digest}


def verify_report(report, revision):
    require(type(report) is dict and set(report) == {'revision', 'package', 'stages', 'frames', 'complete'})
    labels = names(revision)
    require(report['revision'] == revision and report['package'] == 'receipt' and type(report['complete']) is bool)
    require(report['stages'] == ['browser-ready', 'application-ready', 'toolbar-open', *labels, 'retired-no-entry'])
    frames = report['frames']
    require(type(frames) is dict and set(frames) == set(labels))
    require(len({frame['sha256'] for frame in frames.values()}) == len(frames))
    for label, frame in frames.items():
        verify_layout(label, frame)
    require(report['complete'] is all(frame['contextInside'] is True for frame in frames.values()))


def verify_frame(label, data, content):
    require(type(data) is dict and set(data) == {'width', 'height', 'focus', 'ring', 'focusInside',
            'horizontalOverflow', 'verticalOverflow', 'contextInside', 'layout', 'sha256'})
    verify_layout(label, data)
    require(data['focus'] == FOCUS[label] and data['focusInside'] is True and data['ring'] is True and
            data['horizontalOverflow'] is False and type(data['verticalOverflow']) is bool and
            type(data['contextInside']) is bool and data['sha256'] == sha256(content).hexdigest())
    require(content == pixels.sanitize(content, data['width'], data['height']))
