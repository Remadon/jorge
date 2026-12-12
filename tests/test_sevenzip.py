"""Jorge's 7z unpacker (tools/sevenzip.py): archives made here by 7-Zip in the ways it can read must come out identical, other
methods must be refused before anything is written, and hand-built hostile or damaged archives must be rejected.
Run: python3 -I tests/test_sevenzip.py [dolphin-release.7z]      (the 7-Zip parts need the 7z program; the optional archive is
unpacked both ways and compared file by file)"""
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
(ROOT / "work").mkdir(exist_ok=True)
TMP = Path(tempfile.mkdtemp(prefix="sevenzip-test-", dir=ROOT / "work"))
import dolphin as D  # noqa: E402
import sevenzip as Z  # noqa: E402

SEVEN = shutil.which("7z") or shutil.which("7za")
COUNT = 0


def fresh():
    global COUNT
    COUNT += 1
    path = TMP / f"out{COUNT}"
    path.mkdir()
    return path


def tree(root):
    return {p.relative_to(root).as_posix(): (None if p.is_dir() else p.read_bytes()) for p in Path(root).rglob("*")}


def refused(kind, fn, *args, text=""):
    try:
        fn(*args)
    except kind as e:
        assert text in str(e), (text, str(e))
        return e
    raise AssertionError(f"{fn.__name__} should have raised {kind.__name__}: {args}")


# --- hand-built archives: stored data, plain table of contents ----------------------------------------------------------------
def number(n):
    return bytes([n]) if n < 0x80 else b"\xff" + struct.pack("<Q", n)


def build(files, attributes=None):
    """[(name, bytes)] -> a 7z archive holding them uncompressed in one block."""
    data = b"".join(body for _, body in files)
    n = len(files)
    streams = (b"\x06" + number(0) + number(1) + b"\x09" + number(len(data)) + b"\x00"
               + b"\x07\x0b" + number(1) + b"\x00" + number(1) + b"\x01\x00" + b"\x0c" + number(len(data)) + b"\x00"
               + b"\x08\x0d" + number(n) + b"\x09" + b"".join(number(len(b)) for _, b in files[:-1])
               + b"\x0a\x01" + b"".join(struct.pack("<I", zlib.crc32(b)) for _, b in files) + b"\x00" + b"\x00")
    names = b"\x00" + b"".join((name + "\0").encode("utf-16-le") for name, _ in files)
    attrs = b"\x01\x00" + b"".join(struct.pack("<I", a) for a in attributes or [0x20] * n)
    info = number(n) + b"\x11" + number(len(names)) + names + b"\x15" + number(len(attrs)) + attrs + b"\x00"
    head = b"\x01\x04" + streams + b"\x05" + info + b"\x00"
    tail = struct.pack("<QQI", len(data), len(head), zlib.crc32(head))
    return Z.SIGNATURE + b"\x00\x04" + struct.pack("<I", zlib.crc32(tail)) + tail + data + head


def archive(name, content):
    path = TMP / name
    path.write_bytes(content)
    return path


files = [("a.txt", b"alpha" * 40), ("sub/b.bin", os.urandom(200_000)), ("sub\\c", b"c")]
out = fresh()
assert Z.extract(archive("ok.7z", build(files)), out) == 3
assert tree(out) == {"a.txt": files[0][1], "sub": None, "sub/b.bin": files[1][1], "sub/c": b"c"}
refused(OSError, Z.extract, TMP / "ok.7z", out)                              # nothing already there is overwritten
assert tree(out)["a.txt"] == files[0][1]

for bad in ("../evil", "a/../../evil", "/tmp/evil", "\\evil", "C:evil", "a//b", "a/.", "dots.. /x", "name.", "tab\tname", ""):
    out = fresh()
    refused(Z.SevenZipError, Z.extract, archive("bad.7z", build([("good", b"1"), (bad, b"2")])), out)
    assert not list(out.iterdir()), bad
assert not (TMP / "evil").exists()
link = 0x8000 | (0o120777 << 16)
for attr in (link, 0x400):
    out = fresh()
    refused(Z.SevenZipError, Z.extract, archive("link.7z", build([("l", b"/etc/passwd")], [attr])), out, text="link")
    assert not list(out.iterdir())

whole = build(files)
for name, content, text in (("short.7z", whole[:-10], "cut short"), ("tiny.7z", whole[:20], "not a 7z"),
                            ("other.7z", b"PK\x03\x04" + bytes(100), "not a 7z"),
                            ("header.7z", whole[:-5] + bytes([whole[-5] ^ 1]) + whole[-4:], "damaged"),
                            ("data.7z", whole[:40] + bytes([whole[40] ^ 1]) + whole[41:], "came out damaged")):
    refused(Z.SevenZipError, Z.extract, archive(name, content), fresh(), text=text)
