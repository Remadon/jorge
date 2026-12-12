"""Chapter movement: the join list read from the scripts, the saved army order, and the experimental chapter move.
Run: python3 -I tests/test_chapter.py   (needs disc/files)"""
import os
import hashlib
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import chapter as C  # noqa: E402
import gci  # noqa: E402
import joins  # noqa: E402
import supports as S  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
t = C.titles()
assert len(t) == 31 and t[1].startswith("Prologue") and t[2].startswith("Ch.1:") and t[13].startswith("Ch.12:") and t[31].startswith("Endgame")
assert [C.entry_of(x) for x in ("prologue", "1", "ch.12", "27", "27-2", "28", "endgame")] == [1, 2, 13, 28, 29, 30, 31]

# 1. who the scripts say has joined before each chapter matches the rosters of real saves
checked = 0
MOVED = {"save-2026-12-04-offmap.gci", "save-2026-12-04-duplicates.gci"}      # played on from a moved save: army ahead of story
for f in sorted(FIX.glob("*.gci")):
    if f.name in MOVED:
        continue
    raw = f.read_bytes()
    for base, size in gci.SLOTS:
        info = gci.slot_info(raw[gci.GCI_HDR:], base, size)
        if not info["hdr_ok"] or info["b64"] > 31:                    # finished-game and trial-map slots have no story chapter
            continue
        try:
            sv = S.Session(raw).view(hex(base))
        except (AssertionError, S.SupportError):
            continue
        have = {u[0] for u in C.army(sv)}
        expected = set(joins.expected_army(info["b64"]))
        # Ena is placed by the Ch.28 map but is not in the army of an Endgame save (the Endgame start offers her again as a choice)
        assert expected - have <= ({"ENA"} if info["b64"] == 31 else set()), (f.name, hex(base), expected - have)
        # guests, and arrivals during the chapter a mid-chapter save belongs to
        arrivals = set(joins.expected_army(info["b64"] + 1)) if info["type"] in (1, gci.TYPE_SUSPEND) else set()    # joined mid-map
        assert have - expected <= {"LEARNE", "CALILL", "LAY", "LARGO", "ERINCIA_QUEEN"} | arrivals, (f.name, hex(base), have - expected)
        checked += 1
assert checked >= 5
print(f"join list OK: matches the rosters of {checked} saved slots")

# 2. the saved army is one linked list per force, and every non-enemy unit is on it exactly once
raw = (FIX / "save-2026-12-01-old.gci").read_bytes()
sv = S.Session(raw).view("0x16000")
roster = C.army(sv)
assert len(roster) == len({u[0] for u in roster}) and roster[0][0] == "IKE"
sec_units = gci.parse_sections(raw[gci.GCI_HDR + 0x16000: gci.GCI_HDR + 0x1A000])[1]
assert len(roster) == sum(1 for _, q in sec_units if raw[gci.GCI_HDR + 0x16000 + q + 4] != 1)
print(f"army order OK: {len(roster)} units")

# 3. starting spots and how they are filled; recruit chapters would double a character you already have
assert C.start_spots(2) == ["OSCAR", "BOLE", "TIAMAT", "IKE"]
fill = C.fill_spots(C.start_spots(2), roster)
reserve = [u[0] for u in roster if u[0] != "IKE" and not u[3] & C.NO_AUTO_DEPLOY]
assert [g for _, g in fill] == reserve[:3] + ["IKE"]
p = C.preview(sv, 13)
assert "JILL" in p["copies"] and not p["missing"]
early = S.Session(raw).view("0x1a000")
q = C.preview(early, 21)
assert "TOPUCK" in dict(q["missing"]) and not q["later"]
print("preview OK: spot filling, second copy of Jill in her recruit chapter, characters missed by skipping ahead")

