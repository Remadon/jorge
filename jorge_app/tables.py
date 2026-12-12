"""Behaviour shared by every table in the window: click a column heading to sort, double-click a row (and only a row) to act on it."""
import re
from tkinter import font as tkfont, ttk

ARROW_UP, ARROW_DOWN = " ▲", " ▼"
RANKS = {"-": 0, "C": 1, "B": 2, "A": 3, "S": 4}


def cell_key(text):
    """Sort key for one cell. Cells that start with a number compare as numbers ('3 / 46', '123,491', '35 (+1)', '9 · 13 · 29',
    '22h 03m', '0x16000'); everything else compares as text, ignoring case, after the numbers."""
    t = text.strip()
    if re.fullmatch(r"0x[0-9a-fA-F]+", t):
        return (0, (int(t, 16),), "")
    if re.match(r"[+-]?\d", t):
        plain = re.sub(r"(?<=\d),(?=\d{3})", "", t)
        return (0, tuple(int(n) for n in re.findall(r"[+-]?\d+", plain)), t.casefold())
    return (1, (), t.casefold())


def rank_key(text):
    """Support ranks in their real order: none, C, B, A."""
    return RANKS.get(text.strip(), -1)


class Sortable:
    """Heading clicks cycle ascending -> descending -> the order the table was filled in. Blank cells stay at the bottom either way.
    In a table with groups (the forge list) rows are sorted inside their group. Call refilled() after rebuilding the rows."""

    def __init__(self, tree, keys=None):
        self.tree, self.keys = tree, keys or {}
        self.column, self.reverse, self.natural = None, False, {}
        shown = (["#0"] if "tree" in str(tree.cget("show")) else []) + [str(c) for c in tree.cget("columns")]
        self.titles = {c: str(tree.heading(c, "text")) for c in shown}
        font = tkfont.Font(root=tree, font=ttk.Style(tree).lookup("Treeview.Heading", "font") or "TkHeadingFont")
        for c in shown:
            tree.heading(c, command=lambda col=c: self.click(col))
            room = font.measure(self.titles[c] + ARROW_UP) + 16                  # a narrow column must still show the sort arrow
            if int(tree.column(c, "width")) < room:
                tree.column(c, width=room)

    def click(self, column):
        if self.column is None:
            self.natural = self._snapshot()
        if column != self.column:
            self.column, self.reverse = column, False
        elif not self.reverse:
            self.reverse = True
        else:
            self.column, self.reverse = None, False
        self._arrange()
        chosen = self.tree.selection()
        if chosen:
            self.tree.see(chosen[0])

    def refilled(self):
        """The rows were rebuilt: remember their new natural order and put the chosen sort back on."""
        self.natural = self._snapshot()
        if self.column is not None:
            self._arrange()

    def _snapshot(self, parent=""):
        kids = list(self.tree.get_children(parent))
        out = {parent: kids}
        for k in kids:
            if self.tree.get_children(k):
                out.update(self._snapshot(k))
        return out

    def _cell(self, item):
        return str(self.tree.item(item, "text") if self.column == "#0" else self.tree.set(item, self.column))

    def _arrange(self):
        for parent, kids in self.natural.items():
            kids = [k for k in kids if self.tree.exists(k)]
            if self.column is not None:
                key = self.keys.get(self.column, cell_key)
                filled = [k for k in kids if self._cell(k).strip()]
                filled.sort(key=lambda k: key(self._cell(k)), reverse=self.reverse)
                kids = filled + [k for k in kids if not self._cell(k).strip()]
            for position, k in enumerate(kids):
                self.tree.move(k, parent, position)
        for c, title in self.titles.items():
            arrow = (ARROW_DOWN if self.reverse else ARROW_UP) if c == self.column else ""
            self.tree.heading(c, text=title + arrow)


def sortable(tree, keys=None):
    """Give `tree` sorting headings; the helper is kept on the widget as tree.sorter."""
    tree.sorter = Sortable(tree, keys)
    return tree.sorter


def on_row_double_click(tree, action):
    """Run action() when a row is double-clicked. A double click on a heading, a column edge or empty space does nothing."""

    def handler(event):
        if tree.identify_region(event.x, event.y) in ("tree", "cell") and tree.identify_row(event.y):
            action()

    tree.bind("<Double-1>", handler)
