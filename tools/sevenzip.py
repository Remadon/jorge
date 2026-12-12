#!/usr/bin/env python3
"""A small 7z unpacker, standard library only, for the Dolphin release Jorge fetches on Windows (the tar.exe that Windows 10
ships cannot decompress it).

It reads what that release uses and little more: LZMA2, LZMA or stored data, optionally behind the x86 branch filter (BCJ),
solid blocks, and a compressed header. Anything else raises Unsupported before a single file is written. Every CRC-32 the
archive carries is checked, names that would leave the target folder are refused, and nothing that already exists is
overwritten.

    extract(archive, folder)      unpack into `folder`, which should be new and empty
"""
import lzma
import os
import stat
import struct
import zlib
from pathlib import Path

SIGNATURE = b"7z\xbc\xaf\x27\x1c"
COPY, LZMA1, LZMA2, BCJ_X86 = b"\x00", b"\x03\x01\x01", b"\x21", b"\x03\x03\x01\x03"
MAX_TOTAL = 1_000_000_000                     # unpacked bytes; Dolphin's release is under 80 million
MAX_HEADER = 16_000_000
MAX_FILES = 100_000

# property numbers of the format
END, HEADER, PACK_INFO, UNPACK_INFO, SUBSTREAMS, SIZE, CRC, FOLDER = 0x00, 0x01, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B
UNPACK_SIZES, STREAM_COUNTS, EMPTY_STREAM, EMPTY_FILE, ANTI, NAMES = 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11
MAIN_STREAMS, FILES_INFO, ATTRIBUTES, ENCODED_HEADER, ARCHIVE_PROPERTIES = 0x04, 0x05, 0x15, 0x17, 0x02


class SevenZipError(Exception):
    pass


class Unsupported(SevenZipError):
    """A sound archive that uses something this reader does not know. Nothing has been written when this is raised."""


def _damaged(what="the archive is damaged"):
    raise SevenZipError(what)


