#!/usr/bin/env python3
"""Write the human reference documents in ./docs from the user's own disc.

Numbers, names, tags, owners and learning restrictions are read from FE8Data.bin at run time. The descriptions of what the program does with
them are written here by hand, from reading main.dol (USA, GFEE01); every claim carries the address it came from. Nothing here is part of
Jorge; it is reference material for people.

    python3 tools/gendocs.py            # rewrites docs/*.md
"""
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gci  # noqa: E402

OUT = gci.ROOT / "docs"
PERSON0, CLASS0, ITEM0, SKILL0 = 0x2C, 0x6FC4, 0x9CB4, 0xE398


# --- game data -----------------------------------------------------------------------------------------------------------------
class Data:
    def __init__(self):
        b = self.b = gci.game_file("FE8Data.bin")
        size, rel, nrel, _ = struct.unpack_from(">4I", b, 0)
        self.reloc = set(struct.unpack_from(">%dI" % nrel, b, 0x20 + rel))
        self.msgs = gci.load_messages()
        self.names = gci.load_names()
        self.skill_names = [n for n, _ in gci.load_skills()]
        self.items = [self.item(k) for k in range(189)]
        self.item_by_iid = {i["iid"]: i for i in self.items}
        self.classes = [self.klass(k) for k in range(115)]
        self.persons = [self.person(k) for k in range(340)]
        self.skills = [self.skill(k) for k in range(98)]

    def s(self, o):
        """The string a pointer word at file offset o points to, or None when that word is not a pointer."""
        if (o - 0x20) not in self.reloc:
            return None
        v = gci.u32(self.b, o) + 0x20
        e = self.b.find(b"\0", v)
        return self.b[v:e].decode("cp932", "replace")

    def item(self, k):
        b, o = self.b, ITEM0 + 96 * k
        sb = lambda j, n: list(struct.unpack_from(">%db" % n, b, o + j))
        iid, mid = self.s(o)[4:], self.s(o + 4)
        return dict(id=k + 1, iid=iid, name=self.msgs.get(mid), kind=self.s(o + 12), attack=self.s(o + 16), rank=self.s(o + 20),
                    tags=[t for t in (self.s(o + j) for j in range(24, 48, 4)) if t],
                    eff=[t for t in (self.s(o + j) for j in (48, 52)) if t],
                    price=struct.unpack_from(">H", b, o + 64)[0], uses=b[o + 66], mt=b[o + 67], hit=b[o + 68], wt=b[o + 69],
                    crit=b[o + 70], rmin=b[o + 71], rmax=b[o + 72], wexp=b[o + 74], bonus=sb(75, 8), mv=sb(83, 1)[0],
                    build=sb(84, 1)[0], growth=sb(85, 8))

    def klass(self, k):
        o = CLASS0 + 100 * k
        ptrs = [(j, self.s(o + j)) for j in range(0, 60, 4)]
        return dict(jid=self.s(o)[4:], name=self.names["job"][k], skills=[v for _, v in ptrs if v and v.startswith("SID_")],
                    tags=[v for j, v in ptrs if v and j >= 24 and v.islower()])

    def person(self, k):
        o = PERSON0 + 84 * k
        ptrs = [self.s(o + j) for j in range(0, 61, 4)]
        return dict(pid=(self.s(o + 4) or "PID_?")[4:], name=self.names["person"][k], skills=[v for v in ptrs if v and v.startswith("SID_")])

    def skill(self, k):
        b, o = self.b, SKILL0 + 40 * k

        def listed(count, ptr):
            if not count:
                return []
            base = gci.u32(b, o + ptr) + 0x20
            return [self.s(base + 4 * i) for i in range(count)]

        return dict(k=k, sid=self.s(o)[4:], name=self.skill_names[k], icon=b[o + 25], cost=b[o + 26],
                    need=listed(b[o + 27], 32), any=listed(b[o + 28], 36))

    # -- name helpers --
    def item_name(self, iid):
        i = self.item_by_iid.get(iid)
        return (i["name"] or f"`IID_{iid}` (no item name)") if i else f"`IID_{iid}`"

    def class_label(self, jid):
        c = next((c for c in self.classes if c["jid"] == jid), None)
        return f"{c['name']} `{jid}`" if c else f"`{jid}`"

    def class_summary(self, jids):
        by = {}
        for j in jids:
            c = next(c for c in self.classes if c["jid"] == j)
            by.setdefault(c["name"], []).append(j)
        return ", ".join(f"{n} ({len(v)} records)" if len(v) > 1 else n for n, v in by.items())

    def person_summary(self, pids):
        out = []
        for p in pids:
            x = next((x for x in self.persons if x["pid"] == p), None)
            n = x["name"] if x else p
            if x and x["name"] == p and re.fullmatch(r"[A-Z0-9_/]+", p):
                n = f"`PID_{p}`"          # a record with no display name (event or map copy)
            if n not in out:
                out.append(n)
        return ", ".join(out)

    def owners(self, sid):
        c = [c["jid"] for c in self.classes if "SID_" + sid in c["skills"]]
        p = [p["pid"] for p in self.persons if "SID_" + sid in p["skills"]]
        return c, p


