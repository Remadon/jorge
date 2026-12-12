"""Battle suspends: which slots the game reads, every unit listed (enemies too), equipping, and writing a suspend back.
Run: python3 -I tests/test_suspend.py   (needs disc/files)"""
import hashlib
import struct
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import dispos  # noqa: E402
import economy as E  # noqa: E402
import gci  # noqa: E402
import maps as M  # noqa: E402
import supports as S  # noqa: E402
import units as U  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
game = types.SimpleNamespace(classes=U.load_classes(), stats=gci.load_stats(), skills=gci.load_skills(), items=gci.load_items(),
                             names=gci.load_names(), person_skills=U.load_person_skills())
by = {}
for it in game.items:
    by.setdefault(it["name"], it)
raw = (FIX / "save-2026-12-02-suspend.gci").read_bytes()
before = hashlib.sha256(raw).hexdigest()

# 1. what the game's card loader keeps
roles = gci.slot_roles(raw[gci.GCI_HDR:])
assert roles == {0x2000: "save", 0x6000: "old", 0xA000: "save", 0xE000: "old", 0x12000: "save", 0x16000: "save",
                 0x1A000: "suspend", 0x20000: "used"}, {hex(k): v for k, v in roles.items()}
old = gci.slot_roles((FIX / "save-2026-12-01-new.gci").read_bytes()[gci.GCI_HDR:])
assert old[0x1A000] == old[0x20000] == "used", "a resumed suspend leaves a newer type-1 marker, so nothing is left to resume"
assert old[0xA000] == old[0x2000] == "save" and [old[k] for k in (0x6000, 0xE000, 0x12000, 0x16000)] == ["old"] * 4
print("slot roles OK: newest copy of each save file, the live suspend, older copies and used-up suspends")

# 2. every unit has its own entry, including look-alike enemies
sess = S.Session(raw)
sv = sess.view("0x1a000")
n_units = len(gci.parse_sections(raw[gci.GCI_HDR + 0x1A000: gci.GCI_HDR + 0x20000])[1])
assert len(sv.rec) == n_units == 49 and len(set(sv.rec.values())) == 49 and len({sv.pid_label(k) for k in sv.rec}) == 49
soldiers = sorted((k for k in sv.rec if sv.pid_label(k).startswith("Soldier #")), key=lambda k: sv.rec[k])
assert [sv.pid_label(k) for k in soldiers] == [f"Soldier #{n}" for n in range(1, 7)]
assert all(sv.resolve(sv.pid_label(k)) == k for k in sv.rec)
rec = lambda k: U.unit_bytes(sv, k)
assert all(rec(k)[4] == 1 and U.unit_ctx(sv, game, k)["totals"][0] >= rec(k)[23] > 0 for k in soldiers), "enemy stats read sensibly"
print(f"unit list OK: {n_units} units, 6 look-alike Soldiers numbered and separate")

# 3. map tiles: a between-chapters save still holds the start tiles of the chapter's placement list
chap = S.Session(raw).view("0x2000")
ike = chap.pid_of("IKE")
spot = next(e for _f, gs in dispos.load("bmap31").items() for name, (_k, es) in gs.items() if name == "bmap31_mikata_c"
            for e in es if e["pid"] == "PID_IKE")
r = U.unit_bytes(chap, ike)
assert (r[gci.MAP_X], r[gci.MAP_Y]) == (spot["x"], spot["y"]), (r[13], r[14], spot["x"], spot["y"])
print("map tiles OK: Ike stands on the placement list's tile")

# 4. the equip rules agree with every equipped item in every save we hold
ok = 0
for f in sorted(FIX.glob("*.gci")):
    d = f.read_bytes()[gci.GCI_HDR:]
    for base, size in gci.SLOTS:
        if not gci.slot_info(d, base, size)["hdr_ok"]:
            continue
        try:
            _, us = gci.parse_sections(d[base:base + size])
        except AssertionError:
            continue
        for _, q in us:
            u = d[base + q: base + q + gci.UNIT_BYTES]
            inv = [struct.unpack_from(">HBB", u, 58 + 4 * k) for k in range(8)]
            for k, (iid, _, flags) in enumerate(inv):
                if iid and flags & gci.EQUIPPED:
                    assert k == 0 or k >= 4, "the weapon in hand always sits in slot 1"
                    assert U.wield_problem(game, u, game.items[iid - 1]) is None, (f.name, hex(base), game.items[iid - 1]["name"],
                                                                                    U.wield_problem(game, u, game.items[iid - 1]))
                    ok += 1
            if not any(i and fl & gci.EQUIPPED for i, _, fl in inv[:4]):
                assert not any(i and U.can_hold(game, u, game.items[i - 1]) for i, _, _ in inv[:4]), "no usable weapon is left idle"
assert ok > 450, ok
print(f"equip rules OK: all {ok} equipped weapons and accessories pass; nobody who could hold a weapon has an empty hand")


# 5. equipping, on yours and on the enemy
def apply(ed):
    sess.commit(sv, ed)
    return ed


def inv(k):
    return U.read_inventory(sv, k)


