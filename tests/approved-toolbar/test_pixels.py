"""In-memory synthetic PNG controls."""
import io
from hashlib import sha256
import struct
import unittest
from unittest.mock import Mock, patch
import zlib
from PIL import Image, PngImagePlugin
import browser
import frames
import pixels
import review


def image(mode='RGB', blank=False, metadata=False):
    item = Image.new(mode, (180, 80), (255, 255, 255, 255) if mode == 'RGBA' else 'white')
    if not blank:
        item.putpixel((10, 10), (0, 0, 0, 255) if mode == 'RGBA' else (0, 0, 0))
    output = io.BytesIO()
    info = PngImagePlugin.PngInfo()
    if metadata:
        info.add_text('synthetic', 'remove this')
    item.save(output, 'PNG', pnginfo=info)
    return output.getvalue()


def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)


class PixelTests(unittest.TestCase):
    def test_strips_metadata_and_is_deterministic(self):
        source = image(metadata=True)
        result = pixels.sanitize(source, 180, 80)
        self.assertEqual(result, pixels.sanitize(source, 180, 80))
        self.assertNotIn(b'tEXt', result)
        self.assertEqual(pixels.sanitize(result, 180, 80), result)
        with Image.open(io.BytesIO(result)) as decoded:
            self.assertEqual(decoded.mode, 'RGB')
            self.assertEqual(decoded.getpixel((10, 10)), (0, 0, 0))

    def test_alpha_is_flattened(self):
        result = pixels.sanitize(image('RGBA'), 180, 80)
        with Image.open(io.BytesIO(result)) as decoded:
            self.assertEqual(decoded.mode, 'RGB')
            self.assertEqual(decoded.getpixel((10, 10)), (0, 0, 0))

    def test_rejects_blank_wrong_dimensions_and_trailing(self):
        source = image()
        for data, width, height in ((image(blank=True), 180, 80), (source, 181, 80),
                                    (source + b'x', 180, 80), (source[:-1], 180, 80),
                                    (source, True, 80), (source, 180, 79)):
            with self.subTest(width=width, height=height), self.assertRaises(ValueError):
                pixels.sanitize(data, width, height)

    def test_rejects_animation_crc_and_unsupported_format(self):
        source = image()
        animation = source[:33] + chunk(b'acTL', struct.pack('>II', 1, 0)) + source[33:]
        damaged = bytearray(source)
        damaged[29] ^= 1
        palette = Image.new('P', (180, 80))
        out = io.BytesIO()
        palette.save(out, 'PNG')
        for data in (animation, bytes(damaged), out.getvalue()):
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                pixels.sanitize(data, 180, 80)


def initial(revision='changed'):
    rows, busy = frames.expected('changed', 'initial')
    measured = []
    for (tag, key, text), top in zip(rows, (12, 46, 80, 134, 144, 200, 239, 317.5)):
        height = 44 if tag == 'button' else 24 if text else 0
        box = [int(n*64) for n in (18, top, 334, top+height)]
        lines = [[int(n*64) for n in (40, top+4, 176, top+20)]] if text else []
        measured.append([tag, key, text, box, lines, True, 'rgb(0, 0, 0)', 'rgb(255, 255, 255)', True, True])
    return {'ready': True, 'focused': True, 'hover': False, 'active': '', 'epoch': 1,
            'fonts': [[15, 15, 21]] + [[11.25, 11.25, 15.1875] if revision == 'original'
                                       else [11.25, 15, 21] for _ in frames.CONTROLS],
            'fits': [True]*6, 'scale': 1.5, 'dark': True, 'size': [352, 379],
            'viewportChecks': [True]*6, 'controls': frames.controls(busy), 'measured': measured,
            'viewport': {'height': 569/1.5, 'scrollHeight': 380, 'bottom': 379.5, 'controlBottom': 361.5,
                         'padding': '18px', 'empty': True, 'clear': True}}


