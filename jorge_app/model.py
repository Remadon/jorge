"""Data layer for the Jorge window: settings, the game tables loaded from the user's disc, and read-only row builders."""
import json
import os
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import gci  # noqa: E402
import supports as S  # noqa: E402
import economy as E  # noqa: E402
import chapter as C  # noqa: E402
import cmb  # noqa: E402
import units as U  # noqa: E402
import forge as F  # noqa: E402
from . import discfs  # noqa: E402


# --- settings (remembered between runs) ------------------------------------------------------------------------------
def config_dir():
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", Path.home())) / "Jorge"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "jorge"


def load_settings():
    try:
        return json.loads((config_dir() / "settings.json").read_text())
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        config_dir().mkdir(parents=True, exist_ok=True)
        (config_dir() / "settings.json").write_text(json.dumps(data, indent=1))
    except OSError:
        pass


# --- game tables ---------------------------------------------------------------------------------------------------------
class Game:
    """Everything Jorge needs from the user's own copy of the game. Nothing here is ever saved to disk or shipped."""

    def __init__(self, path):
        self.source = discfs.open_game_data(path)
        gci.set_game_data(self.source)
        self.names = gci.load_names()
        self.stats = gci.load_stats()
        self.skills = gci.load_skills()
        self.supports = gci.load_supports()
        self.items = gci.load_items()
        self.classes = U.load_classes()
        self.skill_info = U.load_skill_info()
        self.person_skills = U.load_person_skills()
        self.forge_lists = F.load_lists(self.items) if self.items else {}
        self.chapter_titles = C.titles() if self.names else {}
        if not (self.names and self.stats and self.skills and self.supports and self.items and self.classes and self.skill_info and self.person_skills):
            raise discfs.GameDataError("The game files could not be understood. Is this the Path of Radiance disc?")
        try:   # which version of a support conversation plays (chapter / unit alive), from the game's own startup script
            data = gci.game_file("Scripts/startup.cmb")
            self.variants = cmb.support_variants(cmb.Cmb(data=data), set(self.names["person_id"])) if data else {}
        except Exception:
            self.variants = {}
        self.game_id = self.source.game_id
        self.verified = self.game_id == discfs.SUPPORTED_ID
        self.path = str(path)

    def describe(self):
        return self.source.describe()


# --- read-only rows -------------------------------------------------------------------------------------------------------
ROLE_TEXT = {"save": "used by the game", "suspend": "battle suspend, can be resumed", "old": "older copy, the game ignores it",
             "used": "used-up suspend, the game ignores it", "deleted": "not offered by the game", "bad": "bad checksum"}
def fmt_ticks(t):
    s = t / 40.5e6
    return f"{int(s // 3600)}h {int(s % 3600 // 60):02d}m"


def slot_summaries(raw, original=None):
    """One dict per populated slot of a .gci: what the slot selector and the Save tab show. `original` is the file as opened: which
    slots the game uses is judged on it, because an edited slot's checksum is only recalculated when it is saved."""
    d = bytes(raw[gci.GCI_HDR:])
    roles = gci.slot_roles(bytes((original or raw)[gci.GCI_HDR:]))
    out = []
    for base, size in gci.SLOTS:
        info = gci.slot_info(d, base, size)
        if not info["hdr_ok"]:
            continue
        try:
            sec, units = gci.parse_sections(d[base:base + size])
            gold = struct.unpack_from(">I", d, base + sec["BMST"][1] + 24)[0]
            n_units = len(units)
        except AssertionError:
            gold, n_units = None, 0
        out.append(dict(base=base, size=size, counter=info["counter"], type=info["type"], chapter=info["b64"],
                        when=info["comment"][32:].strip(), play=fmt_ticks(info["play_ticks"]), gold=gold,
                        units=n_units, status=info["status"], crc_ok=not info["status"].startswith("INVALID"), role=roles[base],
                        resume=info["b65"]))
    return out


def chapter_text(number, titles=None):
    """The slot's chapter byte as a player knows it. It counts chapter-table entries, so story chapter N is stored as N + 1 up to
    chapter 27; `titles` ({entry: "Ch.26: Clash!"}) gives the game's names. 32 is the finished game, 91-96 the six trial maps."""
    if number == 32:
        return "game finished"
    if 91 <= number <= 96:
        return f"trial map {number - 90}"
    if titles and number in titles:
        return titles[number].split(":")[0]
    return str(number)


