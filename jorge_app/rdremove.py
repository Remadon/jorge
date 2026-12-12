"""Radiant Dawn: taking a character out of the save, from the window. RDRemoveMixin is mixed into RDView; rules in tools/rd_edit.py."""
import tkinter as tk
from tkinter import ttk

import rd_edit as R  # noqa: E402  (tools/ is on sys.path via model)
import rd_save as D  # noqa: E402

GREY = "#8a8f98"
NOWHERE = "nowhere: throw them away"
NOTE = ("Removing a character has not been tried in the game yet: save to a new file. \"Undo all changes\" takes it back until you save.")


class RemoveDialog:
    """Modal. show() returns dict(party, keep_items), or None."""

    def __init__(self, parent, sess, slot, number, army_words):
        self.sess, self.slot, self.number, self.result = sess, slot, number, None
        t = sess.tables
        u = sess.unit(slot, number)
        name = sess.labels(slot)[number]
        w = self.win = tk.Toplevel(parent)
        w.title("Remove character")
        w.transient(parent)
        w.resizable(False, False)
        body = ttk.Frame(w, padding=14)
        body.grid(sticky="nsew")
        ttk.Label(body, text=f"Remove {name} from this save?", style="Mid.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(body, text=f"{t.classes[u['job']]['name']}, level {u['level']}  ·  {army_words}").grid(row=1, column=0, columnspan=2, sticky="w")
        held = ", ".join(f"{t.items[u['items'][k]['item']]} ({u['items'][k]['uses']})" for k in R.carried_items(sess, slot, number))
        self.choice_var = tk.StringVar()
        if held:
            ttk.Label(body, text=f"They carry: {held}", wraplength=520, justify="left").grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
            ttk.Label(body, text="Put these into").grid(row=3, column=0, sticky="w")
            values = [f"the {p} convoy" for p in D.PARTIES] + [NOWHERE]
            self.combo = ttk.Combobox(body, textvariable=self.choice_var, values=values, state="readonly", width=34)
            self.combo.grid(row=3, column=1, sticky="w", padx=(8, 0))
            self.combo.current(R.home_party(sess, slot, number) if u["army"] in R.PLAYER_ARMIES else 3)
            self.combo.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        else:
            self.combo = None
        self.lbl_warn = ttk.Label(body, text="", style="Bad.TLabel", wraplength=540, justify="left")
        self.lbl_warn.grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(body, text=NOTE, foreground=GREY, wraplength=540, justify="left").grid(row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))
        buttons = ttk.Frame(body)
        buttons.grid(row=6, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="Cancel", command=w.destroy).pack(side="left", padx=6)
        self.btn_ok = ttk.Button(buttons, text="Remove", style="Accent.TButton", command=self.ok)
        self.btn_ok.pack(side="left")
        w.bind("<Escape>", lambda e: w.destroy())
        self.refresh()

    def choice(self):
        if self.combo is None or self.combo.current() == len(D.PARTIES):
            return dict(party=None, keep_items=False)
        return dict(party=self.combo.current(), keep_items=True)

    def refresh(self):
        try:
            ed = R.plan_remove(self.sess, self.slot, self.number, **self.choice())
        except R.RDError as e:
            self.lbl_warn.configure(text=f"Cannot do that: {e}.")
            self.btn_ok.configure(state="disabled")
            return
        self.lbl_warn.configure(text="\n".join("• " + p[0].upper() + p[1:] + "." for p in ed.problems))
        self.btn_ok.configure(state="normal", text="Remove anyway" if ed.problems else "Remove")

    def ok(self):
        self.result = self.choice()
        self.win.destroy()

    def show(self):
        self.win.grab_set()
        self.win.wait_window()
        return self.result


class RDRemoveMixin:
    def remove_unit_clicked(self):
        n = self.selected_unit()
        if n is None:
            return None
        u = self.sess.unit(self.slot, n)
        choice = RemoveDialog(self.root, self.sess, self.slot, n, self.army_words(u["army"])).show()
        if choice is None:
            return None
        ed = self.plan(R.plan_remove, n, choice["party"], choice["keep_items"])
        return self.commit(ed, override=True) if ed else None        # the dialog has already shown what speaks against it
