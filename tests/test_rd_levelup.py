"""Radiant Dawn level-ups: the rules agree with the real save, the rolls behave as the code says, results write cleanly.
Run: python3 -I tests/test_rd_levelup.py   (needs disc10/)"""
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import rd_data  # noqa: E402
import rd_edit as E  # noqa: E402
import rd_levelup as L  # noqa: E402
import rd_save as D  # noqa: E402

T = rd_data.Data()
ORIG = (ROOT / "tests" / "fixtures" / "rd-save-2025-08-09.dat").read_bytes()
fresh = lambda: E.Session(ORIG, T)

# 1. the tables: growth rates as published for the heroine, and no saved character has gained more than there is room for
assert T.persons["MICAIAH"]["growth"] == [40, 15, 80, 40, 35, 80, 20, 90]
units = fresh().slot(0)["units"]
for u in units:
    assert all(g <= r for g, r in zip(u["gains"], L.room(T, u))), (u["person"], u["gains"], L.room(T, u))
    assert L.growths(T, u) == T.persons[u["person"]]["growth"]                        # nobody in this save has additions
at_cap = sum(g == r for u in units for g, r in zip(u["gains"], L.room(T, u)))
assert at_cap > 0, at_cap                                                             # some caps are really reached
print(f"tables OK: gains of all {len(units)} characters fit the room the code computes ({at_cap} stats exactly full)")

# 2. one stat's roll
rng = random.Random(1)
mean = lambda g, twice=False: sum(L.roll_stat(g, twice, rng) for _ in range(40000)) / 40000
assert L.roll_stat(0, False, rng) == 0 and L.roll_stat(-5, False, rng) == 0 and L.roll_stat(200, False, rng) == 2
assert abs(mean(35) - 0.35) < 0.01 and abs(mean(130) - 1.30) < 0.01 and abs(mean(50, True) - 0.75) < 0.01
# 3. whole level-ups
rates, limit = [40, 15, 80, 40, 35, 80, 20, 90], [30] * 8
for seed in range(3000):
    rng = random.Random(seed)
    one = L.battle_level(rates, limit, [0] * 8, False, rng)
    assert any(one) and all(v in (0, 1) for v in one)
    three = L.bonus_level(rates, limit, [0] * 8, False, random.Random(seed))
    assert sum(bool(v) for v in three) == 3, three
assert L.battle_level([0] * 8, limit, [0] * 8, False, random.Random(0)) == [1, 0, 0, 0, 0, 0, 0, 0]       # the floor of one point
assert L.battle_level([10, 90, 50, 0, 0, 0, 0, 0], [0, 0, 5, 5, 5, 5, 5, 5], [0] * 8, False, random.Random(3))[:2] == [0, 0]
assert L.bonus_level([200] * 8, [1, 1, 0, 0, 0, 0, 0, 0], [0] * 8, False, random.Random(0)) == [1, 1, 0, 0, 0, 0, 0, 0]
assert L.bonus_level([100] * 8, limit, [0] * 8, False, random.Random(0)) == [0, 0, 0, 0, 0, 1, 1, 1]       # equal rates: the first dropped
print("rolls OK: percentages, sure points, Blossom, at least one stat; Bonus EXP gives exactly three")

# 4. whole characters, across a promotion
s = fresh()
micaiah = s.find_unit(0, "Micaiah")
u = s.unit(0, micaiah)
assert u["level"] == 1 and u["job"] == "LIGHTSAGE" and not L.promotes_next(T, u)
got = L.simulate(T, u, 25, seed=11)
jobs = [st["job"] for st in got["steps"]]
assert len(got["steps"]) == 25 and jobs[:19] == ["LIGHTSAGE"] * 19 and got["steps"][19]["promotion"] == "SHAMAN" and jobs[20:] == ["SHAMAN"] * 5
assert got["unit"]["level"] == 6 and "AURORAL" in [k for k, _, _ in got["unit"]["skills"]] and u["level"] == 1, "the record is not touched"
for st in got["steps"]:
    assert all(v <= c for v, c in zip(st["stats"], T.classes[st["job"]]["cap"]))
assert L.simulate(T, u, 25, seed=11) == got
held = L.simulate(T, u, 25, promote=False, seed=11)
assert len(held["steps"]) == 19 and "promote" in held["stopped"]
top = L.simulate(T, u, 60, seed=5)
assert top["unit"]["level"] == 20 and top["unit"]["job"] == "SHAMAN" and "as high" in top["stopped"] and len(top["steps"]) == 39
s.apply(L.plan(s, 0, micaiah, got))
now = s.unit(0, micaiah)
assert (now["job"], now["level"], now["exp"], now["gains"], now["skills"]) == ("SHAMAN", 6, 0, got["unit"]["gains"], got["unit"]["skills"])
assert E.unit_info(s, 0, micaiah)["stats"] == got["steps"][-1]["stats"] and now["hp"] == got["steps"][-1]["stats"][0]
try:
    L.plan(s, 0, micaiah, got)
    raise AssertionError("a stale roll must be refused")
except E.RDError as e:
    assert "roll again" in str(e)
done = 0
for u in units:
    s = fresh()
    got = L.simulate(T, u, 7, bonus=done % 2 == 0, seed=done)
    if not got["steps"]:
        continue
    s.apply(L.plan(s, 0, u["slot"], got))
    back = D.parse(bytes(s.raw), 0, T)["units"]
    assert [x["slot"] for x in back] == [x["slot"] for x in units]
    for a, b in zip(units, back):
        if a["slot"] != u["slot"]:
            assert (a["job"], a["level"], a["gains"], a["skills"], a["items"] and [i and i["item"] for i in a["items"]]) == (
                b["job"], b["level"], b["gains"], b["skills"], b["items"] and [i and i["item"] for i in b["items"]]), a["person"]
    done += 1
assert done > 80, done
print(f"characters OK: promotion on the way at level 21, caps held, {done} rolls written and read back")

# 5. the command line
tmp = Path(tempfile.mkdtemp(prefix="jorge-test-lv-"))
(tmp / "in.dat").write_bytes(ORIG)
run = lambda *a: subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "rd_levelup.py"), *map(str, a)], capture_output=True, text=True)
r = run(tmp / "in.dat", 0, "Micaiah", "--levels", 3, "--bonus", "--seed", 4, "--apply", tmp / "out.dat")
assert r.returncode == 0 and "read back OK" in r.stdout and "level 4" in r.stdout, r
r = run(tmp / "in.dat", 0, "Micaiah", "--apply", tmp / "in.dat")
assert r.returncode == 1 and "refusing" in r.stderr and (tmp / "in.dat").read_bytes() == ORIG
print("command line OK")
print("ALL RADIANT DAWN LEVEL-UP TESTS PASSED")
