"""Exact identity of opaque RGB screenshots; preserve other supported PNGs by file identity."""
from functools import lru_cache
import hashlib
import struct
import zlib


MAX_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 3840 * 2160
PNG = b'\x89PNG\r\n\x1a\n'
DEPTHS = {0:(1,2,4,8,16), 2:(8,16), 3:(1,2,4,8), 4:(8,16), 6:(8,16)}
CHANNELS = {0:1, 2:3, 3:1, 4:2, 6:4}
ADAM7 = ((0,0,8,8),(4,0,8,8),(0,4,4,8),(2,0,4,4),(0,2,2,4),(1,0,2,2),(0,1,1,2))


def rgb_digest(image):
    if (len(image) < 45 or len(image) > MAX_BYTES or not image.startswith(PNG)
            or image[8:16] != b'\0\0\0\rIHDR'):
        raise ValueError('Invalid PNG screenshot header or file size')
    width, height, depth, color, comp, filter_type, interlace = struct.unpack_from('>IIBBBBB', image, 16)
    if (not width or not height or width*height > MAX_PIXELS or max(width,height)>32768
            or depth not in DEPTHS.get(color,()) or comp or filter_type or interlace not in (0,1)):
        raise ValueError('Invalid PNG dimensions or pixel format')
    sample_bits = depth*CHANNELS[color]
    passes=[]
    for x,y,dx,dy in (ADAM7 if interlace else ((0,0,1,1),)):
        if x<width and y<height:
            w,h=(width-x+dx-1)//dx,(height-y+dy-1)//dy
            passes.append((w,h,(w*sample_bits+7)//8))
    expected=sum(h*(stride+1) for _,h,stride in passes)
    decoder = zlib.decompressobj()
    raw = bytearray()
    pos = 8
    seen_end = False
    palette_size = 0
    transparency = in_data = data_finished = animated = False
    while pos+12 <= len(image):
        size = int.from_bytes(image[pos:pos+4], 'big')
        kind = image[pos+4:pos+8]
        end = pos+8+size
        if end+4 > len(image) or zlib.crc32(memoryview(image)[pos+4:end]) != int.from_bytes(image[end:end+4], 'big'):
            raise ValueError('Invalid PNG chunk size or checksum')
        if kind == b'IHDR' and pos != 8:
            raise ValueError('Unexpected second image header')
        if kind == b'PLTE':
            if (palette_size or in_data or transparency or color in (0,4) or not 0<size<=768
                    or size%3 or (color==3 and size//3>2**depth)):
                raise ValueError('Invalid PNG palette')
            palette_size=size//3
        elif kind == b'tRNS':
            valid = {0:size==2, 2:size==6, 3:0<size<=palette_size}.get(color,False)
            if transparency or in_data or not valid:
                raise ValueError('Invalid PNG transparency')
            transparency=True
        elif kind == b'acTL':
            if size != 8 or in_data or animated:
                raise ValueError('Invalid animation control')
            animated=True
        elif kind not in (b'IHDR',b'IDAT',b'IEND') and not (kind[0]&32):
            raise ValueError('Unsupported critical PNG chunk')
        if kind == b'IDAT':
            if data_finished or (color==3 and not palette_size):
                raise ValueError('Unexpected PNG image data or missing palette')
            in_data = True
            try:
                raw.extend(decoder.decompress(memoryview(image)[pos+8:end],expected-len(raw)+1))
            except zlib.error as exc:
                raise ValueError('Invalid compressed PNG data') from exc
            if len(raw)>expected or decoder.unconsumed_tail or decoder.unused_data:
                raise ValueError('PNG data exceeds declared dimensions')
        elif kind == b'IEND':
            seen_end = size == 0 and end+4 == len(image)
            break
        elif in_data:
            data_finished = True
        pos=end+4
    if not seen_end or not decoder.eof or len(raw) != expected:
        raise ValueError('Incomplete PNG image')
    # Keep other historical formats usable without asserting lossy RGB equivalence.
    canonical = not animated and not interlace and depth==8 and color in (2,6) and not transparency
    if not canonical:
        offset=0
        for w,h,stride in passes:
            end=offset+h*(stride+1)
            if any(mode>4 for mode in raw[offset:end:stride+1]):
                raise ValueError('Unknown PNG scanline filter')
            if color==3 and palette_size < 2**depth:
                mask=(1<<depth)-1
                for row in _unfilter(raw,offset,end,stride,1):
                    if any(((row[i*depth//8] >> (8-depth-i*depth%8)) & mask) >= palette_size for i in range(w)):
                        raise ValueError('PNG references missing palette entry')
            offset=end
        return 'file:'+hashlib.sha256(image).hexdigest()
    result = hashlib.sha256(struct.pack('>II',width,height))
    channels=CHANNELS[color]
    if any(mode>4 for mode in raw[::width*channels+1]):
        raise ValueError('Unknown PNG scanline filter')
    for row in _unfilter(raw,0,len(raw),width*channels,channels):
        if channels == 4:
            if row[3::4].count(255) != width:
                return 'file:'+hashlib.sha256(image).hexdigest()
            row=bytearray(row)
            del row[3::4]
        result.update(row)
    return result.hexdigest()


def _unfilter(raw, start, end, stride, bpp):
    above = bytes(stride)
    for start in range(start,end,stride+1):
        mode = raw[start]
        row = raw[start+1:start+1+stride]
        if mode == 1:
            for i in range(bpp,stride):
                row[i] = (row[i] + row[i-bpp]) & 255
        elif mode == 2:
            row = bytes((a+b)&255 for a,b in zip(row, above))
        elif mode in (3,4):
            for i in range(stride):
                left = row[i-bpp] if i>=bpp else 0
                up = above[i]
                if mode == 3:
                    predictor = (left+up)//2
                else:
                    corner = above[i-bpp] if i>=bpp else 0
                    a, b, c = abs(up-corner), abs(left-corner), abs(left+up-2*corner)
                    predictor = left if a<=b and a<=c else up if b<=c else corner
                row[i] = (row[i]+predictor)&255
        elif mode:
            raise ValueError('Unknown PNG scanline filter')
        yield row
        above = row


def checked_pixels(path, sha):
    st=path.stat()
    if st.st_size>MAX_BYTES:
        raise ValueError('PNG screenshot too large')
    return _checked_pixels(path,sha,(st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino))


@lru_cache(maxsize=512)
def _checked_pixels(path,sha,stamp):
    with path.open('rb') as stream:
        image=stream.read(MAX_BYTES+1)
    if hashlib.sha256(image).hexdigest()!=sha:
        raise ValueError('PNG bytes differ from recorded digest')
    return rgb_digest(image)
