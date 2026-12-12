#!/usr/bin/env python3
"""Support viewer / editor for Fire Emblem: Path of Radiance saves (.gci).

How supports are stored (decoded from main.dol 0x80036998 / 0x80036b20 and verified on a real save):
  * every unit record has 10 counters (record bytes 112..121), one per partner slot in that person's support table
    (FE8Data.bin ~0x12000: owner header, then entries `partner, C, B, A` thresholds);
  * a rank is earned when counter > threshold (A if > A, B if > B, C if > C); the cap is A+1;
  * a conversation is waiting when counter == a threshold exactly (viewing it adds 1 to BOTH units);
  * the game only offers the conversation when both units' rank totals (C=1, B=2, A=3) are below 5 and the partner is in the army;
  * the counter is mirrored: both units always hold the same number for each other;
  * points come from deployment: the game adds 1 to a pair at the end of a chapter when both are deployed (same army, not waiting on a
    conversation, totals < 5), so a counter minus one point per conversation seen can never exceed the chapters already completed (slot chapter - 1).
    The editor enforces this.

  supports.py list IN.gci [SLOT] [--all]
  supports.py set  IN.gci OUT.gci SLOT UNIT PARTNER STATE [--force]
      SLOT   newest | 0x16000 ...      STATE  none | C | B | A | pending-C | pending-B | pending-A
      Writes OUT only (never IN), updates both units, recomputes the slot CRC, then re-reads OUT to verify.

The Save / plan_change / Session API below is shared with the Jorge window (jorge_app/ui.py).
"""
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gci  # noqa: E402

LEVEL = {"C": 1, "B": 2, "A": 3}
MAX_SUM = 5
N_COUNTERS = 10
COPY = 0x10000          # unit-key step between units that share one person (see Save.rec)
COUNTER_OFF = 112
STATES = ("none", "C", "B", "A", "pending-C", "pending-B", "pending-A")


class SupportError(Exception):
    """A request that can never be honoured (unknown unit, no such support, ...). Not overridable."""