def first_view(raw):
    return frames.inspect(raw, 'changed', 'dark', 'initial', '', diagnostic=True)


class FirstViewTests(unittest.TestCase):
    def test_exact_viewport_checks_are_live_only(self):
        raw = initial()
        self.assertNotIn('viewportChecks', first_view(raw))
        for index, name in enumerate(('visual-scale', 'visual-width', 'visual-offset',
                                      'client-width', 'client-height', 'document-scroll')):
            for value in (False, 1):
                bad = initial()
                bad['viewportChecks'][index] = value
                bad['viewport']['clear'] = False
                with self.subTest(name=name, value=value), self.assertRaisesRegex(
                        browser.BrowserFailure, '^popup-'+name+'$'):
                    first_view(bad)
        for checks in ([True]*5, [True]*7, None):
            with self.assertRaisesRegex(browser.BrowserFailure, '^popup-geometry$'):
                first_view(dict(raw, viewportChecks=checks))

    def test_root_content_and_capture_edges_are_separate(self):
        for bottom, reason in ((379.484375, 'root-rounding'), (379.671875, 'content-edge')):
            bad = initial()
            bad['viewport'].update(bottom=bottom, controlBottom=bottom-18)
            # Move the final control with the surface so the size check remains independent.
            box = bad['measured'][-1][3]
            height = box[3] - box[1]
            box[3] = int((bottom-18)*64)
            box[1] = box[3] - height
            with self.assertRaisesRegex(browser.BrowserFailure, '^popup-'+reason+'$'):
                first_view(bad)
        data = first_view(initial())
        with self.assertRaisesRegex(browser.BrowserFailure, '^popup-content-edge$'):
            frames.verify_pixels(bytes(16)+struct.pack('>II', 528, 568), data, 'dark', diagnostic=True)
        data['viewport'].update(height=568/1.5, bottom=378.5, controlBottom=360.5, scrollHeight=379)
        data['boxes'][-1][0][3] = int(360.5*64)
        with self.assertRaisesRegex(browser.BrowserFailure, '^popup-capture-edge$'):
            frames.verify_pixels(bytes(16)+struct.pack('>II', 528, 569), data, 'dark', diagnostic=True)


def keyboard_view(label, owner, revision='original'):
    status = {'initial': '', 'checking': frames.CHECKING, 'reopened': frames.BUSY, 'ended': frames.ENDED}[label]
    raw = initial(revision)
    outline = 3 if revision == 'original' else 4
    raw.update(dark=False, scale=1, active=owner, ring=[True,True,outline,True,'rgb(21, 78, 117)'],
               controls=frames.controls(label in ('checking', 'reopened')))
    raw['measured'][3][2] = status
    y = 16
    for row in raw['measured']:
        height = 44 if row[0] == 'button' else 24 if row[2] else 0
        row[3] = [18*64, y*64, 334*64, (y+height)*64]
        row[4] = [[40*64, (y+4)*64, 230*64, (y+20)*64]] if row[2] else []
        y += height + 12
    raw['size'] = [352, y+6]
    raw['viewport'].update(height=y+6, scrollHeight=y+6, bottom=y+6, controlBottom=y-12)
    return raw


