"""Radiant Dawn editing: every plan changes exactly what it says, on a copy of the real save, and reads back.
Run: python3 -I tests/test_rd_edit.py   (needs disc10/DATA)"""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import rd_data  # noqa: E402
import rd_edit as E  # noqa: E402
import rd_save as D  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "rd-save-2025-08-09.dat"
ORIG = FIXTURE.read_bytes()
T = rd_data.Data()
TMP = Path(tempfile.mkdtemp(prefix="jorge-rd-edit-"))


def model(data, slot=0):
    """Everything read from a slot, without the offsets (they move when a record changes length)."""
    g = D.parse(data, slot, T)
    skip = {"at", "head_at", "hp_at", "gains_at", "skills_at", "wexp_at", "items_at", "end", "item_raw", "head"}

    def item(i):
        return None if i is None else {k: v for k, v in i.items() if k != "at"}

    units = {}
    for u in g["units"]:
        v = {k: x for k, x in u.items() if k not in skip}
        v["items"] = [item(i) for i in u["items"]]
        v["head_rest"] = (u["head"][0], u["head"][4:])
        units[u["slot"]] = v
    return dict(units=units, convoys=[[item(i) for i in c] for c in g["convoys"]], extra=[item(i) for i in g["extra"]],
                gold=g["gold"], bonus=g["bonus"], chapter=g["chapter"], turn=g["turn"], counters=g["counters"], names=g["names"])