class Save:
    """A parsed .gci plus one slot's roster, with helpers to read/modify support counters in place."""

    def __init__(self, raw, slot_arg=None, share=False, names=None, table=None):
        self.raw = raw if share else bytearray(raw)       # share=True: edits go straight into the caller's bytearray
        self.d = bytes(self.raw[gci.GCI_HDR:])            # snapshot, used only for parsing the (fixed) structure
        self.base, self.size = gci.pick_slot(self.d, None if slot_arg in (None, "newest") else slot_arg)
        # chapter byte (slot header +0x64 == BMST body +16). Points are +1 per chapter both units are deployed, so a counter
        # can never exceed the chapters already completed (= chapter - 1); checked on 58 save-to-save transitions, 0 exceptions.
        self.chapter = self.d[self.base + 0x64]
        self.chapters_done = self.chapter - 1
        s = self.d[self.base:self.base + self.size]
        self.sec, units = gci.parse_sections(s)           # section table of this slot (offsets relative to the slot start)
        self.names = names or gci.load_names()
        self.table = table or gci.load_supports()
        if not self.names or self.table is None:
            raise SupportError("Game data is not loaded (names and support tables come from the disc).")
        # unit key -> absolute offset of its 143-byte record inside self.raw. A unit's key is its person id (1-based); generic units share
        # a person (several "Soldier" enemies in a suspend), so the second and later ones get key = person id + n * COPY.
        self.rec, self.roster, seen = {}, {}, {}                 # roster: unit key -> its slot number in the unit list (0-based)
        for index, q in units:
            pid = struct.unpack_from(">H", s, q)[0]
            key = pid + COPY * seen.get(pid, 0)
            self.rec[key], self.roster[key] = gci.GCI_HDR + self.base + q, index
            seen[pid] = seen.get(pid, 0) + 1
        # display labels: units that share a name (enemy "Soldier"s of several kinds) are numbered in roster order
        named = {}
        for key in self.rec:
            named.setdefault(self.names["person"][key % COPY - 1], []).append(key)
        self.labels = {key: name if len(keys) == 1 else f"{name} #{n}" for name, keys in named.items() for n, key in enumerate(keys, 1)}
        self._index = {n: i + 1 for i, n in reversed(list(enumerate(self.names["person_id"])))}   # internal name -> pid

    # --- names ---------------------------------------------------------------------------------------------
    @staticmethod
    def person(key):
        """Person id (index into the person table, 1-based) of a unit key."""
        return key % COPY

    def pid_label(self, key):
        """Display name of a unit key (or of a person who is not in this slot)."""
        return self.labels.get(key) or self.names["person"][self.person(key) - 1]

    def pid_of(self, internal):
        return self._index.get(internal)

    def resolve(self, text):
        """display or internal name (case-insensitive) -> pid, limited to units present in this slot."""
        t = text.lower()
        hits = [k for k in self.rec if t == self.pid_label(k).lower()] or [
            k for k in self.rec if t in (self.names["person"][self.person(k) - 1].lower(), self.names["person_id"][self.person(k) - 1].lower())]
        if len(hits) != 1:
            who = ", ".join(sorted(self.pid_label(p) for p in self.rec))
            raise SupportError(f"'{text}': {'not in this slot' if not hits else 'ambiguous'}. Units here: {who}")
        return hits[0]

    # --- counters ------------------------------------------------------------------------------------------
    def entries(self, pid):
        return self.table.get(self.names["person_id"][self.person(pid) - 1], [])[:N_COUNTERS]

    def counter(self, pid, k):
        return self.raw[self.rec[pid] + COUNTER_OFF + k]

    def set_counter(self, pid, k, v):
        self.raw[self.rec[pid] + COUNTER_OFF + k] = v

    def slot_of(self, pid, partner_pid):
        """index of the partner in pid's support table, or None."""
        pid_name = self.names["person_id"][self.person(partner_pid) - 1]
        return next((k for k, e in enumerate(self.entries(pid)) if e[0] == pid_name), None)

    def level_sum(self, pid):
        return sum(level(self.counter(pid, k), *e[1:]) for k, e in enumerate(self.entries(pid)))


def level(n, c, b, a):
    return 3 if n > a else 2 if n > b else 1 if n > c else 0


def chapter_points(n, c, b, a):
    """Points that must have come from chapters where both units were deployed: the counter minus one point per conversation already
    viewed (= levels reached). Verified on 263 save-to-save pair transitions: no pair ever rose by more than chapters + conversations."""
    return n - level(n, c, b, a)


def deployments_needed(c, b, a):
    """Chapters both units must be deployed together to earn rank C, B, A (the conversation for each adds the last point)."""
    return (c, b - 1, a - 2)


def pending(n, c, b, a):
    for letter, t in (("C", c), ("B", b), ("A", a)):
        if n == t:
            return letter
    return None


def pairs(sv):
    """Yield (pidA, kA, pidB, kB) for each unordered pair that lists each other, both present in the slot."""
    for pa in sorted(sv.rec):
        for ka, (partner, *_t) in enumerate(sv.entries(pa)):
            pb = sv.pid_of(partner)
            if pb in sv.rec and pa < pb:
                kb = sv.slot_of(pb, pa)
                if kb is not None:
                    yield pa, ka, pb, kb


