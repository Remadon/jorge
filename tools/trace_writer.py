#!/usr/bin/env python3
"""Static trace of a save-stream writer function in work/disasm/text1.s.

Annotates each call to a stream primitive with the instruction that produced its data argument,
keeps branches/labels visible so loops can be read, and prints other calls inline.

  trace_writer.py START [END]         (hex addresses; END defaults to the first blr after START that is
                                       not inside an earlier forward branch)
"""
import re
import sys
from pathlib import Path

PRIMS = {
    0x8017a38c: ("TAG4", "r4"), 0x8017a3e0: ("FILL n=r4 val=r5", "r4"), 0x8017a430: ("MEMCPY n=r4 src=r5", "r5"),
    0x8017a480: ("COPY2 n=r4 src=r5", "r5"), 0x8017a4cc: ("U64 hi=r5 lo=r6", "r5"),
    0x8017a574: ("U32", "r4"), 0x8017a5c4: ("U16", "r4"), 0x8017a5ec: ("U8", "r4"),
}
ASM = Path(__file__).resolve().parent.parent / "work" / "disasm" / "text1.s"


def load_rows():
    rows = []
    for line in ASM.read_text().split("\n"):
        if line.strip():
            a, rest = line.split(":\t", 1)
            rows.append((int(a, 16), " ".join(rest.split("\t")[-1].split())))
    return rows


def main():
    start = int(sys.argv[1], 16)
    rows = load_rows()
    idx = {a: i for i, (a, _) in enumerate(rows)}
    end = int(sys.argv[2], 16) if len(sys.argv) > 2 else None
    i = idx[start]
    maxfwd = start
    out = []
    targets = set()
    # first pass: find branch targets within range for labels
    j = i
    while True:
        a, t = rows[j]
        m = re.match(r"(b|beq|bne|blt|bge|ble|bgt|bdnz|beq-|bne-|blt-|bge-|ble-|bgt-|bdnz\+|beq\+|bne\+|blt\+|bge\+|ble\+|bgt\+)\s+0x([0-9a-f]+)", t)
        if m:
            tgt = int(m.group(2), 16)
            targets.add(tgt)
            maxfwd = max(maxfwd, tgt)
        if (end and a >= end) or (not end and t == "blr" and a >= maxfwd):
            break
        j += 1
    last = {}
    for k in range(i, j + 1):
        a, t = rows[k]
        if a in targets:
            out.append(f"{a:08x}:   <label>")
        m = re.match(r"(\w+)\s+(r\d+),(.*)", t)
        if m and m.group(1) in ("lbz", "lhz", "lwz", "lha", "li", "mr", "addi", "lis", "ori", "rlwinm", "srwi", "extsb", "lbzx", "lhzx", "lwzx", "clrlwi", "add", "subf", "or"):
            last[m.group(2)] = (a, t)
        m = re.match(r"bl\s+0x([0-9a-f]+)", t)
        if m:
            tgt = int(m.group(1), 16)
            if tgt in PRIMS:
                name, reg = PRIMS[tgt]
                src = last.get(reg, (0, "?"))[1]
                extra = ""
                if name.startswith(("MEMCPY", "FILL", "COPY2")):
                    extra = f"   [n: {last.get('r4', (0, '?'))[1]}]"
                out.append(f"{a:08x}:   {name:20s} <- {src}{extra}")
            else:
                out.append(f"{a:08x}:   CALL {tgt:#010x}   (r3: {last.get('r3', (0, '?'))[1]}; r4: {last.get('r4', (0, '?'))[1]})")
            last.clear()
        elif re.match(r"(b|beq|bne|blt|bge|ble|bgt|bdnz)[-+]?\s", t):
            out.append(f"{a:08x}:   {t}")
        elif t == "blr":
            out.append(f"{a:08x}:   RETURN")
    print("\n".join(out))


if __name__ == "__main__":
    main()
