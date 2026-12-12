"""The Chapter tab: move a save made between chapters to another chapter, after showing what that would do to the army.

ChapterViewMixin is mixed into App (ui.py). The edit and the forecast come from tools/chapter.py; both are read from the game's
code and scripts. Two moves have been played in game: back from a late Base save to Ch.4 (2026-12-04) and forward to Ch.19, a
chapter with a Base (2026-12-05).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from . import model
from .model import C, U

NOTE = ("Experimental, though two moves have played fine in game: back to Ch.4, and forward to Ch.19, which has a Base. "
        "The save is made into the kind the game writes when a chapter has just ended, so the chosen chapter starts from its opening scene. "
        "Army, gold, convoy, supports and story flags stay as they are. Keep your original card.")


class ChapterViewMixin:
    # ------------------------------------------------------------------------------------------------ building
    def _tab_chapter(self):
        tab = self.chapter_tab = ttk.Frame(self.notebook, padding=16)
        self.notebook.add(tab, text="Chapter")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(4, weight=1)
        ttk.Label(tab, text="Move a save to another chapter", style="Big.TLabel").grid(row=0, column=0, sticky="w")
        self.lbl_chapter_now = ttk.Label(tab, text="", style="Mid.TLabel")
        self.lbl_chapter_now.grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.lbl_chapter_why = self._wrap(ttk.Label(tab, text="", justify="left"))
        self.lbl_chapter_why.grid(row=2, column=0, sticky="ew", pady=(2, 8))
        bar = ttk.Frame(tab)
        bar.grid(row=3, column=0, sticky="ew")
        ttk.Label(bar, text="Move to").pack(side="left", padx=(0, 8))
        self.chapter_combo = ttk.Combobox(bar, state="readonly", width=42)
        self.chapter_combo.pack(side="left")
        self.chapter_combo.bind("<<ComboboxSelected>>", lambda e: self.show_chapter_preview())
        self.btn_move_chapter = ttk.Button(bar, text="Move this save", style="Accent.TButton", command=self.move_chapter_clicked,
                                           state="disabled")
        self.btn_move_chapter.pack(side="left", padx=10)
        self.btn_chapter_slot = ttk.Button(bar, text="Open a save that can be moved", command=self.open_movable_slot)
        box = ttk.Frame(tab)
        box.grid(row=4, column=0, sticky="nsew", pady=(10, 8))
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.chapter_text_box = tk.Text(box, wrap="word", height=12, relief="flat", padx=12, pady=10, font="TkDefaultFont",
                                        background="#ffffff", state="disabled")
        self.chapter_text_box.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.chapter_text_box.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.chapter_text_box.configure(yscrollcommand=scroll.set)
        self.chapter_text_box.tag_configure("head", font=self.f_mid, spacing1=8, spacing3=2)
        self.chapter_text_box.tag_configure("warn", foreground="#b3261e")
        self._wrap(ttk.Label(tab, text=NOTE, style="Muted.TLabel", justify="left")).grid(row=5, column=0, sticky="ew")
        self._chapter_ready, self._chapter_target, self._chapter_for = False, None, None
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.on_chapter_tab(), add="+")

    # ------------------------------------------------------------------------------------------------ which slots, which chapter
    def movable_slots(self):
        """Indices of the slots the game loads that were saved between chapters."""
        return [i for i, s in enumerate(self.slots) if s["role"] == "save" and s["type"] == 2 and s["resume"] in C.MOVABLE]

    def chapter_blocker(self):
        """Why the open slot cannot be moved, or None."""
        s = self.slots[self.slot_combo.current()]
        if s["type"] == 3:
            return "This is a battle suspend. Only a save made between chapters can be moved."
        if s["role"] != "save":
            return f"The game does not load this slot ({model.ROLE_TEXT[s['role']]})."
        if s["resume"] not in C.MOVABLE:
            return ("This save was made partway into a chapter (or at a special point in the story), and moving it is not supported. "
                    "Move a save made at the Base or as a chapter ended.")
        return None

    def chapter_stranded(self):
        """The open slot resumes at a Base its chapter lacks (a black screen in game)."""
        if self.chapter_blocker():
            return False
        try:
            return C.stranded(self.sv)
        except Exception:                       # unreadable chapter files are reported by the forecast
            return False

    def open_movable_slot(self):
        others = [i for i in self.movable_slots() if i != self.slot_combo.current()]
        if others:
            self.slot_combo.current(max(others, key=lambda i: self.slots[i]["counter"]))
            self.on_slot_change()

    # ------------------------------------------------------------------------------------------------ filling
    def fill_chapter(self):
        """The open slot changed. The forecast reads every chapter script, so it is only worked out while the tab is on screen."""
        self._chapter_ready = False
        self.on_chapter_tab()

    def on_chapter_tab(self):
        if self._chapter_ready or self.notebook.select() != str(self.chapter_tab) or not (self.sess and self.game and self.sv):
            return
        self._chapter_ready = True
        titles, entry = self.game.chapter_titles, self.sv.chapter
        here = (self.sv.base, id(self.sess))
        if here != self._chapter_for:
            self._chapter_for, self._chapter_target = here, None
        self.lbl_chapter_now.configure(text=f"This slot: {titles.get(entry) or model.chapter_text(entry)}")
        why, others = self.chapter_blocker(), [i for i in self.movable_slots() if i != self.slot_combo.current()]
        if why:
            listed = ", ".join(f"{model.chapter_text(self.slots[i]['chapter'], titles)} saved {self.slots[i]['when']}" for i in others)
            self.lbl_chapter_why.configure(style="Bad.TLabel", text=why + (f" Saves on this card that can be moved: {listed}." if listed
                                                                          else " This card has no save that can be moved."))
        elif self.chapter_stranded():
            self.lbl_chapter_why.configure(style="Bad.TLabel", text="This save resumes at a Base, but its chapter has none: in game the "
                                           "screen goes black after the first menu. Jorge 0.13.0 and earlier made saves like this. "
                                           "Repair it here, or move it to another chapter.")
        else:
            made = "at the Base" if self.slots[self.slot_combo.current()]["resume"] == C.RESUME_BASE else "as a chapter ended"
            self.lbl_chapter_why.configure(style="Good.TLabel", text=f"This save was made {made}, so it can be moved.")
        if why and others:
            self.btn_chapter_slot.pack(side="left")
        else:
            self.btn_chapter_slot.pack_forget()
        story = [n for n in C.ENTRIES if n in titles]
        self.chapter_combo.configure(values=[titles[n] for n in story])
        target = self._chapter_target or (entry if entry in story else story[0])
        self.chapter_combo.current(story.index(target))
        self.show_chapter_preview()

    def chosen_chapter(self):
        story = [n for n in C.ENTRIES if n in self.game.chapter_titles]
        i = self.chapter_combo.current()
        return story[i] if i >= 0 else None

    def show_chapter_preview(self):
        entry = self._chapter_target = self.chosen_chapter()
        if entry is None or not self.sv:
            return
        movable = self.chapter_blocker() is None
        repair = entry == self.sv.chapter and self.chapter_stranded()
        self.btn_move_chapter.configure(text="Repair this save" if repair else "Move this save",
                                        state="normal" if movable and (entry != self.sv.chapter or repair) else "disabled")
        box = self.chapter_text_box
        box.configure(state="normal")
        box.delete("1.0", "end")
        for text, tag in self.chapter_report(entry):
            box.insert("end", text + "\n", tag)
        box.configure(state="disabled")

    def _who(self):
        return dict(zip(self.game.names["person_id"], self.game.names["person"]))

    def chapter_report(self, entry):
        """[(line, tag)]: what moving the open slot to chapter-table entry `entry` would mean."""
        titles, who = self.game.chapter_titles, self._who()
        try:
            p = C.preview(self.sv, entry)
        except Exception as e:                  # neither an unreadable chapter file nor a fault of Jorge's own may take the editor down
            return [(f"Jorge could not work out this forecast ({type(e).__name__}: {e}). Either a chapter file could not be read or "
                     "this is a fault in Jorge.", "warn")]

        def name(person):
            return who.get(person, person)

        def when(n):
            return model.chapter_text(n, titles)

        out = [(f"Moved to {titles[entry]}", "head"), (f"Loading it should lead to {C.how_it_starts(p['base'])}.", "")]
        if p["copies"]:
            out += [("A second copy would appear", "head"),
                    ("This chapter places these on another side although they are already yours: " + ", ".join(map(name, p["copies"])), "warn")]
        if p["missing"]:
            out += [("You would be without", "head"),
                    ("They join in chapters you skip: " + ", ".join(f"{name(x)} ({when(n)})" for x, n in p["missing"]), "warn")]
        if p["later"]:
            out += [("Already with you early", "head"),
                    ("The story brings these in at this chapter or later: " + ", ".join(f"{name(x)} ({when(n)})" for x, n in p["later"]), "")]
        if not (p["copies"] or p["missing"] or p["later"]):
            out.append(("Nobody would be doubled, early or missing.", ""))
        if p["spots"]:
            out.append(("Starting places on that map, before anything you change on the preparations screen", "head"))
            out.append((",   ".join(f"{name(spot)}'s place: {name(got) if got else 'nobody'}" for spot, got in p["spots"]), ""))
        total, mine = U.roster_use(self.sv)
        out += [("Your army stays as saved", "head"),
                (f"{mine} characters (a save between chapters has room for {U.MY_LIMIT}): " + ", ".join(u[1] for u in p["army"]), "")]
        return out

    # ------------------------------------------------------------------------------------------------ moving
    def move_chapter(self, entry, override=False, ask=None):
        """Move the open slot to chapter-table entry `entry`, after listing what it costs. Returns the edit or None."""
        why = self.chapter_blocker()
        if why:
            messagebox.showerror("Chapter", why)
            return None
        if entry == self.sv.chapter and not self.chapter_stranded():
            return None
        try:
            ed = C.plan(self.sv, entry)
            p = C.preview(self.sv, entry)
        except C.ChapterError as e:
            messagebox.showerror("Chapter", str(e))
            return None
        who = self._who()
        ed.problems.append("Chapter moves are still experimental: only a few have been played. Keep your original card.")
        if p["copies"]:
            ed.problems.append("A second copy would appear of: " + ", ".join(who.get(x, x) for x in p["copies"]))
        if p["missing"]:
            ed.problems.append("You would be without: " + ", ".join(who.get(x, x) for x, _ in p["missing"]))
        ed.reshapes = True                          # the open view remembers the chapter, so it is read again
        done = self.commit_edit(ed, override, ask)
        return done

    def move_chapter_clicked(self):
        entry = self.chosen_chapter()
        if entry is not None:
            self.move_chapter(entry)
