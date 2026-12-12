"""Radiant Dawn in the Jorge window: when the opened file is FE10_US.dat these tabs take the place of the Path of Radiance ones.

RDView keeps its own save, game tables and notebook. App (ui.py) owns the strip at the top (file names, slot selector) and the bar at
the bottom (status, Save as new file, Undo all changes) and hands over to this while a Radiant Dawn save is open.
"""
import struct
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import model
from .dolphinview import DolphinDialog, SourceDialog
from .rdclass import RDClassMixin
from .rdlevel import RDLevelMixin
from .rdpics import RDPics
from .rdremove import RDRemoveMixin
from .rdskills import RDSkillsMixin
from .tables import on_row_double_click, sortable
import dolphin  # noqa: E402  (tools/ is on sys.path via model)
import rd_data  # noqa: E402
import rd_edit as R  # noqa: E402
import rd_levelup as L  # noqa: E402
import rd_save as D  # noqa: E402

GREY = "#8a8f98"
HERE = Path(__file__).resolve().parent
ARMY_SHORT = {0: "On the map", 1: "Enemy", 2: "Army 2", 3: "Partner", 7: "Set aside", 8: "Dawn Brigade", 9: "Crimea", 10: "Greil"}
ARMY_ORDER = (0, 8, 9, 10, 7, 3, 2, 1)
SHOW = (("Your characters", (0, 7, 8, 9, 10)), ("In this battle", (0, 1, 2, 3)), ("Enemies", (1,)), ("Partners", (3,)), ("Everyone", None))
GAME_ID, REVISION = "RFEE01", 1
UNTRIED = "Edited Radiant Dawn saves have not been tried in the game yet."


