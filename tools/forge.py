#!/usr/bin/env python3
"""The Base forge of Fire Emblem: Path of Radiance, from the game's own data and code (see NOTES.md "Forge").

  What the forge offers   shop/shopitem_{n,h,m}.bin, symbol FSHOP_ITEMS_C<chapter>: 5 weapon types (sword lance axe bow magic) x 9 variants
                          (Iron Slim Steel Silver Throw Fire Thunder Wind Light), each slot an item id or empty. The file is picked by difficulty.
  Strength                four levels, Might -5..5, Hit -5..5, Crit -3..3, Weight -5..5 (the limits the forge screen sets up at 0x80134024):
                          Might + n (min 1), Hit + 5n (min 1), Crit + 3n (min 0), Weight - n (min 1)   (item getters 0x8001d37c..0x8001d500)
  Price                   price per use x uses, plus 2.5 x sum over the changed values of  uses x price per use x |(B + d)^2 - B^2| / B^2
                          (0x8001c284, single precision), with B = Might, Hit, Crit + 10 or 23 - Weight and d = n, 5n, 3n or n
  Storage                 the FWEP save section: 48 entries of 24 bytes: +0 u8 in use, +1 name (NUL terminated), +16 four signed levels
                          (Might Hit Crit Weight), +20 RGBA colour. An item points at its entry with the low 6 bits of its flag byte (entry + 1).

  forge.py list GAME                      what the forge offers
  forge.py price GAME WEAPON M H C W      stats and price of one forged weapon (levels, e.g. 5 5 3 5)
  forge.py show SAVE [SLOT]               forged weapons stored in a save
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import economy as E  # noqa: E402
import gci  # noqa: E402

TYPES = ("Sword", "Lance", "Axe", "Bow", "Magic")
VARIANTS = ("Iron", "Slim", "Steel", "Silver", "Throw", "Fire", "Thunder", "Wind", "Light")
STATS = ("Might", "Hit", "Crit", "Weight")
LEVEL_MIN, LEVEL_MAX = (-5, -5, -3, -5), (5, 5, 3, 5)
STEP = (1, 5, 3, -1)                       # what one level adds to Might, Hit, Crit, Weight
DIFFICULTIES = (("n", "Normal list"), ("h", "Hard list"), ("m", "Maniac list"))    # the game's own file names shopitem_n / _h / _m
CHAPTERS = 32
ENTRIES, ENTRY = 48, 24
NAME_MAX = 14
DEFAULT_COLOR = (0x80, 0x80, 0x80)


class ForgeError(Exception):
    """A request the forge can never honour. Not overridable."""


# --- what the forge offers --------------------------------------------------------------------------------------------------------
def _archive_symbols(b):
    _size, relo, nrel, nsym = struct.unpack_from(">4I", b, 0)
    table = relo + 0x20 + 4 * nrel
    names = table + 8 * nsym
    out = {}
    for i in range(nsym):
        v, n = struct.unpack_from(">II", b, table + 8 * i)
        e = b.find(b"\0", names + n)
        out[b[names + n:e].decode("latin1")] = v + 0x20
    return out


def load_lists(items):
    """{(difficulty letter, chapter): [[item id or None] * 9] * 5} from the three shop files; {} when they are not available."""
    by = {it["internal"]: it["id"] for it in items}
    out = {}
    for diff, _label in DIFFICULTIES:
        b = gci.game_file(f"shop/shopitem_{diff}.bin")
        if b is None:
            continue
        syms = _archive_symbols(b)
        for ch in range(CHAPTERS):
            o = syms.get(f"FSHOP_ITEMS_C{ch:02d}")
            if o is None:
                continue
            rows = []
            for t in range(5):
                row = []
                for v in range(9):
                    ptr = struct.unpack_from(">I", b, o + (t * 9 + v) * 8)[0]
                    name = ""
                    if ptr:
                        s = ptr + 0x20
                        name = b[s:b.find(b"\0", s)].decode("latin1")
                    row.append(by.get(name[4:]) if name.startswith("IID_") else None)
                rows.append(row)
            out[(diff, ch)] = rows
    return out


def offered(lists, difficulty=None, chapter=None):
    """{type index: [(variant index, item id)]} offered for the chosen difficulty/chapter (None = any: everything the forge ever offers)."""
    out = {t: {} for t in range(5)}
    for (diff, ch), rows in lists.items():
        if (difficulty is None or diff == difficulty) and (chapter is None or ch == chapter):
            for t, row in enumerate(rows):
                for v, iid in enumerate(row):
                    if iid:
                        out[t][v] = iid
    return {t: sorted(d.items()) for t, d in out.items()}


def first_chapter(lists, item_id, difficulty=None):
    hits = [ch for (diff, ch), rows in lists.items() if (difficulty is None or diff == difficulty) and any(item_id in r for r in rows)]
    return min(hits) if hits else None


# --- rules --------------------------------------------------------------------------------------------------------------------------
def check_levels(levels):
    levels = tuple(int(x) for x in levels)
    if len(levels) != 4:
        raise ForgeError("give four levels: Might, Hit, Crit, Weight")
    for name, n, lo, hi in zip(STATS, levels, LEVEL_MIN, LEVEL_MAX):
        if not lo <= n <= hi:
            raise ForgeError(f"{name} level {n} is outside the forge's range {lo} to {hi}")
    return levels


def stats(item, levels):
    """(might, hit, crit, weight) of `item` forged with `levels`, with the game's floors."""
    m, h, c, w = levels
    return (max(1, item["might"] + m), max(1, item["hit"] + 5 * h), max(0, item["crit"] + 3 * c), max(1, item["weight"] - w))