def E_read(view):
    """Gold, Bonus EXP, convoy and the forged-weapon table of a slot."""
    base = gci.GCI_HDR + view.base
    return (E.read_gold(view), E.read_bonus(view), E.read_convoy(view),
            bytes(view.raw[base + view.sec["FWEP"][1]: base + view.sec["T  T"][1] + gci.TT_BODY]))


def names(k):
    return [game.items[i - 1]["name"] for i, _, _ in inv(k)[:4] if i]


paladin = next(k for k in soldiers if names(k) == ["Steel Sword"])
others = {k: rec(k) for k in sv.rec if k != paladin}
ed = apply(U.plan_inv_add(sv, game, paladin, "Iron Sword"))
assert not ed.problems and ed.slot == 1 and inv(paladin)[1][2] == 0, "the hand is full, so a new weapon waits in the bag"
ed = apply(U.plan_inv_equip(sv, game, paladin, 1))
assert not ed.problems and names(paladin) == ["Iron Sword", "Steel Sword"] and [f for _, _, f in inv(paladin)[:2]] == [0x80, 0]
bad = U.plan_inv_add(sv, game, paladin, "Iron Axe")
apply(bad)
bad = U.plan_inv_equip(sv, game, paladin, bad.slot)
assert any("cannot use" in p for p in bad.problems), bad.problems
assert names(paladin)[0] == "Iron Sword", "planning changes nothing"
rem = apply(U.plan_inv_remove(sv, game, paladin, 0))
assert not rem.problems and names(paladin) == ["Steel Sword", "Iron Axe"] and inv(paladin)[0][2] == 0x80, rem.problems
rem = U.plan_inv_remove(sv, game, paladin, 0)
assert any("unarmed" in p for p in rem.problems), "only an axe it cannot use would be left"
assert all(rec(k) == v for k, v in others.items()), "the look-alikes are untouched"
empty = next(k for k in soldiers if k != paladin)
for slot in range(3, -1, -1):
    if inv(empty)[slot][0]:
        apply(U.plan_inv_remove(sv, game, empty, slot))
first = rec(empty)
weapon = next(n for n in ("Shine", "Steel Sword", "Brave Lance", "Short Spear", "Iron Sword")
              if U.can_hold(game, first, by[n]))
ed = apply(U.plan_inv_add(sv, game, empty, weapon))
assert ed.slot == 0 and inv(empty)[0][2] == 0x80, "an empty hand takes up a usable weapon"

my_ike = sv.pid_of("IKE")
forged = next(k for k in range(1, 4) if inv(my_ike)[k][2] & 0x3F)
entry = inv(my_ike)[forged]
ed = apply(U.plan_inv_equip(sv, game, my_ike, forged))
assert not ed.problems and inv(my_ike)[0] == (entry[0], entry[1], entry[2] | 0x80), "forge link kept, flag added"
assert sum(bool(f & 0x80) for _, _, f in inv(my_ike)[:4]) == 1
elincia = sv.pid_of("ERINCIA_QUEEN")
guard = next(k for k in range(4, 8) if inv(elincia)[k][0] == by["Laguzguard"]["id"])
layout = [i for i, _, _ in inv(elincia)]
ed = apply(U.plan_inv_equip(sv, game, elincia, guard))
assert not ed.problems and [i for i, _, _ in inv(elincia)] == layout and inv(elincia)[guard][2] & 0x80, "accessories do not move"
for refuse in ((elincia, next(k for k in range(4) if U.is_staff(game.items[inv(elincia)[k][0] - 1]))), (my_ike, 0)):
    try:
        U.plan_inv_equip(sv, game, *refuse)
    except U.UnitError:
        pass
    else:
        raise AssertionError("staffs and already equipped items are refused")
print("equip OK: enemies and your units, forge link kept, staffs refused, unusable weapons ask first, look-alikes untouched")

# 6. writing: only the suspend slot changes, with a fresh checksum, and it is still the suspend the game would resume
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "edited.gci"
    rep = sess.write(out)
    assert rep["ok"], rep
    new = out.read_bytes()
    changed = [i - gci.GCI_HDR for i, (a, b) in enumerate(zip(raw, new)) if a != b]
    assert changed and all(0x1A000 <= i < 0x20000 for i in changed)
    assert gci.slot_info(new[gci.GCI_HDR:], 0x1A000, 0x6000)["status"] == "valid (CRC ok)"
    assert gci.slot_roles(new[gci.GCI_HDR:]) == roles
    again = S.Session(new).view("0x1a000")
    assert U.read_inventory(again, my_ike) == inv(my_ike) and U.read_inventory(again, paladin) == inv(paladin)
assert hashlib.sha256((FIX / "save-2026-12-02-suspend.gci").read_bytes()).hexdigest() == before
print("write OK: only the suspend slot changed, checksum recalculated, still resumable")

