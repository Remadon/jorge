#!/usr/bin/env python3
"""Disassembler for Fire Emblem: Path of Radiance event scripts (.cmb, e.g. disc/files/Scripts/startup.cmb).

Format (from StanHash's FE9 notes on feuniverse, checked against startup.cmb): little-endian header, `+0x24` string pool offset,
`+0x28` zero-terminated array of SceneInfo offsets. SceneInfo: +0 ident string, +4 code, +8 parent, +0xC kind, +0xD args, +0xE params,
+0x10 index, +0x12 variable count. Code is a stack machine: one opcode byte plus a fixed-size BIG-endian operand. Only `call.ext` reaches the
game: its operand is the pool offset of the function name plus an argument count. Names are Shift-JIS.

  cmb.py list FILE.cmb                       scenes (index, name, kind, args, code size)
  cmb.py dis  FILE.cmb SCENE [SCENE...]      disassemble scenes by index or name
  cmb.py find FILE.cmb TEXT                  scenes whose code mentions TEXT (strings, calls)
"""
import struct
import sys
from pathlib import Path

# opcode -> (mnemonic, operand bytes). 0x42+ exist only in FE10.
OPS = {
    0x00: ("nop", 0), 0x01: ("val", 1), 0x02: ("val", 2), 0x03: ("valx", 1), 0x04: ("valx", 2), 0x05: ("valy", 1), 0x06: ("valy", 2),
    0x07: ("ref", 1), 0x08: ("ref", 2), 0x09: ("refx", 1), 0x0A: ("refx", 2), 0x0B: ("refy", 1), 0x0C: ("refy", 2),
    0x0D: ("gval", 1), 0x0E: ("gval", 2), 0x0F: ("gvalx", 1), 0x10: ("gvalx", 2), 0x11: ("gvaly", 1), 0x12: ("gvaly", 2),
    0x13: ("gref", 1), 0x14: ("gref", 2), 0x15: ("grefx", 1), 0x16: ("grefx", 2), 0x17: ("grefy", 1), 0x18: ("grefy", 2),
    0x19: ("number", 1), 0x1A: ("number", 2), 0x1B: ("number", 4), 0x1C: ("string", 1), 0x1D: ("string", 2), 0x1E: ("string", 4),
    0x1F: ("deref", 0), 0x20: ("disc", 0), 0x21: ("store", 0), 0x22: ("add", 0), 0x23: ("sub", 0), 0x24: ("mul", 0), 0x25: ("div", 0),
    0x26: ("mod", 0), 0x27: ("neg", 0), 0x28: ("mvn", 0), 0x29: ("not", 0), 0x2A: ("orr", 0), 0x2B: ("and", 0), 0x2C: ("xor", 0),
    0x2D: ("lsl", 0), 0x2E: ("lsr", 0), 0x2F: ("eq", 0), 0x30: ("ne", 0), 0x31: ("lt?", 0), 0x32: ("le", 0), 0x33: ("gt?", 0), 0x34: ("ge?", 0),
    0x35: ("eqstr", 0), 0x36: ("nestr", 0), 0x37: ("call.loc", 1), 0x38: ("call.ext", 3), 0x39: ("ret", 0),
    0x3A: ("b", 2), 0x3B: ("by", 2), 0x3C: ("bky", 2), 0x3D: ("bn", 2), 0x3E: ("bkn", 2), 0x3F: ("yield", 0), 0x40: ("unknown", 4), 0x41: ("printf", 1),
}
SIGNED = {"b", "by", "bky", "bn", "bkn"}


class Cmb:
    def __init__(self, path=None, data=None):
        self.path = Path(path) if path else None
        self.b = data if data is not None else self.path.read_bytes()
        if self.b[:3] != b"cmb":
            raise ValueError("not a .cmb script")
        self.pool, self.arr = self.u32(0x24), self.u32(0x28)
        offs, o = [], self.arr
        while self.u32(o):
            offs.append(self.u32(o))
            o += 4
        self.scenes = []
        for i, so in enumerate(offs):
            end = offs[i + 1] if i + 1 < len(offs) else len(self.b)
            ident, code = self.u32(so), self.u32(so + 4)
            self.scenes.append(dict(index=i, at=so, name=self.cstr(ident) if ident else f"scene{i}", code=code, end=end,
                                    kind=self.b[so + 0xC], args=self.b[so + 0xD], params=self.b[so + 0xE], nvars=self.u16(so + 0x12)))

    def u32(self, o):
        return struct.unpack_from("<I", self.b, o)[0]

    def u16(self, o):
        return struct.unpack_from("<H", self.b, o)[0]

    def cstr(self, a):
        e = self.b.index(b"\0", a)
        return self.b[a:e].decode("cp932", "replace")

    def pstr(self, off):
        return self.cstr(self.pool + off)

    def scene(self, key):
        if str(key).isdigit():
            return self.scenes[int(key)]
        hits = [s for s in self.scenes if s["name"] == key]
        if not hits:
            raise KeyError(f"no scene named {key!r}")
        return hits[0]

    def disasm(self, sc):
        """Yield (address, mnemonic, operand text, raw operand) for a scene's code."""
        pc = sc["code"]
        while pc < sc["end"]:
            op = self.b[pc]
            if op not in OPS:
                yield pc, f".byte {op:#04x}", "", None
                pc += 1
                continue
            mn, n = OPS[op]
            raw = self.b[pc + 1:pc + 1 + n]
            val = int.from_bytes(raw, "big", signed=mn in SIGNED) if n else None
            text = ""
            if mn == "string":
                text = f'"{self.pstr(val)}"'
            elif mn == "call.ext":
                name = self.pstr(int.from_bytes(raw[:2], "big"))
                text = f"{name}({raw[2]} arg{'s' if raw[2] != 1 else ''})"
            elif mn in SIGNED:
                text = f"-> {pc + 1 + val:#06x}"
            elif mn == "call.loc":
                text = f"scene {val} ({self.scenes[val]['name'] if val < len(self.scenes) else '?'})"
            elif val is not None:
                text = str(val)
            yield pc, mn, text, val
            pc += 1 + n

    def mentions(self, sc, needle):
        return any(needle in t for _, _, t, _ in self.disasm(sc))