# --- skill behaviour (hand written from the disassembly) ------------------------------------------------------------------------
# index: (group, what the program does, code addresses, status)   status: traced / partly / unused
T, P, U = "traced", "partly", "unused"
SKILL_TEXT = {
    0: ("marker", "Marks the protagonist (Ike's records). Lets the unit equip `heroonly` weapons; gives it the Seize command and the "
        "Demand / Order commands; is how the program finds the lead unit; a different music track plays when it falls.",
        "80094114 80078CC0 80076F80 800770CC 8007E824 8002E490 800173D8 800BAA7C", T),
    1: ("marker", "Set exactly on units whose class is a `/F` record. The program reads it to pick female wording in messages such as a "
        "weapon breaking or an item being taken. Female stats and caps come from the `/F` class record, not from this bit.",
        "80026CDC 80091460 800915A4", T),
    2: ("marker", "Promoted unit. Weapon experience may reach 251 (S) instead of 121 (B). Its level counts as level + 20 for experience "
        "and Corrosion. It cannot use a Master Seal and gets no promotion through the level cap. Required for triangle attacks.",
        "800945A0 800927EC 800385E4 8003863C 8003D1CC 8003D554 801A4014", T),
    3: ("rule", "Move again after acting, using the movement left over (what Fire Emblem players usually call Canto). Units without it "
        "are given Shove when created.", "800281F4 8001A964", T),
    4: ("rule", "Uses the flying movement costs and the flier columns of the terrain bonus table, and is not thrown back by traps. "
        "Bows' bonus against fliers comes from the class tag `fly`, not from this skill.", "80022948 801A9528 800F79DC 800272F0", T),
    5: ("ai", "Computer-controlled holders go after villages to destroy them.", "800F9C64", P),
    6: ("marker", "Boss. Immune to Lethality, Deadeye's sleep, Stun, poison weapons, status staves and Roar. Killing one gives extra "
        "experience (30 / 25 / 40 / 40 for difficulty values 0-3). Also satisfies a `boss` effectiveness tag, which no item has.",
        "8003C7D0 8002D2EC 80038594 80092DF8", T),
    7: ("marker", "Final boss. Same immunities as `boss`; attacking this unit gives no experience; required to equip `finalonly` weapons.",
        "8003C7D0 80036284 800943C4 80092E20", T),
    8: ("marker", "Laguz, in either form. No Master Seal and no level-cap promotion; required for `beastonly` accessories; its damage is "
        "halved by a Laguzguard; drives the transformation code.", "8003D1E8 8003D570 800941B0 801A5C98 8003BBF8", T),
    9: ("marker", "Currently transformed. Required to use natural weapons (claws, beaks, breath). The transformation code sets and clears it.",
        "80094464 80093404 8003BC38", T),
    10: ("marker", "Checked by the transformation code as a 'stays in beast form' marker. No class or person on the disc has it.",
         "8003BC0C 8003BF94 8003C070", P),
    11: ("passive", "Experience gained is doubled (applied before the 100 cap).", "8003D0C8", T),
    12: ("passive", "At the start of its side's phase, restores HP equal to 10% of maximum.", "800ADFE4", T),
    13: ("unused", "No code reads it and nothing on the disc has it.", "", U),
    14: ("passive", "+2 movement.", "80039E88 8003A3E0", T),
    15: ("unused", "No code reads it. It is listed as an Occult skill for Sages and Bishops (cost 20), with no English name.", "", U),
    16: ("passive", "While HP is at half of maximum or less: Strength, Skill and Speed are each raised by half. A message plays when a "
         "battle starts.", "80038C44 80039124 80039604 801A5600", T),
    17: ("passive", "When a trap effect would push the unit, there is a Strength % chance that it does not move.", "800272B8 80027420", P),
    18: ("passive", "Biorhythm modifiers are doubled.", "80165FBC", T),
    19: ("passive", "Biorhythm modifiers are halved.", "8016600C", T),
    20: ("rule", "Passed to the movement-range search as a pass-through option. No class or person on the disc has it.",
         "800FC940 800213D0", P),
    21: ("rule", "Second pass-through option of the movement-range search. No class or person on the disc has it.", "800FC95C 800213D0", P),
    22: ("passive", "Carrying a unit no longer lowers Skill and Speed (without it both are halved). The Rescue command is shown under a "
         "different name.", "80038CB8 80039198 80077DC0", T),
    23: ("combat", "The holder's own battle skills are switched off for every fight (the list under Nihil). Only the tutorial versions of "
         "Greil and Boyd have it.", "801A6C54 801A8688", T),
    24: ("command", "Chant command: an adjacent ally that has already acted may act again.", "80076DF0 80029C08 8002D24C", T),
    33: ("unused", "No code reads it. Lethe's records have it; claws are enabled by `lycanthrope`, not by this.", "", U),
    34: ("weapon", "May use knives. Also the skill set when Knife is picked as the extra weapon at promotion.", "8009445C 801EDDCC", T),
    35: ("weapon", "May use light magic (the damaging `rod` items).", "80094474 80080A08", T),
    36: ("weapon", "Adds swords to a class that lacks them; set by the weapon choice at promotion.", "80094514 80092460 801EDD7C", T),
    37: ("weapon", "Adds lances (promotion choice).", "80094530 80092488 801EDD8C", T),
    38: ("weapon", "Adds axes (promotion choice).", "8009454C 800924B0 801EDD9C", T),
    39: ("weapon", "Adds bows (promotion choice).", "80094568 800924D8 801EDDAC", T),
    40: ("weapon", "Adds staves (promotion choice).", "800944BC 80094584 801EDDBC", T),
    41: ("combat", "When attacked, the holder strikes first.", "801A4CC8", T),
    42: ("combat", "Switches off the opponent's battle skills for the fight: Vantage, Parity, Aether, Astra, Sol, Luna, Adept, Gamble, "
         "Resolve, Deadeye, Wrath, Guard, Miracle, Lethality, Colossus, Corrosion, Stun, chaos, confront, Flare and Cancel. Counter is "
         "not on that list.",
         "801A6CAC 801A8688", T),
    43: ("combat", "While HP is at half or less: +50 critical (up to 100).", "801A564C 801A67F8", T),
    44: ("combat", "On a strike that lands, Skill % chance that the opponent loses its next attack.", "801A5DD4 801A4D30", T),
    45: ("combat", "When struck, Skill % chance (of the holder) that the strike does no damage.", "801A5ED4", T),
    46: ("combat", "When a strike would kill the holder, Luck % chance that the damage becomes half of current HP instead.", "801A5CD4", T),
    47: ("combat", "Skill % chance: the holder recovers HP equal to the damage dealt.", "801A5F94", T),
    48: ("combat", "Skill % chance: the target's defence counts half (damage = Attack - Defence/2).", "801A57EC", T),
    49: ("combat", "Skill/2 % chance: five strikes in place of one, each at half damage. Needs at least five uses left. Takes priority over "
         "Aether and Adept.", "801A6600 8003333C 801A56DC", T),
    50: ("combat", "Skill % chance: the number of strikes this attack is doubled, if the weapon has the uses for it. Only rolled when "
         "neither Astra nor Aether fired.", "801A6754 800331D4", T),
    51: ("combat", "Only on a critical hit: 50% chance of an instant kill. Never against bosses.", "801A5754", T),
    52: ("combat", "Skill % chance: the target's weapon loses (level - 1)/5 + 1 uses, where a promoted unit's level counts + 20.",
         "801A5A24 8003863C", T),
    53: ("combat", "Hit chance is doubled (always). On a hit, Skill/2 % chance to put a non-boss target to sleep.",
         "801A8B6C 801A5E3C", T),
    54: ("unused", "Nothing activates it. It only appears in the list that Nihil and Parity switch off.", "801A87F8", U),
    55: ("combat", "When struck, Skill/2 % chance (of the holder) to arm a counter: after the exchange the attacker takes half of the total "
         "damage it dealt (if that was at least 2). Does not work on a `weak_a` attacker.", "801A5B7C 801A6A4C", T),
    56: ("combat", "If the holder's Build is higher than the target's and its Strength is at least 4: Skill % chance to add Strength/4 "
         "damage. Does not work on a `weak_a` target.", "801A594C", T),
    57: ("combat", "Skill/2 % chance on a hit: a non-boss target cannot move (stun, count 2).", "801A5AD8", T),
    58: ("aura", "Not for the player's army: units of the same squad as a squad leader with this skill, 1-3 tiles from that leader, "
         "get +5 hit and +5 avoid.", "801A8210 80037710", P),
    59: ("aura", "Each hostile holder 1-3 tiles away gives -5 hit and -5 critical. Several holders add up.", "801A8188", T),
    60: ("command", "Steal command: an adjacent enemy slower than the holder, if the holder has room. It also adds to the experience for "
         "defeating the holder (20 / 20 / 30 / 30 by difficulty value). Which items can be taken was not traced.",
         "80077378 8002CDCC 8003DC80 800385AC", T),
    61: ("ai", "Computer targeting priority +50.", "80038704", P),
    62: ("ai", "Computer targeting priority -50.", "8003871C", P),
    63: ("command", "Gamble command: for that attack hit chance is halved and critical chance doubled. Dropped for the defender and for an "
         "ordinary Attack.", "800784F4 801A8B8C 801A6D0C", T),
    64: ("unused", "No code reads it and nothing on the disc has it.", "", U),
    65: ("combat", "If either side has it: both sides' battle skills and terrain bonuses are switched off, and ally support bonuses, "
         "Insight, Vigilance, Charm and Daunt are not added.", "801A6D84 801A626C 801A93B4 801A949C", T),
    66: ("unused", "Nothing activates it. It only appears in the list that Nihil and Parity switch off.", "801A880C", U),
    67: ("command", "Vortex command: attack using the built-in weapon `IID_FLUTTER` (see the natural weapons table).",
         "800768A4 80027C38", T),
    68: ("command", "Shove command: push an adjacent unit one tile if its Weight is no more than the holder's Weight + 2 and the "
         "destination is free. Given automatically to every unit without `twice`.", "80078080 8002C9A0 8003DD20 8001A964", T),
    69: ("command", "Smite command: push two tiles (both must be free). Can only be learned by a unit with Shove, and is removed if Shove "
         "is lost.", "80077F78 8002C9A0 801059B4 8003D39C", T),
    70: ("command", "Roar command: an adjacent non-boss enemy is immobilised (cannot attack and is always hit). The user is flagged so the "
         "command greys out.", "80076A20 8002D2B4 8002626C", T),
    71: ("unused", "No code reads it and nothing on the disc has it.", "", U),
    72: ("command", "Reinforce command: calls the partner army's reinforcement group, up to two times per map.",
         "80077234 800AA288", P),
    73: ("command", "Boon command: cures the status effects of adjacent allies, using the Restore staff's rules.",
         "80076CE0 80027A28", P),
    74: ("command", "Blessing command: restores HP to adjacent allies; the amount stored for each target is the user's Magic.",
         "80076BCC 80027A84 800ADE10", P),
    75: ("passive", "Experience gained is multiplied by 0.7 (at least 1). In the random growth mode each stat that fails its level-up roll "
         "gets a second roll; in the fixed growth mode a stat rises at 90 growth points instead of 100.",
         "8003D0E0 80034150 80034BF0", T),
    76: ("combat", "Skill % chance: two strikes, the first with Sol and the second with Luna (needs two uses). Only rolled when Astra did "
         "not fire.", "801A66B8 800333DC", T),
    77: ("marker", "Promotion belongs to the story: no Master Seal and no promotion through the level cap. Also read by an event-script "
         "function. The Ranger and Thief classes have it.", "8003D204 8003D58C 800BD164", T),
    78: ("marker", "When the level of a summoned unit is set up it becomes 1 if promoted, 10 if not.", "8003EC94", P),
    79: ("weapon", "May operate ballistae and equip `shootonly` bows.", "80078190 8009422C 800F441C", T),
    80: ("rule", "While the army has at least 50 gold, doors and chests open without a key item.", "800921DC", P),
    81: ("passive", "+20 hit (not added when Parity is in play).", "801A93E8", T),
    82: ("passive", "+20 avoid (not added when Parity is in play).", "801A93C8", T),
    83: ("passive", "Strikes against the holder do no damage.", "801A5D58", T),
    84: ("rule", "Triangle attack, group A: on an ordinary attack, if three promoted, able units of this group are adjacent to the target, "
         "the strike is a certain critical. Given out by event scripts.", "801A3F14", T),
    85: ("rule", "Triangle attack, group B: the same rule for a second group.", "801A40D8", T),
    86: ("restriction", "May equip `eqA` items (Rolf's Bow).", "80094270", T),
    87: ("restriction", "May equip `eqB` items (Amiti).", "800942B4", T),
    88: ("restriction", "May equip `eqC` items (Laguz Band).", "800942F8", T),
    89: ("marker", "A unit outside the player's army with this is set aside when it falls instead of being killed off. Event scripts add it.",
         "8003E9A0 80016884", P),
    90: ("combat", "With a magic weapon: Skill % chance that the target's magic defence counts half.", "801A5880", T),
    91: ("rule", "Opens doors and chests with no key at all.", "800921C0 801287DC", T),
    92: ("marker", "Survives at 1 HP instead of dying. Event scripts add it; events can clear it.", "8003E904 801A9B44 8002EA24", T),
    93: ("restriction", "May equip `eqD` items (Knight Ward).", "8009433C", T),
    94: ("restriction", "May NOT equip `eqrevA` items (Demi Band).", "80094380", T),
    95: ("passive", "Only weapons tagged `weakA` can harm the holder (any other weapon's Attack is set to 0). Also immune to Colossus, and "
         "cannot itself be Countered.", "801A8C58 801A5994 801A5B90", T),
    96: ("combat", "Never attacks.", "801A6550", T),
    97: ("passive", "+15 critical (the table at `GameData` +24 holds 15 for every difficulty).", "801A9334 801F19A0", T),
}
for _k in range(25, 33):
    SKILL_TEXT[_k] = ("unused", "No code reads it and nothing on the disc has it (an unimplemented chant variant, going by the name).",
                      "", U)
