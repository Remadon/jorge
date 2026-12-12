#!/usr/bin/env python3
"""Editing Radiant Dawn's save file (FE10_US.dat). The opened file is never written to; edits go to a new one.

    rd_edit.py IN.dat OUT.dat SLOT level UNIT N          also: exp UNIT N, hp UNIT N, gauge UNIT N
    rd_edit.py IN.dat OUT.dat SLOT stats UNIT HP STR MAG SKL SPD LCK DEF RES
    rd_edit.py IN.dat OUT.dat SLOT rank UNIT WEAPON LETTER [WEAPON LETTER ...]        LETTER: - E D C B A S SS
    rd_edit.py IN.dat OUT.dat SLOT give UNIT ITEM [USES]
    rd_edit.py IN.dat OUT.dat SLOT take|equip|unequip UNIT POS
    rd_edit.py IN.dat OUT.dat SLOT uses UNIT POS N
    rd_edit.py IN.dat OUT.dat SLOT learn|forget UNIT SKILL
    rd_edit.py IN.dat OUT.dat SLOT class UNIT CLASS            change class      |   promote UNIT   the game's own promotion
    rd_edit.py IN.dat OUT.dat SLOT remove UNIT [ARMY]          take a character out; their things go to that army's convoy
    rd_edit.py IN.dat OUT.dat SLOT remove UNIT drop            ... or are thrown away
    rd_edit.py IN.dat OUT.dat SLOT gold|bexp ARMY N                                   ARMY: dawn, crimea, greil
    rd_edit.py IN.dat OUT.dat SLOT convoy-add ARMY ITEM [USES]
    rd_edit.py IN.dat OUT.dat SLOT convoy-uses ARMY POS N   |   convoy-remove ARMY POS
    UNIT: a name, or #N for the character slot shown by `rd_save.py IN.dat SLOT unit NAME`.  POS: 1 is the first.  --force: write anyway.

Rules (each can be overridden unless it says "cannot"):
  stats        character base + class base + gain; the game clamps to the class cap
  weapon ranks the class's second rank string is the highest it can reach, '-' meaning never (clamp 0x8012c0a8)
  laguz gauge  0..30 (0x80128690); laguz classes are those with the Animalize skill
  level        20, or 40 for laguz (set with the class by the table loader, 0x8010a7d4)
  skills       capacity of the class (laguz +15 from level 15, +50 from level 30; 0x80127a90), a character's own skills are free;
               at most 6 listed skills (0x8009167c); who may learn what comes from the skill table
  promotion    as the routine 0x8011ffd0: class skills swapped, the new class's promotion bonus added to each stat, weapon ranks
               raised to the new class's starting ranks, level 1, experience 0, full HP, Smite lost where Shove is
  class change any class (not something the game does): class skills swapped, ranks raised, level and stored gains kept, so the
               stats move by the difference between the two class bases; a laguz's natural weapon follows the class
  gold         the three armies together 9,999,999 (0x800615dc)       bonus EXP: together 999,999 (0x80061808)
  items        uses up to the item's maximum
Nothing written here has been loaded in the game yet.
"""
import math
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rd_data  # noqa: E402
import rd_save as D  # noqa: E402

STATS, WEAPONS, PARTIES = D.STATS, D.WEAPONS, D.PARTIES
PARTY_WORDS = {"dawn": 0, "crimea": 1, "greil": 2, "0": 0, "1": 1, "2": 2}
GOLD_MAX, BONUS_MAX = 9_999_999, 999_999
GAUGE_MAX = 30
LEVEL_MAX, LAGUZ_LEVEL_MAX = 20, 40
SKILL_PLACES, SKILLS_LISTED_MAX = 18, 6
SKILL_FIXED, SKILL_FREE = 0x01, 0x02                       # bits of a saved skill: cannot be taken off; uses no capacity
FROM_OWN, FROM_CLASS, FROM_SCROLL = 0, 1, 2
LAGUZ_CAPACITY = ((30, 50), (15, 15))                      # (from level, extra capacity)
CLASS_KINDS = {"SFXC_HUMAN": "a beorc", "SFXC_ALIZE": "a laguz", "SFXC_BEAST": "a beast laguz", "SFXC_BIRD": "a bird laguz",
               "SFXC_DRAGON": "a dragon laguz", "SFXC_MAGE": "a magic user", "SFXC_FLY": "a flier", "SFXC_KNIGHT": "mounted",
               "SFXC_ARMOR": "armoured", "SFXC_FINAL": "of a final class"}
EXP_MAX = 99
RANKS = ("-", "E", "D", "C", "B", "A", "S", "SS")
RANK_FLOOR = {"-": 0, "E": 1, "D": 31, "C": 71, "B": 121, "A": 181, "S": 251, "SS": 331}
KIND_WEAPON = {"sword": 0, "lance": 1, "axe": 2, "bow": 3, "knife": 4, "blow": 5, "flame": 6, "thunder": 7, "wind": 8, "light": 9,
               "dark": 10, "rod": 11}
EQUIPPABLE = set(KIND_WEAPON) | {"card"}                  # which weapon rank a card goes by is not known, so cards are not rank-checked
PADDING = 0xFF
EMPTY_ITEM = bytes(4)


class RDError(Exception):
    """A request that cannot be honoured at all. Not overridable."""


class Edit:
    """Planned change to one slot: the human text, which game rules it bends, and splices [(offset in slot, old length, new bytes)]."""

    def __init__(self, slot, text):
        self.slot, self.text = slot, text
        self.writes, self.problems = [], []

    def put(self, at, data, old=None):
        self.writes.append((at, len(data) if old is None else old, bytes(data)))


