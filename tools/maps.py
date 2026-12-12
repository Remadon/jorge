#!/usr/bin/env python3
"""Battle maps for the map view: the tile grid of zmap/<map>/map.cmp, with the game's terrain names and the tile heights.

    maps.py [MAP]            print a map as text (default bmap01)

Format (read from the disc, checked against where units stand in real saves):
  * map.cmp is LZ10 over a 'pack' archive; map.bin inside it is a symbol archive like FE8Data.bin;
  * `mapcapacity` starts with u16 width, u16 height;
  * `panelindex` is width x height u16, row by row (tile x + width * y), each an index into `uniquepanel`;
  * `uniquepanel` entries are 12 bytes: four s16 corner heights (more negative = higher up) and a pointer to the terrain's name;
  * the names are Japanese keys into FE8Data's `TerrainData` table (12 bytes: key, English message id, movement data).
A save names the map it was made on in the BMST section (body +500), so a suspend picks its own map.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispos  # noqa: E402
import gci  # noqa: E402
import tpl  # noqa: E402

SAVE_MAP_OFF = 500          # BMST body: name of the map folder, NUL terminated
UNSET = "未設定"             # tiles outside the map


class MapError(Exception):
    pass


def archive_symbols(b):
    """{symbol name: file offset} of a symbol archive (FE8Data.bin, map.bin)."""
    _, rel, nrel, nsym = struct.unpack_from(">4I", b, 0)
    table = 0x20 + rel + 4 * nrel
    strings = table + 8 * nsym
    out = {}
    for i in range(nsym):
        value, name = struct.unpack_from(">II", b, table + 8 * i)
        out[b[strings + name:b.index(b"\0", strings + name)].decode("cp932", "replace")] = value + 0x20
    return out


def _text(b, off):
    return b[off:b.index(b"\0", off)].decode("cp932", "replace")


def _messages(prefix):
    """{key: English text} of common.m for keys starting with `prefix` (the keys may be Japanese)."""
    b = gci.game_file("Mess/common.m")
    if b is None:
        return {}
    count, table = gci.u32(b, 12), b.find(b"BMI_EX\0")
    out = {}
    for i in range(count):
        value, name = struct.unpack_from(">II", b, table - 8 * count + 8 * i)
        key = _text(b, table + name)
        if key.startswith(prefix):
            out[key] = b[value + 0x20:b.index(b"\0", value + 0x20)].decode("utf-8", "replace")
    return out


def terrain_table():
    """{Japanese terrain key: (English name, 15 movement costs, one per movement type; 0xFF = cannot enter)}"""
    b = gci.game_file("FE8Data.bin")
    if b is None:
        return {}
    english = _messages("MT_")
    out, o = {}, archive_symbols(b)["TerrainData"] + 4
    while True:
        key, msg, data = struct.unpack_from(">3I", b, o)
        if not (0 < key < len(b) - 0x20 and 0 < msg < len(b) - 0x20 and _text(b, msg + 0x20).startswith("MT_")):
            return out
        out[_text(b, key + 0x20)] = (english.get(_text(b, msg + 0x20), _text(b, key + 0x20)), bytes(b[data + 0x20 + 8:data + 0x20 + 23]))
        o += 12


class Map:
    def __init__(self, folder, width, height, cells):
        self.folder, self.width, self.height = folder, width, height
        self.cells = cells                        # row by row: (English terrain name or None outside the map, movement costs, height)

    def at(self, x, y):
        return self.cells[x + self.width * y]

    def inside(self, x, y):
        return 0 <= x < self.width and 0 <= y < self.height

    def passable(self, x, y, move_type):
        """True if a class with this movement type (class record +66) can stand on tile x, y."""
        name, costs, _ = self.at(x, y)
        return name is not None and move_type < len(costs) and costs[move_type] != 0xFF

    def bounds(self):
        """(x0, y0, x1, y1), inclusive, of the tiles that belong to the map."""
        used = [(i % self.width, i // self.width) for i, c in enumerate(self.cells) if c[0] is not None]
        xs, ys = [x for x, _ in used], [y for _, y in used]
        return min(xs), min(ys), max(xs), max(ys)


def load(folder):
    if not folder or not folder.replace("_", "").isalnum():
        raise MapError("this save does not name a battle map")
    raw = gci.game_file(f"zmap/{folder}/map.cmp")
    if raw is None:
        raise MapError(f"the game files hold no map called {folder}")
    b = dispos.pack_files(tpl.lz10(raw))["map.bin"]
    sym = archive_symbols(b)
    width, height = struct.unpack_from(">HH", b, sym["mapcapacity"])
    names = terrain_table()
    panels = {}

    def panel(i):
        if i not in panels:
            *corners, name = struct.unpack_from(">4hI", b, sym["uniquepanel"] + 12 * i)
            key = _text(b, name + 0x20)
            english, costs = names.get(key, (None, b"")) if key != UNSET else (None, b"")
            panels[i] = (english, costs, -sum(corners) / 4)
        return panels[i]

    cells = [panel(i) for i in struct.unpack_from(f">{width * height}H", b, sym["panelindex"])]
    return Map(folder, width, height, cells)


def name_in_slot(slot_bytes, sections):
    """The map folder a save slot names (BMST body +500)."""
    o = sections["BMST"][1] + SAVE_MAP_OFF
    return bytes(slot_bytes[o:o + 16]).split(b"\0")[0].decode("ascii", "replace")


def turn_in_slot(slot_bytes, sections):
    """(turn number, army whose phase it is) from BMST body +18 (u16) and +17."""
    o = sections["BMST"][1]
    return struct.unpack_from(">H", slot_bytes, o + 18)[0], slot_bytes[o + 17]


def main(argv):
    m = load(argv[0] if argv else "bmap01")
    x0, y0, x1, y1 = m.bounds()
    letters = {}
    for y in range(y0, y1 + 1):
        row = ""
        for x in range(x0, x1 + 1):
            name = m.at(x, y)[0]
            row += " " if name is None else letters.setdefault(name, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"[len(letters)])
        print(f"{y:3d} {row}")
    print(", ".join(f"{v} = {k}" for k, v in letters.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
