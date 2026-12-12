"""The Extras tab: what the title screen offers after finishing the game or linking a Game Boy Advance.

ExtrasViewMixin is mixed into App (ui.py). The flags belong to the whole save file, not to a slot (tools/extras.py).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from . import model  # noqa: F401  (puts tools/ on sys.path)
import extras as X  # noqa: E402

GREY = "#8a8f98"


class ExtrasViewMixin:
    def _tab_extras(self):
        tab = ttk.Frame(self.notebook, padding=16)
        self.notebook.add(tab, text="Extras")
        tab.columnconfigure(0, weight=1)
        ttk.Label(tab, text="Title-screen extras", style="Big.TLabel").grid(row=0, column=0, sticky="w")
        self.lbl_extras = ttk.Label(tab, text="", style="Muted.TLabel")
        self.lbl_extras.grid(row=1, column=0, sticky="w", pady=(2, 12))
        top = ttk.Frame(tab)
        top.grid(row=2, column=0, sticky="w")
        self.btn_unlock_gba = ttk.Button(top, text="Unlock the GBA link content", style="Accent.TButton", command=self.unlock_gba)
        self.btn_unlock_gba.pack(side="left")
        ttk.Label(top, text="  both art galleries, their trial maps, and the Extras menu they sit in", style="Muted.TLabel").pack(side="left")
        box = ttk.LabelFrame(tab, text="Flags", padding=12)
        box.grid(row=3, column=0, sticky="ew", pady=14)
        self.extra_vars, self.extra_checks = [], []
        for n, (bit, text, number) in enumerate(X.FLAGS):
            var = tk.BooleanVar()
            check = ttk.Checkbutton(box, text=text, variable=var, command=self.on_extra_check)
            check.grid(row=n, column=0, sticky="w", pady=3)
            self.extra_vars.append(var)
            self.extra_checks.append(check)
        self.btn_extras_apply = ttk.Button(box, text="Apply these flags", command=self.apply_extras_clicked, state="disabled")
        self.btn_extras_apply.grid(row=len(X.FLAGS), column=0, sticky="e", pady=(8, 0))
        box.columnconfigure(0, weight=1)
        note = ("These belong to the whole memory card file, so every slot gets them. The Trial Maps entry also needs a save of a finished "
                "game on the card (the maps are played with that army). Read from the game's program and not yet tried in game.")
        self._wrap(ttk.Label(tab, text=note, style="Muted.TLabel", justify="left")).grid(row=4, column=0, sticky="ew")

    def fill_extras(self):
        if not (self.sess and self.game):
            return
        try:
            flags = X.read(bytes(self.sess.raw))
        except X.ExtrasError as e:
            self.lbl_extras.configure(text=str(e))
            return
        names = X.trial_map_names()
        for (bit, text, number), var, check in zip(X.FLAGS, self.extra_vars, self.extra_checks):
            var.set(bool(flags & bit))
            check.configure(text=f"{text}.  Trial map {number}: {names[number]}")
        open_maps = [names[n] for bit, _, n in X.FLAGS if flags & bit]
        self.lbl_extras.configure(text=("Extras menu: " + ("on" if flags & X.EXTRAS_MENU else "off (finish the game, or tick the first box)"))
                                  + "      Trial maps open: " + (", ".join(open_maps) if open_maps else "none"))
        self.btn_unlock_gba.configure(state="disabled" if flags & X.GBA == X.GBA else "normal")
        self.btn_extras_apply.configure(state="disabled")

    def chosen_extras(self):
        return sum(bit for (bit, _, _), var in zip(X.FLAGS, self.extra_vars) if var.get())

    def on_extra_check(self):
        if self.sess:
            changed = self.chosen_extras() != X.read(bytes(self.sess.raw)) & X.ALL
            self.btn_extras_apply.configure(state="normal" if changed else "disabled")

    def set_extras(self, flags):
        """Write the unlock flags into every slot of the working copy. Returns the edit, or None if nothing was done."""
        try:
            ed = X.plan(bytes(self.sess.raw), flags)
        except X.ExtrasError as e:
            messagebox.showerror("Extras", str(e))
            return None
        self.sess.commit_system(ed)
        self.log.insert("end", ed.text)
        self.log.see("end")
        self.status.set("Applied: " + ed.text + "   (not saved yet)")
        self.fill_extras()
        self.fill_save_tab()
        self.refresh_chrome()
        return ed

    def unlock_gba(self):
        if self.sess:
            self.set_extras(X.read(bytes(self.sess.raw)) & X.ALL | X.GBA)

    def apply_extras_clicked(self):
        self.set_extras(self.chosen_extras())
