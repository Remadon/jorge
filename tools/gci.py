#!/usr/bin/env python3
"""Fire Emblem: Path of Radiance (GFEE) memory-card save (.gci) reader / checker / CRC fixer.

Derived from main.dol (validate 0x801dfbe4, CRC 0x800ec0a4, writers 0x801e047c..) and checked against a
real Dolphin save. Names come from the game's own tables in disc/files/FE8Data.bin when it is present.
See NOTES.md.

  gci.py info     FILE.gci            directory entry + every slot + CRC status
  gci.py fix      FILE.gci OUT.gci    copy with CRCs recomputed for slots the game would reject (input untouched)
  gci.py sections FILE.gci [SLOT]     section table of one slot (default: newest normal slot)
  gci.py units    FILE.gci [SLOT]     roster: person, class, level/exp, inventory
  gci.py convoy   FILE.gci [SLOT]     convoy items
  SLOT is the slot's start offset, e.g. 0x16000.
"""
import json
import re
import struct
import sys
import zlib
from pathlib import Path

GCI_HDR = 0x40
MAGIC, VERSION = b"FE8J", 0x20050201
SLOTS = [(0x2000 + 0x4000 * i, 0x4000) for i in range(6)] + [(0x1A000 + 0x6000 * i, 0x6000) for i in range(2)]
CRC_START = 0x70          # CRC covers slot[0x70 : size]
CRC_WILDCARD = 0x12345678  # game skips the CRC check if the stored CRC is this

# Section bodies are written back to back as TAG(4) + body. Fixed-size bodies (bytes), UNIP is variable.
FIXED = [("SYSF", 0x44), ("BMST", 0x214), ("MDST", 0x20)]
UNIT_SLOTS, UNIT_BYTES = 159, 143   # a unit slot is a u16 0 (empty) or a 143-byte record starting with its person id
CONVOY_SLOTS = 200                  # 4 bytes each: u16 item id (1-based), u8 uses, u8 flags (empty = u32 0)
FWEP_BODY, TT_BODY = 0x480, 0x204   # forged-weapon table (48 x 24 B), "T  T" block (516 B, unknown)
EQUIPPED = 0x80                     # item flag bit seen on the first inventory slot
SKILL_CELERITY = 14                 # skill index of SID_SWIFT, which the Move getter 0x8003a398 tests
FILE_BYTE, SUSPEND_FILE_BYTE = 0x62, 0x63   # slot header: the save file a copy belongs to / the file a suspend belongs to
TYPE_USED, TYPE_SAVE, TYPE_SUSPEND = 1, 2, 3   # slot header byte +0x60
MAP_X, MAP_Y = 13, 14               # unit record: tile on the map (a chapter save shows the placement list's start tiles)
STATE_BYTE = 18                     # unit record: low byte of the flag word at 15..18 (unit+416)
ACTED, CARRYING, CARRIED = 0x01, 0x02, 0x04    # has acted this turn (drawn grey) / rescuing someone / being carried
# bits of the whole flag word. The battle builds an invisible, untouchable figure for a unit with any NOT_SHOWN bit (0x80183b5c).
NOT_SHOWN = 0x010000DC
DEFEATED = 0x01000000               # set when a fight leaves the unit at 0 HP (0x801a9af8)
FALLEN, DIED = 0x00000008, 0x00008000          # moved to the fallen army (0x800157dc) / counted as having died (0x8003e8dc)
# record byte 4. 2 and 3 are the game's "Other" (green) and "Partner" (yellow) armies: the tutorial's _G and _Y units, and the help text
# about giving orders to "yellow units"
ARMY_NAMES = {0: "yours", 1: "enemy", 2: "other (green)", 3: "partner (yellow)", 4: "free", 5: "not deployed", 6: "fallen", 7: "set aside"}
ON_MAP_ARMIES = (0, 1, 2, 3)

ROOT = Path(__file__).resolve().parent.parent

_game_data = None


def set_game_data(provider):
    """Where FE8Data.bin / Mess/common.m come from: any object with read(path) -> bytes|None (a disc image or a folder).
    Without one, the tools fall back to the extracted copy in ./disc/files (the command-line workflow)."""
    global _game_data
    _game_data = provider


def game_folders(name):
    """Names of the folders directly inside `name` in the game files."""
    if _game_data is not None:
        return _game_data.folders(name)
    return sorted(p.name for p in (ROOT / "disc" / "files" / name).iterdir() if p.is_dir())


