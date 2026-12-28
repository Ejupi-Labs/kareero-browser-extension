"""Read the actual foreground Companion controls. Only closed evidence leaves the display."""
from io import BytesIO
from contextlib import closing
from collections import Counter
import math
from pathlib import Path
import struct
from PIL import Image, ImageChops

import browser
from browser import require
import pixels

OPEN, STOP = 'approved-read', 'stop'
CONTROLS = (OPEN, STOP, 'attachment', 'attachment-with-receipt')
FOCUS = {'initial': OPEN, 'checking': OPEN, 'reopened': STOP, 'ended': OPEN}
CHECKING = 'Checking the approved page…'
BUSY = 'A browser session is in use. Choose End session to start another.'
ENDED = 'Browser session ended.'
SCALE = {'light': 1, 'dark': 1.5}
READ = r"""(() => {
  const d = document, root = d.documentElement, surface = d.querySelector('main.site-session');
  const nodes = [...d.querySelectorAll('h1, .prompt, #approved-read, #status, #stop, h2, #attachment, #attachment-with-receipt')];
  const visible = el => !!el.getClientRects().length && getComputedStyle(el).visibility === 'visible';
  const controls = [...d.querySelectorAll('button')].filter(visible);
  const hidden = ['requested-site','allow-origin','receipt-details','allow-receipt','cancel-receipt'];
  const clear = hidden.every(id => {
    const el = d.getElementById(id);
    return el.hidden && !visible(el) && [...el.querySelectorAll('*')].every(e=>!visible(e));
  }) && ['requested-site','receipt-origin','receipt-employer','receipt-posting'].every(id=>!d.getElementById(id).textContent);
  const rect = r => [r.left,r.top,r.right,r.bottom].map(n=>Math.round(n*64));
  const px = value => value.endsWith('px') ? Number(value.slice(0,-2)) : null;
  const fonts = [nodes[1], ...controls].map((el, index) => {
    const style = getComputedStyle(el);
    if (index && (style.fontWeight!=='650' || style.whiteSpace!=='normal' ||
                  style.overflowWrap!=='anywhere' || style.minHeight!=='44px')) return null;
    const basis = getComputedStyle(index ? el.parentElement : root);
    return [px(basis.fontSize), px(style.fontSize), px(style.lineHeight)];
  });
  const measured = nodes.map(el => {
    const box = el.getBoundingClientRect(), style = getComputedStyle(el);
    const range = d.createRange();
    range.selectNodeContents(el);
    const lines = [...range.getClientRects()];
    const hits = r => [.1,.5,.9].every(x=>[.15,.5,.85].every(y=>
      d.elementFromPoint(r.left+x*r.width,r.top+y*r.height)===el));
    const ink = style.backgroundColor==='rgba(0, 0, 0, 0)' ? getComputedStyle(surface).backgroundColor : style.backgroundColor;
    return [el.localName,el.id,el.textContent,rect(box),lines.map(rect),visible(el) &&
      el.children.length===0 && el.scrollWidth<=el.clientWidth && el.scrollHeight<=el.clientHeight &&
      style.opacity==='1' && style.filter==='none' && style.textOverflow!=='ellipsis',
      style.color,ink,!el.textContent || hits(box),!el.textContent || lines.every(hits)];
  });
  const a = d.activeElement, s = getComputedStyle(a);
  const active = a===d.body ? '' : controls.includes(a) ? a.id : 'other';
  const focused = d.hasFocus() && d.visibilityState==='visible' && getSelection().isCollapsed;
  const view = visualViewport, last = d.getElementById('attachment-with-receipt');
  const edge = last.getBoundingClientRect().bottom;
  const bottom = surface.getBoundingClientRect().bottom;
  const empty = last.parentElement.parentElement===surface && bottom-edge===18 &&
    last.parentElement.getBoundingClientRect().bottom===edge &&
    d.body.getBoundingClientRect().bottom===bottom && surface.getBoundingClientRect().top===0 &&
    [...d.body.querySelectorAll('*')].every(el=>el===surface ||
      [...el.getClientRects()].every(r=>r.bottom<=edge)) &&
    [root,d.body,surface,last.parentElement,last].every(el=>
      ['::before','::after'].every(p=>getComputedStyle(el,p).content==='none'));
  const viewportChecks = [view.scale===1,view.width===innerWidth,
    view.offsetLeft===0 && view.offsetTop===0 && view.pageLeft===0 && view.pageTop===0,
    root.clientWidth===innerWidth,root.clientHeight===innerHeight,
    root.scrollTop===0 && root.scrollLeft===0 && d.body.scrollTop===0 && d.body.scrollLeft===0];
  const viewport = {height:view.height,scrollHeight:root.scrollHeight,bottom,controlBottom:edge,
    padding:getComputedStyle(surface).paddingBottom,empty,clear:viewportChecks.every(Boolean)};
  const fits = [root.scrollWidth===innerWidth,root.scrollHeight===innerHeight ||
    (devicePixelRatio===1.5 && root.scrollHeight===innerHeight+1),!scrollX,!scrollY,
    surface.clientWidth===352,getComputedStyle(root).fontSize==='15px'];
  const hover = controls.some(el=>el.matches(':hover'));
  const ready = window===top && focused && fits.every(Boolean) &&
    location.href===chrome.runtime.getURL('browser-session.html') &&
    chrome.extension.getViews({type:'popup'}).length===1 && chrome.extension.getViews({type:'popup'})[0]===window &&
    d.title==='Kareero Companion' && d.querySelectorAll('main').length===1 &&
    d.querySelector('#status').getAttribute('role')==='status' &&
    d.querySelector('img').complete && d.querySelector('img').naturalWidth===32 && clear &&
    !d.querySelector('iframe,input,textarea,select,dialog,a,[contenteditable]') &&
    d.body.innerText.trim().split(/\n+/).map(x=>x.trim()).filter(Boolean).join('\n')===
      nodes.map(el=>el.textContent).filter(Boolean).join('\n');
  return {ready,focused,fits,viewport,viewportChecks,hover,active,epoch:performance.timeOrigin,scale:devicePixelRatio,dark:matchMedia('(prefers-color-scheme: dark)').matches,
    size:[innerWidth,innerHeight],measured,fonts,ring:[a.matches(':focus-visible'),s.outlineStyle==='solid',
      px(s.outlineWidth),s.outlineOffset==='2px',s.outlineColor],
    controls:controls.map(el=>[el.id,el.tabIndex,el.disabled,el.getAttribute('aria-disabled')])};
})()"""