# 7. maps: the suspend names its map, and everyone in it stands on ground one can walk on
terrain = M.terrain_table()
assert len(terrain) == 77 and terrain["床"][0] == "Floor" and set(terrain["床"][1]) == {1} and set(terrain["壁"][1]) == {0xFF}
assert terrain["玉座"][0] == "Throne" and terrain["屋根"][1][9] == 1 and terrain["屋根"][1][0] == 0xFF, "only fliers get onto a roof"
for fixture, folder, count in (("save-2026-12-02-suspend.gci", "bmap31", 21), ("save-2026-12-02-ch23.gci", "bmap23", 56)):
    d = (FIX / fixture).read_bytes()[gci.GCI_HDR:]
    slot = d[0x1A000:0x20000]
    sec, us = gci.parse_sections(slot)
    assert M.name_in_slot(slot, sec) == folder
    m = M.load(folder)
    there = [slot[q: q + 143] for _, q in us if slot[q + 4] in gci.ON_MAP_ARMIES]
    assert len(there) == count, len(there)
    classes = U.load_classes()
    assert all(m.inside(u[13], u[14]) and m.passable(u[13], u[14], classes[struct.unpack_from(">H", u, 2)[0] - 1]["move_type"])
               for u in there), folder
    assert len({(u[13], u[14]) for u in there}) == count, "one unit per tile"
assert M.turn_in_slot(raw[gci.GCI_HDR + 0x1A000:gci.GCI_HDR + 0x20000], sv.sec) == (10, 0)
big = M.load("bmap31")
assert (big.width, big.height) == (63, 63) and big.at(31, 28)[0] == "Floor" and big.at(29, 29)[0] == "Stairs" and big.at(28, 29)[0] == "Plain" and big.at(31, 29)[0] == "Stairs"
print("maps OK: terrain table, both suspends name their map, every unit on its own walkable tile")

# 8. who has moved, and emptying a hand
older = S.Session((FIX / "save-2026-12-02-ch23.gci").read_bytes())
ov = older.view("0x1a000")
moved = sorted(ov.pid_label(k) for k in ov.rec if U.has_acted(U.unit_bytes(ov, k)))
assert moved == ["Boyd", "Lethe", "Rolf"] and M.turn_in_slot(bytes(ov.raw[gci.GCI_HDR + 0x1A000:gci.GCI_HDR + 0x20000]), ov.sec) == (1, 0)
sess = S.Session(raw)
sv = sess.view("0x1a000")
my_ike = sv.pid_of("IKE")
before_ike = U.unit_bytes(sv, my_ike)
assert not U.has_acted(before_ike)
apply(U.plan_acted(sv, game, my_ike, True))
after_ike = U.unit_bytes(sv, my_ike)
assert U.has_acted(after_ike) and [i for i in range(143) if before_ike[i] != after_ike[i]] == [gci.STATE_BYTE]
ashnard = next(k for k in sv.rec if sv.pid_label(k) == "Ashnard")
chapter = S.Session(raw).view("0x2000")
for args, why in (((sv, game, my_ike, True), "already"), ((sv, game, ashnard, True), "not one of your units"),
                  ((chapter, game, chapter.pid_of("IKE"), True), "only a battle suspend")):
    try:
        U.plan_acted(*args)
    except U.UnitError as e:
        assert why in str(e), e
    else:
        raise AssertionError(why)
was = inv(ashnard)
apply(U.plan_inv_unequip(sv, game, ashnard, 0))
assert inv(ashnard)[0] == (was[0][0], was[0][1], 0) and inv(ashnard)[1:] == was[1:]
try:
    U.plan_inv_unequip(sv, game, ashnard, 0)
except U.UnitError:
    pass
else:
    raise AssertionError("nothing left to unequip")
apply(U.plan_inv_equip(sv, game, ashnard, 0))
assert inv(ashnard) == was, "equipping again restores it exactly"
apply(U.plan_inv_unequip(sv, game, my_ike, 0))
forged = next(k for k in range(4) if inv(my_ike)[k][2] & 0x3F)
kept = inv(my_ike)[forged][2]
apply(U.plan_inv_equip(sv, game, my_ike, forged))
apply(U.plan_inv_unequip(sv, game, my_ike, 0))
assert inv(my_ike)[0][2] == kept
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "moved.gci"
    rep = sess.write(out)
    assert rep["ok"], rep
    assert gci.slot_info(out.read_bytes()[gci.GCI_HDR:], 0x1A000, 0x6000)["status"] == "valid (CRC ok)"
    assert U.has_acted(U.unit_bytes(S.Session(out.read_bytes()).view("0x1a000"), my_ike))
print("turn state OK: three moved units read from an old suspend; mark moved, unequip and re-equip write only what they should")

# 9. moving, bringing in and copying units
def lists(view):
    """The armies as the game's loader rebuilds them (0x80016628): follow each chain from its head, then append the unlinked units."""
    recs = {view.roster[k] + 1: U.unit_bytes(view, k) for k in view.rec}
    out = {}
    for army in range(8):
        mine = {n: r for n, r in recs.items() if r[4] == army}
        heads = [n for n, r in mine.items() if not r[5] and r[6]]
        assert len(heads) <= 1, ("two chains in one army", army, heads)
        order, n, before = [], heads[0] if heads else 0, 0
        while n:
            assert n in mine and mine[n][5] == before and n not in order, ("broken chain", army, n, before)
            order.append(n)
            before, n = n, mine[n][6]
        order += [n for n, r in mine.items() if not r[5] and not r[6]]
        assert sorted(order) == sorted(mine), ("unit lost from its army", army, set(mine) - set(order))
        out[army] = order
    return out