def game_file(name):
    if _game_data is not None:
        return _game_data.read(name)
    p = ROOT / "disc" / "files" / name
    return p.read_bytes() if p.exists() else None


def u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


def load_names():
    """person / class / item names from FE8Data.bin. Person, class AND item ids in the save are all 1-based (0 = none)."""
    b = game_file("FE8Data.bin")
    if b is None:
        return None
    st = {m.start() - 0x20: m.group().decode()
          for m in re.finditer(rb"(?<![A-Za-z0-9_])[A-Z]*ID_[A-Z0-9_/]+(?=\0)", b)}
    msgs = load_messages()

    def name(rec, off, mid_off):
        internal = st.get(u32(b, rec + off), "?").split("ID_", 1)[-1]
        mid = st.get(u32(b, rec + mid_off))
        return msgs.get(mid, internal) if mid else internal

    return {
        "person_id": [st.get(u32(b, 0x2C + 84 * k + 4), "?")[4:] for k in range(340)],   # internal PID_ names
        "person": [name(0x2C + 84 * k, 4, 8) for k in range(340)],     # +4 PID_, +8 MPID_
        "job": [name(0x6FC4 + 100 * k, 0, 4) for k in range(115)],     # +0 JID_, +4 MJID_
        "item": [name(0x9CB4 + 96 * k, 0, 4) for k in range(189)],     # +0 IID_, +4 MIID_
    }


STAT_NAMES = ("HP", "Str", "Mag", "Skl", "Spd", "Lck", "Def", "Res")
ATTRIBUTES = {"fire": "Fire", "thunder": "Thunder", "wind": "Wind", "water": "Water", "telius": "Earth",
              "light": "Light", "dark": "Dark", "heaven": "Heaven"}   # person record +24 string -> status-screen "Attribute"


def load_stats():
    """Per-person base stats and per-class base stats / caps / movement / weight from FE8Data.bin.
    Displayed stat = person base + class base + unit gain (record bytes 26..33), per the game's stat routine at 0x8003712c.
    Person base: 8 bytes at record+61 (record start 0x2C, 84 B). Class (start 0x6FC4, 100 B): +61 weight, +62 move,
    +68..75 base, +76..83 cap. Person +59 / +60: signed Build / Weight modifiers (see body_stats)."""
    b = game_file("FE8Data.bin")
    if b is None:
        return None
    def cstr(v):
        o = v + 0x20
        e = b.find(b"\0", o) if 0 <= o < len(b) else -1
        s = b[o:e] if e > o else b""
        return s.decode("ascii") if s and len(s) < 20 and all(32 <= c < 127 for c in s) else None

    return {
        # attribute (affinity): fixed string at person+24 -> display name; NOT stored in the save
        "person_attr": [ATTRIBUTES.get(cstr(u32(b, 0x2C + 84 * k + 24)), "") for k in range(340)],
        # base values are SIGNED bytes (e.g. Rhys has a negative Def base); stat sums wrapped to 260 before this was handled
        "person_base": [list(struct.unpack_from(">8b", b, 0x2C + 84 * k + 61)) for k in range(340)],
        # personal growth rates, record+69..76: Ike 75/50/20/50/55/35/40/40 matches Serenes Forest's PoR table
        "person_growth": [list(b[0x2C + 84 * k + 69:0x2C + 84 * k + 77]) for k in range(340)],
        "person_build": [struct.unpack_from(">b", b, 0x2C + 84 * k + 59)[0] for k in range(340)],
        "person_wt": [struct.unpack_from(">b", b, 0x2C + 84 * k + 60)[0] for k in range(340)],
        "item_move": [struct.unpack_from(">b", b, 0x9CB4 + 96 * k + 83)[0] for k in range(189)],       # only Boots has one
        "item_build": [struct.unpack_from(">b", b, 0x9CB4 + 96 * k + 84)[0] for k in range(189)],      # only Statue Frag has one
        "class_base": [list(struct.unpack_from(">8b", b, 0x6FC4 + 100 * k + 68)) for k in range(115)],
        "class_cap": [list(b[0x6FC4 + 100 * k + 76:0x6FC4 + 100 * k + 84]) for k in range(115)],
        "class_mv": [b[0x6FC4 + 100 * k + 62] for k in range(115)],
        "class_build": [b[0x6FC4 + 100 * k + 60] for k in range(115)],      # Ike's "Build 10" screen value (Lord class)
        "class_capacity": [b[0x6FC4 + 100 * k + 64] for k in range(115)],   # Ike's "Capacity 20/25" (Lord class = 25)
        "class_wt": [b[0x6FC4 + 100 * k + 61] for k in range(115)],
    }