SKILL_TEXT[41] = ("combat", "When attacked, the holder strikes first.", "801A4CC8 801A6E3C", T)

GROUPS = [("combat", "Battle skills"), ("passive", "Always-on effects"), ("command", "Map commands"), ("aura", "Area effects"),
          ("weapon", "Weapon permissions"), ("restriction", "Item permissions (hidden)"), ("rule", "Movement and map rules (mostly hidden)"),
          ("marker", "Unit markers (hidden)"), ("ai", "Computer behaviour"), ("unused", "No effect found")]

# --- item tags ------------------------------------------------------------------------------------------------------------------
# name: (word, bit, effect, addresses)   word "A" = runtime item struct +56, "B" = +60
TAGS = {
    "beastsamul": ("A", 0x1, "While equipped the wearer is held in beast form (unit flag 0x800000); losing the item reverts it.",
                   "80091CD8 80072624 80075EB4"),
    "JH": ("A", 0x2, "Halves the transformation bonus: Str, Mag, Skl, Spd, Def and Res each lose half of the difference between the "
           "transformed and untransformed class base.", "80038E98 80039378 800397D8 8003A948 8003AC10 8003B170"),
    "movtw": ("A", 0x4, "The wearer can move again after acting, as if it had the `twice` skill.", "80028240"),
    "breath": ("A", 0x8, "Uses the breath attack presentation.", "80095A04"),
    "resire": ("A", 0x10, "On a hit the attacker recovers HP equal to the damage dealt.", "801A5F34"),
    "weakA": ("A", 0x20, "Can harm units with the `weak_a` skill.", "801A8C58"),
    "stormsw": ("A", 0x40, "Ranged wave attack. At range 2 or more the wielder cannot trigger Aether, Astra, Luna, Flare, Sol, Colossus, "
                "Deadeye, Stun or Lethality.", "80095A90 801A6E80 801A85F4"),
    "flutter": ("A", 0x80, "Marks the Vortex wind attack; chooses its battle presentation.", "80095A00 801A5178"),
    "infinity": ("A", 0x100, "Never loses uses; the use count is shown as a dash.", "801A8044 8008D184"),
    "valuable": ("A", 0x200, "Cannot be discarded (the command is greyed out). Item list screens also read it.", "800758D0 800746F4"),
    "noneart": ("A", 0x2000, "The program recognises the tag, but no code was found that reads the bit.", "8001E49C"),
    "twice": ("B", 0x20, "Strikes twice each time it attacks (a speed follow-up doubles that again).", "801A4510 801A6578"),
    "magsw": ("B", 0x40, "Magic sword. At range 2 or more the wielder cannot trigger the same skills as listed under `stormsw`; cannot be "
              "used to break walls.", "80095A50 801A6E80 80093474"),
    "revatr": ("B", 0x80, "Reverses the weapon triangle. No item on the disc has it.", "801A6180"),
    "fang": ("B", 0x200, "Natural weapon. Also sets `infinity` and `valuable`; usable only while transformed; cannot be traded.",
             "8001DF28 80094464 800759E8"),
    "longfar": ("B", 0x400, "Long-range weapon: it cannot counter-attack, and an attack made with it cannot be countered. It uses a charge "
                "even on a miss.", "801A99E8 8001DDE8"),
    "poison": ("B", 0x800, "On a hit, poisons a non-boss target (count 5).", "801A5BEC"),
    "sh": ("B", 0x1000, "Strength / Magic is not added: Attack is the weapon's Might alone.", "801A90B0"),
    "crit0": ("B", 0x2000, "Can never score a critical hit.", "801A936C"),
    "sealcrit": ("B", 0x4000, "The opponent cannot score critical hits against the wielder.", "801A8BD8"),
    "skysfxseal": ("B", 0x8000, "As an accessory: removes anti-flier effectiveness against the wearer. No item on the disc has it.",
                   "80092E88"),
    "lycsfxseal": ("B", 0x10000, "As an accessory: removes anti-laguz (`alize`) effectiveness against the wearer.", "80092ECC"),
    "lycdamhalf": ("B", 0x20000, "As an accessory: damage taken from a laguz is halved.", "801A5C64"),
    "sfxseal": ("B", 0x40000, "As an accessory: no weapon is effective against the wearer.", "80092E48"),
    "finalonly": ("B", 0x80000, "Only a unit with the `final` skill can equip it.", "8009439C"),
    "blackonly": ("B", 0x100000, "Only the class `JID_BKNIGHT` (the Black Knight) can equip it.", "800943D8"),
    "heroonly": ("B", 0x200000, "Only a unit with the `hero` skill can equip it.", "80094114"),
    "humanonly": ("B", 0x400000, "Only classes with the `human` tag (beorc) can equip it.", "80094150"),
    "beastonly": ("B", 0x800000, "Only a unit with the `animalize` skill (laguz) can equip it.", "800941A8"),
    "knightonly": ("B", 0x1000000, "Only classes with the `knight` tag can equip it. No item on the disc has it.", "800941CC"),
    "shootonly": ("B", 0x2000000, "Only a unit with the `shoot` skill can equip it.", "80094224"),
    "eqA": ("B", 0x4000000, "Needs the `eq_a` skill.", "80094270"),
    "eqB": ("B", 0x8000000, "Needs the `eq_b` skill.", "800942B4"),
    "eqC": ("B", 0x10000000, "Needs the `eq_c` skill.", "800942F8"),
    "eqD": ("B", 0x20000000, "Needs the `eq_d` skill.", "8009433C"),
    "eqrevA": ("B", 0x40000000, "A unit with the `eqrev_a` skill cannot equip it.", "80094380"),
}
UNREAD_TAGS = {"absolutehit": "Not one of the names the program recognises, so it does nothing by itself.",
               "areaattack": "Not one of the names the program recognises, so it does nothing by itself."}

