#!/usr/bin/env python3
"""Experiment with moving a save to another chapter.

    chapter.py list
    chapter.py show IN.gci [SLOT] CHAPTER            what the code says would happen to the army (changes nothing)
    chapter.py set  IN.gci OUT.gci SLOT CHAPTER      write a COPY whose slot is moved to that chapter (EXPERIMENTAL)

CHAPTER is prologue, 1..28, 27-2 or endgame. SLOT is the slot's start offset (e.g. 0xe000) or "newest".

What `set` does: it turns the slot into the kind of save the game makes when a chapter has just been cleared, for the chosen chapter, so
that loading it plays that chapter from its opening scene. It writes the chapter number (BMST +16, slot header +0x64), the resume type 4
(BMST +84, slot header +0x65), clears the "map is set up" mark (BMST +85) and fixes the checksum. Army, gold, convoy, supports and
campaign-wide event flags stay as they are. Accepted: saves made at the Base (resume type 1) or as a chapter ended (type 4).

Loading (0x80005f28) applies the save and then picks a path by the resume type (table 0x80283748). Type 4 enters the game's chapter-start
sequence: chapter set-up (0x8014d920), then the chapter script's Opening0, which loads the map. Type 1 resumes AT THE BASE: it skips
Opening0 and runs Opening1, which only Ch.8 onward (not Ch.27-2) has. Jorge 0.13.0 and earlier moved a Base save without changing the type;
in a chapter with no Base that opens the preparations menu with no map behind it, and leaving the menu is a black screen (seen in game).
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispos  # noqa: E402
import economy as E  # noqa: E402
from cmb import Cmb  # noqa: E402
import gci  # noqa: E402
import joins  # noqa: E402
import supports as S  # noqa: E402

RESUME_BASE = 1                      # saved at the Base: loading goes back to the Base (scene Opening1)
RESUME_CLEARED = 4                   # saved as a chapter ended: loading starts the next chapter from its opening scene (Opening0)
MOVABLE = (RESUME_BASE, RESUME_CLEARED)
RESUME_AT, MAP_READY_AT = 84, 85     # BMST body: copy of the resume type (the writer 0x801e1cb4 takes it from here), "map is set up"
NO_AUTO_DEPLOY = 0x00200000          # unit flag the slot filler skips (0x801077e4)
ENTRIES = range(1, 32)               # chapter-table entries of the story


class ChapterError(Exception):
    pass


def titles():
    """{entry: title} from the game's own chapter names (MCT01..MCT31)."""
    b = gci.game_file("Mess/common.m")
    count, table = gci.u32(b, 12), b.find(b"BMI_EX\0")
    out = {}
    for i in range(count):
        value, name = struct.unpack_from(">II", b, table - 8 * count + 8 * i)
        key = b[table + name:b.index(b"\0", table + name)]
        if key.startswith(b"MCT") and key[3:].isdigit():
            out[int(key[3:])] = b[value + 0x20:b.index(b"\0", value + 0x20)].decode("utf-8", "replace")
    return out


def entry_of(text):
    """Chapter-table entry for what a player would type."""
    t = str(text).strip().lower().removeprefix("ch.").removeprefix("ch")
    fixed = {"prologue": 1, "27-2": 29, "28": 30, "endgame": 31}
    if t in fixed:
        return fixed[t]
    if t.isdigit() and 1 <= int(t) <= 27:
        return int(t) + 1
    raise ChapterError(f"unknown chapter {text!r}: use prologue, 1..28, 27-2 or endgame")


def has_base(entry):
    """True if the chapter has a Base, which is the scene Opening1 of its script (Ch.8 onward, except Ch.27-2)."""
    return any(s["name"] == "Opening1" for s in Cmb(data=gci.game_file(f"Scripts/C{entry:02d}.cmb")).scenes)


def _info(sv):
    return gci.slot_info(bytes(sv.raw[gci.GCI_HDR:]), sv.base, sv.size)


def stranded(sv):
    """True for a save that resumes at a Base its chapter does not have: loading it ends in a black screen."""
    info = _info(sv)
    return info["type"] == 2 and info["b65"] == RESUME_BASE and sv.chapter in ENTRIES and not has_base(sv.chapter)


def army(sv):
    """Units of the slot that are not the enemy, [(person id name, display name, army number, flags)], in the army's own order.
    The save keeps each force as a linked list: record byte 4 force, 5 previous unit, 6 next unit (writer 0x8003ca94)."""
    names = gci.load_names()
    raw = bytes(sv.raw[gci.GCI_HDR + sv.base:gci.GCI_HDR + sv.base + sv.size])
    _, units = gci.parse_sections(raw)
    recs = {index + 1: raw[q:q + gci.UNIT_BYTES] for index, q in units}
    out = []
    for force in (0, 5, 2, 3, 6, 7):
        members = {k: r for k, r in recs.items() if r[4] == force}
        k = next((k for k, r in members.items() if r[5] not in members), None)
        seen = []
        while k in members and k not in seen:
            seen.append(k)
            k = members[k][6]
        for k in seen + [k for k in members if k not in seen]:
            r = members[k]
            pid = struct.unpack_from(">H", r, 0)[0]
            out.append((names["person_id"][pid - 1], names["person"][pid - 1], force, struct.unpack_from(">I", r, 15)[0]))
    return out


def start_spots(entry, difficulty="c"):
    """The player starting spots of a chapter's map, in file order: the person each spot is nominally for."""
    for _file, groups in dispos.load(f"bmap{entry:02d}").items():
        for name, (_kind, entries) in groups.items():
            if name == f"bmap{entry:02d}_mikata_{difficulty}":
                return [(e["pid"] or "?")[4:] for e in entries if e["force"] == 0]
    return []


