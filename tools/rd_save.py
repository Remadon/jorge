#!/usr/bin/env python3
"""Radiant Dawn's save file (FE10_US.dat): reading. Nothing here writes; rd_edit.py does the editing.

    rd_save.py FE10_US.dat                      the system block and the file slots
    rd_save.py FE10_US.dat SLOT                 that slot: chapter, gold, bonus EXP, the armies and their convoys
    rd_save.py FE10_US.dat SLOT units [ARMY]    every character with level, stats, weapon ranks, skills and items
    rd_save.py FE10_US.dat SLOT unit NAME       one character in full

Layout (writer 0x80248154, slot sections 0x8024bd18; checked against the author's save of 2025-08-09):
    0x00000  0x4000   system block   "FE10ASYS"  version 0x20061002
    0x04000  12 x 0x18000 file slots "FE10ADAT"  version 0x20060920 (unused slots are 0xFF)
    each block: CRC-32 at +0x18, computed over the whole block with that word zeroed
    slot +0x3C u32 flags, bit 0 = Path of Radiance data was imported; +0x60..+0x105F that imported block (see rd_import.py)
    slot +0x1060 on, tagged sections written back to back, no alignment:
      ITBL  four name lists (characters, classes, items, skills) and four AI lists; every id in the slot points into these
      BMST  +16 chapter byte, +17 phase, +18 u16 turn, +24 three u32 gold, +36 three f32 bonus EXP (Dawn Brigade, Crimea, Greil)
      MDST  map state          UNIP  254 character slots          SOKO  300 convoy items + 16 more
      FGPT  six u16 counters   "T  T", RELD, KZND, DEBUG
The unit record is written by 0x80121700; read_unit below follows it field for field. Characters with a support list in the game's
tables carry an extra block (points per partner), so a record cannot be read without the disc data.
"""
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

SYSTEM_SIZE, SLOT_SIZE, SLOTS = 0x4000, 0x18000, 12
CRC_AT, FLAGS_AT, IMPORT_AT, IMPORT_SIZE = 0x18, 0x3C, 0x60, 0x1000
SECTIONS = (b"ITBL", b"BMST", b"MDST", b"UNIP", b"SOKO", b"FGPT", b"T  T", b"RELD", b"KZND", b"DEBU")
FLAG_IMPORTED = 1
UNIT_SLOTS, UNIT_ITEMS, CONVOY, CONVOY_EXTRA = 254, 7, 300, 16
ITEM_EQUIPPED, ITEM_FORGED = 0x80, 0x20
STATS = "HP Str Mag Skl Spd Lck Def Res".split()
WEAPONS = "Sword Lance Axe Bow Knife Strike Fire Thunder Wind Light Dark Staff".split()
RANKS = ((331, "SS"), (251, "S"), (181, "A"), (121, "B"), (71, "C"), (31, "D"), (1, "E"))
ARMIES = {0: "yours, on the map", 1: "enemy", 2: "army 2", 3: "partner", 7: "set aside", 8: "Dawn Brigade, waiting",
          9: "Crimea, waiting", 10: "Greil Mercenaries, waiting"}
PARTIES = ("Dawn Brigade", "Crimea", "Greil Mercenaries")          # gold, bonus EXP and the three 100-item convoys, in this order


def rank_letter(exp):
    return next((letter for floor, letter in RANKS if exp >= floor), "-")


def checksum_ok(block):
    copy = bytearray(block)
    struct.pack_into(">I", copy, CRC_AT, 0)
    return zlib.crc32(bytes(copy)) == struct.unpack_from(">I", block, CRC_AT)[0]


def slot_bytes(data, index):
    return data[SYSTEM_SIZE + index * SLOT_SIZE:SYSTEM_SIZE + (index + 1) * SLOT_SIZE]


def read(data):
    """dict(system_ok, slots=[None for an unused one, else dict(index, ok, flags, imported, coins, characters, sections)])."""
    if len(data) != SYSTEM_SIZE + SLOTS * SLOT_SIZE or data[:8] != b"FE10ASYS":
        raise ValueError("not a Radiant Dawn save file (FE10_US.dat)")
    slots = []
    for i in range(SLOTS):
        s = slot_bytes(data, i)
        if s[:8] != b"FE10ADAT":
            slots.append(None)
            continue
        flags = struct.unpack_from(">I", s, FLAGS_AT)[0]
        coins, count = struct.unpack_from(">II", s, IMPORT_AT)
        found, at = {}, IMPORT_AT + IMPORT_SIZE
        for tag in SECTIONS:
            at = s.find(tag, at)
            if at < 0:
                break
            found[tag.decode()] = at
        slots.append(dict(index=i, ok=checksum_ok(s), flags=flags, imported=bool(flags & FLAG_IMPORTED), coins=coins,
                          characters=count, sections=found))
    return dict(system_ok=checksum_ok(data[:SYSTEM_SIZE]), slots=slots)


