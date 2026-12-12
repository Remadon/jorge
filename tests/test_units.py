"""Unit editing tests: stats with class caps, class change modelled on the game's promotion routine.
Run: python3 -I tests/test_units.py   (needs disc/files for the game tables)"""
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import gci  # noqa: E402
import supports as S  # noqa: E402
import units as U  # noqa: E402
from jorge_app import model  # noqa: E402

game = model.Game(ROOT / "disc" / "files")
raw = (ROOT / "tests" / "fixtures" / "save-2026-12-01-old.gci").read_bytes()      # fixed copy of the save, so the expected numbers stay put
SLOTS = [hex(b) for b, _ in gci.SLOTS if gci.slot_info(raw[gci.GCI_HDR:], b, dict(gci.SLOTS)[b])["hdr_ok"]]


def view(slot):
    return S.Save(raw, slot, names=game.names, table=game.supports)


def apply(sv, ed):
    for off, data in ed.writes:
        sv.raw[off:off + len(data)] = data


# 1. class table
cl = game.classes
assert len(cl) == 115 and cl[0]["internal"] == "RANGER" and cl[1]["internal"] == "HERO" and cl[1]["name"] == "Lord"
assert cl[1]["promote_to"] == "RANGER" or cl[0]["promote_to"] == "HERO"
assert all(len(c["min_exp"]) == 8 for c in cl)
assert cl[30]["min_exp"] == [0, 71, 0, 0, 0, 0, 0, 0]          # Paladin/F L: lance C (the '*' marks are zero)
male, fem = cl[25], cl[29]
assert male["internal"] == "PALADIN_S" and fem["internal"] == "PALADIN_S/F" and male["cap"] != fem["cap"], "gender records differ in caps"
assert male["twin"] == fem["index"] and fem["twin"] == male["index"] and fem["female"] and not male["female"]
print(f"class table OK: {len(cl)} classes, male/female records paired with different caps")

# 2. the invariant behind Shove: 'twice' <=> no Shove, in every record of every slot
n = 0
for slot in SLOTS:
    sv = view(slot)
    for pid in sv.rec:
        c = U.unit_ctx(sv, game, pid)
        assert (U.SKILL_TWICE in c["skills"]) != (U.SKILL_SHOVE in c["skills"]), (slot, c["name"])
        assert not (U.SKILL_SMITE in c["skills"] and U.SKILL_SHOVE not in c["skills"])
        assert c["female"] == c["cls"]["female"] or c["cls"]["twin"] is None
        n += 1
print(f"skill invariants OK in {n} records (twice <=> no Shove, Smite needs Shove, female skill matches /F class)")

# 3. replay Ike's real promotion (slot 0x2000 Ranger lv 20 -> slot 0xa000 Lord lv 1): predicted bytes equal the real ones where the game does it
sa, sb = view("0x2000"), view("0xa000")
ike = sa.pid_of("IKE")
ra, rb = U.unit_bytes(sa, ike), U.unit_bytes(sb, ike)
ed = U.plan_class_change(sa, game, ike, struct.unpack_from(">H", rb, 2)[0], promote=True)
pred = bytearray(ra)
for off, data in ed.writes:
    pred[off - sa.rec[ike]:off - sa.rec[ike] + len(data)] = data
for i in (2, 3, 9, 23, 34, 35, 36, 37, 38, 39, 40, 41, 26, 27, 28, 29, 30, 31, 32, 33):
    assert pred[i] == rb[i], f"promotion replay differs at record byte {i}: {pred[i]} vs real {rb[i]}"
assert set(ed.skills_added) == {2} and set(ed.skills_removed) == {77}      # higher, eventcc (the real save also has Aether, given by a story event)
assert not ed.problems
print("promotion replay OK: class, level, current HP, halved growth carry, stat gains and skills match Ike's real record")