# class "type" tags, matched against weapon effectiveness strings (u16 mask; parser 8001DA94)
CLASS_TAGS = [("mage", 0x1), ("fly", 0x2), ("knight", 0x4), ("armor", 0x8), ("alize", 0x10), ("human", 0x20), ("beast", 0x40),
              ("dragon", 0x80), ("bird", 0x100), ("final", 0x200), ("hero", 0x400), ("boss", 0x800), ("doorbreak", 0x1000)]
EFF_LABEL = {"alize": "laguz", "fly": "fliers", "knight": "mounted", "armor": "armor", "beast": "beast", "dragon": "dragon",
             "doorbreak": "walls/doors"}

STAT = ("HP", "Str", "Mag", "Skl", "Spd", "Lck", "Def", "Res")

# --- item behaviour by game id (beyond what the tags say) ----------------------------------------------------------------------
STAFF = {
    "LIVE": ("Restores Magic + 10 HP to one ally.", "801A3978"),
    "RELIVE": ("Restores Magic + 20 HP.", "801A3978"),
    "RECOVER": ("Restores Magic + 80 HP.", "801A3978"),
    "REBLOW": ("Restores Magic + 10 HP at long range.", "801A3978"),
    "RESERVE": ("Restores Magic + 10 HP to every target in long range.", "801A37A4"),
    "GODDESSROD": ("Restores all HP and clears every status effect for the units on its target side (shown with range 'all').",
                   "801A2F54 801A2FE0 80168428"),
    "REST": ("Clears poison, sleep, silence, stun and immobilise. Does not remove Ward or Torch bonuses.", "801A36A0 801A372C 80104480"),
    "SILENCE": ("Status staff: silence (count 5).", "801A3478"),
    "SLEEP": ("Status staff: sleep (count 5).", "801A3570"),
    "BERSERK": ("Rolls to hit like the other status staves but writes no status. It has no English name.", "801A3390"),
    "MSHIELD": ("+7 magic defence on the target, falling by 1 each turn.", "801A32F8 8003A9BC"),
    "TORCH": ("Lights up an area in fog. Amounts not traced.", "801A2C30"),
    "WARP": ("Moves an ally elsewhere. Details not traced; no English name.", "801A30C0"),
    "RESCUE": ("Brings a distant ally next to the user. Details not traced.", "801A31C8"),
    "UNLOCK": ("Opens a door from a distance. Details not traced; no English name.", "801A2EA0"),
    "HAMMERNE": ("Restores one chosen item to its full number of uses.", "801A2D2C"),
}
USE_ITEM = {
    "VULNERARY": ("Restores 10 HP. Usable only below maximum HP.", "800A6920"),
    "ELIXIR": ("Restores all HP.", "800A6868"),
    "HOLYWATER": ("+7 magic defence, falling by 1 each turn (the same field Ward uses).", "800A6720"),
    "DETOXDRUG": ("Cures poison only.", "800A67D4"),
    "JACKLIGHT": ("+4 sight in fog, falling by 1 each turn.", "800A6630 8003A1C4"),
    "CHANGESTONE": ("Transforms a laguz through its item-use handler (details not traced).", "800A65D4"),
    "CHANGESTONE1": ("Shares the Laguz Stone handler with the item above (one use).", "800A65D4"),
    "HPDROP": ("Permanent stat gain: adds the item's bonus to the unit, kept within class caps.", "80196558 8003708C"),
    "BOOTS": ("Permanent +2 movement (the unit's movement bonus is capped at 20 in total).", "80196420 80037040"),
    "BODYRING": ("Permanent +2 Build (capped at 99).", "80196420 80037040"),
    "MASTERPROOF": ("Promotes. Refused for promoted units, laguz, units with `eventcc`, classes with no promotion, and below level 10.",
                    "8003D538"),
    "WEAPONDROP": ("Raises one weapon type to the next rank, within the class limit; never creates a second S rank.",
                   "80196268 80092528"),
    "TREASUREKEY": ("Opens chests. Holders of `50 Keys` / `key0` do not need it.", "8001EDB8 800921C0"),
    "DOORKEY": ("Opens doors. Holders of `50 Keys` / `key0` do not need it.", "8001EDB8 800921C0"),
    "SILVERCARD": ("While any of your units or the convoy holds it, the shop's price multiplier is halved.", "80193814"),
    "WHITEGEM": ("No special code found; it exists to be sold.", ""),
    "BLUEGEM": ("No special code found; it exists to be sold.", ""),
    "REDGEM": ("No special code found; it exists to be sold.", ""),
    "COIN": ("No special code in the program; chapter scripts C16, C20 and C31 refer to it.", ""),
}
for _d in ("POWERDROP", "MAGICDROP", "TECHDROP", "SPEEDDROP", "LUCKDROP", "DEFDROP", "MDDROP"):
    USE_ITEM[_d] = USE_ITEM["HPDROP"]