def partner_rows(sv, pid):
    """One dict per support-table entry of `pid`: everything a UI needs to show (and what blocks it)."""
    rows = []
    for k, (partner, c, b, a) in enumerate(sv.entries(pid)):
        if partner is None:
            continue                       # empty placeholder: owns counter slot k but is no partner
        pb = sv.pid_of(partner)
        row = dict(k=k, partner_id=partner, partner_pid=pb, name=sv.pid_label(pb) if pb else partner.title(),
                   thresholds=(c, b, a), points=sv.counter(pid, k), in_army=pb in sv.rec if pb else False,
                   mutual=False, rank="-", waiting=None, offered=None, why="")
        row["rank"] = "-CBA"[level(row["points"], c, b, a)]
        row["waiting"] = pending(row["points"], c, b, a)
        row["full"] = []                   # names of the units that already hold the maximum of MAX_SUM rank levels
        if not row["in_army"]:
            row["why"] = "not in your army yet"
        else:
            kb = sv.slot_of(pb, pid)
            row["mutual"] = kb is not None
            if kb is None:
                row["why"] = f"one-sided: {sv.pid_label(pb)} has no slot for {sv.pid_label(pid)}"
            full = [(sv.pid_label(p), s) for p, s in ((pid, sv.level_sum(pid)), (pb, sv.level_sum(pb))) if s >= MAX_SUM]
            row["full"] = [n for n, _ in full]
            who = " and ".join(f"{n} has {s} of {MAX_SUM} rank levels" for n, s in full)
            if row["waiting"]:
                row["offered"] = not full
                if full:
                    row["why"] = who
            elif full and row["rank"] != "A":
                # a full unit gains no points at chapter end and is offered no conversations (0x80015234 / 0x80036b20)
                row["why"] = "cannot grow: " + who
        rows.append(row)
    return rows


def variant_for(sv, variants, pa, pb, letter):
    """(version 'a'/'b', sentence) when the support conversation `letter` of this pair exists in two versions (see cmb.support_variants), else None."""
    if not variants or letter is None:
        return None
    ent = variants.get((frozenset((sv.names["person_id"][pa - 1], sv.names["person_id"][pb - 1])), letter))
    if not ent:
        return None
    import cmb
    disp = dict(zip(sv.names["person_id"], sv.names["person"]))
    return cmb.describe_variant(ent, sv.chapter, lambda i: sv.pid_of(i) in sv.rec, lambda i: disp.get(i, i.title()))


def load_variants(sv):
    try:
        import cmb
        data = gci.game_file("Scripts/startup.cmb")
        return cmb.support_variants(cmb.Cmb(data=data), set(sv.names["person_id"])) if data else {}
    except Exception:
        return {}


def parse_state(text, thresholds):
    c, b, a = thresholds
    t = text.strip().lower()
    if t == "none":
        return 0
    if len(t) == 1 and t.upper() in LEVEL:
        return {"C": c, "B": b, "A": a}[t.upper()] + 1
    if t.startswith("pending-") and t[-1].upper() in LEVEL:
        return {"C": c, "B": b, "A": a}[t[-1].upper()]
    raise SupportError(f"bad STATE '{text}' (use none | C | B | A | pending-C | pending-B | pending-A)")


class Change:
    """The result of planning one support edit: what would be written and which of the game's rules it breaks."""

    def __init__(self):
        self.problems = []      # human-readable rule violations; overridable with force
        self.notes = []

    def sides(self):
        return [(p, k) for p, k in ((self.pa, self.ka), (self.pb, self.kb)) if k is not None]