def equipped_items(r):
    """Item ids of the equipped weapon (first of item slots 1-4 with the equipped flag) and of the worn accessory (the same in slots 5-8)."""
    out = []
    for first in (0, 4):
        ids = (struct.unpack_from(">HBB", r, 58 + 4 * k) for k in range(first, first + 4))
        out.append(next((iid for iid, _, flags in ids if iid and flags & EQUIPPED), 0))
    return [i for i in out if i]


def body_stats(st, r):
    """(move, weight, build) as the game works them out, for a 143-byte unit record.
    Move   (0x8003a398) class +62 + unit byte 25 + 2 with Celerity + equipped items' move,  held to 0..20
    Weight (0x8003a1e0) person +60 + class +61 + unit byte 24 + equipped items' build,       at most 99
    Build  (0x8003a5b4) person +59 + class +60 + unit byte 24 + equipped items' build,       held to 0..99
    Bytes 24 and 25 are the permanent Build and Move gains. A battle status that stops a unit (Move 0) is not applied."""
    pid, job = struct.unpack_from(">HH", r, 0)
    build_gain, move_gain = struct.unpack_from(">bb", r, 24)
    worn = equipped_items(r)
    item_build = sum(st["item_build"][i - 1] for i in worn)
    move = st["class_mv"][job - 1] + move_gain + sum(st["item_move"][i - 1] for i in worn) + (2 if SKILL_CELERITY in unit_skills(r) else 0)
    weight = st["person_wt"][pid - 1] + st["class_wt"][job - 1] + build_gain + item_build
    build = st["person_build"][pid - 1] + st["class_build"][job - 1] + build_gain + item_build
    return max(0, min(move, 20)), min(weight, 99), max(0, min(build, 99))


def unit_stats(st, r):
    """(stats[8], move, weight, build) for a 143-byte unit record, or None without FE8Data.bin."""
    if not st:
        return None
    pid, job = struct.unpack_from(">HH", r, 0)
    gains = struct.unpack_from(">8b", r, 26)   # signed: the game sign-extends them (extsb in 0x8003712c)
    stats = [st["person_base"][pid - 1][i] + st["class_base"][job - 1][i] + gains[i] for i in range(8)]
    return (stats, *body_stats(st, r))


def load_messages():
    """English display text for MPID_/MJID_/MIID_ ids from disc/files/Mess/common.m (same archive format as FE8Data.bin)."""
    b = game_file("Mess/common.m")
    if b is None:
        return {}
    nsym = u32(b, 12)
    strtab = b.find(b"BMI_EX\0")        # sorted symbol names start here; the (value, name) table ends right before it
    out = {}
    for i in range(nsym):
        v, n = struct.unpack_from(">II", b, strtab - 8 * nsym + 8 * i)
        e = b.find(b"\0", strtab + n)
        if e < 0 or not (0 <= v + 0x20 < len(b)):
            continue
        key = b[strtab + n:e].decode("ascii", "replace")
        if key[:2] in ("MP", "MJ", "MS") or key[:3] == "MII" or key.startswith("Mess_Help"):
            t = b.find(b"\0", v + 0x20)
            raw = b[v + 0x20:t]
            try:
                out[key] = raw.decode("utf-8")
            except UnicodeDecodeError:
                out[key] = raw.decode("cp932", "replace")   # hidden trait skills carry Japanese text only
    return out


WEAPON_TYPES = ("Sword", "Lance", "Axe", "Bow", "Fire", "Thunder", "Wind", "Staff")   # record bytes 90..97 (unit+524..531)
RANK_EXP = ((251, "S"), (181, "A"), (121, "B"), (71, "C"), (31, "D"), (1, "E"))      # exp needed for each rank letter
N_SKILLS = 98                                                                           # skill table: 98 x 40 B at 0xE398


