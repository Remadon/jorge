#!/usr/bin/env python3
"""The title-screen extras: what finishing the game and linking a Game Boy Advance unlock.

    extras.py IN.gci                      show what is unlocked
    extras.py IN.gci OUT.gci gba          unlock the GBA link content (and the Extras menu it sits in)
    extras.py IN.gci OUT.gci 0x3F         set the six flags exactly

Where it is (read from the program; not yet tried in game):
  * every slot starts its data with the system block `SYSF`; slot +0x80 is a u16 of unlock flags;
  * when the card is read, the block of the most recently written slot is used (0x801e2620), so Jorge writes all of them;
  * flags 0x01, 0x02, 0x04 are set by finishing the game (0x801e3400); 0x01 is also what puts "Extras" on the title screen
    (0x801d52d0) with the art gallery, sound room, movies and the Link entry;
  * linking a Game Boy Advance sets one flag by cartridge (0x801f5544): 0x08 the game coded for The Binding Blade, 0x10 Fire Emblem
    (AE7), 0x20 The Sacred Stones (BE8). The US game has messages for the last two only;
  * flag n of the low six also unlocks trial map n+1 (list built at 0x801f7880); the Trial Maps entry itself additionally needs a
    save file of a finished game (0x801dc070 looks for chapter 32).
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import economy as E  # noqa: E402
import gci  # noqa: E402
import maps  # noqa: E402
import supports as S  # noqa: E402

SYSF_AT, FLAGS_AT = 0x70, 0x80                  # slot offsets: the SYSF tag, and the u16 of unlock flags
EXTRAS_MENU, LINK_BINDING, LINK_FIRE_EMBLEM, LINK_SACRED_STONES = 0x01, 0x08, 0x10, 0x20
GBA = EXTRAS_MENU | LINK_FIRE_EMBLEM | LINK_SACRED_STONES
ALL = 0x3F
FLAGS = (                                       # (bit, what it stands for, trial map it opens)
    (0x01, "Extras on the title screen: art gallery, sound room, movies, link (earned by finishing the game)", 1),
    (0x02, "Second reward for finishing the game", 2),
    (0x04, "Third reward for finishing the game (harder difficulty)", 3),
    (0x08, "Linked with The Binding Blade (the US game offers no way to do this)", 4),
    (0x10, "Linked with Fire Emblem on the Game Boy Advance: its art gallery", 5),
    (0x20, "Linked with Fire Emblem: The Sacred Stones: its art gallery", 6),
)


class ExtrasError(Exception):
    pass


def system_slots(raw):
    """[(slot base, write counter, flags)] of every slot of a .gci that holds a system block."""
    out = []
    for base, _size in gci.SLOTS:
        s = gci.GCI_HDR + base
        if raw[s + SYSF_AT:s + SYSF_AT + 4] == b"SYSF" and gci.u32(raw, s + SYSF_AT + 4) == gci.VERSION:
            out.append((base, gci.u32(raw, s + 0x48), struct.unpack_from(">H", raw, s + FLAGS_AT)[0]))
    return out


def read(raw):
    """The flags the game will use: those of the most recently written slot."""
    slots = system_slots(raw)
    if not slots:
        raise ExtrasError("this save holds no system data")
    return max(slots, key=lambda s: s[1])[2]


def trial_map_names():
    """{number: title} of the six trial maps, from the game's messages."""
    text = maps._messages("MTM_TRI_MAP")
    return {n: text.get(f"MTM_TRI_MAP{n}", f"Trial map {n}") for n in range(1, 7)}


def plan(raw, flags):
    """An edit that sets the six unlock flags in every slot. edit.bases lists the slots it touches."""
    if not 0 <= flags <= ALL:
        raise ExtrasError("the flags are a number from 0 to 0x3F")
    old = read(raw)
    ed = E.Edit(f"title-screen extras: flags {old:#04x} -> {flags:#04x}")
    ed.bases = []
    for base, _counter, have in system_slots(raw):
        new = (have & ~ALL) | flags
        if new != have:
            ed.writes.append((gci.GCI_HDR + base + FLAGS_AT, struct.pack(">H", new)))
            ed.bases.append(base)
    if not ed.writes:
        raise ExtrasError("nothing would change")
    return ed


def main(argv):
    if len(argv) not in (1, 3):
        print(__doc__)
        return 2
    sess = S.Session(S.read_input(argv[0]))
    if len(argv) == 3:
        src, dst, what = argv
        if Path(dst).exists():
            print(f"{dst} already exists; choose a new file name", file=sys.stderr)
            return 1
        try:
            sess.commit_system(plan(bytes(sess.raw), read(bytes(sess.raw)) | GBA if what == "gba" else int(what, 0)))
        except (ExtrasError, ValueError) as e:
            print(e, file=sys.stderr)
            return 1
        report = sess.write(dst)
        if not report["ok"]:
            print(f"verification failed: {report}", file=sys.stderr)
            return 1
        print(f"wrote {report['path']}")
    flags, names = read(bytes(sess.raw)), trial_map_names()
    print(f"unlock flags {flags:#04x}")
    for bit, text, number in FLAGS:
        print(f"  [{'x' if flags & bit else ' '}] {text}; trial map {number} \"{names[number]}\"")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
