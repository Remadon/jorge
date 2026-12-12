"""Pictures for the window: item and skill icons, portraits, and Jorge himself, all decoded from the user's own game files and kept in memory."""
import tkinter as tk

from . import model  # noqa: F401  (puts tools/ on sys.path)
import assets as A  # noqa: E402


class Pics:
    def __init__(self, master, game):
        self.master, self.game = master, game
        self.assets = A.Assets(game.source.read)
        self._ph = {}

    def _photo(self, key, make):
        if key not in self._ph:
            try:
                im = make()
                self._ph[key] = tk.PhotoImage(master=self.master, data=im.png()) if im else None
            except Exception:      # a picture must never break the window
                self._ph[key] = None
        return self._ph[key]

    def item(self, item_index):
        """24x24 icon of the item at 0-based index `item_index`, or None."""
        return self._photo(("item", item_index), lambda: self.assets.item_icon(item_index))

    def skill(self, k, size=24):
        info = self.game.skill_info[k] if self.game.skill_info else None
        if not info or not info["icon"]:
            return None
        return self._photo(("skill", k, size), lambda: (lambda im: im and im.resized(size, size))(self.assets.skill_icon(k, info["icon"])))

    def portrait(self, pid, size=64, grey=False):
        """Portrait of a person (1-based id) at size x size (64 is the game's own size; 128 is an exact 2x); `grey` for units that
        have had their turn."""
        def make():
            im = self.assets.portrait(pid)
            if im and size != 64:
                im = im.resized(size, size)
            return im and (im.greyed() if grey else im)
        return self._photo(("portrait", pid, size, grey), make)

    def jorge(self, height=240):
        """Jorge the blacksmith (the game's ANTIQUE face), scaled to `height` pixels tall."""
        def make():
            im = self.assets.large_portrait("ANTIQUE")
            return im and im.resized(round(im.width * height / im.height), height)
        return self._photo(("jorge", height), make)
