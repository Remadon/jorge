#!/usr/bin/env python3
"""Map unit placement lists (disc/files/zmap/bmapXX/dispos.cmp), as the game's loader reads them (0x80107874 splits a group, 0x80107b54 reads one
entry). Used to see who a chapter puts on the map and how it treats characters the army already has.

    dispos.py MAP [MAP...]        e.g. dispos.py bmap02
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gci  # noqa: E402
import tpl  # noqa: E402


def pack_files(data):
    """{name: bytes} of a 'pack' archive."""
    assert data[:4] == b"pack"
    n = struct.unpack_from(">H", data, 4)[0]
    out = {}
    for i in range(n):
        _, name, off, size = struct.unpack_from(">4I", data, 8 + 16 * i)
        out[data[name:data.index(b"\0", name)].decode("cp932", "replace")] = data[off:off + size]
    return out


def groups(blob):
    """{group name: [entry dicts]} of one placement file (an archive with a symbol per group)."""
    size, rel, nrel, nsym = struct.unpack_from(">4I", blob, 0)
    table = 0x20 + rel + 4 * nrel
    strings = table + 8 * nsym

    def text(v):
        if not v:
            return None
        o = v + 0x20
        return blob[o:blob.index(b"\0", o)].decode("cp932", "replace")

    out = {}
    for i in range(nsym):
        value, name = struct.unpack_from(">II", blob, table + 8 * i)
        gname = blob[strings + name:blob.index(b"\0", strings + name)].decode("ascii", "replace")
        p = value + 0x20
        count, kind = blob[p], blob[p + 1]
        p += 2
        if kind == 2:
            pass
        elif kind == 3:
            p += 2 + 4
        elif kind == 4:
            p += 2
        p = (p + 3) & ~3
        entries = []
        for _ in range(count):
            s = list(struct.unpack_from(">16I", blob, p))      # 3 + 8 + 5 string pointers
            p += 64
            raw = blob[p:p + 12]
            p += 12
            s2 = struct.unpack_from(">4I", blob, p)
            p += 16
            tail = blob[p:p + 16]
            p += 16
            p = (p + 3) & ~3
            entries.append(dict(pid=text(s[0]), jid=text(s[1]), third=text(s[2]), items=[text(x) for x in s[3:11] if x],
                                skills=[text(x) for x in s[11:16] if x], small=list(raw), x2=[text(x) for x in s2 if x],
                                level=tail[0], x=tail[2], y=tail[3], flags=tail[6], force=tail[5], tail=list(tail)))
        out[gname] = (kind, entries)
    return out


def load(mapname):
    raw = gci.game_file(f"zmap/{mapname}/dispos.cmp")
    if raw is None:
        raise FileNotFoundError(f"no placement file for {mapname}")
    return {name: groups(blob) for name, blob in pack_files(tpl.lz10(raw)).items()}


if __name__ == "__main__":
    for m in sys.argv[1:]:
        for fname, gs in load(m).items():
            for gname, (kind, entries) in gs.items():
                print(f"{m} {fname} {gname} (kind {kind}): {len(entries)}")
                for e in entries[:40]:
                    print("   ", e["pid"], e["jid"], "force", e["force"], "flags", hex(e["flags"]), "pos", (e["x"], e["y"]), "lv", e["level"], e["tail"])