def _f32(x):
    return struct.unpack(">f", struct.pack(">f", x))[0]


def strength_cost(item, levels, uses=None):
    """The extra price of the four levels (0x8001c284), computed in single precision like the game."""
    uses = item["max_uses"] if uses is None else uses
    m, h, c, w = levels
    price = _f32(item["price"])
    total = 0.0
    for base, delta in ((item["might"], m), (item["hit"], 5 * h), (item["crit"] + 10, 3 * c), (23 - item["weight"], w)):
        if delta == 0:
            continue
        sq = _f32(_f32(base) * _f32(base))
        if sq == 0:
            raise ForgeError(f"{item['name']} has no base value to forge from")
        unit = _f32(price / sq)
        moved = _f32(base + delta)
        diff = _f32(abs(_f32(moved * moved - sq)))
        total = _f32(_f32(uses) * _f32(diff * unit) + total)
    return int(_f32(total * 2.5))


def price(item, levels, uses=None):
    """(base price, strength cost, total)."""
    uses = item["max_uses"] if uses is None else uses
    base = item["price"] * uses
    extra = strength_cost(item, levels, uses)
    return base, extra, base + extra


# --- the FWEP table in a save -------------------------------------------------------------------------------------------------------
def entry_offset(sv, k):
    return gci.GCI_HDR + sv.base + sv.sec["FWEP"][1] + ENTRY * k


def read_entry(sv, k):
    """dict(index, used, name, levels, color) of forged-weapon entry k (0-based)."""
    o = entry_offset(sv, k)
    b = bytes(sv.raw[o:o + ENTRY])
    name = b[1:16].split(b"\0")[0].decode("cp932", "replace")
    return dict(index=k, used=bool(b[0]), name=name, levels=struct.unpack_from(">4b", b, 16), color=tuple(b[20:23]))


def entry_for_flags(sv, flags):
    """The forged entry an item's flag byte points at, or None for an ordinary item."""
    k = (flags & 0x3F) - 1
    if not 0 <= k < ENTRIES:
        return None
    e = read_entry(sv, k)
    return e if e["used"] else None


def references(sv):
    """{entry index: [holders]} for every item (units and convoy) that points at a forged entry."""
    out = {}
    import units as U
    for pid in sv.rec:
        for iid, _uses, flags in U.read_inventory(sv, pid):
            if iid and flags & 0x3F:
                out.setdefault((flags & 0x3F) - 1, []).append((sv.pid_label(pid), iid))
    for _i, iid, _uses, flags in E.read_convoy(sv):
        if flags & 0x3F:
            out.setdefault((flags & 0x3F) - 1, []).append(("convoy", iid))
    return out


