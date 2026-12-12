"""Taking units out of a save: the armies must come back from the game's own rebuilding exactly as before, minus that unit.
Run: python3 -I tests/test_remove.py   (needs disc/files)"""
import struct
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import chapter as C  # noqa: E402
import economy as E  # noqa: E402
import forge as F  # noqa: E402
import gci  # noqa: E402
import maps as M  # noqa: E402
import supports as S  # noqa: E402
import units as U  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
game = types.SimpleNamespace(classes=U.load_classes(), stats=gci.load_stats(), skills=gci.load_skills(), items=gci.load_items(),
                             names=gci.load_names(), person_skills=U.load_person_skills())


def slot_bytes(raw, base):
    return bytes(raw[gci.GCI_HDR + base: gci.GCI_HDR + base + dict(gci.SLOTS)[base]])


def records(s):
    """{place in the unit list, from 1: record}"""
    return {i + 1: s[q:q + gci.UNIT_BYTES] for i, q in gci.parse_sections(s)[1]}


def armies(s):
    """The armies as the game rebuilds them on loading (0x80016628 / 0x800158a0): head and tail from the links, then every
    unlinked unit appended in list order. Checks on the way that the links agree with each other."""
    rec = records(s)
    out = {}
    for army in (0, 1, 2, 3, 5, 6, 7):
        members = [n for n, r in rec.items() if r[4] == army]
        linked = [n for n in members if rec[n][5] or rec[n][6]]
        chain = []
        if linked:
            heads = [n for n in linked if not rec[n][5]]
            tails = [n for n in linked if not rec[n][6]]
            assert len(heads) == 1 and len(tails) == 1, (army, heads, tails)
            n = heads[0]
            while n:
                assert n in rec and rec[n][4] == army and n not in chain, (army, n, chain)
                following = rec[n][6]
                assert not following or rec[following][5] == n, (army, n, following)
                chain.append(n)
                n = following
            assert sorted(chain) == sorted(linked), (army, chain, linked)
        out[army] = chain + [n for n in members if n not in linked]
    return out


def remove(raw, base, label, **kw):
    sess = S.Session(raw)
    sv = sess.view(hex(base))
    key = sv.resolve(label)
    number = sv.roster[key] + 1
    ed = U.plan_remove(sv, game, key, **kw)
    sess.commit(sv, ed)
    with tempfile.TemporaryDirectory() as d:
        res = sess.write(Path(d) / "out.gci")
        assert res["ok"], res
        out = Path(res["path"]).read_bytes()
    return out, ed, number


# 1. every unit of a battle and of a save between chapters, one at a time
raw = (FIX / "save-2026-12-04-duplicates.gci").read_bytes()
total = 0
for base in (0x1A000, 0x12000, 0xA000):
    before = slot_bytes(raw, base)
    old_records, old_armies = records(before), armies(before)
    sv = S.Session(raw).view(hex(base))
    for key in list(sv.rec):
        label = sv.pid_label(key)
        if sv.person(key) == sv.pid_of("IKE"):
            continue
        out, ed, number = remove(raw, base, label)
        after = slot_bytes(out, base)
        new_records, new_armies = records(after), armies(after)
        assert set(new_records) == set(old_records) - {number}, "nobody else moves in the unit list"
        for army, order in old_armies.items():
            assert new_armies[army] == [n for n in order if n != number], (hex(base), label, army)
        gone = old_records[number]
        for n, r in new_records.items():
            changed = [i for i in range(gci.UNIT_BYTES) if r[i] != old_records[n][i]]
            assert set(changed) <= {5, 6}, (label, n, changed)
            assert changed == [] or n in (gone[5], gone[6]), ("only the neighbours in the chain", label, n)
        was, now = gci.parse_sections(before)[0], gci.parse_sections(after)[0]
        for tag in ("SYSF", "BMST", "MDST", "SOKO", "FWEP", "T  T"):
            was_body, now_body = before[was[tag][1]: was[tag][1] + was[tag][2]], after[now[tag][1]: now[tag][1] + now[tag][2]]
            if tag == "FWEP":                                  # only the "in use" byte of a forged weapon that went with the unit
                freed = {(f & 0x3F) - 1 for i, _, f in U.read_inventory(sv, key) if i and f & 0x3F}
                assert {i for i in range(len(was_body)) if was_body[i] != now_body[i]} <= {24 * k for k in freed}, (label, freed)
            else:
                assert was_body == now_body, (label, tag)
        assert now["T  T"][1] == was["T  T"][1] - (gci.UNIT_BYTES - 2) and len(after) == len(before)
        assert not any(after[now["T  T"][1] + gci.TT_BODY:])
        total += 1
