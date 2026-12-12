#!/usr/bin/env python3
"""GameCube textures: Nintendo LZ10 decompression, TPL archives, every TPL pixel format, and a tiny PNG encoder (no third-party packages).

The game's `.cms` / `.cmp` files are LZ10-compressed (header byte 0x10, 24-bit little-endian size) TPL archives; `window/*.tpl` are plain TPLs.
  decode_file(bytes) -> [Image]       (decompresses first when the data starts with 0x10)
  Image(width, height, rgba bytes).png() -> PNG file bytes (usable by Tk's PhotoImage(data=...))
"""
import struct
import sys
import zlib

TPL_MAGIC = 0x0020AF30


class TplError(Exception):
    pass


def lz10(data):
    if not data or data[0] != 0x10:
        raise TplError("not LZ10 data")
    size = data[1] | data[2] << 8 | data[3] << 16
    out = bytearray()
    i, n = 4, len(data)
    while len(out) < size and i < n:
        flags = data[i]
        i += 1
        for bit in range(8):
            if len(out) >= size or i >= n:
                break
            if flags & (0x80 >> bit):
                b1, b2 = data[i], data[i + 1]
                i += 2
                length, disp = (b1 >> 4) + 3, ((b1 & 15) << 8 | b2) + 1
                if disp > len(out):
                    raise TplError("bad LZ10 back-reference")
                for _ in range(length):
                    out.append(out[-disp])
            else:
                out.append(data[i])
                i += 1
    return bytes(out)


