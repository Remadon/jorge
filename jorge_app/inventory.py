"""One unit's item list with its buttons. The Units tab and the Map tab each hold one, so both edit items the same way."""
from tkinter import simpledialog, ttk

from .model import U, gci
from .tables import sortable


class InventoryView:
    def __init__(self, app, parent, unit, compact=False):
        """`unit` returns the key of the unit being shown (or None). `compact` is the narrow form beside the map."""
        self.app, self.unit, self.compact = app, unit, compact
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)
        self.label = ttk.Label(parent, text="", style="Mid.TLabel")
        self.label.grid(row=0, column=0, sticky="w")
        cols = (("uses", "Uses", 56, "center"), ("flag", "", 72, "w"))
        if not compact:
            cols = (("slot", "Slot", 50, "center"), ("kind", "Type", 90, "w"), ("uses", "Uses", 80, "center"), ("flag", "", 100, "w"))
        self.tree = ttk.Treeview(parent, columns=tuple(c[0] for c in cols), show="tree headings", selectmode="browse",
                                 height=8 if compact else 6, style="Icons.Treeview")
        for c, heading, width, anchor in (("#0", "Item", 208 if compact else 200, "w"),) + cols:
            self.tree.heading(c, text=heading)
            self.tree.column(c, width=width, anchor=anchor, stretch=c == "#0")
        self.tree.grid(row=1, column=0, sticky="nsew", pady=6)
        sortable(self.tree)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        bar = ttk.Frame(parent)
        bar.grid(row=2, column=0, sticky="e")
        self.btn_equip = ttk.Button(bar, text="Equip", command=self.equip_clicked)
        self.btn_add = ttk.Button(bar, text="Add item…", style="Accent.TButton", command=self.add_clicked)
        self.btn_uses = ttk.Button(bar, text="Set uses…", command=self.uses_clicked)
        self.btn_remove = ttk.Button(bar, text="Remove", command=self.remove_clicked)
        for n, button in enumerate((self.btn_equip, self.btn_add, self.btn_uses, self.btn_remove)):
            if compact:
                button.grid(row=n // 2, column=n % 2, sticky="ew", padx=3, pady=2)
            else:
                button.pack(side="left", padx=4)

    def fill(self, keep=None):
        app, tree = self.app, self.tree
        tree.delete(*tree.get_children())
        pid = self.unit()
        if pid is None or not app.sv:
            self.label.configure(text="")
            for button in (self.btn_equip, self.btn_add, self.btn_uses, self.btn_remove):
                button.configure(state="disabled")
            return
        pics = getattr(app, "pics", None)
        inv = U.read_inventory(app.sv, pid)
        record = U.unit_bytes(app.sv, pid)
        n = 0
        for slot, (iid, uses, flags) in enumerate(inv):
            if not iid:
                continue
            n += 1
            it = app.game.items[iid - 1]
            state = ("equipped" if flags & gci.EQUIPPED else
                     "cannot use" if it["kind"] != "item" and U.wield_problem(app.game, record, it) else "")
            values = {"slot": slot + 1, "kind": it["kind"], "uses": f"{uses} / {it['max_uses']}", "flag": state}
            tree.insert("", "end", iid=str(slot), text="  " + app.item_display_name(iid, flags),
                        image=(pics.item(iid - 1) if pics else None) or "", values=tuple(values[c] for c in tree.cget("columns")))
        tree.sorter.refilled()
        w = sum(1 for k in range(4) if inv[k][0])
        note = f"{w} of 4 weapons  ·  {n - w} of 4 items"
        if app._in_suspend() and not self.compact:
            note += f"  ·  {app._map_note(app.unit_details_of(pid))}"
        self.label.configure(text=note)
        self.btn_add.configure(state="normal" if n < U.INV_SLOTS else "disabled")
        if keep is not None and str(keep) in tree.get_children():
            tree.selection_set(str(keep))
        self.on_select()

    def selected_slot(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _selected_entry(self):
        pid, slot = self.unit(), self.selected_slot()
        if pid is None or slot is None or not self.app.sv:
            return None, None, 0, None
        iid, _, flags = U.read_inventory(self.app.sv, pid)[slot]
        return pid, slot, flags, self.app.game.items[iid - 1] if iid else None

    def on_select(self):
        pid, slot, flags, it = self._selected_entry()
        for button in (self.btn_uses, self.btn_remove):
            button.configure(state="normal" if it else "disabled")
        worn = bool(it) and bool(flags & gci.EQUIPPED)
        can = worn or (bool(it) and it["kind"] != "item" and not U.is_staff(it))
        self.btn_equip.configure(text="Unequip" if worn else "Equip", state="normal" if can else "disabled")

    def equip_clicked(self):
        pid, slot, flags, it = self._selected_entry()
        if not it:
            return
        if flags & gci.EQUIPPED:
            if self.app.unequip_unit_item(pid, slot):
                self.tree.selection_set(str(slot))
        else:
            ed = self.app.equip_unit_item(pid, slot)
            if ed:
                self.tree.selection_set(str(ed.slot))
        self.on_select()

    def add_clicked(self):
        pid = self.unit()
        if pid is None:
            return
        pick = self.app.ItemPicker(self.app.root, self.app.game.items, getattr(self.app, "pics", None)).show()
        if pick:
            self.app.add_unit_item(pid, *pick)

    def uses_clicked(self):
        pid, slot, _, it = self._selected_entry()
        if not it:
            return
        uses = U.read_inventory(self.app.sv, pid)[slot][1]
        n = simpledialog.askinteger("Set uses", f"Uses left on {it['name']} (0 to 255):", initialvalue=uses, minvalue=0, maxvalue=255,
                                    parent=self.app.root)
        if n is not None:
            self.app.set_unit_item_uses(pid, slot, n)

    def remove_clicked(self):
        pid, slot, _, it = self._selected_entry()
        if it:
            self.app.remove_unit_item(pid, slot)