def differences(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys():
        return [d for k in a for d in differences(a[k], b[k], f"{path}/{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for k, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f"{path}/{k}")]
    return [] if a == b else [(path, a, b)]


BEFORE = model(ORIG)
count = [0]


def check(sess, *expected):
    """Write the session out; the file must read back, and differ from the original only under the expected paths."""
    count[0] += 1
    out = TMP / f"{count[0]}.dat"
    report = sess.write(out)
    assert report["ok"], report
    data = out.read_bytes()
    found = differences(BEFORE, model(data))
    paths = [p for p, _, _ in found]
    for p in paths:
        assert any(p == e or p.startswith(e + "/") for e in expected), ("unexpected change", p, found)
    for e in expected:
        assert any(p == e or p.startswith(e + "/") for p in paths), ("expected change missing", e, paths)
    assert data[:D.SYSTEM_SIZE] == ORIG[:D.SYSTEM_SIZE] and data[D.SYSTEM_SIZE + D.SLOT_SIZE:] == ORIG[D.SYSTEM_SIZE + D.SLOT_SIZE:]
    assert D.read(data)["slots"][0]["ok"]
    return data


def fresh():
    return E.Session(ORIG, T)


def refused(fn, *args, text=""):
    try:
        fn(*args)
    except E.RDError as e:
        assert text in str(e), (text, str(e))
        return str(e)
    raise AssertionError(f"{fn.__name__}{args[1:]} should have been refused")


# an untouched session writes the same bytes
s = fresh()
assert not s.modified and s.write(TMP / "same.dat")["ok"] and (TMP / "same.dat").read_bytes() == ORIG
assert s.used() == [0]
geoff = s.find_unit(0, "Geoffrey")
assert s.find_unit(0, f"#{geoff}") == geoff
info = E.unit_info(s, 0, geoff)
assert info["name"] == "Geoffrey" and info["level"] == 15 and info["stats"] == [37, 24, 8, 23, 20, 19, 18, 15] and not info["laguz"]
refused(s.find_unit, 0, "Nobody", text="no character")
refused(s.slot, 3, text="unused")
print("opening OK: unchanged session writes identical bytes; characters found by name or slot")

# level, experience, current HP
s = fresh()
for plan, value in ((E.plan_level, 18), (E.plan_exp, 77), (E.plan_hp, 5)):
    ed = plan(s, 0, geoff, value)
    assert not ed.problems, ed.problems
    s.apply(ed)
data = check(s, f"/units/{geoff}/level", f"/units/{geoff}/exp", f"/units/{geoff}/hp")
u = model(data)["units"][geoff]
assert (u["level"], u["exp"], u["hp"]) == (18, 77, 5)
assert E.plan_level(s, 0, geoff, 25).problems and E.plan_exp(s, 0, geoff, 100).problems and E.plan_hp(s, 0, geoff, 99).problems
refused(E.plan_level, s, 0, geoff, 0, text="level")
refused(E.plan_hp, s, 0, geoff, 0, text="current HP")
refused(E.plan_gauge, s, 0, geoff, 10, text="not a laguz")
print("level, experience, HP OK, and their limits")

# laguz gauge and the laguz level limit
s = fresh()
nike, volug = s.find_unit(0, "NIKE"), s.find_unit(0, "OLUGH")
assert E.unit_info(s, 0, nike)["level"] == 33 and E.unit_info(s, 0, nike)["level_max"] == 40
assert not E.plan_level(s, 0, nike, 40).problems and E.plan_level(s, 0, nike, 41).problems
assert E.plan_gauge(s, 0, volug, 31).problems
s.apply(E.plan_gauge(s, 0, volug, 12))
assert model(check(s, f"/units/{volug}/gauge"))["units"][volug]["gauge"] == 12
print("laguz OK: gauge 0..30, level to 40")

# every character of the real save is inside the class limits Jorge enforces
s = fresh()
for u in s.slot(0)["units"]:
    i = E.unit_info(s, 0, u["slot"])
    assert i["level"] <= i["level_max"] and 0 <= i["gauge"] <= 30, (i["name"], i["level"], i["gauge"])
    assert all(a <= b for a, b in zip(i["stats"], i["caps"]))
    for k in range(12):
        assert u["wexp"][k] <= E.RANK_FLOOR[i["max_ranks"][k]], (i["name"], E.WEAPONS[k], u["wexp"][k], i["max_ranks"][k])
    for it in u["items"]:
        assert it is None or it["uses"] <= T.item_info[it["item"]]["max_uses"]
armed = [u for u in s.slot(0)["units"] if any(it and it["flags"] & D.ITEM_EQUIPPED for it in u["items"])]
assert len(armed) == 90 and all(u["items"][0]["flags"] & D.ITEM_EQUIPPED and sum(bool(it and it["flags"] & 0x80) for it in u["items"]) == 1 for u in armed)
print("real save OK: all 98 within level, gauge, stat, weapon rank and item limits; equipped weapon always first")

# stats
s = fresh()
want = [45, 25, 8, 23, 20, 19, 18, 15]
ed = E.plan_stats(s, 0, geoff, want)
assert not ed.problems, ed.problems
s.apply(ed)
data = check(s, f"/units/{geoff}/gains/0", f"/units/{geoff}/gains/1", f"/units/{geoff}/hp")
assert E.unit_info(s, 0, geoff)["stats"] == want and E.unit_info(s, 0, geoff)["hp"] == 45
cap = E.unit_info(s, 0, geoff)["caps"][1]
over = E.plan_stats(s, 0, geoff, [45, cap + 1] + want[2:])
assert over.problems and "cap" in over.problems[0]
refused(E.plan_stats, s, 0, geoff, want, text="already")
refused(E.plan_stats, s, 0, geoff, [200] + want[1:], text="stored gain") if 200 - info["person"]["base"][0] - info["cls"]["base"][0] > 127 else None
s.apply(E.plan_hp(s, 0, geoff, 10))
s.apply(E.plan_stats(s, 0, geoff, [40] + want[1:]))
assert E.unit_info(s, 0, geoff)["hp"] == 10, "a hurt character keeps their current HP when the maximum changes"
print("stats OK: stored as gains, cap warned, current HP follows a full bar only")

# weapon ranks (Geoffrey is a Lance Paladin: lances only, up to S)
s = fresh()
info = E.unit_info(s, 0, geoff)
lance, sword = E.WEAPONS.index("Lance"), E.WEAPONS.index("Sword")
assert (info["ranks"][lance], info["max_ranks"][lance], info["max_ranks"][sword]) == ("A", "S", "-")
assert "cannot use sword" in E.plan_ranks(s, 0, geoff, {sword: "C"}).problems[0]
assert "above what" in E.plan_ranks(s, 0, geoff, {lance: "SS"}).problems[0]
marcia = s.find_unit(0, "Marcia")
ed = E.plan_ranks(s, 0, geoff, {lance: "S", sword: "-"})
assert not ed.problems, ed.problems
s.apply(ed)
kept = s.unit(0, marcia)["wexp"][lance]
s.apply(E.plan_ranks(s, 0, marcia, {sword: "A", lance: E.unit_info(s, 0, marcia)["ranks"][lance]}))
data = check(s, f"/units/{geoff}/wexp/{lance}", f"/units/{marcia}/wexp/{sword}")
assert model(data)["units"][geoff]["wexp"][lance] == 251 and model(data)["units"][marcia]["wexp"][lance] == kept
refused(E.plan_ranks, s, 0, geoff, {lance: "S"}, text="already")
refused(E.plan_ranks, s, 0, geoff, {lance: "Z"}, text="unknown")
print("weapon ranks OK: set per type, untouched types keep their experience, impossible types and ranks above the class warned")

# unit items
s = fresh()
micaiah = s.find_unit(0, "Micaiah")
names = lambda n: [it and it["item"] for it in s.unit(0, n)["items"]]
assert names(micaiah) == ["LIGHT", "THANY", "THANY", "VULNERARY", None, None, None]
s.apply(E.plan_item_add(s, 0, micaiah, "ELIXIR"))
assert names(micaiah)[4] == "ELIXIR" and s.unit(0, micaiah)["items"][4]["uses"] == T.item_info["ELIXIR"]["max_uses"]
s.apply(E.plan_item_uses(s, 0, micaiah, 3, 2))
s.apply(E.plan_item_equip(s, 0, micaiah, 1))
assert names(micaiah) == ["THANY", "LIGHT", "THANY", "VULNERARY", "ELIXIR", None, None]
assert [bool(it["flags"] & 0x80) for it in s.unit(0, micaiah)["items"] if it] == [True, False, False, False, False]
s.apply(E.plan_item_remove(s, 0, micaiah, 2))
assert names(micaiah) == ["THANY", "LIGHT", "VULNERARY", "ELIXIR", None, None, None]
s.apply(E.plan_item_unequip(s, 0, micaiah, 0))
assert not any(it["flags"] & 0x80 for it in s.unit(0, micaiah)["items"] if it)
data = check(s, f"/units/{micaiah}/items")
assert E.plan_item_add(s, 0, micaiah, "IRONAXE").problems and E.plan_item_uses(s, 0, micaiah, 0, 200).problems
refused(E.plan_item_equip, s, 0, micaiah, 2, text="not a weapon")
refused(E.plan_item_uses, s, 0, micaiah, 6, 1, text="no item")
refused(E.plan_item_add, s, 0, micaiah, "NOSUCHTHING", text="does not know")
for k in range(3):
    s.apply(E.plan_item_add(s, 0, micaiah, "VULNERARY"))
refused(E.plan_item_add, s, 0, micaiah, "VULNERARY", text="taken")
assert E.find_item(T, "thani") == "THANY" and E.find_item(T, "elixir") == "ELIXIR"
print("character items OK: add, uses, equip, remove, put away; limits and refusals")

# a forged weapon's record is longer, so removing it moves everything after it
s = fresh()
eddie = s.find_unit(0, "EDDIE")
pos = next(k for k, it in enumerate(s.unit(0, eddie)["items"]) if it and it["forged"])
name = s.unit(0, eddie)["items"][pos]["forged"][0]
shrink = len(name) + 1 + 8
old_sections = D.read(ORIG)["slots"][0]["sections"]
s.apply(E.plan_item_remove(s, 0, eddie, pos))
data = check(s, f"/units/{eddie}/items")
new_sections = D.read(data)["slots"][0]["sections"]
assert [old_sections[k] - new_sections[k] for k in ("SOKO", "FGPT", "T  T", "RELD", "KZND", "DEBU")] == [shrink] * 6
assert new_sections["UNIP"] == old_sections["UNIP"] and D.slot_bytes(data, 0)[-shrink:] == b"\xff" * shrink
print(f"forged item OK: removing {name} shortens the slot by {shrink} bytes and everything after still reads")

# convoys
s = fresh()
s.apply(E.plan_convoy_add(s, 0, 1, "MASTERCROWN"))
s.apply(E.plan_convoy_add(s, 0, 2, "ELIXIR", 2))
first = next(k for k, it in enumerate(s.slot(0)["convoys"][0]) if it and it["uses"] > 1)
s.apply(E.plan_convoy_uses(s, 0, 0, first, 1))
s.apply(E.plan_convoy_remove(s, 0, 1, 3))                      # Crimea's Silver Axe, which leaves a gap
got = s.slot(0)
assert [it and it["item"] for it in got["convoys"][1][:5]] == ["MASTERCROWN", None, None, None, None]
assert got["convoys"][2][0]["item"] == "ELIXIR" and got["convoys"][2][0]["uses"] == 2
data = check(s, "/convoys/1/0", "/convoys/1/3", "/convoys/2/0", f"/convoys/0/{first}/uses")
refused(E.plan_convoy_remove, s, 0, 1, 3, text="no item")
assert E.plan_convoy_add(s, 0, 0, "TIGERFANG1").problems
print("convoys OK: add, uses, remove (leaves a gap), three armies")

# gold and bonus EXP
s = fresh()
s.apply(E.plan_gold(s, 0, 0, 123456))
s.apply(E.plan_bonus(s, 0, 1, 777.5))
data = check(s, "/gold/0", "/bonus/1")
assert model(data)["gold"] == [123456, 20000, 0] and model(data)["bonus"] == [4105.5, 777.5, 0.0]
assert not E.plan_gold(s, 0, 2, E.GOLD_MAX - 143456).problems and E.plan_gold(s, 0, 2, E.GOLD_MAX - 143455).problems
assert E.plan_bonus(s, 0, 0, 999999).problems
refused(E.plan_gold, s, 0, 3, 5, text="army")
refused(E.plan_bonus, s, 0, 0, float("nan"), text="number")
assert len(s.log) == 2
s.revert()
assert not s.modified and not s.log and not s.dirty and s.slot(0)["gold"] == [2013, 20000, 0]
print("gold and bonus EXP OK: per army, the shared limit warned; revert restores everything")

# skills: the rules read from the disc agree with all 98 characters of the real save
assert [T.classes[c]["capacity"] for c in ("THIEF", "ROGUE", "LIGHTMAGE", "BRAVE", "VANGUARD")] == [15, 30, 20, 30, 60]
s = fresh()
unlike = []
for u in s.slot(0)["units"]:
    assert E.capacity_used(T, u) <= E.capacity_max(T, u) and E.skills_listed(T, u) <= E.SKILLS_LISTED_MAX, u["person"]
    for k, source, bits in u["skills"]:
        if E.new_skill(T, u, k) != (source, bits):
            unlike.append((u["person"], k))
        if source != E.FROM_CLASS and not bits & E.SKILL_FIXED:                        # everything learned could be learned
            without = {**u, "skills": [x for x in u["skills"] if x[0] != k]}
            assert not E.learn_blockers(T, without, k), (u["person"], k, E.learn_blockers(T, without, k))
# the exceptions: the gender mark is given without being listed for the character; a script fixed two of the Black Knight's skills
assert {k for _, k in unlike} == {"FEMALE", "CURE", "NIHIL"} and [p for p, k in unlike if k != "FEMALE"] == ["DARKKNIGHT_0"] * 2, unlike
print("skill rules OK: capacity, list length, learning conditions and the stored form match the real save")

# giving a learnable skill to every character and taking it off again leaves the slot as it was
given = 0
for u in fresh().slot(0)["units"]:
    s = fresh()
    pick = next((k for k, i in T.skill_info.items() if i["order"] and k not in [x for x, _, _ in u["skills"]]
                 and not E.plan_skill_add(s, 0, u["slot"], k).problems), None)
    if pick is None:
        continue
    start = s.slot_bytes(0)
    s.apply(E.plan_skill_add(s, 0, u["slot"], pick))
    now = s.unit(0, u["slot"])
    assert [k for k, _, _ in now["skills"]] == [k for k, _, _ in u["skills"]] + [pick] and now["skills"][:-1] == u["skills"]
    assert len(s.slot_bytes(0)) == D.SLOT_SIZE
    s.apply(E.plan_skill_remove(s, 0, u["slot"], pick))
    assert s.slot_bytes(0) == start, (u["person"], pick)
    given += 1
assert given > 60, given
s = fresh()
s.apply(E.plan_skill_add(s, 0, geoff, "NIHIL"))
data = check(s, f"/units/{geoff}/skills", f"/units/{geoff}/skill_raw")
assert E.unit_info(E.Session(data, T), 0, geoff)["skills"][-1] == "NIHIL"
u = s.unit(0, geoff)
assert (E.capacity_used(T, u), E.capacity_max(T, u)) == (30, 30) and u["skills"][-1] == ("NIHIL", E.FROM_SCROLL, 0)
assert any("capacity" in p for p in E.plan_skill_add(s, 0, geoff, "RENEWAL").problems)
assert any("beast" in p for p in E.plan_skill_add(s, 0, geoff, "HOWL").problems)
assert any("no scroll" in p for p in E.plan_skill_add(s, 0, geoff, "AETHER").problems)
assert any("never lists" in p for p in E.plan_skill_add(s, 0, geoff, "BOSS").problems)
assert any("fixed" in p for p in E.plan_skill_remove(s, 0, geoff, "CANTO").problems)
assert not E.plan_skill_remove(s, 0, geoff, "PARAGON").problems
refused(E.plan_skill_add, s, 0, geoff, "NIHIL", text="already")
refused(E.plan_skill_remove, s, 0, geoff, "LUNA", text="does not have")
# taking off an own skill and giving it back restores it as an own skill
start = fresh()
start.apply(E.plan_skill_remove(start, 0, geoff, "PARAGON"))
start.apply(E.plan_skill_add(start, 0, geoff, "PARAGON"))
assert sorted(start.unit(0, geoff)["skills"]) == sorted(fresh().unit(0, geoff)["skills"])
# seven listed skills are one too many
s = fresh()
for k, i in T.skill_info.items():
    if E.skills_listed(T, s.unit(0, geoff)) == E.SKILLS_LISTED_MAX:
        break
    if i["order"] and k not in [x for x, _, _ in s.unit(0, geoff)["skills"]]:
        s.apply(E.plan_skill_add(s, 0, geoff, k))
nxt = next(k for k, i in T.skill_info.items() if i["order"] and k not in [x for x, _, _ in s.unit(0, geoff)["skills"]])
assert any("the game allows 6" in p for p in E.plan_skill_add(s, 0, geoff, nxt).problems)
print(f"skills OK: given to and taken from {given} characters without a trace; limits and conditions warned")

# class change. The class tables agree with the real save: class skills, and the number on each laguz's fang follows the Strike rank
s = fresh()
for u in s.slot(0)["units"]:
    cls = T.classes[u["job"]]
    assert sorted(k for k, source, _ in u["skills"] if source == E.FROM_CLASS) == sorted(
        k for k in cls["skills"] if k not in [x for x, source, _ in u["skills"] if source != E.FROM_CLASS]), (u["person"], u["job"])
    if cls["laguz"] and cls["weapon"]:
        assert u["items"][0]["item"] == E.natural_weapon(T, u["job"], u["wexp"][5]), (u["person"], u["items"][0]["item"])
assert all(c["base"][5] == 0 for c in T.classes.values()) and T.classes["WOLF"]["mastery"] == "GRANDEUR"
print("class tables OK: class skills and laguz weapons match all 98 characters")


def others_untouched(before, after, slot_number):
    a, b = model(before), model(after)
    changed = {p.split("/")[2] for p, _, _ in differences(a, b) if p.startswith("/units/")}
    assert changed <= {str(slot_number)} and all(not p.startswith(("/gold", "/convoys", "/bonus")) for p, _, _ in differences(a, b)), changed


promoted = 0
for u in fresh().slot(0)["units"]:
    into = T.classes[u["job"]]["promotes"]
    if not into:
        continue
    s = fresh()
    old, new = T.classes[u["job"]], T.classes[into]
    s.apply(E.plan_promote(s, 0, u["slot"]))
    now = s.unit(0, u["slot"])
    raw = [T.persons[u["person"]]["base"][i] + old["base"][i] + u["gains"][i] for i in range(8)]
    got = E.rd_data.stats(T, u["person"], into, now["gains"])
    assert got == [max(0, min(raw[i] + new["bonus"][i], new["cap"][i])) for i in range(8)], (u["person"], got)
    assert (now["job"], now["level"], now["exp"], now["hp"], now["pos"], now["army"], now["links"]) == (into, 1, 0, got[0], u["pos"], u["army"], u["links"])
    assert [x for x in now["skills"] if x[1] != E.FROM_CLASS] == [x for x in u["skills"] if x[1] != E.FROM_CLASS
                                                                  and (x[0] != "SMITE" or "TACKLE" in [k for k, _, _ in now["skills"]])]
    assert set(new["skills"]) <= {k for k, _, _ in now["skills"]}
    assert all(w >= max(have, E.RANK_FLOOR[E.class_rank(c)]) for w, have, c in zip(now["wexp"], u["wexp"], new["start_ranks"]))
    assert not now["flags"][5] & 0x04 and now["flags"][:4] == u["flags"][:4]
    others_untouched(ORIG, bytes(s.raw), u["slot"])
    promoted += 1
assert promoted > 30, promoted
s = fresh()
micaiah = s.find_unit(0, "Micaiah")
before = E.unit_info(s, 0, micaiah)
s.apply(E.plan_promote(s, 0, micaiah))
after = E.unit_info(s, 0, micaiah)
assert after["unit"]["job"] == "SHAMAN" and "AURORAL" in after["skills"] and "EVENT_CC" not in after["skills"] and "HEALINGHAND" in after["skills"]
refused(E.plan_promote, s, 0, micaiah, text="no promotion")
refused(E.plan_class, s, 0, micaiah, "SHAMAN", text="already")
refused(E.plan_class, fresh(), 0, geoff, "ROGUE", True, text="promotes to")
print(f"promotion OK: {promoted} characters promoted as the game's routine does it")

# any class: gains and level stay, so the stats move by the class bases; nobody else is touched
changed = 0
for u in fresh().slot(0)["units"][::3]:
    for job in ("HERO", "SWORDMASTER_F", "THIEF", "WOLF", "BEASTTRIBE_C", "VANGUARD", "PRIEST"):
        if job not in T.classes or job == u["job"]:
            continue
        s = fresh()
        try:
            ed = E.plan_class(s, 0, u["slot"], job)
        except E.RDError as e:
            assert "free item place" in str(e), e
            continue
        s.apply(ed)
        now = s.unit(0, u["slot"])
        assert now["job"] == job and (now["gains"], now["level"], now["exp"]) == (u["gains"], u["level"], u["exp"])
        cls = T.classes[job]
        if cls["weapon"]:
            assert now["items"][0]["item"] == E.natural_weapon(T, job, now["wexp"][5]) and now["items"][0]["flags"] & D.ITEM_EQUIPPED
        else:
            assert not any(i and T.classes[u["job"]]["weapon"] and E._is_natural(T, u["job"], i["item"]) for i in now["items"])
        if not cls["laguz"]:
            assert now["gauge"] == 0
        elif "LYCANTHROPE" in cls["skills"] and "LYCANTHROPE" not in T.classes[u["job"]]["skills"]:
            assert now["gauge"] == E.GAUGE_MAX
        others_untouched(ORIG, bytes(s.raw), u["slot"])
        changed += 1
assert changed > 150, changed
olugh = fresh().find_unit(0, "Volug")
s = fresh()
ed = E.plan_class(s, 0, olugh, "BEASTTRIBE_C")
assert any("version of the class" not in p for p in ed.problems) or not ed.problems
s.apply(ed)
assert s.unit(0, olugh)["items"][0]["item"] == "NAIL2" and s.unit(0, olugh)["gauge"] == 0       # S Strike: the second claw; untransformed
assert any("beorc" in p for p in E.plan_class(s, 0, olugh, "THIEF").problems)
print(f"class change OK: {changed} changes read back; fangs and gauge follow the class")

# a slot with a bad checksum is not edited; a splice that breaks the slot is thrown away
bad = bytearray(ORIG)
bad[D.SYSTEM_SIZE + 0x6000] ^= 1
s = E.Session(bytes(bad), T)
refused(s.apply, E.Edit(0, "x"), text="checksum")
s = fresh()
broken = E.Edit(0, "break it")
broken.put(s.slot(0)["units"][0]["at"] + 2, b"\xff\xff")        # a class number that does not exist
refused(s.apply, broken, text="unreadable")
assert not s.modified and not s.dirty and not s.log
print("safety OK: bad checksum refused, unreadable result rolled back")

# the command line
run = lambda *a: subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "rd_edit.py"), *map(str, a)], capture_output=True, text=True)
src = TMP / "in.dat"
src.write_bytes(ORIG)
r = run(src, src, 0, "gold", "dawn", 5)
assert r.returncode == 1 and "refusing" in r.stderr and src.read_bytes() == ORIG, r
r = run(src, TMP / "cli.dat", 0, "gold", "dawn", 99999999)
assert r.returncode == 1 and "--force" in r.stderr and not (TMP / "cli.dat").exists(), r
r = run(src, TMP / "cli.dat", 0, "stats", "geoffrey", *[45, 25, 8, 23, 20, 19, 18, 15])
assert r.returncode == 0 and "read back OK" in r.stdout, r
assert E.unit_info(E.Session((TMP / "cli.dat").read_bytes(), T), 0, geoff)["stats"][:2] == [45, 25]
for words in (("level", "geoffrey", 16), ("rank", "geoffrey", "lance", "s"), ("give", "micaiah", "elixir", 2), ("equip", "micaiah", 2),
              ("take", "micaiah", 4), ("bexp", "crimea", 12.5), ("convoy-add", "greil", "Elixir"), ("gauge", "OLUGH", 3),
              ("learn", "geoffrey", "Nihil"), ("forget", "geoffrey", "paragon"), ("promote", "micaiah"), ("class", "geoffrey", "SILVERKNIGHT_L")):
    r = run(src, TMP / "cli.dat", 0, *words)
    assert r.returncode == 0, (words, r.stdout, r.stderr)
r = run(src, TMP / "cli.dat", 0, "class", "geoffrey", "Rogue")
assert r.returncode == 1 and "taken away" in r.stderr and "--force" in r.stderr, r
r = run(src, TMP / "cli.dat", 0, "level", "geoffrey", "lots")
assert r.returncode == 1 and "not a number" in r.stderr
assert src.read_bytes() == ORIG
print("command line OK")
print("ALL RADIANT DAWN EDIT TESTS PASSED")