# 3b. every chapter can be forecast from every saved slot. Up to Jorge 0.14.1 it failed from Ch.25 on for a save without Geoffrey,
#     whose join the scan cannot see: the list of expected units knew about it, the list of joining chapters did not
joiners = C.join_chapters()
assert set(joins.expected_army(32)) <= set(joiners), set(joins.expected_army(32)) - set(joiners)
assert joiners["GEOFFRAY"] == 25 and C.join_chapter("GEOFFRAY") == 25
tried = without = 0
for f in sorted(FIX.glob("*.gci")):
    data = f.read_bytes()
    for base, size in gci.SLOTS:
        try:
            sv = S.Session(data).view(hex(base))
        except (AssertionError, S.SupportError):
            continue
        have = {u[0] for u in C.army(sv)}
        for n in C.ENTRIES:
            r = C.preview(sv, n)
            assert ("GEOFFRAY" in dict(r["missing"])) == (n > 25 and "GEOFFRAY" not in have), (f.name, hex(base), n)
            assert ("GEOFFRAY" in dict(r["later"])) == (n <= 25 and "GEOFFRAY" in have), (f.name, hex(base), n)
            tried += 1
            without += n > 25 and "GEOFFRAY" not in have
        if "GEOFFRAY" in have:
            assert "GEOFFRAY" in C.preview(sv, 25)["copies"], "replaying his chapter places a second Geoffrey"
assert tried > 1000 and without > 100, (tried, without)
print(f"every chapter OK: {tried} forecasts, {without} of them for a late chapter without Geoffrey")

# 4. the experimental move makes the slot a "chapter just cleared" save: chapter and resume type in both places, nothing about the army
def moved(fixture, slot, chapter):
    """(original file, written file, offsets in the slot that differ besides the checksum, BMST body offset)."""
    old = (FIX / fixture).read_bytes()
    sess = S.Session(old)
    sess.commit(sess.view(slot), C.plan(sess.view(slot), chapter))
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "moved.gci"
        rep = sess.write(out)
        assert rep["ok"], rep
        new = out.read_bytes()
        assert C.main(["set", str(out), str(out), slot, "3"]) == 1, "never overwrites"
    at = int(slot, 16)
    diff = {i - gci.GCI_HDR - at for i, (a, b) in enumerate(zip(old, new)) if a != b}
    body = gci.parse_sections(new[gci.GCI_HDR + at: gci.GCI_HDR + at + 0x4000])[0]["BMST"][1]
    return old, new, diff - set(range(0x50, 0x54)), body


def state(raw, slot):
    s = raw[gci.GCI_HDR + int(slot, 16):]
    body = gci.parse_sections(s[:0x4000])[0]["BMST"][1]
    return dict(chapter=(s[0x64], s[body + 16]), resume=(s[0x65], s[body + 84]), map_ready=s[body + 85])


# a Base save (chapter 21) moved to Ch.1: this is what went black in game while the resume type stayed 1
assert state(raw, "0x16000") == dict(chapter=(21, 21), resume=(1, 1), map_ready=0)
old, new, diff, body = moved("save-2026-12-01-old.gci", "0x16000", 2)
assert diff == {0x64, 0x65, body + 16, body + 84}, diff
assert state(new, "0x16000") == dict(chapter=(2, 2), resume=(4, 4), map_ready=0)
assert C.army(S.Session(new).view("0x16000")) == C.army(S.Session(old).view("0x16000"))
# a Base save with the map already set up: that mark has to go, or the chapter's own set-up scenes are skipped
assert state(raw, "0xa000") == dict(chapter=(20, 20), resume=(1, 1), map_ready=1)
_, new, diff, body = moved("save-2026-12-01-old.gci", "0xa000", 5)
assert diff == {0x64, 0x65, body + 16, body + 84, body + 85} and state(new, "0xa000") == dict(chapter=(5, 5), resume=(4, 4), map_ready=0)
# a save made as a chapter ended is that kind already: only the chapter changes
_, new, diff, body = moved("save-2026-12-01-new.gci", "0xe000", 5)
assert diff == {0x64, body + 16} and state(new, "0xe000") == dict(chapter=(5, 5), resume=(4, 4), map_ready=0)
# every real save made as a chapter ended looks like what the move writes
alike = 0
for f in sorted(FIX.glob("*.gci")):
    r = f.read_bytes()
    for base, size in gci.SLOTS:
        info = gci.slot_info(r[gci.GCI_HDR:], base, size)
        if info["hdr_ok"] and info["type"] == 2 and info["b65"] == C.RESUME_CLEARED:
            st = state(r, hex(base))
            assert st["resume"] == (4, 4) and st["map_ready"] == 0, (f.name, hex(base), st)
            alike += 1