def load_supports():
    """{person name: [(partner name or None, C, B, A thresholds), ...]} from FE8Data.bin's support tables (~0x12000).
    Tables are laid out back to back: a header entry (owner PID_ pointer, then `00 00 00 n` where n = the number of entries) followed by
    n 8-byte entries (partner PID_ pointer, C, B, A, 0). A **null partner pointer is an empty placeholder that still owns a counter slot**:
    the save's counter k (record bytes 112..121) belongs to entry k counting placeholders, and a level is reached when counter > threshold.
    (An earlier version stopped at the first placeholder and dropped every partner after it; the author's in-game screen of Mist, whose table is
    Titania, Boyd, Rolf, -, Jill, Mordecai, -, -, exposed that.)"""
    b = game_file("FE8Data.bin")
    if b is None:
        return None
    pid = {m.start() - 0x20: m.group().decode()[4:]
           for m in re.finditer(rb"(?<![A-Za-z0-9_])PID_[A-Z0-9_/]+(?=\0)", b)}

    def is_header(i):
        return i + 8 <= len(b) and u32(b, i) in pid and b[i + 4:i + 7] == b"\0\0\0"

    first = next((i for i in range(0x11000, 0x14000, 8) if is_header(i)), None)
    if first is None:
        return None
    out, i = {}, first
    while is_header(i):
        owner, n = pid[u32(b, i)], b[i + 7]
        entries = []
        for k in range(n):
            o = i + 8 + 8 * k
            w = u32(b, o)
            if w == 0:
                entries.append((None, b[o + 4], b[o + 5], b[o + 6]))
            elif w in pid:
                entries.append((pid[w], b[o + 4], b[o + 5], b[o + 6]))
            else:
                raise ValueError(f"support table of {owner}: entry {k} at {o:#x} is neither a person nor a placeholder")
        out[owner] = entries
        i += 8 + 8 * n
    return out


def support_level(count, c, b_, a):
    return "A" if count > a else "B" if count > b_ else "C" if count > c else "-"


def rank_letter(exp):
    return next((ch for need, ch in RANK_EXP if exp >= need), "-")


def load_skills():
    """[(display name, capacity cost)] for the 98 skills (FE8Data.bin 0xE398, 40 B each: +0 SID_, +8 MSID_, +26 cost)."""
    b = game_file("FE8Data.bin")
    if b is None:
        return None
    st = {m.start() - 0x20: m.group().decode() for m in re.finditer(rb"(?<![A-Za-z0-9_])M?SID_[A-Z0-9_/]+(?=\0)", b)}
    msgs, out = load_messages(), []
    for k in range(N_SKILLS):
        o = 0xE398 + 40 * k
        sid = st.get(u32(b, o), "?")
        text = msgs.get(st.get(u32(b, o + 8), ""), "")
        out.append((text if text and text.isascii() else sid[4:].lower(), b[o + 26]))
    return out


def load_items():
    """The 189 items: [{id (1-based), name, internal, kind, rank, tags, max_uses, ...}] from FE8Data.bin (0x9CB4, 96 B each:
    +0 IID_ string, +12 kind string such as sword/lance/rod/item/fang, +20 rank letter, +24..44 tag strings,
    +66 maximum uses). Max uses verified on Iron Sword 46,
    Killing Edge 20, Elfire 30, Elixir 3, Coin 1; no saved item ever exceeds it."""
    b = game_file("FE8Data.bin")
    if b is None:
        return None
    names = load_names()["item"]
    st = {m.start() - 0x20: m.group().decode() for m in re.finditer(rb"(?<![A-Za-z0-9_])IID_[A-Z0-9_/]+(?=\0)", b)}

    def cstr(v):
        o = v + 0x20
        e = b.find(b"\0", o) if 0 <= o < len(b) else -1
        s = b[o:e] if e > o else b""
        return s.decode("ascii") if s and len(s) < 24 and all(32 <= c < 127 for c in s) else ""

    out = []
    for k in range(189):
        o = 0x9CB4 + 96 * k
        out.append(dict(id=k + 1, name=names[k], internal=st.get(u32(b, o), "?")[4:], kind=cstr(u32(b, o + 12)), max_uses=b[o + 66],
                        rank=cstr(u32(b, o + 20)), tags=frozenset(t for t in (cstr(u32(b, o + 24 + 4 * j)) for j in range(6)) if t),
                        price=struct.unpack_from(">H", b, o + 64)[0], might=b[o + 67], hit=b[o + 68], weight=b[o + 69], crit=b[o + 70],
                        growth=list(struct.unpack_from(">8b", b, o + 85))))   # signed growth modifiers; level-up reads the accessory's
    return out