def fill_spots(spots, roster):
    """Who the loader puts on each spot (0x8010764c): Ike on his own, every other spot gets the next reserve unit in army order."""
    queue = [u for u in roster if u[2] in (0, 5) and u[0] != "IKE" and not u[3] & NO_AUTO_DEPLOY]
    out = []
    for who in spots:
        if who == "IKE":
            out.append((who, "IKE"))
        else:
            out.append((who, queue.pop(0)[0] if queue else None))
    return out


def join_chapters():
    """{person id: the first chapter-table entry whose script brings them into the army}"""
    out = {}
    for n in ENTRIES:
        for kind, pid, _ in joins.chapter_events(n):
            if kind in ("placed", "join", "recruit"):
                out.setdefault(pid, n)
    return out


def join_chapter(person_id):
    return join_chapters().get(person_id)


def preview(sv, entry):
    """dict: army, later (in the army although they join at this chapter or after), missing (joined before it, not in the army),
    copies (in the army and placed again on another side by this chapter), spots (starting spot fill), base (the chapter has one)."""
    roster = army(sv)
    have = {u[0] for u in roster}
    expected = set(joins.expected_army(entry))
    first_join = join_chapters()
    later = [(u[0], first_join[u[0]]) for u in roster if u[0] not in expected and u[0] in first_join]
    missing = [(p, first_join[p]) for p in joins.expected_army(entry) if p not in have]
    copies = sorted({pid for pid, force, _group in joins.other_side_placements(entry) if force != 0 and pid in have})
    return dict(army=roster, later=later, missing=missing, copies=copies, spots=fill_spots(start_spots(entry), roster),
                base=has_base(entry))


def plan(sv, entry):
    """The writes that make this slot a "chapter just cleared" save for chapter-table entry `entry`. Moving a save to the chapter it is
    already in is allowed when it was made at the Base: it then starts that chapter again from its opening scene."""
    info = _info(sv)
    if info["type"] != 2 or info["b65"] not in MOVABLE:
        raise ChapterError(f"slot {sv.base:#x} is not a save made at the Base or as a chapter ended "
                           f"(type {info['type']}, resume {info['b65']})")
    if entry not in ENTRIES:
        raise ChapterError("chapter out of range")
    start = gci.GCI_HDR + sv.base
    body = start + sv.sec["BMST"][1]
    here = sv.raw[body + 16]
    wanted = [(body + 16, entry), (start + 0x64, entry), (body + RESUME_AT, RESUME_CLEARED), (start + 0x65, RESUME_CLEARED),
              (body + MAP_READY_AT, 0)]
    writes = [(at, bytes([value])) for at, value in wanted if sv.raw[at] != value]
    if not writes:
        raise ChapterError("this save already starts that chapter from its opening scene")
    t = titles()
    what = f"chapter {t.get(here, here)} -> {t.get(entry, entry)}" if here != entry else f"{t.get(entry, entry)}: start from its opening scene"
    ed = E.Edit(what + " (experimental)")
    ed.writes += writes
    return ed


def how_it_starts(base):
    """What loading a moved save leads to, in words."""
    return ("the chapter's opening scenes, then its Base" if base else
            "the chapter's opening scenes, then its battle (this chapter has no Base; any preparations are the chapter's own)")


def _show(sv, entry):
    t, names = titles(), gci.load_names()
    disp = dict(zip(names["person_id"], names["person"]))
    p = preview(sv, entry)
    print(f"slot {sv.base:#x} moved to {t.get(entry, entry)}   (forecast read from the game's code; chapter moves are experimental)")
    print(f"  loading it should lead to {how_it_starts(p['base'])}")
    print(f"  army stays as saved: {len(p['army'])} characters: " + ", ".join(u[1] for u in p["army"]))
    if p["spots"]:
        print("  starting spots on that map (before anything you change on a preparations screen):")
        for named, got in p["spots"]:
            print(f"    spot for {disp.get(named, named):10s} -> {disp.get(got, got) if got else '(nobody left)'}")
    if p["later"]:
        print("  already with you although the story brings them in here or later: "
              + ", ".join(f"{disp.get(x, x)} ({t.get(n, n).split(':')[0]})" for x, n in p["later"]))
    if p["copies"]:
        print("  this chapter also places them on another side, so a SECOND copy would appear: "
              + ", ".join(disp.get(x, x) for x in p["copies"]))
    if p["missing"]:
        print("  you would be without (they came in during chapters you skip): "
              + ", ".join(f"{disp.get(x, x)} ({t.get(n, n).split(':')[0]})" for x, n in p["missing"]))


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        if argv[0] == "list":
            for n, title in sorted(titles().items()):
                print(f"{n:3d}  {title}")
        elif argv[0] == "show" and len(argv) in (3, 4):
            sess = S.Session(S.read_input(argv[1]))
            slot = argv[2] if len(argv) == 4 and argv[2] != "newest" else None
            _show(sess.view(slot), entry_of(argv[-1]))
        elif argv[0] == "set" and len(argv) == 5:
            src, dst, slot, chapter = argv[1:]
            if Path(dst).exists():
                raise ChapterError(f"{dst} already exists; choose a new file name")
            sess = S.Session(S.read_input(src))
            sv = sess.view(None if slot == "newest" else slot)
            entry = entry_of(chapter)
            _show(sv, entry)
            sess.commit(sv, plan(sv, entry))
            report = sess.write(dst)
            if not report["ok"]:
                raise ChapterError(f"verification failed: {report}")
            print(f"wrote {report['path']} ({report['bytes_changed']} bytes differ from the original); try it on a COPY of your memory card")
        else:
            print(__doc__)
            return 2
    except (ChapterError, S.SupportError, E.EconomyError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