print(f"removal OK: {total} units taken out one at a time; armies rebuild in the same order, nothing else changes")

# 2. the case that asked for it: the second Jill, her things kept
sv = S.Session(raw).view("0x12000")
second = sv.resolve("Jill #1")                                # the newcomer from Chapter 12 sits ahead of the old one
assert U.unit_bytes(sv, second)[9] == 8 and U.copies_of(sv, second) == [sv.resolve("Jill #2")]
out, ed, _ = remove(raw, 0x12000, "Jill #1", keep_items=True)
assert not ed.problems, ed.problems
after = S.Session(out).view("0x12000")
assert after.pid_label(after.resolve("Jill")) == "Jill" and U.unit_bytes(after, after.resolve("Jill"))[9] == 19
gained = sorted(set(E.read_convoy(after)) - set(E.read_convoy(sv)))
assert [game.items[i - 1]["name"] for _, i, _, _ in gained] == ["Steel Lance", "Laguzguard", "Vulnerary"], gained
assert all(flags & 0xC0 == 0 for *_, flags in gained), "nothing in the convoy is marked equipped"
print("duplicate OK: the second Jill gone, the first one left as 'Jill', three items in the convoy")

# 3. support points: left alone by default, cleared on request
holders = U.support_holders(sv, second)
assert [sv.pid_label(k) for k, _, _ in holders] == ["Mist", "Lethe"], holders
assert [after.counter(after.resolve(sv.pid_label(k)), c) for k, c, _ in holders] == [p for _, _, p in holders]
out, ed, _ = remove(raw, 0x12000, "Jill #2", forget_supports=True)
after = S.Session(out).view("0x12000")
assert [after.counter(after.resolve(sv.pid_label(k)), c) for k, c, _ in holders] == [0, 0] and "cleared" in ed.text
print("supports OK: kept unless asked, cleared for Mist and Lethe when asked")

# 4. adding a unit and removing it again gives back the very same slot
sess = S.Session(raw)
sv = sess.view("0x1a000")
board = M.load(M.name_in_slot(slot_bytes(raw, 0x1A000), sv.sec))
free = next((x, y) for y in range(board.height) for x in range(board.width)
            if board.inside(x, y) and board.at(x, y)[0] == "Ship" and U.unit_at(sv, x, y) is None)
added = U.plan_new_unit(sv, game, sv.resolve("Soldier #1"), 1, *free, board)
sess.commit(sv, added)
sv = sess.view("0x1a000")
new = next(k for k, index in sv.roster.items() if index == added.slot_index)
sess.commit(sv, U.plan_remove(sv, game, new))
assert slot_bytes(sess.raw, 0x1A000) == slot_bytes(raw, 0x1A000)
print("round trip OK: add, then remove, leaves every byte of the slot as it was")

# 5. a rescue: whoever is left is freed, and a carried unit is set down where the carrier stood
sess = S.Session(raw)
sv = sess.view("0x1a000")
a, b = sv.resolve("Oscar"), sv.resolve("Boyd")
for me, other, flag in ((a, b, gci.CARRYING), (b, a, gci.CARRIED)):
    sess.raw[sv.rec[me] + 7] = sv.roster[other] + 1
    sess.raw[sv.rec[me] + gci.STATE_BYTE] |= flag