def free_entry(sv):
    refs = references(sv)
    for k in range(ENTRIES):
        if not read_entry(sv, k)["used"] and k not in refs:
            return k
    for k in range(ENTRIES):
        if k not in refs:
            return k
    return None


def plan_forge(sv, game, item_id, levels, name="", color=DEFAULT_COLOR, pay=True):
    """Make a forged weapon and put it in the convoy: a new FWEP entry, a convoy item pointing at it and (when `pay`) the price taken from
    the army's gold. Problems (overridable): not offered by the forge at all, not enough gold."""
    levels = check_levels(levels)
    if not 1 <= item_id <= len(game.items):
        raise ForgeError("no such item")
    it = game.items[item_id - 1]
    name = (name or it["name"]).strip()
    try:
        encoded = name.encode("ascii")
    except UnicodeEncodeError:
        raise ForgeError("the weapon name must be plain letters, digits and punctuation") from None
    if not encoded or len(encoded) > NAME_MAX:
        raise ForgeError(f"the weapon name must be 1 to {NAME_MAX} characters")
    k = free_entry(sv)
    if k is None:
        raise ForgeError(f"all {ENTRIES} forged-weapon entries are in use")
    used = {i for i, *_ in E.read_convoy(sv)}
    slot = next((i for i in range(E.CONVOY_SLOTS) if i not in used), None)
    if slot is None:
        raise ForgeError("the convoy is full")
    base, extra, total = price(it, levels)
    gold = E.read_gold(sv)
    ed = E.Edit(f"forge '{name}' from {it['name']} (Might/Hit/Crit/Weight levels {'/'.join(f'{n:+d}' for n in levels)}) into the convoy"
                + (f", paid {total:,} gold" if pay else ""))
    if not any(item_id == iid for row in offered(game.forge_lists).values() for _v, iid in row):
        ed.problems.append(f"the forge never offers {it['name']}")
    if pay:
        if total > gold:
            ed.problems.append(f"the forge asks {total:,} gold and the army has {gold:,}; forcing it empties the purse")
        ed.writes.append((E.gold_offset(sv), struct.pack(">I", max(0, gold - total))))
    entry = bytearray(ENTRY)
    entry[0] = 1
    entry[1:1 + len(encoded)] = encoded
    struct.pack_into(">4b", entry, 16, *levels)
    entry[20:24] = bytes(color) + b"\xff"
    ed.writes.append((entry_offset(sv, k), bytes(entry)))
    ed.writes.append((E.convoy_offset(sv, slot), struct.pack(">HBB", item_id, it["max_uses"], k + 1)))
    ed.entry, ed.slot, ed.total = k, slot, total
    return ed


# --- command line ---------------------------------------------------------------------------------------------------------------------
def _game(path):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from jorge_app import model
    return model.Game(path)


def main():
    a = sys.argv[1:]
    if len(a) < 2 or a[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    if a[0] == "list":
        g = _game(a[1])
        for t, rows in offered(g.forge_lists).items():
            print(f"{TYPES[t]:6s} " + ", ".join(f"{VARIANTS[v]}: {g.items[i - 1]['name']}" for v, i in rows))
    elif a[0] == "price":
        g = _game(a[1])
        it = E.find_item(g.items, a[2])
        lv = check_levels(a[3:7])
        m, h, c, w = stats(it, lv)
        base, extra, total = price(it, lv)
        print(f"{it['name']}: Might {it['might']} -> {m}, Hit {it['hit']} -> {h}, Crit {it['crit']} -> {c}, Weight {it['weight']} -> {w}, "
              f"{it['max_uses']} uses\nprice {base:,} + strength {extra:,} = {total:,} gold")
    elif a[0] == "show":
        import supports as S
        sess = S.Session(Path(a[1]).read_bytes())
        sv = sess.view(a[2] if len(a) > 2 else None)
        items = gci.load_items()
        refs = references(sv)
        for k in range(ENTRIES):
            e = read_entry(sv, k)
            if e["used"]:
                who = ", ".join(f"{h} ({items[i - 1]['name']})" for h, i in refs.get(k, [])) or "nobody"
                print(f"entry {k + 1}: '{e['name']}' levels {'/'.join(f'{n:+d}' for n in e['levels'])} colour #{''.join(f'{x:02x}' for x in e['color'])}  held by {who}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