def expected(revision, label):
    require(revision in ('original', 'changed'))
    status = {'initial': '', 'checking': CHECKING, 'reopened': BUSY, 'ended': ENDED}[label]
    rows = [('h1', '', 'Kareero Companion'), ('p', '', 'Open the page you approved in Kareero.'),
            ('button', OPEN, 'Open approved page'), ('p', 'status', status), ('button', STOP, 'End session'),
            ('h2', 'attach-title', 'Use the current tab'), ('button', CONTROLS[2], 'Attach this tab'),
            ('button', CONTROLS[3], 'Attach and verify a Lever receipt')]
    return rows, status in (CHECKING, BUSY)


def controls(busy):
    return [[key, -1, False, 'true'] if busy and key != STOP else [key, 0, False, 'false'] for key in CONTROLS]


def rgb(value):
    import re
    match = re.fullmatch(r'rgb\((\d{1,3}), (\d{1,3}), (\d{1,3})\)', value)
    require(match)
    result = tuple(map(int, match.groups()))
    require(max(result) <= 255)
    return result


def contrast(ink, paper):
    def luminance(color):
        values = [n / 255 for n in rgb(color)]
        return .05 + sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
                         for w, v in zip((.2126, .7152, .0722), values))
    a, b = luminance(ink), luminance(paper)
    return int(100 * max(a, b) / min(a, b))


def check(condition, reason):
    if not condition:
        require(reason in browser.FAILURE_STAGES)
        raise browser.BrowserFailure(reason)


def check_controls(actual, busy):
    required = controls(busy)
    check(type(actual) is list and len(actual) == len(required) and
          all(type(row) is list and len(row) == 4 for row in actual), 'popup-control-order')
    for column, reason in enumerate(browser.CONTROL_FIELDS):
        check(all(type(row[column]) is type(want[column]) and row[column] == want[column]
                  for row, want in zip(actual, required)), reason)


VIEWPORT_CHECKS = ('popup-visual-scale', 'popup-visual-width', 'popup-visual-offset',
                   'popup-client-width', 'popup-client-height', 'popup-document-scroll')


