#!/usr/bin/env python3
"""Radiant Dawn's pictures, decoded on demand from the user's own game files and kept in memory only.

`window/icon.cms` holds two sheets: 768x288 of 24x24 icons, where an item's picture is number 128 + the u16 at the start of its
record's numbers, and 1024x96 of 32x32 skill emblems, in the order of the game's skill list (record byte +31, counted from 1).
`Face/NAME.cms` (the FID_ name of the person record) is a TPL whose 64x64 image is the finished portrait.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tpl  # noqa: E402

ITEM_FIRST = 128


class Assets:
    def __init__(self, tables):
        self.tables = tables
        self._sheets, self._faces = None, {}

    def _sheet(self, number):
        if self._sheets is None:
            data = self.tables.read_picture("window/icon.cms")
            try:
                self._sheets = tpl.decode_file(data) if data else []
            except (tpl.TplError, struct.error, IndexError, KeyError):
                self._sheets = []
        return self._sheets[number] if len(self._sheets) > number else None

    def _cut(self, sheet, index, cell):
        im = self._sheet(sheet)
        if im is None or index < 0:
            return None
        columns = im.width // cell
        column, row = index % columns, index // columns
        return im.cropped(column * cell, row * cell, cell, cell) if (row + 1) * cell <= im.height else None

    def item_icon(self, internal):
        info = self.tables.item_info.get(internal)
        return self._cut(0, ITEM_FIRST + info["icon"], 24) if info else None

    def skill_icon(self, internal):
        info = self.tables.skill_info.get(internal)
        return self._cut(1, info["order"] - 1, 32) if info and info["order"] else None

    def portrait(self, person):
        """The 64x64 portrait of a character (internal name), or None."""
        if person not in self._faces:
            info, im = self.tables.persons.get(person), None
            data = self.tables.read_picture(f"Face/{info['face']}.cms") if info and info["face"] else None
            if data:
                try:
                    got = tpl.decode_file(data, pick=lambda d: (d["width"], d["height"]) == (64, 64))
                except (tpl.TplError, struct.error, IndexError, KeyError):
                    got = []
                im = got[-1] if got else None
            self._faces[person] = im
        return self._faces[person]