class _Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        if n < 0 or self.at + n > len(self.data):
            _damaged("the archive's header ends too early")
        self.at += n
        return self.data[self.at - n:self.at]

    def byte(self):
        return self.take(1)[0]

    def u32(self):
        return struct.unpack("<I", self.take(4))[0]

    def number(self):
        """7z's variable-length integer: the leading one bits of the first byte count the bytes that follow."""
        first, value, mask = self.byte(), 0, 0x80
        for i in range(8):
            if not first & mask:
                return value | (first & (mask - 1)) << (8 * i)
            value |= self.byte() << (8 * i)
            mask >>= 1
        return value

    def count(self, limit=MAX_FILES):
        n = self.number()
        if n > limit:
            _damaged("the archive lists more entries than this reader accepts")
        return n

    def expect(self, kind):
        got = self.byte()
        if got != kind:
            raise Unsupported(f"unexpected part {got:#x} in the archive's header")

    def bits(self, n):
        packed = self.take((n + 7) // 8)
        return [bool(packed[i // 8] & (0x80 >> i % 8)) for i in range(n)]

    def defined(self, n):
        return [True] * n if self.byte() else self.bits(n)

    def digests(self, n):
        return [self.u32() if there else None for there in self.defined(n)]


def _folder(r):
    """One compressed block: its coders, in the order the data passes through them while being unpacked."""
    coders = []
    for _ in range(r.count(8)):
        flags = r.byte()
        method = r.take(flags & 0x0F)
        if flags & 0x10 and (r.number(), r.number()) != (1, 1):
            raise Unsupported(f"coder {method.hex()} with several streams")
        coders.append((method, r.take(r.number()) if flags & 0x20 else b""))
    if not coders:
        _damaged()
    feeds = {}                                  # coder whose output is used -> coder that reads it
    for _ in range(len(coders) - 1):
        reader, writer = r.number(), r.number()
        feeds[writer] = reader
    starts = set(range(len(coders))) - set(feeds.values())
    if len(starts) != 1:
        _damaged()
    order = [starts.pop()]
    while order[-1] in feeds and len(order) <= len(coders):
        order.append(feeds[order[-1]])
    if sorted(order) != list(range(len(coders))):
        _damaged()
    return dict(coders=coders, order=order, size=0, crc=None, subs=[])


def _streams(r):
    pos, packed, folders, split = 0, [], [], False
    while (kind := r.byte()) != END:
        if kind == PACK_INFO:
            pos, n = r.number(), r.count()
            while (part := r.byte()) != END:
                if part == SIZE:
                    packed = [r.number() for _ in range(n)]
                elif part == CRC:
                    r.digests(n)
                else:
                    raise Unsupported(f"unexpected part {part:#x} in the archive's header")
        elif kind == UNPACK_INFO:
            r.expect(FOLDER)
            n = r.count()
            if r.byte():
                raise Unsupported("block descriptions kept outside the header")
            folders = [_folder(r) for _ in range(n)]
            r.expect(UNPACK_SIZES)
            for folder in folders:
                sizes = [r.number() for _ in folder["coders"]]
                folder["size"] = sizes[folder["order"][-1]]
            part = r.byte()
            if part == CRC:
                for folder, crc in zip(folders, r.digests(n)):
                    folder["crc"] = crc
                part = r.byte()
            if part != END:
                raise Unsupported(f"unexpected part {part:#x} in the archive's header")
        elif kind == SUBSTREAMS:
            split = True
            counts, part = [1] * len(folders), r.byte()
            if part == STREAM_COUNTS:
                counts, part = [r.count() for _ in folders], r.byte()
            lengths = []
            for folder, n in zip(folders, counts):
                if n > 1 and part != SIZE:
                    _damaged()
                first = [r.number() for _ in range(n - 1)] if part == SIZE else []
                if sum(first) > folder["size"]:
                    _damaged()
                lengths.append(first + [folder["size"] - sum(first)] if n else [])
            if part == SIZE:
                part = r.byte()
            known = [n == 1 and f["crc"] is not None for f, n in zip(folders, counts)]      # not repeated further down
            missing = sum(n for n, k in zip(counts, known) if not k)
            crcs = [None] * missing
            if part == CRC:
                crcs, part = r.digests(missing), r.byte()
            if part != END:
                raise Unsupported(f"unexpected part {part:#x} in the archive's header")
            crcs = iter(crcs)
            for folder, sizes, k in zip(folders, lengths, known):
                folder["subs"] = [(size, folder["crc"] if k else next(crcs)) for size in sizes]
        else:
            raise Unsupported(f"unexpected part {kind:#x} in the archive's header")
    if not split:
        for folder in folders:
            folder["subs"] = [(folder["size"], folder["crc"])]
    if len(packed) != len(folders):
        raise Unsupported("a block made of several packed streams")
    at = 32 + pos                               # packed data is counted from the end of the 32-byte signature header
    for folder, size in zip(folders, packed):
        folder["at"], folder["packed"] = at, size
        at += size
    return folders


def _filters(folder):
    """The folder's coders as a filter chain for lzma's raw format, or None for stored data."""
    (method, props), *rest = [folder["coders"][i] for i in folder["order"]]
    if method == COPY and not rest:
        return None
    if method == LZMA2 and len(props) == 1 and props[0] <= 40:
        p = props[0]
        main = dict(id=lzma.FILTER_LZMA2, dict_size=0xFFFFFFFF if p == 40 else (2 | p & 1) << (p // 2 + 11))
    elif method == LZMA1 and len(props) == 5 and props[0] < 225 and not rest:     # liblzma mishandles LZMA1 behind a filter
        pb, packed = divmod(props[0], 45)
        lp, lc = divmod(packed, 9)
        main = dict(id=lzma.FILTER_LZMA1, dict_size=struct.unpack("<I", props[1:])[0], lc=lc, lp=lp, pb=pb)
    else:
        raise Unsupported(f"compression method {method.hex()}")
    chain = [main]
    for method, props in rest:
        if method != BCJ_X86 or props:
            raise Unsupported(f"filter {method.hex()}")
        chain.insert(0, dict(id=lzma.FILTER_X86))         # lzma wants them in the order they were applied when packing
    return chain


def _unpack(f, folder):
    """The folder's unpacked bytes, a piece at a time."""
    filters = _filters(folder)
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters) if filters else None
    f.seek(folder["at"])
    unread, wanted = folder["packed"], folder["size"]
    while wanted:
        data = b""
        if decoder is None or decoder.needs_input:
            data = f.read(min(unread, 1 << 16))
            unread -= len(data)
            if not data:
                _damaged("the archive's data ends too early")
        piece = decoder.decompress(data, max_length=min(wanted, 1 << 20)) if decoder else data[:wanted]
        wanted -= len(piece)
        if wanted and decoder and decoder.eof:
            _damaged("the archive's data ends too early")
        if piece:
            yield piece


def _read_header(f):
    """The archive's table of contents, unpacked if it was stored compressed."""
    start = f.read(32)
    if len(start) < 32 or start[:6] != SIGNATURE:
        _damaged("not a 7z archive")
    check, offset, size, crc = struct.unpack("<IQQI", start[8:32])
    if zlib.crc32(start[12:32]) != check:
        _damaged()
    if not 0 < size <= MAX_HEADER or 32 + offset + size > os.fstat(f.fileno()).st_size:
        _damaged("the archive is cut short or damaged")
    f.seek(32 + offset)
    head = f.read(size)
    if zlib.crc32(head) != crc:
        _damaged()
    if head[0] == ENCODED_HEADER:
        folders = _streams(_Reader(head[1:]))
        if len(folders) != 1 or folders[0]["size"] > MAX_HEADER:
            raise Unsupported("a table of contents packed in an unusual way")
        head = b"".join(_unpack(f, folders[0]))
        if folders[0]["crc"] is not None and zlib.crc32(head) != folders[0]["crc"]:
            _damaged()
    return head


def _parts(name):
    """A stored name -> its path components, refusing anything that is not a plain path below the target folder."""
    parts = name.replace("\\", "/").split("/")
    for part in parts:
        if part in ("", ".", "..") or part[-1] in " ." or ":" in part or any(ord(c) < 32 for c in part):
            raise SevenZipError(f"the archive holds an unsafe file name: {name!r}")
    return parts


def _files(r):
    """FilesInfo -> [(path components, is a folder, has data)]."""
    n = r.count()
    names, empty, empty_file, anti, attributes = [], [False] * n, [], [], [0] * n
    while (kind := r.number()) != END:
        body = _Reader(r.take(r.number()))
        if kind == EMPTY_STREAM:
            empty = body.bits(n)
        elif kind == EMPTY_FILE:
            empty_file = body.bits(sum(empty))
        elif kind == ANTI:
            anti = body.bits(sum(empty))
        elif kind == NAMES:
            if body.byte():
                raise Unsupported("file names kept outside the header")
            names = body.data[1:].decode("utf-16-le").split("\0")[:-1]
        elif kind == ATTRIBUTES:
            there = body.defined(n)
            if body.byte():
                raise Unsupported("file attributes kept outside the header")
            attributes = [body.u32() if t else 0 for t in there]
    if len(names) != n:
        _damaged()
    if any(anti):
        raise Unsupported("entries that delete files")
    found, blank = [], 0
    for name, no_data, attr in zip(names, empty, attributes):
        if attr & 0x400 or attr & 0x8000 and stat.S_ISLNK(attr >> 16):
            raise SevenZipError(f"the archive holds a link, which is not unpacked: {name!r}")
        folder = False
        if no_data:
            folder = not (empty_file and empty_file[blank])
            blank += 1
        found.append((_parts(name), folder, not no_data))
    return found


def _contents(f):
    r = _Reader(_read_header(f))
    if r.byte() != HEADER:
        raise Unsupported("a table of contents of an unknown kind")
    folders, entries = [], []
    while (kind := r.byte()) != END:
        if kind == ARCHIVE_PROPERTIES:
            while r.byte() != END:
                r.take(r.number())
        elif kind == MAIN_STREAMS:
            folders = _streams(r)
        elif kind == FILES_INFO:
            entries = _files(r)
        else:
            raise Unsupported(f"unexpected part {kind:#x} in the archive's header")
    return folders, entries


def extract(archive, folder):
    """Unpack `archive` into `folder`. Returns the number of files written."""
    target = Path(folder)
    try:
        with open(archive, "rb") as f:
            folders, entries = _contents(f)
            slots = [sub for block in folders for sub in block["subs"]]
            with_data = [parts for parts, _, data in entries if data]
            if len(slots) != len(with_data):
                _damaged()
            if sum(block["size"] for block in folders) > MAX_TOTAL:
                _damaged("the archive unpacks to more than this reader accepts")
            for block in folders:
                _filters(block)                                      # an unknown method is found before anything is written
            for parts, is_folder, has_data in entries:
                path = target.joinpath(*parts)
                if is_folder:
                    path.mkdir(parents=True, exist_ok=True)
                elif not has_data:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    open(path, "xb").close()
            names = iter(with_data)
            for block in folders:
                pieces, rest = _unpack(f, block), memoryview(b"")
                for size, crc in block["subs"]:
                    path = target.joinpath(*next(names))
                    path.parent.mkdir(parents=True, exist_ok=True)
                    got = 0
                    with open(path, "xb") as out:
                        while size:
                            if not rest:
                                rest = memoryview(next(pieces))
                            part, rest = rest[:size], rest[size:]
                            out.write(part)
                            got = zlib.crc32(part, got)
                            size -= len(part)
                    if crc is not None and got != crc:
                        _damaged(f"{path.name} came out damaged")
    except (lzma.LZMAError, ValueError, IndexError, struct.error) as e:      # nonsense in the header or the packed data
        raise SevenZipError(f"the archive is damaged ({e})")
    return sum(not is_folder for _, is_folder, _ in entries)