class KeyboardViewTests(unittest.TestCase):
    def test_command_sizes_and_ring_match_only_the_measured_revision(self):
        for revision in ('original', 'changed'):
            def view():
                return keyboard_view('reopened', frames.STOP, revision)

            def inspect(raw):
                return frames.inspect(raw, revision, 'light', 'reopened', frames.STOP)

            for index in range(5):
                for field in (1, 2):
                    raw = view()
                    data = inspect(view())
                    raw['fonts'][index][field] += 1
                    data['fonts'][index][field] += 1
                    with self.assertRaisesRegex(browser.BrowserFailure, '^popup-command-font$'):
                        inspect(raw)
                    with self.assertRaisesRegex(browser.BrowserFailure, '^popup-command-font$'):
                        frames.layout(data, revision, 'light', 'reopened', frames.STOP)
            for width in (2.66667, True, 4 if revision == 'original' else 3):
                raw = view()
                raw['ring'][2] = width
                with self.assertRaisesRegex(browser.BrowserFailure, '^popup-ring-width$'):
                    inspect(raw)
                data = inspect(view())
                data['outline'] = width
                with self.assertRaisesRegex(browser.BrowserFailure, '^popup-ring-width$'):
                    frames.layout(data, revision, 'light', 'reopened', frames.STOP)
        raw = keyboard_view('initial', frames.OPEN)
        raw['fonts'][4][0] = 12
        with self.assertRaisesRegex(browser.BrowserFailure, '^popup-command-font$'):
            frames.inspect(raw, 'original', 'light', 'initial', frames.OPEN)

    def test_busy_status_and_the_full_six_pixel_ring_must_fit_together(self):
        raw = keyboard_view('reopened', frames.STOP, 'changed')
        status = raw['measured'][3]
        status[3][3] += 6*64
        data = frames.inspect(raw, 'changed', 'light', 'reopened', frames.STOP)
        status[3][3] += 1
        with self.assertRaisesRegex(browser.BrowserFailure, '^popup-box-overlap$'):
            frames.inspect(raw, 'changed', 'light', 'reopened', frames.STOP)
        status[3][3] -= 1
        status[4][0][3] = status[3][3] + 1
        with self.assertRaisesRegex(browser.BrowserFailure, '^popup-line-bounds$'):
            frames.layout(data, 'changed', 'light', 'reopened', frames.STOP)

    def test_exact_status_order_and_focus_for_both_products(self):
        for revision in ('original', 'changed'):
            for label, owner in (('initial', ''), ('initial', frames.OPEN), ('checking', frames.OPEN),
                                 ('reopened', ''), ('reopened', frames.STOP), ('ended', frames.STOP),
                                 ('ended', frames.OPEN)):
                raw = keyboard_view(label, owner, revision)
                frames.inspect(raw, revision, 'light', label, owner, diagnostic=True)
                raw['viewportChecks'][1] = False
                with self.assertRaisesRegex(browser.BrowserFailure, '^popup-visual-width$'):
                    frames.inspect(raw, revision, 'light', label, owner, diagnostic=True)
            for raw in (keyboard_view('initial', frames.STOP, revision), keyboard_view('reopened', frames.OPEN, revision),
                        dict(keyboard_view('reopened', frames.STOP, revision), controls=frames.controls(False))):
                with self.assertRaises(browser.BrowserFailure):
                    frames.inspect(raw, revision, 'light', 'reopened', raw['active'], diagnostic=True)

    def painted_frame(self, label, blank=False):
        raw = keyboard_view(label, frames.OPEN)
        data = frames.inspect(raw, 'original', 'light', label, frames.OPEN, diagnostic=True)
        image = Image.new('RGB', tuple(data['size']), 'white')
        image.paste((255, 253, 249), (0, image.height-18, image.width, image.height))
        for _, lines in data['boxes']:
            for x, y, _, _ in lines:
                image.putpixel((x//64+2, y//64+2), (5, 5, 5))
        _, top, _, bottom = data['boxes'][2][0]
        for y in (top/64-3.5, bottom/64+3.5):
            image.putpixel((176, round(y)), (21, 78, 117))
        for x in (18-3.5, 334+3.5):
            image.putpixel((round(x), (top+bottom)//128), (21, 78, 117))

        if blank:
            image.paste('white', tuple(n//64 for n in data['boxes'][3][0]))
        buf = io.BytesIO()
        image.save(buf, 'PNG')
        return data, pixels.sanitize(buf.getvalue(), *image.size)

    def test_retired_prefix_requires_the_very_same_gate_and_painted_status(self):
        pair = dict(before='matched', after='matched', position='same', landmarks=dict(before=None, after=None))
        initial_data, opening = self.painted_frame('initial')
        data, png = self.painted_frame('checking')
        images = {'initial.png': opening, 'checking.png': png}
        start = dict(display=initial_data, hash=sha256(opening).hexdigest(), keys=0, us=1)
        record = dict(display=data, hash=sha256(png).hexdigest(), keys=1, us=7)
        gate = dict(label='checking', focus=frames.OPEN, keys=1, us=7, physical=pair, detached=False)
        first = dict(gate, label='initial', keys=0, us=1)
        proof = dict(complete=False, frames={'initial':start, 'checking':record}, gates=[first, gate],
                     keys=[['Enter', frames.OPEN, frames.OPEN, 3, 5]])
        review.review_artifacts(proof, images, 'light', 'original')
        with self.assertRaises(ValueError):
            review.review_artifacts(dict(proof, gates=[first]), images, 'light', 'original')
        for changed in (dict(gate, keys=0), dict(gate, focus=frames.STOP), dict(gate, us=6),
                        dict(gate, detached=True), dict(gate, label='initial')):
            with self.assertRaises(ValueError):
                review.review_artifacts(dict(proof, gates=[first, changed]), images, 'light', 'original')
        _, blank = self.painted_frame('checking', blank=True)
        images['checking.png'] = blank
        with self.assertRaises(ValueError):
            review.review_artifacts(proof, images, 'light', 'original')
        record.update(hash=sha256(blank).hexdigest())
        with self.assertRaisesRegex(browser.BrowserFailure, '^popup-text-paint$'):
            review.review_artifacts(proof, images, 'light', 'original')


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.data = first_view(initial())
        self.action = Image.new('RGB', (528, 569), 'white')
        self.patches = []
        for i in (0, 2, 4):
            box = tuple(round(n*1.5/64) for n in self.data['boxes'][i][1][0])
            self.patches.append(box)
            for x in range(10, 96):
                self.action.putpixel((box[0]+x, box[1]+6), (x, i, 63))
        # One distinctive scanline outside the selected text.
        for x in range(256):
            self.action.putpixel((x+10, 440), (x, 0, 0))
        self.desktop = Image.new('RGB', (1152, 640), 'black')
        self.desktop.paste(self.action, (20, 30))

    def refusal(self, reason):
        with self.assertRaisesRegex(browser.BrowserFailure, '^screen-patch-'+reason+'$'):
            frames._refuse_missing_row(self.action, self.desktop, self.data, 'dark')

    def test_light_scale_uses_the_same_three_owners(self):
        raw = initial('original')
        raw.update(scale=1, dark=False, size=[352, 380])
        raw['viewport']['height'] = 380
        data = frames.inspect(raw, 'original', 'light', 'initial', '', diagnostic=True)
        action = Image.new('RGB', (352, 380), 'white')
        for index in (0, 2, 4):
            line = data['boxes'][index][1][0]
            action.putpixel((line[0]//64+12, line[1]//64+6), (0, index, 0))
        desktop = Image.new('RGB', (480, 480), 'black')
        desktop.paste(action, (31, 48))
        with self.assertRaisesRegex(browser.BrowserFailure, '^screen-patch-equal$'):
            frames._refuse_missing_row(action, desktop, data, 'light')

    def test_equality_and_single_pixel_differences_never_authorize(self):
        self.refusal('equal')
        self.desktop.putpixel((27, 38), (255, 255, 254))
        self.refusal('perimeter')
        self.desktop.putpixel((28, 38), (255, 255, 254))
        self.refusal('interior')

    def test_each_of_three_patches_must_be_unique_and_agree(self):
        for box in self.patches:
            with self.subTest(box=box):
                self.desktop.paste(self.action, (20, 30))
                self.desktop.paste(self.action.crop(box), (620, 30))
                self.refusal('ambiguous')
                self.desktop.putpixel((20+box[0], 30+box[1]), (255, 255, 254))
                self.refusal('inconsistent')
                self.desktop.paste('black', (620, 30, 1152, 640))
                self.refusal('absent')

    def test_missing_paint_bad_bounds_or_excessive_search_refuse(self):
        self.action.paste('white', self.patches[0])
        self.refusal('geometry')
        self.data['boxes'][0][1][0][0] = -1
        self.refusal('geometry')
        with self.assertRaisesRegex(browser.BrowserFailure, '^screen-patch-limit$'):
            frames._patch_matches(Image.new('RGB', (20, 8)), bytes(3000), 100, 3)

    def test_only_absent_row_uses_same_capture(self):
        encoded = io.BytesIO()
        self.action.save(encoded, 'PNG')
        self.desktop.putpixel((30, 470), (0, 0, 1))
        with patch.object(frames, 'private_screen', side_effect=self.desktop.copy) as grab:
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-patch-interior$'):
                frames.observe_screen(encoded.getvalue(), self.data, 'dark')
            grab.assert_called_once_with()
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-no-row$'):
                frames.observe_screen(encoded.getvalue())
        self.desktop.paste(self.action, (20, 30))
        self.desktop.paste(self.action, (600, 30))
        with patch.object(frames, 'private_screen', side_effect=self.desktop.copy), \
                patch.object(frames, '_refuse_missing_row') as diagnostic:
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-duplicate$'):
                frames.observe_screen(encoded.getvalue(), self.data, 'dark')
            diagnostic.assert_not_called()


    def display(self, point=(20, 30)):
        screen = Image.new('RGB', (1920, 1350), 'black')
        screen.paste(self.action, point)
        return screen

    def compare(self, before, after, **options):
        encoded = io.BytesIO()
        self.action.save(encoded, 'PNG')
        with patch.object(frames, 'private_screen', side_effect=AssertionError):
            return frames.compare_display_pair(encoded.getvalue(), self.data, 'dark', before, after, **options)

    def test_native_client_must_contain_the_entire_matched_action(self):
        with self.display() as before, self.display() as after:
            pair = self.compare(before, after, client=(20, 30, 548, 599))
            self.assertEqual(pair, dict(before='matched', after='matched', position='same',
                                        landmarks=dict(before=None, after=None)))
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-outside-client$'):
                self.compare(before, after, client=(21, 30, 548, 599))
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-patch-geometry$'):
                self.compare(before, after, client=(True, 30, 548, 599))
            with self.assertRaises(browser.BrowserFailure):
                frames.validate_display_pair(dict(pair, landmarks=dict(before={}, after=None)), native=True)

    def test_detached_retires_even_an_unusable_memory_backed_sample(self):
        encoded = io.BytesIO()
        with Image.new('RGB', (2, 2)) as source:
            source.save(encoded, 'PNG')
        sample = Image.new('RGB', (2, 2))
        with patch.object(frames, 'private_screen', return_value=sample):
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-dimensions$'):
                frames.detached(encoded.getvalue(), (0, 0, 2, 2), Mock())
        with self.assertRaises(ValueError):
            sample.getpixel((0, 0))

    def test_only_exact_coincident_samples_allow_detached_readback(self):
        encoded = io.BytesIO()
        self.action.save(encoded, 'PNG')
        png = encoded.getvalue()
        native = Mock(bounds=(15, 20, 880, 820))
        expected = (20, 30, 548, 599)
        with self.display() as before, self.display() as after:
            pair, bounds = frames.keyboard_pair(png, self.data, 'dark', before, after, client=native.bounds,
                                                 visibility=(native.require_clear, native.require_clear))
            self.assertEqual(native.require_clear.call_count, 2)
            self.assertEqual(bounds, expected)
            self.assertEqual(set(pair), {'before', 'after', 'position', 'landmarks'})
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-unverified$'):
                frames.require_keyboard_pair(dict(pair, before='duplicate', position='unverified'))
            with self.display((30, 30)) as shifted, self.assertRaisesRegex(browser.BrowserFailure, '^screen-unverified$'):
                frames.keyboard_pair(png, self.data, 'dark', before, shifted, client=native.bounds,
                                     visibility=(native.require_clear, native.require_clear))
        with patch.object(frames, 'private_screen', return_value=self.display()) as grab:
            frames.detached(png, bounds, native)
            native.require_clear.assert_called_with(expected)
            with self.assertRaises(ValueError):
                grab.return_value.getpixel((0, 0))
        with patch.object(frames, 'private_screen', return_value=self.display((21, 30))) as grab:
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-unverified$'):
                frames.detached(png, bounds, native)
            with self.assertRaises(ValueError):
                grab.return_value.getpixel((0, 0))

    def test_each_exact_match_must_be_unobstructed_in_its_own_sample(self):
        client = (16, 20, 880, 820)
        observations = []
        def check(bounds):
            observations.append(bounds)

        def covered(bounds):
            raise browser.BrowserFailure('native-covered')

        with self.display() as before, self.display((80, 55)) as after:
            pair = self.compare(before, after, client=client, visibility=(check, check))
            self.assertEqual(observations, [(20, 30, 548, 599), (80, 55, 608, 624)])
            self.assertEqual(pair['position'], 'moved')
            for probes in ((check, covered), (covered, check)):
                with self.assertRaisesRegex(browser.BrowserFailure, '^native-covered$'):
                    self.compare(before, after, client=client, visibility=probes)
            with self.assertRaises(browser.BrowserFailure):
                self.compare(before, after, client=client, visibility=(check,))

    def test_missing_text_only_uses_landmarks_to_explain_the_refusal(self):
        client = (20, 30, 548, 599)
        self.action.paste('white', self.patches[0])
        self.data['boxes'][0] = [[60*64, 20*64, 260*64, 44*64], [[60*64, 24*64, 196*64, 40*64]]]
        self.action.putpixel((105, 42), (1, 2, 3))
        icon = (27, 24, 75, 72)
        self.action.paste('red', (33, 30, 68, 61))
        self.action.paste('blue', (27, 120, 45, 138))
        with self.display() as before, self.display() as after:
            for screen in (before, after):
                screen.putpixel((30, 470), (0, 0, 1))
                screen.putpixel((125, 72), (0, 0, 0))
            after.putpixel((53, 60), (255, 0, 1))
            pair = self.compare(before, after, client=client)
            self.assertEqual(pair, dict(before='absent-heading', after='absent-heading', position='unverified',
                                        landmarks=dict(before=dict(icon='present', edge='present'),
                                                       after=dict(icon='absent', edge='present'))))
            with self.action.crop(icon) as sample:
                before.paste(sample, (810, 160))
                after.paste(sample, (810, 160))
            changed = self.compare(before, after, client=client)
            self.assertEqual(changed['landmarks'], dict(before=dict(icon='ambiguous', edge='present'),
                                                        after=dict(icon='displaced', edge='present')))
            conflict = self.compare(before, after, client=(20, 30, 1400, 900))
            self.assertEqual(conflict['landmarks']['after'], dict(icon='displaced', edge='displaced'))
            for bad in (None, {}, dict(icon='present', edge='matched'), dict(icon='present', edge='absent', x=0)):
                with self.assertRaises(browser.BrowserFailure):
                    frames.validate_display_pair(dict(pair, landmarks=dict(before=bad, after=bad)), native=True)

    def test_light_landmarks_share_the_search_limit_and_require_contrast(self):
        raw = initial('original')
        raw.update(scale=1, dark=False, size=[352, 380])
        raw['viewport']['height'] = 380
        data = frames.inspect(raw, 'original', 'light', 'initial', '', diagnostic=True)
        data['boxes'][0] = [[60*64, 20*64, 260*64, 44*64], [[60*64, 24*64, 196*64, 40*64]]]
        with Image.new('RGB', (352, 380), 'white') as image:
            image.paste('green', (21, 20, 45, 41))
            image.paste('red', (18, 80, 30, 92))
            client = (0, 0, 352, 380)
            self.assertEqual(frames._landmarks(image, data, 'light', b'', 2, client),
                             dict(icon='absent', edge='absent'))
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-patch-limit$'):
                frames._landmarks(image, data, 'light', b'', 1, client)
            image.paste('white', (18, 80, 30, 92))
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-patch-geometry$'):
                frames._landmarks(image, data, 'light', b'', 2, client)

    def test_exact_display_pair_requires_two_unique_pointer_clear_positions(self):
        with self.display() as before, self.display() as after:
            matched = {'before': 'matched', 'after': 'matched', 'position': 'same'}
            self.assertEqual(self.compare(before, after), matched)
            after.paste(self.action, (620, 30))
            self.assertEqual(self.compare(after, before),
                             {'before': 'duplicate', 'after': 'matched', 'position': 'unverified'})
            after.paste('black', (0, 0, 600, 640))
            self.assertEqual(self.compare(before, after), dict(matched, position='moved'))
            after.paste('black', (0, 0, 1920, 1350))
            after.paste(self.action, (710, 401))
            self.assertEqual(self.compare(before, after),
                             {'before': 'matched', 'after': 'pointer', 'position': 'unverified'})

    def test_single_pixel_and_missing_patches_stay_unverified(self):
        with self.display() as before, self.display() as after:
            before.putpixel((28, 38), (255, 255, 254))
            after.putpixel((30, 470), (0, 0, 1))
            refused = {'before': 'obscured', 'after': 'obscured', 'position': 'unverified'}
            self.assertEqual(self.compare(before, after), refused)
            box = self.patches[0]
            after.paste(self.action.crop(box), (620, 30))
            self.assertEqual(self.compare(before, after), dict(refused, after='ambiguous'))
            after.putpixel((20+box[0], 30+box[1]), (255, 255, 254))
            self.assertEqual(self.compare(before, after), dict(refused, after='displaced'))
            after.paste('black', (620, 30, 1152, 640))
            for label, box in zip(('absent-heading', 'absent-heading-open', 'absent-heading-open-end'),
                                  self.patches):
                after.putpixel((20+box[0], 30+box[1]), (255, 255, 254))
                self.assertEqual(self.compare(before, after), dict(refused, after=label))

    def test_probe_errors_do_not_become_ordinary_refusals(self):
        with self.display() as before, self.display() as after:
            for invalid in (before, self.desktop, None):
                with self.assertRaises(browser.BrowserFailure):
                    self.compare(before, invalid)
            after.putpixel((30, 470), (0, 0, 1))
            with patch.object(frames, '_patch_matches', side_effect=browser.BrowserFailure('screen-patch-limit')):
                with self.assertRaisesRegex(browser.BrowserFailure, '^screen-patch-limit$'):
                    self.compare(before, after)
            self.data['boxes'][0][1][0][0] = -1
            with self.assertRaisesRegex(browser.BrowserFailure, '^screen-patch-geometry$'):
                self.compare(before, after)

    def test_pair_reader_rejects_unexpected_or_contradictory_evidence(self):
        pair = {'before': 'matched', 'after': 'matched', 'position': 'same'}
        self.assertIsNone(frames.validate_display_pair(pair))
        for bad in (None, {}, dict(pair, x=42), dict(pair, before='duplicate'),
                    dict(pair, position='unverified'), dict(pair, position=True),
                    dict(pair, after='pointer', position='moved'),
                    dict(pair, after=['matched'], position='unverified'),
                    dict(pair, before='absent-end-heading', position='unverified'),
                    dict(pair, after='unexpected', position='unverified')):
            with self.assertRaises(browser.BrowserFailure):
                frames.validate_display_pair(bad)


if __name__ == '__main__':
    unittest.main()