class Cursor:
    def __init__(self, data, at):
        self.b, self.at = data, at

    def take(self, n):
        if self.at + n > len(self.b):
            raise ValueError("ran past the end of the slot")
        v = self.b[self.at:self.at + n]
        self.at += n
        return v

    def u8(self):
        return self.take(1)[0]

    def u16(self):
        return struct.unpack(">H", self.take(2))[0]

    def u32(self):
        return struct.unpack(">I", self.take(4))[0]

    def text(self):
        end = self.b.index(b"\0", self.at)
        return self.take(end + 1 - self.at)[:-1].decode("cp932", "replace")

    def tag(self, name):
        if self.take(4) != name:
            raise ValueError(f"expected section {name.decode()} at {self.at - 4:#x}")


def read_item(c, names):
    """One item as the game writes it (0x80111d68): four zero bytes for none; else u16 id, u8 uses, u8 flags, and if forged a name + 8 bytes."""
    at = c.at
    if c.b[at:at + 4] == bytes(4):
        c.take(4)
        return None
    number, uses, flags = c.u16(), c.u8(), c.u8()
    forged = (c.text(), c.take(8)) if flags & ITEM_FORGED else None
    return dict(at=at, id=number, item=names["items"][number - 1], uses=uses, flags=flags, forged=forged)


def read_items(c, names, count):
    """(items, raw): `count` item slots as read_item gives them, and the bytes each slot takes (a forged item's are longer)."""
    items, raw = [], []
    for _ in range(count):
        at = c.at
        items.append(read_item(c, names))
        raw.append(bytes(c.b[at:c.at]))
    return items, raw


def read_unit(c, names, supports):
    """One of the 254 character slots, or None for an empty one. `at` offsets are within the slot."""
    at = c.at
    person = c.u16()
    if not person:
        return None
    u = dict(at=at, person=names["persons"][person - 1], job=names["classes"][c.u16() - 1], army=c.u8())
    u["links"] = list(c.take(3))                              # previous, next, carried: character slot + 1
    u["head_at"] = c.at                                       # +1 level, +2 experience, +3 laguz gauge, +5 / +6 map tile
    head = c.take(7)
    u.update(level=head[1], exp=head[2], gauge=head[3], pos=(head[5], head[6]), head=head)
    u["flags"] = c.take(8)
    u["status"] = c.take(4)
    u["hp_at"] = c.at
    u["hp"] = c.u8()
    c.take(2)
    u["gains_at"] = c.at
    u["gains"] = list(struct.unpack(">8b", c.take(8)))
    u["more_growth"] = list(c.take(8))                        # per-character additions to the growth rates (unit +289)
    u["skills_at"] = c.at
    u["skills"] = [(names["skills"][c.u16()], c.u8(), c.u8()) for _ in range(c.u8())]       # (skill, 0 own / 1 class / 2 added, bits)
    u["skill_raw"] = bytes(c.b[u["skills_at"] + 1:c.at])
    u["items_at"] = c.at
    u["items"], u["item_raw"] = read_items(c, names, UNIT_ITEMS)
    u["wexp_at"] = c.at
    u["wexp"] = list(struct.unpack(">12H", c.take(24)))
    u["record"] = c.take(14)
    if supports.get(u["person"]):
        c.take(14)                                            # 12 bytes of bits, u16 current partner
        u["support"] = list(c.take(c.u8()))                   # points with each partner of the character's list
        c.take(36)
    c.take(6)                                                 # two bytes, two u16
    c.take(22)                                                # orders (AI)
    c.take(4)
    c.take(5)
    u["end"] = c.at
    return u


def parse(data, index, tables):
    """Everything understood in one slot. `tables` is rd_data.Data()."""
    slot = read(data)["slots"][index]
    if slot is None:
        raise ValueError(f"slot {index} is unused")
    s, sections = slot_bytes(data, index), slot["sections"]
    c = Cursor(s, sections["ITBL"])
    c.tag(b"ITBL")
    names = {key: [c.text() for _ in range(c.u32())] for key in ("persons", "classes", "items", "skills")}
    for _ in range(4):
        for _ in range(c.u32()):
            c.text()
    c.tag(b"BMST")
    body = c.at
    chapter, phase, turn = s[body + 16], s[body + 17], struct.unpack_from(">H", s, body + 18)[0]
    gold = list(struct.unpack_from(">3I", s, body + 24))
    bonus = list(struct.unpack_from(">3f", s, body + 36))
    c = Cursor(s, sections["UNIP"])
    c.tag(b"UNIP")
    units = []
    for number in range(UNIT_SLOTS):
        u = read_unit(c, names, tables.supports)
        if u:
            u["slot"] = number
            units.append(u)
    c.tag(b"SOKO")                                            # reading every record to the exact byte is the check on the layout
    convoy_at = c.at
    convoy, convoy_raw = read_items(c, names, CONVOY)
    extra = [read_item(c, names) for _ in range(CONVOY_EXTRA)]
    c.tag(b"FGPT")
    counters = list(struct.unpack(">6H", c.take(12)))
    c.tag(b"T  T")
    return dict(slot=slot, names=names, chapter=chapter, phase=phase, turn=turn, gold=gold, bonus=bonus, gold_at=body + 24,
                bonus_at=body + 36, units=units, convoys=[convoy[0:100], convoy[100:200], convoy[200:300]], extra=extra, counters=counters,
                convoy_at=convoy_at, convoy_raw=convoy_raw)