def plan_change(sv, pa, pb, state):
    """Work out an edit of the pair (pa, pb) without leaving anything modified. Raises SupportError for impossible requests."""
    if pa == pb:
        raise SupportError("unit and partner are the same")
    ch = Change()
    ch.pa, ch.pb, ch.state = pa, pb, state
    ch.ka, ch.kb = sv.slot_of(pa, pb), sv.slot_of(pb, pa)
    if ch.ka is None and ch.kb is None:
        raise SupportError(f"{sv.pid_label(pa)} and {sv.pid_label(pb)} have no support in the game's tables")
    if ch.ka is None or ch.kb is None:
        owner, other = (pa, pb) if ch.kb is None else (pb, pa)
        ch.problems.append(f"only {sv.pid_label(owner)} lists {sv.pid_label(other)} in its support table ({sv.pid_label(other)} has no "
                           f"matching slot), so points exist on one side only")
    ea = sv.entries(pa)[ch.ka] if ch.ka is not None else None
    eb = sv.entries(pb)[ch.kb] if ch.kb is not None else None
    if ea and eb and ea[1:] != eb[1:]:
        ch.notes.append(f"the two units' thresholds differ ({ea[1:]} vs {eb[1:]}); using {sv.pid_label(pa)}'s")
    ch.c, ch.b, ch.a = (ea or eb)[1:]
    if not (ch.c < ch.b < ch.a):
        raise SupportError(f"thresholds {ch.c}/{ch.b}/{ch.a} are not strictly increasing, rank is ambiguous; refusing")
    ch.new = parse_state(state, (ch.c, ch.b, ch.a))
    ch.old = {p: sv.counter(p, k) for p, k in ch.sides()}

    # try it on the in-memory counters, read the resulting rank totals, then put everything back
    for p, k in ch.sides():
        sv.set_counter(p, k, ch.new)
    try:
        ch.sums = {p: sv.level_sum(p) for p in (pa, pb)}
    finally:
        for p, k in ch.sides():
            sv.set_counter(p, k, ch.old[p])
    for p, s_ in ch.sums.items():
        if s_ > MAX_SUM:
            ch.problems.append(f"{sv.pid_label(p)} would have {s_} support levels (the game's limit is {MAX_SUM})")
    if state.strip().lower().startswith("pending-") and any(s_ >= MAX_SUM for s_ in ch.sums.values()):
        who = ", ".join(f"{sv.pid_label(p)} would have {s_}" for p, s_ in ch.sums.items() if s_ >= MAX_SUM)
        ch.problems.append(f"conversation would not be offered: both units need fewer than {MAX_SUM} rank levels, and a waiting "
                           f"{state.strip()[-1].upper()} conversation already counts the levels below it ({who} of {MAX_SUM})")
    need = chapter_points(ch.new, ch.c, ch.b, ch.a)
    if need > sv.chapters_done:
        ch.problems.append(f"{ch.new} points need {need} chapters with both units deployed (the other {ch.new - need} points come from "
                           f"conversations), but only {sv.chapters_done} chapters are complete in this slot (chapter {sv.chapter}); "
                           f"that cannot happen in normal play")
    return ch


def apply_change(sv, ch):
    for p, k in ch.sides():
        sv.set_counter(p, k, ch.new)


def describe_change(sv, ch):
    old = "/".join(str(ch.old.get(p, "-")) for p in (ch.pa, ch.pb))
    new = "/".join(str(ch.new) if p in ch.old else "-" for p in (ch.pa, ch.pb))
    pend = pending(ch.new, ch.c, ch.b, ch.a)
    return (f"{sv.pid_label(ch.pa)} - {sv.pid_label(ch.pb)}: points {old} -> {new}   rank {'-CBA'[level(ch.new, ch.c, ch.b, ch.a)]}"
            + (f", conversation {pend} waiting" if pend else ""))


# --- writing -----------------------------------------------------------------------------------------------------
def recompute_crc(raw, base, size):
    """Recompute the slot CRC in `raw` (a bytearray). Returns the offsets rewritten (empty for type-1 slots, whose CRC the game ignores)."""
    info = gci.slot_info(bytes(raw[gci.GCI_HDR:]), base, size)
    if not info["hdr_ok"] or info["type"] == 1:
        return []
    start = gci.GCI_HDR + base
    body = bytes(raw[start + gci.CRC_START:start + info["size_field"]])
    struct.pack_into(">I", raw, start + 0x50, zlib.crc32(body) & 0xFFFFFFFF)
    return list(range(start + 0x50, start + 0x54))