def support_variants(c, person_ids):
    """Support conversations that exist in more than one version, read from startup.cmb:
    {(frozenset({idA, idB}), 'A'): {rule, versions: {'a': [message keys], 'b': [...]}}}.
    rule = ('chapter', n): version a while BMGetChapter() <= n, else b;  ('alive', ID): version a while that unit is alive, else b.
    `person_ids` = the set of internal person names, used to split names like MYELL_JILL_MIST_A_a_1."""
    import re
    out = {}
    for sc in c.scenes:
        ops = list(c.disasm(sc))
        msgs = [t.strip('"') for _, m, t, _ in ops if m == "string" and t.startswith('"MYELL_')]
        if not msgs:
            continue
        rule = None
        for i, (_, m, t, _v) in enumerate(ops):
            if m == "le" and i >= 2 and ops[i - 2][2].startswith("BMGetChapter") and ops[i - 1][1] == "number":
                rule = ("chapter", int(ops[i - 1][2]))
            if m == "call.loc" and "UnitCheckLiveByPID" in t and i >= 1 and ops[i - 1][1] == "string":
                rule = ("alive", ops[i - 1][2].strip('"').replace("PID_", ""))
        for key in msgs:
            mt = re.match(r"MYELL_(.+)_([ABC])_([ab])(?:_(\d))?$", key)
            if not mt:
                continue
            names, rank, ver = mt.group(1), mt.group(2), mt.group(3)
            pair = next((frozenset((names[:i], names[i + 1:])) for i in range(len(names))
                        if names[i] == "_" and names[:i] in person_ids and names[i + 1:] in person_ids), None)
            if pair is None:
                continue
            ent = out.setdefault((pair, rank), dict(rule=rule, versions={}, scene=sc["index"]))
            ent["versions"].setdefault(ver, []).append(key)
    return out


def which_version(ent, chapter, alive):
    """'a' or 'b' for a support_variants() entry. `alive(id)` -> bool for the 'alive' rule."""
    kind, arg = ent["rule"]
    return "a" if (chapter <= arg if kind == "chapter" else alive(arg)) else "b"


def describe_variant(ent, chapter, alive, name_of=lambda x: x.title()):
    """One sentence for the UI: what versions exist, what decides, which plays in this save."""
    kind, arg = ent["rule"]
    v = which_version(ent, chapter, alive)
    parts = len(ent["versions"]["a"])
    scenes = f" ({parts} scenes with a fade between)" if parts > 1 else ""
    rule = (f"version a while the chapter number is {arg} or lower, version b after" if kind == "chapter"
            else f"version a while {name_of(arg)} is alive, version b otherwise")
    return v, f"This conversation has two versions: {rule}. In this save the game plays version {v}{scenes}."


def main():
    if len(sys.argv) < 3 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, cmb = sys.argv[1], Cmb(sys.argv[2])
    if cmd == "list":
        for s in cmb.scenes:
            print(f"{s['index']:3d}  {s['name']:34s} kind {s['kind']} args {s['args']} vars {s['nvars']:2d}  code {s['end'] - s['code']:5d} bytes")
    elif cmd == "dis":
        for key in sys.argv[3:]:
            s = cmb.scene(key)
            print(f"=== scene {s['index']} {s['name']} (kind {s['kind']}, args {s['args']}, vars {s['nvars']}) code {s['code']:#x}..{s['end']:#x}")
            for pc, mn, text, _ in cmb.disasm(s):
                print(f"  {pc:#06x}  {mn:9s} {text}")
    elif cmd == "find":
        for s in cmb.scenes:
            if cmb.mentions(s, sys.argv[3]):
                print(f"{s['index']:3d}  {s['name']}")


if __name__ == "__main__":
    main()