BOOSTERS = ("HPDROP", "POWERDROP", "MAGICDROP", "TECHDROP", "SPEEDDROP", "LUCKDROP", "DEFDROP", "MDDROP", "BOOTS", "BODYRING",
            "MASTERPROOF", "WEAPONDROP")
WEAPON_NOTES = {
    "DEVILAXE": "No self-damage rule was found: it has no tag for one and the program never refers to it by name.",
    "FLUTTER": "Not carried by anyone: the Vortex command builds it on the spot.",
    "ONAGER": "Its `absolutehit` and `areaattack` tags are not among the names the program recognises.",
}


# --- formatting helpers ---------------------------------------------------------------------------------------------------------
def addr(text):
    return " ".join(f"`{a}`" for a in text.split()) if text else ""


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c).replace("|", "/") for c in r) + " |" for r in rows]
    return "\n".join(out) + "\n"


def stats_text(values):
    return ", ".join(f"{STAT[i]} {v:+d}" for i, v in enumerate(values) if v)


def bonus_text(i):
    parts = [stats_text(i["bonus"])] if any(i["bonus"]) else []
    if i["mv"]:
        parts.append(f"Mov {i['mv']:+d}")
    if i["build"]:
        parts.append(f"Build {i['build']:+d}")
    return ", ".join(parts)


def range_text(i):
    if i["rmax"] == 255:
        return f"{i['rmin']}-Mag/2"
    return str(i["rmin"]) if i["rmin"] == i["rmax"] else f"{i['rmin']}-{i['rmax']}"


def name_cell(i):
    return i["name"] or "*(no English name)*"


def tag_cell(tags):
    return " ".join(f"`{t}`" for t in tags)


# --- items.md -------------------------------------------------------------------------------------------------------------------
def weapon_table(d, rows):
    body = []
    for i in rows:
        body.append([i["id"], name_cell(i), f"`{i['iid']}`", i["rank"] or "", i["mt"], i["hit"], i["crit"], i["wt"], range_text(i),
                     i["uses"], i["price"], i["wexp"], ", ".join(EFF_LABEL.get(e, e) for e in i["eff"]), bonus_text(i),
                     tag_cell(i["tags"]), stats_text(i["growth"])])
    out = table(["#", "Name", "Id `IID_`", "Rank", "Mt", "Hit", "Crit", "Wt", "Range", "Uses", "Gold/use", "WExp", "×2 against",
                 "While equipped", "Tags", "Growth (fixed mode)"], body)
    notes = [f"- **{name_cell(i)}**: {WEAPON_NOTES[i['iid']]}" for i in rows if i["iid"] in WEAPON_NOTES]
    return out + ("\n" + "\n".join(notes) + "\n" if notes else "")