def unit_skills(r):
    """Skill indices set in the 128-bit field at record bytes 42..57 (4 big-endian words, bit = index & 31)."""
    words = struct.unpack_from(">4I", r, 42)
    return [i for i in range(N_SKILLS) if (words[i >> 5] >> (i & 31)) & 1]


def slot_info(d, base, size):
    s = d[base:base + size]
    hdr_ok = s[0x40:0x44] == MAGIC and u32(s, 0x44) == VERSION
    info = {"base": base, "size": size, "hdr_ok": hdr_ok}
    if not hdr_ok:
        return info
    info.update(
        counter=u32(s, 0x48), size_field=u32(s, 0x4C), crc=u32(s, 0x50),
        play_ticks=struct.unpack_from(">Q", s, 0x58)[0], type=s[0x60],
        b64=s[0x64], b65=s[0x65], comment=s[0x00:0x40].decode("ascii", "replace").rstrip(),
    )
    info["crc_calc"] = zlib.crc32(s[CRC_START:info["size_field"]]) & 0xFFFFFFFF
    # what the game does (0x801dfc58..0x801dfcd8)
    if info["crc"] == CRC_WILDCARD:
        info["status"] = "valid (CRC wildcard 0x12345678)"
    elif info["type"] == 1:
        info["status"] = "valid (type byte +0x60 == 1: CRC check skipped)"
    elif info["crc"] == info["crc_calc"]:
        info["status"] = "valid (CRC ok)"
    else:
        info["status"] = "INVALID (CRC mismatch: game would zero the slot's first 0x2000 bytes)"
    return info


def slot_roles(d):
    """{slot base: role} for every slot with a good header, as the game's card-loading routine (0x801e2620) treats them:
      "save"     the newest copy of a save file; this is the one the game loads
      "old"      an older copy; the game drops it when it reads the card
      "suspend"  the battle suspend the title screen can resume
      "used"     a suspend that was already resumed, or the marker that resuming it leaves behind
      "deleted"  the newest copy of a file is a type-1 marker, or a suspend belongs to no existing file
      "bad"      the checksum does not match
    Save files: each 4 KB slot names its file in header byte +0x62 and only the highest save counter of a file survives.
    Suspend: of the two 6 KB slots only the one with the higher counter counts; if that one is type 1 there is nothing to resume.
    `d` is the .gci without its 0x40-byte directory header."""
    info = {base: slot_info(d, base, size) for base, size in SLOTS}
    info = {base: i for base, i in info.items() if i["hdr_ok"]}
    count = lambda i: i["counter"] if i["counter"] <= 0x100000 else 0
    roles = {base: "bad" for base, i in info.items() if i["status"].startswith("INVALID")}
    good = {base: i for base, i in info.items() if base not in roles}
    newest = {}
    for base, i in good.items():
        if i["size"] == 0x4000:
            roles[base] = "old"
            f = d[base + FILE_BYTE]
            if f < 5 and (f not in newest or count(i) > count(good[newest[f]])):
                newest[f] = base
    for base in newest.values():
        roles[base] = "deleted" if good[base]["type"] == TYPE_USED else "save"
    pair = sorted((base for base, i in good.items() if i["size"] == 0x6000), key=lambda b: (-count(good[b]), b))
    for base in pair[1:]:
        roles[base] = "used" if TYPE_USED in (good[base]["type"], good[pair[0]]["type"]) else "old"
    if pair:
        base = pair[0]
        if good[base]["type"] != TYPE_SUSPEND:
            roles[base] = "used"
        else:
            owner = newest.get(d[base + SUSPEND_FILE_BYTE])
            roles[base] = "suspend" if owner is not None and roles[owner] == "save" else "deleted"
    return roles


def unit_capacity(slot_size):
    """How many unit records fit in a save slot of this size with every other section in place: 90 in the 0x4000 slot of a save
    between chapters, 149 in the 0x6000 slot of a suspend. The game's writer (0x801e047c ...) does not check."""
    other = CRC_START + sum(4 + n for _, n in FIXED) + 4 + (4 + CONVOY_SLOTS * 4) + (4 + FWEP_BODY) + (4 + TT_BODY)
    return (slot_size - other - 2 * UNIT_SLOTS) // (UNIT_BYTES - 2)


