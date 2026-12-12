"""The Base forge: what it offers, stats, price and the forged-weapon table in the save. Run: python3 -I tests/test_forge.py (needs disc/files)"""
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import economy as E  # noqa: E402
import forge as F  # noqa: E402
import gci  # noqa: E402
import supports as S  # noqa: E402
import units as U  # noqa: E402
from jorge_app import model  # noqa: E402

game = model.Game(ROOT / "disc" / "files")
old = (ROOT / "tests" / "fixtures" / "save-2026-12-01-old.gci").read_bytes()
item = {it["internal"]: it for it in game.items}

# 1. what the forge offers
assert len(game.forge_lists) == 96 and all(len(r) == 5 and all(len(x) == 9 for x in r) for r in game.forge_lists.values())
offer = F.offered(game.forge_lists)
names = {F.TYPES[t]: [game.items[i - 1]["name"] for _v, i in rows] for t, rows in offer.items()}
assert names == {"Sword": ["Iron Sword", "Slim Sword", "Steel Sword", "Silver Sword"],
                 "Lance": ["Iron Lance", "Slim Lance", "Steel Lance", "Silver Lance", "Javelin"],
                 "Axe": ["Iron Axe", "Steel Axe", "Silver Axe", "Hand Axe"], "Bow": ["Iron Bow", "Steel Bow", "Silver Bow"],
                 "Magic": ["Fire", "Thunder", "Wind", "Light"]}, names
assert all(i != item["SILVERSWORD"]["id"] for _v, i in F.offered(game.forge_lists, "n", 0)[0]), "no silver sword at the start"
assert any(i == item["SILVERSWORD"]["id"] for _v, i in F.offered(game.forge_lists, "n", 20)[0])
print("forge offer OK: 20 weapons across 5 types; silver arrives later")

# 2. item numbers, limits, stats, price
lance = item["IRONLANCE"]
assert (lance["might"], lance["hit"], lance["crit"], lance["weight"], lance["max_uses"], lance["price"]) == (7, 80, 0, 8, 45, 8)
assert (item["IRONSWORD"]["price"] * item["IRONSWORD"]["max_uses"], item["STEELSWORD"]["price"] * item["STEELSWORD"]["max_uses"]) == (460, 700)
assert F.stats(lance, (5, 5, 3, 5)) == (12, 105, 9, 3) and F.stats(lance, (0, 0, 0, 0)) == (7, 80, 0, 8)
assert F.stats(lance, (-5, -5, -3, -5)) == (2, 55, 0, 13) and F.stats(item["IRONSWORD"], (0, 0, 0, 5))[3] >= 1
assert F.price(lance, (0, 0, 0, 0)) == (360, 0, 360)
base, extra, total = F.price(lance, (5, 5, 3, 5))
exact = 2.5 * 45 * 8 * sum(abs((b + d) ** 2 - b * b) / (b * b) for b, d in ((7, 5), (80, 25), (10, 9), (15, 5)))
assert abs(extra - exact) <= 1 and total == base + extra == 5804, (base, extra, total, exact)
one = [F.strength_cost(lance, tuple(1 if k == j else 0 for k in range(4))) for j in range(4)]
assert all(x > 0 for x in one) and F.strength_cost(lance, (2, 0, 0, 0)) > 2 * one[0], "price grows faster than the level"
for bad in ((6, 0, 0, 0), (0, 0, 4, 0), (0, -6, 0, 0), (1, 2, 3)):
    try:
        F.check_levels(bad)
        raise AssertionError(bad)
    except F.ForgeError:
        pass
print(f"stats and price OK: maximum Iron Lance = Might 12, Hit 105, Crit 9, Weight 3 for {total:,} gold")

# 3. the forged weapon already in the author's save: Jill's Harbinger
sess = S.Session(old)
sv = sess.view("0x2000", names=game.names, table=game.supports)
refs = F.references(sv)
assert list(refs) == [2] and refs[2][0][0] == "Jill" and game.items[refs[2][0][1] - 1]["name"] == "Iron Lance"
e = F.read_entry(sv, 2)
assert e["used"] and e["name"] == "Harbinger" and e["levels"] == (5, 5, 3, 5) == F.LEVEL_MAX and e["color"] == (0x60, 0x60, 0x60)
jill = sv.pid_of("JILL")
fl = next(f for i, _u, f in U.read_inventory(sv, jill) if f & 0x3F)
assert F.entry_for_flags(sv, fl)["name"] == "Harbinger" and F.entry_for_flags(sv, 0x80) is None
print("saved forged weapon OK: Jill's Harbinger is at every maximum, linked by her item's flag byte")

# 4. forging into the convoy
sess = S.Session(old)
sv = sess.view("0x16000", names=game.names, table=game.supports)
gold, n = E.read_gold(sv), len(E.read_convoy(sv))
ed = F.plan_forge(sv, game, item["IRONSWORD"]["id"], (5, 5, 3, 5), "Zulfang", (10, 20, 30))
assert not ed.problems and ed.total == F.price(item["IRONSWORD"], (5, 5, 3, 5))[2]
sess.commit(sv, ed)
assert E.read_gold(sv) == gold - ed.total and len(E.read_convoy(sv)) == n + 1
slot, iid, uses, flags = next(x for x in E.read_convoy(sv) if x[0] == ed.slot)
assert iid == item["IRONSWORD"]["id"] and uses == item["IRONSWORD"]["max_uses"] and flags == ed.entry + 1
got = F.entry_for_flags(sv, flags)
assert got["name"] == "Zulfang" and got["levels"] == (5, 5, 3, 5) and got["color"] == (10, 20, 30)
second = F.plan_forge(sv, game, item["FIRE"]["id"], (1, 0, 0, 0), pay=False)
assert second.entry != ed.entry and not second.problems
sess.commit(sv, second)
assert E.read_gold(sv) == gold - ed.total, "not paying leaves the gold alone"
poor = F.plan_forge(sv, game, item["SILVERLANCE"]["id"], (5, 5, 3, 5))
assert E.read_gold(sv) >= poor.total or any("gold" in p for p in poor.problems)
sess.commit(sv, E.plan_gold(sv, 10))
poor = F.plan_forge(sv, game, item["SILVERLANCE"]["id"], (5, 5, 3, 5))
assert any("gold" in p for p in poor.problems)
assert any("never offers" in p for p in F.plan_forge(sv, game, item["ELIXIR"]["id"], (0, 0, 0, 0), pay=False).problems)
for bad in ("x" * 15, "Ünique"):
    try:
        F.plan_forge(sv, game, item["IRONSWORD"]["id"], (0, 0, 0, 0), bad)
        raise AssertionError(bad)
    except F.ForgeError:
        pass
with tempfile.TemporaryDirectory() as d:
    rep = sess.write(Path(d) / "out.gci")
    assert rep["ok"] and not rep["stray"] and not rep["bad_crc"], rep
    back = S.Session((Path(d) / "out.gci").read_bytes()).view("0x16000", names=game.names, table=game.supports)
    assert F.read_entry(back, ed.entry)["name"] == "Zulfang"
print(f"forging into the convoy OK: entry, convoy item, gold and checksum; {rep['bytes_changed']} bytes changed")
print("ALL FORGE TESTS PASSED")