class Session:
    """A save open for editing: the untouched original, the working copy, and which bytes/slots were changed."""

    def __init__(self, raw):
        self.orig = bytes(raw)
        self.raw = bytearray(raw)
        self.dirty = set()          # slot bases that have edits
        self.edits = []             # human-readable log, oldest first
        self.touched = set()        # absolute file offsets we intentionally changed (counters)

    def view(self, slot_arg=None, names=None, table=None):
        return Save(self.raw, slot_arg, share=True, names=names, table=table)

    def apply(self, sv, ch):
        apply_change(sv, ch)
        self.dirty.add(sv.base)
        self.touched |= {sv.rec[p] + COUNTER_OFF + k for p, k in ch.sides()}
        self.edits.append(f"slot {sv.base:#x}: " + describe_change(sv, ch))

    def commit(self, sv, edit):
        """Apply any edit that lists plain byte writes (gold, convoy, ...): edit.writes = [(absolute offset, bytes)], edit.text."""
        for off, data in edit.writes:
            self.raw[off:off + len(data)] = data
            self.touched |= set(range(off, off + len(data)))
        self.dirty.add(sv.base)
        self.edits.append(f"slot {sv.base:#x}: {edit.text}")

    def commit_system(self, edit):
        """Apply an edit to data every slot shares (edit.bases = the slots it writes into)."""
        for off, data in edit.writes:
            self.raw[off:off + len(data)] = data
            self.touched |= set(range(off, off + len(data)))
        self.dirty |= set(edit.bases)
        self.edits.append(edit.text)

    def revert(self):
        self.raw[:] = self.orig
        self.dirty.clear()
        self.touched.clear()
        self.edits.clear()

    @property
    def modified(self):
        return bytes(self.raw) != self.orig

    def write(self, dst):
        """Write a new file (never the one that was opened), with CRCs fixed and the result re-read and verified."""
        out = bytearray(self.raw)
        crc_offs = set()
        sizes = dict(gci.SLOTS)
        for base in sorted(self.dirty):
            crc_offs |= set(recompute_crc(out, base, sizes[base]))
        dst = Path(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(out)
        back = dst.read_bytes()
        changed = {i for i, (x, y) in enumerate(zip(self.orig, back)) if x != y}
        stray = changed - self.touched - crc_offs
        bad_crc = [f"{b:#x}" for b in sorted(self.dirty)
                   if gci.slot_info(back[gci.GCI_HDR:], b, sizes[b])["status"].startswith("INVALID")]
        return dict(path=str(dst), bytes_changed=len(changed), stray=sorted(stray)[:5], bad_crc=bad_crc,
                    ok=not stray and not bad_crc and len(back) == len(self.orig))


# --- command line -------------------------------------------------------------------------------------------------
def read_input(path):
    try:
        return Path(path).read_bytes()
    except OSError as e:
        raise SystemExit(f"cannot read {path}: {e.strerror}")


def open_save(raw, slot):
    try:
        return Save(raw, slot)
    except SupportError as e:
        raise SystemExit(str(e))


def cmd_list(path, *rest):
    slot = next((a for a in rest if not a.startswith("--")), None)
    sv = open_save(read_input(path), slot)
    show_all = "--all" in rest
    variants = load_variants(sv)
    print(f"slot {sv.base:#x} (chapter {sv.chapter}, {sv.chapters_done} chapters complete): supports between units present in this slot")
    print(f"  rules: +1 point per chapter both are deployed; rank when points > threshold; conversation waiting when points == threshold;")
    print(f"         offered only if both units' rank totals (C=1 B=2 A=3) are < {MAX_SUM}")
    for pa, ka, pb, kb in pairs(sv):
        na, nb = sv.counter(pa, ka), sv.counter(pb, kb)
        c, b, a = sv.entries(pa)[ka][1:]
        if not (na or nb) and not show_all:
            continue
        pend = pending(na, c, b, a)
        lv = "-CBA"[level(na, c, b, a)]
        avail = ""
        if pend:
            ok = sv.level_sum(pa) < MAX_SUM and sv.level_sum(pb) < MAX_SUM
            avail = f"  conversation {pend} waiting, " + ("AVAILABLE" if ok else
                    f"blocked (rank totals {sv.pid_label(pa)} {sv.level_sum(pa)}, {sv.pid_label(pb)} {sv.level_sum(pb)}, need < {MAX_SUM})")
        vr = variant_for(sv, variants, pa, pb, pend)
        if vr:
            avail += f"  [plays version {vr[0]}]"
        if not pend and lv != "A":
            fl = [sv.pid_label(p) for p in (pa, pb) if sv.level_sum(p) >= MAX_SUM]
            if fl:
                avail = f"  cannot grow: {' and '.join(fl)} at {MAX_SUM} of {MAX_SUM} rank levels"
        flag = "  !! counters differ" if na != nb else ""
        if max(chapter_points(na, c, b, a), chapter_points(nb, c, b, a)) > sv.chapters_done:
            flag += f"  !! needs more than the {sv.chapters_done} chapters completed"
        print(f"  {sv.pid_label(pa):10s} - {sv.pid_label(pb):10s} rank {lv}  points {na:2d} (C>{c} B>{b} A>{a}){avail}{flag}")
    # entries the game's tables define on one side only (the partner has no matching slot)
    for pa in sorted(sv.rec):
        for ka, (partner, c, b, a) in enumerate(sv.entries(pa)):
            pb = sv.pid_of(partner)
            if pb in sv.rec and sv.slot_of(pb, pa) is None and (sv.counter(pa, ka) or show_all):
                print(f"  {sv.pid_label(pa):10s} -> {sv.pid_label(pb):10s} (one-sided: {sv.pid_label(pb)} has no slot for {sv.pid_label(pa)}) "
                      f"points {sv.counter(pa, ka):2d} (C>{c} B>{b} A>{a})")


def cmd_set(path, out, slot, unit, partner, state, *flags):
    force = "--force" in flags
    src, dst = Path(path), Path(out)
    if dst.resolve() == src.resolve():
        raise SystemExit("refusing to overwrite the input file; give a different OUT path")
    sess = Session(read_input(src))
    try:
        sv = sess.view(slot)
        ch = plan_change(sv, sv.resolve(unit), sv.resolve(partner), state)
    except SupportError as e:
        raise SystemExit(str(e))
    for n in ch.notes:
        print("note:", n)
    if ch.problems and not force:
        raise SystemExit("not written:\n  " + "\n  ".join(ch.problems) +
                         "\n(lower another support first, or pass --force to write it anyway)")
    for pr in ch.problems:
        print("warning (--force):", pr)
    sess.apply(sv, ch)
    if gci.slot_info(sess.orig[gci.GCI_HDR:], sv.base, sv.size)["type"] == 1:
        print("note: slot type 1 (CRC check skipped by the game); CRC left unchanged")
    rep = sess.write(dst)
    chk = open_save(dst.read_bytes(), slot)
    ok = all(chk.counter(p, k) == ch.new for p, k in ch.sides())
    print(describe_change(sv, ch))
    print(f"rank totals now: " + ", ".join(f"{sv.pid_label(p)} {s}" for p, s in ch.sums.items()))
    st2 = gci.slot_info(dst.read_bytes()[gci.GCI_HDR:], sv.base, sv.size)
    print(f"verify: counters re-read {'OK' if ok else 'MISMATCH'}; slot CRC {st2['status']}; "
          f"bytes changed {rep['bytes_changed']} ({'only the expected ones' if not rep['stray'] else 'UNEXPECTED: ' + str(rep['stray'])})")
    print(f"wrote {dst}")
    if not ok or not rep["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help", "help"):
        print(__doc__)
        sys.exit(0)
    cmd, args = sys.argv[1], sys.argv[2:]
    {"list": cmd_list, "set": cmd_set}[cmd](*args)
