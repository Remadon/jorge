"""The Forge tab: try out a weapon at the Base forge and, if wanted, put it in the convoy. ForgeViewMixin is mixed into App (ui.py)."""
import tkinter as tk
from tkinter import colorchooser, messagebox, ttk

from .model import E, F, gci
from .tables import sortable

GREY, BLUE = "#8a8f98", "#3a6ea5"
LEVEL_HELP = ("+1 each", "+5 each", "+3 each", "-1 each (lighter)")


class ForgeViewMixin:
    # ------------------------------------------------------------------------------------------------ building
    def _tab_forge(self):
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Forge")
        tab.columnconfigure(2, weight=1)
        tab.rowconfigure(1, weight=1)
        top = ttk.Frame(tab)
        top.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 8))
        ttk.Label(top, text="Offered in chapter").pack(side="left")
        self.forge_chapter = ttk.Combobox(top, state="readonly", width=16, values=["Any chapter"] + [f"Chapter list {c}" for c in range(F.CHAPTERS)])
        self.forge_chapter.current(0)
        self.forge_chapter.pack(side="left", padx=(6, 16))
        ttk.Label(top, text="Difficulty list").pack(side="left")
        self.forge_diff = ttk.Combobox(top, state="readonly", width=14, values=["Any"] + [label for _d, label in F.DIFFICULTIES])
        self.forge_diff.current(0)
        self.forge_diff.pack(side="left", padx=6)
        self.lbl_forge_count = ttk.Label(top, text="", style="Muted.TLabel")
        self.lbl_forge_count.pack(side="left", padx=12)
        for box in (self.forge_chapter, self.forge_diff):
            box.bind("<<ComboboxSelected>>", lambda e: self.fill_forge_weapons())

        ttk.Style().configure("Forge.Treeview", rowheight=28)
        self.forge_tree = ttk.Treeview(tab, columns=("variant",), show="tree headings", selectmode="browse", height=10, style="Forge.Treeview")
        self.forge_tree.heading("#0", text="Weapon")
        self.forge_tree.heading("variant", text="Kind")
        self.forge_tree.column("#0", width=210)
        self.forge_tree.column("variant", width=80, anchor="w", stretch=False)
        self.forge_tree.grid(row=1, column=0, sticky="nsew")
        sortable(self.forge_tree)
        self.forge_tree.bind("<<TreeviewSelect>>", lambda e: self.forge_preview())

        mid = ttk.LabelFrame(tab, text="How strong?", padding=12)
        mid.grid(row=1, column=1, sticky="ns", padx=10)
        self.forge_levels, self.forge_effects = [], []
        for i, name in enumerate(F.STATS):
            ttk.Label(mid, text=name, style="Mid.TLabel").grid(row=2 * i, column=0, sticky="w", padx=(0, 10))
            v = tk.IntVar(value=0)
            self.forge_levels.append(v)
            ttk.Spinbox(mid, from_=F.LEVEL_MIN[i], to=F.LEVEL_MAX[i], textvariable=v, width=5, justify="center",
                        command=self.forge_preview).grid(row=2 * i, column=1)
            v.trace_add("write", lambda *a: self.forge_preview())
            lab = ttk.Label(mid, text=f"{F.LEVEL_MIN[i]} to +{F.LEVEL_MAX[i]},  {LEVEL_HELP[i]}", foreground=GREY)
            lab.grid(row=2 * i + 1, column=0, columnspan=2, sticky="w", pady=(0, 8))
            self.forge_effects.append(lab)
        ttk.Button(mid, text="All to maximum", command=lambda: self.set_forge_levels(F.LEVEL_MAX)).grid(row=8, column=0, columnspan=2, sticky="ew")
        ttk.Button(mid, text="Reset", command=lambda: self.set_forge_levels((0, 0, 0, 0))).grid(row=9, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        right = ttk.LabelFrame(tab, text="Your weapon", padding=12)
        right.grid(row=1, column=2, sticky="nsew")
        right.columnconfigure(1, weight=1)
        head = ttk.Frame(right)
        head.grid(row=0, column=0, columnspan=4, sticky="w")
        self.lbl_forge_icon = ttk.Label(head)
        self.lbl_forge_icon.pack(side="left", padx=(0, 8))
        self.lbl_forge_title = ttk.Label(head, text="", style="Big.TLabel")
        self.lbl_forge_title.pack(side="left")
        table = ttk.Frame(right)
        table.grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 8))
        for c, h in enumerate(("", "Base", "Forged", "")):
            ttk.Label(table, text=h, style="Mid.TLabel").grid(row=0, column=c, sticky="w", padx=(0, 22))
        self.forge_cells = []
        for r, name in enumerate(F.STATS + ("Uses",), start=1):
            ttk.Label(table, text=name).grid(row=r, column=0, sticky="w", padx=(0, 22))
            cells = [ttk.Label(table, text="") for _ in range(3)]
            for c, lab in enumerate(cells, start=1):
                lab.grid(row=r, column=c, sticky="w", padx=(0, 22))
            cells[2].configure(foreground=BLUE)
            self.forge_cells.append(cells)
        self.lbl_forge_price = self._wrap(ttk.Label(right, text="", justify="left"))
        self.lbl_forge_price.grid(row=2, column=0, columnspan=4, sticky="ew")
        row = ttk.Frame(right)
        row.grid(row=3, column=0, columnspan=4, sticky="w", pady=(10, 0))
        ttk.Label(row, text="Name").pack(side="left")
        self.forge_name = tk.StringVar()
        self._forge_default_name = ""
        ttk.Entry(row, textvariable=self.forge_name, width=18).pack(side="left", padx=(6, 12))
        self.forge_color = F.DEFAULT_COLOR
        self.forge_swatch = tk.Label(row, width=3, background="#808080", relief="solid", borderwidth=1)
        self.forge_swatch.pack(side="left")
        ttk.Button(row, text="Colour…", command=self.forge_color_clicked).pack(side="left", padx=6)
        row2 = ttk.Frame(right)
        row2.grid(row=4, column=0, columnspan=4, sticky="w", pady=(10, 0))
        self.forge_pay = tk.BooleanVar(value=True)
        ttk.Checkbutton(row2, text="Pay the price from the army's gold", variable=self.forge_pay).pack(side="left")
        self.btn_forge_add = ttk.Button(row2, text="Add to convoy", style="Accent.TButton", command=self.forge_add_clicked)
        self.btn_forge_add.pack(side="left", padx=12)
        self._wrap(ttk.Label(right, text="Trying levels changes nothing. In the game the forge makes one weapon per Base visit.",
                             foreground=GREY)).grid(row=5, column=0, columnspan=4, sticky="ew", pady=(8, 0))

        bottom = ttk.LabelFrame(tab, text="Forged weapons stored in this save", padding=8)
        bottom.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        bottom.columnconfigure(0, weight=1)
        self.forged_tree = ttk.Treeview(bottom, columns=("base", "levels", "holder"), show="tree headings", height=3, style="Forge.Treeview")
        for c, h, w in (("#0", "Name", 180), ("base", "Made from", 140), ("levels", "Might / Hit / Crit / Weight", 200), ("holder", "Held by", 160)):
            self.forged_tree.heading(c, text=h)
            self.forged_tree.column(c, width=w, anchor="w", stretch=c == "holder")
        self.forged_tree.grid(row=0, column=0, sticky="ew")
        sortable(self.forged_tree)

    # ------------------------------------------------------------------------------------------------ filling
    def fill_forge(self):
        self.fill_forge_weapons()
        self.fill_forged_list()

    def _forge_filter(self):
        ch = self.forge_chapter.current() - 1
        d = self.forge_diff.current() - 1
        return (F.DIFFICULTIES[d][0] if d >= 0 else None), (ch if ch >= 0 else None)

    def fill_forge_weapons(self):
        keep = self._forge_item()
        self.forge_tree.delete(*self.forge_tree.get_children())
        if not self.game:
            return
        diff, chapter = self._forge_filter()
        pics = getattr(self, "pics", None)
        n = 0
        for t, rows in F.offered(self.game.forge_lists, diff, chapter).items():
            if not rows:
                continue
            parent = self.forge_tree.insert("", "end", iid=f"type{t}", text=F.TYPES[t], open=True)
            for v, iid in rows:
                it = self.game.items[iid - 1]
                self.forge_tree.insert(parent, "end", iid=str(iid), text="  " + it["name"], values=(F.VARIANTS[v],),
                                       image=(pics.item(iid - 1) if pics else None) or "")
                n += 1
        self.forge_tree.sorter.refilled()
        self.lbl_forge_count.configure(text=f"{n} weapons offered" if n else "The forge offers nothing for this choice.")
        target = str(keep) if keep and self.forge_tree.exists(str(keep)) else None
        if target is None:
            target = next((c for p in self.forge_tree.get_children() for c in self.forge_tree.get_children(p)), None)
        if target:
            self.forge_tree.selection_set(target)
            self.forge_tree.see(target)
        self.forge_preview()

    def _forge_item(self):
        sel = self.forge_tree.selection()
        return int(sel[0]) if sel and sel[0].isdigit() else None

    def _forge_level_values(self):
        try:
            return F.check_levels([v.get() for v in self.forge_levels])
        except (tk.TclError, ValueError, F.ForgeError):
            return None

    def set_forge_levels(self, levels):
        for v, n in zip(self.forge_levels, levels):
            v.set(n)
        self.forge_preview()

    def forge_preview(self):
        iid = self._forge_item()
        if not self.game or iid is None or not hasattr(self, "forge_cells"):
            if hasattr(self, "btn_forge_add"):
                self.btn_forge_add.configure(state="disabled")
            return None
        it = self.game.items[iid - 1]
        pics = getattr(self, "pics", None)
        self.lbl_forge_icon.configure(image=(pics.item(iid - 1) if pics else None) or "")
        if self.forge_name.get() in ("", self._forge_default_name):
            self.forge_name.set(it["name"][:F.NAME_MAX])
        self._forge_default_name = it["name"][:F.NAME_MAX]
        self.lbl_forge_title.configure(text=it["name"])
        levels = self._forge_level_values()
        base_stats = (it["might"], it["hit"], it["crit"], it["weight"])
        forged = F.stats(it, levels) if levels else None
        for i, cells in enumerate(self.forge_cells[:4]):
            cells[0].configure(text=str(base_stats[i]))
            cells[1].configure(text=str(forged[i]) if forged else "?")
            d = forged[i] - base_stats[i] if forged else 0
            cells[2].configure(text=f"{d:+d}" if d else "")
        self.forge_cells[4][0].configure(text=str(it["max_uses"]))
        self.forge_cells[4][1].configure(text=str(it["max_uses"]))
        if levels is None:
            self.lbl_forge_price.configure(text="Levels must be whole numbers inside the forge's range.")
            self.btn_forge_add.configure(state="disabled")
            return None
        base, extra, total = F.price(it, levels)
        text = f"Price: {base:,} (the weapon, {it['price']:,} per use) + {extra:,} (strength) = {total:,} gold"
        if self.sv:
            gold = E.read_gold(self.sv)
            text += f"\nThe army has {gold:,} gold" + (": enough." if total <= gold else f": {total - gold:,} short.")
        self.lbl_forge_price.configure(text=text)
        self.btn_forge_add.configure(state="normal" if self.sv else "disabled")
        return total

    def fill_forged_list(self):
        self.forged_tree.delete(*self.forged_tree.get_children())
        if not self.sv or not self.game:
            return
        refs = F.references(self.sv)
        pics = getattr(self, "pics", None)
        for k in range(F.ENTRIES):
            e = F.read_entry(self.sv, k)
            if not e["used"]:
                continue
            holders = refs.get(k, [])
            base = self.game.items[holders[0][1] - 1] if holders else None
            self.forged_tree.insert("", "end", iid=str(k), text="  " + e["name"],
                                    image=(pics.item(holders[0][1] - 1) if pics and holders else None) or "",
                                    values=(base["name"] if base else "?", " / ".join(f"{n:+d}" for n in e["levels"]),
                                            ", ".join(h for h, _i in holders) or "nobody"))
        self.forged_tree.sorter.refilled()

    def item_display_name(self, iid, flags):
        """'Harbinger (Iron Lance)' for a forged item, else the item's own name."""
        base = self.game.items[iid - 1]["name"]
        e = F.entry_for_flags(self.sv, flags) if self.sv else None
        return f"{e['name']} ({base})" if e else base

    # ------------------------------------------------------------------------------------------------ actions
    def forge_color_clicked(self):
        rgb, hexa = colorchooser.askcolor(color="#%02x%02x%02x" % self.forge_color, parent=self.root, title="Weapon colour")
        if rgb:
            self.set_forge_color(tuple(int(x) for x in rgb))

    def set_forge_color(self, rgb):
        self.forge_color = tuple(rgb)
        self.forge_swatch.configure(background="#%02x%02x%02x" % self.forge_color)

    def forge_add(self, override=False, ask=None):
        iid, levels = self._forge_item(), self._forge_level_values()
        if iid is None or levels is None or not self.sv:
            return None
        try:
            ed = F.plan_forge(self.sv, self.game, iid, levels, self.forge_name.get(), self.forge_color, self.forge_pay.get())
        except F.ForgeError as e:
            messagebox.showerror("Forge", str(e))
            return None
        return self.commit_edit(ed, override, ask)

    def forge_add_clicked(self):
        if self.forge_add() is not None:
            self.status.set(self.status.get() + "  Try it on a copy of your memory card.")
