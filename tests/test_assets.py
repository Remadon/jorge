"""Texture decoding and game pictures. Run: python3 -I tests/test_assets.py   (needs disc/files)"""
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import assets  # noqa: E402
import tpl  # noqa: E402

# 1. LZ10: literals, a back-reference, and the size header
raw = bytes([0x10, 7, 0, 0, 0b00010000, ord("a"), ord("b"), ord("c"), 0x00, 0x02, ord("d")])   # a b c [copy len 3 disp 3] d
assert tpl.lz10(raw) == b"abcabcd", tpl.lz10(raw)
try:
    tpl.lz10(b"\x11\0\0\0")
    raise AssertionError("only LZ10 is accepted")
except tpl.TplError:
    pass

# 2. pixel formats on tiny synthetic tiles
red565 = struct.pack(">H", 0xF800) * 16
assert tpl.decode_image(red565, 4, 4, 4)[:4] == bytes([255, 0, 0, 255])
a3_opaque = struct.pack(">H", 0x8000 | (31 << 10)) * 16
assert tpl.decode_image(a3_opaque, 4, 4, 5)[:4] == bytes([255, 0, 0, 255])
a3_clear = struct.pack(">H", 0x0000) * 16
assert tpl.decode_image(a3_clear, 4, 4, 5)[3] == 0
i8 = bytes(range(32))
px = tpl.decode_image(i8, 8, 4, 1)
assert px[:4] == bytes([0, 0, 0, 0]) and px[4 * 7:4 * 7 + 4] == bytes([7, 7, 7, 7]) and px[(8 * 1) * 4:(8 * 1) * 4 + 4] == bytes([8, 8, 8, 8])
pal = [(10, 20, 30, 255), (40, 50, 60, 255)] + [(0, 0, 0, 0)] * 254
c8 = bytes([1] * 32)
assert tpl.decode_image(c8, 8, 4, 9, pal)[:4] == bytes([40, 50, 60, 255])
c4 = bytes([0x10] * 32)                                                   # 8x8 tile of 4-bit indices 1,0,1,0 ...
assert tpl.decode_image(c4, 8, 8, 8, pal)[:8] == bytes([40, 50, 60, 255, 10, 20, 30, 255])
rgba = bytes(range(64))
assert tpl.decode_image(rgba, 4, 4, 6)[:4] == bytes([1, 32 + 0, 32 + 1, 0])           # pixel 0: A=0 R=1 G=32 B=33
cmpr = struct.pack(">HHBBBB", 0xF800, 0x001F, 0b00011011, 0, 0, 0) + bytes(8) * 3     # first 4x4 block: red/blue and row 0 = indices 0,1,2,3
blk = tpl.decode_image(cmpr, 8, 8, 14)
assert [tuple(blk[k * 4:k * 4 + 4]) for k in range(4)] == [(255, 0, 0, 255), (0, 0, 255, 255), (170, 0, 85, 255), (85, 0, 170, 255)]
try:
    tpl.decode_image(b"", 4, 4, 99)
    raise AssertionError("unknown formats are refused")
except tpl.TplError:
    pass
print("texture formats OK: I4/C4, I8/C8, RGB565, RGB5A3, RGBA32, CMPR, LZ10")

# 3. PNG writer
im = tpl.Image(3, 2, bytes([255, 0, 0, 255] * 6))
png = im.png()
assert png[:8] == b"\x89PNG\r\n\x1a\n"
off, idat = 8, b""
while off < len(png):
    n, tag = struct.unpack_from(">I4s", png, off)
    body = png[off + 8:off + 8 + n]
    assert struct.unpack_from(">I", png, off + 8 + n)[0] == zlib.crc32(tag + body) & 0xFFFFFFFF
    if tag == b"IHDR":
        assert struct.unpack(">II", body[:8]) == (3, 2)
    if tag == b"IDAT":
        idat += body
    off += 12 + n
assert len(zlib.decompress(idat)) == 2 * (1 + 3 * 4)
big = im.resized(6, 4)
assert (big.width, big.height) == (6, 4) and big.rgba[:4] == bytes([255, 0, 0, 255])
sm = tpl.Image(2, 2, bytes([0, 0, 0, 255, 255, 255, 255, 255] * 2)).resized(1, 1)
assert sm.rgba[:3] == bytes([127, 127, 127]) or sm.rgba[0] in (127, 128)
over = tpl.Image(2, 1, bytes(8)).pasted(tpl.Image(1, 1, bytes([9, 8, 7, 255])), 1, 0)
assert over.rgba[4:8] == bytes([9, 8, 7, 255]) and over.rgba[:4] == bytes(4)
print("PNG writer, scaling and compositing OK")

# 4. the real game pictures
root = ROOT / "disc" / "files"
a = assets.Assets(lambda p: (root / p).read_bytes() if (root / p).exists() else None)
ic = a.item_icon(0)
assert (ic.width, ic.height) == (24, 24) and any(ic.rgba[3::4]), "Iron Sword has an icon"
assert a.item_icon(1).rgba != ic.rgba and a.item_icon(188) is not None and a.item_icon(189) is None and a.item_icon(-1) is None
fe = a.fe
assert all(fe[assets.ITEM_BASE + assets.ITEM_SIZE * k + assets.ITEM_ICON_BYTE] == k for k in range(187)), "an item's icon number is its index (items 1-187)"
sk = a.skill_icon(76, 42)
assert (sk.width, sk.height) == (32, 32) and any(sk.rgba[3::4])
assert a.face_name(1) == "IKE" and a.face_name(4) == "MIST" and a.face_name(0) is None and a.face_name(341) is None
n = sum(1 for pid in range(1, 341) if a.portrait(pid))
assert n >= 330, n
p = a.portrait(1)
assert (p.width, p.height) == (64, 64) and sum(1 for x in p.rgba[3::4] if x == 255) > 2000
jorge = a.large_portrait("ANTIQUE")
assert (jorge.width, jorge.height) == (232, 296)
base = a.images("Face/L_ANTIQUE.cms")[0]
pos = a._face_positions()["L_ANTIQUE"]
assert pos == (87, 96, 108, 96, 96, 119), pos
changed = sum(1 for i in range(0, len(base.rgba), 4) if base.rgba[i:i + 4] != jorge.rgba[i:i + 4])
assert changed > 600, "eyes and mouth were put back"
assert a.large_portrait("NOSUCHFACE") is None
print(f"game pictures OK: item/skill icons, {n} of 340 portraits, Jorge's large portrait with eyes and mouth in place")
print("ALL ASSET TESTS PASSED")