def viewport_edge(data, scale, *, diagnostic=False):
    # Compare independently reported CSS geometry before binding it to the PNG.
    view = data['viewport']
    require(type(view) is dict and set(view) == {'height','scrollHeight','bottom','controlBottom','padding','empty','clear'})
    visual, root, bottom = view['height'], view['scrollHeight'], view['bottom']
    height = data['size'][1]
    check(view['clear'] is True, 'popup-overflow')
    check(type(root) is int and (root == height or (scale == 1.5 and root == height+1)), 'popup-scroll-height')
    check(all(type(n) in (float,int) and 0 < n <= 601 for n in (visual,bottom))
          and math.floor(visual+.5) == height, 'popup-viewport-rounding')
    control = view['controlBottom']
    check(type(control) in (float,int) and 0 < control < visual
          and view['empty'] is True and view['padding'] == '18px'
          and bottom - control == 18
          and math.floor(control*64+.5) == data['boxes'][-1][0][3]
          and math.floor(bottom*64+.5) == data['boxes'][-1][0][3]+18*64, 'popup-padding')
    overflow = 'popup-content-edge' if diagnostic else 'popup-overflow'
    edge = math.floor(visual*scale+.5)
    if root == height:
        check(math.floor(bottom*scale+.5) <= edge, overflow)
        return edge
    check(visual != height and math.floor(bottom+.5) == root,
          'popup-root-rounding' if diagnostic else 'popup-viewport-rounding')
    check(0 < (bottom-visual)*scale < 1 and math.floor(bottom*scale+.5) == edge, overflow)
    return edge


DOCUMENT_STOPS = ('popup-document-only',)
OUTLINE = {'original': 3, 'changed': 4}


def document_extent(data, scale):
    return viewport_edge(data, scale, diagnostic=True), DOCUMENT_STOPS[0]


def typography(fonts, revision):
    # Prompt against the root, then four buttons against their own parents.
    # Compare computed CSS pixels before any device-scale rounding.
    reason = 'popup-command-font'
    check(type(fonts) is list and len(fonts) == 1 + len(CONTROLS), reason)
    for index, row in enumerate(fonts):
        check(type(row) is list and len(row) == 3 and
              all(type(n) in (int, float) and 0 < n <= 32 for n in row), reason)
        basis, size, line = row
        if not index:
            check(basis == size == 15 and line == 21, reason)
        elif revision == 'original':
            check(size == basis and line == size * 27 / 20, reason)
        else:
            check(size == 15 and line == 21, reason)


def layout(data, revision, appearance, label, owner, *, diagnostic=False, document=False):
    require(type(data) is dict and set(data) == {'size','boxes','contrast','ring','focus','controls','viewport',
                                                'fonts','outline'})
    require(all(type(data[key]) is list for key in ('size','boxes','contrast')))
    require(all(type(row) is list and len(row) == 2 for row in data['boxes']))
    width, height = data['size']
    check(type(width) is int and width == 352, 'popup-viewport-width')
    check(type(height) is int and 200 <= height <= 600, 'popup-viewport-height')
    expected_rows, busy = expected(revision, label)
    allowed = {'initial': ('', OPEN), 'checking': (OPEN,), 'reopened': ('', STOP), 'ended': (STOP, OPEN)}
    require(data['focus'] == owner and owner in allowed[label])
    check_controls(data['controls'], busy)
    require(len(data['boxes']) == len(expected_rows) == len(data['contrast']))
    check(type(data['ring']) is bool and data['ring'] is bool(owner), 'popup-ring-visible')
    check(type(data['outline']) is int and data['outline'] == (OUTLINE[revision] if owner else 0),
          'popup-ring-width')
    typography(data['fonts'], revision)
    previous_top = previous = 0
    for (tag, key, text), (box, lines), ratio in zip(expected_rows, data['boxes'], data['contrast']):
        require(type(ratio) is int and 450 <= ratio <= 2100 and type(lines) is list)
        require(type(box) is list and all(type(n) is int for n in box))
        left, top, right, bottom = box
        margin = (data['outline'] + 2) * 64 if key == owner and owner else 0
        check(8*64 <= left-margin < right+margin <= (width-8)*64 and
              8*64 <= top-margin <= bottom+margin <= (height-8)*64, 'popup-box-bounds')
        if not text:
            check(key == 'status' and not lines and top == bottom, 'popup-empty-status')
            continue
        check(previous_top <= top-margin, 'popup-box-order')
        check(previous <= top-margin, 'popup-box-overlap')
        previous_top = top-margin
        previous = bottom+margin
        check(1 <= len(lines) <= 6, 'popup-line-count')
        check(right > left and bottom-top >= (44 if tag == 'button' else 12)*64, 'popup-box-size')
        end = top
        for line in lines:
            require(type(line) is list and all(type(n) is int for n in line))
            x, y, r, b = line
            check(left <= x < r <= right and top <= y < b <= bottom, 'popup-line-bounds')
            check(end <= y, 'popup-line-order')
            end = b
    if document:
        require(label == 'initial' and owner in ('', OPEN) and diagnostic)
        return document_extent(data, SCALE[appearance])
    viewport_edge(data, SCALE[appearance], diagnostic=diagnostic)