sess = S.Session(raw)
sv = sess.view("0x1a000")
bf = M.load("bmap31")
was = lists(sv)
me, ashnard = sv.pid_of("IKE"), next(k for k in sv.rec if sv.pid_label(k) == "Ashnard")
snapshot = {k: U.unit_bytes(sv, k) for k in sv.rec}
ed = U.plan_move(sv, game, me, 31, 30, bf)
assert not ed.problems and not getattr(ed, "reshapes", False)
apply(ed)
now = U.unit_bytes(sv, me)
assert (now[13], now[14]) == (31, 30) and [i for i in range(143) if now[i] != snapshot[me][i]] == [14]
for target, why in (((31, 28), "already stands"), ((31, 30), "already on that tile"), ((0, 0), "outside the map"), ((70, 3), "outside")):
    try:
        U.plan_move(sv, game, me, *target, bf)
    except U.UnitError as e:
        assert why in str(e), (target, e)
    else:
        raise AssertionError(target)
roof = next((x, y) for y in range(63) for x in range(63) if bf.at(x, y)[0] == "Roof")
assert any("cannot normally stand on roof" in p for p in U.plan_move(sv, game, me, *roof, bf).problems)
flier = sv.pid_of("JILL")
assert not U.plan_move(sv, game, flier, *roof, bf).problems, "a wyvern can sit on a roof"
print("move OK: two bytes at most; occupied and outside tiles refused; walls and roofs ask first, fliers excepted")