# 4. every class on every unit of every slot, applied to a scratch copy
checked = 0
for slot in SLOTS:
    for pid in view(slot).rec:
        for c in cl:
            sv = view(slot)
            before = U.unit_bytes(sv, pid)
            ctx = U.unit_ctx(sv, game, pid)
            ed = U.plan_class_change(sv, game, pid, c["id"])
            apply(sv, ed)
            after = U.unit_bytes(sv, pid)
            nc = U.unit_ctx(sv, game, pid)
            assert nc["cls"]["id"] == c["id"] and nc["totals"] == ed.new_totals
            assert nc["totals"] == gci.unit_stats(game.stats, after)[0]
            assert all(0 <= t <= m for t, m in zip(nc["totals"], c["cap"])) or ctx["totals"] == nc["totals"], (slot, ctx["name"], c["internal"])
            # the extremes: totals never end up above the new class cap unless they already were and no change was needed (cannot happen: clamped)
            assert all(t <= m for t, m in zip(nc["totals"], c["cap"]))
            assert (3 in nc["skills"]) != (68 in nc["skills"]) and not (69 in nc["skills"] and 68 not in nc["skills"])
            assert all(after[90 + i] >= c["min_exp"][i] for i in range(8))
            assert 1 <= after[23] <= nc["totals"][0] or after[23] == min(before[23], nc["totals"][0]) or nc["totals"][0] == 0, (slot, ctx["name"], c["internal"], after[23], nc["totals"][0])
            changed = {i for i in range(gci.UNIT_BYTES) if before[i] != after[i]}
            assert changed <= {2, 3, U.GAUGE_BYTE, 23, *range(26, 34), *range(42, 58), *range(90, 98)}, (slot, ctx["name"], c["internal"], sorted(changed))
            # the beast gauge follows the form: full on entering a beast form, empty on leaving it or becoming beorc, otherwise untouched
            beast, was = U.SK_LYCANTHROPE in nc["skills"], U.SK_LYCANTHROPE in ctx["skills"]
            if U.SK_ANIMALIZE not in nc["skills"]:
                assert after[U.GAUGE_BYTE] == 0, (slot, ctx["name"], c["internal"])
            elif beast != was:
                assert after[U.GAUGE_BYTE] == (U.GAUGE_MAX if beast else 0), (slot, ctx["name"], c["internal"])
            else:
                assert after[U.GAUGE_BYTE] == before[U.GAUGE_BYTE], (slot, ctx["name"], c["internal"])
            for p2 in sv.rec:           # nobody else was touched
                if p2 != pid:
                    assert U.unit_bytes(sv, p2) == U.unit_bytes(view(slot), p2)
            checked += 1
    break_after = None
print(f"class change OK: {checked} unit x class combinations, stats within caps, skill invariants, weapon minimums, only the intended bytes change")