class RDView(RDClassMixin, RDLevelMixin, RDRemoveMixin, RDSkillsMixin):
    def __init__(self, app, parent):
        self.app, self.root = app, app.root
        self.tables = None
        self.pics = None
        self.sess = None
        self.path = None
        self.slot = None
        self.slots = []
        self.picker_items = []
        self._shown = None                                    # whose details are on show
        self.frame = ttk.Frame(parent)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(0, weight=1)
        self.notebook = ttk.Notebook(self.frame)
        self.notebook.grid(row=0, column=0, sticky="nsew")
        self._tab_units()
        self._tab_armies()
        self._tab_changes()
        self._tab_save()

    # ------------------------------------------------------------------------------------------------ building
    def army_words(self, army):
        return ARMY_SHORT.get(army, f"army {army}")

    def _wrap(self, parent, **kw):
        return self.app._wrap(ttk.Label(parent, justify="left", **kw))

    def _tab_units(self):
        tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Units")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        top = ttk.Frame(tab)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        ttk.Label(top, text="Show").pack(side="left")
        self.show_var = tk.StringVar(value=SHOW[0][0])
        box = self.show_combo = ttk.Combobox(top, textvariable=self.show_var, state="readonly", width=18, values=[s[0] for s in SHOW])
        box.pack(side="left", padx=(6, 18))
        box.bind("<<ComboboxSelected>>", lambda e: self.fill_units(keep=self.selected_unit()))
        ttk.Label(top, text="Search").pack(side="left")
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *a: self.fill_units(keep=self.selected_unit()))
        ttk.Entry(top, textvariable=self.search, width=22).pack(side="left", padx=6)
        self.lbl_count = ttk.Label(top, text="", style="Muted.TLabel")
        self.lbl_count.pack(side="right")
        cols = (("army", "Army", 100), ("cls", "Class", 130), ("lv", "Lv", 36), ("exp", "Exp", 40), ("hp", "HP", 62), ("str", "Str", 38),
                ("mag", "Mag", 40), ("skl", "Skl", 38), ("spd", "Spd", 40), ("lck", "Lck", 38), ("def", "Def", 38), ("res", "Res", 38),
                ("gauge", "Gauge", 52), ("held", "Equipped", 120))
        tree = self.units_tree = ttk.Treeview(tab, columns=[c[0] for c in cols], show="tree headings", selectmode="browse", height=3,
                                              style="RDUnits.Treeview")
        ttk.Style().configure("RDUnits.Treeview", rowheight=30)
        tree.heading("#0", text="Unit")
        tree.column("#0", width=170, stretch=False)
        for c, heading, width in cols:
            tree.heading(c, text=heading)
            tree.column(c, width=width, anchor="w" if c in ("army", "cls", "held") else "center", stretch=c == "cls")
        sb = ttk.Scrollbar(tab, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.grid(row=1, column=0, sticky="nsew")
        sb.grid(row=1, column=1, sticky="ns")
        sortable(tree)
        self._held_width = int(tree.column("held", "width"))
        tree.bind("<Configure>", lambda e: self._fit_columns(e.width))
        tree.bind("<<TreeviewSelect>>", lambda e: self.on_unit_select())
        head = ttk.Frame(tab)
        head.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(5, 1))
        self.btn_remove_unit = ttk.Button(head, text="Remove from save…", command=self.remove_unit_clicked)
        self.btn_remove_unit.pack(side="right", padx=(8, 0))
        self._class_buttons(head).pack(side="right")
        self.lbl_face = ttk.Label(head)
        self.lbl_face.pack(side="left", padx=(0, 8))
        self.lbl_unit = ttk.Label(head, text="", style="Mid.TLabel")
        self.lbl_unit.pack(side="left")
        nb = self.unit_nb = ttk.Notebook(tab)
        nb.grid(row=3, column=0, columnspan=2, sticky="ew")
        self._page_stats(nb)
        self._page_ranks(nb)
        self._page_items(nb)
        self._page_skills(nb)

    def _fit_columns(self, width):
        """Give the class column what the others leave. In a narrow window the gauge column (also shown in the details below) goes, and
        the last column gives some up, so class names stay readable."""
        tree = self.units_tree
        every = tuple(tree.cget("columns"))

        def room(names):
            return sum(int(tree.column(c, "width")) for c in names)

        others = room(("#0",) + tuple(c for c in every if c not in ("cls", "held")))      # the sort arrows have widened some of these
        shown = every
        if width - others - self._held_width < 110:
            shown = tuple(c for c in every if c != "gauge")
            others -= room(("gauge",))
        tree.configure(displaycolumns=shown)
        spare = width - others - 4
        held = max(80, min(self._held_width, spare - 110))
        tree.column("held", width=held)
        tree.column("cls", width=max(60, spare - held))

    def _page_stats(self, nb):
        pg = ttk.Frame(nb, padding=10)
        nb.add(pg, text="Stats")
        row = ttk.Frame(pg)
        row.grid(row=0, column=0, columnspan=9, sticky="w")
        self.basic_vars, self.basic_boxes = {}, {}
        for key, text, top in (("level", "Level", 127), ("exp", "Experience", 127), ("hp", "Current HP", 255), ("gauge", "Laguz gauge", 127)):
            ttk.Label(row, text=text).pack(side="left", padx=(0, 4))
            v = self.basic_vars[key] = tk.StringVar()
            box = self.basic_boxes[key] = ttk.Spinbox(row, from_=0, to=top, textvariable=v, width=5, justify="center")
            box.pack(side="left", padx=(0, 14))
        self.btn_basic = ttk.Button(row, text="Apply", style="Accent.TButton", command=self.basic_clicked)
        self.btn_basic.pack(side="left")
        ttk.Separator(pg, orient="horizontal").grid(row=1, column=0, columnspan=9, sticky="ew", pady=4)
        self.stat_vars, self.stat_caps, self.stat_rates = [], [], []
        for i, name in enumerate(D.STATS):
            title = ttk.Label(pg, text=name)
            title.grid(row=2, column=i, padx=6)
            self.stat_rates.append(title)                             # shows the name and the growth rate
            v = tk.StringVar()
            self.stat_vars.append(v)
            ttk.Spinbox(pg, from_=0, to=255, textvariable=v, width=5, justify="center").grid(row=3, column=i, padx=6)
            cap = ttk.Label(pg, text="", foreground=GREY)
            cap.grid(row=4, column=i)
            self.stat_caps.append(cap)
        bar = ttk.Frame(pg)
        bar.grid(row=6, column=0, columnspan=9, sticky="w", pady=(4, 0))
        self.btn_stats = ttk.Button(bar, text="Apply stats", style="Accent.TButton", command=self.stats_clicked)
        self.btn_stats.pack(side="left")
        ttk.Button(bar, text="Reset", command=self.on_unit_select).pack(side="left", padx=8)
        self.btn_levels = ttk.Button(bar, text="Simulate level-ups…", command=self.levels_clicked)
        self.btn_levels.pack(side="left", padx=8)
        pg.columnconfigure(8, weight=1)
        self.lbl_stat_note = self._wrap(pg, foreground=GREY)
        self.lbl_stat_note.grid(row=7, column=0, columnspan=9, sticky="ew", pady=(4, 0))

    def _page_ranks(self, nb):
        pg = ttk.Frame(nb, padding=(10, 6))
        nb.add(pg, text="Weapon ranks")
        self.rank_vars, self.rank_boxes, self.rank_notes = [], [], []
        for i, name in enumerate(D.WEAPONS):
            col, row = i % 6, (i // 6) * 3
            ttk.Label(pg, text=name).grid(row=row, column=col, padx=14)
            v = tk.StringVar()
            box = ttk.Combobox(pg, textvariable=v, values=R.RANKS, state="readonly", width=4, justify="center")
            box.grid(row=row + 1, column=col, padx=14)
            note = ttk.Label(pg, text="", foreground=GREY)
            note.grid(row=row + 2, column=col, pady=(0, 4))
            self.rank_vars.append(v)
            self.rank_boxes.append(box)
            self.rank_notes.append(note)
        bar = ttk.Frame(pg)
        bar.grid(row=6, column=0, columnspan=7, sticky="w", pady=(4, 0))
        ttk.Button(bar, text="Apply ranks", style="Accent.TButton", command=self.ranks_clicked).pack(side="left")
        ttk.Button(bar, text="Reset", command=self.on_unit_select).pack(side="left", padx=8)
        ttk.Label(bar, text="A new rank starts at the least experience that earns it.", foreground=GREY).pack(side="left", padx=8)
        pg.columnconfigure(6, weight=1)

    def _item_table(self, parent, first, height):
        tree = ttk.Treeview(parent, columns=("pos", "kind", "uses", "flag"), show="tree headings", selectmode="browse", height=height,
                            style="Icons.Treeview")
        for c, heading, width, anchor in (("#0", "Item", 240, "w"), ("pos", first, 56, "center"), ("kind", "Type", 90, "w"),
                                          ("uses", "Uses (now / max)", 130, "center"), ("flag", "", 160, "w")):
            tree.heading(c, text=heading)
            tree.column(c, width=width, anchor=anchor, stretch=c == "#0")
        sortable(tree)
        return tree

    def _page_items(self, nb):
        pg = ttk.Frame(nb, padding=10)
        nb.add(pg, text="Items")
        pg.columnconfigure(0, weight=1)
        tree = self.inv_tree = self._item_table(pg, "Place", 4)
        sb = ttk.Scrollbar(pg, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.grid(row=0, column=0, sticky="ew")
        sb.grid(row=0, column=1, sticky="ns")
        tree.bind("<<TreeviewSelect>>", lambda e: self.on_item_select())
        bar = ttk.Frame(pg)
        bar.grid(row=0, column=2, sticky="n", padx=(10, 0))
        self.btn_equip = ttk.Button(bar, text="Equip", command=self.equip_clicked)
        self.btn_add = ttk.Button(bar, text="Add item…", style="Accent.TButton", command=self.add_clicked)
        self.btn_uses = ttk.Button(bar, text="Set uses…", command=self.uses_clicked)
        self.btn_remove = ttk.Button(bar, text="Remove", command=self.remove_clicked)
        for b in (self.btn_equip, self.btn_add, self.btn_uses, self.btn_remove):
            b.pack(fill="x", pady=2)

    def _tab_armies(self):
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Gold & Convoys")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)
        box = ttk.LabelFrame(tab, text="Gold and Bonus EXP", padding=12)
        box.grid(row=0, column=0, columnspan=2, sticky="ew")
        box.columnconfigure(7, weight=1)
        self.gold_vars, self.bonus_vars = [], []
        for i, party in enumerate(D.PARTIES):
            ttk.Label(box, text=party, style="Mid.TLabel").grid(row=i, column=0, sticky="w", padx=(0, 20), pady=3)
            for k, (label, store, action) in enumerate((("Gold", self.gold_vars, self.gold_clicked), ("Bonus EXP", self.bonus_vars, self.bonus_clicked))):
                ttk.Label(box, text=label).grid(row=i, column=1 + 3 * k, padx=(0, 6))
                v = tk.StringVar()
                store.append(v)
                ent = ttk.Entry(box, textvariable=v, width=12, justify="right")
                ent.grid(row=i, column=2 + 3 * k)
                ent.bind("<Return>", lambda e, n=i, f=action: f(n))
                ttk.Button(box, text="Set", command=lambda n=i, f=action: f(n)).grid(row=i, column=3 + 3 * k, padx=(8, 28))
        self.lbl_money = self._wrap(box, foreground=GREY)
        self.lbl_money.grid(row=3, column=0, columnspan=8, sticky="ew", pady=(8, 0))
        head = ttk.Frame(tab)
        head.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(14, 6))
        ttk.Label(head, text="Convoy", style="Mid.TLabel").pack(side="left", padx=(0, 14))
        self.party = tk.IntVar(value=0)
        self.party_buttons = []
        for i, party in enumerate(D.PARTIES):
            b = ttk.Radiobutton(head, text=party, value=i, variable=self.party, command=self.fill_convoy)
            b.pack(side="left", padx=6)
            self.party_buttons.append(b)
        tree = self.convoy_tree = self._item_table(tab, "Place", 12)
        sb = ttk.Scrollbar(tab, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.grid(row=2, column=0, sticky="nsew")
        sb.grid(row=2, column=1, sticky="ns")
        tree.bind("<<TreeviewSelect>>", lambda e: self.on_convoy_select())
        on_row_double_click(tree, self.convoy_uses_clicked)
        bar = ttk.Frame(tab)
        bar.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.btn_cadd = ttk.Button(bar, text="Add item…", command=self.convoy_add_clicked)
        self.btn_cadd.pack(side="left")
        self.btn_cuses = ttk.Button(bar, text="Change uses…", command=self.convoy_uses_clicked)
        self.btn_cuses.pack(side="left", padx=8)
        self.btn_cremove = ttk.Button(bar, text="Remove", command=self.convoy_remove_clicked)
        self.btn_cremove.pack(side="left")

    def _tab_changes(self):
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Changes")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        ttk.Label(tab, text="Everything changed since the file was opened, oldest first. Nothing is written until you Save as new file.",
                  style="Muted.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.log = tk.Listbox(tab, activestyle="none", borderwidth=1, relief="solid", highlightthickness=0)
        self.log.grid(row=1, column=0, sticky="nsew")

    def _tab_save(self):
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Save")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        self.lbl_savefile = ttk.Label(tab, text="", style="Muted.TLabel")
        self.lbl_savefile.grid(row=0, column=0, sticky="w", pady=(0, 6))
        cols = (("slot", "Slot", 60), ("chapter", "Chapter", 260), ("turn", "Turn", 60), ("state", "Checksum", 360))
        tree = self.slot_tree = ttk.Treeview(tab, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        for c, heading, width in cols:
            tree.heading(c, text=heading)
            tree.column(c, width=width, anchor="w", stretch=c == "state")
        tree.grid(row=1, column=0, sticky="nsew")
        on_row_double_click(tree, self.pick_slot_from_tree)
        note = self._wrap(tab, foreground=GREY)
        note.configure(text="Radiant Dawn keeps all its files in one FE10_US.dat. Double-click a row to work on that slot; the others stay "
                            "byte for byte the same. To try an edited file, close Dolphin, keep a copy of your own FE10_US.dat, and put "
                            "the new one in its place. " + UNTRIED)
        note.grid(row=2, column=0, sticky="ew", pady=(6, 0))

    # ------------------------------------------------------------------------------------------------ game data
    def ask_source(self):
        return SourceDialog(self.root).show()

    def ask_dolphin(self, offer, reason, found=()):
        return DolphinDialog(self.root, offer, reason, found).show()

    def _browse(self, picker, **kw):
        last = self.app.settings.get("rd_game_path")
        return picker(initialdir=str(Path(last).parent) if last else str(Path.home()), **kw)

    def choose_disc(self):
        p = self._browse(filedialog.askopenfilename, title="Choose your Radiant Dawn disc image",
                         filetypes=[("Wii disc image", " ".join("*" + s for s in dolphin.DISC_SUFFIXES)), ("All files", "*")])
        return bool(p) and self.load_game(p)

    def choose_game(self):
        p = self._browse(filedialog.askdirectory, title="Choose Radiant Dawn's extracted files (the DATA folder)")
        return bool(p) and self.load_game(p)

    def choose_tool(self):
        """Let the user point at dolphin-tool (or DolphinTool.exe); it is remembered."""
        p = filedialog.askopenfilename(title="Choose Dolphin's tool (dolphin-tool, or DolphinTool.exe)", initialdir=str(Path.home()))
        if not p:
            return False
        try:
            tool = dolphin.chosen_tool(p)
        except dolphin.DolphinError as e:
            messagebox.showerror("Dolphin's tool", str(e))
            return False
        self.app.settings["dolphin_tool"] = str(tool)
        model.save_settings(self.app.settings)
        self.app.status.set(f"Dolphin's tool: {tool}")
        return True

    def find_tools(self):
        return dolphin.find(self.app.settings.get("dolphin_tool"))

    def get_dolphin(self):
        """Offer to fetch Dolphin, or to be shown where its tool is. True if there is something new to try."""
        offer, reason = dolphin.offer()
        answer = self.ask_dolphin(offer, reason)
        if answer == "choose":
            return self.choose_tool()
        if answer is None:
            return False
        self.app.status.set(f"Dolphin is ready: {answer.describe()}")
        return True

    def show_dolphin(self):
        """The menu entry: say what Jorge uses, or help to get it."""
        found = self.find_tools()
        if not found:
            return self.get_dolphin()
        return self.ask_dolphin(None, None, found) == "choose" and self.choose_tool()

    def _from_disc(self, disc, quiet):
        """The tables from a disc image, or None if the user chose not to get Dolphin's tool (or `quiet` and there is none)."""
        header = dolphin.disc_header(disc)
        if header:
            dolphin.check_game(header)                         # the wrong disc is refused before any talk of Dolphin
        tools = self.find_tools()
        if not tools:
            if quiet or not self.get_dolphin():
                return None
            tools = self.find_tools()
        self.app.status.set("Reading Radiant Dawn from the disc image…")
        self.root.update_idletasks()
        try:
            return dolphin.load_radiant_dawn(disc, tools)
        except dolphin.TooOld as e:
            if quiet:
                raise
            messagebox.showwarning("Dolphin is too old", str(e))
            return dolphin.load_radiant_dawn(disc, self.find_tools()) if self.get_dolphin() else None

    def load_game(self, source, quiet=False, remember=True):
        """`source`: a disc image, or a folder extracted from one."""
        try:
            if Path(source).is_file():
                tables = self._from_disc(source, quiet)
                if tables is None:
                    return False
            else:
                tables = rd_data.Data(source)
        except (dolphin.DolphinError, rd_data.DataError, OSError, ValueError, KeyError, struct.error) as e:
            if not quiet:
                messagebox.showerror("Radiant Dawn game files", str(e))
            return False
        self.tables = tables
        self.pics = RDPics(self.root, tables)
        self.picker_items = [dict(id=n + 1, name=v["name"], kind=v["kind"], max_uses=v["max_uses"], internal=k)
                             for n, (k, v) in enumerate(tables.item_info.items())]
        if remember:
            self.app.settings["rd_game_path"] = str(source)
            model.save_settings(self.app.settings)
        self.app.status.set(f"Radiant Dawn game data loaded from {Path(tables.source).name}")
        if self.sess:
            self.sess.tables = tables
            self.sess._parsed.clear()
            self.fill_all()
        self.app.refresh_chrome()
        return True

    def ensure_game(self, quiet=False):
        if self.tables:
            return True
        remembered = self.app.settings.get("rd_game_path")
        if remembered and Path(remembered).exists() and self.load_game(remembered, quiet=quiet):
            return True
        bundled = HERE.parent / "disc10" / "DATA"                      # an extraction inside Jorge's own folder
        if bundled.is_dir() and self.load_game(bundled, quiet=True, remember=False):
            return True
        if quiet:
            return False
        choice = self.ask_source()
        if choice == "disc":
            return self.choose_disc()
        return choice == "folder" and self.choose_game()

    def game_text(self):
        """(one line saying where the tables came from, is it the version Jorge was checked against)."""
        t = self.tables
        ok = t.game_id in (GAME_ID, "unknown") and t.revision in (REVISION, None)
        mark = "ok" if ok else f"{t.game_id} revision {t.revision}: unverified version"
        return f"Radiant Dawn, {t.source}  [{mark}]", ok

    # ------------------------------------------------------------------------------------------------ loading
    def load(self, path, raw, quiet=False):
        if not self.ensure_game(quiet):
            return False
        try:
            sess = R.Session(raw, self.tables)
            used = sess.used()
            if not used:
                raise ValueError("This Radiant Dawn save has no used slots.")
            readable = []
            for i in used:
                try:
                    sess.slot(i)
                    readable.append(i)
                except R.RDError:
                    pass
            if not readable:
                raise ValueError("None of the slots in this file could be read.")
        except (ValueError, R.RDError) as e:
            if not quiet:
                messagebox.showerror("Open save", str(e))
            return False
        self.sess, self.path, self.slots = sess, str(path), readable
        newest = max(readable, key=lambda i: (sess.info["slots"][i]["ok"], sess.slot_bytes(i)[0x20:0x28]))
        self.slot = newest
        app = self.app
        app.mode, app.sess, app.sv, app.slots, app.save_path = "rd", None, None, [], None
        app.settings["save_dir"] = str(Path(path).parent)
        model.save_settings(app.settings)
        self.search.set("")
        self.show_var.set(SHOW[0][0])
        self.party.set(self._current_party())
        self.fill_all()
        app.status.set(f"Opened {Path(path).name}" + ("" if sess.info["system_ok"] else "  (its system block has a bad checksum)"))
        app.refresh_chrome()
        return True

    def close(self):
        self.sess = self.path = self.slot = None

    @property
    def modified(self):
        return bool(self.sess and self.sess.modified)

    def _chapter(self, slot):
        got = self.sess.slot(slot)
        return self.tables.chapters.get(got["chapter"], dict(title=f"chapter {got['chapter']}", army=0)), got

    def _current_party(self):
        army = self._chapter(self.slot)[0]["army"]
        return army if army in (0, 1, 2) else 2

    def slot_label(self, slot):
        chapter, got = self._chapter(slot)
        party = chapter["army"] if chapter["army"] in (0, 1, 2) else 2
        mine = sum(u["army"] in (0, 7, 8, 9, 10) for u in got["units"])
        bad = "" if self.sess.info["slots"][slot]["ok"] else "BAD CHECKSUM   ·   "
        return f"{bad}slot {slot}   ·   {chapter['title']}   ·   turn {got['turn']}   ·   {mine} of your characters   ·   {D.PARTIES[party]} gold {got['gold'][party]:,}"

    def on_slot_change(self):
        i = self.app.slot_combo.current()
        if 0 <= i < len(self.slots):
            self.slot = self.slots[i]
            self.party.set(self._current_party())
            self.fill_all()
            self.app.refresh_chrome()

    def pick_slot_from_tree(self):
        sel = self.slot_tree.selection()
        if sel:
            self.app.slot_combo.current(self.slots.index(int(sel[0])))
            self.on_slot_change()
            self.notebook.select(0)

    def refresh_chrome(self):
        app = self.app
        text, ok = self.game_text()
        app.lbl_game.configure(text=f"Game data: {text}", style="Good.TLabel" if ok else "Bad.TLabel")
        app.lbl_save.configure(text=f"Save: {self.path}", style="TLabel")
        good = self.sess.info["slots"][self.slot]["ok"]
        on_map = any(u["army"] == 0 for u in self.sess.slot(self.slot)["units"])
        app.lbl_slot_note.configure(text=("saved during a battle" if on_map else "between battles") if good else
                                    "WARNING: bad checksum; the game would not load this slot", style="Muted.TLabel" if good else "Bad.TLabel")
        self.frame.tkraise()
        for button in (app.btn_save, app.btn_revert):
            button.configure(state="normal" if self.modified else "disabled")
        app.root.title(f"{'* ' if self.modified else ''}Jorge: Radiant Dawn save editor")

    # ------------------------------------------------------------------------------------------------ filling
    def fill_all(self, keep=None):
        keep = self.selected_unit() if keep is None else keep
        self.app.slot_combo["values"] = [self.slot_label(i) for i in self.slots]
        self.app.slot_combo.current(self.slots.index(self.slot))
        self.fill_units(keep=keep)
        self.fill_armies()
        self.fill_save_tab()
        self.log.delete(0, "end")
        for line in self.sess.log:
            self.log.insert("end", line)
        self.log.see("end")

    def selected_unit(self):
        sel = self.units_tree.selection()
        return int(sel[0]) if sel else None

    def _item_name(self, it):
        name = self.tables.items.get(it["item"], it["item"])
        return f"{it['forged'][0]} ({name})" if it["forged"] else name

    def fill_units(self, keep=None):
        tree = self.units_tree
        tree.delete(*tree.get_children())
        if not self.sess:
            return
        wanted = dict(SHOW)[self.show_var.get()]
        query = self.search.get().strip().lower()
        labels = self.sess.labels(self.slot)
        units = self.sess.slot(self.slot)["units"]
        shown = 0
        for u in sorted(units, key=lambda u: (ARMY_ORDER.index(u["army"]) if u["army"] in ARMY_ORDER else 99, u["slot"])):
            info = R.unit_info(self.sess, self.slot, u["slot"])
            army = ARMY_SHORT.get(u["army"], f"army {u['army']}")
            if wanted is not None and u["army"] not in wanted:
                continue
            if query and query not in info["name"].lower() and query not in info["cls"]["name"].lower():
                continue
            held = next((self._item_name(i) for i in u["items"] if i and i["flags"] & D.ITEM_EQUIPPED), "-")
            tree.insert("", "end", iid=str(u["slot"]), text="  " + labels[u["slot"]], image=self.pics.portrait(u["person"], 28),
                        values=(army, info["cls"]["name"], u["level"], u["exp"], f"{u['hp']} / {info['stats'][0]}", *info["stats"][1:],
                                u["gauge"] if info["laguz"] else "", held))
            shown += 1
        tree.sorter.refilled()
        self.lbl_count.configure(text=f"{shown} of {len(units)} characters")
        rows = tree.get_children()
        if keep is not None and str(keep) in rows:
            tree.selection_set(str(keep))
            tree.see(str(keep))
        elif rows:
            tree.selection_set(rows[0])
        self.on_unit_select()

    def on_unit_select(self):
        n = self.selected_unit()
        chosen = self.selected_item() if n == self._shown else None        # a refill of the same character keeps the item picked
        self._shown = n
        self.inv_tree.delete(*self.inv_tree.get_children())
        if n is None or not self.sess:
            self.lbl_unit.configure(text="No character selected")
            self.lbl_face.configure(image="")
            for v in list(self.basic_vars.values()) + self.stat_vars + self.rank_vars:
                v.set("")
            for title, name in zip(self.stat_rates, D.STATS):
                title.configure(text=name)
            for b in (self.btn_basic, self.btn_stats, self.btn_levels, self.btn_equip, self.btn_add, self.btn_uses, self.btn_remove,
                      self.btn_remove_unit):
                b.configure(state="disabled")
            self.fill_skills()
            self.fill_class_buttons()
            return
        info = R.unit_info(self.sess, self.slot, n)
        u = info["unit"]
        self.lbl_face.configure(image=self.pics.portrait(u["person"], 48))
        tile = f"  ·  tile {u['pos'][0]}, {u['pos'][1]}" if u["pos"] != (0, 0) else ""
        self.lbl_unit.configure(text=f"{info['name']}  ·  {info['cls']['name']}  ·  {ARMY_SHORT.get(u['army'], u['army'])}{tile}")
        for key, v in self.basic_vars.items():
            v.set(str(info[key]) if key != "gauge" or info["laguz"] else "")
        self.basic_boxes["gauge"].configure(state="normal" if info["laguz"] else "disabled")
        for v, cap, value, top in zip(self.stat_vars, self.stat_caps, info["stats"], info["caps"]):
            v.set(str(value))
            cap.configure(text=f"max {top}")
        for title, name, value in zip(self.stat_rates, D.STATS, L.growths(self.tables, u)):
            title.configure(text=f"{name}  {value}%")
        self.lbl_stat_note.configure(text=(
            f"The percentage is the growth rate. A stat above the {info['cls']['name']} cap asks first, and the game pulls it back. "
            f"Level goes to {info['level_max']}" + (f" and the gauge to {R.GAUGE_MAX}." if info["laguz"] else ".")))
        for i, (v, box, note) in enumerate(zip(self.rank_vars, self.rank_boxes, self.rank_notes)):
            usable = info["max_ranks"][i] != "-" or info["ranks"][i] != "-"
            v.set(info["ranks"][i])
            box.configure(state="readonly" if usable else "disabled")
            note.configure(text=f"max {info['max_ranks'][i]}" if info["max_ranks"][i] != "-" else "not for this class")
        for b in (self.btn_basic, self.btn_stats, self.btn_levels, self.btn_remove_unit):
            b.configure(state="normal")
        for pos, it in enumerate(u["items"]):
            if not it:
                continue
            table = self.tables.item_info[it["item"]]
            if it["flags"] & D.ITEM_EQUIPPED:
                flag = "equipped"
            else:
                flag = "cannot use" if R.item_problem(self.sess, self.slot, n, it["item"]) else ""
            if it["forged"]:
                flag = (flag + ", forged").lstrip(", ")
            self.inv_tree.insert("", "end", iid=str(pos), text="  " + self._item_name(it), image=self.pics.item_named(it["item"]),
                                 values=(pos + 1, table["kind"], f"{it['uses']} / {table['max_uses']}", flag))
        self.inv_tree.sorter.refilled()
        self.btn_add.configure(state="normal" if any(i is None for i in u["items"]) else "disabled")
        if chosen is not None and self.inv_tree.exists(str(chosen)):
            self.inv_tree.selection_set(str(chosen))
        self.on_item_select()
        self.fill_skills()
        self.fill_class_buttons()

    def selected_item(self):
        sel = self.inv_tree.selection()
        return int(sel[0]) if sel else None

    def on_item_select(self):
        n, pos = self.selected_unit(), self.selected_item()
        it = self.sess.unit(self.slot, n)["items"][pos] if n is not None and pos is not None else None
        held = bool(it) and bool(it["flags"] & D.ITEM_EQUIPPED)
        can = held or (bool(it) and self.tables.item_info[it["item"]]["kind"] in R.EQUIPPABLE)
        self.btn_equip.configure(text="Unequip" if held else "Equip", state="normal" if can else "disabled")
        for b in (self.btn_uses, self.btn_remove):
            b.configure(state="normal" if it else "disabled")

    def fill_armies(self):
        got = self.sess.slot(self.slot)
        for i in range(3):
            self.gold_vars[i].set(str(got["gold"][i]))
            self.bonus_vars[i].set(f"{got['bonus'][i]:g}")
        chapter = self._chapter(self.slot)[0]
        used = {0: "the Dawn Brigade's", 1: "Crimea's", 2: "the Greil Mercenaries'", 3: "Crimea's and the Greil Mercenaries' together",
                4: "all three together"}.get(chapter["army"], "unknown")
        self.lbl_money.configure(text=f"This chapter ({chapter['title']}) uses {used}. The game limits the three armies together to "
                                      f"{R.GOLD_MAX:,} gold and {R.BONUS_MAX:,} bonus EXP.")
        for i, b in enumerate(self.party_buttons):
            b.configure(text=f"{D.PARTIES[i]} ({sum(bool(x) for x in got['convoys'][i])})")
        self.fill_convoy()

    def fill_convoy(self):
        tree = self.convoy_tree
        keep = tree.selection()
        tree.delete(*tree.get_children())
        if not self.sess:
            return
        for pos, it in enumerate(self.sess.slot(self.slot)["convoys"][self.party.get()]):
            if not it:
                continue
            table = self.tables.item_info[it["item"]]
            tree.insert("", "end", iid=str(pos), text="  " + self._item_name(it), image=self.pics.item_named(it["item"]),
                        values=(pos + 1, table["kind"], f"{it['uses']} / {table['max_uses']}", "forged" if it["forged"] else ""))
        tree.sorter.refilled()
        if keep and keep[0] in tree.get_children():
            tree.selection_set(keep[0])
        self.on_convoy_select()

    def selected_convoy(self):
        sel = self.convoy_tree.selection()
        return int(sel[0]) if sel else None

    def on_convoy_select(self):
        has = self.selected_convoy() is not None
        for b in (self.btn_cuses, self.btn_cremove):
            b.configure(state="normal" if has else "disabled")

    def fill_save_tab(self):
        tree = self.slot_tree
        tree.delete(*tree.get_children())
        self.lbl_savefile.configure(text=self.path)
        for i in self.slots:
            chapter, got = self._chapter(i)
            state = "edited: recalculated when you save" if i in self.sess.dirty else "ok" if self.sess.info["slots"][i]["ok"] else "BAD"
            tree.insert("", "end", iid=str(i), values=(i, chapter["title"], got["turn"], state))

    # ------------------------------------------------------------------------------------------------ editing
    def commit(self, ed, override=False, ask=None):
        """Apply a planned edit once any rule it bends has been accepted. Returns it, or None if nothing was done."""
        if ed.problems and not override:
            if not (ask or self.app._ask_override)(ed.problems):
                self.app.status.set("Nothing changed.")
                return None
        try:
            self.sess.apply(ed)
        except R.RDError as e:
            messagebox.showerror("Cannot do that", str(e))
            return None
        self.fill_all()
        self.app.status.set("Applied: " + ed.text + "   (not saved yet)")
        self.app.refresh_chrome()
        return ed

    def plan(self, fn, *args):
        try:
            return fn(self.sess, self.slot, *args)
        except R.RDError as e:
            messagebox.showerror("Cannot do that", str(e))
            return None

    def do(self, fn, *args, override=False, ask=None):
        ed = self.plan(fn, *args)
        return self.commit(ed, override, ask) if ed else None

    def _number(self, text, what, kind=int):
        try:
            return kind(str(text).replace(",", "").replace(" ", ""))
        except ValueError:
            messagebox.showerror(what, f"Type {what.lower()} as a number.")
            return None

    def basic_clicked(self, override=False, ask=None):
        """Level, experience, current HP and gauge: whichever were changed, as one edit."""
        n = self.selected_unit()
        if n is None:
            return None
        info = R.unit_info(self.sess, self.slot, n)
        edits = []
        for key, text, fn in (("level", "Level", R.plan_level), ("exp", "Experience", R.plan_exp), ("hp", "Current HP", R.plan_hp),
                              ("gauge", "Laguz gauge", R.plan_gauge)):
            if key == "gauge" and not info["laguz"]:
                continue
            value = self._number(self.basic_vars[key].get(), text)
            if value is None:
                return None
            if value == info[key]:
                continue
            ed = self.plan(fn, n, value)
            if not ed:
                return None
            edits.append(ed)
        if not edits:
            self.app.status.set("Nothing changed.")
            return None
        whole = R.Edit(self.slot, "; ".join(e.text for e in edits))
        for e in edits:
            whole.writes += e.writes
            whole.problems += e.problems
        return self.commit(whole, override, ask)

    def stats_clicked(self, override=False, ask=None):
        n = self.selected_unit()
        if n is None:
            return None
        values = [self._number(v.get(), name) for v, name in zip(self.stat_vars, D.STATS)]
        if any(v is None for v in values):
            return None
        if values == R.unit_info(self.sess, self.slot, n)["stats"]:
            self.app.status.set("Nothing changed.")
            return None
        return self.do(R.plan_stats, n, values, override=override, ask=ask)

    def ranks_clicked(self, override=False, ask=None):
        n = self.selected_unit()
        if n is None:
            return None
        now = R.unit_info(self.sess, self.slot, n)["ranks"]
        changes = {i: v.get() for i, v in enumerate(self.rank_vars) if v.get() != now[i]}
        if not changes:
            self.app.status.set("Nothing changed.")
            return None
        return self.do(R.plan_ranks, n, changes, override=override, ask=ask)

    def _pick_item(self, title):
        picker = self.app.ItemPicker(self.root, self.picker_items, self.pics)
        picker.win.title(title)
        pick = picker.show()
        return (pick[0]["internal"], pick[1]) if pick else None

    def add_clicked(self):
        n = self.selected_unit()
        pick = self._pick_item("Give an item") if n is not None else None
        if pick:
            self.do(R.plan_item_add, n, *pick)

    def equip_clicked(self, override=False, ask=None):
        n, pos = self.selected_unit(), self.selected_item()
        if n is None or pos is None:
            return None
        held = self.sess.unit(self.slot, n)["items"][pos]["flags"] & D.ITEM_EQUIPPED
        done = self.do(R.plan_item_unequip if held else R.plan_item_equip, n, pos, override=override, ask=ask)
        if done:                                                      # an equipped weapon has moved to the first place
            self.inv_tree.selection_set(str(pos if held else 0))
            self.on_item_select()
        return done

    def _ask_uses(self, it, low):
        top = self.tables.item_info[it["item"]]["max_uses"]
        return simpledialog.askinteger("Set uses", f"Uses left on {self._item_name(it)} (at most {top}):", initialvalue=it["uses"],
                                       minvalue=low, maxvalue=255, parent=self.root)

    def uses_clicked(self):
        n, pos = self.selected_unit(), self.selected_item()
        if n is None or pos is None:
            return
        uses = self._ask_uses(self.sess.unit(self.slot, n)["items"][pos], 1)
        if uses is not None:
            self.do(R.plan_item_uses, n, pos, uses)

    def remove_clicked(self):
        n, pos = self.selected_unit(), self.selected_item()
        if n is not None and pos is not None:
            self.do(R.plan_item_remove, n, pos)

    def convoy_add_clicked(self):
        pick = self._pick_item(f"Add to the {D.PARTIES[self.party.get()]} convoy")
        if pick:
            self.do(R.plan_convoy_add, self.party.get(), *pick)

    def convoy_uses_clicked(self):
        pos = self.selected_convoy()
        if pos is None:
            return
        uses = self._ask_uses(self.sess.slot(self.slot)["convoys"][self.party.get()][pos], 1)
        if uses is not None:
            self.do(R.plan_convoy_uses, self.party.get(), pos, uses)

    def convoy_remove_clicked(self):
        pos = self.selected_convoy()
        if pos is not None:
            self.do(R.plan_convoy_remove, self.party.get(), pos)

    def gold_clicked(self, party, override=False, ask=None):
        value = self._number(self.gold_vars[party].get(), "Gold")
        if value is None or value == self.sess.slot(self.slot)["gold"][party]:
            return None
        return self.do(R.plan_gold, party, value, override=override, ask=ask)

    def bonus_clicked(self, party, override=False, ask=None):
        value = self._number(self.bonus_vars[party].get(), "Bonus EXP", float)
        if value is None or f"{value:g}" == f"{self.sess.slot(self.slot)['bonus'][party]:g}":
            return None
        return self.do(R.plan_bonus, party, value, override=override, ask=ask)

    # ------------------------------------------------------------------------------------------------ saving
    def default_save_path(self):
        orig = Path(self.path)
        inside_dolphin = "title" in orig.parts                        # keep new files out of Dolphin's own save folders
        return (Path.home() if inside_dolphin else orig.parent) / "Jorge edited saves" / orig.name

    def save_as(self, path=None, quiet=False):
        if not self.modified:
            if not quiet:
                messagebox.showinfo("Save as new file", "There are no changes to save yet.")
            return None
        if path is None:
            default = self.default_save_path()
            default.parent.mkdir(parents=True, exist_ok=True)
            path = filedialog.asksaveasfilename(title="Save the edited copy as", initialdir=str(default.parent), initialfile=default.name,
                                                defaultextension=".dat", filetypes=[("Radiant Dawn save", "*.dat")])
            if not path:
                return None
        new, old = Path(path), Path(self.path)
        if new.resolve() == old.resolve() or (new.exists() and old.exists() and new.samefile(old)):
            messagebox.showerror("Save as new file", "Jorge never overwrites the file you opened. Choose a different name or folder.")
            return None
        report = self.sess.write(new)
        if not report["ok"]:
            messagebox.showerror("Save as new file", "The file was written but did not pass Jorge's check:\n"
                                 + "\n".join(report["wrong"]) + "\nDo not use it.")
            return report
        self.app.status.set(f"Saved {new.name}: {report['bytes_changed']} bytes differ from the original. Keep a copy of your own save.")
        if not quiet:
            messagebox.showinfo("Saved", f"Wrote a new file:\n{new}\n\nTo try it, close Dolphin, keep a copy of your own FE10_US.dat, "
                                         f"and put this one in its place. {UNTRIED}")
        return report

    def revert_all(self):
        if not self.modified:
            return
        if messagebox.askyesno("Undo all changes", "Discard every change made in this session?", default="no"):
            self.sess.revert()
            self.fill_all()
            self.app.refresh_chrome()
            self.app.status.set("All changes undone.")
