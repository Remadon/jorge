"""The textured map: scenery stands where the files say, and nothing that matters is buried. Run: python3 -I tests/test_mapart.py
(needs disc/files and numpy; takes about half a minute)"""
import os
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import dispos  # noqa: E402
import gci  # noqa: E402
import mapart  # noqa: E402
import maps  # noqa: E402
import tpl  # noqa: E402

# 1. Placement against the tile rectangle every placed object carries: for one wider than a tile both ways at a quarter turn, the
#    model's own corner must land on the corner of that rectangle which the turn predicts. (Jorge 0.13.3 and before turned
#    objects about the middle of the rectangle, and the wrong way round: ships landed tiles away from their decks.)
CORNER = {0: (0, 0), 64: (1, 0), 128: (1, 1), 192: (0, 1)}
checked = 0
for folder in sorted(os.listdir(ROOT / "disc" / "files" / "zmap")):
    raw = gci.game_file(f"zmap/{folder}/map.cmp")
    if raw is None:
        continue
    b = dispos.pack_files(tpl.lz10(raw))["map.bin"]
    sym = maps.archive_symbols(b)
    for o in range(sym["mapbuildinst"], sym["panelindex"] - 11, 12):
        x, y, turn, _number, x0, y0, x1, y1, _height = struct.unpack_from(">2b2B4bf", b, o)
        if turn % 64 or x1 <= x0 or y1 <= y0:
            continue
        right, low = CORNER[turn]
        want = ((x1 + 1 if right else x0) * mapart.TILE, (y1 + 1 if low else y0) * mapart.TILE)
        got = mapart.Scene.world(turn * np.pi / 128, (x, y), 0.0, np.zeros((1, 3)))[0]
        assert np.allclose((got[0], got[2]), want, atol=1e-6), (folder, x, y, turn, (x0, y0, x1, y1), got)
        checked += 1
assert checked > 1000, checked
print(f"placement OK: {checked} wide objects anchor on the corner their rectangle predicts")

SIZE = 8


def tiles(folder):
    """(Map, {terrain name: [(x, y, mean colour of the drawn tile)]})"""
    m = maps.load(folder)
    x0, y0, x1, y1 = m.bounds()
    picture = mapart.render(folder, SIZE, bounds=(x0, y0, x1, y1))
    out = {}
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            cut = picture[(y - y0) * SIZE:(y - y0 + 1) * SIZE, (x - x0) * SIZE:(x - x0 + 1) * SIZE]
            out.setdefault(m.at(x, y)[0], []).append((x, y, cut.reshape(-1, 3).mean(0)))
    return m, out


def apart(a, b):
    return float(np.abs(a - b).sum())


# 2. Chapter 13, three ships: decks and gangplanks are drawn on the tiles the terrain calls ship, open water stays water
_m, got = tiles("bmap14")
sea = np.median([c for _, _, c in got["Sea"]], 0)
at = {(x, y): c for group in got.values() for x, y, c in group}
decks = [apart(c, sea) > 30 for _, _, c in got["Ship"]]
assert sum(decks) >= 0.97 * len(decks), f"{sum(decks)} of {len(decks)} ship tiles show a ship"
for plank in ((29, 25), (33, 25), (38, 25), (32, 33)):
    assert apart(at[plank], sea) > 60, ("gangplank", plank, at[plank])
for water in ((31, 25), (36, 25), (29, 33), (36, 33)):
    assert apart(at[water], sea) < 45, ("water between the ships (a faint sail may tint it)", water, at[water])
chest = [at[p] for p in ((29, 28), (39, 28), (29, 30), (39, 30))]
assert all(c[0] > c[1] + 8 for c in chest), ("chests on the middle ship", chest)
print("ship map OK: decks, gangplanks, water and chests on their tiles")

# 3. Chapter 1: the ground model lies above the houses in the files; they must show all the same
_m, got = tiles("bmap02")
grass = np.median([c for _, _, c in got["Plain"]], 0)
shacks = [c[1] < grass[1] - 20 for _, _, c in got["Shack"]]
assert sum(shacks) >= 0.8 * len(shacks), f"{sum(shacks)} of {len(shacks)} shack tiles show a building"
# 4. Chapter 18: the same for chests under the snow
_m, got = tiles("bmap19")
assert len(got["Chest"]) == 3 and all(c.mean() < 210 for _, _, c in got["Chest"]), got["Chest"]
print("buried scenery OK: Chapter 1's houses and Chapter 18's chests show")
print("ALL MAP PICTURE TESTS PASSED")
