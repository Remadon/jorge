#!/usr/bin/env python3
"""Unit editing for Fire Emblem: Path of Radiance saves: stats (with class caps) and class changes.

Stats (verified on Ike's status screen and 259 unit records): displayed stat = person base + class base + gain, all SIGNED bytes, order
HP, Str, Mag, Skl, Spd, Lck, Def, Res; the gains are unit record bytes 26..33 and the current HP is byte 23. The game clamps every total to the
class cap (class record +76..83, routine 0x8003712c), so a unit can never legally exceed it. Class caps and base stats differ between the male
and the female record of a class (16 of 34 pairs differ in caps), so "gender" is a real mechanic through separate /F class records.
Growth rates are NOT in the save (the level-up roll at 0x80034130 reads them from the person record on the disc).

Class change: modelled on the game's own promotion routine (0x8003d2c4):
  skills &= ~old class skills;  class = new;  skills |= new class skills;  if the unit has no Shove, clear Smite;
  (extra, from unit-creation code 0x8001a964 and 245/245 records: Shove is set exactly when the unit lacks `twice`, so Jorge keeps that true);
  weapon exp[i] = max(exp[i], class minimum from the class rank string, E 1, D 31, C 71, B 121, A 181, S 251);
  promotion only: level = 1, exp = 0, growth-carry array halved, flag 0x00040000 cleared.
Tested against the real Ranger -> Lord promotion of Ike in a save (tests/test_units.py). Models and animations are chosen per CLASS
(disc folders ymu/ and zu/), so a changed unit looks like that class's standard body; the character's portrait stays.
"""
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import economy as E  # noqa: E402
import gci  # noqa: E402

STATS = gci.STAT_NAMES
UNIT = gci.UNIT_BYTES
RANK_EXP = {"E": 1, "D": 31, "C": 71, "B": 121, "A": 181, "S": 251}
SKILL_FEMALE, SKILL_TWICE, SKILL_SHOVE, SKILL_SMITE = 1, 3, 68, 69
# A '*' in a class's 9-character rank string (sword lance axe bow fire thunder wind staff KNIFE) is a weapon type the player may add on promotion:
# the promotion screen (state machine at 0x801edd54, jump table at 0x802aa7ac) sets one equip skill: sword 36, lance 37, axe 38, bow 39, staff 40, knife 34.
STAR_SKILL = {0: 36, 1: 37, 2: 38, 3: 39, 7: 40, 8: 34}
STAR_NAME = {0: "Sword", 1: "Lance", 2: "Axe", 3: "Bow", 7: "Staff", 8: "Knife"}
FLAG_PROMOTION_CLEAR = 0x00040000


class UnitError(Exception):
    """A request that cannot be honoured at all. Not overridable."""


# --- game data ---------------------------------------------------------------------------------------------------------------
def load_classes():
    """The 115 classes: dict(index, id, name, internal, base, cap, mv, wt, build, capacity, race, body, rank, min_exp, skills, female, twin, promote_to)."""
    b = gci.game_file("FE8Data.bin")
    if b is None:
        return None
    st = gci.load_stats()
    names = gci.load_names()["job"]
    sid = {m.start() - 0x20: m.group().decode() for m in re.finditer(rb"(?<![A-Za-z0-9_])SID_[A-Z0-9_/]+(?=\0)", b)}
    jid = {m.start() - 0x20: m.group().decode() for m in re.finditer(rb"(?<![A-Za-z0-9_])JID_[A-Z0-9_/]+(?=\0)", b)}
    skill_index = {}
    for k in range(gci.N_SKILLS):
        skill_index[sid.get(gci.u32(b, 0xE398 + 40 * k), "?")] = k

    def cstr(v):
        o = v + 0x20
        e = b.find(b"\0", o) if 0 <= o < len(b) else -1
        s = b[o:e] if e > o else b""
        return s.decode("ascii") if s and len(s) < 24 and all(32 <= c < 127 for c in s) else ""

    out = []
    for k in range(115):
        o = 0x6FC4 + 100 * k
        rank = cstr(gci.u32(b, o + 20))
        skills = frozenset(skill_index[sid[v]] for j in range(0, 100, 4) for v in [gci.u32(b, o + j)]
                           if v in sid and sid[v] in skill_index)
        out.append(dict(index=k, id=k + 1, name=names[k], internal=jid.get(gci.u32(b, o), "?")[4:], rank=rank,
                        min_exp=[RANK_EXP.get(ch, 0) for ch in rank[:8]].__add__([0] * (8 - len(rank[:8]))),
                        base=st["class_base"][k], cap=st["class_cap"][k], mv=st["class_mv"][k], wt=st["class_wt"][k],
                        build=st["class_build"][k], capacity=st["class_capacity"][k], race=cstr(gci.u32(b, o + 44)),
                        body=cstr(gci.u32(b, o + 48)), skills=skills, promote_to=jid.get(gci.u32(b, o + 12), "")[4:] or None,
                        stars=[i for i, ch in enumerate(rank[:9]) if ch == "*"], move_type=b[o + 66]))
    by = {c["internal"]: c for c in out}
    for c in out:
        c["female"] = c["internal"].endswith("/F")
        twin = by.get(c["internal"][:-2] if c["female"] else c["internal"] + "/F")
        c["twin"] = twin["index"] if twin else None
    return out


# --- reading one unit ----------------------------------------------------------------------------------------------------------
def unit_bytes(sv, pid):
    off = sv.rec[pid]
    return bytes(sv.raw[off:off + UNIT])


def equipped_accessory(r):
    """Item id of the unit's worn accessory: the first of item slots 5-8 with the equipped flag, which is what the game's 0x80037c20 returns.
    0 when nothing is worn. `r` is the unit record."""
    for k in range(4, 8):
        iid, _, flags = struct.unpack_from(">HBB", r, INV_OFF + 4 * k)
        if iid and flags & gci.EQUIPPED:
            return iid
    return 0


def accessory_of(game, r):
    """(item dict or None, 8 growth modifiers) for the worn accessory. Level-up adds these to the growth rates (0x80034130)."""
    iid = equipped_accessory(r)
    if not iid:
        return None, [0] * 8
    items = getattr(game, "items", None) or gci.load_items()
    it = items[iid - 1]
    return it, list(it["growth"])


def body_in_class(game, r, class_id):
    """(move, weight, build) the unit with record `r` would have in class `class_id` (see gci.body_stats)."""
    moved = bytearray(r)
    struct.pack_into(">H", moved, 2, class_id)
    return gci.body_stats(game.stats, bytes(moved))


def unit_ctx(sv, game, pid):
    """Everything the stat/class editors need about one unit."""
    r = unit_bytes(sv, pid)
    accessory, bonus = accessory_of(game, r)
    job = struct.unpack_from(">H", r, 2)[0]
    cl = game.classes[job - 1]
    person = sv.person(pid)                                    # `pid` is the unit key; several units can share a person
    base_p = game.stats["person_base"][person - 1]
    gains = list(struct.unpack_from(">8b", r, 26))
    totals = [base_p[i] + cl["base"][i] + gains[i] for i in range(8)]
    return dict(pid=pid, name=sv.pid_label(pid), job=job, cls=cl, person_base=base_p, gains=gains, totals=totals,
                record=r, body=gci.body_stats(game.stats, r),
                hp_now=r[23], level=r[9], exp=r[10], skills=set(gci.unit_skills(r)), female=SKILL_FEMALE in gci.unit_skills(r),
                weapon_exp=list(r[90:98]), carry=list(r[34:42]), flags=struct.unpack_from(">I", r, 15)[0],
                growth=list(game.stats["person_growth"][person - 1]), accessory=accessory, growth_bonus=bonus,
                person_skills=set(game.person_skills[person - 1]) if getattr(game, "person_skills", None) else set())


# --- stats -----------------------------------------------------------------------------------------------------------------------
def plan_stats(sv, game, pid, targets):
    """Set the eight displayed stats (HP..Res) to `targets`. Gains are recomputed (target - person base - class base) and the current HP follows
    a changed maximum. Problems (overridable): a stat above the class cap. Impossible: below 0, or a gain outside a signed byte."""
    ctx = unit_ctx(sv, game, pid)
    cl = ctx["cls"]
    if len(targets) != 8:
        raise UnitError("give all eight stats")
    ed = E.Edit(f"{ctx['name']}: stats " + "/".join(str(t) for t in ctx["totals"]) + " -> " + "/".join(str(t) for t in targets))
    new_gains = []
    for i, t in enumerate(targets):
        if t < 0:
            raise UnitError(f"{STATS[i]} cannot be below 0")
        g = t - ctx["person_base"][i] - cl["base"][i]
        if not -128 <= g <= 127:
            raise UnitError(f"{STATS[i]} {t} needs a stored gain of {g}, outside what the save can hold (-128..127)")
        new_gains.append(g)
        if t > cl["cap"][i]:
            ed.problems.append(f"{STATS[i]} {t} is above the {cl['name']} cap of {cl['cap'][i]} (the game clamps totals to the class cap)")
    off = sv.rec[pid]
    ed.writes.append((off + 26, struct.pack(">8b", *new_gains)))
    old_hp_max, new_hp_max = ctx["totals"][0], targets[0]
    if new_hp_max != old_hp_max:
        hp = new_hp_max if ctx["hp_now"] >= old_hp_max else min(ctx["hp_now"], new_hp_max)
        ed.writes.append((off + 23, bytes([max(1, min(hp, 255))])))
    ed.changed = [i for i in range(8) if targets[i] != ctx["totals"][i]]
    return ed


