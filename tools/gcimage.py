#!/usr/bin/env python3
"""Decode the banner (96x32 C8) and 3 icons (32x32 C8) of a GameCube GCI into a PNG sheet.

Layout verified for Fire Emblem: Path of Radiance (GFEE): banner pixels 0x0000-0x0BFF,
banner palette 0x0C00-0x0DFF, icon frames 0xE00 + n*0x400, shared icon palette 0x1A00-0x1BFF.
Usage: gcimage.py FILE.gci OUT.png
"""
import struct
import sys
import zlib


def rgb5a3(v):
    if v & 0x8000:
        r, g, b = (v >> 10) & 31, (v >> 5) & 31, v & 31
        return (r << 3 | r >> 2, g << 3 | g >> 2, b << 3 | b >> 2, 255)
    a, r, g, b = (v >> 12) & 7, (v >> 8) & 15, (v >> 4) & 15, v & 15
    return (r * 17, g * 17, b * 17, a * 255 // 7)


def palette(d, off):
    return [rgb5a3(struct.unpack_from(">H", d, off + 2 * i)[0]) for i in range(256)]


def decode_c8(pix, pal, w, h):
    out = [[(0, 0, 0, 0)] * w for _ in range(h)]
    p = 0
    for ty in range(0, h, 4):
        for tx in range(0, w, 8):
            for y in range(4):
                for x in range(8):
                    out[ty + y][tx + x] = pal[pix[p]]
                    p += 1
    return out


def write_png(path, img):
    h, w = len(img), len(img[0])
    raw = b"".join(b"\x00" + bytes(c for px in row for c in px) for row in img)

    def chunk(t, data):
        c = struct.pack(">I", len(data)) + t + data
        return c + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def main():
    d = open(sys.argv[1], "rb").read()[0x40:]
    banner = decode_c8(d[0:0xC00], palette(d, 0xC00), 96, 32)
    ipal = palette(d, 0x1A00)
    icons = [decode_c8(d[0xE00 + 0x400 * i:0xE00 + 0x400 * (i + 1)], ipal, 32, 32) for i in range(3)]
    S, W = 3, 96 * 3 + 2 * 16
    sheet = [[(40, 40, 48, 255)] * W for _ in range(32 * S + 8 + 32 * S)]

    def blit(img, ox, oy):
        for y, row in enumerate(img):
            for x, px in enumerate(row):
                a = px[3] / 255
                for sy in range(S):
                    for sx in range(S):
                        bg = sheet[oy + y * S + sy][ox + x * S + sx]
                        sheet[oy + y * S + sy][ox + x * S + sx] = tuple(int(px[i] * a + bg[i] * (1 - a)) for i in range(3)) + (255,)

    blit(banner, 0, 0)
    for i, ic in enumerate(icons):
        blit(ic, i * (32 * S + 16), 32 * S + 8)
    write_png(sys.argv[2], sheet)
    print("wrote", sys.argv[2], f"{W}x{len(sheet)}")


if __name__ == "__main__":
    main()
