"""Validate and re-encode one bounded synthetic popup screenshot in memory."""
import io
import struct
import zlib
from PIL import Image, UnidentifiedImageError

SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_BYTES = 8 * 1024 * 1024
ANCILLARY = {b'cHRM', b'gAMA', b'iCCP', b'sBIT', b'sRGB', b'pHYs',
             b'tEXt', b'zTXt', b'iTXt', b'eXIf', b'tIME', b'bKGD'}


def sanitize(png_bytes, width, height):
    if (type(width) is not int or type(height) is not int or not 180 <= width <= 800
            or not 80 <= height <= 900 or type(png_bytes) is not bytes
            or not 0 < len(png_bytes) <= MAX_BYTES or not png_bytes.startswith(SIGNATURE)):
        raise ValueError('image bounds')
    offset, kinds, seen, ended_idat, compressed, channels = 8, [], set(), False, bytearray(), None
    while offset < len(png_bytes):
        if offset + 12 > len(png_bytes):
            raise ValueError('truncated chunk')
        size = struct.unpack_from('>I', png_bytes, offset)[0]
        if size > MAX_BYTES or offset + size + 12 > len(png_bytes):
            raise ValueError('chunk bounds')
        kind = png_bytes[offset + 4:offset + 8]
        data = png_bytes[offset + 8:offset + 8 + size]
        crc = struct.unpack_from('>I', png_bytes, offset + 8 + size)[0]
        if zlib.crc32(kind + data) & 0xffffffff != crc:
            raise ValueError('chunk crc')
        if not kinds and kind != b'IHDR':
            raise ValueError('header')
        if kind == b'IHDR':
            if kinds or size != 13 or struct.unpack('>IIBBBBB', data) != (width, height, 8, 2, 0, 0, 0) and \
                    struct.unpack('>IIBBBBB', data) != (width, height, 8, 6, 0, 0, 0):
                raise ValueError('format')
            channels = 3 if data[9] == 2 else 4
        elif kind == b'IDAT':
            if ended_idat:
                raise ValueError('fragmented data')
            compressed.extend(data)
        elif kind == b'IEND':
            if size or b'IDAT' not in seen or offset + 12 != len(png_bytes):
                raise ValueError('end')
        elif kind not in ANCILLARY:
            raise ValueError('unsupported chunk')
        if b'IDAT' in seen and kind != b'IDAT':
            ended_idat = True
        kinds.append(kind)
        seen.add(kind)
        offset += size + 12
        if kind == b'IEND':
            break
    if not kinds or kinds[-1] != b'IEND' or offset != len(png_bytes):
        raise ValueError('incomplete')
    try:
        inflater = zlib.decompressobj()
        expected = height * (1 + width * channels)
        raw = inflater.decompress(compressed, expected + 1)
        if len(raw) != expected or not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
            raise ValueError('invalid compressed data')
        with Image.open(io.BytesIO(png_bytes)) as image:
            if image.format != 'PNG' or image.size != (width, height) or image.mode not in ('RGB', 'RGBA'):
                raise ValueError('decoded format')
            image.load()
            if image.mode == 'RGBA':
                background = Image.new('RGB', image.size, 'white')
                background.paste(image, mask=image.getchannel('A'))
                image = background
            else:
                image = image.copy()
            if all(low == high for low, high in image.getextrema()):
                raise ValueError('blank')
            image.info.clear()
            output = io.BytesIO()
            image.save(output, format='PNG', optimize=False, compress_level=9)
            result = output.getvalue()
    except (OSError, zlib.error, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError('invalid image') from error
    if len(result) > MAX_BYTES:
        raise ValueError('encoded bounds')
    return result