class Session:
    """A save open for editing: the untouched original, the working copy, and which slots were changed."""

    def __init__(self, data, tables):
        self.info = D.read(data)
        self.tables = tables
        self.orig = bytes(data)
        self.raw = bytearray(data)
        self.dirty, self.log, self._parsed = set(), [], {}

    def used(self):
        return [i for i, s in enumerate(self.info["slots"]) if s]

    def slot_bytes(self, i):
        return bytes(D.slot_bytes(self.raw, i))

    def _put(self, i, data):
        start = D.SYSTEM_SIZE + i * D.SLOT_SIZE
        assert len(data) == D.SLOT_SIZE
        self.raw[start:start + D.SLOT_SIZE] = data
        self._parsed.pop(i, None)

    def slot(self, i):
        """The slot's contents as they are now (rd_save.parse)."""
        if not 0 <= i < D.SLOTS or self.info["slots"][i] is None:
            raise RDError(f"slot {i} is unused")
        if i not in self._parsed:
            try:
                self._parsed[i] = D.parse(bytes(self.raw), i, self.tables)
            except (ValueError, IndexError, KeyError, struct.error) as e:
                raise RDError(f"slot {i} could not be read ({e})")
        return self._parsed[i]

    # --- units ------------------------------------------------------------------------------------------------
    def labels(self, i):
        """{character slot: display name}; characters sharing a name (generic enemies) are numbered."""
        named = {}
        for u in self.slot(i)["units"]:
            named.setdefault(self.tables.persons[u["person"]]["name"], []).append(u["slot"])
        return {s: name if len(v) == 1 else f"{name} #{n}" for name, v in named.items() for n, s in enumerate(v, 1)}

    def unit(self, i, number):
        u = next((u for u in self.slot(i)["units"] if u["slot"] == number), None)
        if u is None:
            raise RDError(f"there is no character in slot {number}")
        return u

    def find_unit(self, i, text):
        """'#12' (character slot), a display name, or an internal name -> character slot."""
        text = str(text).strip()
        if text.startswith("#") and text[1:].isdigit():
            return self.unit(i, int(text[1:]))["slot"]
        want, labels = text.lower(), self.labels(i)
        hits = [s for s, name in labels.items() if name.lower() == want] or [
            u["slot"] for u in self.slot(i)["units"]
            if want in (u["person"].lower(), self.tables.persons[u["person"]]["name"].lower())]
        if len(hits) != 1:
            if not hits:
                raise RDError(f"no character called {text!r} in this slot")
            raise RDError(f"{text!r} is several characters: " + ", ".join(f"{labels[s]} (#{s})" for s in hits[:8]))
        return hits[0]

    # --- changing ----------------------------------------------------------------------------------------------
    def apply(self, ed):
        """Apply a planned edit. The slot is read again afterwards and the edit is dropped if it no longer reads cleanly."""
        if not self.info["slots"][ed.slot]["ok"]:
            raise RDError("this slot's checksum is already wrong, so the game would not load it; Jorge will not edit it")
        before = self.slot_bytes(ed.slot)
        s = bytearray(before)
        for at, old, new in sorted(ed.writes, reverse=True):
            grow = len(new) - old
            s[at:at + old] = new
            if grow > 0:                                          # everything after moves; the slot ends in unused 0xFF
                if s[-grow:] != bytes([PADDING]) * grow:
                    raise RDError("there is no room left in this slot")
                del s[-grow:]
            elif grow < 0:
                s += bytes([PADDING]) * -grow
        was_dirty = ed.slot in self.dirty
        self._put(ed.slot, bytes(s))
        try:
            self.slot(ed.slot)
        except RDError:
            self._put(ed.slot, before)
            if not was_dirty:
                self.dirty.discard(ed.slot)
            raise RDError(f"that change would have left the slot unreadable, so it was not made: {ed.text}")
        self.dirty.add(ed.slot)
        self.log.append(f"slot {ed.slot}: {ed.text}")

    def revert(self):
        self.raw[:] = self.orig
        self.dirty.clear()
        self.log.clear()
        self._parsed.clear()

    @property
    def modified(self):
        return bytes(self.raw) != self.orig

    def write(self, dst):
        """Write a new file, with the changed slots' checksums recomputed, then read it back and check it."""
        out = bytearray(self.raw)
        for i in sorted(self.dirty):
            start = D.SYSTEM_SIZE + i * D.SLOT_SIZE
            block = bytearray(out[start:start + D.SLOT_SIZE])
            struct.pack_into(">I", block, D.CRC_AT, 0)
            struct.pack_into(">I", block, D.CRC_AT, zlib.crc32(bytes(block)))
            out[start:start + D.SLOT_SIZE] = block
        dst = Path(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(out)
        back = dst.read_bytes()
        wrong = []
        if len(back) != len(self.orig):
            wrong.append("the size differs")
        else:
            if back[:D.SYSTEM_SIZE] != self.orig[:D.SYSTEM_SIZE]:
                wrong.append("the system block changed")
            got = D.read(back)
            for i in range(D.SLOTS):
                now, then = D.slot_bytes(back, i), D.slot_bytes(self.orig, i)
                if i not in self.dirty:
                    if now != then:
                        wrong.append(f"slot {i} changed without being edited")
                    continue
                meant = D.slot_bytes(self.raw, i)
                if not got["slots"][i]["ok"]:
                    wrong.append(f"slot {i}'s checksum is wrong")
                if now[:D.CRC_AT] != meant[:D.CRC_AT] or now[D.CRC_AT + 4:] != bytes(meant[D.CRC_AT + 4:]):
                    wrong.append(f"slot {i} differs from what was meant")
                try:
                    D.parse(back, i, self.tables)
                except (ValueError, IndexError, KeyError, struct.error) as e:
                    wrong.append(f"slot {i} cannot be read back ({e})")
        changed = sum(x != y for x, y in zip(self.orig, back))
        return dict(path=str(dst), ok=not wrong, wrong=wrong, bytes_changed=changed)


# --- what a character is now -------------------------------------------------------------------------------------------
def unit_info(sess, slot, number):
    t, u = sess.tables, sess.unit(slot, number)
    cls = t.classes[u["job"]]
    person = t.persons[u["person"]]
    stats = rd_data.stats(t, u["person"], u["job"], u["gains"])
    return dict(unit=u, name=sess.labels(slot)[number], cls=cls, person=person, level=u["level"], exp=u["exp"], hp=u["hp"],
                gauge=u["gauge"], laguz=cls["laguz"], level_max=LAGUZ_LEVEL_MAX if cls["laguz"] else LEVEL_MAX, stats=stats,
                caps=cls["cap"], ranks=[D.rank_letter(v) for v in u["wexp"]], max_ranks=[class_rank(c) for c in cls["max_ranks"]],
                skills=[k for k, _, _ in u["skills"]], army=u["army"])


def class_rank(letter):
    return "SS" if letter == "*" else letter


def item_problem(sess, slot, number, internal, equipping=False):
    """Why this character cannot use (or, with `equipping`, cannot wield now) the item, or None."""
    info = unit_info(sess, slot, number)
    item = sess.tables.item_info[internal]
    weapon = KIND_WEAPON.get(item["kind"])
    if weapon is None:
        return None
    if info["max_ranks"][weapon] == "-":
        return f"a {info['cls']['name']} cannot use {WEAPONS[weapon].lower()} weapons, so {item['name']} could not be used"
    need = class_rank(item["rank"]) if item["rank"] else None
    if equipping and need in RANK_FLOOR and info["unit"]["wexp"][weapon] < RANK_FLOOR[need]:
        return f"{item['name']} needs {WEAPONS[weapon]} rank {need}; {info['name']} has {info['ranks'][weapon]}"
    return None


# --- plans: characters -------------------------------------------------------------------------------------------------
def _whole(value, what, low, high):
    if not isinstance(value, int) or not low <= value <= high:
        raise RDError(f"{what} must be a whole number from {low} to {high}")
    return value


def plan_level(sess, slot, number, value):
    info = unit_info(sess, slot, number)
    _whole(value, "level", 1, 127)
    ed = Edit(slot, f"{info['name']}: level {info['level']} -> {value}")
    ed.put(info["unit"]["head_at"] + 1, [value])
    if value > info["level_max"]:
        ed.problems.append(f"level {value} is above {info['level_max']}, as high as a {info['cls']['name']} normally goes")
    return ed


def plan_exp(sess, slot, number, value):
    info = unit_info(sess, slot, number)
    _whole(value, "experience", 0, 127)
    ed = Edit(slot, f"{info['name']}: experience {info['exp']} -> {value}")
    ed.put(info["unit"]["head_at"] + 2, [value])
    if value > EXP_MAX:
        ed.problems.append(f"experience {value} is above {EXP_MAX}; the game levels a character up at 100")
    return ed


def plan_hp(sess, slot, number, value):
    info = unit_info(sess, slot, number)
    _whole(value, "current HP", 1, 255)
    ed = Edit(slot, f"{info['name']}: current HP {info['hp']} -> {value}")
    ed.put(info["unit"]["hp_at"], [value])
    if value > info["stats"][0]:
        ed.problems.append(f"{value} HP is more than {info['name']}'s maximum of {info['stats'][0]}")
    return ed


def plan_gauge(sess, slot, number, value):
    info = unit_info(sess, slot, number)
    if not info["laguz"]:
        raise RDError(f"{info['name']} is a {info['cls']['name']}, not a laguz: there is no gauge")
    _whole(value, "the gauge", 0, 127)
    ed = Edit(slot, f"{info['name']}: laguz gauge {info['gauge']} -> {value}")
    ed.put(info["unit"]["head_at"] + 3, [value])
    if value > GAUGE_MAX:
        ed.problems.append(f"the gauge only goes to {GAUGE_MAX}")
    return ed


def plan_stats(sess, slot, number, targets):
    """Set the eight displayed stats. The save keeps the difference from character base + class base; current HP follows the maximum."""
    info = unit_info(sess, slot, number)
    if len(targets) != 8:
        raise RDError("give all eight stats")
    u = info["unit"]
    gains = list(u["gains"])
    ed = Edit(slot, f"{info['name']}: stats " + "/".join(map(str, info["stats"])) + " -> " + "/".join(map(str, targets)))
    for i, want in enumerate(targets):
        if want == info["stats"][i]:
            continue                                              # leave an untouched stat's stored value exactly as it is
        _whole(want, STATS[i], 0, 255)
        gain = want - info["person"]["base"][i] - info["cls"]["base"][i]
        if not -128 <= gain <= 127:
            raise RDError(f"{STATS[i]} {want} needs a stored gain of {gain}, outside what the save can hold (-128..127)")
        gains[i] = gain
        if want > info["caps"][i]:
            ed.problems.append(f"{STATS[i]} {want} is above the {info['cls']['name']} cap of {info['caps'][i]} (the game clamps to the cap)")
    if gains == u["gains"]:
        raise RDError("those are the stats already")
    ed.put(u["gains_at"], struct.pack(">8b", *gains))
    old, new = info["stats"][0], targets[0]
    if new != old:
        hp = new if u["hp"] >= old else min(u["hp"], new)
        ed.put(u["hp_at"], [max(1, min(hp, 255))])
    return ed


def plan_ranks(sess, slot, number, changes):
    """changes: {weapon index: letter}. A new letter writes the least experience that earns it."""
    info = unit_info(sess, slot, number)
    u = info["unit"]
    exp, words, problems = list(u["wexp"]), [], []
    for i, letter in sorted(changes.items()):
        if letter not in RANK_FLOOR or not 0 <= i < len(WEAPONS):
            raise RDError(f"unknown weapon rank {letter!r}")
        if letter == info["ranks"][i]:
            continue                                              # same letter: keep the experience already earned
        exp[i] = RANK_FLOOR[letter]
        words.append(f"{WEAPONS[i]} {info['ranks'][i]} -> {letter}")
        limit = info["max_ranks"][i]
        if letter != "-" and limit == "-":
            problems.append(f"a {info['cls']['name']} cannot use {WEAPONS[i].lower()} weapons; the game takes the rank away")
        elif RANK_FLOOR[letter] > RANK_FLOOR[limit]:
            problems.append(f"{WEAPONS[i]} {letter} is above what a {info['cls']['name']} can reach ({limit}); the game pulls it back")
    if not words:
        raise RDError("those are the ranks already")
    ed = Edit(slot, f"{info['name']}: weapon ranks " + ", ".join(words))
    ed.problems = problems
    ed.put(u["wexp_at"], struct.pack(">12H", *exp))
    return ed


# --- plans: items ------------------------------------------------------------------------------------------------------
def find_item(tables, text):
    """internal name, or English name -> internal name."""
    want = str(text).strip().lower().replace(" ", "")
    if text.upper() in tables.item_info:
        return text.upper()
    hits = [k for k, v in tables.item_info.items() if v["name"].lower().replace(" ", "") == want]
    if len(hits) != 1:
        if not hits:
            raise RDError(f"no item called {text!r}")
        raise RDError(f"{text!r} is several items: " + ", ".join(hits))
    return hits[0]


def _item_name(sess, item):
    return sess.tables.items.get(item["item"], item["item"])


def _new_item(sess, slot, internal, uses):
    """(bytes, uses, problems) for a fresh item."""
    info = sess.tables.item_info.get(internal)
    table = sess.slot(slot)["names"]["items"]
    if info is None or internal not in table:
        raise RDError(f"this save does not know the item {internal!r}")
    uses = info["max_uses"] if uses is None else uses
    _whole(uses, "uses", 1, 255)
    problems = []
    if uses > info["max_uses"]:
        problems.append(f"{info['name']} has at most {info['max_uses']} uses")
    return struct.pack(">HBB", table.index(internal) + 1, uses, 0), uses, problems


def _held(sess, slot, number, pos):
    u = sess.unit(slot, number)
    if not 0 <= pos < D.UNIT_ITEMS or u["items"][pos] is None:
        raise RDError(f"there is no item in position {pos + 1}")
    return u, u["items"][pos]


def _inventory(ed, u, chunks):
    """Replace a character's whole item block with these seven chunks (a forged item's chunk is longer, so lengths may differ)."""
    assert len(chunks) == D.UNIT_ITEMS
    ed.put(u["items_at"], b"".join(chunks), old=sum(map(len, u["item_raw"])))


def _flagged(chunk, equipped):
    out = bytearray(chunk)
    if out != EMPTY_ITEM:
        out[3] = out[3] | D.ITEM_EQUIPPED if equipped else out[3] & ~D.ITEM_EQUIPPED
    return bytes(out)


def plan_item_add(sess, slot, number, internal, uses=None):
    u = sess.unit(slot, number)
    free = next((k for k, it in enumerate(u["items"]) if it is None), None)
    if free is None:
        raise RDError(f"all {D.UNIT_ITEMS} item places are taken")
    data, uses, problems = _new_item(sess, slot, internal, uses)
    why = item_problem(sess, slot, number, internal)
    ed = Edit(slot, f"{sess.labels(slot)[number]}: gains {sess.tables.items[internal]} ({uses} uses)")
    ed.problems = problems + ([why] if why else [])
    chunks = list(u["item_raw"])
    chunks[free] = data
    _inventory(ed, u, chunks)
    return ed


def plan_item_uses(sess, slot, number, pos, uses):
    u, it = _held(sess, slot, number, pos)
    _whole(uses, "uses", 1, 255)
    ed = Edit(slot, f"{sess.labels(slot)[number]}: {_item_name(sess, it)} uses {it['uses']} -> {uses}")
    top = sess.tables.item_info[it["item"]]["max_uses"]
    if uses > top:
        ed.problems.append(f"{_item_name(sess, it)} has at most {top} uses")
    ed.put(it["at"] + 2, [uses])
    return ed


def plan_item_remove(sess, slot, number, pos):
    u, it = _held(sess, slot, number, pos)
    ed = Edit(slot, f"{sess.labels(slot)[number]}: loses {_item_name(sess, it)}")
    chunks = [c for k, c in enumerate(u["item_raw"]) if k != pos] + [EMPTY_ITEM]          # the rest move up
    _inventory(ed, u, chunks)
    return ed


def plan_item_equip(sess, slot, number, pos):
    """The weapon in hand is the first item and carries the equipped flag (so it is in all 90 armed characters of the real save)."""
    u, it = _held(sess, slot, number, pos)
    kind = sess.tables.item_info[it["item"]]["kind"]
    if kind not in EQUIPPABLE:
        raise RDError(f"{_item_name(sess, it)} is not a weapon or staff")
    if pos == 0 and it["flags"] & D.ITEM_EQUIPPED:
        raise RDError("it is in hand already")
    ed = Edit(slot, f"{sess.labels(slot)[number]}: equips {_item_name(sess, it)}")
    why = item_problem(sess, slot, number, it["item"], equipping=True)
    if why:
        ed.problems.append(why)
    rest = [_flagged(c, False) for k, c in enumerate(u["item_raw"]) if k != pos]
    _inventory(ed, u, [_flagged(u["item_raw"][pos], True)] + rest)
    return ed


def plan_item_unequip(sess, slot, number, pos):
    u, it = _held(sess, slot, number, pos)
    if not it["flags"] & D.ITEM_EQUIPPED:
        raise RDError("it is not in hand")
    ed = Edit(slot, f"{sess.labels(slot)[number]}: puts away {_item_name(sess, it)}")
    chunks = list(u["item_raw"])
    chunks[pos] = _flagged(chunks[pos], False)
    _inventory(ed, u, chunks)
    return ed


# --- skills ------------------------------------------------------------------------------------------------------------
def capacity_max(tables, u):
    """The class's skill capacity; characters who can transform get more as they level (0x80127a90)."""
    extra = 0
    if any(k == rd_data.LAGUZ_SKILL for k, _, _ in u["skills"]):
        extra = next((more for level, more in LAGUZ_CAPACITY if u["level"] >= level), 0)
    return tables.classes[u["job"]]["capacity"] + extra


def capacity_used(tables, u):
    """What the character's skills take up; those that are free for them count nothing (0x8011b8a4)."""
    return sum(tables.skill_info[k]["cost"] for k, _, bits in u["skills"] if not bits & SKILL_FREE)


def skills_listed(tables, u):
    """How many of the skills appear in the game's list (the rest are internal marks)."""
    return sum(bool(tables.skill_info[k]["order"]) for k, _, _ in u["skills"])


def _meets(tables, u, name):
    kind, _, value = name.partition("_")
    if kind == "SID":
        return any(k == value for k, _, _ in u["skills"])
    if kind == "SFXC":
        return name in tables.classes[u["job"]]["kinds"]
    if kind == "JID":
        return u["job"] == value
    if kind == "PID":
        return u["person"] == value
    raise RDError(f"unknown skill condition {name}")


def _condition_name(tables, name):
    kind, _, value = name.partition("_")
    if kind == "SID":
        return f"the skill {tables.skills.get(value, value)}"
    if kind == "SFXC":
        return CLASS_KINDS.get(name, value.lower())
    table = tables.classes if kind == "JID" else tables.persons
    found = table.get(value)
    return (f"a {found['name']}" if kind == "JID" else found["name"]) if found else value


def learn_blockers(tables, u, internal):
    """Why the game would not let this character learn the skill from a scroll: a list of reasons, empty if it would."""
    info = tables.skill_info[internal]
    if not info["need"] and not info["any"]:
        return [] if internal == tables.classes[u["job"]]["mastery"] else ["no scroll teaches it"]
    out = []
    for must_not, name in info["need"]:
        if name == "SID_" + internal:
            continue                                              # "not already known", which is checked on its own
        if _meets(tables, u, name) == must_not:
            who = _condition_name(tables, name)
            if name.startswith("SID_"):
                out.append(f"it cannot go with {who}" if must_not else f"it needs {who}")
            else:
                out.append(f"it is not for {who}" if must_not else f"it needs {who}")
    if info["any"] and not any(_meets(tables, u, name) != must_not for must_not, name in info["any"]):
        out.append("it is only for " + " or ".join(dict.fromkeys(_condition_name(tables, n) for _, n in info["any"])))
    return list(dict.fromkeys(out))


def new_skill(tables, u, internal):
    """(source, bits) the way the game would hold this skill for this character (0x8011b060)."""
    info = tables.skill_info[internal]
    fixed = 0 if info["need"] or info["any"] else SKILL_FIXED
    if internal in tables.persons[u["person"]]["skills"]:
        return FROM_OWN, SKILL_FREE | fixed
    if internal in tables.classes[u["job"]]["skills"] or internal == tables.classes[u["job"]]["mastery"]:
        return FROM_CLASS, fixed
    return FROM_SCROLL, fixed


def find_skill(tables, text):
    """internal name, or English name -> internal name."""
    want = str(text).strip().lower().replace(" ", "")
    if str(text).strip().upper() in tables.skill_info:
        return str(text).strip().upper()
    hits = [k for k, v in tables.skill_info.items() if v["name"].lower().replace(" ", "") == want]
    if len(hits) > 1:
        hits = [k for k in hits if tables.skill_info[k]["order"] and tables.skill_info[k]["scroll"]] or hits
    if len(hits) != 1:
        if not hits:
            raise RDError(f"no skill called {text!r}")
        raise RDError(f"{text!r} is several skills: " + ", ".join(hits))
    return hits[0]


def _put_skills(ed, u, chunks):
    ed.put(u["skills_at"], bytes([len(chunks)]) + b"".join(chunks), old=1 + len(u["skill_raw"]))


def _skill_chunks(u):
    return [u["skill_raw"][k:k + 4] for k in range(0, len(u["skill_raw"]), 4)]


def plan_skill_add(sess, slot, number, internal):
    t, u, name = sess.tables, sess.unit(slot, number), sess.labels(slot)[number]
    table = sess.slot(slot)["names"]["skills"]
    info = t.skill_info.get(internal)
    if info is None or internal not in table:
        raise RDError(f"this save does not know the skill {internal!r}")
    if any(k == internal for k, _, _ in u["skills"]):
        raise RDError(f"{name} has {info['name']} already")
    if len(u["skills"]) >= SKILL_PLACES:
        raise RDError(f"all {SKILL_PLACES} skill places are taken")
    source, bits = new_skill(t, u, internal)
    how = {FROM_OWN: " (their own skill: uses no capacity)", FROM_CLASS: " (a skill of the class)", FROM_SCROLL: ""}[source]
    ed = Edit(slot, f"{name}: gains the skill {info['name']}{how}")
    if source == FROM_SCROLL:
        why = learn_blockers(t, u, internal)
        if why:
            ed.problems.append(f"the game would not let {name} learn {info['name']}: " + "; ".join(why))
    if internal == t.classes[u["job"]]["mastery"] and internal not in t.classes[u["job"]]["skills"]:
        ed.problems.append(f"{info['name']} is the mastery skill the game gives this class with a Satori Sign; Jorge stores it like a "
                           "class skill, which has not been confirmed")
    if not info["order"]:
        ed.problems.append(f"{info['name']} is an internal mark the game never lists; what adding it does has not been tried")
    elif skills_listed(t, u) >= SKILLS_LISTED_MAX:
        ed.problems.append(f"{name} would have {skills_listed(t, u) + 1} skills; the game allows {SKILLS_LISTED_MAX}")
    cost = 0 if bits & SKILL_FREE else info["cost"]
    free = capacity_max(t, u) - capacity_used(t, u)
    if cost and cost > free:
        ed.problems.append(f"{info['name']} takes {cost} capacity, but {name} has {max(free, 0)} of {capacity_max(t, u)} free")
    _put_skills(ed, u, _skill_chunks(u) + [struct.pack(">HBB", table.index(internal), source, bits)])
    return ed


def plan_skill_remove(sess, slot, number, internal):
    t, u, name = sess.tables, sess.unit(slot, number), sess.labels(slot)[number]
    at = next((k for k, (skill, _, _) in enumerate(u["skills"]) if skill == internal), None)
    if at is None:
        raise RDError(f"{name} does not have {t.skills.get(internal, internal)}")
    _, source, bits = u["skills"][at]
    info = t.skill_info[internal]
    ed = Edit(slot, f"{name}: loses the skill {info['name']}")
    if bits & SKILL_FIXED:
        what = "an internal mark" if not info["order"] else "fixed"
        ed.problems.append(f"{info['name']} is {what} for {name}: the game offers no way to take it off")
    _put_skills(ed, u, [c for k, c in enumerate(_skill_chunks(u)) if k != at])
    return ed


# --- class -------------------------------------------------------------------------------------------------------------
LYCANTHROPE = "LYCANTHROPE"                                # the skill of a transformed laguz form: it runs on the gauge
PROMOTION_FLAG = 0x00040000                                # bit of the second flag word the promotion routine clears
SHOVE, SMITE = "TACKLE", "SMITE"
BOY_GIRL = ("_F", "/F")


def find_class(tables, text):
    """internal name, or English name -> internal name."""
    want = str(text).strip()
    if want.upper() in tables.classes:
        return want.upper()
    hits = [k for k, v in tables.classes.items() if k != "DEBUG" and v["name"].lower().replace(" ", "") == want.lower().replace(" ", "")]
    if len(hits) != 1:
        if not hits:
            raise RDError(f"no class called {text!r}")
        raise RDError(f"{text!r} is several classes: " + ", ".join(hits))
    return hits[0]


def natural_weapon(tables, job, strike):
    """The fang, claw, beak or breath a laguz of this class holds, whose number follows the Strike rank (0x80128aa0); None for others."""
    base = tables.classes[job]["weapon"]
    if not base or not base[-1].isdigit():
        return base
    level = {"S": 2, "SS": 3}.get(D.rank_letter(strike), 1)
    name = base[:-1] + str(level)
    return name if name in tables.item_info else base


def _is_natural(tables, job, internal):
    base = tables.classes[job]["weapon"]
    return bool(base) and internal.rstrip("0123456789") == base.rstrip("0123456789")


def class_version(tables, job):
    """What tells this class from others of the same name: women's, special, laguz form."""
    cls, words = tables.classes[job], []
    if job.endswith(BOY_GIRL):
        words.append("women")
    if job.endswith("_SP"):
        words.append("special")
    if cls["form"]:
        words.append("transformed" if LYCANTHROPE in cls["skills"] else "untransformed")
    return ", ".join(words)


def class_problems(tables, u, job):
    """What speaks against putting this character into class `job` (apart from what the change itself would cost)."""
    new, old = tables.classes[job], tables.classes[u["job"]]
    out = []
    woman = any(k == "FEMALE" for k, _, _ in u["skills"])
    if new["laguz"] != old["laguz"]:
        out.append("it turns a beorc into a laguz" if new["laguz"] else "it turns a laguz into a beorc")
    if job.endswith(BOY_GIRL) and not woman:
        out.append("it is the version of the class for women")
    elif woman and not job.endswith(BOY_GIRL) and any(job + end in tables.classes for end in BOY_GIRL):
        out.append("there is a version of this class for women")
    return out


def class_change(tables, u, job, promote=False):
    """What the character would be after the change: dict of skills [(name, source, bits)], gains, stats, level, exp, hp, gauge,
    wexp, flags, items (list of seven (internal or None, kept raw or None, equipped)), lost ranks, notes."""
    old, new = tables.classes[u["job"]], tables.classes[job]
    kept = [s for s in u["skills"] if s[1] != FROM_CLASS]
    have = {k for k, _, _ in kept}
    given = []
    for k in new["skills"]:
        if k not in have:
            info = tables.skill_info[k]
            given.append((k, FROM_CLASS, 0 if info["need"] or info["any"] else SKILL_FIXED))
            have.add(k)
    skills = kept + given
    if SHOVE not in have:
        skills = [s for s in skills if s[0] != SMITE]
    start = [RANK_FLOOR[class_rank(c)] for c in new["start_ranks"]]
    wexp = [max(have_, floor) for have_, floor in zip(u["wexp"], start)]
    before = rd_data.stats(tables, u["person"], u["job"], u["gains"])
    gains = list(u["gains"])
    if promote:
        gains = [g + new["bonus"][i] + old["base"][i] - new["base"][i] for i, g in enumerate(gains)]
    stats = rd_data.stats(tables, u["person"], job, gains)
    hp = stats[0] if promote or u["hp"] >= before[0] else min(u["hp"], stats[0])
    forms = {k for k, _, _ in u["skills"]}
    gauge = u["gauge"]
    if not new["laguz"] or (LYCANTHROPE in forms and LYCANTHROPE not in have):
        gauge = 0
    elif LYCANTHROPE in have and LYCANTHROPE not in forms:
        gauge = GAUGE_MAX
    flags = bytes(u["flags"])
    if promote:
        flags = flags[:4] + struct.pack(">I", struct.unpack(">I", flags[4:8])[0] & ~PROMOTION_FLAG)
    lost = [i for i in range(len(WEAPONS)) if wexp[i] > RANK_FLOOR[class_rank(new["max_ranks"][i])]]
    return dict(skills=skills, gains=gains, before=before, stats=stats, hp=max(1, min(hp, 255)), gauge=gauge, wexp=wexp, flags=flags,
                level=1 if promote else u["level"], exp=0 if promote else u["exp"], lost=lost,
                natural=natural_weapon(tables, job, wexp[KIND_WEAPON["blow"]]))


def plan_class(sess, slot, number, job, promote=False):
    t, u, name = sess.tables, sess.unit(slot, number), sess.labels(slot)[number]
    table = sess.slot(slot)["names"]
    if job not in t.classes or job not in table["classes"]:
        raise RDError(f"this save does not know the class {job!r}")
    old, new = t.classes[u["job"]], t.classes[job]
    if job == u["job"]:
        raise RDError(f"{name} is a {new['name']} already")
    if promote and old["promotes"] != job:
        into = old["promotes"]
        raise RDError(f"a {old['name']} " + (f"promotes to {t.classes[into]['name']}" if into else "has no promotion"))
    after = class_change(t, u, job, promote)
    same_name = " (" + job + ")" if old["name"] == new["name"] else ""
    ed = Edit(slot, f"{name}: {'promoted from ' + old['name'] + ' to' if promote else 'class ' + old['name'] + ' ->'} {new['name']}{same_name}")
    ed.after = after
    if not promote:
        ed.problems += class_problems(t, u, job)
        if after["level"] > (LAGUZ_LEVEL_MAX if new["laguz"] else LEVEL_MAX):
            ed.problems.append(f"level {after['level']} is above the {new['name']} limit")
        if after["lost"]:
            ed.problems.append("weapon ranks beyond what a " + new["name"] + " can reach may be taken away by the game: "
                               + ", ".join(f"{WEAPONS[i]} {D.rank_letter(after['wexp'][i])}" for i in after["lost"]))
    if any(not -128 <= g <= 127 for g in after["gains"]):
        raise RDError("the stats would not fit in the save")
    made = {**u, "job": job, "skills": after["skills"], "level": after["level"]}
    if len(after["skills"]) > SKILL_PLACES:
        raise RDError(f"that would be more than {SKILL_PLACES} skills")
    used, room = capacity_used(t, made), capacity_max(t, made)
    if used > room:
        ed.problems.append(f"the skills would take {used} capacity; a {new['name']} here has {room}")
    if skills_listed(t, made) > SKILLS_LISTED_MAX:
        ed.problems.append(f"{name} would have {skills_listed(t, made)} skills; the game allows {SKILLS_LISTED_MAX}")

    # the laguz weapon: replaced in place, taken away, or put in hand
    items = [None if it is None else (it["item"], raw) for it, raw in zip(u["items"], u["item_raw"])]
    held = next((k for k, it in enumerate(items) if it and _is_natural(t, u["job"], it[0])), None)
    chunks = list(u["item_raw"])
    wanted = after["natural"]
    if wanted and wanted not in table["items"]:
        raise RDError(f"this save does not know the item {wanted!r}")
    if held is not None and wanted:
        if items[held][0] != wanted:
            chunks[held] = struct.pack(">HBB", table["items"].index(wanted) + 1, t.item_info[wanted]["max_uses"], chunks[held][3])
            ed.text += f"; {t.items[items[held][0]]} becomes {t.items[wanted]}"
    elif held is not None:
        ed.text += f"; loses {t.items[items[held][0]]}"
        chunks = [c for k, c in enumerate(chunks) if k != held] + [EMPTY_ITEM]
    elif wanted:
        if all(items):
            raise RDError(f"{name} has no free item place for the {t.items[wanted]} a {new['name']} fights with")
        fresh = struct.pack(">HBB", table["items"].index(wanted) + 1, t.item_info[wanted]["max_uses"], D.ITEM_EQUIPPED)
        chunks = [fresh] + [_flagged(c, False) for c in chunks if c != EMPTY_ITEM]
        chunks += [EMPTY_ITEM] * (D.UNIT_ITEMS - len(chunks))
        ed.text += f"; gains {t.items[wanted]}"
    # a weapon in hand that the new class cannot use is put away
    first = u["items"][0]
    if held != 0 and first and first["flags"] & D.ITEM_EQUIPPED:
        kind = KIND_WEAPON.get(t.item_info[first["item"]]["kind"])
        if kind is not None and new["max_ranks"][kind] == "-":
            where = chunks.index(u["item_raw"][0]) if u["item_raw"][0] in chunks else None
            if where is not None:
                chunks[where] = _flagged(chunks[where], False)
                ed.text += f"; puts away {t.items[first['item']]}"

    ed.put(u["at"] + 2, struct.pack(">H", table["classes"].index(job) + 1))
    head = u["head_at"]
    for at, value, was in ((head + 1, after["level"], u["level"]), (head + 2, after["exp"], u["exp"]), (head + 3, after["gauge"], u["gauge"]),
                           (u["hp_at"], after["hp"], u["hp"])):
        if value != was:
            ed.put(at, [value])
    if after["flags"] != bytes(u["flags"]):
        ed.put(head + 7, after["flags"])
    if after["gains"] != u["gains"]:
        ed.put(u["gains_at"], struct.pack(">8b", *after["gains"]))
    if after["skills"] != u["skills"]:
        _put_skills(ed, u, [struct.pack(">HBB", table["skills"].index(k), source, bits) for k, source, bits in after["skills"]])
    if chunks != u["item_raw"]:
        _inventory(ed, u, chunks)
    if after["wexp"] != u["wexp"]:
        ed.put(u["wexp_at"], struct.pack(">12H", *after["wexp"]))
    return ed


def plan_promote(sess, slot, number):
    u = sess.unit(slot, number)
    into = sess.tables.classes[u["job"]]["promotes"]
    if not into:
        raise RDError(f"a {sess.tables.classes[u['job']]['name']} has no promotion")
    return plan_class(sess, slot, number, into, promote=True)


# --- removing a character ----------------------------------------------------------------------------------------------
PLAYER_ARMIES = (0, 7, 8, 9, 10)
HOME_PARTY = {8: 0, 9: 1, 10: 2}                             # an army of characters waiting -> its gold, convoy and bonus EXP
LORDS = ("IKE", "MICAIAH")
UNIT_REFS = (251, 256)                                      # chapter-state bytes naming a character slot + 1 (0x8010e890)
MAP_NAME = (1237, 24)                                       # further on in the same section; used to check the offsets


def home_party(sess, slot, number):
    """The convoy a character's things most naturally go to."""
    u = sess.unit(slot, number)
    if u["army"] in HOME_PARTY:
        return HOME_PARTY[u["army"]]
    chapter = sess.tables.chapters.get(sess.slot(slot)["chapter"], {})
    return chapter.get("army") if chapter.get("army") in (0, 1, 2) else 2


def unit_refs(sess, slot):
    """Slot offsets of the chapter-state bytes that name a character, or None if that section is not laid out as expected."""
    got = sess.slot(slot)
    start = got["slot"]["sections"]["BMST"]
    data = sess.slot_bytes(slot)
    name = data[start + MAP_NAME[0]:start + MAP_NAME[0] + MAP_NAME[1]]
    if not (name.startswith(b"bmap") or not any(name)):
        return None
    return [start + at for at in UNIT_REFS]


def carried_items(sess, slot, number):
    """The positions of what a character holds that a convoy can take (not a laguz's own fang or claw)."""
    u = sess.unit(slot, number)
    return [k for k, it in enumerate(u["items"]) if it and sess.tables.item_info[it["item"]]["kind"] != "blow"
            and not _is_natural(sess.tables, u["job"], it["item"])]


def plan_remove(sess, slot, number, party=None, keep_items=True):
    """Take a character out of the slot. The place in the list of 254 stays empty, the neighbours in the army's chain take over the
    link, and `keep_items` moves what they carry into the convoy of army `party`."""
    t, u, name = sess.tables, sess.unit(slot, number), sess.labels(slot)[number]
    got = sess.slot(slot)
    units = {x["slot"] + 1: x for x in got["units"]}
    me = number + 1
    before, after, partner = u["links"]
    if partner or any(x["links"][2] == me for x in got["units"]):
        raise RDError(f"{name} is carrying someone or being carried; set them down in the game first")
    mine = u["army"] in PLAYER_ARMIES
    same = [x for x in got["units"] if x["person"] == u["person"] and x["slot"] != number]
    person = t.persons[u["person"]]["name"]
    if mine and u["person"] in LORDS and not any(x["army"] in PLAYER_ARMIES for x in same):
        raise RDError(f"{person} is a lord of the story; the only one of yours cannot be removed")
    ed = Edit(slot, f"remove {name} ({t.classes[u['job']]['name']})")
    if mine and not any(x["army"] in PLAYER_ARMIES for x in same):
        ed.problems.append(f"there would be nobody called {person} among your characters; whether the story brings them back has not been "
                           "worked out for this game")
    if u["army"] == 1 and sum(x["army"] == 1 for x in got["units"]) == 1:
        ed.problems.append("this is the last enemy of the battle")
    if u["army"] == 7:
        ed.problems.append(f"{name} has been set aside by the story, which may expect to find them")

    # their things
    positions = carried_items(sess, slot, number)
    if keep_items and positions:
        party = home_party(sess, slot, number) if party is None else _party(party)
        free = [k for k, it in enumerate(got["convoys"][party]) if it is None]
        if len(free) < len(positions):
            raise RDError(f"the {PARTIES[party]} convoy has no room for {len(positions)} items")
        for place, k in zip(free, positions):
            at, old = _convoy_at(got, party, place)
            ed.put(at, _flagged(u["item_raw"][k], False), old=len(old))
        ed.text += f"; to the {PARTIES[party]} convoy: " + ", ".join(t.items[u["items"][k]["item"]] for k in positions)

    # the chain of the army, and anything else that names this place
    for other, index, value in ((before, 1, after), (after, 0, before)):
        if other:
            if other not in units or units[other]["links"][index] != me:
                raise RDError(f"{name}'s army chain does not read as expected; nothing was changed")
            ed.put(units[other]["at"] + 5 + index, [value])
    refs = unit_refs(sess, slot)
    if refs is None:
        ed.problems.append("the chapter data is laid out differently than expected, so a reference to this character may stay behind")
    else:
        data = sess.slot_bytes(slot)
        for at in refs:
            if data[at] == me:
                ed.put(at, [0])
    ed.put(u["at"], bytes(2), old=u["end"] - u["at"])
    return ed


# --- plans: armies (convoy, gold, bonus EXP) ---------------------------------------------------------------------------
def _party(party):
    if party not in (0, 1, 2):
        raise RDError("the army is 0 (Dawn Brigade), 1 (Crimea) or 2 (Greil Mercenaries)")
    return party


def _convoy_at(got, party, pos):
    """Offset in the slot of one convoy place, and its current bytes."""
    k = party * 100 + pos
    return got["convoy_at"] + sum(map(len, got["convoy_raw"][:k])), got["convoy_raw"][k]


def _stored(sess, slot, party, pos):
    got = sess.slot(slot)
    if not 0 <= pos < 100 or got["convoys"][_party(party)][pos] is None:
        raise RDError(f"there is no item in convoy place {pos + 1}")
    return got, got["convoys"][party][pos]


def plan_convoy_add(sess, slot, party, internal, uses=None):
    got = sess.slot(slot)
    free = next((k for k, it in enumerate(got["convoys"][_party(party)]) if it is None), None)
    if free is None:
        raise RDError(f"the {PARTIES[party]} convoy is full")
    data, uses, problems = _new_item(sess, slot, internal, uses)
    ed = Edit(slot, f"{PARTIES[party]} convoy: add {sess.tables.items[internal]} ({uses} uses)")
    ed.problems = problems
    if sess.tables.item_info[internal]["kind"] == "blow":
        ed.problems.append(f"{sess.tables.items[internal]} is a laguz's own attack; the game does not keep those in a convoy")
    at, old = _convoy_at(got, party, free)
    ed.put(at, data, old=len(old))
    return ed


def plan_convoy_uses(sess, slot, party, pos, uses):
    got, it = _stored(sess, slot, party, pos)
    _whole(uses, "uses", 1, 255)
    ed = Edit(slot, f"{PARTIES[party]} convoy: {_item_name(sess, it)} uses {it['uses']} -> {uses}")
    top = sess.tables.item_info[it["item"]]["max_uses"]
    if uses > top:
        ed.problems.append(f"{_item_name(sess, it)} has at most {top} uses")
    ed.put(it["at"] + 2, [uses])
    return ed


def plan_convoy_remove(sess, slot, party, pos):
    got, it = _stored(sess, slot, party, pos)
    ed = Edit(slot, f"{PARTIES[party]} convoy: remove {_item_name(sess, it)}")
    at, old = _convoy_at(got, party, pos)
    ed.put(at, EMPTY_ITEM, old=len(old))
    return ed


def plan_gold(sess, slot, party, value):
    got = sess.slot(slot)
    _party(party)
    _whole(value, "gold", 0, 0xFFFFFFFF)
    ed = Edit(slot, f"{PARTIES[party]}: gold {got['gold'][party]:,} -> {value:,}")
    total = sum(got["gold"]) - got["gold"][party] + value
    if total > GOLD_MAX:
        ed.problems.append(f"the three armies together would have {total:,} gold; the game allows {GOLD_MAX:,}")
    ed.put(got["gold_at"] + 4 * party, struct.pack(">I", value))
    return ed


def plan_bonus(sess, slot, party, value):
    got = sess.slot(slot)
    _party(party)
    if not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1e9:
        raise RDError("bonus EXP must be a number from 0 up")
    ed = Edit(slot, f"{PARTIES[party]}: bonus EXP {got['bonus'][party]:,.1f} -> {value:,.1f}")
    total = sum(got["bonus"]) - got["bonus"][party] + value
    if total > BONUS_MAX:
        ed.problems.append(f"the three armies together would have {total:,.0f} bonus EXP; the game allows {BONUS_MAX:,}")
    ed.put(got["bonus_at"] + 4 * party, struct.pack(">f", value))
    return ed


# --- command line ----------------------------------------------------------------------------------------------------------------
def _number(text, what, kind=int):
    try:
        return kind(str(text).replace(",", ""))
    except ValueError:
        raise RDError(f"{what}: {text!r} is not a number")


def plan_from_words(sess, slot, command, args):
    def need(n, extra=0):
        if not n <= len(args) <= n + extra:
            raise RDError(f"{command}: wrong number of words (see rd_edit.py --help)")

    def party(text):
        if text.lower() not in PARTY_WORDS:
            raise RDError("the army is dawn, crimea or greil")
        return PARTY_WORDS[text.lower()]

    def position(text):
        return _number(text, "position") - 1

    simple = dict(level=plan_level, exp=plan_exp, hp=plan_hp, gauge=plan_gauge)
    if command in simple:
        need(2)
        return simple[command](sess, slot, sess.find_unit(slot, args[0]), _number(args[1], command))
    if command == "stats":
        need(9)
        return plan_stats(sess, slot, sess.find_unit(slot, args[0]), [_number(a, "stat") for a in args[1:]])
    if command == "rank":
        if len(args) < 3 or len(args) % 2 == 0:
            raise RDError("rank: give UNIT, then pairs of WEAPON LETTER")
        lower = [w.lower() for w in WEAPONS]
        changes = {}
        for weapon, letter in zip(args[1::2], args[2::2]):
            if weapon.lower() not in lower:
                raise RDError(f"unknown weapon type {weapon!r}: {', '.join(WEAPONS)}")
            changes[lower.index(weapon.lower())] = letter.upper()
        return plan_ranks(sess, slot, sess.find_unit(slot, args[0]), changes)
    if command == "give":
        need(2, 1)
        return plan_item_add(sess, slot, sess.find_unit(slot, args[0]), find_item(sess.tables, args[1]),
                             _number(args[2], "uses") if len(args) > 2 else None)
    if command in ("take", "equip", "unequip"):
        need(2)
        plan = dict(take=plan_item_remove, equip=plan_item_equip, unequip=plan_item_unequip)[command]
        return plan(sess, slot, sess.find_unit(slot, args[0]), position(args[1]))
    if command == "remove":
        need(1, 1)
        n = sess.find_unit(slot, args[0])
        if len(args) > 1 and args[1].lower() == "drop":
            return plan_remove(sess, slot, n, keep_items=False)
        return plan_remove(sess, slot, n, party=party(args[1]) if len(args) > 1 else None)
    if command == "class":
        need(2)
        return plan_class(sess, slot, sess.find_unit(slot, args[0]), find_class(sess.tables, args[1]))
    if command == "promote":
        need(1)
        return plan_promote(sess, slot, sess.find_unit(slot, args[0]))
    if command in ("learn", "forget"):
        need(2)
        plan = plan_skill_add if command == "learn" else plan_skill_remove
        return plan(sess, slot, sess.find_unit(slot, args[0]), find_skill(sess.tables, args[1]))
    if command == "uses":
        need(3)
        return plan_item_uses(sess, slot, sess.find_unit(slot, args[0]), position(args[1]), _number(args[2], "uses"))
    if command in ("gold", "bexp"):
        need(2)
        if command == "gold":
            return plan_gold(sess, slot, party(args[0]), _number(args[1], "gold"))
        return plan_bonus(sess, slot, party(args[0]), _number(args[1], "bonus EXP", float))
    if command == "convoy-add":
        need(2, 1)
        return plan_convoy_add(sess, slot, party(args[0]), find_item(sess.tables, args[1]),
                               _number(args[2], "uses") if len(args) > 2 else None)
    if command == "convoy-uses":
        need(3)
        return plan_convoy_uses(sess, slot, party(args[0]), position(args[1]), _number(args[2], "uses"))
    if command == "convoy-remove":
        need(2)
        return plan_convoy_remove(sess, slot, party(args[0]), position(args[1]))
    raise RDError(f"unknown command {command!r} (see rd_edit.py --help)")


def main(argv):
    force = "--force" in argv
    argv = [a for a in argv if a != "--force"]
    if len(argv) < 4 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    src, dst, slot, command, args = Path(argv[0]), Path(argv[1]), argv[2], argv[3], argv[4:]
    try:
        if dst.resolve() == src.resolve() or (dst.exists() and dst.samefile(src)):
            raise RDError("refusing to overwrite the input file; give a different OUT path")
        sess = Session(src.read_bytes(), rd_data.Data())
        ed = plan_from_words(sess, _number(slot, "slot"), command, args)
        if ed.problems and not force:
            raise RDError("not written:\n  " + "\n  ".join(ed.problems) + "\n(pass --force to write it anyway)")
        for p in ed.problems:
            print("warning (--force):", p)
        sess.apply(ed)
        report = sess.write(dst)
    except (RDError, ValueError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    print(ed.text)
    print(f"wrote {dst}: {report['bytes_changed']} bytes differ; " + ("read back OK" if report["ok"] else "PROBLEM: " + "; ".join(report["wrong"])))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