def inspect(raw, revision, appearance, label, owner, *, diagnostic=False, document=False):
    rows, busy = expected(revision, label)
    with browser.boundary('popup-theme'):
        require(raw['dark'] is (appearance == 'dark'))
    with browser.boundary('popup-scale'):
        require(type(raw['scale']) in (int,float) and raw['scale'] == SCALE[appearance])
    with browser.boundary('popup-focus'):
        require(raw['focused'] is True and raw['active'] == owner and owner in ('', *CONTROLS))
    with browser.boundary('popup-hover'):
        require(raw['hover'] is False)
    with browser.boundary('popup-geometry'):
        require(type(raw['fits']) is list and len(raw['fits']) == len(browser.ROOT_FIT))
        for value, reason in zip(raw['fits'], browser.ROOT_FIT):
            check(value is True, reason)
        if diagnostic:
            checks = raw['viewportChecks']
            require(type(checks) is list and len(checks) == len(VIEWPORT_CHECKS))
            for value, reason in zip(checks, VIEWPORT_CHECKS):
                check(value is True, reason)
    require(raw['ready'] is True)
    require(type(raw['epoch']) in (int,float) and math.isfinite(raw['epoch']) and raw['epoch'] > 0)
    check_controls(raw['controls'], busy)
    require([tuple(row[:3]) for row in raw['measured']] == rows)
    ring = 'rgb(137, 200, 242)' if appearance == 'dark' else 'rgb(21, 78, 117)'
    with browser.boundary('popup-focus'):
        if owner:
            require(type(raw['ring']) is list and len(raw['ring']) == len(browser.FOCUS_RING)+1)
            for value, reason in zip(raw['ring'], browser.FOCUS_RING):
                if reason == 'popup-ring-width':
                    check(type(value) is int and value == OUTLINE[revision], reason)
                else:
                    check(value is True, reason)
            check(raw['ring'][-1] == ring, 'popup-ring-color')
    with browser.boundary('popup-hit'):
        require(all(row[5] is True for row in raw['measured']))
        check(all(row[8] is True for row in raw['measured']), 'popup-box-hit')
        check(all(row[9] is True for row in raw['measured']), 'popup-line-hit')
    with browser.boundary('popup-contrast'):
        ratios = [contrast(row[6],row[7]) for row in raw['measured']]
        require(all(450 <= ratio <= 2100 for ratio in ratios))
    result = {'size': raw['size'], 'boxes': [row[3:5] for row in raw['measured']],
              'contrast': ratios,
              'fonts': raw.get('fonts'), 'outline': raw['ring'][2] if owner else 0,
              'focus': raw['active'], 'controls': raw['controls'], 'ring': bool(owner), 'viewport': raw['viewport']}
    with browser.boundary('popup-geometry'):
        layout(result, revision, appearance, label, owner, diagnostic=diagnostic, document=document)
    return result


def capture_size(actual, size, scale):
    check(actual[0] == size[0]*scale, 'popup-capture-width')
    check(abs(actual[1]-size[1]*scale) < 1, 'popup-capture-height')


def verify_pixels(png, data, appearance, *, diagnostic=False):
    scale = SCALE[appearance]
    width, height = struct.unpack_from('>II', png, 16)
    capture_size((width,height), data['size'], scale)
    edge = viewport_edge(data, scale, diagnostic=diagnostic)
    check(math.floor(data['viewport']['bottom']*scale+.5) <= height,
          'popup-content-edge' if diagnostic else 'popup-overflow')
    check(height == edge, 'popup-capture-edge' if diagnostic else 'popup-capture-height')
    return painted(png, data, appearance, width, height)


