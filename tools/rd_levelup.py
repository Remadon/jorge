#!/usr/bin/env python3
"""Radiant Dawn level-ups, rolled by the game's rules. Nothing here writes a file by itself; plan() gives rd_edit an edit.

    rd_levelup.py IN.dat SLOT UNIT [--levels N] [--bonus] [--no-promote] [--seed N]            show a roll
    rd_levelup.py IN.dat SLOT UNIT ... --apply OUT.dat [--force]                                write it into a new file

Battle level-up (0x8006d380): for each stat with room left, the growth rate (character's own, plus the character's stored
additions) is a percent chance of +1; every full 100 is a sure +1; the Blossom skill rolls the chance twice. Nothing gained at all:
the stat with room and the highest growth gets +1. Class growths play no part for your characters.
Bonus EXP level-up (0x8006d790): the same roll, then trimmed to exactly three stats (the lowest growths are dropped) or filled up to
three (the highest growths with room are added).
Room (0x80122f14): class cap minus the character's and the class's base; a transformed laguz uses the untransformed class's caps.
Promotion: where the class promotes, the level-up that would reach level 21 promotes instead (0x8006d19c sets it pending): class
change as rd_edit's promotion, level 1.
The random numbers are Python's, not the console's, so a roll shows what the game could give, not what it will give.
"""
import random
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rd_data  # noqa: E402
import rd_edit as E  # noqa: E402
import rd_save as D  # noqa: E402

STATS = D.STATS
BLOSSOM = "BLOSSOM"
BONUS_STATS = 3


def growths(tables, u):
    """The eight growth rates of a character as the level-up uses them."""
    return [(g + more) & 0xFF for g, more in zip(tables.persons[u["person"]]["growth"], u["more_growth"])]


def room(tables, u):
    """The largest stored gain each stat can reach in the character's class (0x80122f14)."""
    job = u["job"]
    cls = tables.classes[job]
    if cls["form"] and any(k == E.LYCANTHROPE for k, _, _ in u["skills"]):
        cap = tables.classes[cls["form"]]["cap"]
    else:
        cap = cls["cap"]
    base = tables.persons[u["person"]]["base"]
    return [cap[i] - base[i] - cls["base"][i] for i in range(8)]


def roll_stat(growth, twice, rng):
    """Points one stat gains (0x8006d2c8)."""
    if growth <= 0:
        return 0
    got, g = 0, growth
    for _ in range(2):
        if g >= 100:
            got, g = got + 1, g - 100
    hit = rng.randrange(100) < g
    if twice and not hit:
        hit = rng.randrange(100) < g
    return got + (1 if hit else 0)


def battle_level(rates, limit, gains, twice, rng):
    out = [0] * 8
    best, best_rate = None, -128
    for i in range(8):
        space = limit[i] - gains[i]
        if space <= 0:
            continue
        out[i] = min(roll_stat(rates[i], twice, rng), space)
        if rates[i] > best_rate:
            best, best_rate = i, rates[i]
    if best is not None and not any(out):
        out[best] = 1
    return out


def bonus_level(rates, limit, gains, twice, rng):
    out = battle_level(rates, limit, gains, twice, rng)
    while sum(bool(x) for x in out) > BONUS_STATS:
        out[min((i for i in range(8) if out[i]), key=lambda i: rates[i])] = 0           # the first of the lowest growths
    while sum(bool(x) for x in out) < BONUS_STATS:
        free = [i for i in range(8) if not out[i] and gains[i] < limit[i]]
        if not free:
            break
        out[max(free, key=lambda i: rates[i])] = 1                                       # the first of the highest growths
    return out


def promotes_next(tables, u):
    """True if the character's next level-up is the promotion."""
    cls = tables.classes[u["job"]]
    return bool(cls["promotes"] and cls["promote_at"] and u["level"] + 1 >= cls["promote_at"])


def level_limit(tables, job):
    return E.LAGUZ_LEVEL_MAX if tables.classes[job]["laguz"] else E.LEVEL_MAX


def simulate(tables, u, levels, bonus=False, promote=True, seed=None):
    """Roll `levels` level-ups for the character record `u`. Returns dict(steps, unit (the character afterwards), start, seed, stopped).
    A step is dict(job, level, rolled [8], stats [8] after it, promotion: class or None)."""
    seed = random.SystemRandom().randrange(1_000_000) if seed is None else seed
    rng = random.Random(seed)
    now = dict(u, gains=list(u["gains"]), skills=list(u["skills"]))
    steps, stopped = [], None
    for _ in range(levels):
        if promotes_next(tables, now):
            if not promote:
                stopped = "the next level-up would promote"
                break
            into = tables.classes[now["job"]]["promotes"]
            after = E.class_change(tables, now, into, promote=True)
            rolled = [b - a for a, b in zip(after["before"], after["stats"])]
            now.update(job=into, gains=after["gains"], skills=after["skills"], level=1, exp=0, wexp=after["wexp"], flags=after["flags"],
                       hp=after["hp"], gauge=after["gauge"])
            steps.append(dict(job=into, level=1, rolled=rolled, stats=after["stats"], promotion=into))
            continue
        if now["level"] >= level_limit(tables, now["job"]):
            stopped = f"level {now['level']} is as high as a {tables.classes[now['job']]['name']} goes"
            break
        twice = any(k == BLOSSOM for k, _, _ in now["skills"])
        before = rd_data.stats(tables, now["person"], now["job"], now["gains"])
        rolled = (bonus_level if bonus else battle_level)(growths(tables, now), room(tables, now), now["gains"], twice, rng)
        now["gains"] = [g + r for g, r in zip(now["gains"], rolled)]
        now["level"] += 1
        after = rd_data.stats(tables, now["person"], now["job"], now["gains"])
        full = now["hp"] >= before[0]
        now["hp"] = after[0] if full else min(after[0], now["hp"] + after[0] - before[0])
        now["exp"] = 0
        steps.append(dict(job=now["job"], level=now["level"], rolled=rolled, stats=after, promotion=None))
    return dict(steps=steps, unit=now, start=u, seed=seed, stopped=stopped)


