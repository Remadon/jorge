#!/usr/bin/env python3
"""Pictures from the user's own game files, decoded on demand and kept in memory only (Jorge never ships or saves game art).

  Assets(read)                  `read(path) -> bytes | None` gives the game files (gci.game_file)
  .item_icon(item_index)        24x24 icon of an item (item_index = 0-based position in the item table)
  .skill_icon(skill_index)      32x32 skill emblem
  .portrait(person_id)          64x64 portrait of a person (pid is 1-based)
  .large_portrait(face_name)    the big talk-scene portrait with eyes and mouth put back in (e.g. "ANTIQUE" = Jorge the blacksmith)

Findings: `window/icon.tpl` holds two sheets, 768x216 of 24x24 item/status icons (an item's icon is slot 96 + the byte at item record +73) and
1024x96 of 32x32 skill emblems. `Face/NAME.cms` is an LZ10-compressed TPL: image 0 is the bust (192x128), the last (64x64) a finished portrait;
`Face/L_NAME.cms` is the large version: image 0 232x296 with blank eye/mouth areas, then 6 mouth pieces (24x32), then 6 eye pieces (16x16).
`Face/facedata.bin` places them: a 32-byte record holds the pointer (minus 0x20) to the file's name string, then the left eye, right eye and mouth
positions as u16 pairs. A person's face is the FID_ string at person record +16.
"""
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tpl  # noqa: E402

ITEM_BASE, ITEM_SIZE, ITEM_ICON_BYTE, ITEM_ICON_FIRST = 0x9CB4, 96, 73, 96
PERSON_BASE, PERSON_SIZE = 0x2C, 84


class Assets:
    def __init__(self, read):
        self.read = read
        self._tpl, self._cache = {}, {}
        self.fe = read("FE8Data.bin") or b""

    def images(self, path):
        if path not in self._tpl:
            data = self.read(path)
            try:
                self._tpl[path] = tpl.decode_file(data) if data else []
            except (tpl.TplError, struct.error, IndexError, KeyError):
                self._tpl[path] = []
        return self._tpl[path]

    def _sheet_icon(self, sheet, index, cell, columns):
        key = ("icon", sheet, index)
        if key not in self._cache:
            imgs = self.images("window/icon.tpl")
            im = imgs[sheet] if len(imgs) > sheet else None
            c, r = index % columns, index // columns
            ok = im is not None and (r + 1) * cell <= im.height and index >= 0
            self._cache[key] = im.cropped(c * cell, r * cell, cell, cell) if ok else None
        return self._cache[key]

    def item_icon(self, item_index):
        o = ITEM_BASE + ITEM_SIZE * item_index + ITEM_ICON_BYTE
        if not 0 <= item_index < 189 or o >= len(self.fe):
            return None
        return self._sheet_icon(0, ITEM_ICON_FIRST + self.fe[o], 24, 32)

    def skill_icon(self, skill_index, icon_byte=None):
        """Skill emblem; `icon_byte` = the skill record's own icon number (see load_skills)."""
        return self._sheet_icon(1, skill_index if icon_byte is None else icon_byte, 32, 32)

    # --- faces ---------------------------------------------------------------------------------------------------------------------
    def _cstr(self, ptr):
        o = ptr + 0x20
        e = self.fe.find(b"\0", o) if 0 <= o < len(self.fe) else -1
        return self.fe[o:e].decode("latin1") if e > o and e - o < 40 else ""

    def face_name(self, pid):
        """FACE name (file stem) for a 1-based person id, e.g. 'IKE', 'IKEs'."""
        o = PERSON_BASE + PERSON_SIZE * (pid - 1) + 16
        if not 1 <= pid <= 340 or o + 4 > len(self.fe):
            return None
        s = self._cstr(struct.unpack_from(">I", self.fe, o)[0])
        return s.split("FID_", 1)[-1] or None

    def portrait(self, pid):
        key = ("portrait", pid)
        if key not in self._cache:
            name, im = self.face_name(pid), None
            data = self.read(f"Face/{name}.cms") if name else None
            if data:
                try:
                    got = tpl.decode_file(data, pick=lambda d: (d["width"], d["height"]) == (64, 64))
                except (tpl.TplError, struct.error, IndexError, KeyError):
                    got = []
                im = got[-1] if got else None
            self._cache[key] = im
        return self._cache[key]

    def _face_positions(self):
        if "facepos" not in self._cache:
            b = self.read("Face/facedata.bin") or b""
            names = {m.start() - 0x20: m.group()[:-4].decode() for m in re.finditer(rb"[A-Za-z0-9_]+\.cms(?=\0)", b)}
            pos = {}
            for i in range(0x10, len(b) - 0x10, 4):
                v = struct.unpack_from(">I", b, i)[0]
                if v in names and names[v] not in pos:
                    pos[names[v]] = struct.unpack_from(">6H", b, i + 4)
            self._cache["facepos"] = pos
        return self._cache["facepos"]

    def large_portrait(self, face_name, mouth=2, eyes=3):
        """The big portrait of `face_name` ('ANTIQUE', 'IKE', ...) with eye and mouth pieces in place, or None when the game has no large one."""
        key = ("large", face_name, mouth, eyes)
        if key not in self._cache:
            imgs, pos, out = self.images(f"Face/L_{face_name}.cms"), self._face_positions().get(f"L_{face_name}"), None
            if len(imgs) >= 13 and pos and imgs[0].width > 64:
                lx, ly, rx, ry, mx, my = pos
                out = imgs[0].pasted(imgs[1 + mouth], mx, my)
                out = out.pasted(imgs[7 + eyes], lx, ly).pasted(imgs[7 + eyes], rx, ry, mirror=True)
            self._cache[key] = out
        return self._cache[key]
