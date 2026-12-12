"""Core regression tests (no window): support tables, mirroring, the 5-level cap, and the fix for placeholder entries.
Run: python3 -I tests/test_core.py   (needs disc/files or the ISO path below for the game tables)"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gci  # noqa: E402
import supports as S  # noqa: E402

SAVE = ROOT / "tests" / "fixtures" / "save-2026-12-01-old.gci"      # fixed copy of the save, so the expected numbers stay put
raw = SAVE.read_bytes()
tbl, names = gci.load_supports(), gci.load_names()

# 1. tables: 41 owners, back-to-back via header counts, placeholders keep their counter slots
assert len(tbl) == 41 and max(len(v) for v in tbl.values()) == 8
assert [e[0] for e in tbl["MIST"]] == ["TIAMAT", "BOLE", "LOFA", None, "JILL", "MORDY", None, None], tbl["MIST"]
assert [e[0] for e in tbl["JILL"]] == ["MIST", None, "HAAR", "LETHE", None], tbl["JILL"]
assert tbl["IKE"][0] == ("TIAMAT", 8, 12, 28)
print("tables OK: 41 owners, Mist/Jill/Ike entries as seen in the game")

# 2. every pair mirrored, no one-sided entries, no unit above 5 levels, in all 8 slots
pairs_checked = 0
for base, size in gci.SLOTS:
    sv = S.Save(raw, hex(base), names=names, table=tbl)
    for pid in sv.rec:
        assert sv.level_sum(pid) <= S.MAX_SUM, (hex(base), sv.pid_label(pid))
        for k, (partner, c, b, a) in enumerate(sv.entries(pid)):
            if partner is None:
                assert sv.counter(pid, k) == 0, "placeholder slots must stay 0"
                continue
            pb = sv.pid_of(partner)
            if pb in sv.rec:
                kb = sv.slot_of(pb, pid)
                assert kb is not None, f"{sv.pid_label(pid)} -> {partner} has no matching slot"
                assert sv.counter(pid, k) == sv.counter(pb, kb)
                pairs_checked += 1
print(f"mirroring OK: {pairs_checked} pair checks, none one-sided, no unit above {S.MAX_SUM} levels")

# 3. the bug the author hit: Jill - Mist must touch BOTH units (Jill slot 0, Mist slot 4)
sv = S.Session(raw).view("newest", names=names, table=tbl)
jill, mist = sv.resolve("Jill"), sv.resolve("Mist")
ch = S.plan_change(sv, jill, mist, "pending-A")
assert (ch.ka, ch.kb) == (0, 4) and len(ch.sides()) == 2 and ch.new == 7
assert any("not be offered" in p for p in ch.problems), "Mist is at 5 levels in the original save, so the game would not offer it"
print("Jill-Mist plan OK: both sides (k=0 and k=4), blocked by Mist's 5 levels in the original save")

# 4. rule helpers
assert S.deployments_needed(8, 12, 28) == (8, 11, 26) and S.deployments_needed(1, 3, 5) == (1, 2, 3)
assert S.chapter_points(14, 5, 9, 13) == 11 and S.chapter_points(13, 5, 9, 13) == 11 and S.chapter_points(0, 5, 9, 13) == 0
assert all(r["name"] for r in S.partner_rows(sv, mist)) and len(S.partner_rows(sv, mist)) == 5
print("helpers OK")

# 5. a full unit (5 of 5 levels) is called out on its partners' rows, and not on rows that are already rank A
svn = S.Session(raw).view("newest", names=names, table=tbl)
jill_rows = {r["name"]: r for r in S.partner_rows(svn, svn.resolve("Jill"))}
assert svn.level_sum(svn.resolve("Mist")) == 5 and "Mist has 5 of 5" in jill_rows["Mist"]["why"] and jill_rows["Mist"]["full"] == ["Mist"]
assert jill_rows["Lethe"]["why"] == "" and jill_rows["Lethe"]["full"] == []
ike_rows = {r["name"]: r for r in S.partner_rows(svn, svn.resolve("Ike"))}
assert ike_rows["Oscar"]["rank"] == "A" and ike_rows["Oscar"]["why"] == ""          # maxed pair: nothing to say
assert ike_rows["Titania"]["why"].startswith("cannot grow: Ike has 5 of 5")           # Ike is full, Titania's pair is only C
assert ike_rows["Lethe"]["waiting"] == "C" and ike_rows["Lethe"]["offered"] is False   # waiting + full keeps its own message
print("full-unit hints OK")

# 6. conversation versions from the game's startup script (Jill-Mist A, Mist-Titania C, ...)
import cmb  # noqa: E402
variants = cmb.support_variants(cmb.Cmb(data=gci.game_file("Scripts/startup.cmb")), set(names["person_id"]))
assert len(variants) == 5, sorted(variants)
jm = variants[(frozenset(("JILL", "MIST")), "A")]
assert jm["rule"] == ("chapter", 21) and len(jm["versions"]["a"]) == 2 and len(jm["versions"]["b"]) == 2
assert variants[(frozenset(("MIST", "TIAMAT")), "C")]["rule"] == ("chapter", 18)
assert variants[(frozenset(("MAKAROV", "STELLA")), "A")]["rule"] == ("alive", "MARCIA")
svv = S.Session(raw).view("newest", names=names, table=tbl)          # chapter byte 21
assert S.variant_for(svv, variants, svv.resolve("Jill"), svv.resolve("Mist"), "A")[0] == "a"
assert S.variant_for(svv, variants, svv.resolve("Mist"), svv.resolve("Titania"), "C")[0] == "b"
assert S.variant_for(svv, variants, svv.resolve("Ike"), svv.resolve("Oscar"), "A") is None
print("conversation versions OK: 5 pairs, rules and this save's versions as read from the script")
print("ALL CORE TESTS PASSED")