def parse_sections(s):
    """Walk the tagged sections of one slot. Returns {tag: (offset_of_tag, body_offset, body_len)} plus unit list."""
    out, p = {}, 0x70
    for tag, n in FIXED:
        assert s[p:p + 4] == tag.encode(), f"expected {tag} at {p:#x}, found {s[p:p + 4]!r}"
        out[tag] = (p, p + 4, n)
        p += 4 + n
    assert s[p:p + 4] == b"UNIP", f"expected UNIP at {p:#x}"
    q, units = p + 4, []
    for i in range(UNIT_SLOTS):
        if struct.unpack_from(">H", s, q)[0] == 0:
            q += 2
        else:
            units.append((i, q))
            q += UNIT_BYTES
    out["UNIP"] = (p, p + 4, q - p - 4)
    p = q
    for tag, n in (("SOKO", CONVOY_SLOTS * 4), ("FWEP", FWEP_BODY), ("T  T", TT_BODY)):
        assert s[p:p + 4] == tag.encode(), f"expected {tag!r} at {p:#x}, found {s[p:p + 4]!r}"
        out[tag] = (p, p + 4, n)
        p += 4 + n
    return out, units


def pick_slot(d, arg):
    if arg:
        base = int(arg, 0)
        return base, dict(SLOTS)[base]
    best = max((i for i in (slot_info(d, b, z) for b, z in SLOTS) if i["hdr_ok"] and i["type"] == 2),
               key=lambda i: i["counter"])
    return best["base"], best["size"]


def read(path):
    b = open(path, "rb").read()
    return b[:GCI_HDR], b[GCI_HDR:]


def cmd_info(path):
    h, d = read(path)
    print(f"{path}: {len(d) + GCI_HDR:#x} bytes, data {len(d):#x}")
    mod, imgoff, iconfmt, speed = struct.unpack_from(">IIHH", h, 0x28)
    perm, copy, first, blocks, _, comment = struct.unpack_from(">BBHHHI", h, 0x34)
    print(f"  dir: {h[0:4].decode()}/{h[4:6].decode()} name={h[8:40].rstrip(bytes(1)).decode()} "
          f"blocks={blocks} commentAddr={comment:#x} iconfmt={iconfmt:#x} speed={speed:#x}")
    roles = slot_roles(d)
    for base, size in SLOTS:
        i = slot_info(d, base, size)
        if not i["hdr_ok"]:
            print(f"  slot {base:#07x} (+{size:#x}): empty / no FE8J header")
            continue
        t = i["play_ticks"] / 40.5e6
        try:   # gold = BMST body +24 (u32), chapter = BMST body +16 (== header +0x64)
            sec, _ = parse_sections(d[base:base + size])
            gold = f" gold {u32(d, base + sec['BMST'][1] + 24)}"
        except AssertionError:
            gold = ""
        print(f"  slot {base:#07x} (+{size:#x}): ctr={i['counter']:3d} type={i['type']} chap={i['b64']:2d} b65={i['b65']:#04x} "
              f"play={int(t // 3600)}h{int(t % 3600 // 60):02d}m{gold}  \"{i['comment'][32:].strip()}\"  CRC {i['crc']:08x}  {i['status']}"
              f"  [{roles[base]}]")


def cmd_fix(path, out):
    h, d = read(path)
    b = bytearray(h + d)
    n = 0
    for base, size in SLOTS:
        i = slot_info(d, base, size)
        # only touch slots the game itself would reject; type-1 / wildcard slots skip the check and are left alone
        if i["hdr_ok"] and i["status"].startswith("INVALID"):
            struct.pack_into(">I", b, GCI_HDR + base + 0x50, i["crc_calc"])
            n += 1
    open(out, "wb").write(b)
    print(f"wrote {out}: {n} slot CRC(s) recomputed")


def cmd_sections(path, arg=None):
    _, d = read(path)
    base, size = pick_slot(d, arg)
    s = d[base:base + size]
    sec, units = parse_sections(s)
    print(f"slot {base:#x} (+{size:#x}); {len(units)} units")
    for tag, (po, bo, n) in sec.items():
        print(f"  {tag!r:8} tag at +{po:#06x}  body +{bo:#06x}  {n:#6x} bytes")
    end = max(po + 4 + n for po, bo, n in sec.values())
    tail = s[end:size]
    nz = [i for i, x in enumerate(tail) if x]
    print(f"  after the last section (+{end:#x}): {len(tail):#x} bytes, "
          + (f"non-zero from +{end + nz[0]:#x} to +{end + nz[-1]:#x}" if nz else "all zero"))


