"""Radiant Dawn groundwork: the save container and what the game would import from a finished Path of Radiance save.
Run: python3 -I tests/test_rd.py   (needs disc/files and disc10/DATA)"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import gci  # noqa: E402
import rd_import as R  # noqa: E402
import rd_save as D  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
got = D.read((FIX / "rd-save-2025-08-09.dat").read_bytes())
assert got["system_ok"] and [s is not None for s in got["slots"]] == [True] + [False] * 11
slot = got["slots"][0]
assert slot["ok"] and not slot["imported"] and (slot["coins"], slot["characters"]) == (0, 0), slot
assert list(slot["sections"]) == ["ITBL", "BMST", "MDST", "UNIP", "SOKO", "FGPT", "T  T", "RELD", "KZND", "DEBU"], slot["sections"]
print("save container OK: 12 slots, one used, both checksums, sections in the order the game writes them")

names = R.name_table()
assert names[1] == ("IKE", "IKE") and names[61] == ("LETHE", "RETHE") and names[25] == ("BLACKKNIGHT", "DARKKNIGHT")
persons, classes, supports = R.tables()
stats = gci.load_stats()
assert all(persons[i] == list(stats["person_base"][i - 1]) for i in persons)          # Radiant Dawn's copy of FE9's tables
assert all(classes[k][1] == list(stats["class_base"][k - 1]) and classes[k][2] == list(stats["class_cap"][k - 1]) for k in classes)
card = (FIX / "save-2026-12-03-after-clear.gci").read_bytes()
base = R.finished_slot(card)
assert base is not None and card[gci.GCI_HDR + base + 0x64] == 32
assert R.finished_slot((FIX / "save-2026-12-02-suspend.gci").read_bytes()) is None
got = R.build(card, base)
assert got["coins"] == 11 and len(got["units"]) == 43 and len(got["block"]) == 8 + 36 * 43
assert struct.unpack_from(">II", got["block"]) == (11, 43)
by = {u["fe9"]: u for u in got["units"]}
assert by["IKE"]["level"] == 40 and by["IKE"]["bonus"] == [5, 2, 2, 2, 2, 2, 2, 2] and by["IKE"]["ranks"] == {"Sword": "S"}
assert by["IKE"]["supports"] == {"TIAMAT": "C", "SENERIO": "C", "OSCAR": "A"} and by["OSCAR"]["supports"] == {"IKE": "A"}
assert by["NASIR"]["level"] == 38 and not any(by["NASIR"]["bonus"]) and not by["LARGO"]["found"] and by["CALILL"]["found"]
print("import preview OK: 43 characters and 11 coins; tables equal the Path of Radiance disc's; supports mirrored")
# the slot's contents: read record by record, the unit and convoy sections must end exactly where the next section starts
import rd_data  # noqa: E402

tables = rd_data.Data()
assert (len(tables.persons), len(tables.classes), len(tables.items), len(tables.skills)) == (461, 171, 296, 142)
data = (FIX / "rd-save-2025-08-09.dat").read_bytes()
g = D.parse(data, 0, tables)
assert [len(g["names"][k]) for k in ("persons", "classes", "items", "skills")] == [461, 171, 296, 142]
assert tables.chapters[g["chapter"]]["title"] == "II:3-Geoffrey's Charge" and tables.chapters[g["chapter"]]["army"] == 1
assert (g["phase"], g["turn"]) == (0, 1) and g["gold"] == [2013, 20000, 0] and g["bonus"] == [4105.5, 5128.0, 0.0]
units = g["units"]
assert len(units) == 98 and sorted((a, sum(u["army"] == a for u in units)) for a in {u["army"] for u in units}) == [
    (0, 6), (1, 50), (3, 12), (7, 8), (8, 13), (9, 9)]
# nobody is hurt in this save, so every stored current HP must equal character base + class base + gain
for u in units:
    assert u["hp"] == rd_data.stats(tables, u["person"], u["job"], u["gains"])[0], (u["person"], u["job"])
    assert all(0 <= x < 40 for x in u["pos"]) or u["pos"][1] < 64, u["pos"]
    assert (u["pos"] == (0, 0)) == (u["army"] in (7, 8, 9)), (u["person"], u["pos"])
    assert all(i is None or i["item"] in tables.items for i in u["items"])
by = {u["person"]: u for u in units}
m = by["MICAIAH"]
assert (m["job"], m["level"], m["exp"], m["army"]) == ("LIGHTSAGE", 1, 0, 8)
assert [D.rank_letter(m["wexp"][D.WEAPONS.index(w)]) for w in ("Light", "Staff", "Sword")] == ["C", "C", "-"]
assert [(i["item"], i["uses"]) for i in m["items"] if i] == [("LIGHT", 33), ("THANY", 45), ("THANY", 26), ("VULNERARY", 5)]
assert m["items"][0]["flags"] & D.ITEM_EQUIPPED and tables.items["THANY"] == "Thani"
assert by["OLUGH"]["gauge"] == 30 and D.rank_letter(by["SOTHE"]["wexp"][D.WEAPONS.index("Knife")]) == "S"
convoys = [[i["item"] for i in c if i] for c in g["convoys"]]
assert [len(c) for c in convoys] == [15, 1, 0] and convoys[1] == ["SILVERAXE"] and not any(g["extra"])
assert g["counters"] == [0, 0, 0, 0, 0, 50]
print("slot contents OK: 98 characters read to the exact byte, HP agrees for all of them; gold, bonus EXP and convoys")
print("ALL RADIANT DAWN TESTS PASSED")
