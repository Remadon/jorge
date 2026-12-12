"""Radiant Dawn skills in the window: the Skills page of a character and the dialog that picks one to give.

RDSkillsMixin is mixed into RDView (rdview.py). The rules come from tools/rd_edit.py.
"""
import tkinter as tk
from tkinter import ttk

from .tables import on_row_double_click, sortable
import rd_edit as R  # noqa: E402  (tools/ is on sys.path via model)

GREY = "#8a8f98"
SOURCES = {0: "own", 1: "class", 2: "added"}


class SkillPicker:
    """Modal: choose a skill to give one character. show() returns its internal name, or None."""

    def __init__(self, parent, tables, u, name, pics=None):
        self.tables, self.unit, self.result, self.pics = tables, u, None, pics
        w = self.win = tk.Toplevel(parent)
        w.title("Give a skill")
        w.transient(parent)
        w.geometry("640x560")
        w.columnconfigure(0, weight=1)
        w.rowconfigure(1, weight=1)
        top = ttk.Frame(w, padding=(12, 12, 12, 4))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        free = R.capacity_max(tables, u) - R.capacity_used(tables, u)
        ttk.Label(top, text=f"{name}: {max(free, 0)} of {R.capacity_max(tables, u)} capacity free, "
                            f"{R.skills_listed(tables, u)} of {R.SKILLS_LISTED_MAX} skills").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(top, text="Search").grid(row=1, column=0, padx=(0, 8), pady=(8, 0))
        self.q = tk.StringVar()
        self.q.trace_add("write", lambda *a: self.fill())
        entry = ttk.Entry(top, textvariable=self.q)
        entry.grid(row=1, column=1, sticky="ew", pady=(8, 0))
        entry.focus_set()
        self.everything = tk.BooleanVar(value=False)
        self.chk_everything = ttk.Checkbutton(top, text="Also show skills the game would not let this character learn", variable=self.everything,
                                              command=self.fill)
        self.chk_everything.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.tree = ttk.Treeview(w, columns=("cost", "note"), show="tree headings", selectmode="browse", style="Icons.Treeview")
        for c, heading, width, anchor in (("#0", "Skill", 180, "w"), ("cost", "Capacity", 80, "center"), ("note", "For this character", 340, "w")):
            self.tree.heading(c, text=heading)
            self.tree.column(c, width=width, anchor=anchor, stretch=c == "note")
        self.tree.grid(row=1, column=0, sticky="nsew", padx=12, pady=6)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_pick())
        on_row_double_click(self.tree, self.ok)
        sortable(self.tree)
        self.lbl_help = ttk.Label(w, text="", wraplength=610, justify="left", foreground=GREY)
        self.lbl_help.grid(row=2, column=0, sticky="ew", padx=12)
        bar = ttk.Frame(w, padding=12)
        bar.grid(row=3, column=0, sticky="ew")
        self.btn_ok = ttk.Button(bar, text="Give", style="Accent.TButton", command=self.ok)
        self.btn_ok.pack(side="right")
        ttk.Button(bar, text="Cancel", command=w.destroy).pack(side="right", padx=8)
        w.bind("<Return>", lambda e: self.ok())
        w.bind("<Escape>", lambda e: w.destroy())
        self.fill()

    def rows(self):
        """[(internal, name, cost for this character, note)] of what the list should hold."""
        t, u, q = self.tables, self.unit, self.q.get().strip().lower()
        has = {k for k, _, _ in u["skills"]}
        out = []
        for k, info in t.skill_info.items():
            if k in has or not info["order"] or info["name"] == "dummy":
                continue
            if q and q not in info["name"].lower() and q not in info["help"].lower():
                continue
            source, bits = R.new_skill(t, u, k)
            why = R.learn_blockers(t, u, k) if source == R.FROM_SCROLL else []
            if why and not self.everything.get():
                continue
            cost = 0 if bits & R.SKILL_FREE else info["cost"]
            note = "; ".join(why) if why else {R.FROM_OWN: "their own skill", R.FROM_CLASS: "a skill of the class"}.get(source, "can learn it")
            out.append((k, info["name"], cost, note))
        return sorted(out, key=lambda r: r[1].lower())

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        for k, name, cost, note in self.rows():
            self.tree.insert("", "end", iid=k, text="  " + name, values=(cost, note), image=self.pics.skill(k) if self.pics else "")
        self.tree.sorter.refilled()
        kids = self.tree.get_children()
        if kids:
            self.tree.selection_set(kids[0])
        self.on_pick()

    def on_pick(self):
        sel = self.tree.selection()
        self.lbl_help.configure(text=f"{self.tables.skill_info[sel[0]]['help']}\n{self.tree.set(sel[0], 'note')}" if sel else "No skill to show.")
        self.btn_ok.configure(state="normal" if sel else "disabled")

    def ok(self):
        sel = self.tree.selection()
        if sel:
            self.result = sel[0]
            self.win.destroy()

    def show(self):
        self.win.grab_set()
        self.win.wait_window()
        return self.result


