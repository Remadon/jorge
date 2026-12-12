"""The "Add unit" dialog of the Map tab: bring one of your characters off the bench, or copy a unit into any army."""
import tkinter as tk
from tkinter import ttk

from . import model
from .model import U
from .tables import on_row_double_click, sortable


class AddUnitDialog:
    """Returns dict(kind="deploy" or "copy", key, army, reclass, name) or None. The tile is chosen afterwards, on the map."""

    def __init__(self, parent, game, sv, pics=None):
        self.game, self.sv, self.pics, self.result = game, sv, pics, None
        w = self.win = tk.Toplevel(parent)
        w.title("Add a unit to the battle")
        w.transient(parent)
        w.geometry("720x640")
        w.columnconfigure(0, weight=1)
        w.rowconfigure(2, weight=1)
        top = ttk.Frame(w, padding=(12, 12, 12, 4))
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Join army", style="Mid.TLabel").pack(side="left", padx=(0, 10))
        self.army = tk.IntVar(value=0)
        for number, label in U.MAP_ARMIES.items():
            ttk.Radiobutton(top, text=label.capitalize(), value=number, variable=self.army, command=self.fill).pack(side="left", padx=6)
        find = ttk.Frame(w, padding=(12, 4))
        find.grid(row=1, column=0, sticky="ew")
        find.columnconfigure(1, weight=1)
        ttk.Label(find, text="Search").grid(row=0, column=0, padx=(0, 8))
        self.q = tk.StringVar()
        self.q.trace_add("write", lambda *a: self.fill())
        ttk.Entry(find, textvariable=self.q).grid(row=0, column=1, sticky="ew")
        mid = ttk.Frame(w, padding=(12, 4))
        mid.grid(row=2, column=0, sticky="nsew")
        mid.columnconfigure(0, weight=1)
        mid.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(mid, columns=("cls", "lv", "how"), show="tree headings", selectmode="browse", style="Units.Treeview")
        for c, heading, width, anchor in (("#0", "Unit", 200, "w"), ("cls", "Class", 140, "w"), ("lv", "Lv", 44, "center"),
                                          ("how", "What happens", 250, "w")):
            self.tree.heading(c, text=heading)
            self.tree.column(c, width=width, anchor=anchor, stretch=c == "how")
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        sortable(self.tree)
        on_row_double_click(self.tree, self.ok)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.btn_ok.configure(state="normal" if self.tree.selection() else "disabled"))
        low = ttk.Frame(w, padding=(12, 4, 12, 12))
        low.grid(row=3, column=0, sticky="ew")
        low.columnconfigure(0, weight=1)
        self.reclass = tk.BooleanVar(value=False)
        ttk.Checkbutton(low, text="Choose a different class for it after placing", variable=self.reclass).grid(row=0, column=0, sticky="w")
        ttk.Button(low, text="Cancel", command=w.destroy).grid(row=0, column=1, padx=6)
        self.btn_ok = ttk.Button(low, text="Pick a tile…", style="Accent.TButton", command=self.ok, state="disabled")
        self.btn_ok.grid(row=0, column=2)
        note = ("A copy has the same character, class, level, stats, skills and items; change them afterwards like any other unit. "
                "A copy for a computer army takes its orders (how it behaves) from a unit already in that army, or else from an enemy.")
        ttk.Label(low, text=note, style="Muted.TLabel", wraplength=680, justify="left").grid(row=1, column=0, columnspan=3, sticky="w",
                                                                                           pady=(8, 0))
        total, mine = U.roster_use(sv)
        self.lbl_room = ttk.Label(low, text=f"Units in this battle's save: {total} of {U.BATTLE_LIMIT}   ·   your characters: {mine} of "
                                            f"{U.MY_LIMIT}", style="Muted.TLabel")
        self.lbl_room.grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))
        w.bind("<Escape>", lambda e: w.destroy())
        self.fill()

    def rows(self):
        """[(kind, unit key, what happens)] for the chosen army."""
        army = self.army.get()
        out = []
        if army == 0:
            for key in U.bench(self.sv):
                state = U.unit_bytes(self.sv, key)[4]
                out.append(("deploy", key, {5: "moves from your bench onto the map", 6: "fallen: brought back",
                                            7: "set aside by the story: moves onto the map"}[state]))
        for key in self.sv.rec:
            r = U.unit_bytes(self.sv, key)
            if r[4] in (0, 1, 2, 3):
                out.append(("copy", key, f"a copy of the {model.gci.ARMY_NAMES[r[4]]} unit"))
            elif army != 0:
                out.append(("copy", key, "a copy of your benched character"))
        return out

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        want = self.q.get().strip().lower()
        for kind, key, how in self.rows():
            d = model.unit_details(self.game, self.sv, key)
            if want and want not in f"{d['name']} {d['cls']} {how}".lower():
                continue
            image = self.pics.portrait(self.sv.person(key), 32) if self.pics else None
            self.tree.insert("", "end", iid=f"{kind}:{key}", text="  " + d["name"], image=image or "", values=(d["cls"], d["level"], how))
        self.tree.sorter.refilled()
        if hasattr(self, "btn_ok"):
            self.btn_ok.configure(state="disabled")

    def ok(self):
        sel = self.tree.selection()
        if not sel:
            return
        kind, key = sel[0].split(":")
        self.result = dict(kind=kind, key=int(key), army=0 if kind == "deploy" else self.army.get(), reclass=self.reclass.get(),
                           name=self.sv.pid_label(int(key)))
        self.win.destroy()

    def show(self):
        self.win.grab_set()
        self.win.wait_window()
        return self.result
