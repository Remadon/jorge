"""The Units tab: portraits, stats and class, skills, items and the level-up simulator.

UnitViewMixin is mixed into App (ui.py); every widget lives on the App so the window tests can drive it.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from . import model
from .inventory import InventoryView
from .removeunit import RemoveUnitDialog
from .model import E, U, gci
from .tables import on_row_double_click, sortable
import levelup as L  # noqa: E402  (tools/ is on sys.path via model)

GREY, BLUE = "#8a8f98", "#3a6ea5"
KIND_LABEL = {"equip": "Equippable", "ability": "Ability", "internal": "Internal flag"}


def accessory_note(name, bonus):
    """One sentence naming the worn accessory and what it adds to the growth rates."""
    adds = ", ".join(f"{n} {b:+d}" for n, b in zip(gci.STAT_NAMES, bonus) if b)
    return f"{name} is equipped and adds growth {adds}."


class ClassPicker:
    """Modal dialog: choose one of the game's classes for a unit, see exactly what the change would do.
    Returns (class id, promotion?, extra weapon position or None) or None."""

    def __init__(self, parent, game, sv, pid):
        self.game, self.sv, self.pid, self.result = game, sv, pid, None
        self.ctx = U.unit_ctx(sv, game, pid)
        w = self.win = tk.Toplevel(parent)
        w.title(f"Change class: {self.ctx['name']}")
        w.transient(parent)
        w.geometry("780x720")
        w.columnconfigure(0, weight=1)
        w.rowconfigure(1, weight=1)
        top = ttk.Frame(w, padding=(12, 12, 12, 4))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Search").grid(row=0, column=0, padx=(0, 8))
        self.q = tk.StringVar()
        self.q.trace_add("write", lambda *a: self.fill())
        e = ttk.Entry(top, textvariable=self.q)
        e.grid(row=0, column=1, sticky="ew")
        e.focus_set()
        ttk.Label(top, text=f"Now: {self.ctx['cls']['name']}", foreground=GREY).grid(row=0, column=2, padx=(12, 0))
        self.tree = ttk.Treeview(w, columns=("name", "internal", "kind", "race", "note"), show="headings", selectmode="browse")
        for c, h, wd, anc in (("name", "Class", 120, "w"), ("internal", "Game id (starting ranks)", 230, "w"), ("kind", "Version", 125, "w"),
                              ("race", "Race", 55, "w"), ("note", "Heads-up", 200, "w")):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=wd, anchor=anc, stretch=c == "note")
        self.tree.grid(row=1, column=0, sticky="nsew", padx=12, pady=6)
        self.tree.bind("<<TreeviewSelect>>", lambda ev: self.on_pick())
        on_row_double_click(self.tree, self.ok)
        sortable(self.tree)
        mid = ttk.Frame(w, padding=(12, 0, 12, 0))
        mid.grid(row=2, column=0, sticky="ew")
        self.promote = tk.BooleanVar(value=False)
        ttk.Checkbutton(mid, text="Treat as a promotion (level 1, experience 0, growth carry halved)", variable=self.promote,
                        command=self.preview).pack(anchor="w")
        row = ttk.Frame(mid)
        row.pack(anchor="w", pady=(6, 0))
        ttk.Label(row, text="Extra weapon type (the promotion screen lets you pick one):").pack(side="left")
        self.star_var = tk.StringVar(value="(none)")
        self.star_box = ttk.Combobox(row, textvariable=self.star_var, state="disabled", width=12, values=["(none)"])
        self.star_box.pack(side="left", padx=8)
        self.star_box.bind("<<ComboboxSelected>>", lambda ev: self.preview())
        self.lbl = ttk.Label(w, text="", justify="left", wraplength=740, padding=(12, 8, 12, 4))
        self.lbl.grid(row=3, column=0, sticky="ew")
        bot = ttk.Frame(w, padding=(12, 4, 12, 12))
        bot.grid(row=4, column=0, sticky="ew")
        ttk.Button(bot, text="Cancel", command=w.destroy).pack(side="right")
        ttk.Button(bot, text="Change class", style="Accent.TButton", command=self.ok).pack(side="right", padx=8)
        w.bind("<Escape>", lambda ev: w.destroy())
        self.fill()

    @staticmethod
    def version_of(c):
        if c["female"]:
            return "female version" if c["twin"] is not None else "female-only class"
        return "male version" if c["twin"] is not None else "any gender"

    @staticmethod
    def ranks_of(c):
        r = [f"{gci.WEAPON_TYPES[i]} {gci.rank_letter(x)}" for i, x in enumerate(c["min_exp"]) if x]
        return "  (" + ", ".join(r) + ")" if r else ""

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        q = self.q.get().strip().lower()
        for c, problems in U.class_options(self.game, self.ctx):
            if q and q.replace(" ", "") not in c["name"].lower().replace(" ", "") and q not in c["internal"].lower():
                continue
            note = problems[0].split(":")[0] if problems else ""
            if len(problems) > 1:
                note += f"  (+{len(problems) - 1} more)"
            self.tree.insert("", "end", iid=str(c["id"]), values=(c["name"], c["internal"] + self.ranks_of(c), self.version_of(c), c["race"], note))
        self.tree.sorter.refilled()
        kids = self.tree.get_children()
        if kids:
            self.tree.selection_set(kids[0])
        else:
            self.lbl.configure(text="No class matches.")

    def cls(self):
        sel = self.tree.selection()
        return self.game.classes[int(sel[0]) - 1] if sel else None

    def star(self):
        c = self.cls()
        name = self.star_var.get()
        return next((p for p in (c["stars"] if c else []) if U.STAR_NAME.get(p) == name), None)

    def on_pick(self):
        c = self.cls()
        stars = [U.STAR_NAME[p] for p in c["stars"] if p in U.STAR_NAME] if c else []
        self.star_box.configure(values=["(none)"] + stars, state="readonly" if stars else "disabled")
        self.star_var.set("(none)")
        self.preview()

    def plan(self):
        c = self.cls()
        if not c:
            return None
        try:
            return U.plan_class_change(self.sv, self.game, self.pid, c["id"], self.promote.get(), self.star())
        except U.UnitError as e:
            self.lbl.configure(text=str(e))
            return None

    def preview(self):
        ed = self.plan()
        if ed is None:
            return
        names = self.game.skill_info
        lines = [ed.text,
                 "New stats (HP Str Mag Skl Spd Lck Def Res): " + " ".join(str(t) for t in ed.new_totals)
                 + "   (were " + " ".join(str(t) for t in self.ctx["totals"]) + ")"]
        if ed.clamped:
            lines.append("Pulled down to the new class's cap: " + ", ".join(ed.clamped))
        new_body = U.body_in_class(self.game, self.ctx["record"], self.cls()["id"])
        lines.append("   ".join(f"{n} {new} (was {old})" for n, new, old in
                                ((("Cn", new_body[2], self.ctx["body"][2]), ("Mv", new_body[0], self.ctx["body"][0]),
                                  ("Wt", new_body[1], self.ctx["body"][1])))))
        if ed.skills_removed or ed.skills_added:
            lines.append("Skills: " + ", ".join([f"-{names[i]['name']}" for i in ed.skills_removed] + [f"+{names[i]['name']}" for i in ed.skills_added]))
        if ed.weapon_raised:
            lines.append("Weapon experience raised to the class minimum: " + ", ".join(gci.WEAPON_TYPES[i] for i in ed.weapon_raised))
        lines += ["Warning: " + p for p in ed.problems]
        self.lbl.configure(text="\n".join(lines))

    def ok(self):
        c = self.cls()
        if c:
            self.result = (c["id"], self.promote.get(), self.star())
            self.win.destroy()

    def show(self):
        self.win.grab_set()
        self.win.wait_window()
        return self.result


class UnitViewMixin:
    # ------------------------------------------------------------------------------------------------ building
    def _tab_units(self):
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Units")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(0, weight=1)
        ttk.Style().configure("Units.Treeview", rowheight=36)
        ttk.Style().configure("Icons.Treeview", rowheight=28)
        cols = ("side", "cls", "lv", "exp", "hp", "str", "mag", "skl", "spd", "lck", "def", "res", "cn", "mv", "wt", "held")
        heads = ("Side", "Class", "Lv", "Exp", "HP", "Str", "Mag", "Skl", "Spd", "Lck", "Def", "Res", "Cn", "Mv", "Wt", "Equipped")
        self.units_tree = ttk.Treeview(tab, columns=cols, show="tree headings", selectmode="browse", height=5, style="Units.Treeview")
        self.units_tree.heading("#0", text="Unit")
        self.units_tree.column("#0", width=170, stretch=False)
        for c, h in zip(cols, heads):
            self.units_tree.heading(c, text=h)
            wide = {"side": 90, "cls": 130, "held": 110, "hp": 58}.get(c, 42)
            self.units_tree.column(c, width=wide, anchor="w" if c in ("side", "cls", "held") else "center", stretch=c == "cls")
        sb = ttk.Scrollbar(tab, orient="vertical", command=self.units_tree.yview)
        self.units_tree.configure(yscrollcommand=sb.set)
        self.units_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        sortable(self.units_tree)
        self.units_tree.tag_configure("moved", foreground=GREY)
        self.units_tree.bind("<<TreeviewSelect>>", lambda e: self.on_units_select())
        low = ttk.Frame(tab)
        low.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(8, 0))
        low.columnconfigure(1, weight=1)
        side = ttk.Frame(low)
        side.grid(row=0, column=0, sticky="n", padx=(0, 12))
        self.lbl_portrait = ttk.Label(side)
        self.lbl_portrait.pack()
        self.lbl_unit_head = ttk.Label(side, text="", justify="center", wraplength=150, style="Mid.TLabel")
        self.lbl_unit_head.pack(pady=(4, 0))
        self.btn_remove_unit = ttk.Button(side, text="Remove unit…", command=lambda: self.remove_unit_clicked(self._selected_unit()))
        self.btn_remove_unit.pack(pady=(8, 0))
        nb = self.unit_nb = ttk.Notebook(low)
        nb.grid(row=0, column=1, sticky="nsew")
        self._unit_page_stats(nb)
        self._unit_page_skills(nb)
        self._unit_page_items(nb)
        self._unit_page_levelup(nb)

    def _unit_page_stats(self, nb):
        pg = ttk.Frame(nb, padding=10)
        nb.add(pg, text="Stats & class")
        self.lbl_unit_detail = self._wrap(ttk.Label(pg, text="", justify="left"))
        self.lbl_unit_detail.grid(row=0, column=0, columnspan=9, sticky="ew", pady=(0, 8))
        self.stat_vars, self.stat_caps, self.stat_growth = [], [], []
        for i, name in enumerate(gci.STAT_NAMES):
            ttk.Label(pg, text=name).grid(row=1, column=i, padx=4)
            v = tk.StringVar()
            self.stat_vars.append(v)
            ttk.Spinbox(pg, from_=0, to=255, textvariable=v, width=5, justify="center").grid(row=2, column=i, padx=4)
            cap = ttk.Label(pg, text="", foreground=GREY)
            cap.grid(row=3, column=i)
            self.stat_caps.append(cap)
            gl = ttk.Label(pg, text="", foreground=BLUE, justify="center")
            gl.grid(row=4, column=i, padx=1, sticky="n")
            self.stat_growth.append(gl)
        btns = ttk.Frame(pg)
        btns.grid(row=5, column=0, columnspan=9, pady=(10, 0), sticky="w")      # under the numbers: beside them they ran off the window
        pg.columnconfigure(8, weight=1)
        ttk.Button(btns, text="Apply stats", style="Accent.TButton", command=self.stats_clicked).grid(row=0, column=0, padx=(0, 4))
        ttk.Button(btns, text="Reset", command=self.on_units_select).grid(row=0, column=1, padx=4)
        ttk.Button(btns, text="Change class…", command=self.class_clicked).grid(row=0, column=2, padx=(16, 4))
        self.lbl_stat_note = self._wrap(ttk.Label(pg, text="", justify="left", foreground=GREY))
        self.lbl_stat_note.grid(row=6, column=0, columnspan=9, sticky="ew", pady=(8, 0))

    def _unit_page_skills(self, nb):
        pg = ttk.Frame(nb, padding=10)
        nb.add(pg, text="Skills")
        pg.columnconfigure(0, weight=1)
        pg.rowconfigure(1, weight=1)
        top = ttk.Frame(pg)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        top.columnconfigure(0, weight=1)
        self.lbl_capacity = ttk.Label(top, text="", style="Mid.TLabel")
        self.lbl_capacity.grid(row=0, column=0, sticky="w")
        self.show_internal = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Show internal flags", variable=self.show_internal, command=self.fill_skills).grid(row=0, column=1, sticky="e")
        self.skill_tree = ttk.Treeview(pg, columns=("cost", "kind", "source", "state"), show="tree headings", selectmode="browse", height=6,
                                       style="Icons.Treeview")
        for c, h, wd in (("#0", "Skill", 190), ("cost", "Cost", 50), ("kind", "Type", 110), ("source", "Comes from", 100), ("state", "Change", 80)):
            self.skill_tree.heading(c, text=h)
            self.skill_tree.column(c, width=wd, anchor="w" if c in ("#0", "kind", "source") else "center", stretch=c == "#0")
        self.skill_tree.tag_configure("add", background="#d8f0d8")
        self.skill_tree.tag_configure("rem", background="#f6d6d6")
        sb = ttk.Scrollbar(pg, orient="vertical", command=self.skill_tree.yview)
        self.skill_tree.configure(yscrollcommand=sb.set)
        self.skill_tree.grid(row=1, column=0, sticky="nsew", pady=6)
        sb.grid(row=1, column=1, sticky="ns", pady=6)
        self.skill_tree.bind("<<TreeviewSelect>>", lambda e: self.on_skill_select())
        on_row_double_click(self.skill_tree, self.skill_toggle)
        sortable(self.skill_tree)
        self.lbl_skill_help = self._wrap(ttk.Label(pg, text="", justify="left", foreground=GREY))
        self.lbl_skill_help.grid(row=2, column=0, columnspan=2, sticky="ew")
        bar = ttk.Frame(pg)
        bar.grid(row=3, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(bar, text="Give / remove", command=self.skill_toggle).pack(side="left", padx=4)
        ttk.Button(bar, text="Reset", command=self.skill_reset).pack(side="left", padx=4)
        self.btn_skills_apply = ttk.Button(bar, text="Apply skill changes", style="Accent.TButton", command=self.skills_clicked)
        self.btn_skills_apply.pack(side="left", padx=4)
        self.skill_pending = set()
        self._skill_base = set()

    def _unit_page_items(self, nb):
        pg = ttk.Frame(nb, padding=10)
        nb.add(pg, text="Items")
        view = self.items_view = InventoryView(self, pg, self._selected_unit)
        self.inv_tree, self.lbl_inv = view.tree, view.label
        self.btn_inv_equip, self.btn_inv_add, self.btn_inv_uses, self.btn_inv_remove = view.btn_equip, view.btn_add, view.btn_uses, view.btn_remove
        self.lbl_inv_note = self._wrap(ttk.Label(pg, text="Equip moves a weapon to slot 1, where the game keeps the weapon in hand; Unequip "
                                                  "empties the hand. Weapons and staves fill slots 1-4, items and accessories slots 5-8. An enemy "
                                                  "may pick a weapon from its bag when it attacks, so remove the others to force one.",
                                                  foreground=GREY))
        self.lbl_inv_note.grid(row=3, column=0, sticky="ew", pady=(6, 0))

    def _unit_page_levelup(self, nb):
        pg = ttk.Frame(nb, padding=10)
        nb.add(pg, text="Simulate level-up")
        pg.columnconfigure(0, weight=1)
        pg.rowconfigure(2, weight=1)
        opt = ttk.Frame(pg)
        opt.grid(row=0, column=0, sticky="ew")
        self.lv_promote = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt, text="Promote at level", variable=self.lv_promote).grid(row=0, column=0)
        self.lv_promote_at = tk.IntVar(value=20)
        ttk.Spinbox(opt, from_=10, to=20, textvariable=self.lv_promote_at, width=4).grid(row=0, column=1, padx=(4, 14))
        ttk.Label(opt, text="Stop at level").grid(row=0, column=2)
        self.lv_to = tk.IntVar(value=20)
        ttk.Spinbox(opt, from_=2, to=20, textvariable=self.lv_to, width=4).grid(row=0, column=3, padx=(4, 14))
        ttk.Label(opt, text="Seed (optional)").grid(row=0, column=4)
        self.lv_seed = tk.StringVar()
        ttk.Entry(opt, textvariable=self.lv_seed, width=10).grid(row=0, column=5, padx=(4, 14))
        self.btn_roll = ttk.Button(opt, text="Roll level-ups", style="Accent.TButton", command=self.roll_clicked)
        self.btn_roll.grid(row=0, column=6, padx=4)
        self.btn_roll_apply = ttk.Button(opt, text="Apply this result to the unit", command=self.apply_roll_clicked, state="disabled")
        self.btn_roll_apply.grid(row=0, column=7, padx=4)
        self.lbl_roll = self._wrap(ttk.Label(pg, text="", justify="left", foreground=GREY))
        self.lbl_roll.grid(row=1, column=0, sticky="ew", pady=(6, 4))
        cols = ("cls", "hp", "str", "mag", "skl", "spd", "lck", "def", "res", "cn", "mv")
        self.roll_tree = ttk.Treeview(pg, columns=cols, show="tree headings", height=6)
        self.roll_tree.heading("#0", text="Level")
        self.roll_tree.column("#0", width=100, stretch=False)
        for c, h in zip(cols, ("Class",) + gci.STAT_NAMES + ("Cn", "Mv")):
            self.roll_tree.heading(c, text=h)
            self.roll_tree.column(c, width=120 if c == "cls" else 64, anchor="w" if c == "cls" else "center", stretch=c == "cls")
        sortable(self.roll_tree)
        self.roll_tree.tag_configure("gain", foreground="#1a6b2a")
        self.roll_tree.tag_configure("promo", background="#fbe9b7")
        sb = ttk.Scrollbar(pg, orient="vertical", command=self.roll_tree.yview)
        self.roll_tree.configure(yscrollcommand=sb.set)
        self.roll_tree.grid(row=2, column=0, sticky="nsew")
        sb.grid(row=2, column=1, sticky="ns")
        self.lbl_roll_sum = self._wrap(ttk.Label(pg, text="", justify="left"))
        self.lbl_roll_sum.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.last_roll = None

    # ------------------------------------------------------------------------------------------------ filling
    # --- removing -------------------------------------------------------------------------------------------------------------------
    def remove_unit_clicked(self, key):
        if key is None or not self.sv:
            return
        choice = RemoveUnitDialog(self.root, self.game, self.sv, key, getattr(self, "pics", None), self._in_suspend()).show()
        if choice is not None:                      # the dialog showed the warnings already
            self.remove_unit(key, override=True, **choice)

    def remove_unit(self, key, keep_items=False, forget_supports=False, override=False, ask=None):
        ed = self._plan(U.plan_remove, self.game, key, keep_items, forget_supports)
        if not ed:
            return None
        if ed.problems and not override and not (ask or self._ask_override)(ed.problems):
            self.status.set("Nothing changed.")
            return None
        # copies of a person are told apart by their order, so nothing chosen before the removal can be trusted after it
        self.cur_pid = self.map_key = None
        self.cancel_placing(redraw=False)
        for tree in (self.units_tree, self.unit_tree):
            if tree.selection():
                tree.selection_remove(*tree.selection())
        self.clear_partner_panel()
        return self.commit_edit(ed, override=True)

    def _selected_unit(self):
        sel = self.units_tree.selection()
        return int(sel[0]) if sel else None

    def _in_suspend(self):
        return bool(self.sv) and gci.slot_info(bytes(self.sv.raw[gci.GCI_HDR:]), self.sv.base, self.sv.size)["type"] == gci.TYPE_SUSPEND

    def _fit_unit_columns(self):
        """Give the class column whatever the shown columns leave: Tk does not re-share the width when columns appear or disappear."""
        tree = self.units_tree
        others = sum(int(tree.column(c, "width")) for c in ("#0",) + tuple(tree.cget("displaycolumns")) if c != "cls")
        tree.column("cls", width=max(110, tree.winfo_width() - others - 4))

    def _map_note(self, d):
        """Where a unit stands in a battle suspend, to tell look-alike enemies apart."""
        if d["army"] not in gci.ON_MAP_ARMIES:
            return d["side"]
        ike = self.sv.pid_of("IKE")
        note = f"{d['side']}  ·  HP {d['hp_now']} of {d['stats'][0]}  ·  tile {d['pos'][0]}, {d['pos'][1]}"
        if d["gauge"]:
            note += f"  ·  gauge {U.GAUGE_MAX if d['gauge']['fixed'] else d['gauge']['value']} of {U.GAUGE_MAX}"
        if ike in self.sv.rec and d["name"] != self.sv.pid_label(ike):
            x, y = model.unit_details(self.game, self.sv, ike)["pos"]
            away = abs(d["pos"][0] - x) + abs(d["pos"][1] - y)
            note += f"  ·  {away} tile{'s' if away != 1 else ''} from Ike"
        return note

    def fill_units_tab(self, keep=None):
        self.units_tree.delete(*self.units_tree.get_children())
        self.lbl_unit_detail.configure(text="")
        for v in self.stat_vars:
            v.set("")
        for lab in self.stat_growth:
            lab.configure(text="")
        if not self.sv:
            return
        pics = getattr(self, "pics", None)
        battle = self._in_suspend()
        every = self.units_tree.cget("columns")
        self.units_tree.configure(displaycolumns=every if battle else tuple(c for c in every if c not in ("side", "held")))
        self._fit_unit_columns()
        rows = [(key, model.unit_details(self.game, self.sv, key)) for key in sorted(self.sv.rec)]
        if battle:                                      # your units on the map first, then the enemy, others, and everyone off the map
            rows.sort(key=lambda row: ({0: 0, 1: 1, 2: 2, 3: 2}.get(row[1]["army"], 3), self.sv.rec[row[0]]))
        for key, d in rows:
            img = pics.portrait(self.sv.person(key), 32) if pics else None
            hp = f"{d['hp_now']} / {d['stats'][0]}" if battle else d["stats"][0]
            moved = battle and U.has_acted(U.unit_bytes(self.sv, key))
            self.units_tree.insert("", "end", iid=str(key), text="  " + d["name"], image=img or "", tags=("moved",) if moved else (),
                                   values=(d["side"] + (" · hidden" if battle and d["hidden"] else ""), d["cls"], d["level"], d["exp"], hp,
                                           *d["stats"][1:], d["build"], d["mv"], d["wt"],
                                           d["held"] or "-"))
        self.units_tree.sorter.refilled()
        first = self.units_tree.get_children()
        if keep is not None and str(keep) in first:
            self.units_tree.selection_set(str(keep))
            self.units_tree.see(str(keep))
        elif first:
            self.units_tree.selection_set(first[0])

    def on_units_select(self):
        pid = self._selected_unit()
        if pid is None or not self.sv:
            return
        d = model.unit_details(self.game, self.sv, pid)
        pics = getattr(self, "pics", None)
        img = pics.portrait(self.sv.person(pid), 128) if pics else None
        self.lbl_portrait.configure(image=img or "")
        battle = self._in_suspend()
        self.lbl_unit_head.configure(text=f"{d['name']}\n{d['cls']}  ·  Lv {d['level']}" + (f"\n{d['side']}" if battle else ""))
        self.lbl_unit_detail.configure(text=(
            f"{d['name']}  ·  {d['cls']}  ·  level {d['level']}  ·  attribute {d['attr'] or 'none'}  ·  Cn {d['build']}  Mv {d['mv']}  Wt {d['wt']}\n"
            f"Weapon ranks: {', '.join(d['ranks']) or 'none'}" + (f"\nIn this battle: {self._map_note(d)}" if battle else "")))
        for v, cap, val, mx, lab, gr, bonus in zip(self.stat_vars, self.stat_caps, d["stats"], d["caps"], self.stat_growth, d["growth"],
                                                   d["growth_bonus"]):
            v.set(str(val))
            cap.configure(text=f"max {mx}")
            lab.configure(text=f"growth {gr}%" + (f"\nworn {bonus:+d}" if bonus else ""))
        self.lbl_stat_note.configure(text=(
            f"Class caps for {d['cls']}" + (" (female version)" if d["female"] else "") + " are enforced: a stat above its cap asks first, and the game "
            "pulls it back down. Changing HP also moves current HP. Growth rates (blue) are what the game rolls on a level-up; they come from the "
            "game's data and are shown for information." + (f" {accessory_note(d['accessory'], d['growth_bonus'])}" if any(d["growth_bonus"]) else "")))
        self._skill_base = set(U.unit_ctx(self.sv, self.game, pid)["skills"])
        self.skill_pending = set(self._skill_base)
        self.fill_skills()
        self.fill_inventory()
        self.clear_roll()

    # --- skills ---------------------------------------------------------------------------------------------------------------------
    def fill_skills(self, keep=None):
        pid = self._selected_unit()
        self.skill_tree.delete(*self.skill_tree.get_children())
        if pid is None or not self.sv:
            return
        ctx = U.unit_ctx(self.sv, self.game, pid)
        info, pics = self.game.skill_info, getattr(self, "pics", None)
        order = sorted(range(len(info)), key=lambda k: (0 if k in self._skill_base or k in self.skill_pending else 1,
                                                       {"equip": 0, "ability": 1, "internal": 2}[info[k]["kind"]], info[k]["name"].lower()))
        for k in order:
            i = info[k]
            if i["kind"] == "internal" and not self.show_internal.get() and k not in (self.skill_pending ^ self._skill_base):
                continue
            owned, want = k in self._skill_base, k in self.skill_pending
            state = "has" if owned and want else "+ give" if want else "- remove" if owned else ""
            src = U.skill_source(ctx, k) if owned else ""
            self.skill_tree.insert("", "end", iid=str(k), text=i["name"], image=(pics.skill(k) if pics else None) or "",
                                   values=(i["cost"] or "", KIND_LABEL[i["kind"]], src, state),
                                   tags=("add",) if want and not owned else ("rem",) if owned and not want else ())
        self.skill_tree.sorter.refilled()
        used, cap = U.capacity_used(self.game, self.skill_pending), self.game.stats["class_capacity"][ctx["job"] - 1]
        self.lbl_capacity.configure(text=f"Capacity {used} / {cap}" + ("   (over the class limit)" if used > cap else ""),
                                    foreground="#a02020" if used > cap else "")
        changed = self.skill_pending != self._skill_base
        self.btn_skills_apply.configure(state="normal" if changed else "disabled")
        if keep is not None and str(keep) in self.skill_tree.get_children():
            self.skill_tree.selection_set(str(keep))
            self.skill_tree.see(str(keep))
        else:
            self.lbl_skill_help.configure(text="Double-click a skill to give or remove it, then Apply skill changes. A skill's cost counts against the "
                                               "class's capacity; Jorge asks first if you go over.")

    def on_skill_select(self):
        sel = self.skill_tree.selection()
        if not sel:
            return
        k = int(sel[0])
        i = self.game.skill_info[k]
        pid = self._selected_unit()
        src = ""
        if pid is not None and k in self._skill_base:
            ctx = U.unit_ctx(self.sv, self.game, pid)
            s = U.skill_source(ctx, k)
            src = {"class": f" Comes with the {ctx['cls']['name']} class.", "person": " Part of this character's own record.",
                   "rule": " Set by the game itself from the unit's gender and whether it is mounted.",
                   "added": " Not from the class or character record: a skill scroll, a promotion weapon choice or a story event gave it."}[s]
        self.lbl_skill_help.configure(text=(i["help"] or "No description in the game.") + (f"  (costs {i['cost']} capacity)" if i["cost"] else "") + src)

    def skill_toggle(self):
        sel = self.skill_tree.selection()
        if not sel:
            return
        k = int(sel[0])
        self.skill_pending ^= {k}
        self.fill_skills(keep=k)
        self.on_skill_select()

    def skill_reset(self):
        self.skill_pending = set(self._skill_base)
        self.fill_skills()

    def skills_clicked(self):
        pid = self._selected_unit()
        if pid is not None:
            self.set_unit_skills(pid, set(self.skill_pending))

    def set_unit_skills(self, pid, skills, override=False, ask=None):
        ed = self._plan(U.plan_skills, self.game, pid, skills)
        return self.commit_edit(ed, override, ask) if ed else None

    # --- items ----------------------------------------------------------------------------------------------------------------------
    def fill_inventory(self, keep=None):
        self.items_view.fill(keep)

    def on_inv_select(self):
        self.items_view.on_select()

    def _selected_inv(self):
        return self.items_view.selected_slot()

    def unit_details_of(self, pid):
        return model.unit_details(self.game, self.sv, pid)

    def equip_unit_item(self, pid, slot, override=False, ask=None):
        ed = self._plan(U.plan_inv_equip, self.game, pid, slot)
        return self.commit_edit(ed, override, ask) if ed else None

    def unequip_unit_item(self, pid, slot, override=False, ask=None):
        ed = self._plan(U.plan_inv_unequip, self.game, pid, slot)
        return self.commit_edit(ed, override, ask) if ed else None

    def add_unit_item(self, pid, item, uses=None, override=False, ask=None):
        ed = self._plan(U.plan_inv_add, self.game, pid, item, uses)
        return self.commit_edit(ed, override, ask) if ed else None

    def set_unit_item_uses(self, pid, slot, uses, override=False, ask=None):
        ed = self._plan(U.plan_inv_uses, self.game, pid, slot, uses)
        return self.commit_edit(ed, override, ask) if ed else None

    def remove_unit_item(self, pid, slot, override=False, ask=None):
        ed = self._plan(U.plan_inv_remove, self.game, pid, slot)
        return self.commit_edit(ed, override, ask) if ed else None

    def inv_equip_clicked(self):
        self.items_view.equip_clicked()

    def inv_add_clicked(self):
        self.items_view.add_clicked()

    def inv_uses_clicked(self):
        self.items_view.uses_clicked()

    def inv_remove_clicked(self):
        self.items_view.remove_clicked()

    # --- stats and class ------------------------------------------------------------------------------------------------------------
    def set_unit_stats(self, pid, targets, override=False, ask=None):
        ed = self._plan(U.plan_stats, self.game, pid, targets)
        return self.commit_edit(ed, override, ask) if ed else None

    def change_class(self, pid, class_id, promote=False, star=None, override=False, ask=None):
        ed = self._plan(U.plan_class_change, self.game, pid, class_id, promote, star)
        return self.commit_edit(ed, override, ask) if ed else None

    def stats_clicked(self):
        pid = self._selected_unit()
        if pid is None:
            return
        try:
            targets = [int(v.get().strip()) for v in self.stat_vars]
        except ValueError:
            messagebox.showerror("Stats", "Every stat must be a whole number.")
            return
        self.set_unit_stats(pid, targets)

    def class_clicked(self):
        pid = self._selected_unit()
        if pid is None:
            return
        pick = ClassPicker(self.root, self.game, self.sv, pid).show()
        if pick:
            self.change_class(pid, *pick)

    # --- level-up simulation --------------------------------------------------------------------------------------------------------
    def clear_roll(self):
        self.last_roll = None
        self.roll_tree.delete(*self.roll_tree.get_children())
        self.lbl_roll_sum.configure(text="")
        self.btn_roll_apply.configure(state="disabled")
        pid = self._selected_unit()
        if pid is None or not self.sv:
            return
        ctx = U.unit_ctx(self.sv, self.game, pid)
        tgt = L.promotion_target(self.game, ctx["cls"], ctx["skills"])
        self.lbl_roll.configure(text=(
            f"Rolls level-ups with the game's own rules: each stat's growth rate, a certain point for every full 100, the class cap, and Blossom's double roll. "
            + (f"{ctx['name']} can promote to {tgt['name']}; the roll continues into it." if tgt else
               f"{ctx['name']} has no promotion here" + (" (already promoted)." if L.SKILL_HIGHER in ctx["cls"]["skills"] else " (a scripted or special class)."))
            + (" Blossom is active: every roll gets a second chance." if L.SKILL_BLOSSOM in ctx["skills"] else "")
            + (f" {accessory_note(ctx['accessory']['name'], ctx['growth_bonus'])}" if any(ctx["growth_bonus"]) else "")
            + " This is the random growth mode; fixed growth is not simulated."))

    def roll(self, seed=None, promote=True, promote_at=20, to_level=20):
        """Roll level-ups for the selected unit; fills the table and returns the simulation result."""
        pid = self._selected_unit()
        if pid is None or not self.sv:
            return None
        ctx = U.unit_ctx(self.sv, self.game, pid)
        rng = L.GameRng(seed=seed)
        res = L.simulate(self.game, ctx, rng=rng, promote=promote, promote_at=promote_at, to_level=to_level)
        res["pid"], res["start"] = pid, ctx
        self.last_roll = res
        self.roll_tree.delete(*self.roll_tree.get_children())
        for n, row in enumerate(res["rows"]):
            vals = [row["cls"]["name"]]
            mv, _, cn = row["body"]
            mv_up, _, cn_up = row["body_gained"]
            for t, g in zip(row["totals"] + [cn, mv], row["gained"] + [cn_up, mv_up]):
                vals.append(f"{t} ({g:+d})" if g else str(t))
            tags = ("promo",) if row["kind"] == "promotion" else ("gain",) if any(row["gained"]) else ()
            lvl = "Promoted" if row["kind"] == "promotion" else row["level"]
            self.roll_tree.insert("", "end", iid=str(n), text=str(lvl), values=vals, tags=tags)
        self.roll_tree.sorter.refilled()
        self.roll_tree.yview_moveto(0)
        tot = [res["totals"][i] - ctx["totals"][i] for i in range(8)]
        exp = res["expected"]
        (mv, _, cn), (mv0, _, cn0) = res["body"], ctx["body"]
        self.lbl_roll_sum.configure(text=(
            f"{ctx['name']} ends as {res['cls']['name']} level {res['level']} with " + " ".join(f"{n} {v}" for n, v in zip(gci.STAT_NAMES, res["totals"]))
            + f" Cn {cn} Mv {mv}"
            + "\nChange over this roll (class base changes included): " + " ".join(f"{n} {t:+d}" for n, t in zip(gci.STAT_NAMES, tot))
            + f" Cn {cn - cn0:+d} Mv {mv - mv0:+d}"
            + "\nAverage points from level-ups alone: " + " ".join(f"{n} {e:.1f}" for n, e in zip(gci.STAT_NAMES, exp))))
        self.btn_roll_apply.configure(state="normal" if res["rows"] else "disabled")
        return res

    def roll_clicked(self):
        seed = self.lv_seed.get().strip()
        try:
            to_level, promote_at = int(self.lv_to.get()), int(self.lv_promote_at.get())
        except (tk.TclError, ValueError):
            messagebox.showerror("Level-up", "The levels must be whole numbers.")
            return
        self.roll(seed=seed or None, promote=self.lv_promote.get(), promote_at=promote_at, to_level=to_level)

    def apply_roll(self, override=False, ask=None):
        """Write the last roll into the unit: the promoted class (if any), the new stats and the new level. Returns True when everything was applied."""
        res = self.last_roll
        if not res or res["pid"] != self._selected_unit():
            return False
        pid = res["pid"]
        if res["promoted"] and self.change_class(pid, res["cls"]["id"], promote=True, override=override, ask=ask) is None:
            return False
        if self.set_unit_stats(pid, res["totals"], override=override, ask=ask) is None:
            return False
        ed = self._plan(U.plan_level, self.game, pid, res["level"])
        ok = bool(ed and self.commit_edit(ed, override, ask))
        if ok:
            self.status.set(f"Applied the rolled level-ups to {res['start']['name']}.")
        return ok

    def apply_roll_clicked(self):
        if self.last_roll and messagebox.askyesno(
                "Apply this result", "Write this roll into the unit: new class (if promoted), level and stats? Undo all changes takes it back.", default="yes"):
            self.apply_roll()
