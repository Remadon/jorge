#!/usr/bin/env python3
"""Cross-reference finder for a GameCube DOL (PPC32).

Finds code that builds a target address via  lis rD,hi ; addi/ori rD,rD,lo
(register-tracked within a window) or via r2/r13 small-data-relative offsets,
and direct bl/b calls to a function.

Usage:
  xref.py MAIN.DOL strings [REGEX]         list strings (addr, text) matching REGEX
  xref.py MAIN.DOL addr 0x8027EAA2 [...]   code refs to these data addresses
  xref.py MAIN.DOL calls 0x80123456 [...]  bl/b callers of these functions
  xref.py MAIN.DOL str REGEX               strings matching REGEX + code refs to each
"""
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from dol import Dol  # noqa: E402


def sx16(v):
    return v - 0x10000 if v & 0x8000 else v


def text_words(d):
    for kind, idx, off, a, sz in d.sections:
        if kind == "text":
            blob = d.raw[off:off + sz]
            for i in range(0, sz - 3, 4):
                yield a + i, struct.unpack_from(">I", blob, i)[0]


def find_sda_bases(d):
    """r2/r13 are set in __start via lis/ori; scan text0 for the first lis r13/r2 pairs."""
    r2 = r13 = None
    regs = {}
    for addr, w in text_words(d):
        op = w >> 26
        rd, ra = (w >> 21) & 31, (w >> 16) & 31
        if op == 15 and ra == 0:  # lis
            regs[rd] = (w & 0xFFFF) << 16
        elif op == 24 and rd in regs and ra == rd:  # ori rA,rS,imm (rS=rd field, rA=ra field)
            pass
        if op == 24:  # ori: rS=bits21-25, rA=bits16-20
            rs, rA = (w >> 21) & 31, (w >> 16) & 31
            if rs in regs and rA in (2, 13):
                val = regs[rs] | (w & 0xFFFF)
                if rA == 13 and r13 is None:
                    r13 = val
                if rA == 2 and r2 is None:
                    r2 = val
        if r2 and r13:
            break
        if addr > 0x80003400:
            break
    return r2, r13


def scan_refs(d, targets, window=12):
    """Yield (code_addr, kind, target) for lis+addi/ori(+load/store) address builds."""
    targets = set(targets)
    lis = {}  # reg -> (hi, instr_addr)
    prev = 0
    r2, r13 = find_sda_bases(d)
    for addr, w in text_words(d):
        op = w >> 26
        rd, ra = (w >> 21) & 31, (w >> 16) & 31
        imm = w & 0xFFFF
        if addr != prev + 4:
            lis.clear()
        prev = addr
        # expire old
        for r in [r for r, (_, a) in lis.items() if addr - a > window * 4]:
            del lis[r]
        if op == 15 and ra == 0:  # lis rD,imm
            lis[rd] = (imm << 16, addr)
        elif op == 14 and ra in lis:  # addi rD,rA,imm  (rD=bits21-25, rA=bits16-20)
            t = (lis[ra][0] + sx16(imm)) & 0xFFFFFFFF
            if t in targets:
                yield addr, "lis+addi", t
            if rd != ra:
                pass
            else:
                lis[rd] = (t, addr)
        elif op == 24:  # ori rA,rS,imm
            rs, rA = (w >> 21) & 31, (w >> 16) & 31
            if rs in lis:
                t = lis[rs][0] | imm
                if t in targets:
                    yield addr, "lis+ori", t
        elif op in (32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55) and ra in lis:
            t = (lis[ra][0] + sx16(imm)) & 0xFFFFFFFF
            if t in targets:
                yield addr, "lis+mem", t
        # small data
        if op == 14 and ra in (2, 13):
            base = r2 if ra == 2 else r13
            if base is not None:
                t = (base + sx16(imm)) & 0xFFFFFFFF
                if t in targets:
                    yield addr, f"sda(r{ra})", t
        elif 32 <= op <= 55 and ra in (2, 13):
            base = r2 if ra == 2 else r13
            if base is not None:
                t = (base + sx16(imm)) & 0xFFFFFFFF
                if t in targets:
                    yield addr, f"sda(r{ra})mem", t


def scan_calls(d, targets):
    targets = set(targets)
    for addr, w in text_words(d):
        op = w >> 26
        if op == 18 and not (w & 2):  # b/bl relative
            li = w & 0x03FFFFFC
            if li & 0x02000000:
                li -= 0x04000000
            t = (addr + li) & 0xFFFFFFFF
            if t in targets:
                yield addr, "bl" if w & 1 else "b", t


def find_strings(d, rx, minlen=4):
    pat = re.compile(rx, re.I) if rx else None
    for kind, idx, off, a, sz in d.sections:
        blob = d.raw[off:off + sz]
        for m in re.finditer(rb"[\x20-\x7e\t\n]{%d,}" % minlen, blob):
            s = m.group().decode("ascii", "replace")
            if pat is None or pat.search(s):
                yield a + m.start(), s


def main():
    d = Dol(sys.argv[1])
    cmd = sys.argv[2]
    if cmd == "strings":
        for a, s in find_strings(d, sys.argv[3] if len(sys.argv) > 3 else None):
            print(f"{a:08x}  {s!r}")
    elif cmd == "addr":
        ts = [int(x, 0) for x in sys.argv[3:]]
        for a, k, t in scan_refs(d, ts):
            print(f"{a:08x}  {k:12s} -> {t:08x}")
    elif cmd == "calls":
        ts = [int(x, 0) for x in sys.argv[3:]]
        for a, k, t in scan_calls(d, ts):
            print(f"{a:08x}  {k:3s} -> {t:08x}")
    elif cmd == "str":
        strs = list(find_strings(d, sys.argv[3]))
        refs = {}
        for a, k, t in scan_refs(d, [a for a, _ in strs]):
            refs.setdefault(t, []).append((a, k))
        for a, s in strs:
            print(f"{a:08x}  {s!r}")
            for ca, k in refs.get(a, []):
                print(f"    <- {ca:08x} ({k})")
    elif cmd == "sda":
        r2, r13 = find_sda_bases(d)
        print(f"r2={r2:#010x} r13={r13:#010x}" if r2 and r13 else f"r2={r2} r13={r13}")


if __name__ == "__main__":
    main()