# --- command line ----------------------------------------------------------------------------------------------------------------
def _item(tables, it):
    text = f"{tables.items.get(it['item'], it['item'])} ({it['uses']})"
    if it["forged"]:
        text += f" forged as {it['forged'][0]}"
    return text + (" [equipped]" if it["flags"] & ITEM_EQUIPPED else "")


def _unit(tables, u, full=False):
    import rd_data
    p, job = tables.persons[u["person"]], tables.classes[u["job"]]
    values = rd_data.stats(tables, u["person"], u["job"], u["gains"])
    ranks = " ".join(f"{WEAPONS[i]} {rank_letter(v)}" for i, v in enumerate(u["wexp"]) if v)
    out = [f"{p['name']:<14} {job['name']:<18} Lv {u['level']:>2} exp {u['exp']:>2}  HP {u['hp']:>2}/{values[0]:<2} "
           + " ".join(f"{n} {v}" for n, v in zip(STATS[1:], values[1:]))]
    if full:
        out.append(f"    id {u['person']} / {u['job']}, slot {u['slot']}, {ARMIES.get(u['army'], u['army'])}"
                   + (f", tile {u['pos'][0]}, {u['pos'][1]}" if u["pos"] != (0, 0) else "") + (f", gauge {u['gauge']}" if u["gauge"] else ""))
        out.append(f"    weapons: {ranks or 'none'}")
        import rd_edit
        out.append(f"    skills (capacity {rd_edit.capacity_used(tables, u)} of {rd_edit.capacity_max(tables, u)}): "
                   + ", ".join(tables.skills.get(k, k) for k, _, _ in u["skills"]))
        out.append("    items: " + (", ".join(_item(tables, i) for i in u["items"] if i) or "none"))
    return "\n".join(out)


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    data = Path(argv[0]).read_bytes()
    got = read(data)
    if len(argv) == 1:
        print(f"system block: checksum {'ok' if got['system_ok'] else 'BAD'}")
        for i, s in enumerate(got["slots"]):
            if s is None:
                print(f"slot {i:2}: unused")
                continue
            extra = f"imported {s['characters']} Path of Radiance characters and {s['coins']} coins" if s["imported"] else "no Path of Radiance import"
            print(f"slot {i:2}: checksum {'ok' if s['ok'] else 'BAD'}, flags {s['flags']:#x}, {extra}")
        return 0
    import rd_data
    tables = rd_data.Data()
    got = parse(data, int(argv[1]), tables)
    what = argv[2] if len(argv) > 2 else ""
    if what == "units":
        for army in sorted({u["army"] for u in got["units"]}):
            if len(argv) > 3 and army != int(argv[3]):
                continue
            print(f"--- {ARMIES.get(army, army)} (army {army})")
            for u in got["units"]:
                if u["army"] == army:
                    print(_unit(tables, u))
        return 0
    if what == "unit":
        want = " ".join(argv[3:]).lower()
        found = [u for u in got["units"] if want in (u["person"].lower(), tables.persons[u["person"]]["name"].lower())]
        if not found:
            print(f"no character called {want!r} in this slot", file=sys.stderr)
            return 1
        print("\n".join(_unit(tables, u, full=True) for u in found))
        return 0
    chapter = tables.chapters.get(got["chapter"], {})
    print(f"chapter: {chapter.get('title', got['chapter'])}   turn {got['turn']}, phase {got['phase']}")
    for i, party in enumerate(PARTIES):
        stored = [it for it in got["convoys"][i] if it]
        print(f"{party:<18} gold {got['gold'][i]:>7}   bonus EXP {got['bonus'][i]:>9.1f}   convoy {len(stored)} items")
        if stored:
            print("    " + ", ".join(_item(tables, it) for it in stored))
    for army in sorted({u["army"] for u in got["units"]}):
        members = [tables.persons[u["person"]]["name"] for u in got["units"] if u["army"] == army]
        shown = ", ".join(members) if army != 1 else ""
        print(f"{ARMIES.get(army, army)}: {len(members)}" + (f"  ({shown})" if shown else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