def items_md(d):
    I = d.items
    out = ["# Items", "",
           "All 189 item records, read from the disc, with what the program does with them. Item numbers are the ids a save file stores. "
           "How to read the tags: [flags.md](flags.md). Skills mentioned here: [skills.md](skills.md). Class names are the game's own "
           "strings (some are shortened, and plain 'Knight' is the armored knight).", "",
           "## What every item field is used for", "",
           table(["Record bytes", "Field", "Use in the program"], [
               ["0 / 4 / 8", "id, name key, help key", "lookup and text"],
               ["12", "kind (sword ... fang, item, acc)", "which weapon rank applies and which equip rules run (`800940B0`)"],
               ["16", "attack type", "`flame` `thunder` `wind` `rod` add Magic and are resisted by Res; the others add Str and meet Def "
                                     "(`8001DDC4`, `801A90E4`)"],
               ["20", "rank", "weapon experience needed: E 1, D 31, C 71, B 121, A 181, S 251; N = any access (`8001CE78`)"],
               ["24-47", "up to six tags", "turned into 64 flag bits at load (`8001DE1C`)"],
               ["48-55", "effectiveness", "class tags the weapon is effective against (`8001DA94`, `80092DC4`)"],
               ["56 / 60", "visual effect ids", "presentation"],
               ["64", "gold per use", "price = this × uses (`8001D2A4`)"],
               ["66-70", "uses, Might, Hit, Weight, Crit", "combat and forging"],
               ["71 / 72", "minimum / maximum range", "255 = the user's Magic / 2, held within 5-15 (`8001DD54`)"],
               ["73", "icon", "slot 96 + this in `window/icon.tpl`"],
               ["74", "weapon experience per use", "added to the weapon type on use; limit 121 unpromoted, 251 promoted, one S per unit "
                                                   "(`800927EC`)"],
               ["75-82", "stat bonus (HP Str Mag Skl Spd Lck Def Res)", "added while equipped; for boosters, the permanent gain"],
               ["83 / 84", "movement / Build bonus", "same"],
               ["85-92", "growth modifiers", "accessories: added to growth rates at level up (`80034130`). Weapons: only in the fixed "
                                             "growth mode (see below)"],
               ["93", "colour index", "tint of the weapon model; a forged weapon uses its own colour instead (`8001B9F4`)"]]),
           "### Growth modifiers", "",
           "- **Normal (random) level-up** adds the growth modifiers of the **equipped accessory** only (`80034130`, `80037C20`).",
           "- **Fixed growth mode** gathers fractions as experience is earned, from the unit's growths, the enemy's class, the **weapon "
           "used** and the equipped accessory (`800351FC`; the program's own debug text labels these parts). The mode test is `8014DA68`.",
           "- So the weapon column 'Growth (fixed mode)' has no effect in a random-growth game.", "",
           "## Weapons", "",
           "Columns: Mt Might, Wt Weight, WExp weapon experience per use. '×2 against' doubles Might against those classes.", ""]
    sections = [("Swords", "sword"), ("Lances", "lance"), ("Axes", "axe"), ("Bows (including ballistae)", "bow"), ("Knives", "knife"),
                ("Fire magic", "flame"), ("Thunder magic", "thunder"), ("Wind magic", "wind")]
    for title, kind in sections:
        out += [f"### {title}", "", weapon_table(d, [i for i in I if i["kind"] == kind])]
    out += ["### Light magic", "", "Stored as kind `rod` with Might above 0; using one needs the Lumina skill.", "",
            weapon_table(d, [i for i in I if i["kind"] == "rod" and i["mt"]])]
    out += ["### Natural weapons (laguz)", "", weapon_table(d, [i for i in I if i["kind"] == "fang"])]
    out += ["## Staves", "",
            "Status staves (Silence, Sleep, Berserk) hit with a chance of **(user's Magic - target's Res) × 5 + user's Skill + 30 - "
            "2 × distance**, held within 0-100. The staff's own Hit value is not used, and bosses are immune (`8003CFF0`, `8003C7D0`).", ""]
    rows = [[i["id"], name_cell(i), f"`{i['iid']}`", i["rank"], range_text(i), i["uses"], i["price"], i["wexp"], tag_cell(i["tags"]),
             STAFF.get(i["iid"], ("Not traced.", ""))[0], addr(STAFF.get(i["iid"], ("", ""))[1])]
            for i in I if i["kind"] == "rod" and not i["mt"]]
    out += [table(["#", "Name", "Id", "Rank", "Range", "Uses", "Gold/use", "WExp", "Tags", "What it does", "Code"], rows)]

    out += ["## Accessories", "", "Worn in an item slot and only active while equipped.", ""]
    rows = []
    for i in I:
        if i["kind"] != "acc":
            continue
        effect = [TAGS[t][2] for t in i["tags"] if t in TAGS]
        if bonus_text(i):
            effect.append(f"While equipped: {bonus_text(i)}.")
        if any(i["growth"]):
            effect.append(f"Growth rates while equipped: {stats_text(i['growth'])}.")
        rows.append([i["id"], name_cell(i), f"`{i['iid']}`", i["price"] * i["uses"], tag_cell(i["tags"]), " ".join(effect)])
    out += [table(["#", "Name", "Id", "Value", "Tags", "What it does"], rows)]

    scrolls = {}
    for s in d.skills:
        for n in s["need"]:
            scrolls.setdefault(n[4:], []).append(s)
    usable = [i for i in I if i["kind"] == "item" and i["iid"] not in scrolls]

    def use_rows(rows):
        out_rows = []
        for i in rows:
            text, code = USE_ITEM.get(i["iid"], ("Not traced.", ""))
            if i["iid"] in BOOSTERS and bonus_text(i):
                text += f" Bonus: {bonus_text(i)}."
            out_rows.append([i["id"], name_cell(i), f"`{i['iid']}`", i["uses"], i["price"] * i["uses"], tag_cell(i["tags"]), text,
                             addr(code)])
        return table(["#", "Name", "Id", "Uses", "Value", "Tags", "What it does", "Code"], out_rows)

    out += ["## Usable items, keys and valuables", "", use_rows([i for i in usable if i["iid"] not in BOOSTERS])]
    out += ["## Permanent boosters and promotion", "", use_rows([i for i in usable if i["iid"] in BOOSTERS])]

    out += ["## Skill scrolls", "",
            "A skill's record names the scroll the army must own and, sometimes, which characters or classes may learn it. The scroll "
            "may sit in the convoy or on any unit (`801058C4`, `80037960`). Smite additionally needs Shove.", ""]
    rows = []
    for i in I:
        if i["iid"] not in scrolls or i["iid"] == "ESOTERIC":
            continue
        for s in scrolls[i["iid"]]:
            who = [d.person_summary([a[4:]]) if a.startswith("PID_") else d.class_summary([a[4:]]) for a in s["any"]]
            rows.append([i["id"], name_cell(i), f"`{i['iid']}`", s["name"], s["cost"], ", ".join(dict.fromkeys(who)) or "anyone"])
    out += [table(["#", "Scroll", "Id", "Teaches", "Capacity", "Restricted to"], rows)]
    occ = d.item_by_iid["ESOTERIC"]
    out += [f"### {occ['name']} (item {occ['id']}, `IID_ESOTERIC`)", "", "One scroll; what it teaches depends on the class.", ""]
    rows = [[s["name"], f"`SID_{s['sid']}`", s["cost"], d.class_summary(sorted({a[4:] for a in s["any"]}))]
            for s in scrolls["ESOTERIC"]]
    out += [table(["Teaches", "Skill id", "Capacity", "Classes"], rows)]

    missing = [i for i in I if not i["name"]]
    out += ["## Items with no English name", "",
            "These records have no item-name text in the US message file, which suggests the item itself never appears in this release "
            "(a skill it would teach can still be on characters): "
            + ", ".join(f"`{i['iid']}` ({i['id']})" for i in missing) + ".", ""]
    unknown_use = [i["iid"] for i in usable if i["iid"] not in USE_ITEM]
    if unknown_use:
        out += ["Usable-item records whose behaviour was not traced: " + ", ".join(f"`{x}`" for x in unknown_use) + ".", ""]
    return "\n".join(out) + "\n"


# --- skills.md ------------------------------------------------------------------------------------------------------------------
def skills_md(d):
    out = ["# Skills", "",
           "All 98 skill records. A unit's skills are 128 bits in its save record (bytes 42-57); the number below is the bit. "
           "'Equippable' skills have a capacity cost and an icon, 'ability' skills an icon but no cost, 'hidden' ones neither "
           "(the status screen does not show them).", "",
           "Status: **traced** = the behaviour was read in the code; **partly** = the code that reads it was found but not every "
           "detail; **unused** = nothing in the program makes it do anything.", "",
           "## Index", ""]
    rows = []
    for s in d.skills:
        g, _, _, status = SKILL_TEXT[s["k"]]
        kind = "equippable" if s["cost"] and s["icon"] else "ability" if s["icon"] else "hidden"
        rows.append([s["k"], s["name"], f"`SID_{s['sid']}`", kind, s["cost"] or "", dict(GROUPS)[g], status])
    out += [table(["Bit", "Name", "Id", "Kind", "Cost", "Group", "Status"], rows)]
    out += ["## How a strike resolves", "",
            "Skill activations are rolled in this order (`801A64F8`, then `801A55D4` for each strike):", "",
            "1. No attack at all if asleep, immobilised, unarmed or `ahimsa`.",
            "2. Strike count: brave weapons ×2, and a speed follow-up ×2 when attack speed is higher by 4 or more (`801A44AC`).",
            "3. One of Astra, else Aether, else Adept.",
            "4. Each strike: roll miss / hit / critical (hit uses the average of two random numbers, `8000CD88`; a critical triples damage), "
            "then Wrath, Lethality, Luna, Flare, Colossus, Corrosion, Stun, Counter, poison weapon, Laguzguard, Miracle, Mantle, Guard, "
            "Deadeye, Cancel, draining weapon, Sol.",
            "5. After the strikes, a pending Counter is paid.", "",
            "Luna, Sol and Stun are switched off when the target is a wall or other obstacle (`801A74F4`).", ""]
    for g, title in GROUPS:
        members = [s for s in d.skills if SKILL_TEXT[s["k"]][0] == g]
        if not members:
            continue
        out += [f"## {title}", ""]
        for s in members:
            _, text, code, status = SKILL_TEXT[s["k"]]
            classes, persons = d.owners(s["sid"])
            out += [f"### {s['name']} (bit {s['k']}, `SID_{s['sid']}`)", "", text, ""]
            if classes:
                out.append(f"- Classes that have it: {d.class_summary(classes)}")
            if persons:
                out.append(f"- Characters that have it: {d.person_summary(persons)}")
            if s["need"]:
                who = [d.person_summary([a[4:]]) if a.startswith("PID_") else d.class_summary([a[4:]]) for a in s["any"]]
                out.append(f"- Learned with: {', '.join(d.item_name(n[4:]) for n in s['need'])}"
                           + (f" (only {', '.join(dict.fromkeys(who))})" if who else "")
                           + (f", capacity {s['cost']}" if s["cost"] else ""))
            elif s["cost"]:
                out.append(f"- Capacity cost {s['cost']}")
            out.append(f"- Status: {status}" + (f". Code: {addr(code)}" if code else ""))
            out.append("")
    return "\n".join(out) + "\n"


