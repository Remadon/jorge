"""Radiant Dawn level-up simulator in the window. RDLevelMixin is mixed into RDView; the rules are in tools/rd_levelup.py."""
import tkinter as tk
from tkinter import ttk

import rd_edit as R  # noqa: E402  (tools/ is on sys.path via model)
import rd_levelup as L  # noqa: E402
import rd_save as D  # noqa: E402

GREY = "#8a8f98"


class LevelDialog:
    """Modal: roll level-ups for one character. show() returns the roll to apply, or None."""

    def __init__(self, parent, sess, slot, number):
        self.sess, self.slot, self.number = sess, slot, number
        self.roll_result, self.result = None, None
        t = self.tables = sess.tables
        u = self.unit = sess.unit(slot, number)
        name = sess.labels(slot)[number]
        w = self.win = tk.Toplevel(parent)
        w.title("Level-ups")
        w.transient(parent)
        w.geometry("860x600")
        w.columnconfigure(0, weight=1)
        w.rowconfigure(2, weight=1)
        top = ttk.Frame(w, padding=(12, 12, 12, 4))
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        rates = "   ".join(f"{n} {v}%" for n, v in zip(D.STATS, L.growths(t, u)))
        ttk.Label(top, text=f"{name}, {t.classes[u['job']]['name']} level {u['level']}.  Growth rates:  {rates}", wraplength=820,
                  justify="left").pack(anchor="w")
        bar = ttk.Frame(w, padding=(12, 4))
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        ttk.Label(bar, text="Level-ups").pack(side="left", padx=(0, 6))
        self.count = tk.StringVar(value="1")
        ttk.Spinbox(bar, from_=1, to=60, textvariable=self.count, width=5, justify="center").pack(side="left")
        self.bonus = tk.BooleanVar(value=False)
        ttk.Radiobutton(bar, text="In battle", value=False, variable=self.bonus).pack(side="left", padx=(14, 2))
        ttk.Radiobutton(bar, text="Bonus EXP (three stats each)", value=True, variable=self.bonus).pack(side="left", padx=6)
        self.promote = tk.BooleanVar(value=True)
        into = t.classes[u["job"]]["promotes"]
        self.chk_promote = ttk.Checkbutton(bar, text="Promote on reaching level 21", variable=self.promote)
        if into:
            self.chk_promote.pack(side="left", padx=10)
        self.btn_roll = ttk.Button(bar, text="Roll", style="Accent.TButton", command=self.roll)
        self.btn_roll.pack(side="right")
        self.tree = ttk.Treeview(w, columns=D.STATS, show="tree headings", selectmode="none")
        self.tree.heading("#0", text="Level")
        self.tree.column("#0", width=260, anchor="w")
        for c in D.STATS:
            self.tree.heading(c, text=c)
            self.tree.column(c, width=66, anchor="center", stretch=False)
        self.tree.grid(row=2, column=0, sticky="nsew", padx=(12, 0), pady=6)
        sb = ttk.Scrollbar(w, orient="vertical", command=self.tree.yview)
        sb.grid(row=2, column=1, sticky="ns", pady=6, padx=(0, 12))
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.tag_configure("promo", background="#dbe8f6")
        self.tree.tag_configure("total", background="#eeeeee")
        self.lbl_note = ttk.Label(w, text="Press Roll. The dice are Jorge's, not the console's: this shows what the game could give.",
                                  wraplength=830, justify="left", foreground=GREY)
        self.lbl_note.grid(row=3, column=0, columnspan=2, sticky="ew", padx=12)
        end = ttk.Frame(w, padding=12)
        end.grid(row=4, column=0, columnspan=2, sticky="ew")
        self.btn_apply = ttk.Button(end, text="Apply to character", style="Accent.TButton", command=self.apply, state="disabled")
        self.btn_apply.pack(side="right")
        ttk.Button(end, text="Close", command=w.destroy).pack(side="right", padx=8)
        w.bind("<Escape>", lambda e: w.destroy())

    def roll(self, seed=None):
        try:
            levels = int(self.count.get())
        except ValueError:
            levels = 0
        if not 1 <= levels <= 60:
            self.lbl_note.configure(text="Level-ups must be a number from 1 to 60.")
            return
        got = self.roll_result = L.simulate(self.tables, self.unit, levels, self.bonus.get(), self.promote.get(), seed)
        t, u = self.tables, self.unit
        self.tree.delete(*self.tree.get_children())
        start = R.rd_data.stats(t, u["person"], u["job"], u["gains"])
        self.tree.insert("", "end", text=f"  now: level {u['level']}", values=start, tags=("total",))
        for step in got["steps"]:
            what = f"promotion to {t.classes[step['promotion']]['name']}" if step["promotion"] else f"level {step['level']}"
            self.tree.insert("", "end", text="  " + what, values=[f"{v:+d}" if v else "" for v in step["rolled"]],
                             tags=("promo",) if step["promotion"] else ())
        if got["steps"]:
            end = got["steps"][-1]
            self.tree.insert("", "end", text=f"  afterwards: level {end['level']}",
                             values=[f"{b} ({b - a:+d})" if b != a else b for a, b in zip(start, end["stats"])], tags=("total",))
            self.tree.see(self.tree.get_children()[-1])
        note = f"Roll {got['seed']}."
        if got["stopped"]:
            note += f" Stopped after {len(got['steps'])}: {got['stopped']}."
        self.lbl_note.configure(text=note + " Roll again for another outcome.")
        self.btn_apply.configure(state="normal" if got["steps"] else "disabled")

    def apply(self):
        self.result = self.roll_result
        self.win.destroy()

    def show(self):
        self.win.grab_set()
        self.win.wait_window()
        return self.result


class RDLevelMixin:
    def levels_clicked(self, override=False, ask=None):
        n = self.selected_unit()
        if n is None:
            return None
        got = LevelDialog(self.root, self.sess, self.slot, n).show()
        return self.do(L.plan, n, got, override=override, ask=ask) if got else None