assert alike >= 3
# refused: a battle suspend, a save from the preparations screen, and a move that would change nothing
for fixture, slot, chapter in (("save-2026-12-01-old.gci", "0x1a000", 2), ("save-2026-12-01-new.gci", "0x6000", 2),
                               ("save-2026-12-01-new.gci", "0xe000", 21)):
    try:
        C.plan(S.Session((FIX / fixture).read_bytes()).view(slot), chapter)
    except C.ChapterError:
        pass
    else:
        raise AssertionError(f"{fixture} {slot} -> {chapter} should be refused")
assert hashlib.sha256((FIX / "save-2026-12-01-old.gci").read_bytes()).hexdigest() == hashlib.sha256(raw).hexdigest()
# which chapters have a Base, and the broken save the old method produced
assert [n for n in C.ENTRIES if not C.has_base(n)] == [1, 2, 3, 4, 5, 6, 7, 8, 29]
broken = bytearray(raw)
sv = S.Session(bytes(broken)).view("0x16000")
assert not C.stranded(sv)
sess = S.Session(raw)
sv = sess.view("0x16000")
half = C.E.Edit("the old method: chapter only")
half.writes += [(gci.GCI_HDR + 0x16000 + sv.sec["BMST"][1] + 16, bytes([5])), (gci.GCI_HDR + 0x16000 + 0x64, bytes([5]))]
sess.commit(sv, half)
sv = sess.view("0x16000")
assert C.stranded(sv)
sess.commit(sv, C.plan(sv, 5))                              # moving it to its own chapter repairs it
assert not C.stranded(sess.view("0x16000"))
print("chapter move OK: becomes a chapter-just-cleared save, army untouched, broken Base saves recognised and repaired, others refused")

# 5. the window reads everything from the disc image: the forecast must not lean on the extracted copy beside the project
ISO = Path(os.environ.get("JORGE_DISCS", ".") + "/Fire Emblem - Path of Radiance (USA).iso")
sys.path.insert(0, str(ROOT))
from jorge_app import discfs, model  # noqa: E402
card = (FIX / "save-2026-12-02-suspend.gci").read_bytes()


def forecast():
    return {n: C.preview(S.Session(card).view("0x12000"), n) for n in (2, 10, 24)}


from_files = forecast()
gci.set_game_data(discfs.open_game_data(str(ISO)))
home, gci.ROOT = gci.ROOT, Path("/nonexistent")
try:
    assert forecast() == from_files
    titles = C.titles()
finally:
    gci.ROOT = home
    gci.set_game_data(None)
assert "LETHE" in from_files[10]["copies"]
shown = [model.chapter_text(n, titles) for n in (1, 2, 27, 29, 30, 31, 32, 93)]
assert shown == ["Prologue", "Ch.1", "Ch.26", "Ch.27-2", "Ch.28", "Endgame", "game finished", "trial map 3"], shown
assert sorted(shown[::-1], key=model.chapter_key) == shown
assert gci.unit_capacity(0x4000) == 90 and gci.unit_capacity(0x6000) == 149
print("disc image OK: same forecast without the extracted files; chapters named as the game names them; slot capacities 90 / 149")
print("ALL CHAPTER TESTS PASSED")
