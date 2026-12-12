#!/usr/bin/env python3
"""Gold and convoy editing for Fire Emblem: Path of Radiance saves (.gci).

Where things live (decoded from main.dol's save writer and checked on a real save):
  * Bonus EXP = big-endian u32 at BMST body +28 (the army-wide pool the Base's Bonus EXP menu hands out);
  * gold    = big-endian u32 at BMST body +24 (slot offset +0xD4 in the newest US save; 45041 -> 53491 -> 123491 across saves);
  * convoy  = SOKO section: 200 slots of 4 bytes, `u16 item id (1-based), u8 uses, u8 flags`; an empty slot is 4 zero bytes.
    The game leaves gaps (removed or used-up items), so Jorge puts new items in the first free slot and removals leave a gap.

Rules enforced (all overridable with --force except impossible requests):
  * item must exist; 1 <= uses <= the item's maximum uses (FE8Data item record +66; no saved item ever exceeds it);
  * convoy has 200 slots; the equipped flag (0x80) is never set on a convoy item;
  * laguz weapons (kind 'fang': claws, breaths, beaks) are flagged, no convoy in any save contains one;
  * gold 0..999,999 (the game's display/limit as far as known; NOT verified from the code, so it only warns).

  economy.py gold   IN.gci [SLOT]
  economy.py gold   IN.gci OUT.gci SLOT VALUE [--force]
  economy.py bonus  IN.gci [SLOT]                                       (Bonus EXP pool, same shape as gold)
  economy.py bonus  IN.gci OUT.gci SLOT VALUE [--force]
  economy.py convoy IN.gci [SLOT]
  economy.py convoy add    IN.gci OUT.gci SLOT ITEM [USES] [--force]      ITEM: name, internal id or number; USES defaults to the maximum
  economy.py convoy uses   IN.gci OUT.gci SLOT INDEX USES [--force]
  economy.py convoy remove IN.gci OUT.gci SLOT INDEX
      SLOT: newest | 0x16000 ...      INDEX: the convoy slot number shown by `convoy IN.gci` (1-based)
Writes OUT only (never IN), fixes the slot CRC and re-reads OUT to check that only the intended bytes changed.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gci  # noqa: E402
import supports as S  # noqa: E402

GOLD_BODY_OFFSET = 24
GOLD_SOFT_MAX = 999_999
BONUS_BODY_OFFSET = 28          # Bonus EXP pool: BM+28, the u32 right after gold (Base award routine 0x801bcd04 subtracts from it)
BONUS_SOFT_MAX = 99_999         # NOT verified: no limit was found in the code; larger numbers may not display correctly
CONVOY_SLOTS = gci.CONVOY_SLOTS


class EconomyError(Exception):
    """A request that cannot be honoured at all (unknown item, no free slot, bad index). Not overridable."""


class Edit:
    """Planned plain-byte edit: what to write, the human text, and which game rules it bends."""

    def __init__(self, text):
        self.text = text
        self.writes = []
        self.problems = []


# --- gold ---------------------------------------------------------------------------------------------------------------------
def gold_offset(sv):
    return gci.GCI_HDR + sv.base + sv.sec["BMST"][1] + GOLD_BODY_OFFSET


def read_gold(sv):
    return struct.unpack_from(">I", sv.raw, gold_offset(sv))[0]


def plan_gold(sv, value):
    if not isinstance(value, int) or value < 0 or value > 0xFFFFFFFF:
        raise EconomyError("gold must be a whole number from 0 up")
    old = read_gold(sv)
    ed = Edit(f"gold {old:,} -> {value:,}")
    ed.writes.append((gold_offset(sv), struct.pack(">I", value)))
    if value > GOLD_SOFT_MAX:
        ed.problems.append(f"{value:,} gold is above 999,999, which is as much as the game's gold display and shops are known to handle")
    return ed


# --- bonus exp ----------------------------------------------------------------------------------------------------------------
def bonus_offset(sv):
    return gci.GCI_HDR + sv.base + sv.sec["BMST"][1] + BONUS_BODY_OFFSET


def read_bonus(sv):
    return struct.unpack_from(">I", sv.raw, bonus_offset(sv))[0]


def plan_bonus(sv, value):
    """The army-wide Bonus EXP pool the Base menu hands out (at most 100 points per unit per award)."""
    if not isinstance(value, int) or value < 0 or value > 0xFFFFFFFF:
        raise EconomyError("Bonus EXP must be a whole number from 0 up")
    old = read_bonus(sv)
    ed = Edit(f"Bonus EXP {old:,} -> {value:,}")
    ed.writes.append((bonus_offset(sv), struct.pack(">I", value)))
    if value > BONUS_SOFT_MAX:
        ed.problems.append(f"{value:,} Bonus EXP is above {BONUS_SOFT_MAX:,}; no limit is known, but the game's number displays "
                           f"may not handle more")
    return ed


# --- convoy -------------------------------------------------------------------------------------------------------------------
def convoy_offset(sv, i):
    return gci.GCI_HDR + sv.base + sv.sec["SOKO"][1] + 4 * i


def read_convoy(sv):
    """[(slot index 0-based, item id, uses, flags)] for the used slots."""
    out = []
    for i in range(CONVOY_SLOTS):
        iid, uses, flags = struct.unpack_from(">HBB", sv.raw, convoy_offset(sv, i))
        if iid:
            out.append((i, iid, uses, flags))
    return out


def find_item(items, text):
    """name (case-insensitive), internal id, or number -> item dict. Raises EconomyError with the candidates if unclear."""
    t = str(text).strip().lower()
    if t.isdigit():
        n = int(t)
        if 1 <= n <= len(items):
            return items[n - 1]
        raise EconomyError(f"item number {n} does not exist (1..{len(items)})")
    hits = [it for it in items if t in (it["internal"].lower(), it["name"].lower())]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        close = [it["name"] for it in items if t in it["name"].lower() or t in it["internal"].lower()][:8]
        raise EconomyError(f"no item called '{text}'" + (f". Did you mean: {', '.join(close)}?" if close else ""))
    raise EconomyError(f"'{text}' is ambiguous; use the number or internal id: " +
                       ", ".join(f"{it['id']}={it['internal']}" for it in hits))


def _item_problems(it, uses):
    p = []
    if uses < 1:
        p.append("an item needs at least 1 use")
    if uses > it["max_uses"]:
        p.append(f"{it['name']} has at most {it['max_uses']} uses; {uses} is more than the game ever gives it")
    if it["kind"] == "fang":
        p.append(f"{it['name']} is a laguz weapon; no convoy in any save holds one")
    return p


def plan_convoy_add(sv, items, item, uses=None, slot=None):
    it = item if isinstance(item, dict) else find_item(items, item)
    uses = it["max_uses"] if uses is None else int(uses)
    used = {i for i, *_ in read_convoy(sv)}
    if slot is None:
        slot = next((i for i in range(CONVOY_SLOTS) if i not in used), None)
        if slot is None:
            raise EconomyError(f"the convoy is full ({CONVOY_SLOTS} slots)")
    elif slot in used or not 0 <= slot < CONVOY_SLOTS:
        raise EconomyError(f"convoy slot {slot + 1} is not free")
    ed = Edit(f"convoy slot {slot + 1}: add {it['name']}({uses})")
    ed.writes.append((convoy_offset(sv, slot), struct.pack(">HBB", it["id"], max(0, min(uses, 255)), 0)))
    ed.problems += _item_problems(it, uses)
    ed.slot = slot
    return ed


def _existing(sv, items, slot):
    if not 0 <= slot < CONVOY_SLOTS:
        raise EconomyError(f"convoy slot {slot + 1} does not exist (1..{CONVOY_SLOTS})")
    iid, uses, flags = struct.unpack_from(">HBB", sv.raw, convoy_offset(sv, slot))
    if not iid:
        raise EconomyError(f"convoy slot {slot + 1} is empty")
    return items[iid - 1], uses, flags


def plan_convoy_uses(sv, items, slot, uses):
    it, old, flags = _existing(sv, items, slot)
    ed = Edit(f"convoy slot {slot + 1}: {it['name']} uses {old} -> {uses}")
    ed.writes.append((convoy_offset(sv, slot), struct.pack(">HBB", it["id"], max(0, min(int(uses), 255)), flags)))
    ed.problems += _item_problems(it, int(uses))
    return ed


def plan_convoy_remove(sv, items, slot):
    it, uses, _ = _existing(sv, items, slot)
    ed = Edit(f"convoy slot {slot + 1}: remove {it['name']}({uses})")
    ed.writes.append((convoy_offset(sv, slot), b"\0\0\0\0"))
    return ed


# --- command line -------------------------------------------------------------------------------------------------------------
def _open(path, slot):
    try:
        raw = Path(path).read_bytes()
    except OSError as e:
        raise SystemExit(f"cannot read {path}: {e.strerror}")
    sess = S.Session(raw)
    try:
        sv = sess.view(slot)
    except S.SupportError as e:
        raise SystemExit(str(e))
    items = gci.load_items()
    if not items:
        raise SystemExit("Game data is not loaded (item list comes from the disc).")
    return sess, sv, items


def _fmt(it, uses, flags):
    return f"{it['name']}({uses})" + ("*" if flags & gci.EQUIPPED else "")


def _finish(sess, sv, ed, src, out, force):
    if ed.problems and not force:
        raise SystemExit("not written:\n  " + "\n  ".join(ed.problems) + "\n(pass --force to write it anyway)")
    for p in ed.problems:
        print("warning (--force):", p)
    dst = Path(out)
    if dst.resolve() == Path(src).resolve():
        raise SystemExit("refusing to overwrite the input file; give a different OUT path")
    sess.commit(sv, ed)
    rep = sess.write(dst)
    print(ed.text)
    print(f"verify: slot CRC ok: {not rep['bad_crc']}; bytes changed {rep['bytes_changed']} "
          f"({'only the expected ones' if not rep['stray'] else 'UNEXPECTED: ' + str(rep['stray'])})")
    print(f"wrote {dst}")
    if not rep["ok"]:
        raise SystemExit(1)


def cmd_gold(path, *rest):
    pos = [a for a in rest if not a.startswith("--")]
    force = "--force" in rest
    if len(pos) <= 1:                       # show
        sess, sv, items = _open(path, pos[0] if pos else None)
        print(f"slot {sv.base:#x}: gold {read_gold(sv):,}")
        return
    out, slot, value = pos[0], pos[1], pos[2]
    sess, sv, items = _open(path, slot)
    try:
        ed = plan_gold(sv, int(value.replace(",", "")))
    except (EconomyError, ValueError) as e:
        raise SystemExit(str(e))
    _finish(sess, sv, ed, path, out, force)


def cmd_bonus(path, *rest):
    pos = [a for a in rest if not a.startswith("--")]
    force = "--force" in rest
    if len(pos) <= 1:                       # show
        sess, sv, items = _open(path, pos[0] if pos else None)
        print(f"slot {sv.base:#x}: Bonus EXP {read_bonus(sv):,}")
        return
    out, slot, value = pos[0], pos[1], pos[2]
    sess, sv, items = _open(path, slot)
    try:
        ed = plan_bonus(sv, int(value.replace(",", "")))
    except (EconomyError, ValueError) as e:
        raise SystemExit(str(e))
    _finish(sess, sv, ed, path, out, force)


def cmd_convoy(path, *rest):
    if path in ("add", "uses", "remove"):
        verb, path, *rest = [path, *rest]
    else:
        verb = None
    pos = [a for a in rest if not a.startswith("--")]
    force = "--force" in rest
    if verb is None:                        # list
        sess, sv, items = _open(path, pos[0] if pos else None)
        used = read_convoy(sv)
        print(f"slot {sv.base:#x}: convoy {len(used)}/{CONVOY_SLOTS} slots used  (number = slot to use with uses/remove)")
        for i, iid, uses, flags in used:
            it = items[iid - 1]
            print(f"  {i + 1:3d}  {_fmt(it, uses, flags):28s} {it['kind']:8s} max {it['max_uses']}")
        return
    out, slot, *args = pos
    sess, sv, items = _open(path, slot)
    try:
        if verb == "add":
            ed = plan_convoy_add(sv, items, args[0], int(args[1]) if len(args) > 1 else None)
        elif verb == "uses":
            ed = plan_convoy_uses(sv, items, int(args[0]) - 1, int(args[1]))
        else:
            ed = plan_convoy_remove(sv, items, int(args[0]) - 1)
    except (EconomyError, IndexError, ValueError) as e:
        raise SystemExit(str(e) if not isinstance(e, (IndexError, ValueError)) else f"bad arguments ({e}); see --help")
    _finish(sess, sv, ed, path, out, force)


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] in ("-h", "--help", "help"):
        print(__doc__)
        sys.exit(0)
    {"gold": cmd_gold, "bonus": cmd_bonus, "convoy": cmd_convoy}[sys.argv[1]](*sys.argv[2:])
