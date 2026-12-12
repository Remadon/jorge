#!/usr/bin/env python3
"""Minimal GameCube DOL reader: section table, virt<->file mapping, raw dumps.

Usage:
  dol.py info  MAIN.DOL
  dol.py dump  MAIN.DOL OUTDIR     # one .bin per section named by index/addr
"""
import struct
import sys
from pathlib import Path

TEXT_N, DATA_N = 7, 11


class Dol:
    def __init__(self, path):
        self.path = Path(path)
        self.raw = self.path.read_bytes()
        h = struct.unpack(">18I", self.raw[:0x48])
        offs, addrs, sizes = h[0:18], None, None
        raw = self.raw
        offs = struct.unpack(">18I", raw[0x00:0x48])
        addrs = struct.unpack(">18I", raw[0x48:0x90])
        sizes = struct.unpack(">18I", raw[0x90:0xD8])
        self.bss_addr, self.bss_size, self.entry = struct.unpack(">3I", raw[0xD8:0xE4])
        self.sections = []  # (kind, idx, file_off, addr, size)
        for i in range(18):
            if sizes[i]:
                kind = "text" if i < TEXT_N else "data"
                self.sections.append((kind, i if i < TEXT_N else i - TEXT_N, offs[i], addrs[i], sizes[i]))

    def v2f(self, addr):
        for kind, idx, off, a, sz in self.sections:
            if a <= addr < a + sz:
                return off + (addr - a)
        return None

    def read(self, addr, n):
        out = bytearray()
        while n:
            for kind, idx, off, a, sz in self.sections:
                if a <= addr < a + sz:
                    take = min(n, a + sz - addr)
                    out += self.raw[off + addr - a: off + addr - a + take]
                    addr += take
                    n -= take
                    break
            else:
                raise ValueError(f"address {addr:#x} not in any section")
        return bytes(out)

    def u32(self, addr):
        return struct.unpack(">I", self.read(addr, 4))[0]


def main():
    cmd, path = sys.argv[1], sys.argv[2]
    d = Dol(path)
    if cmd == "info":
        print(f"entry {d.entry:#010x}   bss {d.bss_addr:#010x}..{d.bss_addr + d.bss_size:#010x} ({d.bss_size:#x})")
        for kind, idx, off, a, sz in d.sections:
            print(f"{kind}{idx}  file {off:#08x}  vaddr {a:#010x}..{a + sz:#010x}  size {sz:#08x}")
    elif cmd == "dump":
        out = Path(sys.argv[3])
        out.mkdir(parents=True, exist_ok=True)
        for kind, idx, off, a, sz in d.sections:
            (out / f"{kind}{idx}_{a:08x}.bin").write_bytes(d.raw[off:off + sz])
        print("dumped", len(d.sections), "sections to", out)


if __name__ == "__main__":
    main()