# --- flags.md -------------------------------------------------------------------------------------------------------------------
def flags_md(d):
    out = ["# Internal flags", "",
           "The bit fields behind items, classes and units. Skill bits are in [skills.md](skills.md).", "",
           "## Item tags", "",
           "At load, each item's tag strings become two 32-bit words (A = runtime item struct +56, B = +60; parser `8001DE1C`). "
           "Most code reads them through `8001CB64`.", ""]
    rows = []
    for t, (word, bit, text, code) in TAGS.items():
        holders = [i["name"] or i["iid"] for i in d.items if t in i["tags"]]
        shown = ", ".join(dict.fromkeys(holders)) if len(holders) <= 12 else f"{len(holders)} items"
        rows.append([f"`{t}`", f"{word} {bit:#x}", text, shown or "none", addr(code)])
    for t, text in UNREAD_TAGS.items():
        rows.append([f"`{t}`", "-", text, ", ".join(i["name"] or i["iid"] for i in d.items if t in i["tags"]), ""])
    out += [table(["Tag", "Word and bit", "Effect", "Items", "Code"], rows)]
    out += ["### Bits the program adds by itself from the item's kind (`8001E71C`)", "",
            table(["Word B bit", "Meaning", "Set for"], [
                ["0x1", "can attack", "all weapons, magic, damaging rods"], ["0x2", "magic", "fire, thunder, wind, damaging rods"],
                ["0x4", "staff", "rods with no Might"], ["0x8", "usable item", "kind `item`"], ["0x10", "accessory", "kind `acc`"]]),
            "Magic, staves, usable items and long-range weapons lose a use even when they miss; other weapons only on a hit (`801A8010`).", "",
            "### Item use categories (runtime +20, set by item id in `8001E7C0`)", "",
            table(["Value", "Meaning", "Items"], [
                ["129", "restores HP", "Heal, Mend, Recover, Physic, Fortify, Vulnerary, Elixir"],
                ["131", "cures status", "Restore, Antitoxin"], ["132", "inflicts status", "Sleep, Silence, Berserk"],
                ["133", "map action", "Warp, Rescue, Unlock, keys"], ["134", "repair", "Hammerne"],
                ["135", "grants a bonus", "Ward, Torch staff, Pure Water, Torch"], ["12", "none of these", "everything else"]]),
            "The program also knows `IID_ROBBERSKEY` and `IID_MINE`, which have no item record on this disc.", "",
            "### Inventory entry flags (the fourth byte of an item in a save)", "",
            table(["Bits", "Meaning"], [["0x80", "equipped (weapon, and separately an accessory)"],
                                        ["0x3F", "forged weapon: table entry + 1"], ["0x40", "not decoded"]]),
            "## Class tags (what effectiveness is matched against)", "",
            "A weapon is effective when its effectiveness mask and the target class's tag mask share a bit (`80092DC4`); Might is then "
            "doubled (`801A9074`). `boss` and `final` can also be satisfied by the skills of the same name.", ""]
    rows = []
    for t, bit in CLASS_TAGS:
        cls = [c["jid"] for c in d.classes if t in c["tags"]]
        arms = [i["name"] or i["iid"] for i in d.items if t in i["eff"]]
        shown = d.class_summary(cls) if cls else ("walls and doors: the program builds this tag for them (`801A9C74`)"
                                                  if t == "doorbreak" else "no class")
        rows.append([f"`{t}`", f"{bit:#x}", shown, ", ".join(dict.fromkeys(arms)) or "none"])
    out += [table(["Tag", "Bit", "Classes", "Weapons effective against it"], rows)]
    out += ["## Unit status effects", "",
            "Timed fields in the unit struct (+420..422, saved at record bytes 19-22). Counts tick down once per turn "
            "(`8010455C`).", "",
            table(["Field", "Effect", "Put on by (count)", "Removed by"], [
                ["poison (+420, mask 0xE0)", "loses 1-3 HP at the start of its turn (`800AE04C`)", "poison weapons (5)",
                 "Antitoxin, Restore, Ashera Staff"],
                ["sleep (+420 halfword, mask 0x0380)", "cannot attack; avoid is 0", "Deadeye (5), Sleep staff (5)",
                 "Restore, Ashera Staff"],
                ["silence (+421, mask 0x70)", "magic, staves and magic swords cannot be used (`80093424`)", "Silence staff (5)",
                 "Restore, Ashera Staff"],
                ["stun (+420, mask 0x1C)", "movement 0", "Stun (2)", "Restore, Ashera Staff"],
                ["immobilised (+421, mask 0x07)", "cannot attack; attacks on it always hit", "Roar, pitfalls and falling objects (1)",
                 "Restore, Ashera Staff"],
                ["magic ward (+422, mask 0xE0)", "added to Res", "Ward staff, Pure Water (7)", "runs out"],
                ["torch (+422, mask 0x1C)", "added to sight", "Torch item (4)", "runs out"]]),
            "## Unit flag word (+416, saved at record bytes 15-18)", "",
            "Only the bits met while tracing items and skills; the word has others.", "",
            table(["Bit", "Meaning", "Code"], [
                ["0x1", "has acted (what Chant looks for)", "`8002D278`"], ["0x2", "carrying another unit", "`80038CA8`"],
                ["0x8", "fallen", "`8003E938`"], ["0x1000", "Roar used", "`80026290` `80076A40`"],
                ["0x40000", "reached the level cap (level 21)", "`8003529C`"],
                ["0x800000", "held in beast form by an equipped band", "`80091D44`"],
                ["0x1000000", "marked as dead after a battle (not set for `immortal`)", "`801A9B54`"]]),
            "## Other saved unit bytes identified along the way", "",
            table(["Record byte", "Unit offset", "Meaning"], [
                ["4", "-", "army / force the unit belongs to"], ["8", "+409", "squad number (used by Charm)"],
                ["24", "+425", "permanent Build bonus (Statue Frag)"], ["25", "+426", "permanent movement bonus (Boots)"],
                ["34-41", "+436", "growth fractions used by the fixed growth mode"]]),
            "## Combat numbers the items and skills feed into (`801A8F80`)", "",
            table(["Value", "Formula"], [
                ["Attack", "(weapon Might + triangle bonus, ×2 if effective) + Strength or Magic"],
                ["Attack speed", "Speed - max(0, weapon Weight - Strength)"],
                ["Hit", "weapon Hit + Skill × 2 + Luck + triangle + biorhythm, support and area bonuses"],
                ["Avoid", "attack speed × 2 + Luck + terrain + biorhythm, support and area bonuses"],
                ["Critical", "weapon Crit + Skill / 2 + biorhythm, support and other bonuses"],
                ["Critical avoid", "Luck"],
                ["Weapon triangle", "±10 hit and ±1 Might: sword beats axe beats lance beats sword; fire beats wind beats thunder "
                                    "beats fire (table `80297240`)"],
                ["Follow-up", "attack speed higher by 4 or more"]])]
    return "\n".join(out) + "\n"