held = bytes(sess.raw)
where = tuple(U.unit_bytes(sess.view("0x1a000"), a)[13:15])
for gone, left in (("Oscar", "Boyd"), ("Boyd", "Oscar")):
    out, ed, _ = remove(held, 0x1A000, gone)
    after = S.Session(out).view("0x1a000")
    r = U.unit_bytes(after, after.resolve(left))
    assert r[7] == 0 and not r[gci.STATE_BYTE] & (gci.CARRYING | gci.CARRIED), (gone, r[7], r[18])
    if gone == "Oscar":
        assert tuple(r[13:15]) == where and "set down" in ed.text
    else:
        assert "no longer carrying" in ed.text
print("rescue OK: both halves handled")

# 6. forged weapons: kept ones stay forged; discarded ones give their entry back
raw2 = next(f.read_bytes() for f in sorted(FIX.glob("*.gci"))
            for sv in [S.Session(f.read_bytes()).view("0xa000")]
            if any(not str(h[0]).startswith("convoy") and h[0] != "Ike" for holders_ in F.references(sv).values() for h in holders_))
sv = S.Session(raw2).view("0xa000")
entry, (who, item) = next((k, h) for k, v in F.references(sv).items() for h in v if h[0] not in ("convoy", "Ike"))
out, _, _ = remove(raw2, 0xA000, who, keep_items=True)
after = S.Session(out).view("0xa000")
assert F.read_entry(after, entry)["used"] and ("convoy", item) in F.references(after)[entry]
out, _, _ = remove(raw2, 0xA000, who, keep_items=False)
after = S.Session(out).view("0xa000")
assert entry not in F.references(after) and not F.read_entry(after, entry)["used"] and F.read_entry(sv, entry)["used"]
print(f"forged weapons OK: {who}'s stays forged in the convoy, or frees entry {entry + 1} when it goes too")

# 7. what is refused or warned about
sess = S.Session(raw)
sv = sess.view("0x1a000")
try:
    U.plan_remove(sv, game, sv.resolve("Ike"))
    raise AssertionError("the only Ike must stay")
except U.UnitError as e:
    assert "hero" in str(e)
assert any("nobody called Mist" in p for p in U.plan_remove(sv, game, sv.resolve("Mist")).problems)
assert not U.plan_remove(sv, game, sv.resolve("Soldier #1")).problems
assert not U.plan_remove(sv, game, sv.resolve("Astrid #2")).problems, "a spare copy on another side"
full = S.Session(raw)
sv = full.view("0x1a000")
for i in range(gci.CONVOY_SLOTS):
    o = E.convoy_offset(sv, i)
    if not full.raw[o + 1]:
        full.raw[o:o + 4] = bytes([0, 1, 1, 0])
sv = full.view("0x1a000")
try:
    U.plan_remove(sv, game, sv.resolve("Mist"), keep_items=True)
    raise AssertionError("a full convoy takes nothing")
except U.UnitError as e:
    assert "convoy" in str(e)
print("limits OK: Ike stays, the last of a name is warned about, a full convoy refuses")

# 8. the way to a fresh copy: once the old one is gone, the joining chapter no longer finds a double
sess = S.Session(raw)
sv = sess.view("0x12000")
joins_at = C.join_chapter("STELLA")
assert joins_at == 14 and "STELLA" in C.preview(sv, joins_at)["copies"]
sess.commit(sv, U.plan_remove(sv, game, sv.resolve("Astrid"), keep_items=True))
sv = sess.view("0x12000")
p = C.preview(sv, joins_at)
assert "STELLA" not in p["copies"] and "STELLA" not in [x for x, _ in p["later"]]
print("fresh copy OK: without Astrid, Chapter 13 brings in a single new one")
print("ALL REMOVAL TESTS PASSED")