def fmt_item(names, iid, uses, flags):
    nm = names["item"][iid - 1] if names and 0 < iid <= len(names["item"]) else f"#{iid}"
    return f"{nm}({uses})" + ("*" if flags & EQUIPPED else "") + (f"[f{flags:#x}]" if flags & ~EQUIPPED else "")


def cmd_units(path, arg=None, mode=None):
    _, d = read(path)
    base, size = pick_slot(d, arg)
    s = d[base:base + size]
    _, units = parse_sections(s)
    names = load_names()
    stats_tbl = load_stats()
    skills_tbl = load_skills()
    supports_tbl = load_supports()
    print(f"slot {base:#x}: {len(units)} units   stats = {'/'.join(STAT_NAMES)}   (* = equipped item flag 0x80)")
    for idx, q in units:
        r = s[q:q + UNIT_BYTES]
        pid, job = struct.unpack_from(">HH", r, 0)
        who = names["person"][pid - 1] if names else f"person#{pid}"
        cls = names["job"][job - 1] if names else f"class#{job}"
        inv = [fmt_item(names, *struct.unpack_from(">HBB", r, 58 + 4 * k)) for k in range(8)
               if struct.unpack_from(">H", r, 58 + 4 * k)[0]]
        sw = unit_stats(stats_tbl, r)
        st_txt = ("  " + "/".join(str(x) for x in sw[0]) + f" mv{sw[1]} wt{sw[2]} cn{sw[3]}") if sw else ""
        print(f"  [{idx:3d}] {who:12s} {cls:18s} lvl {r[9]:2d} exp {r[10]:3d}{st_txt}  {', '.join(inv)}")
        modes = (mode or "").split(",")
        if "growth" in modes and stats_tbl:
            pid = struct.unpack_from(">H", r, 0)[0]
            print(f"        personal growth {'/'.join(map(str, stats_tbl['person_growth'][pid - 1]))}"
                  f"   unit+436 array {'/'.join(map(str, r[34:42]))}")
        if "ranks" in modes:
            have = [f"{WEAPON_TYPES[k]} {rank_letter(r[90 + k])}({r[90 + k]})" for k in range(8) if r[90 + k]]
            print(f"        weapon ranks: {', '.join(have) or 'none'}")
        if "supports" in modes and supports_tbl:
            owner = names["person_id"][struct.unpack_from(">H", r, 0)[0] - 1]
            disp = dict(zip(names["person_id"], names["person"]))
            have = []
            for k, (partner, c, b_, a) in enumerate(supports_tbl.get(owner, [])[:10]):
                if partner is not None and r[112 + k]:
                    have.append(f"{disp.get(partner, partner.title())} {support_level(r[112 + k], c, b_, a)}({r[112 + k]})")
            attr = stats_tbl["person_attr"][struct.unpack_from(">H", r, 0)[0] - 1] if stats_tbl else ""
            print(f"        attribute: {attr or '-'}   supports: {', '.join(have) or 'none'}")
        if "skills" in modes and skills_tbl:
            sl = unit_skills(r)
            cap_max = stats_tbl["class_capacity"][struct.unpack_from(">H", r, 2)[0] - 1] if stats_tbl else "?"
            print(f"        skills: {', '.join(skills_tbl[k][0] for k in sl) or 'none'}"
                  f"   (capacity {sum(skills_tbl[k][1] for k in sl)}/{cap_max})")


def cmd_convoy(path, arg=None):
    _, d = read(path)
    base, size = pick_slot(d, arg)
    s = d[base:base + size]
    sec, _ = parse_sections(s)
    names = load_names()
    o = sec["SOKO"][1]
    items = [struct.unpack_from(">HBB", s, o + 4 * i) for i in range(CONVOY_SLOTS)]
    used = [(i, it) for i, it in enumerate(items) if it[0]]
    print(f"slot {base:#x}: convoy {len(used)}/{CONVOY_SLOTS} slots used")
    for i, it in used:
        print(f"  {i:3d}  {fmt_item(names, *it)}")


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    {"info": cmd_info, "fix": cmd_fix, "sections": cmd_sections, "units": cmd_units, "convoy": cmd_convoy}[cmd](*args)