waiting = U.bench(sv)
titania = sv.pid_of("TIAMAT")
assert titania in waiting and me not in waiting and len(waiting) == 28
for who in (titania, waiting[len(waiting) // 2], waiting[-1]):          # from the head, middle and end of the bench chain
    x, y = next((x, y) for y in range(38, 54) for x in range(24, 40)
                if bf.passable(x, y, game.classes[0]["move_type"]) and U.unit_at(sv, x, y) is None)
    ed = U.plan_deploy(sv, game, who, x, y, bf)
    apply(ed)
    r = U.unit_bytes(sv, who)
    assert r[4] == 0 and (r[13], r[14]) == (x, y) and r[23] > 0 and struct.unpack_from(">I", r, 15)[0] & 0x41F == 0x400
    armies = lists(sv)
    assert sv.roster[who] + 1 in armies[0] and sv.roster[who] + 1 not in armies[5]
assert len(lists(sv)[0]) == len(was[0]) + 3 and len(lists(sv)[5]) == len(was[5]) - 3
assert all(U.unit_bytes(sv, k)[:4] == snapshot[k][:4] and U.unit_bytes(sv, k)[58:98] == snapshot[k][58:98] for k in sv.rec)
try:
    U.plan_deploy(sv, game, me, 25, 50, bf)
except U.UnitError as e:
    assert "bench" in str(e)
else:
    raise AssertionError("Ike is already out")
print("deploy OK: three characters brought off the bench; both army chains stay whole")

soldier = next(k for k in sv.rec if sv.pid_label(k).startswith("Soldier #") and U.unit_bytes(sv, k)[4] == 1)
for army, spot in ((1, (31, 50)), (2, (30, 50)), (3, (32, 50)), (0, (29, 50))):
    sv = sess.view("0x1a000")
    before = {sv.pid_label(k) + str(sv.roster[k]): U.unit_bytes(sv, k) for k in sv.rec}
    others = (sess.view("0x1a000").sec, E_read(sv))
    count = len(sv.rec)
    ed = U.plan_new_unit(sv, game, soldier, army, *spot, bf)
    assert ed.reshapes and not ed.problems, ed.problems
    sess.commit(sv, ed)
    sv = sess.view("0x1a000")                                            # everything after the new unit moved
    assert len(sv.rec) == count + 1
    new = next(k for k, index in sv.roster.items() if index == ed.slot_index)
    r = U.unit_bytes(sv, new)
    assert r[4] == army and (r[13], r[14]) == spot and r[:4] == U.unit_bytes(sv, soldier)[:4] and r[23] > 0
    assert r[98:122] == bytes(24) and sv.roster[new] + 1 in lists(sv)[army]
    assert r[122:137] == U.unit_bytes(sv, soldier)[122:137] or army != 1, "an enemy copy keeps an enemy's orders"
    assert E_read(sv) == others[1], "convoy, gold and forged weapons are carried along unchanged"
    assert {sv.pid_label(k) + str(sv.roster[k]) for k in sv.rec if k != new} >= {k for k in before if not k.startswith("Soldier")}
    assert all(U.unit_bytes(sv, k) == before[n] for k in sv.rec for n in [sv.pid_label(k) + str(sv.roster[k])] if k != new and n in before)
hero_copy = U.plan_new_unit(sv, game, me, 1, 28, 50, bf)
assert any("named character" in p for p in hero_copy.problems)
sess.commit(sv, hero_copy)
sv = sess.view("0x1a000")
twin = next(k for k, index in sv.roster.items() if index == hero_copy.slot_index)
assert 0 not in gci.unit_skills(U.unit_bytes(sv, twin)) and 0 in gci.unit_skills(U.unit_bytes(sv, me)) and sv.pid_of("IKE") == me
assert U.unit_bytes(sv, twin)[8] == U.unit_bytes(sv, soldier)[8], "he joins the enemy's affiliation"
lists(sv)
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "bigger.gci"
    rep = sess.write(out)
    assert rep["ok"], rep
    new = out.read_bytes()
    assert len(new) == len(raw) and gci.slot_info(new[gci.GCI_HDR:], 0x1A000, 0x6000)["status"] == "valid (CRC ok)"
    assert all(new[gci.GCI_HDR + b: gci.GCI_HDR + b + n] == raw[gci.GCI_HDR + b: gci.GCI_HDR + b + n] for b, n in gci.SLOTS if b != 0x1A000)
    assert len(S.Session(new).view("0x1a000").rec) == 49 + 5
sess.revert()
assert bytes(sess.raw) == raw
print("new units OK: copies join blue, red, green and yellow; later sections move intact; other slots untouched")

# 10. health, on the trial-map suspend the author made after finishing the game (the card the game wrote after resuming an edited copy)
card = (FIX / "save-2026-12-03-after-clear.gci").read_bytes()
cd = card[gci.GCI_HDR:]
assert gci.u32(cd, 0x20000 + 0x50) == 0x858F75A8 and cd[0x20000 + 0x60] == gci.TYPE_USED, "the used-up marker holds the edited suspend's data"
sess = S.Session(card)
sv = sess.view("0x1a000")
slot = card[gci.GCI_HDR + 0x1A000: gci.GCI_HDR + 0x20000]
assert M.name_in_slot(slot, sv.sec) == "trial_03" and gci.slot_roles(cd)[0x1A000] == "suspend"
tm = M.load("trial_03")
there = [k for k in sv.rec if U.on_map(U.unit_bytes(sv, k))]
assert len(there) == 24 and all(tm.passable(U.unit_bytes(sv, k)[13], U.unit_bytes(sv, k)[14],
                                            U.unit_ctx(sv, game, k)["cls"]["move_type"]) for k in there)
oscar, my_ike = sv.pid_of("OSCAR"), sv.pid_of("IKE")
assert U.unit_bytes(sv, oscar)[23] == 9
was = U.unit_bytes(sv, oscar)
ed = U.plan_hp(sv, game, oscar, 60)
assert "HP 9 -> 60 of 60" in ed.text and not ed.problems
apply(ed)
now = U.unit_bytes(sv, oscar)
assert now[23] == 60 and [i for i in range(143) if now[i] != was[i]] == [23]
apply(U.plan_hp(sv, game, oscar, 1))
foe = next(k for k in there if U.unit_bytes(sv, k)[4] == 1)
apply(U.plan_hp(sv, game, foe, 5))
sitting = next(k for k in sv.rec if U.unit_bytes(sv, k)[4] == 5)
chapter = S.Session(card).view("0x2000")
for args, why in (((sv, game, oscar, 0), "from 1 to 60"), ((sv, game, oscar, 61), "from 1 to 60"), ((sv, game, oscar, 1), "already has"),
                  ((sv, game, sitting, 5), "not on the map"), ((chapter, game, chapter.pid_of("IKE"), 5), "only a battle suspend")):
    try:
        U.plan_hp(*args)
    except U.UnitError as e:
        assert why in str(e), e
    else:
        raise AssertionError(why)
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "hp.gci"
    rep = sess.write(out)
    assert rep["ok"], rep
    back = S.Session(out.read_bytes()).view("0x1a000")
    assert U.unit_bytes(back, oscar)[23] == 1 and U.unit_bytes(back, foe)[23] == 5
print("health OK: one byte each, held to 1..maximum, bench and between-chapter slots refused, trial map read")

# 11. bringing back the fallen (the author's report: Boyd, Nasir and Elincia came back in the unit list but invisible and untouchable)
card = (FIX / "save-2026-12-03-after-clear.gci").read_bytes()
broken = (FIX / "save-2026-12-03-fallen-brought-back.gci").read_bytes()
bv = S.Session(broken).view("0x1a000")
stuck = sorted(bv.pid_label(k) for k in bv.rec if U.is_stranded(U.unit_bytes(bv, k)))
assert stuck == ["Boyd", "Elincia", "Nasir"], stuck
for fixture in sorted(FIX.glob("*.gci")):                              # nobody the game itself saved is stranded
    if "brought-back" in fixture.name:
        continue
    d = fixture.read_bytes()
    if gci.slot_info(d[gci.GCI_HDR:], 0x1A000, 0x6000)["hdr_ok"]:
        v = S.Session(d).view("0x1a000")
        assert not any(U.is_stranded(U.unit_bytes(v, k)) for k in v.rec), fixture.name
sess = S.Session(card)
sv = sess.view("0x1a000")
tm = M.load("trial_03")
for who in ("BOLE", "NASIR", "ERINCIA_QUEEN"):
    key = sv.pid_of(who)
    r = U.unit_bytes(sv, key)
    assert r[4] == 6 and struct.unpack_from(">I", r, 15)[0] == 0x01008408 and r[23] == 0
    x, y = next((x, y) for y in range(10) for x in range(10) if U.unit_at(sv, x, y) is None
                and tm.passable(x, y, U.unit_ctx(sv, game, key)["cls"]["move_type"]))
    ed = U.plan_deploy(sv, game, key, x, y, tm)
    assert any("fallen" in p for p in ed.problems)
    apply(ed)
    r = U.unit_bytes(sv, key)
    assert r[4] == 0 and struct.unpack_from(">I", r, 15)[0] == 0x400 and r[23] > 0 and not U.is_hidden(r), hex(struct.unpack_from(">I", r, 15)[0])
    lists(sv)
sess = S.Session(broken)
sv = sess.view("0x1a000")
for key in [k for k in sv.rec if U.is_stranded(U.unit_bytes(sv, k))]:
    was = U.unit_bytes(sv, key)
    apply(U.plan_unhide(sv, game, key))
    r = U.unit_bytes(sv, key)
    assert struct.unpack_from(">I", r, 15)[0] == 0x400 and r[23] == was[23] and (r[13], r[14]) == (was[13], was[14])
    assert [i for i in range(143) if was[i] != r[i]] in ([15, 17], [15, 17, 18]), [i for i in range(143) if was[i] != r[i]]
assert not any(U.is_hidden(U.unit_bytes(sv, k)) for k in sv.rec)
try:
    U.plan_unhide(sv, game, sv.pid_of("IKE"))
except U.UnitError as e:
    assert "marks" in str(e)
else:
    raise AssertionError("Ike needs no repair")
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "repaired.gci"
    assert sess.write(out)["ok"]
    back = S.Session(out.read_bytes()).view("0x1a000")
    assert not any(U.is_hidden(U.unit_bytes(back, k)) for k in back.rec)
# the card the game wrote after the author resumed that file and played on to turn 17: the benched characters they brought in fought (some
# acted, took damage or died), the three fallen ones never got a figure
later = (FIX / "save-2026-12-03-brought-back-turn17.gci").read_bytes()
assert gci.u32(later[gci.GCI_HDR:], 0x20000 + 0x50) == gci.u32(broken[gci.GCI_HDR:], 0x1A000 + 0x50), "the game resumed the edited file"
sess = S.Session(later)
sv = sess.view("0x1a000")
assert M.turn_in_slot(later[gci.GCI_HDR + 0x1A000:gci.GCI_HDR + 0x20000], sv.sec) == (17, 0)
state = {name: U.unit_bytes(sv, sv.pid_of(name)) for name in ("BOLE", "NASIR", "ERINCIA_QUEEN", "SENERIO", "CHINON", "HAAR")}
assert all(U.is_stranded(state[n]) for n in ("BOLE", "NASIR", "ERINCIA_QUEEN"))
assert U.has_acted(state["SENERIO"]) and U.has_acted(state["HAAR"]) and state["HAAR"][23] == 20 and not U.is_hidden(state["HAAR"])
boyd = sv.pid_of("BOLE")
old = (state["BOLE"][13], state["BOLE"][14])
intruder = next(k for k in sv.rec if U.unit_bytes(sv, k)[4] == 1)
sess.commit(sv, types.SimpleNamespace(writes=[(sv.rec[intruder] + gci.MAP_X, bytes(old))], text="an enemy walks onto the invisible unit"))
try:
    U.plan_unhide(sv, game, boyd)
except U.UnitError as e:
    assert "tile" in str(e)
else:
    raise AssertionError("a shared tile needs the map")
ed = U.plan_unhide(sv, game, boyd, tm)
apply(ed)
new = (U.unit_bytes(sv, boyd)[13], U.unit_bytes(sv, boyd)[14])
assert new != old and abs(new[0] - old[0]) + abs(new[1] - old[1]) <= 2 and U.unit_at(sv, *new) == boyd and "because" in ed.text, (old, new)
for name in ("NASIR", "ERINCIA_QUEEN"):
    apply(U.plan_unhide(sv, game, sv.pid_of(name), tm))
assert not any(U.is_stranded(U.unit_bytes(sv, k)) for k in sv.rec)
print("fallen OK: brought back with every absent mark cleared; the author's three invisible units are found and repaired, shared tiles handled")

# 12. how many units fit: your characters stop at what a between-chapters save holds, the battle at what a suspend holds
sess = S.Session(raw)
sv = sess.view("0x1a000")
bf = M.load("bmap31")
soldier = next(k for k in sv.rec if sv.pid_label(k).startswith("Soldier #") and U.unit_bytes(sv, k)[4] == 1)
free = [(x, y) for y in range(63) for x in range(63) if bf.passable(x, y, U.unit_ctx(sv, game, soldier)["cls"]["move_type"])]
total, mine = U.roster_use(sv)
assert (total, mine, U.MY_LIMIT, U.BATTLE_LIMIT) == (49, 42, 90, 149)


def add(army):
    global sv
    spot = next(s for s in free if U.unit_at(sv, *s) is None)
    ed = U.plan_new_unit(sv, game, soldier, army, *spot, bf)
    sess.commit(sv, ed)
    sv = sess.view("0x1a000")
    return ed


while U.roster_use(sv)[1] < U.MY_LIMIT:
    assert not add(0).problems
try:
    add(0)
except U.UnitError as e:
    assert "room for 90" in str(e), e
else:
    raise AssertionError("a 91st character")
first_warning = None
while True:
    before = U.roster_use(sv)[0]
    try:
        ed = add(1)
    except U.UnitError as e:
        assert "no room" in str(e), e
        break
    if ed.problems and first_warning is None:
        first_warning = (before, ed.problems[0])
assert len(sv.rec) == U.BATTLE_LIMIT and first_warning[0] == U.BATTLE_LIMIT - U.ROOM_WANTED and "would fit" in first_warning[1], first_warning
lists(sv)
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "full.gci"
    assert sess.write(out)["ok"]
    assert len(S.Session(out.read_bytes()).view("0x1a000").rec) == U.BATTLE_LIMIT
print("limits OK: 90 characters of yours, 149 units in a suspend, a warning for the last 30 places; the full slot writes and reads back")
# 13. the laguz transformation gauge. In-game evidence first. Nasir's gauge fell 12 -> 0 over turns 13..17 and Nasir changed back. And on
# the author's Ch.1 card Ike, an untransformed dragon with gauge 8 at turn 3, was a Black Dragon with gauge 19 at turn 5: full at 20, less 1 a fight
def laguz(path, name, slot="0x1a000"):
    v = S.Session((FIX / path).read_bytes()).view(slot)
    return U.beast_gauge(game, U.unit_bytes(v, v.pid_of(name)))


def form(shifted, value):
    return dict(value=value, shifted=shifted, fixed=False, band=False)


assert laguz("save-2026-12-03-fallen-brought-back.gci", "NASIR") == form(True, 12)
assert laguz("save-2026-12-03-brought-back-turn17.gci", "NASIR") == form(False, 0)
assert laguz("save-2026-12-03-dragon-ike-turn5.gci", "IKE", "0x20000") == form(False, 8)
assert laguz("save-2026-12-03-dragon-ike-turn5.gci", "IKE") == form(True, 19)
assert laguz("save-2026-12-03-dragon-ike-red.gci", "IKE") == form(False, 0)
sess = S.Session(raw)
sv = sess.view("0x1a000")
lethe, nasir, my_ike = sv.pid_of("LETHE"), sv.pid_of("NASIR"), sv.pid_of("IKE")
assert U.beast_gauge(game, U.unit_bytes(sv, my_ike)) is None
assert U.beast_gauge(game, U.unit_bytes(sv, nasir)) == form(False, 0)
was = U.unit_bytes(sv, nasir)
ed = U.plan_gauge(sv, game, nasir, 20)
assert "beast gauge 0 -> 20" in ed.text and not ed.problems
apply(ed)
now = U.unit_bytes(sv, nasir)
assert [i for i in range(143) if now[i] != was[i]] == [11] and now[11] == 20
apply(U.plan_gauge(sv, game, lethe, 0))
apply(U.plan_gauge(sv, game, lethe, 13))
assert U.gauge_outlook(U.beast_gauge(game, U.unit_bytes(sv, lethe))) == \
    "In beast form: changes back after 5 more turn starts of its side, sooner if it fights."
human = U.beast_gauge(game, U.unit_bytes(sv, nasir))
assert "after its next fight, or when its side's next turn starts" in U.gauge_outlook(human)
assert "when its side's next turn starts, sooner" in U.gauge_outlook(human, 16) and "after 5 more" in U.gauge_outlook(human, 0)
chapter = S.Session(raw).view("0x2000")
sitting = next(k for k in sv.rec if U.unit_bytes(sv, k)[4] == 5 and U.beast_gauge(game, U.unit_bytes(sv, k)))
for args, why in (((sv, game, my_ike, 5), "not a laguz"), ((sv, game, lethe, 21), "from 0 to 20"), ((sv, game, lethe, -1), "from 0 to 20"),
                  ((sv, game, lethe, 13), "already 13"), ((sv, game, sitting, 5), "not on the map"),
                  ((chapter, game, chapter.pid_of("LETHE"), 5), "only a battle suspend")):
    try:
        U.plan_gauge(*args)
    except U.UnitError as e:
        assert why in str(e), e
    else:
        raise AssertionError(why)
old = S.Session((FIX / "save-2026-12-01-new.gci").read_bytes()).view("0x1a000")    # a used-up suspend: its units still read
feral = next(k for k in old.rec if old.pid_label(k).startswith("Feral One"))
state = U.beast_gauge(game, U.unit_bytes(old, feral))
assert state["fixed"] and "ignores the gauge" in U.gauge_outlook(state)
# a worn Demi Band stops the gauge: the edit is possible but says so
band = next(i for i in game.items if i["internal"] == U.BAND_ITEM)
reyson = next(k for k in sv.rec if sv.pid_label(k) == "Reyson")
if not any(not i for i, _, _ in U.read_inventory(sv, reyson)[4:]):
    apply(U.plan_inv_remove(sv, game, reyson, 4))
apply(U.plan_inv_add(sv, game, reyson, band))
slot = next(n for n, (i, _, _) in enumerate(U.read_inventory(sv, reyson)) if i == band["id"])
if not U.read_inventory(sv, reyson)[slot][2] & gci.EQUIPPED:
    apply(U.plan_inv_equip(sv, game, reyson, slot))
g = U.beast_gauge(game, U.unit_bytes(sv, reyson))
assert g["band"] and "Demi Band" in U.gauge_outlook(g)
assert any("Demi Band" in p for p in U.plan_gauge(sv, game, reyson, 4).problems)
# class changes keep the gauge in step with the form
card = S.Session((FIX / "save-2026-12-03-dragon-ike-turn5.gci").read_bytes())
tv = card.view("0x20000")
k = tv.pid_of("IKE")
ids = {c["internal"]: c["id"] for c in game.classes}
for internal, said, value in (("REDDRAGON", "beast gauge 8 -> 20", 20), ("DRAGON_R", "beast gauge 20 -> 0", 0),
                              ("BLACKDRAGON", "beast gauge 0 -> 20", 20), ("RANGER", "beast gauge 20 -> 0", 0), ("HERO", None, 0)):
    ed = U.plan_class_change(tv, game, k, ids[internal])
    assert (said in ed.text) if said else ("beast gauge" not in ed.text), (internal, ed.text)
    card.commit(tv, ed)
    tv = card.view("0x20000")
    assert U.unit_bytes(tv, k)[11] == value, internal
# a copy of a transformed unit keeps its gauge
sess = S.Session(raw)
sv = sess.view("0x1a000")
lethe = sv.pid_of("LETHE")
bf = M.load("bmap31")
spot = next((x, y) for y in range(63) for x in range(63) if U.unit_at(sv, x, y) is None
            and bf.passable(x, y, U.unit_ctx(sv, game, lethe)["cls"]["move_type"]))
ed = U.plan_new_unit(sv, game, lethe, 1, *spot, bf)
sess.commit(sv, ed)
sv = sess.view("0x1a000")
copy = next(k for k, index in sv.roster.items() if index == ed.slot_index)
assert U.beast_gauge(game, U.unit_bytes(sv, copy)) == U.beast_gauge(game, U.unit_bytes(sv, sv.pid_of("LETHE")))
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "gauge.gci"
    assert sess.write(out)["ok"]
    back = S.Session(out.read_bytes()).view("0x1a000")
    assert back.rec.keys() == sv.rec.keys()
print("beast gauge OK: one byte, laguz on the map only, Demi Band warned, class changes keep it in step; matches two games played on")
# a unit in your army with no tile (seen in game: the recruit talk moved the benched Mia, not the second copy standing on the map)
stray_raw = (FIX / "save-2026-12-04-offmap.gci").read_bytes()
sess = S.Session(stray_raw)
sv = sess.view("0x1a000")
ch7 = M.load("bmap08")
strays = U.off_map(sv, ch7)
assert [sv.pid_label(k) for k in strays] == ["Mia #1"], [sv.pid_label(k) for k in strays]
k = strays[0]
r = U.unit_bytes(sv, k)
assert r[4] == 0 and (r[13], r[14]) == (25, 65) and (ch7.width, ch7.height) == (26, 22)
green = next(x for x in sv.rec if sv.pid_label(x) == "Mia #2")
assert U.unit_bytes(sv, green)[4] == 2 and sv.roster[k] < sv.roster[green], "the talk finds the first one in roster order: yours"
assert not U.off_map(S.Session(raw).view("0x1a000"), M.load("bmap31")), "an ordinary battle has nobody outside the map"
spot = next((x, y) for y in range(ch7.height) for x in range(ch7.width) if U.unit_at(sv, x, y) is None
            and ch7.passable(x, y, U.unit_ctx(sv, game, k)["cls"]["move_type"]))
ed = U.plan_move(sv, game, k, *spot, ch7)
assert "from outside the map" in ed.text, ed.text
sess.commit(sv, ed)
sv = sess.view("0x1a000")
r2 = U.unit_bytes(sv, k)
assert (r2[13], r2[14]) == spot and not U.off_map(sv, ch7)
assert [i for i in range(len(r)) if r[i] != r2[i]] == [13, 14, 17], "tile and the out-on-the-map mark, nothing else"
assert struct.unpack_from(">I", r2, 15)[0] == 0x420
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "back.gci"
    assert sess.write(out)["ok"]
    assert not U.off_map(S.Session(out.read_bytes()).view("0x1a000"), ch7)
print("off-map unit OK: found, given a tile and the deployed mark; ordinary battles report none")
print("ALL SUSPEND TESTS PASSED")
