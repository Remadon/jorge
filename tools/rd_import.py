#!/usr/bin/env python3
"""What Radiant Dawn takes from a finished Path of Radiance save, rebuilt from Radiant Dawn's own program (USA Rev 1, RFEE01).

    rd_import.py FE9.gci [SLOT]        print the imported data for the finished-game slot (or SLOT, e.g. 0xa000)

Read from the code, not yet compared with an import made by the game itself.

How the game does it:
  * when you start a new file it looks for a finished Path of Radiance save (chapter byte 32) on the GameCube card in Slot A,
    and only then asks whether to load it (process "E_FmInherit", 0x801959a0);
  * 0x8026c1d0 builds a block of up to 4096 bytes: u32 coin count, u32 unit count, then 36 bytes per unit:
        0 FE9 person id, 1 class id, 2 level (+20 for a promoted class), 3 capped-stat bits HP..Res, 4..11 the eight stats,
        12..19 weapon rank letters (sword lance axe bow fire thunder wind staff), 20..27 support partners, 28..35 their rank 0..3
  * the block is stored in the Radiant Dawn save (slot +0x60), and flag bit 0 of the u32 at slot +0x3C says it is there;
  * when the new file is made (0x8026d0f8) you get that many Coins, and each support pair sets its Path of Radiance conversation flags;
  * when a character is created (0x8011d580): level 40 and up -> HP +5 and +2 to each other capped stat; weapon rank C/B/A/S -> +40/80/120/160
    weapon experience. Sothe is handled separately and that branch is not worked out here.

It uses FE10's own copy of Path of Radiance's tables (files/FE8Data.bin on the Radiant Dawn disc).
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gci  # noqa: E402

DISC = ROOT / "disc10" / "DATA"
STATS = "HP Str Mag Skl Spd Lck Def Res".split()
WEAPONS = "Sword Lance Axe Bow Fire Thunder Wind Staff".split()
NAME_TABLE, PEOPLE = 0x803922E8, 71          # main.dol: {FE9 name, FE10 name or 0} by FE9 person id
COIN_ENTRY = 0x00BB0100                      # item 187 (Coin), one use, no flags: the only form the import counts
RECORD = 36
CHAPTER_CLEARED = 32


class Archive:
    def __init__(self, data):
        self.b = data
        size, rel, nrel, nsym = struct.unpack_from(">4I", data, 0)
        table = 0x20 + rel + 4 * nrel
        strings = table + 8 * nsym
        self.symbols = {}
        for i in range(nsym):
            value, name = struct.unpack_from(">II", data, table + 8 * i)
            self.symbols[self._cstr(strings + name)] = value + 0x20

    def _cstr(self, o):
        return self.b[o:self.b.index(b"\0", o)].decode("cp932", "replace")

    def u32(self, o):
        return struct.unpack_from(">I", self.b, o)[0]

    def text(self, o):
        v = self.u32(o)
        return self._cstr(v + 0x20) if v else None


def name_table():
    """[(FE9 name, FE10 name)] indexed by FE9 person id (entry 0 is empty)."""
    dol = (DISC / "sys" / "main.dol").read_bytes()
    offs, addrs, sizes = (struct.unpack_from(">18I", dol, o) for o in (0, 0x48, 0x90))

    def at(a):
        return next(o + a - v for o, v, s in zip(offs, addrs, sizes) if s and v <= a < v + s)

    def text(a):
        return dol[at(a):dol.index(b"\0", at(a))].decode("ascii") if a else None

    out = []
    for i in range(PEOPLE):
        first, second = struct.unpack_from(">II", dol, at(NAME_TABLE + 8 * i))
        out.append((text(first), text(second) or text(first)))
    return out


def tables():
    """(persons {id: 8 personal base stats}, classes {id: (promoted, bases, caps)}, supports {FE9 name: [(partner or None, thresholds)]})."""
    a = Archive((DISC / "files" / "FE8Data.bin").read_bytes())
    o = a.symbols["PersonData8"]
    persons = {i + 1: list(struct.unpack_from(">8b", a.b, o + 4 + 84 * i + 57)) for i in range(min(a.u32(o), PEOPLE))}
    o = a.symbols["JobData8"]
    classes = {}
    for i in range(a.u32(o)):
        r = o + 4 + 100 * i
        skills = [a.text(r + 24 + 4 * k) for k in range(5)]
        classes[i + 1] = ("SI8_HIGHER" in skills, list(struct.unpack_from(">8b", a.b, r + 68)), list(struct.unpack_from(">8b", a.b, r + 76)))
    supports = {}
    o = a.symbols["RelianceData8"]
    count, o = a.u32(o), o + 4
    for _ in range(count):
        owner, n = a.text(o), a.u32(o + 4)
        o += 8
        entries = [((a.text(o + 8 * k) or "")[4:] or None, tuple(a.b[o + 8 * k + 4:o + 8 * k + 7])) for k in range(n)]
        supports[(owner or "")[4:]] = entries
        o += 8 * n
    return persons, classes, supports


def finished_slot(card):
    """Slot offset of the newest finished-game save on a .gci, or None."""
    d = card[gci.GCI_HDR:]
    roles = gci.slot_roles(d)
    done = [b for b, _ in gci.SLOTS if roles.get(b) == "save" and d[b + 0x64] == CHAPTER_CLEARED]
    return max(done, key=lambda b: gci.u32(d, b + 0x48)) if done else None


def build(card, base):
    """The import of one Path of Radiance slot: dict(coins, units=[dict(...)], block=bytes as Radiant Dawn stores it)."""
    size = dict(gci.SLOTS)[base]
    slot = card[gci.GCI_HDR + base:gci.GCI_HDR + base + size]
    sec, units = gci.parse_sections(slot)
    persons, classes, supports = tables()
    names = name_table()
    coins, records = 0, []
    for _, at in units:
        r = slot[at:at + gci.UNIT_BYTES]
        person, job = struct.unpack_from(">HH", r, 0)
        coins += sum(struct.unpack_from(">I", r, 58 + 4 * k)[0] == COIN_ENTRY for k in range(8))
        rec = bytearray(RECORD)
        rec[0], rec[1], rec[2] = person & 0xFF, job & 0xFF, r[9]
        rec[4:12] = r[26:34]
        rec[12:20] = r[90:98]
        rec[28:36] = r[112:120]
        records.append(rec)
    convoy = sec["SOKO"][1]
    coins += sum(struct.unpack_from(">I", slot, convoy + 4 * k)[0] == COIN_ENTRY for k in range(gci.CONVOY_SLOTS))
    for rec in records:
        promoted, base_stats, caps = classes.get(rec[1], (False, [0] * 8, [0] * 8))
        own = persons.get(rec[0], [0] * 8)
        rec[2] = (rec[2] + (20 if promoted else 0)) & 0xFF
        for i in range(8):                       # luck takes no class base (0x8026ca0c leaves it out)
            rec[4 + i] = (rec[4 + i] + own[i] + (0 if i == 5 else base_stats[i])) & 0xFF
            value = struct.unpack("b", bytes(rec[4 + i:5 + i]))[0]
            if value >= caps[i]:
                rec[3] |= 1 << i
        for k in range(8):
            e = rec[12 + k]
            rec[12 + k] = ord("S" if e >= 251 else "A" if e >= 181 else "B" if e >= 121 else "C" if e >= 71 else
                              "D" if e >= 31 else "E" if e >= 1 else "-")
    ids = {first: i for i, (first, _) in enumerate(names) if first}
    for owner, entries in supports.items():
        rec = next((x for x in records if x[0] and x[0] == ids.get(owner, 0)), None)
        if rec is None:
            continue
        for k, (partner, thresholds) in enumerate(entries[:8]):
            number = ids.get(partner, 0)
            counter = rec[28 + k]
            rec[20 + k] = number
            rec[28 + k] = sum(counter > t for t in thresholds) if number else 0
    block = struct.pack(">II", coins, len(records)) + b"".join(bytes(x) for x in records)
    out = []
    for rec in records:
        if not 0 < rec[0] < PEOPLE:
            continue
        first, later = names[rec[0]]
        stats = list(struct.unpack(">8b", bytes(rec[4:12])))
        bonus = [((5 if i == 0 else 2) if rec[2] >= 40 and rec[3] >> i & 1 else 0) for i in range(8)]
        ranks = {WEAPONS[k]: chr(rec[12 + k]) for k in range(8) if chr(rec[12 + k]) in "CBAS"}
        pairs = {names[rec[20 + k]][0]: "-CBA"[rec[28 + k]] for k in range(8) if rec[20 + k] and rec[28 + k]}
        found = next(i for i, (_, other) in enumerate(names) if other == later) == rec[0]       # 0x8026d02c takes the first match
        out.append(dict(fe9=first, fe10=later, level=rec[2], stats=stats, capped=[STATS[i] for i in range(8) if rec[3] >> i & 1],
                        bonus=bonus, ranks=ranks, supports=pairs, sothe=first == "SOTHE", found=found))
    return dict(coins=coins, units=out, block=block)


def main(argv):
    if len(argv) not in (1, 2):
        print(__doc__)
        return 2
    card = Path(argv[0]).read_bytes()
    base = int(argv[1], 0) if len(argv) == 2 else finished_slot(card)
    if base is None:
        print("no finished game on this card (Radiant Dawn would not offer the import)", file=sys.stderr)
        return 1
    got = build(card, base)
    print(f"slot {base:#x}: {got['coins']} coins, {len(got['units'])} characters, block {len(got['block'])} bytes")
    for u in got["units"]:
        if not u["found"]:
            print(f"  {u['fe9']:<14} level {u['level']:>2}  never looked up: Radiant Dawn has no such character")
            continue
        parts = []
        gains = [f"{STATS[i]} +{v}" for i, v in enumerate(u["bonus"]) if v]
        if u["sothe"]:
            parts.append("handled separately (not worked out)")
        elif gains:
            parts.append(", ".join(gains))
        if u["ranks"]:
            parts.append("ranks " + " ".join(f"{w} {r}" for w, r in u["ranks"].items()))
        if u["supports"]:
            parts.append("supports " + " ".join(f"{p} {r}" for p, r in u["supports"].items()))
        print(f"  {u['fe10']:<14} level {u['level']:>2}  " + ("  |  ".join(parts) or "nothing"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