def document_pixels(png, data, revision, appearance):
    edge, reason = layout(data, revision, appearance, 'initial', data['focus'],
                          diagnostic=True, document=True)
    width, height = struct.unpack_from('>II', png, 16)
    capture_size((width, height), data['size'], SCALE[appearance])
    check(height == edge, 'popup-capture-edge')
    return reason, painted(png, data, appearance, width, height)


def painted(png, data, appearance, width, height):
    scale = SCALE[appearance]
    safe = pixels.sanitize(png, width, height)
    with Image.open(BytesIO(safe)) as image:
        for index, (box, lines) in enumerate(data['boxes']):
            for line in lines:
                crop = image.crop(tuple(round(n*scale/64) for n in line))
                check(any(high-low >= 72 for low, high in crop.getextrema()), 'popup-text-paint')
            if data['focus'] and index in (2,4,6,7) and CONTROLS[(2,4,6,7).index(index)] == data['focus']:
                color = (137,200,242) if appearance == 'dark' else (21,78,117)
                left, top, right, bottom = [n*scale/64 for n in box]
                offset = (2 + data['outline']/2) * scale
                x, y = (left+right)/2, (top+bottom)/2
                for side, px, py in (('top', x, top-offset), ('bottom', x, bottom+offset),
                                     ('left', left-offset, y), ('right', right+offset, y)):
                    check(image.getpixel((round(px),round(py))) == color, 'popup-ring-'+side)
        # All complete pixel rows after the last command are empty in every state.
        start = math.ceil(data['viewport']['controlBottom'] * scale)
        surface = (43,33,28) if appearance == 'dark' else (255,253,249)
        check(start < height and image.crop((0,start,width,height)).getextrema() ==
              tuple((channel,channel) for channel in surface), 'popup-padding')
    return safe