rng = random.Random(7)
for trial in range(1500):                                                    # nonsense never gets past the reader's own errors
    broken = bytearray(whole)
    at = len(whole) - rng.randrange(1, 150)
    broken[at] ^= 1 << rng.randrange(8)
    broken[28:32] = struct.pack("<I", zlib.crc32(bytes(broken[32 + struct.unpack("<Q", whole[12:20])[0]:])))
    broken[8:12] = struct.pack("<I", zlib.crc32(bytes(broken[12:32])))      # checksums repaired, so the parser sees it
    out = fresh()
    try:
        Z.extract(archive("fuzz.7z", bytes(broken)), out)
    except (Z.SevenZipError, OSError):
        pass
    shutil.rmtree(out)
print("hand-built archives OK: unpacked, unsafe names and links refused, damage noticed, 1500 mangled headers survived")

# --- archives made by 7-Zip ---------------------------------------------------------------------------------------------------
if SEVEN:
    src = TMP / "src"
    (src / "dir" / "deeper").mkdir(parents=True)
    (src / "empty-dir").mkdir()
    (src / "empty-file").touch()
    (src / "dir" / "näme ünïcode ☆").write_bytes(b"x")
    code = bytearray(os.urandom(300_000))
    for i in range(0, len(code) - 5, 11):
        code[i] = 0xE8                                                       # plenty of x86 CALLs for the branch filter
        code[i + 3:i + 5] = b"\x00\x00"
    (src / "dir" / "program.exe").write_bytes(bytes(code) + b"\xe8\x01")
    (src / "dir" / "deeper" / "big.txt").write_bytes(b"".join(b"line %d of many\n" % i for i in range(250_000)))
    (src / "dir" / "deeper" / "noise").write_bytes(os.urandom(2_500_000))
    for i in range(12):
        (src / "dir" / f"small{i}").write_bytes(os.urandom(i * 7) + b"tail")
    want = tree(src)

    def pack(name, *options):
        path = TMP / name
        subprocess.run([SEVEN, "a", "-bso0", "-bsp0", *options, str(path), "."], cwd=src, check=True)
        return path

    good = {"as it comes": [], "LZMA2 behind BCJ": ["-m0=BCJ", "-m1=LZMA2"], "LZMA": ["-m0=LZMA"], "stored": ["-mx=0"],
            "a block per file": ["-ms=off"], "several solid blocks": ["-ms=3f"], "BCJ in several blocks": ["-m0=BCJ", "-m1=LZMA2", "-ms=2f"],
            "plain table of contents": ["-mhc=off"], "small dictionary": ["-m0=LZMA2:d=16"]}
    for number_, (label, options) in enumerate(good.items()):
        path, out = pack(f"good{number_}.7z", *options), fresh()
        Z.extract(path, out)
        assert tree(out) == want, label
    print(f"7-Zip archives OK: {', '.join(good)}")
    other = {"PPMd": ["-m0=PPMd"], "BZip2": ["-m0=BZip2"], "Delta filter": ["-m0=Delta", "-m1=LZMA2"], "encrypted": ["-psecret"],
             "BCJ2": ["-m0=BCJ2", "-m1=LZMA2", "-m2=LZMA2", "-m3=LZMA2", "-mb0:1", "-mb0s1:2", "-mb0s2:3"],
             "LZMA behind BCJ": ["-m0=BCJ", "-m1=LZMA"]}
    for number_, (label, options) in enumerate(other.items()):
        path, out = pack(f"other{number_}.7z", *options), fresh()
        refused(Z.Unsupported, Z.extract, path, out)
        assert not list(out.iterdir()), label
    print(f"refused before writing anything: {', '.join(other)}")
else:
    print("7-Zip archives SKIPPED (no 7z program here)")

# --- how the Windows route uses it --------------------------------------------------------------------------------------------
asked = []
real_tar = D._unpack_with_tar
D._unpack_with_tar = lambda a, f: asked.append(a)
D.unpack_windows(TMP / "ok.7z", fresh())
assert not asked
refused(D.DolphinError, D.unpack_windows, TMP / "short.7z", fresh(), text="could not be unpacked")
assert not asked
if SEVEN:
    D.unpack_windows(TMP / "other0.7z", fresh())
    assert asked == [TMP / "other0.7z"]

    def no_tar(a, f):
        raise D.DolphinError("Windows could not unpack the archive (test)")

    D._unpack_with_tar = no_tar
    refused(D.DolphinError, D.unpack_windows, TMP / "other0.7z", fresh(), text="compression method")
D._unpack_with_tar = real_tar
print("Windows route OK: own reader first, Windows' tar.exe only for a method it lacks")

if len(sys.argv) > 1:
    assert SEVEN, "comparing needs the 7z program"
    theirs, ours = fresh(), fresh()
    subprocess.run([SEVEN, "x", "-bso0", "-bsp0", f"-o{theirs}", str(Path(sys.argv[1]).resolve())], check=True)
    n = Z.extract(sys.argv[1], ours)
    assert tree(ours) == tree(theirs)
    print(f"{Path(sys.argv[1]).name} OK: {n} files identical to 7-Zip's")
shutil.rmtree(TMP)
print("ALL 7Z TESTS PASSED")
