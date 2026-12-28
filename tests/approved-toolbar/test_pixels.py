"""In-memory synthetic PNG controls."""
import io
import struct
import unittest
from unittest.mock import patch
import zlib
from PIL import Image, PngImagePlugin
import browser
import frames
import pixels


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


def initial():
    rows, busy = frames.expected('changed', 'initial')
    measured = []
    for (tag, key, text), top in zip(rows, (12, 46, 80, 134, 144, 200, 239, 317.5)):
        height = 44 if tag == 'button' else 24 if text else 0
        box = [int(n*64) for n in (18, top, 334, top+height)]
        lines = [[int(n*64) for n in (40, top+4, 176, top+20)]] if text else []
        measured.append([tag, key, text, box, lines, True, 'rgb(0, 0, 0)', 'rgb(255, 255, 255)', True, True])
    return {'ready': True, 'focused': True, 'hover': False, 'active': '', 'epoch': 1,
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
        raw = initial()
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

    def compare(self, before, after):
        encoded = io.BytesIO()
        self.action.save(encoded, 'PNG')
        with patch.object(frames, 'private_screen', side_effect=AssertionError):
            return frames.compare_display_pair(encoded.getvalue(), self.data, 'dark', before, after)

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
