#!/usr/bin/env python3
"""Radiant Dawn's own tables, read from the unpacked disc (disc10/DATA): characters, classes, items, skills, chapters, support lists.

    rd_data.py            summary of what was read

files/FE10Data.cms is LZ10-compressed and holds one archive (header, data, relocation list, symbol list). The records of its tables
have different lengths, so each one is found by its leading pair of name pointers. English names come from files/Mess/e_common.m.

A class record carries two 12-letter strings, one letter per weapon type: the ranks the class starts with and the highest it can reach
('-' not used, '*' = SS); no unit of the real save is above its class's second string. An item record keeps its kind and rank as strings
and its maximum uses 8 bytes into the numbers that follow its nine leading words (no saved item has more).

A class record's pointers at +16 / +20 / +24 / +28 name the previous tier, the class it promotes to, the other form of a laguz class
and that class's natural weapon. After the second rank string (+40) comes a 16-byte block: byte 5 counts the class's skills, byte 6
its kinds (SFXC_), byte 7 the level at which the next level-up promotes instead (21, or 0 for never; loaded to class +250), byte 10 is the skill capacity (loaded to class +247, read by 0x80127a90). Then the skills, one pointer to the
mastery skill (often none), the kinds, and four blocks of eight numbers: caps, bases, growths and the bonus a promotion adds (the
loader 0x8010a2fc puts them at class +260, +252, +268, +276).
A skill record (44 bytes) holds at +28 its number, +30 its capacity cost, +31 its place in the in-game list (0 = never listed), and at
+32 / +33 two counts of learning conditions whose lists +36 / +40 point to: pairs of (1 = must not, 0 = must) and a name (a skill,
a class kind SFXC_, a class JID_ or a character PID_). The first list must hold entirely, the second in at least one line. A skill
without conditions cannot be taken off or taught by a scroll (the game marks it fixed when adding it, 0x8011b060).
"""
import struct
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import rd_import as R  # noqa: E402
import tpl  # noqa: E402

FILES = R.DISC / "files"
RANK_LETTERS = set("-EDCBAS*")
LAGUZ_SKILL = "ANIMALIZE"


class DataError(Exception):
    pass


def find_files(folder):
    """The game's `files` folder, given it, the DATA folder around it, or the folder around that. DataError if none."""
    folder = Path(folder)
    for candidate in (folder, folder / "files", folder / "DATA" / "files"):
        if (candidate / "FE10Data.cms").is_file() and (candidate / "Mess" / "e_common.m").is_file():
            return candidate
    raise DataError(f"{folder} does not hold Radiant Dawn's files (FE10Data.cms and Mess/e_common.m). Extract the disc with Dolphin "
                    "(right-click the game > Properties > Filesystem > right-click the disc > Extract Entire Disc) and pick that folder.")


def _messages(files, name):
    b = (files / "Mess" / name).read_bytes()
    size, rel, nrel, nsym = struct.unpack_from(">4I", b, 0)
    table = 0x20 + rel + 4 * nrel
    strings = table + 8 * nsym
    out = {}
    for i in range(nsym):
        value, key = struct.unpack_from(">II", b, table + 8 * i)
        o = value + 0x20
        text = b[o:b.index(b"\0", o)].decode("cp932", "replace")                 # Shift-JIS: the per-cent sign is a full-width one
        out[b[strings + key:b.index(b"\0", strings + key)].decode("cp932", "replace")] = unicodedata.normalize("NFKC", text)
    return out


