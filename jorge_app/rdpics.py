"""Radiant Dawn's pictures for the window (tools/rd_assets.py), as Tk images."""
import tkinter as tk

from . import model  # noqa: F401  (puts tools/ on sys.path)
import rd_assets  # noqa: E402


class RDPics:
    def __init__(self, master, tables):
        self.master, self.assets = master, rd_assets.Assets(tables)
        self.order = list(tables.item_info)                    # the item picker asks by position in this list
        self._made = {}

    def _photo(self, key, make):
        if key not in self._made:
            try:
                im = make()
                self._made[key] = tk.PhotoImage(master=self.master, data=im.png()) if im else None
            except Exception:                                  # a picture must never break the window
                self._made[key] = None
        return self._made[key] or ""

    def item_named(self, internal):
        return self._photo(("item", internal), lambda: self.assets.item_icon(internal))

    def item(self, index):
        return self.item_named(self.order[index]) if 0 <= index < len(self.order) else ""

    def skill(self, internal, size=24):
        return self._photo(("skill", internal, size), lambda: (lambda im: im and im.resized(size, size))(self.assets.skill_icon(internal)))

    def portrait(self, person, size=64):
        def make():
            im = self.assets.portrait(person)
            return im if not im or size == 64 else im.resized(size, size)
        return self._photo(("portrait", person, size), make)
