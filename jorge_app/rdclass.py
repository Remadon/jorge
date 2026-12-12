"""Radiant Dawn class changes in the window: the Promote button and the Change class dialog.

RDClassMixin is mixed into RDView (rdview.py). The rules come from tools/rd_edit.py.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from .tables import on_row_double_click, sortable
import rd_edit as R  # noqa: E402  (tools/ is on sys.path via model)
import rd_save as D  # noqa: E402

GREY = "#8a8f98"


def describe(tables, u, ed, job):
    """What a planned class change does, in lines."""
    after = ed.after
    moved = [f"{n} {a} → {b}" for n, a, b in zip(D.STATS, after["before"], after["stats"]) if a != b]
    had = [k for k, _, _ in u["skills"]]
    has = [k for k, _, _ in after["skills"]]

    def listed(keys):
        return ", ".join(tables.skills.get(k, k) for k in keys if tables.skill_info[k]["order"])

    ranks = [f"{D.WEAPONS[i]} {D.rank_letter(now)} → {D.rank_letter(new)}" for i, (now, new) in enumerate(zip(u["wexp"], after["wexp"]))
             if D.rank_letter(now) != D.rank_letter(new)]
    lines = ["Stats: " + (", ".join(moved) if moved else "unchanged")]
    gained, lost = listed(k for k in has if k not in had), listed(k for k in had if k not in has)
    if gained:
        lines.append("Gains skills: " + gained)
    if lost:
        lines.append("Loses skills: " + lost)
    if ranks:
        lines.append("Weapon ranks: " + ", ".join(ranks))
    if after["level"] != u["level"]:
        lines.append(f"Level {u['level']} → {after['level']}, experience {after['exp']}")
    extra = ed.text.split("; ")[1:]
    if extra:
        lines.append("Items: " + "; ".join(extra))
    return lines


class ClassPicker:
    """Modal: choose another class for one character. show() returns its internal name, or None."""

    def __init__(self, parent, sess, slot, number):
        self.sess, self.slot, self.number, self.result = sess, slot, number, None
        t = self.tables = sess.tables
        u = self.unit = sess.unit(slot, number)
        name = sess.labels(slot)[number]
        w = self.win = tk.Toplevel(parent)
        w.title("Change class")
        w.transient(parent)
        w.geometry("760x660")
        w.columnconfigure(0, weight=1)
        w.rowconfigure(1, weight=1)
        top = ttk.Frame(w, padding=(12, 12, 12, 4))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text=f"{name} is a {t.classes[u['job']]['name']}, level {u['level']}. Level and stat gains stay; the stats move by "
                            "the difference between the classes.", wraplength=720, justify="left").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(top, text="Search").grid(row=1, column=0, padx=(0, 8), pady=(8, 0))
        self.q = tk.StringVar()
        self.q.trace_add("write", lambda *a: self.fill())
        entry = ttk.Entry(top, textvariable=self.q)
        entry.grid(row=1, column=1, sticky="ew", pady=(8, 0))
        entry.focus_set()
        self.tree = ttk.Treeview(w, columns=("version", "against"), show="tree headings", selectmode="browse")
        for c, heading, width, anchor in (("#0", "Class", 170, "w"), ("version", "Version", 160, "w"), ("against", "Against it", 390, "w")):
            self.tree.heading(c, text=heading)
            self.tree.column(c, width=width, anchor=anchor, stretch=c == "against")
        self.tree.grid(row=1, column=0, sticky="nsew", padx=12, pady=6)
        sb = ttk.Scrollbar(w, orient="vertical", command=self.tree.yview)
        sb.grid(row=1, column=1, sticky="ns", pady=6)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_pick())
        on_row_double_click(self.tree, self.ok)
        sortable(self.tree)
        self.lbl_effect = ttk.Label(w, text="", wraplength=730, justify="left")
        self.lbl_effect.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12)
        bar = ttk.Frame(w, padding=12)
        bar.grid(row=3, column=0, columnspan=2, sticky="ew")
        ttk.Label(bar, text="Class changes have not been tried in the game yet.", foreground=GREY).pack(side="left")
        self.btn_ok = ttk.Button(bar, text="Change class", style="Accent.TButton", command=self.ok)
        self.btn_ok.pack(side="right")
        ttk.Button(bar, text="Cancel", command=w.destroy).pack(side="right", padx=8)
        w.bind("<Return>", lambda e: self.ok())
        w.bind("<Escape>", lambda e: w.destroy())
        self.plans = self._plans()
        self.fill()

    def _plans(self):
        """{class: planned edit, or the reason it cannot be done}, best first."""
        out = {}
        for job in self.tables.classes:
            if job in (self.unit["job"], "DEBUG"):
                continue
            try:
                out[job] = R.plan_class(self.sess, self.slot, self.number, job)
            except R.RDError as e:
                out[job] = str(e)
        order = lambda job: (isinstance(out[job], str), 0 if isinstance(out[job], str) else len(out[job].problems),
                             self.tables.classes[job]["name"].lower(), job)
        return {job: out[job] for job in sorted(out, key=order)}

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        q = self.q.get().strip().lower()
        for job, ed in self.plans.items():
            name, version = self.tables.classes[job]["name"], R.class_version(self.tables, job)
            if q and q not in name.lower() and q not in job.lower() and q not in version:
                continue
            against = ed if isinstance(ed, str) else "; ".join(ed.problems)
            shared = sum(c["name"] == name for c in self.tables.classes.values()) > 1
            self.tree.insert("", "end", iid=job, text="  " + name, values=(version or ("standard" if shared else ""), against))
        self.tree.sorter.refilled()
        kids = self.tree.get_children()
        if kids:
            self.tree.selection_set(kids[0])
        self.on_pick()

    def on_pick(self):
        sel = self.tree.selection()
        ed = self.plans[sel[0]] if sel else None
        if ed is None:
            text = "No class to show."
        elif isinstance(ed, str):
            text = f"Not possible: {ed}."
        else:
            text = "\n".join(describe(self.tables, self.unit, ed, sel[0]) + ["• " + p for p in ed.problems])
        self.lbl_effect.configure(text=text)
        self.btn_ok.configure(state="normal" if ed is not None and not isinstance(ed, str) else "disabled")

    def ok(self):
        sel = self.tree.selection()
        if sel and not isinstance(self.plans[sel[0]], str):
            self.result = sel[0]
            self.win.destroy()

    def show(self):
        self.win.grab_set()
        self.win.wait_window()
        return self.result


class RDClassMixin:
    def _class_buttons(self, parent):
        bar = ttk.Frame(parent)
        self.btn_class = ttk.Button(bar, text="Change class…", command=self.class_clicked)
        self.btn_class.pack(side="right")
        self.btn_promote = ttk.Button(bar, text="Promote", command=self.promote_clicked)
        self.btn_promote.pack(side="right", padx=8)
        return bar

    def fill_class_buttons(self):
        n = self.selected_unit() if self.sess else None
        if n is None:
            self.btn_class.configure(state="disabled")
            self.btn_promote.configure(state="disabled", text="Promote")
            return
        into = self.tables.classes[self.sess.unit(self.slot, n)["job"]]["promotes"]
        self.btn_class.configure(state="normal")
        self.btn_promote.configure(state="normal" if into else "disabled",
                                   text=f"Promote to {self.tables.classes[into]['name']}…" if into else "No promotion")

    def class_clicked(self, override=False, ask=None):
        n = self.selected_unit()
        if n is None:
            return None
        pick = ClassPicker(self.root, self.sess, self.slot, n).show()
        return self.do(R.plan_class, n, pick, override=override, ask=ask) if pick else None

    def promote_clicked(self, confirm=None):
        """The game's own promotion, after showing what it brings."""
        n = self.selected_unit()
        ed = self.plan(R.plan_promote, n) if n is not None else None
        if not ed:
            return None
        u = self.sess.unit(self.slot, n)
        job = self.tables.classes[u["job"]]["promotes"]
        text = ed.text.split("; ")[0] + "\n\n" + "\n".join(describe(self.tables, u, ed, job)) + "\n\nPromote?"
        if not (confirm or (lambda t: messagebox.askyesno("Promote", t, parent=self.root)))(text):
            self.app.status.set("Nothing changed.")
            return None
        return self.commit(ed)