def foreground(image, screen):
    # A header or icon can repeat the very same scanline dozens of times.
    # Choose a distinctive, infrequent row anywhere in the painted interior.
    require(image.mode == screen.mode == 'RGB')
    width, height = image.size
    border = 8
    require(180 <= width <= min(800, screen.width) and 80 <= height <= min(900, screen.height))
    require(screen.width <= 1920 and screen.height <= 1350)
    interior = image.crop((border, border, width-border, height-border))
    data = interior.tobytes()
    stride = interior.width*3
    rows = [data[i:i+stride] for i in range(0,len(data),stride)]
    counts = Counter(rows)
    candidates = [(counts[line], -len(set(line)), line) for line in counts]
    candidates = [item for item in candidates if item[1] < -6]
    check(candidates, 'screen-no-candidate')
    sample = min(candidates)[2]
    first = rows.index(sample)
    last = len(rows)-1-rows[::-1].index(sample)
    # Test the ends of the repeated pattern before doing any full image comparisons.
    probes = sorted({0, max(0,first-1), last, min(last+1,len(rows)-1), len(rows)-1})
    raw = screen.tobytes()
    offset = checks = 0
    match = None
    aligned = bounded = False
    for _ in range(4096):
        at = raw.find(sample, offset)
        if at < 0:
            check(aligned, 'screen-no-row')
            check(bounded, 'screen-no-placement')
            check(checks, 'screen-no-probes')
            check(match is not None, 'screen-interior')
            return match
        offset = at+1
        if at % 3:
            continue
        y,x = divmod(at//3,screen.width)
        if x+interior.width > screen.width:
            continue
        aligned = True
        y -= first
        if y < 0 or y+interior.height > screen.height:
            continue
        bounded = True
        if not all(raw.startswith(rows[i], ((y+i)*screen.width+x)*3) for i in probes):
            continue
        checks += 1
        with browser.boundary('screen-search-limit'):
            require(checks <= 32)
        area = screen.crop((x,y,x+interior.width,y+interior.height))
        if not ImageChops.difference(interior, area).getbbox():
            with browser.boundary('screen-duplicate'):
                require(match is None)
            with browser.boundary('screen-dimensions'):
                require(x >= border and y >= border and x+interior.width+border <= screen.width
                        and y+interior.height+border <= screen.height)
            match = (x-border, y-border, x+interior.width+border, y+interior.height+border)
    raise browser.BrowserFailure('screen-search-limit')


def screen_reader():
    with browser.boundary('screen-xcb'):
        from PIL import ImageGrab
        system = Path('/usr/lib/python3/dist-packages/PIL')
        require(all(Path(module.__file__).resolve(strict=True).parent == system
                    for module in (Image, Image.core, ImageGrab)))
        require(getattr(Image.core, 'HAVE_XCB', False) and callable(getattr(Image.core, 'grabscreen_x11', None)))
        return ImageGrab.grab


def private_screen():
    grab = screen_reader()
    with browser.boundary('screen-capture'):
        screen = grab(xdisplay=':87')
        try:
            with browser.boundary('screen-dimensions'):
                require(screen.size == (1920,1350))
            screen.load()
            return screen
        except Exception:
            screen.close()
            raise


def preflight():
    with private_screen() as screen, browser.boundary('screen-capture'):
        require(screen.mode == 'RGB')


def clear_center(bounds):
    left, top, right, bottom = bounds
    with browser.boundary('screen-pointer'):
        require(not (left <= 960 < right and top <= 675 < bottom))


def _text_patches(image, data, appearance):
    # The first measured text line of the heading, Open and End. Never
    # choose a different region in response to what is on the desktop.
    with browser.boundary('screen-patch-geometry'):
        scale = SCALE[appearance]
        width, height = image.size
        require(data['size'][0] == 352 and width == 352 * scale and 200 <= data['size'][1] <= 600
                and abs(height-data['size'][1]*scale) < 1 and len(data['boxes']) == 8)
        patches = []
        previous = 8
        for index in (0, 2, 4):
            box, lines = data['boxes'][index]
            require(type(lines) is list and 1 <= len(lines) <= 6)
            line = lines[0]
            require(all(type(row) is list and len(row) == 4 and all(type(n) is int for n in row)
                        for row in (box, line)))
            require(box[0] <= line[0] < line[2] <= box[2] and box[1] <= line[1] < line[3] <= box[3])
            x, y, right, bottom = (round(n*scale/64) for n in line)
            require(8 <= x < right <= width-8 and previous <= y < bottom <= height-8
                    and 16 <= right-x <= 504 and 8 <= bottom-y <= 64)
            previous = bottom
            patch = image.crop((x, y, right, bottom))
            require(any(high-low >= 72 for low, high in patch.getextrema()))
            patches.append((x, y, patch))
        return patches


def _patch_matches(patch, raw, width, budget):
    # Scan one row with the most ink transitions, verify every remaining
    # byte at each possible placement. Share the work limit across patches.
    stride = patch.width*3
    data = patch.tobytes()
    rows = [data[i:i+stride] for i in range(0, len(data), stride)]
    sample = max(range(len(rows)), key=lambda i: sum(a != b for a, b in zip(rows[i], rows[i][3:])))
    offset = 0
    matches = []
    while True:
        check(budget > 0, 'screen-patch-limit')
        budget -= 1
        at = raw.find(rows[sample], offset)
        if at < 0:
            return matches, budget
        offset = at+1
        if at % 3:
            continue
        y, x = divmod(at//3, width)
        y -= sample
        if x+patch.width > width or y < 0 or (y+patch.height)*width*3 > len(raw):
            continue
        if all(raw.startswith(row, ((y+i)*width+x)*3) for i, row in enumerate(rows)):
            matches.append((x, y))
            if len(matches) == 2:
                return matches, budget


def _refuse_missing_row(image, screen, data, appearance):
    check(image.mode == screen.mode == 'RGB' and image.width <= screen.width <= 1920
          and image.height <= screen.height <= 1350, 'screen-patch-geometry')
    patches = _text_patches(image, data, appearance)
    raw = screen.tobytes()
    budget = 4096
    origins = []
    for left, top, patch in patches:
        matches, budget = _patch_matches(patch, raw, screen.width, budget)
        origins.append([(x-left, y-top) for x, y in matches])
    check(all(origins), 'screen-patch-absent')
    check(all(len(found) == 1 for found in origins), 'screen-patch-ambiguous')
    x, y = origins[0][0]
    check(origins[0] == origins[1] == origins[2] and 0 <= x <= screen.width-image.width
          and 0 <= y <= screen.height-image.height, 'screen-patch-inconsistent')
    area = screen.crop((x, y, x+image.width, y+image.height))
    difference = ImageChops.difference(image, area)
    check(difference.getbbox(), 'screen-patch-equal')
    interior = difference.crop((8, 8, image.width-8, image.height-8))
    check(interior.getbbox(), 'screen-patch-perimeter')
    raise browser.BrowserFailure('screen-patch-interior')


def observe_screen(png, data=None, appearance=None):
    # Only an in-memory comparison inside the isolated display. No desktop output.
    with Image.open(BytesIO(png)) as image, private_screen() as screen:
        action, desktop = image.convert('RGB'), screen.convert('RGB')
        try:
            bounds = foreground(action, desktop)
        except browser.BrowserFailure as failure:
            if str(failure) == 'screen-no-row' and data is not None:
                _refuse_missing_row(action, desktop, data, appearance)
            raise
        clear_center(bounds)


_DISPLAY_REFUSALS = {
    'screen-duplicate': 'duplicate',
    'screen-no-placement': 'displaced',
    'screen-no-probes': 'obscured',
    'screen-interior': 'obscured',
    'screen-pointer': 'pointer',
}
_PATCH_NAMES = ('heading', 'open', 'end')
_ABSENT = {mask: 'absent-' + '-'.join(name for i, name in enumerate(_PATCH_NAMES) if mask & (1 << i))
           for mask in range(1, 8)}
_DISPLAY_LABELS = {'matched', 'ambiguous', *_DISPLAY_REFUSALS.values(), *_ABSENT.values()}


def validate_display_pair(value, *, native=False):
    fields = {'before', 'after', 'position'}
    if native:
        fields.add('landmarks')
    require(type(value) is dict and set(value) == fields)
    require(all(type(value[key]) is str and value[key] in _DISPLAY_LABELS for key in ('before', 'after')))
    both = value['before'] == value['after'] == 'matched'
    positions = ('same', 'moved') if both else ('unverified',)
    require(type(value['position']) is str and value['position'] in positions)
    if native:
        marks = value['landmarks']
        require(type(marks) is dict and set(marks) == {'before', 'after'})
        for sample, pair in marks.items():
            if value[sample] not in _ABSENT.values():
                require(pair is None)
                continue
            require(type(pair) is dict and set(pair) == {'icon', 'edge'})
            require(all(type(label) is str and label in ('present', 'absent', 'ambiguous', 'displaced')
                        for label in pair.values()))


def require_keyboard_pair(value):
    validate_display_pair(value, native=True)
    check(value['position'] == 'same', 'screen-unverified')


def _contains(client, bounds):
    left, top, right, bottom = client
    x, y, end, base = bounds
    return left <= x < end <= right and top <= y < base <= bottom


def _landmarks(image, data, appearance, raw, budget, client):
    # Both pinned styles use 18px inline and 16px top padding with the
    # 32px icon first. The second sample crosses the rounded Open corner.
    # Neither patch includes lettering or depends on desktop colors.
    with browser.boundary('screen-patch-geometry'):
        scale = SCALE[appearance]
        heading = data['boxes'][0][0]
        button, lines = data['boxes'][2]
        require(heading[0] >= 50*64 and 16*64 <= heading[1] < heading[3] <= 48*64
                and button[0] == 18*64 and button[1] >= 52*64)
        top = button[1]/64
        require(all(line[0] >= 30*64 or line[1] >= button[1]+12*64 for line in lines))
        regions = {'icon': (18, 16, 50, 48), 'edge': (14, top-4, 30, top+12)}
        labels, origins = {}, {}
        for name, region in regions.items():
            box = tuple(round(n*scale) for n in region)
            require(_contains((0, 0, *image.size), box))
            with image.crop(box) as patch:
                require(any(high-low >= 72 for low, high in patch.getextrema()))
                matches, budget = _patch_matches(patch, raw, 1920, budget)
            if len(matches) != 1:
                labels[name] = 'ambiguous' if matches else 'absent'
                continue
            x, y = matches[0][0]-box[0], matches[0][1]-box[1]
            origins[name] = (x, y)
            labels[name] = 'present' if _contains(client, (x, y, x+image.width, y+image.height)) else 'displaced'
        # If both placements fit but disagree, neither is a common origin.
        if len(set(origins.values())) > 1 and 'displaced' not in labels.values():
            labels = dict.fromkeys(regions, 'displaced')
        return labels


def _missing_paint(image, screen, data, appearance, client):
    raw = screen.tobytes()
    origins = []
    budget = 4096
    for left, top, patch in _text_patches(image, data, appearance):
        matches, budget = _patch_matches(patch, raw, screen.width, budget)
        origins.append([(x-left, y-top) for x, y in matches])
    require(len(origins) == 3)
    absent = sum(1 << i for i, found in enumerate(origins) if not found)
    if absent:
        marks = _landmarks(image, data, appearance, raw, budget, client) if client is not None else None
        return _ABSENT[absent], None, marks
    if any(len(found) != 1 for found in origins):
        return 'ambiguous', None, None
    x, y = origins[0][0]
    if not (origins[0] == origins[1] == origins[2] and 0 <= x <= screen.width-image.width
            and 0 <= y <= screen.height-image.height):
        return 'displaced', None, None
    # Agreement on these three patches alone can never establish a match.
    return 'obscured', None, None


def _display_sample(image, screen, data, appearance, client):
    check(isinstance(screen, Image.Image) and screen.mode == 'RGB' and screen.size == (1920, 1350),
          'screen-dimensions')
    try:
        bounds = foreground(image, screen)
        if client is not None:
            check(_contains(client, bounds), 'screen-outside-client')
        clear_center(bounds)
    except browser.BrowserFailure as failure:
        reason = str(failure)
        if reason in _DISPLAY_REFUSALS:
            return _DISPLAY_REFUSALS[reason], None, None
        if reason != 'screen-no-row':
            raise
    else:
        return 'matched', bounds, None
    # Release the full-search traceback before taking the one RGB copy
    # shared by all five bounded searches on this same sample.
    return _missing_paint(image, screen, data, appearance, client)


def compare_display_pair(png, data, appearance, before, after, *, client=None, visibility=None):
    require(before is not after)
    if visibility is not None:
        require(client is not None and type(visibility) is tuple and len(visibility) == 2
                and all(callable(probe) for probe in visibility))
    if client is not None:
        check(type(client) is tuple and len(client) == 4 and all(type(n) is int for n in client)
              and _contains((0, 0, 1920, 1350), client), 'screen-patch-geometry')
    with Image.open(BytesIO(png)) as image:
        require(image.format == 'PNG' and image.mode == 'RGB')
        scale = SCALE[appearance]
        capture_size(image.size, data['size'], scale)
        check(image.height == document_extent(data, scale)[0], 'popup-capture-edge')
        first, start, first_marks = _display_sample(image, before, data, appearance, client)
        second, end, second_marks = _display_sample(image, after, data, appearance, client)
    if visibility is not None:
        for probe, bounds in zip(visibility, (start, end), strict=True):
            if bounds is not None:
                probe(bounds)
    position = 'unverified'
    if start is not None and end is not None:
        position = 'same' if start == end else 'moved'
    result = {'before': first, 'after': second, 'position': position}
    if client is not None:
        result['landmarks'] = {'before': first_marks, 'after': second_marks}
    validate_display_pair(result, native=client is not None)
    return result


def keyboard_pair(png, data, appearance, before, after, *, client, visibility):
    # Keep coordinates only inside this action, for the post-detach Escape check.
    require(client is not None and type(visibility) is tuple and len(visibility) == 2
            and all(callable(probe) for probe in visibility))
    viewport_edge(data, SCALE[appearance], diagnostic=True)
    placements = []

    def retain(probe):
        def verify(bounds):
            probe(bounds)
            placements.append(bounds)
        return verify

    result = compare_display_pair(png, data, appearance, before, after, client=client,
                                  visibility=tuple(retain(probe) for probe in visibility))
    require_keyboard_pair(result)
    check(len(placements) == 2 and placements[0] == placements[1], 'screen-unverified')
    return result, placements[0]


def detached(png, bounds, native):
    # Escape must still address this same foreground even without a popup session.
    with Image.open(BytesIO(png)) as image, closing(private_screen()) as screen:
        require(image.format == 'PNG' and image.mode == 'RGB')
        check(screen.mode == 'RGB' and screen.size == (1920, 1350), 'screen-dimensions')
        actual = foreground(image, screen)
        check(actual == bounds, 'screen-unverified')
        check(_contains(native.bounds, actual), 'screen-outside-client')
        clear_center(actual)
        native.require_clear(actual)
