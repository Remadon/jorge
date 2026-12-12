"""Taking characters out of a Radiant Dawn save: armies keep their order, nothing else changes.
Run: python3 -I tests/test_rd_remove.py   (needs disc10/)"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import rd_data  # noqa: E402
import rd_edit as E  # noqa: E402
import rd_save as D  # noqa: E402

T = rd_data.Data()
ORIG = (ROOT / "tests" / "fixtures" / "rd-save-2025-08-09.dat").read_bytes()
BEFORE = D.parse(ORIG, 0, T)
fresh = lambda: E.Session(ORIG, T)


def armies(got):
    """{army: character places in chain order}, checking that the links agree with each other."""
    units = {u["slot"] + 1: u for u in got["units"]}
    out = {}
    for army in {u["army"] for u in got["units"]}:
        members = [n for n, u in units.items() if u["army"] == army]
        linked = [n for n in members if units[n]["links"][0] or units[n]["links"][1]]
        chain = []
        if linked:
            heads = [n for n in linked if not units[n]["links"][0]]
            assert len(heads) == 1, (army, heads)
            n = heads[0]
            while n:
                assert units[n]["army"] == army and n not in chain
                following = units[n]["links"][1]
                assert not following or units[following]["links"][0] == n
                chain.append(n)
                n = following
            assert sorted(chain) == sorted(linked)
        out[army] = chain + [n for n in members if n not in linked]
    return out


def stored(got):
    return [[i and (i["item"], i["uses"], i["flags"] & ~D.ITEM_EQUIPPED, i["forged"]) for i in c] for c in got["convoys"]]


ORDER = armies(BEFORE)
BMST = BEFORE["slot"]["sections"]["BMST"]
removed = refused = kept_total = 0
for u in BEFORE["units"]:
    s = fresh()
    try:
        ed = E.plan_remove(s, 0, u["slot"])
    except E.RDError as e:
        assert u["person"] in E.LORDS and "lord" in str(e), (u["person"], e)
        refused += 1
        continue
    moving = E.carried_items(s, 0, u["slot"])
    party = E.home_party(s, 0, u["slot"])
    s.apply(ed)
    got = s.slot(0)
    assert [x["slot"] for x in got["units"]] == [x["slot"] for x in BEFORE["units"] if x["slot"] != u["slot"]], "everyone else keeps their place"
    now = armies(got)
    for army, order in ORDER.items():
        assert now.get(army, []) == [n for n in order if n != u["slot"] + 1], (u["person"], army)
    old = {x["slot"]: x for x in BEFORE["units"]}
    for x in got["units"]:
        was = old[x["slot"]]
        assert all(x[k] == was[k] for k in ("person", "job", "army", "level", "exp", "hp", "gains", "skills", "item_raw", "wexp", "record", "pos", "flags"))
        assert x["links"] == was["links"] or u["slot"] + 1 in was["links"][:2], (u["person"], x["person"])
    gained = sum(bool(i) for i in got["convoys"][party]) - sum(bool(i) for i in BEFORE["convoys"][party])
    assert gained == len(moving), (u["person"], gained, moving)
    assert all(not (i and i["flags"] & D.ITEM_EQUIPPED) for i in got["convoys"][party])
    for p in range(3):
        assert p == party or stored(got)[p] == stored(BEFORE)[p]
    assert (got["gold"], got["bonus"], got["turn"], got["chapter"]) == (BEFORE["gold"], BEFORE["bonus"], BEFORE["turn"], BEFORE["chapter"])
    data = s.slot_bytes(0)
    a, b = got["slot"]["sections"]["BMST"], got["slot"]["sections"]["MDST"]
    differ = [i for i in range(b - a) if data[a + i] != D.slot_bytes(ORIG, 0)[BMST + i]]
    assert differ == [at for at in E.UNIT_REFS if D.slot_bytes(ORIG, 0)[BMST + at] == u["slot"] + 1], (u["person"], differ)
    assert len(data) == D.SLOT_SIZE
    with tempfile.TemporaryDirectory() as d:
        assert s.write(Path(d) / "out.dat")["ok"]
    removed += 1
    kept_total += len(moving)
assert removed >= 95 and refused == 1, (removed, refused)           # Micaiah is the only lord of yours in this slot
print(f"removal OK: {removed} characters taken out one at a time; armies keep their order, {kept_total} things reached a convoy")

# options and limits
s = fresh()
marcia = s.find_unit(0, "Marcia")
ed = E.plan_remove(s, 0, marcia, keep_items=False)
assert "convoy" not in ed.text and any("nobody called Marcia" in p for p in ed.problems)
s.apply(ed)
assert stored(s.slot(0)) == stored(BEFORE)
full = fresh()
for _ in range(100):
    if all(full.slot(0)["convoys"][1]):
        break
    full.apply(E.plan_convoy_add(full, 0, 1, "ELIXIR"))
try:
    E.plan_remove(full, 0, full.find_unit(0, "Marcia"), party=1)
    raise AssertionError("a full convoy takes nothing")
except E.RDError as e:
    assert "no room" in str(e)
micaiah = fresh().find_unit(0, "Micaiah")
assert fresh().slot_bytes(0)[BMST + 256] == micaiah + 1                          # the chapter data points at the heroine
# the forged weapon stays forged in the convoy
s = fresh()
holder = next(u for u in s.slot(0)["units"] if u["army"] in (0, 8, 9) and any(i and i["forged"] for i in u["items"]))
name = next(i["forged"][0] for i in holder["items"] if i and i["forged"])
s.apply(E.plan_remove(s, 0, holder["slot"], party=2))
assert any(i and i["forged"] and i["forged"][0] == name for i in s.slot(0)["convoys"][2])
print(f"options OK: items can be dropped, a full convoy refuses, {name} stays forged in the convoy")

# the command line
tmp = Path(tempfile.mkdtemp(prefix="jorge-test-rm-"))
(tmp / "in.dat").write_bytes(ORIG)
run = lambda *a: subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "rd_edit.py"), *map(str, a)], capture_output=True, text=True)
r = run(tmp / "in.dat", tmp / "out.dat", 0, "remove", "marcia")
assert r.returncode == 1 and "--force" in r.stderr, r
r = run(tmp / "in.dat", tmp / "out.dat", 0, "remove", "marcia", "greil", "--force")
assert r.returncode == 0 and "Greil Mercenaries convoy" in r.stdout, r
r = run(tmp / "in.dat", tmp / "out2.dat", 0, "remove", "micaiah", "--force")
assert r.returncode == 1 and "lord" in r.stderr, r
print("command line OK")
print("ALL RADIANT DAWN REMOVAL TESTS PASSED")