def chapter_key(text):
    """Sort key for chapter_text: story order, then the finished game and the trial maps."""
    if text == "Prologue":
        return (0, 0)
    if text.startswith("Ch."):
        parts = [int(x) for x in text[3:].split("-") if x.isdigit()]
        return (parts[0], len(parts))
    for rank, word in ((100, "Endgame"), (101, "game finished"), (102, "trial map")):
        if text.startswith(word):
            return (rank, int(text.split()[-1]) if word == "trial map" else 0)
    return (200, int(text) if text.isdigit() else 0)


def slot_label(s, titles=None):
    what = f"{s['gold']:,} gold" if s["gold"] is not None else "no unit data to edit"
    lead = {"save": "", "suspend": "BATTLE SUSPEND   ·   ", "old": "old copy   ·   ", "used": "used-up suspend   ·   ",
            "deleted": "not offered   ·   ", "bad": "bad checksum   ·   "}[s["role"]]
    chapter = chapter_text(s["chapter"], titles)
    if chapter.isdigit():
        chapter = f"chapter {chapter}"
    return f"{lead}{s['when']}   ·   {chapter}   ·   {s['play']}   ·   {what}   ·   slot {s['base']:#x}"


def default_slot(slots):
    """Index of the slot to open first: the most recently written one the game would use (a live suspend counts)."""
    live = [i for i, s in enumerate(slots) if s["role"] in ("save", "suspend") and s["gold"] is not None]
    return max(live or range(len(slots)), key=lambda i: slots[i]["counter"], default=0)


def unit_details(game, sv, pid):
    """Everything about one unit, as plain text-ready fields."""
    off = sv.rec[pid]
    r = bytes(sv.raw[off:off + gci.UNIT_BYTES])
    pid_, job = struct.unpack_from(">HH", r, 0)
    sw = gci.unit_stats(game.stats, r)
    skills = [game.skills[k] for k in gci.unit_skills(r)]
    inv = [gci.fmt_item(game.names, *struct.unpack_from(">HBB", r, 58 + 4 * k)) for k in range(8)
           if struct.unpack_from(">H", r, 58 + 4 * k)[0]]
    ranks = [f"{gci.WEAPON_TYPES[k]} {gci.rank_letter(r[90 + k])}" for k in range(8) if r[90 + k]]
    accessory, bonus = U.accessory_of(game, r)
    held = next((i for i, _, flags in (struct.unpack_from(">HBB", r, 58 + 4 * k) for k in range(4)) if i and flags & gci.EQUIPPED), 0)
    return dict(
        pid=pid_, name=sv.pid_label(pid), cls=game.names["job"][job - 1], level=r[9], exp=r[10],
        army=r[4], side=gci.ARMY_NAMES.get(r[4], f"army {r[4]}"), hp_now=r[23], pos=(r[gci.MAP_X], r[gci.MAP_Y]),
        hidden=U.is_hidden(r), stranded=U.is_stranded(r),                       # only meaningful in a battle suspend
        gauge=U.beast_gauge(game, r),                                           # None unless laguz
        held=game.items[held - 1]["name"] if held else None,
        stats=sw[0], mv=sw[1], wt=sw[2], build=sw[3], ranks=ranks, skills=[s[0] for s in skills], capacity=sum(s[1] for s in skills),
        cap_max=game.stats["class_capacity"][job - 1], inventory=inv, attr=game.stats["person_attr"][pid_ - 1],
        caps=game.stats["class_cap"][job - 1], female=game.classes[job - 1]["female"],
        growth=list(game.stats["person_growth"][pid_ - 1]),
        accessory=accessory["name"] if accessory else None, growth_bonus=bonus,
        growth_text="  ".join(f"{n} {v}%" + (f" {b:+d}" if b else "") for n, v, b in
                              zip(gci.STAT_NAMES, game.stats["person_growth"][pid_ - 1], bonus)),
    )


def convoy_rows(game, sv):
    sec, _ = gci.parse_sections(bytes(sv.raw[gci.GCI_HDR + sv.base:gci.GCI_HDR + sv.base + sv.size]))
    o = gci.GCI_HDR + sv.base + sec["SOKO"][1]
    rows = []
    for i in range(gci.CONVOY_SLOTS):
        iid, uses, flags = struct.unpack_from(">HBB", sv.raw, o + 4 * i)
        if iid:
            rows.append((i + 1, gci.fmt_item(game.names, iid, uses, flags)))
    return rows


def unit_support_summary(sv, pid):
    """(rank total, any conversation waiting and offered, any waiting but blocked)."""
    rows = S.partner_rows(sv, pid)
    total = sv.level_sum(pid)
    offered = any(r["waiting"] and r["offered"] for r in rows)
    blocked = any(r["waiting"] and r["offered"] is False for r in rows)
    return total, offered, blocked