class Image:
    def __init__(self, width, height, rgba):
        self.width, self.height, self.rgba = width, height, rgba

    def resized(self, w, h):
        """Scaled copy: nearest-neighbour when enlarging, area average (alpha weighted) when shrinking."""
        sw, sh, px = self.width, self.height, self.rgba
        out = bytearray(w * h * 4)
        for y in range(h):
            y0, y1 = y * sh // h, max(y * sh // h + 1, (y + 1) * sh // h)
            for x in range(w):
                x0, x1 = x * sw // w, max(x * sw // w + 1, (x + 1) * sw // w)
                r = g = b = a = n = 0
                for yy in range(y0, y1):
                    row = (yy * sw) * 4
                    for xx in range(x0, x1):
                        o = row + xx * 4
                        al = px[o + 3]
                        r += px[o] * al
                        g += px[o + 1] * al
                        b += px[o + 2] * al
                        a += al
                        n += 1
                o = (y * w + x) * 4
                if a:
                    out[o], out[o + 1], out[o + 2], out[o + 3] = r // a, g // a, b // a, a // n
        return Image(w, h, bytes(out))

    def pasted(self, other, x, y, mirror=False):
        """Copy with `other` composited over it at (x, y) (alpha-blended); mirror flips `other` left-right first."""
        out = bytearray(self.rgba)
        for yy in range(other.height):
            for xx in range(other.width):
                sx = other.width - 1 - xx if mirror else xx
                s = (yy * other.width + sx) * 4
                al = other.rgba[s + 3]
                tx, ty = x + xx, y + yy
                if not al or not (0 <= tx < self.width and 0 <= ty < self.height):
                    continue
                d = (ty * self.width + tx) * 4
                for c in range(3):
                    out[d + c] = (other.rgba[s + c] * al + out[d + c] * (255 - al)) // 255
                out[d + 3] = max(out[d + 3], al)
        return Image(self.width, self.height, bytes(out))

    def greyed(self, level=0.6):
        """Grey, dimmed copy with the same transparency."""
        px = bytearray(self.rgba)
        for o in range(0, len(px), 4):
            px[o] = px[o + 1] = px[o + 2] = int((px[o] * 299 + px[o + 1] * 587 + px[o + 2] * 114) // 1000 * level) + 24
        return Image(self.width, self.height, bytes(px))

    def cropped(self, x, y, w, h):
        rows = [self.rgba[((y + r) * self.width + x) * 4:((y + r) * self.width + x + w) * 4] for r in range(h)]
        return Image(w, h, b"".join(rows))

    def png(self, scale=1):
        w, h, px = self.width, self.height, self.rgba
        if scale > 1:
            row = lambda y: b"".join(px[(y * w + x) * 4:(y * w + x) * 4 + 4] * scale for x in range(w))
            px = b"".join(row(y) * scale for y in range(h))
            w, h = w * scale, h * scale
        raw = b"".join(b"\0" + px[y * w * 4:(y + 1) * w * 4] for y in range(h))

        def chunk(tag, body):
            return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


# --- pixel conversions -------------------------------------------------------------------------------------------------------
def _565(v):
    r, g, b = v >> 11 & 31, v >> 5 & 63, v & 31
    return (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2, 255)


def _5a3(v):
    if v & 0x8000:
        r, g, b = v >> 10 & 31, v >> 5 & 31, v & 31
        return (r << 3 | r >> 2, g << 3 | g >> 2, b << 3 | b >> 2, 255)
    a, r, g, b = v >> 12 & 7, v >> 8 & 15, v >> 4 & 15, v & 15
    return (r * 17, g * 17, b * 17, a * 36 + (a >> 1))


def _ia8(v):
    return (v & 255, v & 255, v & 255, v >> 8)


def _tiles(width, height, bw, bh, put):
    """Walk the image tile by tile (bw x bh blocks); put(x, y, tile_index, pixel_in_tile)."""
    bx, by = (width + bw - 1) // bw, (height + bh - 1) // bh
    t = 0
    for ty in range(by):
        for tx in range(bx):
            for py in range(bh):
                for px in range(bw):
                    x, y = tx * bw + px, ty * bh + py
                    put(x, y, t, py * bw + px)
            t += 1


def decode_image(data, width, height, fmt, pal=None):
    """-> RGBA bytes for texture format `fmt` (TPL numbering). `pal` = list of RGBA tuples for the indexed formats."""
    out = bytearray(width * height * 4)

    def setp(x, y, c):
        if x < width and y < height:
            o = (y * width + x) * 4
            out[o:o + 4] = bytes(c)
    if fmt == 0:                                                  # I4
        def put(x, y, t, p):
            v = data[t * 32 + p // 2]
            v = (v >> 4 if p % 2 == 0 else v & 15) * 17
            setp(x, y, (v, v, v, v))
        _tiles(width, height, 8, 8, put)
    elif fmt == 1:                                                # I8
        _tiles(width, height, 8, 4, lambda x, y, t, p: setp(x, y, (lambda v: (v, v, v, v))(data[t * 32 + p])))
    elif fmt == 2:                                                # IA4
        _tiles(width, height, 8, 4, lambda x, y, t, p: setp(x, y, (lambda v: ((v & 15) * 17,) * 3 + ((v >> 4) * 17,))(data[t * 32 + p])))
    elif fmt == 3:                                                # IA8
        _tiles(width, height, 4, 4, lambda x, y, t, p: setp(x, y, _ia8(struct.unpack_from(">H", data, t * 32 + p * 2)[0])))
    elif fmt == 4:                                                # RGB565
        _tiles(width, height, 4, 4, lambda x, y, t, p: setp(x, y, _565(struct.unpack_from(">H", data, t * 32 + p * 2)[0])))
    elif fmt == 5:                                                # RGB5A3
        _tiles(width, height, 4, 4, lambda x, y, t, p: setp(x, y, _5a3(struct.unpack_from(">H", data, t * 32 + p * 2)[0])))
    elif fmt == 6:                                                # RGBA32: per tile 32 bytes of AR then 32 bytes of GB
        def put(x, y, t, p):
            o = t * 64
            a, r = data[o + p * 2], data[o + p * 2 + 1]
            g, b = data[o + 32 + p * 2], data[o + 32 + p * 2 + 1]
            setp(x, y, (r, g, b, a))
        _tiles(width, height, 4, 4, put)
    elif fmt in (8, 9, 10):                                       # C4, C8, C14X2
        if pal is None:
            raise TplError("indexed texture without a palette")
        if fmt == 8:
            def put(x, y, t, p):
                v = data[t * 32 + p // 2]
                setp(x, y, pal[v >> 4 if p % 2 == 0 else v & 15])
            _tiles(width, height, 8, 8, put)
        elif fmt == 9:
            _tiles(width, height, 8, 4, lambda x, y, t, p: setp(x, y, pal[data[t * 32 + p]]))
        else:
            _tiles(width, height, 4, 4, lambda x, y, t, p: setp(x, y, pal[struct.unpack_from(">H", data, t * 32 + p * 2)[0] & 0x3FFF]))
    elif fmt == 14:                                               # CMPR (S3TC/DXT1 in 8x8 tiles of four 4x4 blocks)
        bx, by = (width + 7) // 8, (height + 7) // 8
        o = 0
        for ty in range(by):
            for tx in range(bx):
                for sub in range(4):
                    c0, c1 = struct.unpack_from(">HH", data, o)
                    cols = [_565(c0), _565(c1)]
                    if c0 > c1:
                        cols += [tuple((2 * a + b) // 3 for a, b in zip(cols[0][:3], cols[1][:3])) + (255,),
                                 tuple((a + 2 * b) // 3 for a, b in zip(cols[0][:3], cols[1][:3])) + (255,)]
                    else:
                        cols += [tuple((a + b) // 2 for a, b in zip(cols[0][:3], cols[1][:3])) + (255,), (0, 0, 0, 0)]
                    for row in range(4):
                        bits = data[o + 4 + row]
                        for col in range(4):
                            setp(tx * 8 + (sub & 1) * 4 + col, ty * 8 + (sub >> 1) * 4 + row, cols[bits >> (6 - 2 * col) & 3])
                    o += 8
    else:
        raise TplError(f"texture format {fmt} is not supported")
    return bytes(out)


SIZE = {0: lambda w, h: (w + 7) // 8 * (h + 7) // 8 * 32, 1: lambda w, h: (w + 7) // 8 * ((h + 3) // 4) * 32,
        2: lambda w, h: (w + 7) // 8 * ((h + 3) // 4) * 32, 3: lambda w, h: (w + 3) // 4 * ((h + 3) // 4) * 32,
        4: lambda w, h: (w + 3) // 4 * ((h + 3) // 4) * 32, 5: lambda w, h: (w + 3) // 4 * ((h + 3) // 4) * 32,
        6: lambda w, h: (w + 3) // 4 * ((h + 3) // 4) * 64, 8: lambda w, h: (w + 7) // 8 * ((h + 7) // 8) * 32,
        9: lambda w, h: (w + 7) // 8 * ((h + 3) // 4) * 32, 10: lambda w, h: (w + 3) // 4 * ((h + 3) // 4) * 32,
        14: lambda w, h: (w + 7) // 8 * ((h + 7) // 8) * 32}


def parse_tpl(data):
    """-> list of dict(width, height, format, offset) for every image of a TPL archive."""
    if len(data) < 12 or struct.unpack_from(">I", data, 0)[0] != TPL_MAGIC:
        raise TplError("not a TPL file")
    count, table = struct.unpack_from(">II", data, 4)
    out = []
    for i in range(count):
        ih, ph = struct.unpack_from(">II", data, table + 8 * i)
        h, w, fmt, off = struct.unpack_from(">HHII", data, ih)
        pal = None
        if ph:
            n, _unp, pfmt, poff = struct.unpack_from(">HBBII", data, ph)[0], 0, struct.unpack_from(">I", data, ph + 4)[0], struct.unpack_from(">I", data, ph + 8)[0]
            raw = data[poff:poff + n * 2]
            conv = {0: _ia8, 1: _565, 2: _5a3}[pfmt]
            pal = [conv(struct.unpack_from(">H", raw, 2 * k)[0]) for k in range(n)]
        out.append(dict(width=w, height=h, format=fmt, offset=off, palette=pal))
    return out


def decode_tpl(data, pick=None):
    """Decode every image, or only those whose parsed header (dict with width/height/format) satisfies `pick`."""
    imgs = []
    for d in parse_tpl(data):
        if pick and not pick(d):
            continue
        need = SIZE.get(d["format"], lambda w, h: 0)(d["width"], d["height"])
        body = data[d["offset"]:d["offset"] + need]
        imgs.append(Image(d["width"], d["height"], decode_image(body, d["width"], d["height"], d["format"], d["palette"])))
    return imgs


def decode_file(data, pick=None):
    """Plain TPL or LZ10-compressed TPL -> [Image]."""
    if data[:1] == b"\x10":
        data = lz10(data)
    return decode_tpl(data, pick)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("usage: tpl.py FILE OUT_PREFIX   (writes OUT_PREFIX-N.png for every image)")
        sys.exit(1)
    raw = open(sys.argv[1], "rb").read()
    for i, im in enumerate(decode_file(raw)):
        open(f"{sys.argv[2]}-{i}.png", "wb").write(im.png())
        print(i, im.width, im.height)
