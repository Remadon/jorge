#!/usr/bin/env python3
"""How each chapter of the story changes the army, read from the chapter scripts and map unit lists on the disc.

A character comes into the army by (a) a chapter placing them on the player's side from a map list that is allowed to create them,
(b) a Join() of a list, or (c) a script moving them to the player's force (talk or story recruit). Debug set-up scenes and cutscenes that
swap in a temporary army (UnitsPush_Uninitialize .. UnitsPop) are skipped.

    joins.py            print the chapter-by-chapter list
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispos  # noqa: E402
import gci  # noqa: E402
from cmb import Cmb  # noqa: E402

_source = object()          # the game-file provider the caches below were filled from
PLACE = ("Dispos", "InstantDispos", "DisposAsynchronous", "InstantDisposFirst", "DisposFirst", "InstantDisposRank", "DisposContinue",
         "InstantDisposContinue", "InstantDisposSetMode", "DisposSetMode", "InstantDisposFirstSetMode", "DisposContinueSetMode",
         "Dispos_ForEvent", "Dispos_ForEventSenerio", "Dispos_ForEventTiamat")
_cache = {}
_maps = []


def _map_names():
    """Folders under zmap, longest first (so that "bmap09_2" wins over "bmap09"). Drops every cache when the game files change."""
    global _source
    if _source is not gci._game_data:
        _source = gci._game_data
        _cache.clear()
        _scans.clear()
        _maps.clear()
    if not _maps:
        _maps.extend(sorted(gci.game_folders("zmap"), key=len, reverse=True))
    return _maps


def lookup(group):
    """Every list called `group` or `group` + difficulty suffix, as (name, entries)."""
    m = next((m for m in _map_names() if group.startswith(m)), "always" if group.startswith("always") else None)
    if m is None:
        return []
    if m not in _cache:
        _cache[m] = dispos.load(m)
    names = {group} | {group + s for s in ("_c", "_n", "_h", "_m")}
    return [(g, entries) for gs in _cache[m].values() for g, (_k, entries) in gs.items() if g in names]


def chapter_events(n):
    """[(kind, person id, detail)] for the script of chapter-table entry n. kind: placed / join / recruit / force.
    The joins in UNNAMED_JOINS are included, so that everything built on this list agrees about who joins where."""
    return _scan(n)[0] + [("recruit", pid, 0) for pid in UNNAMED_JOINS.get(n, [])]


def other_side_placements(n):
    """[(person id, force, list name)] for everyone the chapter's script places on a side other than the player's."""
    return _scan(n)[1]


_scans = {}


def _scan(n):
    _map_names()
    if n in _scans:
        return _scans[n]
    raw = gci.game_file(f"Scripts/C{n:02d}.cmb")
    out, others = [], []
    for sc in Cmb(data=raw).scenes:
        ops = list(Cmb(data=raw).disasm(sc))
        if any("always_dbg" in t for _, _, t, _ in ops):          # a developer set-up scene that builds an army for chapter select
            continue
        args, pushed, skip_to, guarded = [], 0, 0, False
        for _pc, m, t, v in ops:
            if _pc < skip_to:
                continue
            if m == "string" and t.startswith('"DBG_'):               # `if (get("DBG_...")) { debug-only block }`
                guarded = True
            elif guarded and m in ("bn", "bkn"):
                skip_to, guarded, args = int(t.split()[-1], 16), False, []
                continue
            if m == "string":
                args.append(t.strip('"'))
            elif m == "number":
                args.append(v)
            elif m in ("call.ext", "call.loc"):
                name = t.split("(")[0]
                if name == "UnitsPush_Uninitialize":
                    pushed += 1
                elif name.startswith("UnitsPop"):
                    pushed = max(0, pushed - 1)
                elif pushed:
                    pass
                elif name in PLACE or name == "Join":
                    for group in [a for a in args[-3:] if isinstance(a, str)]:
                        for g, entries in lookup(group):
                            for e in entries:
                                pid = (e["pid"] or "?")[4:]
                                if name == "Join":
                                    out.append(("join", pid, g))
                                elif e["force"] == 0:
                                    if "_mikata_" not in g or e["flags"] & 0x8:
                                        out.append(("placed", pid, g))
                                else:
                                    others.append((pid, e["force"], g))
                elif name.startswith("UnitTransferToForceByPID") and len(args) >= 2 and isinstance(args[-2], str):
                    force = args[-1]
                    out.append(("recruit" if force == 0 else "force", args[-2][4:], force))
                args = []
    _scans[n] = (out, others)
    return _scans[n]


if __name__ == "__main__":
    names = gci.load_names()
    show = dict(zip(names["person_id"], names["person"]))
    for n in range(1, 32):
        seen = {}
        for kind, pid, detail in chapter_events(n):
            seen.setdefault((kind, pid, detail if kind == "force" else ""), detail)
        print(n, "; ".join(f"{k} {show.get(p, p)}[{p}]" + (f"->{d}" if k == "force" else "") for (k, p, _), d in seen.items()))


# Joins the scan cannot see: the script moves "the unit it just looked up", without naming it in the same call.
UNNAMED_JOINS = {25: ["GEOFFRAY"]}      # C25 UnitTransferToForce(0) at 0x372a; found because every later save holds Geoffrey


def expected_army(upto):
    """Person ids that have come into the army by the time chapter-table entry `upto` begins (entries 1 .. upto-1)."""
    have = []
    for n in range(1, upto):
        for kind, pid, _ in chapter_events(n):
            if kind in ("placed", "join", "recruit") and pid not in have and not pid.endswith(("_EV", "_MAP1")):
                have.append(pid)
    return have