def chapters_md(d):
    import chapter
    import joins
    names = d.names
    disp = dict(zip(names["person_id"], names["person"]))
    titles = chapter.titles()
    rows = []
    for n in range(1, 32):
        came, away = {}, []
        for kind, pid, detail in joins.chapter_events(n):
            if pid.endswith(("_EV", "_MAP1")):
                continue
            if kind in ("placed", "join", "recruit"):
                came.setdefault(pid, {"placed": "map", "join": "script", "recruit": "recruit"}[kind])
            if kind == "force" and detail == 7 and disp.get(pid, pid) not in away:
                away.append(disp.get(pid, pid))
        new = [f"{disp.get(p, p)} ({how})" for p, how in came.items() if p not in joins.expected_army(n)]
        rows.append([n, titles.get(n, ""), ", ".join(new) or "-", ", ".join(away) or "-", len(chapter.start_spots(n)) or "-"])
    out = ["# Moving between chapters", "",
           "What the program does with your army if a save is moved to another chapter. Read from the code and the chapter scripts.", "",
           "**In game so far (2026-12-05):** the first try, with Jorge 0.13.0's method (chapter number only, on a save made at the Base), moved "
           "to Ch.4: it loaded, opened a convoy / preparations menu at once, and went black on leaving it. Cause below. With the corrected "
           "method (Jorge 0.13.1) the same save moved to Ch.4 **worked: Ch.4 and Ch.5 were played through**, and **a move forward to Ch.19, "
           "a chapter with a Base, played fine** too.", "",
           "## The short answer", "",
           "- A save holds the army itself: every character with level, stats, skills and items. Changing the chapter removes nobody.",
           "- The chapter's map then places people. It reuses a character you already own and creates only those you lack, and only where "
           "its list allows that.", "",
           "## Rules", "",
           table(["Situation", "What happens", "Code"], [
               ["Loading a save", "the save is applied, then the resume type (BM+84, copied to slot header +0x65) picks the path",
                "`80005F28`, table `80283748`"],
               ["Type 4: saved as a chapter ended", "the full chapter start: chapter set-up (turn counter and chapter-local event flags "
                "reset (inferred), script `Startup`), then `Opening0`, which loads the map and sends your army to reserve",
                "`80005F7C` `8014D920`"],
               ["Type 1: saved at the Base", "chapter set-up, save applied again, then straight back to the Base: `Opening0` is skipped; "
                "`Opening1` (the Base scene, Ch.8 onward except Ch.27-2) loads the map", "`80005FCC`"],
               ["Type 1 in a chapter without a Base", "nothing loads a map: the preparations menu opens with nothing behind it and "
                "leaving it is a black screen (seen in game)", ""],
               ["Types 2, 3, 7, 8", "saved on the preparations screen; new game; a special story point; battle suspend. Not used for moving",
                "`801183E8` `801E047C`"],
               ["No story script wipes the army", "`UnitsInitialize` appears only in the tutorial scripts; `AllUnitEscape` sends your "
                "units back to reserve and deletes the others", "`8003DFB8`"],
               ["A list places a character you own on your side", "your record is moved onto the map, stats and items intact",
                "`80107468`"],
               ["A list places a character you own on another side", "a second, fresh copy is created (this is what a recruitment "
                "chapter replayed after the recruitment does)", "`80107568`"],
               ["`Join` list naming someone you own", "skipped", "`80107294`"],
               ["A dead character (force 6)", "never placed or re-created: stays dead", "`80107528`"],
               ["A character set aside (force 7)", "brought back when a list places them", "`80107538`"],
               ["Your side's starting spots (`mikata` lists)", "Ike takes his own spot; **every other spot takes the next reserve unit "
                "in your army's saved order, whoever the spot is named for**", "`8010764C`"]]),
           "## What stays as saved", "",
           "Gold, Bonus EXP, convoy, forged weapons, support points and campaign-wide event flags (names starting `G_`). For example "
           "`G_ジル仲間条件`, set in chapter 11 when Jill is on that map, is what makes Jill appear in chapter 12; after a rewind it is still set. Support "
           "conversations with two versions follow the chapter number.", "",
           "## Who comes in, chapter by chapter", "",
           "'map' = placed in your army by the chapter's map, 'script' = a join list, 'recruit' = talked over or moved over by the script "
           "(many of these are optional or conditional). The last-but-one column lists people the chapter's script moves out of the army at "
           "some point; some come back within the same chapter. The join column matched the rosters of the author's saves with stored chapter "
           "numbers 15 to 25 (Ch.14 to Ch.24).", "",
           table(["Stored number", "Chapter", "Comes in", "Script moves out", "Your starting spots"], rows),
           "## Trying it", "",
           "```bash", "python3 tools/chapter.py show SAVE.gci newest 1", "python3 tools/chapter.py set SAVE.gci COPY.gci newest 1", "```", "",
           "`show` changes nothing. `set` writes a new file in which the slot has become a \"chapter just cleared\" save (type 4) for the "
           "chosen chapter, with its checksum fixed; use it only on a copy of the memory card. It accepts saves made at the Base or as a "
           "chapter ended. In the window this is the Chapter tab.", ""]
    return "\n".join(out) + "\n"


def readme_md():
    return """# Fire Emblem: Path of Radiance reference (USA, GFEE01)

What the game's items, skills and internal flags do, according to the program on the disc. This is reference material for people; the
Jorge save editor does not read it.

| Document | Contents |
|---|---|
| [items.md](items.md) | all 189 items: numbers, tags, what the code does with each |
| [skills.md](skills.md) | all 98 skills, including the hidden ones: effect, chance, who has it, how it is learned |
| [flags.md](flags.md) | item tag bits, class tags, status effects, unit flags, combat formulas |
| [chapters.md](chapters.md) | what moving a save to another chapter does to the army, and who joins when |

## How far to trust it

- Names, numbers, tags, owners and learning rules are read straight from `FE8Data.bin`.
- Behaviour descriptions come from reading the disassembly of `main.dol`. Hex numbers such as `801A5754` are addresses in that program.
- **None of it has been confirmed by playing.** Where only part of a routine was read, the text says "partly" or "not traced".
- "No effect found" means no reader was found by searching for the skill or tag. It is strong evidence, not proof.
- Chances written as "Skill %" are compared against the game's random number generator (0-99).

## Regenerating

The tables are produced by `tools/gendocs.py` from the extracted disc in `./disc` (the hand-written behaviour text lives in that script):

```bash
python3 tools/gendocs.py
```

These files contain data taken from your own disc. Keep them with your project; do not ship them with Jorge.
"""


def main():
    d = Data()
    OUT.mkdir(exist_ok=True)
    for name, text in (("README.md", readme_md()), ("items.md", items_md(d)), ("skills.md", skills_md(d)), ("flags.md", flags_md(d)),
                       ("chapters.md", chapters_md(d))):
        (OUT / name).write_text(text, encoding="utf-8")
        print(f"wrote docs/{name} ({len(text.splitlines())} lines)")


if __name__ == "__main__":
    main()