class RDSkillsMixin:
    def _page_skills(self, nb):
        pg = ttk.Frame(nb, padding=(10, 5))
        nb.add(pg, text="Skills")
        pg.columnconfigure(0, weight=1)
        top = ttk.Frame(pg)
        top.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        self.lbl_capacity = ttk.Label(top, text="")
        self.lbl_capacity.pack(side="left")
        self.show_marks = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Show internal marks", variable=self.show_marks, command=self.fill_skills).pack(side="right")
        tree = self.skill_tree = ttk.Treeview(pg, columns=("cost", "source", "note"), show="tree headings", selectmode="browse", height=3,
                                              style="Icons.Treeview")
        for c, heading, width, anchor in (("#0", "Skill", 220, "w"), ("cost", "Capacity", 80, "center"), ("source", "Comes from", 100, "w"),
                                          ("note", "", 140, "w")):
            tree.heading(c, text=heading)
            tree.column(c, width=width, anchor=anchor, stretch=c == "#0")
        sortable(tree)
        sb = ttk.Scrollbar(pg, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.grid(row=1, column=0, sticky="ew")
        sb.grid(row=1, column=1, sticky="ns")
        tree.bind("<<TreeviewSelect>>", lambda e: self.on_skill_select())
        bar = ttk.Frame(pg)
        bar.grid(row=1, column=2, sticky="n", padx=(10, 0))
        self.btn_skill_add = ttk.Button(bar, text="Give skill…", style="Accent.TButton", command=self.skill_add_clicked)
        self.btn_skill_remove = ttk.Button(bar, text="Take off", command=self.skill_remove_clicked)
        for b in (self.btn_skill_add, self.btn_skill_remove):
            b.pack(fill="x", pady=2)
        self.lbl_skill_help = self._wrap(pg, foreground=GREY)
        self.lbl_skill_help.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(6, 0))

    def fill_skills(self):
        tree, n = self.skill_tree, self.selected_unit()
        chosen = self.selected_skill()
        tree.delete(*tree.get_children())
        if n is None or not self.sess:
            self.lbl_capacity.configure(text="")
            self.btn_skill_add.configure(state="disabled")
        else:
            t, u = self.tables, self.sess.unit(self.slot, n)
            self.lbl_capacity.configure(text=f"Capacity {R.capacity_used(t, u)} of {R.capacity_max(t, u)}  ·  "
                                             f"{R.skills_listed(t, u)} of {R.SKILLS_LISTED_MAX} skills")
            self.btn_skill_add.configure(state="normal")
            for k, source, bits in u["skills"]:
                info = t.skill_info[k]
                if not info["order"] and not self.show_marks.get():
                    continue
                cost = "free" if bits & R.SKILL_FREE and info["cost"] else info["cost"]
                tree.insert("", "end", iid=k, text="  " + info["name"], image=self.pics.skill(k),
                            values=(cost, SOURCES.get(source, source), "fixed" if bits & R.SKILL_FIXED else ""))
            tree.sorter.refilled()
        if chosen and tree.exists(chosen):
            tree.selection_set(chosen)
        self.on_skill_select()

    def selected_skill(self):
        sel = self.skill_tree.selection()
        return sel[0] if sel else None

    def on_skill_select(self):
        k = self.selected_skill()
        self.btn_skill_remove.configure(state="normal" if k else "disabled")
        self.lbl_skill_help.configure(text=(self.tables.skill_info[k]["help"] or "No description in the game.") if k else
                                      "A character's own skills use no capacity.")

    def skill_add_clicked(self, override=False, ask=None):
        n = self.selected_unit()
        if n is None:
            return None
        pick = SkillPicker(self.root, self.tables, self.sess.unit(self.slot, n), self.sess.labels(self.slot)[n], self.pics).show()
        if not pick:
            return None
        done = self.do(R.plan_skill_add, n, pick, override=override, ask=ask)
        if done and self.skill_tree.exists(pick):
            self.skill_tree.selection_set(pick)
        return done

    def skill_remove_clicked(self, override=False, ask=None):
        n, k = self.selected_unit(), self.selected_skill()
        if n is None or k is None:
            return None
        return self.do(R.plan_skill_remove, n, k, override=override, ask=ask)
