"""The "Remove unit" dialog: take one unit out of the save, for spare copies of a character or to have the story make a fresh one."""
import tkinter as tk
from tkinter import ttk

from . import model
from .model import U, gci
import chapter as C  # noqa: E402  (tools/ is on sys.path via model)

SIDES = {0: "in your army", 1: "an enemy", 2: "in the green army", 3: "in the yellow army", 5: "on your bench", 6: "fallen",
         7: "set aside by the story"}
NOTE = ("Removing a unit has not been tried in game yet: save to a new file and test it on a copy of your card. "
        "\"Undo all changes\" takes it back until you save.")


def facts(game, sv, key, battle):
    """What the dialog says about the unit: (heading, [lines], checkbox texts and their starting ticks)."""
    d = model.unit_details(game, sv, key)
    record = U.unit_bytes(sv, key)
    army = record[4]
    name = game.names["person"][sv.person(key) - 1]
    person = game.names["person_id"][sv.person(key) - 1]
    others = U.copies_of(sv, key)
    yours_left = [k for k in others if U.unit_bytes(sv, k)[4] in U.PLAYER_ARMIES]
    where = SIDES.get(army, f"army {army}")
    if battle and army in gci.ON_MAP_ARMIES:
        where += f", on tile {record[gci.MAP_X]}, {record[gci.MAP_Y]}"
    lines = [f"{d['cls']}, level {d['level']}  ·  {where}"]
    generic = U._generic(person)
    if others and not generic:
        also = []
        for k in others:
            o = model.unit_details(game, sv, k)
            also.append(f"{o['name']} ({o['cls']} {o['level']}, {SIDES.get(o['army'], o['side'])})")
        lines.append("Staying in this save: " + "; ".join(also))
    elif not generic:
        lines.append(f"This is the only {name} in this save.")
    if not generic and not yours_left:
        entry = C.join_chapter(person)
        if entry:
            lines.append(f"The story brings {name} in at {model.chapter_text(entry, game.chapter_titles)}. Once this one is gone, "
                         f"starting that chapter should make a fresh {name}; the Chapter tab can move a save made at the Base back there."
                         + (f" Resuming a battle in which {name} has already arrived will not." if battle else ""))
    items, natural = U.carried_items(game, sv, key)
    listed = ", ".join(f"{game.items[i - 1]['name']}({u})" for i, u, _ in items)
    holders = U.support_holders(sv, key)
    options = dict(
        keep_items=(f"Put the items {d['name']} carries into the convoy: {listed}" if items else None, army in U.PLAYER_ARMIES and bool(items)),
        forget_supports=("Also clear the support points others have with " + name + ": " + ", ".join(sv.pid_label(k) for k, _, _ in holders)
                         if holders else None, bool(holders) and not yours_left))
    return f"Remove {d['name']} from this save?", lines, options


class RemoveUnitDialog:
    """Returns dict(keep_items, forget_supports) or None."""

    def __init__(self, parent, game, sv, key, pics=None, battle=False):
        self.game, self.sv, self.key, self.result = game, sv, key, None
        heading, lines, options = facts(game, sv, key, battle)
        w = self.win = tk.Toplevel(parent)
        w.title("Remove unit")
        w.transient(parent)
        w.resizable(False, False)
        body = ttk.Frame(w, padding=14)
        body.grid(sticky="nsew")
        body.columnconfigure(1, weight=1)
        portrait = pics.portrait(sv.person(key), 96) if pics else None
        if portrait:
            ttk.Label(body, image=portrait).grid(row=0, column=0, rowspan=2, sticky="n", padx=(0, 12))
        ttk.Label(body, text=heading, style="Mid.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Label(body, text="\n".join(lines), wraplength=470, justify="left").grid(row=1, column=1, sticky="nw", pady=(4, 0))
        ticks = ttk.Frame(body)
        ticks.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.vars, self.checks = {}, {}
        for row, (name, (text, ticked)) in enumerate(options.items()):
            self.vars[name] = tk.BooleanVar(value=ticked)
            if text:
                box = self.checks[name] = ttk.Frame(ticks)
                box.grid(row=row, column=0, sticky="w", pady=2)
                ttk.Checkbutton(box, variable=self.vars[name], command=self.refresh).pack(side="left", anchor="n")
                ttk.Label(box, text=text, wraplength=540, justify="left").pack(side="left")
        self.lbl_warn = ttk.Label(body, text="", style="Bad.TLabel", wraplength=580, justify="left")
        self.lbl_warn.grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(body, text=NOTE, style="Muted.TLabel", wraplength=580, justify="left").grid(row=4, column=0, columnspan=2, sticky="w",
                                                                                           pady=(10, 0))
        buttons = ttk.Frame(body)
        buttons.grid(row=5, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="Cancel", command=w.destroy).pack(side="left", padx=6)
        self.btn_ok = ttk.Button(buttons, text="Remove", style="Accent.TButton", command=self.ok)
        self.btn_ok.pack(side="left")
        w.bind("<Escape>", lambda e: w.destroy())
        self.refresh()

    def choice(self):
        return {name: bool(v.get()) for name, v in self.vars.items()}

    def refresh(self):
        """Show what the game's rules would object to with the boxes as they are; an impossible request greys the button."""
        try:
            ed = U.plan_remove(self.sv, self.game, self.key, **self.choice())
        except U.UnitError as e:
            self.lbl_warn.configure(text=f"Cannot do that: {e}.")
            self.btn_ok.configure(state="disabled")
            return
        text = "\n".join("• " + p[0].upper() + p[1:] + "." for p in ed.problems)
        self.lbl_warn.configure(text=text)
        self.btn_ok.configure(state="normal", text="Remove anyway" if ed.problems else "Remove")

    def ok(self):
        self.result = self.choice()
        self.win.destroy()

    def show(self):
        self.win.grab_set()
        self.win.wait_window()
        return self.result
