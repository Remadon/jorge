#!/usr/bin/env python3
"""Level-up simulation using the game's own rules (decoded from the DOL; see NOTES.md "Level-up").

The roll for one level-up is 0x80034130, called from AddExp 0x800351fc (units gain a level at 100 exp; level 21 only sets the promotion-ready flag and
rolls nothing, so stat gains stop at level 20):
  for each stat (HP Str Mag Skl Spd Lck Def Res): g = the person's growth rate (person record +69..76);
    while g >= 100 (at most twice): g -= 100, +1 point for certain;  then roll the remainder: +1 when RN(100) < g;
    a unit with skill 75 (Blossom) rolls a second time when the first failed (either hit counts).
  then every gain is held to the class cap (code at 0x80034644...): if gain + current total >= cap, gain = cap - current.
RN(100) is the game's generator 0x8000ce68: three 16-bit state words s0 s1 s2, one step is
    new0 = (((s1 << 11) + (s0 >> 5)) & 0xFFFF) ^ s2'      with s2' = ((s2 << 1) & 0xFFFE) | (1 if s1 & 0x8000 else 0)
    state = (new0, s0, s1);   result = (new0 * 100) >> 16;   the roll hits when result < percentage.
Before the roll the growth modifiers of the EQUIPPED ACCESSORY (0x80037c20, item record +85..92: the Bands, Knight Ward) are added to g.
Promotion (0x8003d2c4): the class changes (class base stats and caps change, gains stay), level 1, exp 0. A unit can promote from level 10 on.
The promotion screen also lists Cn (Build) and Mv, which follow from the new class (gci.body_stats); level-ups never change them.
This is the random growth mode. The fixed growth mode (fractions accumulated as experience is earned, 0x800351fc) is not simulated.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gci  # noqa: E402
import units as U  # noqa: E402

STATS = gci.STAT_NAMES
LEVEL_CAP = 20
PROMOTE_FROM_LEVEL = 10
SKILL_HIGHER, SKILL_BLOSSOM, SKILL_EVENTCC, SKILL_ANIMALIZE = 2, 75, 77, 8


class GameRng:
    """The game's 3 x 16-bit generator. seed=None picks a random start; an int gives a repeatable one."""

    def __init__(self, seed=None, state=None):
        if state is None:
            r = random.Random(seed)
            state = [r.randrange(65536) for _ in range(3)]
        self.s = list(state)

    def step(self):
        s0, s1, s2 = self.s
        s2n = (s2 << 1) & 0xFFFE
        if s1 & 0x8000:
            s2n += 1
        new0 = (((s1 << 11) + (s0 >> 5)) & 0xFFFF) ^ s2n
        self.s = [new0, s0, s1]
        return (new0 * 100) >> 16

    def roll(self, percent):
        return self.step() < percent


def stat_counters(growth, blossom, rng):
    """Points won per stat in one level-up, before the class cap. `growth` = 8 rates."""
    out = []
    for g in growth:
        n = 0
        for _ in range(2):
            if g >= 100:
                g -= 100
                n += 1
        hit = rng.roll(g) or (blossom and rng.roll(g))
        out.append(n + (1 if hit else 0))
    return out


def average_points(growth, blossom):
    """Expected points from one level-up at this growth rate, before the class cap."""
    certain = max(0, min(growth // 100, 2))
    p = max(0, min(growth - 100 * certain, 100)) / 100.0
    return certain + (p * (2 - p) if blossom else p)


def clamp_to_cap(counters, totals, caps):
    """The game's cap rule: when gain + current reaches the cap the gain becomes cap - current (negative if the stat is above its cap)."""
    return [(cap - cur) if c + cur - cap >= 0 else c for c, cur, cap in zip(counters, totals, caps)]


def promotion_target(game, cls, skills):
    """The class a unit of class `cls` promotes to, or None (promoted classes, scripted promotions, laguz)."""
    if SKILL_HIGHER in cls["skills"] or SKILL_EVENTCC in skills or SKILL_ANIMALIZE in skills or not cls["promote_to"]:
        return None
    by = {c["internal"]: c for c in game.classes}
    tgt = by.get(cls["promote_to"])
    return tgt if tgt and SKILL_HIGHER in tgt["skills"] else None


def _display(person_base, cls, gains):
    return [min(max(person_base[i] + cls["base"][i] + gains[i], 0), cls["cap"][i]) for i in range(8)]


def simulate(game, ctx, rng=None, promote=True, promote_at=LEVEL_CAP, to_level=LEVEL_CAP, max_steps=200):
    """Roll level-ups for the unit described by units.unit_ctx(...). The worn accessory's growth modifiers apply to every roll.
    Rolls from the current level up to `to_level` (at most 20); when `promote` is set and the class has a promotion, promotes at level `promote_at`
    (10..20) and keeps rolling in the promoted class up to `to_level`. Returns dict(rows, totals, level, cls, gains, expected)
    where each row is dict(kind='level'|'promotion', level, cls, gained[8], totals[8], body, body_gained); a promotion row's `gained` is the change
    the promoted class's base stats and caps make (what the game's promotion screen lists), so it can be negative where a cap is lower.
    `body` is (move, weight, build) at that row and `body_gained` its change, non-zero only on the promotion row."""
    rng = rng or GameRng()
    cls, level = ctx["cls"], ctx["level"]
    pbase = ctx["person_base"]
    growth = [g + b for g, b in zip(ctx["growth"], ctx["growth_bonus"])]
    gains = list(ctx["gains"])
    blossom = SKILL_BLOSSOM in ctx["skills"]
    totals = _display(pbase, cls, gains)
    body = ctx["body"]
    rows, promoted = [], False
    expected = [0.0] * 8
    for _ in range(max_steps):
        tgt = promotion_target(game, cls, ctx["skills"]) if promote and not promoted else None
        if tgt and level >= max(PROMOTE_FROM_LEVEL, min(promote_at, LEVEL_CAP)):
            before = totals
            cls, level, promoted = tgt, 1, True
            totals = _display(pbase, cls, gains)
            # the promotion screen (0x80034864) lists the promoted class's stats minus the old ones, so the class base change shows as gains
            old_body, body = body, U.body_in_class(game, ctx["record"], cls["id"])
            rows.append(dict(kind="promotion", level=level, cls=cls, gained=[t - b for t, b in zip(totals, before)], totals=list(totals),
                             body=body, body_gained=tuple(n - o for n, o in zip(body, old_body))))
            continue
        if level >= min(to_level, LEVEL_CAP):
            break
        counters = clamp_to_cap(stat_counters(growth, blossom, rng), totals, cls["cap"])
        for i in range(8):
            gains[i] += counters[i]
            expected[i] += average_points(growth[i], blossom)
        level += 1
        totals = _display(pbase, cls, gains)
        rows.append(dict(kind="level", level=level, cls=cls, gained=counters, totals=list(totals), body=body, body_gained=(0, 0, 0)))
    return dict(rows=rows, totals=totals, level=level, cls=cls, gains=gains, promoted=promoted, expected=expected, blossom=blossom, body=body)