# 5. promotion flavour resets level/exp and halves the carry
sv = view("0xa000")
pid = sv.pid_of("TIAMAT")
ctx = U.unit_ctx(sv, game, pid)
ed = U.plan_class_change(sv, game, pid, 30, promote=True)
apply(sv, ed)
r = U.unit_bytes(sv, pid)
assert r[9] == 1 and r[10] == 0 and list(r[34:42]) == [x // 2 for x in ctx["carry"]]
print("promotion flavour OK")

# 6. compatibility warnings
sv = view("0xa000")
mist = sv.pid_of("MIST")
w = U.plan_class_change(sv, game, mist, 26)             # Paladin (male record) on a female unit
assert any("female" in p for p in w.problems), w.problems
w = U.plan_class_change(sv, game, sv.pid_of("IKE"), 36)  # Pegasus Knight/F on a male unit
assert any("female class record" in p for p in w.problems)
laguz = next(c for c in cl if c["race"] != "human")
w = U.plan_class_change(sv, game, sv.pid_of("IKE"), laguz["id"])
assert any("races do not mix" in p for p in w.problems)
assert not U.plan_class_change(sv, game, mist, 36).problems
try:
    U.plan_class_change(sv, game, mist, 999)
    raise AssertionError("class 999 should be refused")
except U.UnitError:
    pass
print("compatibility warnings OK (gender record, race, unknown class)")

# 7. stats
sv = view("0xa000")
ike = sv.pid_of("IKE")
ctx = U.unit_ctx(sv, game, ike)
same = U.plan_stats(sv, game, ike, ctx["totals"])
assert not same.problems and same.changed == []
before = U.unit_bytes(sv, ike)
apply(sv, same)
assert U.unit_bytes(sv, ike) == before, "setting the stats it already has must not change a byte"
t = list(ctx["totals"])
t[1] += 3
t[6] -= 2
ed = U.plan_stats(sv, game, ike, t)
assert ed.changed == [1, 6] and not ed.problems
apply(sv, ed)
nc = U.unit_ctx(sv, game, ike)
assert nc["totals"] == t and gci.unit_stats(game.stats, U.unit_bytes(sv, ike))[0] == t
assert nc["gains"][1] == ctx["gains"][1] + 3 and nc["gains"][6] == ctx["gains"][6] - 2
over = list(ctx["totals"])
over[2] = ctx["cls"]["cap"][2] + 1
ed = U.plan_stats(sv, game, ike, over)
assert len(ed.problems) == 1 and "cap" in ed.problems[0]
hp = list(ctx["totals"])
hp[0] += 10
sv2 = view("0xa000")
apply(sv2, U.plan_stats(sv2, game, ike, hp))
assert U.unit_bytes(sv2, ike)[23] == U.unit_bytes(view("0xa000"), ike)[23] + 10, "full-health unit: current HP follows the new maximum"
for bad in ([-1] + ctx["totals"][1:], ctx["totals"][:1] + [999] + ctx["totals"][2:], [1, 2, 3]):
    try:
        U.plan_stats(sv, game, ike, bad)
        raise AssertionError(f"{bad} should be refused")
    except U.UnitError:
        pass
print("stat editing OK: gains recomputed, caps warned, HP follows, impossible values refused")

# 8. a full write: only the unit's bytes and the slot CRC change
sess = S.Session(raw)
sv = sess.view("0xa000")
sess.commit(sv, U.plan_class_change(sv, game, sv.pid_of("MIST"), 36))
sess.commit(sv, U.plan_stats(sv, game, sv.pid_of("MIST"), [20, 5, 5, 10, 16, 10, 7, 7]))
with tempfile.TemporaryDirectory() as d:
    rep = sess.write(Path(d) / "out.gci")
assert rep["ok"] and not rep["stray"] and not rep["bad_crc"], rep
print(f"write OK: {rep['bytes_changed']} bytes changed, slot CRC valid")


# 9. skills: the table, the editor and the sources
import levelup as L  # noqa: E402

info = game.skill_info
import collections  # noqa: E402
assert collections.Counter(s["kind"] for s in info) == {"internal": 52, "equip": 39, "ability": 7}
assert [info[k]["name"] for k in (34, 35, 60, 76)] == ["Knife", "Lumina", "Steal", "Aether"] and info[34]["help"] == "Allows user to wield knives."
assert all(s["cost"] for s in info if s["kind"] == "equip") and all(not s["cost"] for s in info if s["kind"] == "ability")
sv = view("0xa000")
mist = sv.pid_of("MIST")
ctx = U.unit_ctx(sv, game, mist)
same = U.plan_skills(sv, game, mist, ctx["skills"])
before = U.unit_bytes(sv, mist)
apply(sv, same)
assert U.unit_bytes(sv, mist) == before and not same.problems and same.added == [] and same.removed == []
ed = U.plan_skills(sv, game, mist, ctx["skills"] | {11})                 # Paragon (cost 15) on a unit whose class holds 15 already used
apply(sv, ed)
assert 11 in U.unit_ctx(sv, game, mist)["skills"] and ed.capacity[0] == U.capacity_used(game, ctx["skills"] | {11})
ed2 = U.plan_skills(view("0xa000"), game, mist, ctx["skills"] | {11, 76})
assert any("capacity" in p for p in ed2.problems), ed2.problems
ed3 = U.plan_skills(view("0xa000"), game, mist, (ctx["skills"] | {69}) - {68})
assert any("Smite needs Shove" in p for p in ed3.problems)
iv = view("0xa000")
volke = iv.pid_of("VOKE")
ed4 = U.plan_skills(iv, game, volke, U.unit_ctx(iv, game, volke)["skills"] - {34})
assert any("comes with the" in p for p in ed4.problems), ed4.problems
ed5 = U.plan_skills(iv, game, mist, ctx["skills"] | {6})                  # the boss flag
assert any("internal flag" in p for p in ed5.problems)
try:
    U.plan_skills(iv, game, mist, {200})
    raise AssertionError("skill 200 does not exist")
except U.UnitError:
    pass
print("skills OK: table kinds, no-op writes nothing, capacity / Smite / class-skill / internal-flag warnings")

# 10. real promotions in the later save: Tormod (Knife), Rhys (Lumina), Oscar and Soren (their extra weapons), replayed from the earlier save
raw_new = (ROOT / "tests" / "fixtures" / "save-2026-12-01-new.gci").read_bytes()
new_sv = S.Save(raw_new, "0xa000", names=game.names, table=game.supports)
old_sv = view("0x16000")
for who, star in (("TOPUCK", 8), ("KILROY", None)):
    po, pn = old_sv.pid_of(who), new_sv.pid_of(who)
    real, base = U.unit_bytes(new_sv, pn), U.unit_bytes(old_sv, po)
    cid = struct.unpack_from(">H", real, 2)[0]
    ed = U.plan_class_change(old_sv, game, po, cid, promote=True, star=star)
    pred = bytearray(base)
    for off, data in ed.writes:
        pred[off - old_sv.rec[po]:off - old_sv.rec[po] + len(data)] = data
    assert pred[2:4] == real[2:4] and pred[9] == real[9] == 1 and pred[10] == real[10] == 0, who
    assert pred[42:58] == real[42:58], f"{who}: skills differ (predicted {sorted(gci.unit_skills(bytes(pred)))} vs real {sorted(gci.unit_skills(real))})"
    assert pred[90:98] == real[90:98], f"{who}: weapon exp differs"
    assert pred[34:42] == real[34:42], f"{who}: halved carry differs"
print("real promotions replayed: Tormod (Sage + Knife) and Rhys (Bishop + Lumina) match the game byte for byte in skills, weapon exp, carry")
for who, want in (("SENERIO", 40), ("OSCAR", 39)):                       # Soren chose Staff (eqrd), Oscar chose Bow (eqbw)
    pn = new_sv.pid_of(who)
    assert want in gci.unit_skills(U.unit_bytes(new_sv, pn)), who
assert U.STAR_SKILL == {0: 36, 1: 37, 2: 38, 3: 39, 7: 40, 8: 34}
print("promotion weapon choices confirmed in the save: Soren Staff, Oscar Bow, Tormod Knife")

# 11. inventory: weapons live in slots 0-3, items and accessories in 4-7, each group kept gap-free (491 unit records agree)
sv = view("0xa000")
ike = sv.pid_of("IKE")
inv0 = U.read_inventory(sv, ike)
ed = U.plan_inv_add(sv, game, ike, "Elixir")
assert ed.slot in range(4, 8) and inv0[ed.slot][0] == 0 and not ed.problems and all(inv0[k][0] for k in range(4, ed.slot))
apply(sv, ed)
inv1 = U.read_inventory(sv, ike)
assert [x for k, x in enumerate(inv1) if k != ed.slot] == [x for k, x in enumerate(inv0) if k != ed.slot]
assert game.items[inv1[ed.slot][0] - 1]["name"] == "Elixir" and inv1[ed.slot][2] == 0
w = U.plan_inv_add(sv, game, ike, "Iron Sword")
assert w.slot in range(0, 4), "weapons go to the first free weapon slot"
apply(sv, U.plan_inv_uses(sv, game, ike, ed.slot, 1))
assert U.read_inventory(sv, ike)[ed.slot][1] == 1
assert any("at most" in p for p in U.plan_inv_uses(sv, game, ike, ed.slot, 200).problems)
first_item = next(k for k in range(4, 8) if U.read_inventory(sv, ike)[k][0])
before = U.read_inventory(sv, ike)
rem = U.plan_inv_remove(sv, game, ike, first_item)
apply(sv, rem)
after = U.read_inventory(sv, ike)
kept = [x for k, x in enumerate(before) if k >= 4 and k != first_item and x[0]]
assert after[:4] == before[:4] and [x for x in after[4:] if x[0]] == kept and all(after[4 + k][0] for k in range(len(kept))), "items after a removed one move up"
assert any("laguz weapon" in p for p in U.plan_inv_add(sv, game, ike, next(it for it in game.items if it["internal"] == "HAWKBEAK")).problems)
for _ in range(8):
    try:
        apply(sv, U.plan_inv_add(sv, game, ike, "Vulnerary"))
    except U.UnitError:
        break
else:
    raise AssertionError("a full item group must refuse")
for _ in range(8):
    try:
        apply(sv, U.plan_inv_add(sv, game, ike, "Iron Sword"))
    except U.UnitError:
        break
else:
    raise AssertionError("a full weapon group must refuse")
print("inventory OK: weapons 0-3 / items 4-7, add, uses, remove (group moves up), laguz-weapon warning, full groups refused")

# 12. level-up simulation
rng = L.GameRng(seed=1)
vals = [rng.step() for _ in range(100000)]
assert all(0 <= v < 100 for v in vals) and all(9000 < sum(1 for v in vals if v // 10 == d) < 11000 for d in range(10)), "generator is uniform"
assert [L.GameRng(seed=5).step() for _ in range(3)] == [L.GameRng(seed=5).step() for _ in range(3)] and L.GameRng(state=[1, 2, 3]).s == [1, 2, 3]
for g_, blossom, want in ((50, False, .5), (50, True, .75), (150, False, 1.5), (95, False, .95), (0, False, 0), (200, False, 2.0)):
    r = L.GameRng(seed=7)
    mean = sum(L.stat_counters([g_] * 8, blossom, r)[0] for _ in range(20000)) / 20000
    assert abs(mean - want) < .03, (g_, blossom, mean)
assert L.clamp_to_cap([2, 1, 1, 0, 0, 0, 0, 0], [59, 26, 10, 10, 10, 10, 10, 10], [60, 26, 20, 20, 20, 20, 20, 20]) == [1, 0, 1, 0, 0, 0, 0, 0]
assert L.clamp_to_cap([1, 0, 0, 0, 0, 0, 0, 0], [64, 1, 1, 1, 1, 1, 1, 1], [60, 20, 20, 20, 20, 20, 20, 20])[0] == -4, "a stat above its cap is pulled down"
sv = view("0xa000")
for who, promote_to in (("MIST", "Valkyrie"), ("TIAMAT", None), ("IKE", None)):
    pid = sv.pid_of(who)
    c = U.unit_ctx(sv, game, pid)
    res = L.simulate(game, c, rng=L.GameRng(seed=11))
    assert res["level"] == 20 and all(t <= m for t, m in zip(res["totals"], res["cls"]["cap"]))
    assert (res["cls"]["name"] == promote_to) if promote_to else (res["cls"]["id"] == c["cls"]["id"])
    assert (res["promoted"] and any(r["kind"] == "promotion" for r in res["rows"])) == bool(promote_to)
    assert [r["level"] for r in res["rows"] if r["kind"] == "level"][-1] == 20
    again = L.simulate(game, c, rng=L.GameRng(seed=11))
    assert again["totals"] == res["totals"], "the same seed rolls the same level-ups"
    for r in res["rows"]:
        assert all(g >= 0 for g in r["gained"])
mres = L.simulate(game, U.unit_ctx(sv, game, sv.pid_of("MIST")), rng=L.GameRng(seed=11))
prow = next(r for r in mres["rows"] if r["kind"] == "promotion")
assert any(prow["gained"]) and prow["totals"] == [min(max(a, 0), c) for a, c in zip(prow["totals"], prow["cls"]["cap"])], "the promotion row lists the class base change"
before = [r for r in mres["rows"][:mres["rows"].index(prow)] if r["kind"] == "level"][-1]["totals"]       # last level in the base class
assert prow["gained"] == [t - b for t, b in zip(prow["totals"], before)], "promotion row = promoted totals minus the base class totals"
nolvl = L.simulate(game, U.unit_ctx(sv, game, sv.pid_of("MIST")), rng=L.GameRng(seed=2), promote=False)
assert nolvl["cls"]["name"] == "Cleric" and not nolvl["promoted"]
ctxm = U.unit_ctx(sv, game, sv.pid_of("MIST"))
mid = L.simulate(game, ctxm, rng=L.GameRng(seed=2), promote=True, promote_at=12, to_level=15)
assert mid["promoted"] and mid["level"] == 15 and [r for r in mid["rows"] if r["kind"] == "promotion"][0]["level"] == 1
assert L.promotion_target(game, U.unit_ctx(sv, game, sv.pid_of("IKE"))["cls"], U.unit_ctx(sv, game, sv.pid_of("IKE"))["skills"]) is None
# a real run of 13 level-ups: Tormod's gains between the two saves (Mage level 7 -> 20) sit inside the range the rules allow
po, pn = old_sv.pid_of("TOPUCK"), new_sv.pid_of("TOPUCK")
a, b = U.unit_ctx(old_sv, game, po), U.unit_ctx(new_sv, game, pn)
for i in range(8):
    gain, p_ = b["gains"][i] - a["gains"][i], a["growth"][i] / 100
    assert abs(gain - 13 * p_) <= 4 * (13 * p_ * (1 - p_)) ** .5 + 1, (L.STATS[i], gain, 13 * p_)
print("level-up simulation OK: generator, growth rules, Blossom, cap clamp, promotion path, seeds; Tormod's real 13 level-ups fit the rules")

# 13. the worn accessory's growth modifiers join the level-up roll (0x80034130 / 0x80037c20)
by_id = {i["internal"]: i for i in game.items}
assert by_id["SWORDERSRING"]["growth"] == [0, 0, 0, 5, 0, 5, 0, 0] and by_id["MAGESRING"]["growth"] == [0, 0, 10, 0, 0, 0, 0, 0]
assert by_id["KNIGHTSHIELD"]["growth"] == [0, 0, 0, 0, 30, 0, 0, 0] and by_id["IRONSWORD"]["growth"] == [0, -5, 0, 5, 5, 0, 0, -5]
av = view("0x1a000")
astrid = av.pid_of("STELLA")
c = U.unit_ctx(av, game, astrid)
assert c["accessory"]["internal"] == "KNIGHTSHIELD" and c["growth_bonus"] == [0, 0, 0, 0, 30, 0, 0, 0]
assert c["growth"] == list(game.stats["person_growth"][astrid - 1]), "the personal rates stay separate"
d = model.unit_details(game, av, astrid)
assert d["accessory"] == c["accessory"]["name"] and d["growth_bonus"] == c["growth_bonus"] and "+30" in d["growth_text"]
worn = L.simulate(game, c, rng=L.GameRng(seed=21))
same = L.simulate(game, dict(c, growth=[g + b for g, b in zip(c["growth"], c["growth_bonus"])], growth_bonus=[0] * 8), rng=L.GameRng(seed=21))
assert worn["rows"] == same["rows"], "the bonus acts exactly like a higher growth rate"
bare = L.simulate(game, dict(c, growth_bonus=[0] * 8), rng=L.GameRng(seed=21))
steps = sum(1 for r in worn["rows"] if r["kind"] == "level")
assert abs((worn["expected"][4] - bare["expected"][4]) - 0.30 * steps) < 1e-9 and worn["expected"][0] == bare["expected"][0]
# only a WORN accessory counts: take the equipped bit away and the bonus is gone; weapons in hand never add growth here
slot = next(k for k in range(4, 8) if U.read_inventory(av, astrid)[k][0] == by_id["KNIGHTSHIELD"]["id"])
av.raw[av.rec[astrid] + U.INV_OFF + 4 * slot + 3] &= ~gci.EQUIPPED & 0xFF
off = U.unit_ctx(av, game, astrid)
assert off["accessory"] is None and off["growth_bonus"] == [0] * 8
ik = U.unit_ctx(sv, game, sv.pid_of("IKE"))
assert ik["accessory"] is None and ik["growth_bonus"] == [0] * 8 and any(U.read_inventory(sv, ik["pid"])[k][2] & gci.EQUIPPED for k in range(4))
assert abs(L.average_points(50, True) - .75) < 1e-9 and abs(L.average_points(105, True) - (1 + .05 * 1.95)) < 1e-9 and L.average_points(230, False) == 2.3
print("accessory growth OK: Knight Ward adds Spd +30 while worn, only while worn; weapons' modifiers are not counted")

# 14. Move, Weight and Build as the game computes them (getters 0x8003a398 / 0x8003a1e0 / 0x8003a5b4), checked against the author's screenshot of
#     Kieran's promotion: HP+3 Str+2 Mag+2 Skl+2 Spd+2 Lck+0 Def+2 Res+3, Cn 11 (+1), Mv 9 (+1)
sv = view("0xa000")
kieran = sv.pid_of("KEVIN")
c = U.unit_ctx(sv, game, kieran)
assert c["cls"]["internal"] == "SOCIALKNIGHT_A" and c["body"] == (8, 33, 10), c["body"]
res = L.simulate(game, c, rng=L.GameRng(seed=3))
prow = next(r for r in res["rows"] if r["kind"] == "promotion")
assert prow["cls"]["internal"] == "PALADIN_A" and prow["body"] == (9, 35, 11) and prow["body_gained"] == (1, 2, 1) and res["body"] == (9, 35, 11)
clamped = [r for r in res["rows"][:res["rows"].index(prow)]][-1]["totals"]
if all(t < m for t, m in zip(clamped, c["cls"]["cap"])):
    assert prow["gained"] == [3, 2, 2, 2, 2, 0, 2, 3], prow["gained"]
assert all(r["body_gained"] == (0, 0, 0) for r in res["rows"] if r["kind"] == "level")
bare = L.simulate(game, dict(c, level=20, gains=[0] * 8), rng=L.GameRng(seed=3), to_level=1)
assert bare["rows"][0]["gained"] == [3, 2, 2, 2, 2, 0, 2, 3], "the screen's stat changes are the class base differences"
# the character's own modifiers count
who = {sv.pid_label(p): p for p in sv.rec}
assert U.unit_ctx(sv, game, who["Rolf"])["body"][2] == game.stats["class_build"][U.unit_ctx(sv, game, who["Rolf"])["job"] - 1] - 5
assert U.unit_ctx(sv, game, who["Mordecai"])["body"][2] == game.stats["class_build"][U.unit_ctx(sv, game, who["Mordecai"])["job"] - 1] + 6
# permanent gains (bytes 24, 25), Celerity and the clamps
ike = sv.pid_of("IKE")
r0 = bytearray(U.unit_bytes(sv, ike))
mv, wt, cn = gci.body_stats(game.stats, bytes(r0))
r0[24], r0[25] = 2, 2
assert gci.body_stats(game.stats, bytes(r0)) == (mv + 2, wt + 2, cn + 2)
r0[25] = 127
assert gci.body_stats(game.stats, bytes(r0))[0] == 20
apply(sv, U.plan_skills(sv, game, ike, U.unit_ctx(sv, game, ike)["skills"] | {gci.SKILL_CELERITY}))
assert info[gci.SKILL_CELERITY]["name"] == "Celerity" and U.unit_ctx(sv, game, ike)["body"] == (mv + 2, wt, cn)
assert [game.items[i]["internal"] for i, v in enumerate(game.stats["item_move"]) if v] == ["BOOTS"]
assert [game.items[i]["internal"] for i, v in enumerate(game.stats["item_build"]) if v] == ["BODYRING"]
d = model.unit_details(game, sv, ike)
assert (d["mv"], d["wt"], d["build"]) == (mv + 2, wt, cn)
print("Move / Weight / Build OK: Kieran's promotion matches the in-game screen, personal modifiers, permanent gains, Celerity, clamps")

print("ALL UNIT TESTS PASSED")