def plan(sess, slot, number, result):
    """The edit that gives the character what simulate() rolled."""
    t, u, name = sess.tables, sess.unit(slot, number), sess.labels(slot)[number]
    if result["start"]["gains"] != u["gains"] or (result["start"]["job"], result["start"]["level"]) != (u["job"], u["level"]):
        raise E.RDError(f"{name} has changed since that roll; roll again")
    if not result["steps"]:
        raise E.RDError(result["stopped"] or "there is nothing to apply")
    now, table = result["unit"], sess.slot(slot)["names"]
    stats = rd_data.stats(t, u["person"], now["job"], now["gains"])
    promoted = [s["promotion"] for s in result["steps"] if s["promotion"]]
    words = f"{len(result['steps'])} level-up{'s' if len(result['steps']) > 1 else ''}"
    if promoted:
        words += ", promoted to " + ", then ".join(t.classes[j]["name"] for j in promoted)
    before = rd_data.stats(t, u["person"], u["job"], u["gains"])
    change = ", ".join(f"{n} {a}->{b}" for n, a, b in zip(STATS, before, stats) if a != b) or "no stat change"
    ed = E.Edit(slot, f"{name}: {words}, level {u['level']} -> {now['level']} ({change})")
    if any(not -128 <= g <= 127 for g in now["gains"]):
        raise E.RDError("the stats would not fit in the save")
    head = u["head_at"]
    ed.put(head + 1, [now["level"]])
    ed.put(head + 2, [0])
    if now["gauge"] != u["gauge"]:
        ed.put(head + 3, [now["gauge"]])
    if bytes(now["flags"]) != bytes(u["flags"]):
        ed.put(head + 7, bytes(now["flags"]))
    ed.put(u["hp_at"], [max(1, min(now["hp"], 255))])
    ed.put(u["gains_at"], struct.pack(">8b", *now["gains"]))
    if now["job"] != u["job"]:
        ed.put(u["at"] + 2, struct.pack(">H", table["classes"].index(now["job"]) + 1))
        used, most = E.capacity_used(t, now), E.capacity_max(t, now)
        if used > most:
            ed.problems.append(f"the skills would take {used} capacity of {most}")
    if now["skills"] != u["skills"]:
        E._put_skills(ed, u, [struct.pack(">HBB", table["skills"].index(k), source, bits) for k, source, bits in now["skills"]])
    if list(now["wexp"]) != list(u["wexp"]):
        ed.put(u["wexp_at"], struct.pack(">12H", *now["wexp"]))
    return ed


def lines(tables, result):
    """The roll as text lines."""
    out = []
    for s in result["steps"]:
        gained = ", ".join(f"{n} +{v}" if v > 0 else f"{n} {v}" for n, v in zip(STATS, s["rolled"]) if v) or "nothing"
        what = f"promotion to {tables.classes[s['promotion']]['name']}" if s["promotion"] else f"level {s['level']}"
        out.append(f"{what}: {gained}")
    if result["stopped"]:
        out.append(f"stopped: {result['stopped']}")
    return out


def main(argv):
    def take(flag, kind=int):
        if flag not in argv:
            return None
        at = argv.index(flag)
        value = kind(argv[at + 1])
        del argv[at:at + 2]
        return value

    argv = list(argv)
    try:
        levels, seed, out = take("--levels") or 1, take("--seed"), take("--apply", str)
        flags = {f for f in ("--bonus", "--no-promote", "--force") if f in argv}
        argv = [a for a in argv if a not in flags]
        if len(argv) != 3:
            print(__doc__)
            return 2
        src = Path(argv[0])
        sess = E.Session(src.read_bytes(), rd_data.Data())
        slot = int(argv[1])
        number = sess.find_unit(slot, argv[2])
        got = simulate(sess.tables, sess.unit(slot, number), levels, "--bonus" in flags, "--no-promote" not in flags, seed)
        print(f"{sess.labels(slot)[number]} (seed {got['seed']})")
        print("\n".join("  " + line for line in lines(sess.tables, got)))
        if out:
            if Path(out).resolve() == src.resolve() or (Path(out).exists() and Path(out).samefile(src)):
                raise E.RDError("refusing to overwrite the input file; give a different OUT path")
            ed = plan(sess, slot, number, got)
            if ed.problems and "--force" not in flags:
                raise E.RDError("not written:\n  " + "\n  ".join(ed.problems) + "\n(pass --force to write it anyway)")
            sess.apply(ed)
            report = sess.write(out)
            print(ed.text)
            print(f"wrote {out}; " + ("read back OK" if report["ok"] else "PROBLEM: " + "; ".join(report["wrong"])))
            return 0 if report["ok"] else 1
    except (E.RDError, ValueError, IndexError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
