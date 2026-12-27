"""In-memory synthetic PNG controls."""
import io
import struct
import unittest
import zlib
from PIL import Image, PngImagePlugin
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


if __name__ == '__main__':
    unittest.main()