# --- class change ----------------------------------------------------------------------------------------------------------------
def class_problems(ctx, new):
    """Compatibility warnings for giving this unit class `new` (all overridable)."""
    p = []
    old = ctx["cls"]
    if new["race"] != old["race"]:
        p.append(f"{new['name']} is a '{new['race']}' class and {old['name']} is '{old['race']}': races do not mix (different body, animations)")
    if ctx["female"] and not new["female"] and new["twin"] is not None:
        p.append(f"{ctx['name']} is female and {new['name']} has a separate female class record ({new['name']} /F): this is the male one")
    if not ctx["female"] and new["female"]:
        p.append(f"{ctx['name']} is male and {new['name']} is a female class record")
    if new["id"] == old["id"]:
        p.append("that is already the unit's class")
    return p


def plan_class_change(sv, game, pid, new_id, promote=False, star=None):
    """Give the unit class `new_id` (1-based) the way the game's promotion routine does (see module docstring)."""
    ctx = unit_ctx(sv, game, pid)
    if not 1 <= new_id <= len(game.classes):
        raise UnitError(f"class {new_id} does not exist")
    old, new = ctx["cls"], game.classes[new_id - 1]
    off = sv.rec[pid]
    ed = E.Edit(f"{ctx['name']}: class {old['name']} -> {new['name']}" + (" (as a promotion)" if promote else ""))
    ed.problems += class_problems(ctx, new)
    ed.writes.append((off + 2, struct.pack(">H", new["id"])))

    skills = (ctx["skills"] - old["skills"]) | new["skills"]
    # Shove is not a class skill: the game's unit-creation code (0x8001a964) gives it to every unit WITHOUT `twice` (the mounted/flying skill), and
    # all 245 unit records of the test saves obey "twice <=> no Shove". The game's own class change only ORs/clears class skills, so Shove would
    # go stale; keep the rule true. Smite needs Shove (0x8003d388: no Shove -> Smite cleared).
    if SKILL_TWICE in skills:
        skills.discard(SKILL_SHOVE)
    else:
        skills.add(SKILL_SHOVE)
    if SKILL_SHOVE not in skills:
        skills.discard(SKILL_SMITE)

    if star is not None:
        if star not in new["stars"] or star not in STAR_SKILL:
            raise UnitError(f"{new['name']} offers no extra weapon at position {star}")
        skills.add(STAR_SKILL[star])
        ed.text += f" + {STAR_NAME[star]}"
    words = [0, 0, 0, 0]
    for i in skills:
        words[i >> 5] |= 1 << (i & 31)
    ed.writes.append((off + 42, struct.pack(">4I", *words)))
    ed.skills_removed = sorted((ctx["skills"] - skills))
    ed.skills_added = sorted((skills - ctx["skills"]))
    # The beast gauge follows the form, as when the game itself changes it (0x8003be50: full on entering beast form, empty on leaving).
    # Without this a unit put into a beast-form class with an empty gauge turns back at the next turn start.
    gauge, beast = ctx["record"][GAUGE_BYTE], SK_LYCANTHROPE in skills
    if SK_ANIMALIZE not in skills or beast != (SK_LYCANTHROPE in ctx["skills"]):
        want = GAUGE_MAX if beast and SK_ANIMALIZE in skills else 0
        if gauge != want:
            ed.writes.append((off + GAUGE_BYTE, bytes([want])))
            ed.text += f" (beast gauge {gauge} -> {want})"
    wexp = [max(ctx["weapon_exp"][i], new["min_exp"][i], 1 if star == i else 0) for i in range(8)]
    ed.writes.append((off + 90, bytes(wexp)))
    ed.weapon_raised = [i for i in range(8) if wexp[i] != ctx["weapon_exp"][i]]

    base_p = ctx["person_base"]
    gains = list(ctx["gains"])
    clamped = []
    for i in range(8):                       # keep every total inside 0..new cap, as the game's stat routine would
        total = base_p[i] + new["base"][i] + gains[i]
        want = min(max(total, 0), new["cap"][i])
        if want != total:
            gains[i] += want - total
            clamped.append(STATS[i])
    ed.clamped = clamped
    if gains != ctx["gains"]:
        ed.writes.append((off + 26, struct.pack(">8b", *gains)))
    totals = [base_p[i] + new["base"][i] + gains[i] for i in range(8)]
    ed.new_totals = totals
    old_hp_max = ctx["totals"][0]
    if totals[0] != old_hp_max:
        hp = totals[0] if ctx["hp_now"] >= old_hp_max else min(ctx["hp_now"], totals[0])
        ed.writes.append((off + 23, bytes([max(1, min(hp, 255))])))
    if promote:
        ed.writes.append((off + 9, bytes([1])))
        ed.writes.append((off + 10, bytes([0])))
        ed.writes.append((off + 34, bytes(x // 2 for x in ctx["carry"])))
        flags = ctx["flags"] & ~FLAG_PROMOTION_CLEAR
        ed.writes.append((off + 15, struct.pack(">I", flags)))
    return ed


def class_options(game, ctx):
    """[(class dict, [warnings])] for every class, best matches first (used by the class picker)."""
    out = [(c, class_problems(ctx, c)) for c in game.classes]
    out.sort(key=lambda x: (len(x[1]), x[0]["name"].lower()))
    return out


# --- level and experience --------------------------------------------------------------------------------------------------------------
def plan_level(sv, game, pid, level, exp=None):
    """Set the unit's level (1..20) and experience (0..99; default 0, or 255 for a unit at level 20 that has nothing left to gain, as the game stores it)."""
    ctx = unit_ctx(sv, game, pid)
    if not 1 <= level <= 20:
        raise UnitError("level must be from 1 to 20")
    if exp is None:
        import levelup as _lv
        exp = 255 if level == 20 and not _lv.promotion_target(game, ctx["cls"], ctx["skills"]) else 0
    if not (0 <= exp <= 99 or exp == 255):
        raise UnitError("experience must be 0 to 99 (255 at the level cap)")
    ed = E.Edit(f"{ctx['name']}: level {ctx['level']} -> {level}" + (f", exp {ctx['exp']} -> {exp}" if exp != ctx["exp"] else ""))
    ed.writes.append((sv.rec[pid] + 9, bytes([level, exp])))
    return ed


# --- skills ----------------------------------------------------------------------------------------------------------------------------
INTERNAL_NOTES = {
    0: "Protagonist flag (Ike has it). The game most likely treats the loss of a unit with this flag as a defeat; Jorge has not tested that.",
    1: "Gender flag. It matches the class: the game keeps it on exactly the units whose class is a female (/F) record.",
    2: "Marks a promoted class. Every promoted class lists it; Ike gained it when he became a Lord.",
    3: "Mounted/flying class flag. The game gives Shove to every unit that does not have it (all 245 test records agree).",
    4: "Flying class flag.",
    5: "Village-destroying flag (bandit/thief classes carry it).",
    6: "Boss flag set by chapter data.",
    7: "Final-boss flag set by chapter data.",
    8: "Laguz transformation flag.", 9: "Laguz transformation flag.", 10: "Laguz transformation flag.",
    33: "Lets a laguz-fang weapon be equipped.", 36: "Lets the unit equip swords (chosen on the promotion screen for classes with a * sword rank).",
    37: "Lets the unit equip lances (a promotion choice).", 38: "Lets the unit equip axes (a promotion choice).",
    39: "Lets the unit equip bows (a promotion choice).", 40: "Lets the unit equip staves (a promotion choice, e.g. Sage).",
    68: "Hidden Shove ability. The game gives it to every unit that lacks `twice`.",
    77: "Scripted class change pending (Ike as a Ranger, Sothe as a Thief carry it; Ike lost it when he promoted).",
}


def load_skill_info(msgs=None):
    """98 dicts: index, internal, name, cost, icon (0 = none), kind ('equip' scroll skills with a capacity cost, 'ability' shown on the status screen
    at no cost, 'internal' flags and unused skills), help (the game's own description, '' when it has none)."""
    import re as _re
    b = gci.game_file("FE8Data.bin")
    if b is None:
        return None
    msgs = msgs if msgs is not None else gci.load_messages()
    names = gci.load_skills()
    sid = {m.start() - 0x20: m.group().decode() for m in _re.finditer(rb"(?<![A-Za-z0-9_])SID_[A-Z0-9_/]+(?=\0)", b)}

    def cstr(v):
        o = v + 0x20
        e = b.find(b"\0", o) if 0 <= o < len(b) else -1
        s = b[o:e] if e > o else b""
        return s.decode("latin1") if s and len(s) < 60 and all(32 <= c < 127 for c in s) else ""
    out = []
    for k in range(gci.N_SKILLS):
        o = 0xE398 + 40 * k
        icon, cost = b[o + 25], b[o + 26]
        text = msgs.get(cstr(gci.u32(b, o + 12)), "")
        text = _re.sub(r"#C\d+", "", text).replace("\n", " ")
        text = _re.sub(r"\s+", " ", text).strip()
        kind = "equip" if cost and icon else "ability" if icon else "internal"
        out.append(dict(index=k, internal=sid.get(gci.u32(b, o), "?")[4:], name=names[k][0], cost=cost, icon=icon, kind=kind,
                        help=text or INTERNAL_NOTES.get(k, "")))
    return out


def load_person_skills():
    """Per person (index = pid - 1): the set of skill indices their person record lists (innate skills like Wrath, Aether's hero, ...)."""
    import re as _re
    b = gci.game_file("FE8Data.bin")
    if b is None:
        return None
    sidx = {gci.u32(b, 0xE398 + 40 * k): k for k in range(gci.N_SKILLS)}
    return [{sidx[v] for j in range(0, PERSON_SIZE, 4) for v in [gci.u32(b, PERSON_START + PERSON_SIZE * p + j)] if v in sidx} for p in range(340)]


PERSON_START, PERSON_SIZE = 0x2C, 84


def skill_source(ctx, k):
    """'class', 'person', 'rule' (female and Shove, which the game derives from gender and `twice`) or 'added' for a skill the unit has."""
    return "class" if k in ctx["cls"]["skills"] else "person" if k in ctx["person_skills"] else "rule" if k in (SKILL_FEMALE, SKILL_SHOVE) else "added"


def capacity_used(game, skills):
    return sum(game.skill_info[k]["cost"] for k in skills)


def plan_skills(sv, game, pid, new_skills):
    """Give the unit exactly the skills in `new_skills` (indices). Problems (overridable): over capacity, stale Shove/Smite/female rules,
    hero/boss-type scripted flags, removing what the class or person record grants."""
    ctx = unit_ctx(sv, game, pid)
    new = set(int(k) for k in new_skills)
    if any(not 0 <= k < gci.N_SKILLS for k in new):
        raise UnitError("no such skill")
    old, cls, info = ctx["skills"], ctx["cls"], game.skill_info
    sn = lambda k: info[k]["name"]
    added, removed = sorted(new - old), sorted(old - new)
    ed = E.Edit(f"{ctx['name']}: skills " + (" ".join([f"+{sn(k)}" for k in added] + [f"-{sn(k)}" for k in removed]) or "unchanged"))
    words = [0, 0, 0, 0]
    for k in new:
        words[k >> 5] |= 1 << (k & 31)
    ed.writes.append((sv.rec[pid] + 42, struct.pack(">4I", *words)))
    ed.added, ed.removed = added, removed
    used, cap = capacity_used(game, new), game.stats["class_capacity"][ctx["job"] - 1]
    ed.capacity = (used, cap)
    if used > cap and used > capacity_used(game, old):
        ed.problems.append(f"the skills cost {used} capacity but the {cls['name']} class has {cap}")
    if SKILL_SMITE in new and SKILL_SHOVE not in new:
        ed.problems.append("Smite needs Shove: the game clears Smite on a unit without Shove")
    if (SKILL_TWICE in new) == (SKILL_SHOVE in new) and (SKILL_TWICE in new) != (SKILL_TWICE in old) or (SKILL_SHOVE in new) != (SKILL_SHOVE in old) and (SKILL_TWICE in new) == (SKILL_SHOVE in new):
        ed.problems.append("the game gives Shove to every unit without `twice` (and never to one with it); every unit in the test saves follows that")
    if (SKILL_FEMALE in new) != cls["female"] and cls["twin"] is not None and SKILL_FEMALE in (set(added) | set(removed)):
        ed.problems.append(f"the female flag does not match the {cls['name']} class record")
    for k in added:
        if info[k]["kind"] == "internal" and k not in cls["skills"] and k not in ctx["person_skills"] and k not in (SKILL_SHOVE, SKILL_SMITE, SKILL_TWICE, SKILL_FEMALE):
            ed.problems.append(f"'{sn(k)}' is an internal flag the game sets itself" + (f" ({info[k]['help']})" if info[k]["help"] else ""))
    for k in removed:
        if k in cls["skills"] and info[k]["kind"] != "internal":
            ed.problems.append(f"{sn(k)} comes with the {cls['name']} class; it comes back whenever the unit changes class")
    return ed


# --- inventory -------------------------------------------------------------------------------------------------------------------------
INV_OFF, INV_SLOTS = 58, 8


def read_inventory(sv, pid):
    """[(item id, uses, flags)] for the 8 slots (item id 0 = empty)."""
    off = sv.rec[pid] + INV_OFF
    return [struct.unpack_from(">HBB", sv.raw, off + 4 * k) for k in range(INV_SLOTS)]


def _inv_item_problems(game, ctx, it, uses):
    p = E._item_problems(it, uses)
    p = [x for x in p if "convoy" not in x]
    if it["kind"] == "fang" and ctx["cls"]["race"] == "human":
        p.append(f"{it['name']} is a laguz weapon and {ctx['name']} is human")
    return p


def inv_group(it):
    """Slots a kind of item may occupy: weapons and staves 0-3, everything else (items and accessories) 4-7. 491 unit records in the test saves obey
    this and keep each group free of gaps."""
    return range(4, 8) if it["kind"] in ("item", "acc") else range(0, 4)


# Skill indices the equip test 0x800940b0 asks for
SK_HERO, SK_HIGHER, SK_FINAL, SK_ANIMALIZE, SK_KNIFE, SK_LIGHT, SK_SHOOT = 0, 2, 7, 8, 34, 35, 79
SK_ROD_ACCESS = 40
WEAPON_KINDS = ("sword", "lance", "axe", "bow", "flame", "thunder", "wind", "rod")     # order of record bytes 90..97 and the class rank string
KIND_SKILL = {"sword": 36, "lance": 37, "axe": 38, "bow": 39, "rod": SK_ROD_ACCESS}    # skill that opens a type the class does not list
RANK_NEEDED = {"E": 1, "D": 31, "C": 71, "B": 121, "A": 181, "S": 251}                 # 0x8001ce78; N = any access
TAG_SKILL = {"heroonly": (SK_HERO, "only for the hero"), "beastonly": (SK_ANIMALIZE, "only for laguz"),
             "shootonly": (SK_SHOOT, "only for units with the shoot skill"), "eqA": (86, "a personal item of someone else"),
             "eqB": (87, "a personal item of someone else"), "eqC": (88, "a personal item of someone else"),
             "eqD": (93, "a personal item of someone else"), "finalonly": (SK_FINAL, "only for the final boss")}


def is_staff(it):
    """A healing/support staff. The game never keeps one as the weapon in hand (no staff in any save carries the equipped flag)."""
    return it["kind"] == "rod" and not it["might"]


def wield_problem(game, r, it):
    """Why the unit with record `r` cannot equip item `it` under the game's rules (0x800940b0), or None if it can."""
    skills = set(gci.unit_skills(r))
    cls = game.classes[struct.unpack_from(">H", r, 2)[0] - 1]
    kind = it["kind"]
    if kind == "item":
        return "it is not something that can be equipped"
    if not is_staff(it):                                        # staffs only take the rank test
        for tag, (skill, why) in TAG_SKILL.items():
            if tag in it["tags"] and skill not in skills:
                return why
        if "humanonly" in it["tags"] and cls["race"] != "human":
            return "only beorc can use it"
        if "eqrevA" in it["tags"] and 94 in skills:
            return "this unit is barred from it"
        if "blackonly" in it["tags"] and cls["internal"] != "BKNIGHT":
            return "only the Black Knight can use it"
        if kind == "acc":
            return None
        if kind == "knife":
            return None if SK_KNIFE in skills else "the unit cannot use knives"
        if kind == "fang":
            # 0x80094464 asks for `lycanthrope`, which only the transformed classes carry: it means "can attack with it right now".
            # Untransformed laguz keep their natural weapon flagged as equipped in every save, so belonging to a laguz is what counts here.
            return None if SK_ANIMALIZE in skills else "it is a laguz weapon"
        if kind == "rod" and SK_LIGHT not in skills:
            return "the unit cannot use light magic"
    if kind not in WEAPON_KINDS:
        return "it is not something that can be equipped"
    k = WEAPON_KINDS.index(kind)
    exp, label = r[90 + k], "staff / light" if kind == "rod" else kind
    if kind == "rod" and SK_ROD_ACCESS in skills:
        exp = min(exp, 121)
    else:
        listed = k < len(cls["rank"]) and cls["rank"][k] not in "-*"
        if not listed and KIND_SKILL.get(kind) not in skills:
            return f"the {cls['name']} class cannot use {label} weapons"
        exp = min(exp, 251 if SK_HIGHER in skills else 121)
    if exp < max(RANK_NEEDED.get(it["rank"], 0), 1):
        return f"needs {label} rank {it['rank'] if it['rank'] in RANK_NEEDED else 'E'}, the unit has {gci.rank_letter(r[90 + k]) if r[90 + k] else 'none'}"
    return None


def can_hold(game, r, it):
    """True if `it` can be the weapon in hand."""
    return it["kind"] not in ("item", "acc") and not is_staff(it) and wield_problem(game, r, it) is None


def _arrange_weapons(game, r, weapons, first=None):
    """The four weapon entries as the game keeps them: the weapon in hand sits in slot 1 with the equipped flag, no other weapon is flagged.
    `weapons` is the list of occupied entries in order; `first` is the index of the one to take in hand (None = the first the unit can use)."""
    if first is None:
        first = next((n for n, (iid, _, _) in enumerate(weapons) if can_hold(game, r, game.items[iid - 1])), None)
    plain = [(iid, uses, flags & ~gci.EQUIPPED) for iid, uses, flags in weapons]
    if first is not None:
        iid, uses, flags = plain.pop(first)
        plain.insert(0, (iid, uses, flags | gci.EQUIPPED))
    return plain + [(0, 0, 0)] * (4 - len(plain))


def _write_group(sv, pid, start, entries):
    return (sv.rec[pid] + INV_OFF + 4 * start, b"".join(struct.pack(">HBB", *x) for x in entries))


def plan_inv_equip(sv, game, pid, slot):
    """Take the weapon in `slot` (0-3) in hand, which moves it to slot 1, or put on the accessory in `slot` (4-7)."""
    ctx = unit_ctx(sv, game, pid)
    inv = read_inventory(sv, pid)
    iid, uses, flags = inv[slot]
    if not iid:
        raise UnitError(f"item slot {slot + 1} is empty")
    it = game.items[iid - 1]
    if it["kind"] == "item":
        raise UnitError(f"{it['name']} is not a weapon or an accessory")
    if is_staff(it):
        raise UnitError(f"{it['name']} is a staff; the game does not keep a staff as the equipped weapon")
    if flags & gci.EQUIPPED:
        raise UnitError(f"{it['name']} is already equipped")
    if it["kind"] == "acc":
        entries = [(i, u, (f | gci.EQUIPPED) if n == slot else (f & ~gci.EQUIPPED)) for n, (i, u, f) in enumerate(inv) if n >= 4]
        ed = E.Edit(f"{ctx['name']}: wear {it['name']}")
        ed.writes.append(_write_group(sv, pid, 4, entries))
        ed.slot = slot
    else:
        held = [n for n in range(4) if inv[n][0]]
        ed = E.Edit(f"{ctx['name']}: equip {it['name']}({uses})")
        ed.writes.append(_write_group(sv, pid, 0, _arrange_weapons(game, ctx["record"], [inv[n] for n in held], held.index(slot))))
        ed.slot = 0
    why = wield_problem(game, ctx["record"], it)
    if why:
        ed.problems.append(f"{ctx['name']} cannot use {it['name']}: {why}")
    return ed


def plan_inv_unequip(sv, game, pid, slot):
    """Take the weapon or accessory in `slot` out of use; it stays where it is. A unit with no weapon in hand fights with none
    (battle set-up 0x801a981c takes the flagged slot or nothing), so it cannot counter-attack."""
    ctx = unit_ctx(sv, game, pid)
    iid, uses, flags = read_inventory(sv, pid)[slot]
    if not iid:
        raise UnitError(f"item slot {slot + 1} is empty")
    it = game.items[iid - 1]
    if not flags & gci.EQUIPPED:
        raise UnitError(f"{it['name']} is not equipped")
    ed = E.Edit(f"{ctx['name']}: " + (f"take off {it['name']}" if slot >= 4 else f"unequip {it['name']}"))
    ed.writes.append((sv.rec[pid] + INV_OFF + 4 * slot, struct.pack(">HBB", iid, uses, flags & ~gci.EQUIPPED)))
    ed.slot = slot
    return ed


# --- turn state (battle suspends) --------------------------------------------------------------------------------------------------------
def has_acted(r):
    """True if the unit record says it has used its turn (the game draws it grey and will not take orders for it)."""
    return bool(r[gci.STATE_BYTE] & gci.ACTED)


def plan_acted(sv, game, pid, acted):
    """Mark one of your units as having moved this turn, or let it move again."""
    ctx = unit_ctx(sv, game, pid)
    r = ctx["record"]
    if gci.slot_info(bytes(sv.raw[gci.GCI_HDR:]), sv.base, sv.size)["type"] != gci.TYPE_SUSPEND:
        raise UnitError("only a battle suspend has a turn in progress")
    if r[4] != 0:
        raise UnitError(f"{ctx['name']} is not one of your units on the map. The game refreshes every unit whenever a phase ends, so "
                        "greying anyone else during your phase would be undone before their turn")
    if r[gci.STATE_BYTE] & gci.CARRIED:
        raise UnitError(f"{ctx['name']} is being carried")
    if has_acted(r) == bool(acted):
        raise UnitError(f"{ctx['name']} " + ("has already moved" if acted else "can already move"))
    state = r[gci.STATE_BYTE] | gci.ACTED if acted else r[gci.STATE_BYTE] & ~gci.ACTED
    ed = E.Edit(f"{ctx['name']}: " + ("marked as having moved this turn" if acted else "can move again this turn"))
    ed.writes.append((sv.rec[pid] + gci.STATE_BYTE, bytes([state])))
    return ed


def plan_hp(sv, game, pid, hp):
    """Set the hit points a unit on the map has right now (record byte 23), from 1 to its maximum. No equipment on the disc raises the
    maximum (only the Seraph Robe carries an HP bonus, and using it adds to the stat), and no saved unit is ever above it."""
    _need_battle(sv)
    ctx = unit_ctx(sv, game, pid)
    if ctx["record"][4] not in gci.ON_MAP_ARMIES:
        raise UnitError(f"{ctx['name']} is not on the map")
    most = ctx["totals"][0]
    if not 1 <= hp <= most:
        raise UnitError(f"{ctx['name']}'s health can be set from 1 to {most}, the maximum (the Units tab changes the maximum)")
    if hp == ctx["hp_now"]:
        raise UnitError(f"{ctx['name']} already has {hp} HP")
    ed = E.Edit(f"{ctx['name']}: HP {ctx['hp_now']} -> {hp} of {most}")
    ed.writes.append((sv.rec[pid] + 23, bytes([hp])))
    return ed


# --- the laguz transformation gauge ------------------------------------------------------------------------------------------------------
# Record byte 11 (unit +412), 0..20. Skill 8 (animalize) means the unit has one, skill 9 (lycanthrope, carried by the beast-form classes)
# tells the form, and with skill 10 (fixedbeast) the game reads the gauge as full and never moves it. It moves when its side's turn starts
# (0x8003bf5c: +4 in human form, -3 in beast form) and after a fight the unit survives (0x8003c038: +2 / -1). A move that ends at 20 or 0
# changes the form (0x8003be50 swaps class and class skills); writing the byte alone changes nothing until then. A worn Demi Band stops
# both moves (0x80091d74). The game sets the byte anew when it sets up a chapter (0x8002df8c).
GAUGE_BYTE, GAUGE_MAX = 11, 20
GAUGE_TURN_UP, GAUGE_TURN_DOWN = 4, 3
SK_LYCANTHROPE, SK_FIXEDBEAST = 9, 10
BAND_ITEM = "CHANGERING"                    # the Demi Band, the only item that stops the gauge
BAND_HELD = 0x00800000                      # flag word: the game's own note that a band holds the unit in beast form (0x80091cd8)


def beast_gauge(game, r):
    """None for a unit without a transformation gauge, else dict(value, shifted, fixed, band) for the unit record `r`."""
    skills = set(gci.unit_skills(r))
    if SK_ANIMALIZE not in skills:
        return None
    worn = accessory_of(game, r)[0]
    return dict(value=r[GAUGE_BYTE], shifted=SK_LYCANTHROPE in skills, fixed=SK_FIXEDBEAST in skills,
                band=bool(worn) and worn["internal"] == BAND_ITEM)


def gauge_outlook(g, value=None):
    """What the game will do with the gauge state `g` (from beast_gauge), optionally with another value, as one sentence."""
    value = g["value"] if value is None else value
    if g["fixed"]:
        return "Always in beast form: the game ignores the gauge."
    if g["band"]:
        return "The Demi Band is worn: the gauge does not move while it is on."
    form, change = ("beast", "changes back") if g["shifted"] else ("human", "changes into beast form")
    left, step = (value, GAUGE_TURN_DOWN) if g["shifted"] else (GAUGE_MAX - value, GAUGE_TURN_UP)
    if left <= 0:
        return f"In {form} form: {change} after its next fight, or when its side's next turn starts."
    turns = -(-left // step)
    when = "when its side's next turn starts" if turns == 1 else f"after {turns} more turn starts of its side"
    return f"In {form} form: {change} {when}, sooner if it fights."


def plan_gauge(sv, game, pid, value):
    """Set the transformation gauge of a laguz on the map, 0..20. The game changes the form itself, the next time a turn start or a fight
    leaves the gauge at its end, so filling a unit in human form does not transform it on the spot."""
    _need_battle(sv)
    ctx = unit_ctx(sv, game, pid)
    r = ctx["record"]
    if r[4] not in gci.ON_MAP_ARMIES:
        raise UnitError(f"{ctx['name']} is not on the map")
    g = beast_gauge(game, r)
    if g is None:
        raise UnitError(f"{ctx['name']} is not a laguz: there is no transformation gauge")
    if g["fixed"]:
        raise UnitError(f"{ctx['name']} is always in beast form; the game ignores the gauge")
    if not 0 <= value <= GAUGE_MAX:
        raise UnitError(f"{ctx['name']}'s gauge can be set from 0 to {GAUGE_MAX}")
    if value == g["value"]:
        raise UnitError(f"{ctx['name']}'s gauge is already {value}")
    ed = E.Edit(f"{ctx['name']}: beast gauge {g['value']} -> {value} of {GAUGE_MAX}")
    ed.writes.append((sv.rec[pid] + GAUGE_BYTE, bytes([value])))
    if g["band"]:
        ed.problems.append(f"{ctx['name']} wears the Demi Band, which stops the gauge from moving while it is on")
    return ed


# --- the battle map: moving, bringing in and copying units ---------------------------------------------------------------------------------
BENCH_ARMIES = (5, 6, 7)                # not deployed, fallen, set aside
MAP_ARMIES = {0: "blue (yours)", 1: "red (enemy)", 2: "green (other)", 3: "yellow (partner)"}
FLAGS_DEPLOYED = 0x00000400             # what a unit of yours that is out on the map carries (set at the start of a chapter, 0x8002e93c)
FLAGS_COMPUTER = 0x00080000             # set when the game creates a unit it controls (0x8003eae8); 0x20 is carried by many of them
R_AFFILIATION, R_FLAGS, R_STATUS, R_HP, R_RECORD, R_SUPPORT, R_AI, R_FACING = 8, 15, 19, 23, 98, 112, 122, 137


def _need_battle(sv):
    if gci.slot_info(bytes(sv.raw[gci.GCI_HDR:]), sv.base, sv.size)["type"] != gci.TYPE_SUSPEND:
        raise UnitError("only a battle suspend has a map with units on it")


def on_map(r):
    return r[4] in gci.ON_MAP_ARMIES and not r[gci.STATE_BYTE] & gci.CARRIED


def _flags(r):
    return struct.unpack_from(">I", r, R_FLAGS)[0]


def is_hidden(r):
    """True for a unit in one of the map armies that the game does not show (a carried unit does not count)."""
    return on_map(r) and bool(_flags(r) & gci.NOT_SHOWN)


def is_stranded(r):
    """Hidden because it still carries the marks of having fallen: in an army again, but invisible and untouchable."""
    return on_map(r) and bool(_flags(r) & (gci.DEFEATED | gci.FALLEN))


def _revive_flags(flags):
    """The flag word of a unit that is fully out on the field again."""
    return flags & ~(gci.NOT_SHOWN | gci.DIED | gci.ACTED | gci.CARRYING)


def _nearest_free(sv, battle_map, class_record, x, y):
    """The closest tile to x, y that a unit of this class can stand on and nobody else does."""
    reach = battle_map.width + battle_map.height
    for away in range(1, reach):
        for dx in range(-away, away + 1):
            for dy in {away - abs(dx), abs(dx) - away}:
                spot = (x + dx, y + dy)
                if battle_map.inside(*spot) and battle_map.passable(*spot, class_record["move_type"]) and unit_at(sv, *spot) is None:
                    return spot
    raise UnitError("there is no free tile to put the unit on")


def plan_unhide(sv, game, pid, battle_map=None):
    """Repair a unit that was brought back but still carries the fallen marks. It stays on its tile unless someone else has walked onto
    it meanwhile (an invisible unit blocks nobody in game); then it goes to the nearest free tile."""
    _need_battle(sv)
    ctx = unit_ctx(sv, game, pid)
    r = ctx["record"]
    if not is_stranded(r):
        raise UnitError(f"{ctx['name']} does not carry the marks of a fallen unit")
    flags = _revive_flags(_flags(r)) | (FLAGS_DEPLOYED if r[4] == 0 else 0)
    ed = E.Edit(f"{ctx['name']}: make visible in the battle again")
    here = (r[gci.MAP_X], r[gci.MAP_Y])
    sharing = [k for k in sv.rec if k != pid and on_map(unit_bytes(sv, k))
               and (unit_bytes(sv, k)[gci.MAP_X], unit_bytes(sv, k)[gci.MAP_Y]) == here]
    if sharing:
        if battle_map is None:
            raise UnitError(f"{sv.pid_label(sharing[0])} stands on {ctx['name']}'s tile; the map is needed to pick another")
        spot = _nearest_free(sv, battle_map, ctx["cls"], *here)
        ed.writes.append((sv.rec[pid] + gci.MAP_X, bytes(spot)))
        ed.text += f", on tile {spot[0]}, {spot[1]} because {sv.pid_label(sharing[0])} now stands on its old one"
    ed.writes.append((sv.rec[pid] + R_FLAGS, struct.pack(">I", flags)))
    if not r[R_HP]:
        ed.writes.append((sv.rec[pid] + R_HP, bytes([max(1, min(ctx["totals"][0], 255))])))
    return ed


def unit_at(sv, x, y):
    """Key of the unit standing on tile x, y, or None."""
    for key in sv.rec:
        r = unit_bytes(sv, key)
        if on_map(r) and (r[gci.MAP_X], r[gci.MAP_Y]) == (x, y):
            return key
    return None


def off_map(sv, battle_map):
    """Keys of units that are in one of the map armies but stand outside the map. The game can do this itself: a talk that moves a
    benched character into your army leaves them at their bench position, below every map (seen in game: a second Mia was on the map,
    and the recruit talk moved the benched one)."""
    out = []
    for key in sv.rec:
        r = unit_bytes(sv, key)
        if on_map(r) and not battle_map.inside(r[gci.MAP_X], r[gci.MAP_Y]):
            out.append(key)
    return out


def tile_problems(sv, battle_map, class_record, x, y, mover=None):
    """Checks a destination: raises for tiles nothing can be put on, returns the rule it bends otherwise."""
    if not battle_map.inside(x, y) or battle_map.at(x, y)[0] is None:
        raise UnitError(f"tile {x}, {y} is outside the map")
    other = unit_at(sv, x, y)
    if other is not None and other != mover:
        raise UnitError(f"{sv.pid_label(other)} already stands on tile {x}, {y}")
    if not battle_map.passable(x, y, class_record["move_type"]):
        return [f"a {class_record['name']} cannot normally stand on {battle_map.at(x, y)[0].lower()}"]
    return []


def plan_move(sv, game, pid, x, y, battle_map):
    """Put a unit that is on the map onto another tile. Whoever it is carrying goes along."""
    _need_battle(sv)
    ctx = unit_ctx(sv, game, pid)
    r = ctx["record"]
    if not on_map(r):
        raise UnitError(f"{ctx['name']} is not on the map")
    if (r[gci.MAP_X], r[gci.MAP_Y]) == (x, y):
        raise UnitError(f"{ctx['name']} is already on that tile")
    problems = tile_problems(sv, battle_map, ctx["cls"], x, y, mover=pid)
    outside = not battle_map.inside(r[gci.MAP_X], r[gci.MAP_Y])
    where = "outside the map" if outside else f"tile {r[gci.MAP_X]}, {r[gci.MAP_Y]}"
    ed = E.Edit(f"{ctx['name']}: move from {where} to {x}, {y} ({battle_map.at(x, y)[0]})")
    ed.writes.append((sv.rec[pid] + gci.MAP_X, bytes([x, y])))
    if outside and r[4] == 0:                       # never sent out properly: give it what a unit of yours out on the map carries
        ed.writes.append((sv.rec[pid] + R_FLAGS, struct.pack(">I", _revive_flags(_flags(r)) | FLAGS_DEPLOYED)))
    if r[gci.STATE_BYTE] & gci.CARRYING and r[7]:
        carried = next((k for k, index in sv.roster.items() if index + 1 == r[7]), None)
        if carried is not None:
            ed.writes.append((sv.rec[carried] + gci.MAP_X, bytes([x, y])))
    ed.problems += problems
    return ed


def bench(sv):
    """Keys of your characters who are in the save but not on the map."""
    return [k for k in sv.rec if unit_bytes(sv, k)[4] in BENCH_ARMIES]


def plan_deploy(sv, game, pid, x, y, battle_map):
    """Bring one of your characters who is not on the map into the battle on tile x, y."""
    _need_battle(sv)
    ctx = unit_ctx(sv, game, pid)
    r = bytearray(ctx["record"])
    if r[4] not in BENCH_ARMIES:
        raise UnitError(f"{ctx['name']} is not waiting on the bench")
    problems = tile_problems(sv, battle_map, ctx["cls"], x, y)
    ed = E.Edit(f"{ctx['name']}: bring into the battle on tile {x}, {y}")
    # take the unit out of its army's chain (bytes 5 / 6 are the roster numbers before and after it); an unlinked unit is appended
    # to its army when the suspend is loaded (0x80016628)
    by_number = {index + 1: k for k, index in sv.roster.items()}
    before, after = r[5], r[6]
    if before in by_number:
        ed.writes.append((sv.rec[by_number[before]] + 6, bytes([after])))
    if after in by_number:
        ed.writes.append((sv.rec[by_number[after]] + 5, bytes([before])))
    if r[4] == 6:
        problems.append(f"{ctx['name']} has fallen; bringing them back is something the game never does")
    elif r[4] == 7:
        problems.append(f"{ctx['name']} is set aside by the story; the game may not expect them here")
    r[4], r[5], r[6], r[7] = 0, 0, 0, 0
    r[gci.MAP_X], r[gci.MAP_Y] = x, y
    struct.pack_into(">I", r, R_FLAGS, _revive_flags(_flags(r)) | FLAGS_DEPLOYED)
    r[R_STATUS:R_STATUS + 4] = bytes(4)
    if not r[R_HP]:
        r[R_HP] = max(1, min(ctx["totals"][0], 255))
    ed.writes.append((sv.rec[pid], bytes(r)))
    ed.problems += problems
    ed.key = pid
    return ed


def _unit_slots(sv):
    """(slot bytes, [offset of every one of the 159 unit slots], their occupancy, end of the last section)."""
    s = bytes(sv.raw[gci.GCI_HDR + sv.base: gci.GCI_HDR + sv.base + sv.size])
    sec, _ = gci.parse_sections(s)
    at, offsets, used = sec["UNIP"][1], [], []
    for _ in range(gci.UNIT_SLOTS):
        offsets.append(at)
        used.append(struct.unpack_from(">H", s, at)[0] != 0)
        at += gci.UNIT_BYTES if used[-1] else 2
    return s, offsets, used, sec["T  T"][1] + gci.TT_BODY


def _donor(sv, army):
    """A unit of `army` that is on the map (an ordinary one if there is one), whose orders and facing a new unit can copy."""
    there = [unit_bytes(sv, k) for k in sv.rec if unit_bytes(sv, k)[4] == army]
    plain = [r for r in there if not struct.unpack_from(">I", r, R_FLAGS)[0] & 0x100]
    return (plain or there or [None])[0]


PLAYER_ARMIES = (0,) + BENCH_ARMIES
MY_LIMIT = gci.unit_capacity(0x4000)    # your characters (fallen included) that a save between chapters has room for
BATTLE_LIMIT = gci.unit_capacity(0x6000)    # units of all armies that a suspend has room for (fewer than the 159 roster slots)
ROOM_WANTED = 30                        # free places below which reinforcements become a risk


def roster_use(sv):
    """(units of all armies in the save, how many of them are yours)."""
    return len(sv.rec), sum(unit_bytes(sv, k)[4] in PLAYER_ARMIES for k in sv.rec)


def plan_new_unit(sv, game, template, army, x, y, battle_map):
    """Add a new unit to the battle as a copy of `template` (any unit in this save): same character, class, level, stats, skills and
    items, in army `army` on tile x, y. A computer army's copy takes its orders (AI) from a unit already in that army, or failing that
    from an enemy. The record gets a roster slot of its own; the later sections of the slot move down to make room."""
    _need_battle(sv)
    if army not in MAP_ARMIES:
        raise UnitError("a unit can join the blue, red, green or yellow army")
    ctx = unit_ctx(sv, game, template)
    problems = tile_problems(sv, battle_map, ctx["cls"], x, y)
    total, mine = roster_use(sv)
    if army == 0 and mine >= MY_LIMIT:
        raise UnitError(f"you already have {mine} characters. A save made between chapters has room for {MY_LIMIT}, and the game does "
                        "not check: one more would spoil that save")
    left = BATTLE_LIMIT - total - 1
    if 0 <= left < ROOM_WANTED:
        problems.append(f"only {left} more units would fit. The game takes a free place for every reinforcement without checking "
                        "that there is one")
    s, offsets, used, end = _unit_slots(sv)
    last = max(i for i, u in enumerate(used) if u)
    free = next((i for i in range(last + 1, gci.UNIT_SLOTS) if not used[i]), None)    # after everyone: no existing unit is renumbered
    if free is None:
        free = next((i for i, u in enumerate(used) if not u), None)
    if free is None:
        raise UnitError("every roster slot in this save is taken")
    if end + gci.UNIT_BYTES - 2 > sv.size:
        raise UnitError("there is no room left in this save slot for another unit")
    r = bytearray(ctx["record"])
    source_army = r[4]
    same = _donor(sv, army)
    orders = bytes(r) if source_army == army else same or _donor(sv, 0 if army == 0 else 1) or bytes(r)
    r[4], r[5], r[6], r[7] = army, 0, 0, 0                        # unlinked: the loader appends it to its army
    if (source_army in (0,) + BENCH_ARMIES) != (army == 0):       # changing sides: take the affiliation of the side it joins
        r[R_AFFILIATION] = orders[R_AFFILIATION]
    r[12] = 0                                                     # byte 11, the beast gauge, is copied: it belongs to the copied form
    r[gci.MAP_X], r[gci.MAP_Y] = x, y
    flags = FLAGS_DEPLOYED if army == 0 else FLAGS_COMPUTER | (struct.unpack_from(">I", orders, R_FLAGS)[0] & 0x20)
    flags |= _flags(ctx["record"]) & BAND_HELD
    struct.pack_into(">I", r, R_FLAGS, flags)
    r[R_STATUS:R_STATUS + 4] = bytes(4)
    r[R_RECORD:R_SUPPORT] = bytes(R_SUPPORT - R_RECORD)           # its own battle record and no support points
    r[R_SUPPORT:R_AI] = bytes(R_AI - R_SUPPORT)
    r[R_AI:] = orders[R_AI:]
    skills = set(ctx["skills"])
    if army != 0:
        skills.discard(SK_HERO)                                   # losing a copy must not count as losing the hero
    words = [0, 0, 0, 0]
    for k in skills:
        words[k >> 5] |= 1 << (k & 31)
    struct.pack_into(">4I", r, 42, *words)
    r[R_HP] = max(1, min(ctx["totals"][0], 255))
    who = game.names["person"][sv.person(template) - 1]
    ed = E.Edit(f"add {who} ({ctx['cls']['name']}) to the {MAP_ARMIES[army]} army on tile {x}, {y}")
    at = offsets[free]
    ed.writes.append((gci.GCI_HDR + sv.base + at, bytes(r) + s[at + 2:end]))
    ed.reshapes = True                                            # offsets of everything after this slot change
    ed.slot_index = free
    ed.problems += problems
    shared = game.names["person_id"][sv.person(template) - 1]
    if not _generic(shared):
        ed.problems.append(f"{who} is a named character: events that look for {who} could pick up the copy instead")
    return ed


def _generic(person_id):
    """Persons the game makes many of: the army soldiers ("DAYNE_...") and chapter extras ("23_...")."""
    return person_id.startswith(("DAYNE_", "KILVAS_", "BEGNION_", "CRIMEA_", "GALLIA_")) or person_id[:1].isdigit() or "ZAKO" in person_id


# --- removing a unit ----------------------------------------------------------------------------------------------------------------
# Only unit records refer to a unit by its place in the unit list (checked in every section writer): bytes 5 / 6 the unit before and after
# it in its army, byte 7 the other half of a rescue (0x8003ea84). An empty place is two zero bytes, so the rest of the slot moves up and
# nobody is renumbered.
R_PREVIOUS, R_NEXT, R_PARTNER = 5, 6, 7
SUPPORTS_AT = 112                         # support points, one byte per partner of the person's table


def copies_of(sv, pid):
    """Keys of the other units in this save that are the same person."""
    return [k for k in sv.rec if k != pid and sv.person(k) == sv.person(pid)]


def support_holders(sv, pid):
    """[(unit key, counter index, points)]: units of other persons that hold support points with this unit's person."""
    me = sv.names["person_id"][sv.person(pid) - 1]
    return [(other, k, sv.counter(other, k)) for other in sv.rec if sv.person(other) != sv.person(pid)
            for k, entry in enumerate(sv.entries(other)) if entry[0] == me and sv.counter(other, k)]


def carried_items(game, sv, pid):
    """(items the convoy can take, laguz weapons that are part of the unit) as lists of (item id, uses, flags)."""
    held = [e for e in read_inventory(sv, pid) if e[0]]
    natural = [e for e in held if game.items[e[0] - 1]["kind"] == "fang"]
    return [e for e in held if e not in natural], natural


def plan_remove(sv, game, pid, keep_items=False, forget_supports=False):
    """Take one unit out of the save altogether, as if it had never been there: the game then makes a fresh one the next time a chapter
    brings that character in. keep_items puts what it carries into the convoy; forget_supports also zeroes the points other characters
    hold with it."""
    ctx = unit_ctx(sv, game, pid)
    r = ctx["record"]
    army = r[4]
    person = sv.person(pid)
    others = copies_of(sv, pid)
    mine_left = [k for k in others if unit_bytes(sv, k)[4] in PLAYER_ARMIES]
    if army in PLAYER_ARMIES and not mine_left and person == sv.pid_of("IKE"):
        raise UnitError("Ike is the hero: the story cannot go on without him")
    start = gci.GCI_HDR + sv.base
    s, offsets, _used, end = _unit_slots(sv)
    s = bytearray(s)
    index = sv.roster[pid]
    number, at = index + 1, offsets[index]
    where = {k: sv.rec[k] - start for k in sv.rec}                 # offsets inside the slot, before anything moves
    by_number = {n + 1: k for k, n in sv.roster.items()}
    notes = []

    for k in sv.rec:                                               # close the gap in the army's chain
        if k == pid:
            continue
        for byte, instead in ((R_PREVIOUS, r[R_PREVIOUS]), (R_NEXT, r[R_NEXT])):
            if s[where[k] + byte] == number:                        # take over the removed unit's link, never pointing at itself
                s[where[k] + byte] = 0 if instead in (number, sv.roster[k] + 1) else instead
    partner = by_number.get(r[R_PARTNER]) if r[R_PARTNER] else None
    for k in sv.rec:
        if k != pid and s[where[k] + R_PARTNER] == number:
            s[where[k] + R_PARTNER] = 0
    if partner is not None and partner != pid:                     # a rescue: whoever is left stands on the tile by themselves
        o = where[partner]
        s[o + gci.STATE_BYTE] &= ~(gci.CARRYING | gci.CARRIED) & 0xFF
        if r[gci.STATE_BYTE] & gci.CARRYING:
            s[o + gci.MAP_X], s[o + gci.MAP_Y] = r[gci.MAP_X], r[gci.MAP_Y]
            notes.append(f"{sv.pid_label(partner)}, who was being carried, is set down on tile {r[gci.MAP_X]}, {r[gci.MAP_Y]}")
        else:
            notes.append(f"{sv.pid_label(partner)} is no longer carrying anyone")

    items, natural = carried_items(game, sv, pid)
    if keep_items and items:
        convoy = sv.sec["SOKO"][1]
        free = [i for i in range(gci.CONVOY_SLOTS) if not struct.unpack_from(">H", s, convoy + 4 * i)[0]]
        if len(free) < len(items):
            raise UnitError(f"the convoy has {len(free)} free places and {ctx['name']} carries {len(items)} items")
        for i, (iid, uses, flags) in zip(free, items):
            struct.pack_into(">HBB", s, convoy + 4 * i, iid, uses, flags & 0x3F)       # keeps the link to a forged weapon's entry
        notes.append("into the convoy: " + ", ".join(f"{game.items[i - 1]['name']}({u})" for i, u, _ in items))
    elif items:
        notes.append("its items go with it")
        table = sv.sec["FWEP"][1]
        kept_elsewhere = {(f & 0x3F) for k in sv.rec if k != pid for i, _, f in read_inventory(sv, k) if i}
        kept_elsewhere |= {f & 0x3F for _, _, _, f in E.read_convoy(sv)}
        for _, _, flags in items:
            entry = flags & 0x3F
            if entry and entry not in kept_elsewhere:              # nothing else is that forged weapon: free its entry
                s[table + 24 * (entry - 1)] = 0

    holders = support_holders(sv, pid)
    if forget_supports and holders:
        for k, counter, _ in holders:
            s[where[k] + SUPPORTS_AT + counter] = 0
        notes.append("support points with them cleared for " + ", ".join(sv.pid_label(k) for k, _, _ in holders))

    s[at:end] = b"\0\0" + bytes(s[at + gci.UNIT_BYTES:end]) + bytes(gci.UNIT_BYTES - 2)
    old = bytes(sv.raw[start:start + sv.size])
    changed = [i for i in range(sv.size) if s[i] != old[i]]
    side = {0: "your army", 1: "the enemy", 2: "the green army", 3: "the yellow army", 5: "your bench", 6: "your fallen",
            7: "the characters set aside"}.get(army, f"army {army}")
    ed = E.Edit(f"remove {ctx['name']} ({ctx['cls']['name']} {ctx['level']}) from {side}" + "".join("; " + n for n in notes))
    ed.writes.append((start + changed[0], bytes(s[changed[0]:changed[-1] + 1])))
    ed.reshapes = True                                             # offsets and unit keys change
    ed.slot_index = index

    shared = sv.names["person_id"][person - 1]
    who = sv.names["person"][person - 1]
    if not _generic(shared) and not others:
        ed.problems.append(f"nobody called {who} will be left in this save. A scene or goal that looks for {who} may misbehave until a "
                           f"chapter brings {who} in again (most of the game's look-ups cope with a missing character, not all of them)")
    elif not _generic(shared) and army in PLAYER_ARMIES and not mine_left:
        ed.problems.append(f"{who} will no longer be one of yours; the other {who} in this save is not in your army")
    if army == 1 and sum(unit_bytes(sv, k)[4] == 1 for k in sv.rec) == 1:
        ed.problems.append("this is the last enemy in the save: the chapter may not notice that it has been won")
    if army == 7:
        ed.problems.append(f"the story has set {who} aside and may expect to bring them back")
    return ed


def plan_inv_add(sv, game, pid, item, uses=None):
    ctx = unit_ctx(sv, game, pid)
    it = item if isinstance(item, dict) else E.find_item(game.items, item)
    uses = it["max_uses"] if uses is None else int(uses)
    inv = read_inventory(sv, pid)
    group = inv_group(it)
    slot = next((i for i in group if not inv[i][0]), None)
    if slot is None:
        raise UnitError(f"{ctx['name']} already carries {len(group)} " + ("items" if group[0] else "weapons") + f"; {it['name']} would be the {len(group) + 1}th")
    entry = (it["id"], max(0, min(uses, 255)), 0)
    ed = E.Edit(f"{ctx['name']} item {slot + 1}: add {it['name']}({uses})")
    empty_hand = group[0] == 0 and not any(inv[i][0] and inv[i][2] & gci.EQUIPPED for i in group)
    if empty_hand and can_hold(game, ctx["record"], it):               # a unit with an empty hand takes up a weapon it can use
        held = [inv[i] for i in group if inv[i][0]] + [entry]
        ed.writes.append(_write_group(sv, pid, 0, _arrange_weapons(game, ctx["record"], held, len(held) - 1)))
        ed.text += " (now equipped)"
        slot = 0
    else:
        ed.writes.append((sv.rec[pid] + INV_OFF + 4 * slot, struct.pack(">HBB", *entry)))
    ed.problems += _inv_item_problems(game, ctx, it, uses)
    ed.slot = slot
    return ed


def plan_inv_uses(sv, game, pid, slot, uses):
    ctx = unit_ctx(sv, game, pid)
    iid, old, flags = read_inventory(sv, pid)[slot]
    if not iid:
        raise UnitError(f"item slot {slot + 1} is empty")
    it = game.items[iid - 1]
    ed = E.Edit(f"{ctx['name']} item {slot + 1}: {it['name']} uses {old} -> {uses}")
    ed.writes.append((sv.rec[pid] + INV_OFF + 4 * slot, struct.pack(">HBB", iid, max(0, min(int(uses), 255)), flags)))
    ed.problems += _inv_item_problems(game, ctx, it, int(uses))
    return ed


def plan_inv_remove(sv, game, pid, slot):
    """Remove an item; the ones after it in the same group (weapons 0-3, items 4-7) move up so the group stays gap-free."""
    ctx = unit_ctx(sv, game, pid)
    inv = read_inventory(sv, pid)
    if not inv[slot][0]:
        raise UnitError(f"item slot {slot + 1} is empty")
    it = game.items[inv[slot][0] - 1]
    group = inv_group(it)
    kept = [inv[i] for i in group if i != slot and inv[i][0]]
    was_held = group[0] == 0 and inv[slot][2] & gci.EQUIPPED
    new = list(inv)
    entries = _arrange_weapons(game, ctx["record"], kept) if was_held else kept + [(0, 0, 0)] * (4 - len(kept))
    for n, i in enumerate(group):
        new[i] = entries[n]
    ed = E.Edit(f"{ctx['name']}: remove {it['name']}({inv[slot][1]})")
    ed.writes.append((sv.rec[pid] + INV_OFF, b"".join(struct.pack(">HBB", *x) for x in new)))
    if was_held:
        if new[0][0] and new[0][2] & gci.EQUIPPED:
            ed.text += f"; {game.items[new[0][0] - 1]['name']} is now equipped"
        else:
            ed.problems.append(f"{it['name']} is the equipped weapon and {ctx['name']} has nothing else to take up; "
                               "the unit would be left unarmed")
    elif inv[slot][2] & gci.EQUIPPED:
        ed.problems.append(f"{it['name']} is being worn; its bonus goes with it")
    return ed


# --- command line ---------------------------------------------------------------------------------------------------------------------
def _cli_open(path, slot):
    import types
    sess, sv, _ = E._open(path, slot)
    game = types.SimpleNamespace(classes=load_classes(), stats=gci.load_stats(), skills=gci.load_skills(), items=gci.load_items())
    if not (game.classes and game.stats and game.skills):
        raise SystemExit("Game data is not loaded (classes and stats come from the disc).")
    return sess, sv, game


def _find_class(game, text):
    t = text.strip().lower()
    if t.isdigit() and 1 <= int(t) <= len(game.classes):
        return game.classes[int(t) - 1]["id"]
    sq = t.replace(" ", "").replace("_", "")
    flat = lambda c: (c["name"].lower().replace(" ", ""), c["internal"].lower().replace("_", ""))   # the game itself shortens names ("Pegasus Kn")
    hits = [c for c in game.classes if t in (c["name"].lower(), c["internal"].lower())]
    hits = hits or [c for c in game.classes if sq in flat(c)]
    hits = hits or [c for c in game.classes if any(sq in f or f.startswith(sq) for f in flat(c))]
    if len({(c["name"], c["female"], tuple(c["cap"])) for c in hits}) == 1 and len(hits) > 1:   # S/L/A/B starting-rank variants of one class: take the first
        hits = hits[:1]
    if len(hits) != 1:
        raise SystemExit(f"class {text!r}: " + ("no match" if not hits else "several match: " + ", ".join(f"{c['name']} ({c['internal']})" for c in hits[:8])))
    return hits[0]["id"]



def _find_skill(game, text):
    t = text.strip().lower()
    if t.isdigit() and 0 <= int(t) < gci.N_SKILLS:
        return int(t)
    hits = [i["index"] for i in game.skill_info if t in (i["name"].lower(), i["internal"].lower())]
    hits = hits or [i["index"] for i in game.skill_info if t in i["name"].lower() or t in i["internal"].lower()]
    if len(hits) != 1:
        raise SystemExit(f"skill {text!r}: " + ("no match" if not hits else "several match: " + ", ".join(game.skill_info[k]["name"] for k in hits[:8])))
    return hits[0]


def cmd_skills(path, *rest):
    import types
    pos = [a for a in rest if not a.startswith("--")]
    force = "--force" in rest
    signs = [a for a in rest if a[:1] in "+-" and not a.startswith("--") and len(a) > 1]
    pos = [a for a in pos if a not in signs]
    game = types.SimpleNamespace(classes=load_classes(), stats=gci.load_stats(), skills=gci.load_skills(), skill_info=load_skill_info(),
                                 person_skills=load_person_skills(), items=gci.load_items())
    if not signs:                                   # show: IN [SLOT [UNIT]]
        sess, sv, _ = E._open(path, pos[0] if pos else None)
        pids = [sv.resolve(pos[1])] if len(pos) > 1 else sorted(sv.rec)
        for pid in pids:
            c = unit_ctx(sv, game, pid)
            cap = game.stats["class_capacity"][c["job"] - 1]
            shown = [(k, game.skill_info[k]) for k in sorted(c["skills"]) if len(pos) > 1 or game.skill_info[k]["kind"] != "internal"]
            print(f"{c['name']:12s} {c['cls']['name']:14s} capacity {capacity_used(game, c['skills'])}/{cap}: " +
                  ", ".join(f"{i['name']}" + (f"({i['cost']})" if i["cost"] else "") + (f"[{skill_source(c, k)}]" if len(pos) > 1 else "") for k, i in shown))
        return
    out, slot, unit = pos[:3]
    sess, sv, _ = E._open(path, slot)
    pid = sv.resolve(unit)
    c = unit_ctx(sv, game, pid)
    new = set(c["skills"])
    for a in signs:
        (new.add if a[0] == "+" else new.discard)(_find_skill(game, a[1:]))
    try:
        ed = plan_skills(sv, game, pid, new)
    except UnitError as e:
        raise SystemExit(str(e))
    E._finish(sess, sv, ed, path, out, force)


def cmd_stats(path, *rest):
    pos = [a for a in rest if not a.startswith("--")]
    force = "--force" in rest
    if len(pos) <= 2:                               # show: IN [SLOT] [UNIT]
        sess, sv, game = _cli_open(path, pos[0] if pos else None)
        pids = [sv.resolve(pos[1])] if len(pos) > 1 else sorted(sv.rec)
        print(f"slot {sv.base:#x}: {'/'.join(STATS)}  (cap in brackets)")
        for pid in pids:
            c = unit_ctx(sv, game, pid)
            print(f"  {c['name']:12s} {c['cls']['name']:20s} lv {c['level']:2d}  " + "  ".join(f"{t}[{m}]" for t, m in zip(c["totals"], c["cls"]["cap"])))
        return
    out, slot, unit, *vals = pos
    sess, sv, game = _cli_open(path, slot)
    try:
        ed = plan_stats(sv, game, sv.resolve(unit), [int(v) for v in vals])
    except (UnitError, ValueError, KeyError) as e:
        raise SystemExit(f"bad arguments: {e}")
    E._finish(sess, sv, ed, path, out, force)


def cmd_class(path, *rest):
    if path == "list":                              # class list needs no save
        game = __import__("types").SimpleNamespace(classes=load_classes())
        if not game.classes:
            raise SystemExit("Game data is not loaded.")
        for c in game.classes:
            print(f"{c['id']:4d}  {c['name']:22s} {c['internal']:22s} {c['race']:6s} caps " + "/".join(str(x) for x in c["cap"]))
        return
    pos = [a for a in rest if not a.startswith("--")]
    force, promote = "--force" in rest, "--promote" in rest
    out, slot, unit, cls = pos
    sess, sv, game = _cli_open(path, slot)
    try:
        ed = plan_class_change(sv, game, sv.resolve(unit), _find_class(game, cls), promote)
    except (UnitError, KeyError) as e:
        raise SystemExit(f"bad arguments: {e}")
    print("new stats", "/".join(str(t) for t in ed.new_totals), "| skills", [game.skills[i][0] for i in ed.skills_removed], "->", [game.skills[i][0] for i in ed.skills_added])
    E._finish(sess, sv, ed, path, out, force)


def cmd_remove(_, path, *rest):
    pos = [a for a in rest if not a.startswith("--")]
    force = "--force" in rest
    if len(pos) != 3:
        raise SystemExit("remove IN.gci OUT.gci SLOT UNIT [--keep-items] [--forget-supports] [--force]")
    out, slot, unit = pos
    sess, sv, game = _cli_open(path, slot)
    try:
        ed = plan_remove(sv, game, sv.resolve(unit), "--keep-items" in rest, "--forget-supports" in rest)
    except (UnitError, KeyError) as e:
        raise SystemExit(f"bad arguments: {e}")
    E._finish(sess, sv, ed, path, out, force)


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] in ("-h", "--help", "help"):
        print("""units.py: edit unit stats and classes (writes a NEW file, never the input)
  stats IN.gci [SLOT [UNIT]]                          show stats and class caps
  stats IN.gci OUT.gci SLOT UNIT HP STR MAG SKL SPD LCK DEF RES [--force]
  class list GAME                                     (any second argument) list the 115 classes
  class IN.gci OUT.gci SLOT UNIT CLASS [--promote] [--force]    CLASS = id, name or internal name, e.g. "Pegasus Knight"
  remove IN.gci OUT.gci SLOT UNIT [--keep-items] [--forget-supports] [--force]   take a unit out of the save
  skills IN.gci [SLOT [UNIT]]                         show skills (with UNIT: internal flags and where each comes from)
  skills IN.gci OUT.gci SLOT UNIT +Skill -Skill ... [--force]   give or remove skills""")
        sys.exit(0)
    if sys.argv[1] == "remove":
        cmd_remove(*sys.argv[1:])
    else:
        {"stats": cmd_stats, "class": cmd_class, "skills": cmd_skills}[sys.argv[1]](*sys.argv[2:])