class Data:
    def __init__(self, folder=None):
        self.files = find_files(folder or FILES)
        boot = self.files.parent / "sys" / "boot.bin"
        self.game_id = boot.read_bytes()[:6].decode("ascii", "replace") if boot.exists() else "unknown"
        self.revision = None                                # an extraction's boot.bin says 0 even for the Rev 1 disc, so it is not used
        self.source = str(self.files)                       # dolphin.load_radiant_dawn replaces these three for a disc image
        self.a = R.Archive(tpl.lz10((self.files / "FE10Data.cms").read_bytes()))
        b = self.a.b
        size, rel, nrel, _ = struct.unpack_from(">4I", b, 0)
        self.pointers = {v + 0x20 for v in struct.unpack_from(">%dI" % nrel, b, 0x20 + rel)}
        self.text = _messages(self.files, "e_common.m")
        self.persons = self._persons()
        self.classes = self._classes()
        self.item_info = self._items()
        self.items = {k: v["name"] for k, v in self.item_info.items()}
        self.skill_info = self._skills()
        self.skills = {k: v["name"] for k, v in self.skill_info.items()}      # a hidden skill keeps its internal name, in capitals
        self.supports = self._reliance()
        self.chapters = self._chapters()
        self.read_picture = self._picture_file                   # dolphin.load_radiant_dawn replaces this too

    def _picture_file(self, path):
        """The bytes of one of the game's picture files, or None."""
        f = self.files / path
        return f.read_bytes() if f.is_file() else None

    def s(self, o):
        """The string a pointer at o leads to, or None if the word there is not a pointer."""
        return self.a.text(o) if o in self.pointers else None

    def _end(self, symbol):
        at = self.a.symbols[symbol]
        return min([v for k, v in self.a.symbols.items() if v > at and not k.startswith("SID_")] + [len(self.a.b)])   # SID_* sit inside a table

    def _starts(self, symbol, first, second, back=0):
        out = []
        for o in range(self.a.symbols[symbol] + 4, self._end(symbol) - 4, 4):
            if (self.s(o) or "").startswith(first) and (self.s(o + 4) or "").startswith(second):
                out.append(o - back)
        if len(out) != self.a.u32(self.a.symbols[symbol]):
            raise ValueError(f"{symbol}: found {len(out)} records, the table says {self.a.u32(self.a.symbols[symbol])}")
        return out

    def name(self, key, fallback):
        value = self.text.get(key)
        return value if value and value != key else fallback       # hidden entries repeat their key

    def _persons(self):
        out = {}
        b = self.a.b
        for at in self._starts("PersonData", "PID_", "MPID_", back=4):
            count = b[at]                                    # skills of the character's own
            tail = at + 4 + 28 + 4 * count + 20
            internal = self.s(at + 4)[4:]
            out[internal] = dict(name=self.name(self.s(at + 8), internal), base=list(struct.unpack_from(">8b", b, tail + 9)),
                                 growth=list(b[tail + 19:tail + 27]), job=(self.s(at + 20) or "")[4:], face=(self.s(at + 16) or "")[4:],
                                 skills=[self.s(at + 4 + 28 + 4 * i)[4:] for i in range(count)])
        return out

    def _classes(self):
        out = {}
        b = self.a.b
        starts = self._starts("JobData", "JID_", "MJID_")
        for at, end in zip(starts, starts[1:] + [self._end("JobData")]):
            internal = self.s(at)[4:]
            found = [(o, t) for o, t in ((o, self.s(o)) for o in range(at, end, 4)) if t]
            rank_at = [o for o, t in found if len(t) == 12 and set(t) <= RANK_LETTERS]
            if len(rank_at) != 2:
                raise DataError(f"class {internal}: expected two weapon rank strings, found {len(rank_at)}")
            ranks = [self.s(o) for o in rank_at]
            block = rank_at[1] + 4
            count, kind_count, capacity = b[block + 5], b[block + 6], b[block + 10]
            skills = [self.s(block + 16 + 4 * i) for i in range(count)]
            mastery = self.s(block + 16 + 4 * count)
            kinds = [self.s(block + 16 + 4 * (count + 1 + i)) for i in range(kind_count)]
            numbers = block + 16 + 4 * (count + 1 + kind_count)
            if any(not (t or "").startswith("SID_") for t in skills) or any(not (t or "").startswith("SFXC_") for t in kinds) \
                    or numbers + 32 > end:
                raise DataError(f"class {internal}: its skill list does not read as expected")
            skills = [t[4:] for t in skills]
            link = lambda off, kind: t[4:] if (t := self.s(at + off) or "").startswith(kind) else None
            out[internal] = dict(previous=link(16, "JID_"), promotes=link(20, "JID_"), form=link(24, "JID_"), weapon=link(28, "IID_"),
                                 bonus=list(struct.unpack_from(">8b", b, numbers + 24)), mastery=mastery[4:] if mastery else None,
                                 name=self.name(self.s(at + 4), internal), cap=list(struct.unpack_from(">8b", b, numbers)),
                                 base=list(struct.unpack_from(">8b", b, numbers + 8)), growth=list(b[numbers + 16:numbers + 24]),
                                 start_ranks=ranks[0], max_ranks=ranks[1], skills=skills, laguz=LAGUZ_SKILL in skills,
                                 capacity=capacity, kinds=kinds, promote_at=b[block + 7])
        return out

    def _items(self):
        out = {}
        for at in self._starts("ItemData", "IID_", "MIID_"):
            internal = self.s(at)[4:]
            out[internal] = dict(internal=internal, name=self.name(self.s(at + 4), internal), kind=self.s(at + 12) or "",
                                 rank=self.s(at + 20) or "", max_uses=self.a.b[at + 44], icon=struct.unpack_from(">H", self.a.b, at + 36)[0])
        return out

    def _skills(self):
        out = {}
        b = self.a.b
        for at in self._starts("SkillData", "SID_", "MSID_"):
            internal = self.s(at)[4:]
            number, _, cost, order, every, some = b[at + 28:at + 34]
            about = self.text.get(self.s(at + 8) or "", "")
            out[internal] = dict(internal=internal, name=self.name(self.s(at + 4), internal), number=number, cost=cost, order=order,
                                 need=self._conditions(at + 36, every), any=self._conditions(at + 40, some),
                                 scroll=(self.s(at + 24) or "")[4:] or None, help=" ".join(about.split()))
        return out

    def _conditions(self, at, count):
        """[(must not, name)] from the list the pointer at `at` leads to."""
        if not count:
            return []
        o = self.a.u32(at) + 0x20
        out = [(bool(self.a.b[o + 8 * i]), self.s(o + 8 * i + 4)) for i in range(count)]
        if any(name is None for _, name in out):
            raise DataError("a skill's learning conditions could not be read")
        return out

    def _reliance(self):
        """{character: how many support partners it keeps points with}"""
        a = self.a
        o = a.symbols["RelianceData"]
        count, o = a.u32(o), o + 4
        out = {}
        for _ in range(count):
            n = a.u32(o + 4)
            out[a.text(o)[4:]] = n
            o += 8 + 8 * n
        return out

    def _chapters(self):
        """{chapter byte: dict(code, title, army)}; army 0 Dawn Brigade, 1 Crimea, 2 Greil Mercenaries, 3 and 4 joined armies."""
        a = self.a
        at, end = a.symbols["ChapterData"] + 4, self._end("ChapterData")
        out = {}
        for o in range(at, end, 4):
            code, title = self.s(o) or "", self.s(o + 4) or ""
            if code.startswith("C") and title.startswith("MCT"):
                out[a.b[o + 132]] = dict(code=code, title=self.name(title, code), army=a.b[o + 137])
        return out


def stats(data, person, job, gains):
    """The eight stats as the game computes them: character base + class base + gain, kept between 0 and the class cap."""
    p, c = data.persons[person], data.classes[job]
    return [max(0, min(p["base"][i] + c["base"][i] + gains[i], c["cap"][i])) for i in range(8)]


if __name__ == "__main__":
    d = Data()
    print(f"{len(d.persons)} characters, {len(d.classes)} classes, {len(d.items)} items, {len(d.skills)} skills, "
          f"{len(d.chapters)} chapters, {len(d.supports)} support lists")
