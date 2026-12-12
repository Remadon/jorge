"""Jorge: the desktop window (Tkinter / ttk, standard library only).

The tabs here are Path of Radiance's. While a Radiant Dawn save is open (`mode` is "rd") rdview.RDView's tabs take their place."""
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter import font as tkfont

from . import __version__, discfs, model, pics
from .addunit import AddUnitDialog  # noqa: F401  (re-exported for the tests)
from .chapterview import ChapterViewMixin
from .extrasview import ExtrasViewMixin
from .mapview import MapViewMixin
from .unitview import ClassPicker, UnitViewMixin  # noqa: F401  (ClassPicker is re-exported for the tests)
from .forgeview import ForgeViewMixin
from .rdview import RDView
from .model import E, S, U, gci
from .tables import on_row_double_click, rank_key, sortable

STATE_CHOICES = [
    ("No support", "none"),
    ("Rank C earned", "C"),
    ("Rank B earned", "B"),
    ("Rank A earned", "A"),
    ("Conversation waiting for C", "pending-C"),
    ("Conversation waiting for B", "pending-B"),
    ("Conversation waiting for A", "pending-A"),
]
LABEL_TO_STATE = dict(STATE_CHOICES)

GREEN, AMBER, GREY = "#d8f0d8", "#fbe9b7", "#8a8f98"
ABOUT = (
    f"Jorge {__version__}\n"
    "A save editor for Fire Emblem: Path of Radiance (GameCube) and Radiant Dawn (Wii).\n\n"
    "Jorge is a fan-made tool and is not affiliated with Nintendo or Intelligent Systems. It contains no game data: "
    "names, tables and rules are read from your own copy of the game.\n\n"
    "Jorge never overwrites the save you open. Edits are written to a new file, and it is wise to keep a backup of your "
    "memory card. Only the US discs (GFEE01, and RFEE01 Rev 1) have been verified.\n\n"
    "Edited Radiant Dawn saves have not yet been tried in the game."
)


def hint_for(thresholds, state):
    c, b, a = thresholds
    need = {"C": c, "B": b, "A": a}
    prior = {"C": 0, "B": 1, "A": 2}          # conversations already seen before reaching each threshold
    if state == "none":
        return "Points are set to 0: the two units start this support from scratch."
    if state in need:
        k = prior[state] + 1                  # rank X means X's own conversation has been seen too
        pts = need[state] + 1
        return (f"Rank {state} means more than {need[state]} points. That is {pts - k} chapters deployed together plus {k} "
                f"conversation{'s' if k > 1 else ''} already seen. Jorge writes {pts} points on both units.")
    letter = state[-1]
    k = prior[letter]
    return (f"A waiting {letter} conversation means exactly {need[letter]} points ({need[letter] - k} chapters deployed together plus {k} "
            f"conversation{'s' if k != 1 else ''} seen). The game offers it at the Base only if both units have fewer than {S.MAX_SUM} "
            f"rank levels in total (C=1, B=2, A=3) and neither is waiting on another conversation to be counted.")


class ItemPicker:
    """Modal dialog: search the game's items, choose how many uses, return (item, uses) or None."""

    def __init__(self, parent, items, pics=None):
        self.items, self.result, self.pics = items, None, pics
        w = self.win = tk.Toplevel(parent)
        w.title("Add item to the convoy")
        w.transient(parent)
        w.geometry("520x520")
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
        ttk.Style().configure("Items.Treeview", rowheight=28)
        self.tree = ttk.Treeview(w, columns=("kind", "max"), show="tree headings", selectmode="browse", style="Items.Treeview")
        for c, h, wd, anc in (("#0", "Item", 260, "w"), ("kind", "Type", 100, "w"), ("max", "Max uses", 80, "center")):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=wd, anchor=anc)
        self.tree.grid(row=1, column=0, sticky="nsew", padx=12, pady=6)
        self.tree.bind("<<TreeviewSelect>>", lambda ev: self.on_pick())
        on_row_double_click(self.tree, self.ok)
        sortable(self.tree)
        bot = ttk.Frame(w, padding=(12, 4, 12, 12))
        bot.grid(row=2, column=0, sticky="ew")
        ttk.Label(bot, text="Uses").pack(side="left")
        self.uses = tk.IntVar(value=1)
        ttk.Spinbox(bot, from_=0, to=255, textvariable=self.uses, width=6).pack(side="left", padx=8)
        ttk.Button(bot, text="Cancel", command=w.destroy).pack(side="right")
        ttk.Button(bot, text="Add", style="Accent.TButton", command=self.ok).pack(side="right", padx=8)
        w.bind("<Return>", lambda ev: self.ok())
        w.bind("<Escape>", lambda ev: w.destroy())
        self.fill()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        q = self.q.get().strip().lower()
        for it in sorted(self.items, key=lambda i: i["name"].lower()):
            if q and q not in it["name"].lower() and q not in it["kind"]:
                continue
            self.tree.insert("", "end", iid=str(it["id"]), text="  " + it["name"], image=(self.pics.item(it["id"] - 1) if self.pics else None) or "",
                             values=(it["kind"], it["max_uses"]))
        self.tree.sorter.refilled()
        kids = self.tree.get_children()
        if kids:
            self.tree.selection_set(kids[0])

    def on_pick(self):
        sel = self.tree.selection()
        if sel:
            self.uses.set(self.items[int(sel[0]) - 1]["max_uses"])

    def ok(self):
        sel = self.tree.selection()
        if sel:
            try:
                self.result = (self.items[int(sel[0]) - 1], int(self.uses.get()))
            except tk.TclError:
                return
            self.win.destroy()

    def show(self):
        self.win.grab_set()
        self.win.wait_window()
        return self.result


class App(UnitViewMixin, MapViewMixin, ForgeViewMixin, ExtrasViewMixin, ChapterViewMixin):
    ItemPicker = None   # set below, once the class exists

    def __init__(self, root):
        self.root = root
        self.game = None
        self.pics = None
        self.sess = None
        self.sv = None
        self.save_path = None
        self.slots = []
        self.cur_pid = None
        self.cur_row = None
        self.rows = []
        self.mode = "fe9"                                   # "rd" while a Radiant Dawn save is open
        self.settings = model.load_settings()
        root.title("Jorge: Path of Radiance save editor")
        root.geometry(f"1220x{max(800, min(920, root.winfo_screenheight() - 90))}")
        root.minsize(1000, 640)
        root.report_callback_exception = self._on_error
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self._style()
        self._menu()
        self._layout()
        self.refresh_chrome()

    # ------------------------------------------------------------------------------------------------ style / chrome
    def _style(self):
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        base = tkfont.nametofont("TkDefaultFont")
        base.configure(size=10)
        tkfont.nametofont("TkTextFont").configure(size=10)
        self.f_big = tkfont.Font(family=base.cget("family"), size=18, weight="bold")
        self.f_mid = tkfont.Font(family=base.cget("family"), size=11, weight="bold")
        self.f_small = tkfont.Font(family=base.cget("family"), size=9)
        rh = base.metrics("linespace") + 9
        st.configure("Treeview", rowheight=rh, borderwidth=0)
        st.configure("Treeview.Heading", padding=(6, 4))
        st.configure("TNotebook.Tab", padding=(16, 7))
        st.configure("Accent.TButton", padding=(14, 6))
        st.configure("TLabelframe.Label", font=self.f_mid)
        st.configure("Muted.TLabel", foreground=GREY)
        st.configure("Big.TLabel", font=self.f_big)
        st.configure("Mid.TLabel", font=self.f_mid)
        st.configure("Good.TLabel", foreground="#1c7a2e")
        st.configure("Bad.TLabel", foreground="#b3261e")

    def _menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label="Open save…", accelerator="Ctrl+O", command=self.open_save_dialog)
        f.add_command(label="Save as new file…", accelerator="Ctrl+S", command=self.save_as)
        f.add_command(label="Undo all changes", command=self.revert_all)
        f.add_separator()
        f.add_command(label="Quit", command=self.quit)
        g = tk.Menu(m, tearoff=0)
        g.add_command(label="Choose game disc image (.iso)…", command=self.choose_disc)
        g.add_command(label="Choose extracted game files folder…", command=self.choose_folder)
        g.add_separator()
        g.add_command(label="Radiant Dawn: choose disc image…", command=lambda: self.rd.choose_disc())
        g.add_command(label="Radiant Dawn: choose extracted files folder…", command=lambda: self.rd.choose_game())
        g.add_command(label="Radiant Dawn: Dolphin's tool…", command=lambda: self.rd.show_dolphin())
        h = tk.Menu(m, tearoff=0)
        h.add_command(label="How supports work", command=self.show_rules)
        h.add_command(label="About Jorge", command=lambda: messagebox.showinfo("About Jorge", ABOUT))
        m.add_cascade(label="File", menu=f)
        m.add_cascade(label="Game data", menu=g)
        m.add_cascade(label="Help", menu=h)
        self.root.config(menu=m)
        self.root.bind("<Control-o>", lambda e: self.open_save_dialog())
        self.root.bind("<Control-s>", lambda e: self.save_as())

    def _layout(self):
        r = self.root
        r.columnconfigure(0, weight=1)
        r.rowconfigure(2, weight=1)
        # top strip: title, which save and game data are in use
        top = ttk.Frame(r, padding=(14, 10, 14, 2))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Jorge", style="Big.TLabel").grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 18))
        self.lbl_save = ttk.Label(top, text="No save open")
        self.lbl_save.grid(row=0, column=1, sticky="w")
        self.lbl_game = ttk.Label(top, text="")
        self.lbl_game.grid(row=1, column=1, sticky="w")
        # slot strip
        sb_ = ttk.Frame(r, padding=(14, 4, 14, 8))
        sb_.grid(row=1, column=0, sticky="ew")
        sb_.columnconfigure(1, weight=1)
        ttk.Label(sb_, text="Slot", style="Mid.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.slot_var = tk.StringVar()
        self.slot_combo = ttk.Combobox(sb_, textvariable=self.slot_var, state="readonly")
        self.slot_combo.grid(row=0, column=1, sticky="ew")
        self.slot_combo.bind("<<ComboboxSelected>>", lambda e: self.on_slot_change())
        self.lbl_slot_note = ttk.Label(sb_, text="", style="Muted.TLabel")
        self.lbl_slot_note.grid(row=0, column=2, sticky="e", padx=(10, 0))

        # centre: welcome page and workspace stacked on top of each other
        stack = ttk.Frame(r)
        stack.grid(row=2, column=0, sticky="nsew", padx=14)
        stack.columnconfigure(0, weight=1)
        stack.rowconfigure(0, weight=1)
        self.welcome = self._build_welcome(stack)
        self.notebook = ttk.Notebook(stack)
        self.rd = RDView(self, stack)
        self.rd.frame.grid(row=0, column=0, sticky="nsew")
        self.welcome.grid(row=0, column=0, sticky="nsew")
        self.notebook.grid(row=0, column=0, sticky="nsew")
        self._tab_supports()
        self._tab_units()
        self._tab_map()
        self._tab_convoy()
        self._tab_forge()
        self._tab_changes()
        self._tab_save()
        self._tab_extras()
        self._tab_chapter()

        # bottom: status + save button
        bot = ttk.Frame(r, padding=(14, 8, 14, 10))
        bot.grid(row=3, column=0, sticky="ew")
        bot.columnconfigure(0, weight=1)
        self.status = tk.StringVar(value="Welcome. Choose your game disc and a save to begin.")
        ttk.Label(bot, textvariable=self.status).grid(row=0, column=0, sticky="w")
        self.btn_revert = ttk.Button(bot, text="Undo all changes", command=self.revert_all)
        self.btn_revert.grid(row=0, column=1, padx=8)
        self.btn_save = ttk.Button(bot, text="Save as new file…", style="Accent.TButton", command=self.save_as)
        self.btn_save.grid(row=0, column=2)

    def _wrap(self, label):
        label.bind("<Configure>", lambda e: label.configure(wraplength=max(200, e.width - 8)))
        return label

    # ------------------------------------------------------------------------------------------------ welcome page
    def _build_welcome(self, parent):
        f = ttk.Frame(parent, padding=(40, 14))
        f.columnconfigure(0, weight=1)
        f.columnconfigure(1, weight=0)
        inner = ttk.Frame(f)
        inner.grid(row=0, column=0)
        side = ttk.Frame(f)
        side.grid(row=0, column=1, sticky="n", padx=(10, 0))
        self.w_jorge = ttk.Label(side)
        self.w_jorge.pack()
        self.w_jorge_name = ttk.Label(side, text="", style="Mid.TLabel")
        self.w_jorge_name.pack(pady=(4, 0))
        ttk.Label(inner, text="Welcome to Jorge", style="Big.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(inner, text="Edit your Fire Emblem: Path of Radiance and Radiant Dawn saves.",
                  style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(2, 22))
        # step 1
        s1 = ttk.LabelFrame(inner, text="Step 1: your copy of the game", padding=14)
        s1.grid(row=2, column=0, sticky="ew", pady=6)
        s1.columnconfigure(0, weight=1)
        ttk.Label(s1, text="Pick the game you are editing. Jorge reads names and rules from your own disc; nothing from the game is "
                           "stored or shared.", style="Muted.TLabel", wraplength=620).grid(row=0, column=0, columnspan=3, sticky="w")
        status = []
        for row, (game_name, disc, folder) in enumerate((("Path of Radiance", self.choose_disc, self.choose_folder),
                                                         ("Radiant Dawn", lambda: self.rd.choose_disc(), lambda: self.rd.choose_game()))):
            ttk.Label(s1, text=game_name, style="Mid.TLabel").grid(row=1 + 2 * row, column=0, sticky="w", pady=(10, 0))
            ttk.Button(s1, text="Disc image…", command=disc).grid(row=1 + 2 * row, column=1, sticky="ew", pady=(10, 0))
            ttk.Button(s1, text="Extracted folder…", command=folder).grid(row=1 + 2 * row, column=2, sticky="ew", padx=(8, 0), pady=(10, 0))
            label = ttk.Label(s1, text="", wraplength=620)
            label.grid(row=2 + 2 * row, column=0, columnspan=3, sticky="w")
            status.append(label)
        self.w_game, self.w_rd = status
        # step 2
        s2 = ttk.LabelFrame(inner, text="Step 2: your save", padding=14)
        s2.grid(row=3, column=0, sticky="ew", pady=6)
        self.w_save = ttk.Label(s2, text="", width=70)
        self.w_save.grid(row=0, column=0, sticky="w")
        ttk.Label(s2, text="Path of Radiance: a .gci file exported from Dolphin (FIREEMBLEM8J). Radiant Dawn: FE10_US.dat. Step 1 needs "
                           "only the game you are editing. The original is never changed.",
                  style="Muted.TLabel", wraplength=620).grid(row=1, column=0, sticky="w", pady=(2, 8))
        self.btn_open = ttk.Button(s2, text="Open save…", command=self.open_save_dialog)
        self.btn_open.grid(row=2, column=0, sticky="w")
        return f

    # ------------------------------------------------------------------------------------------------ Supports tab
    def _tab_supports(self):
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Supports")
        pw = ttk.Panedwindow(tab, orient="horizontal")
        pw.pack(fill="both", expand=True)
        # left: units
        left = ttk.Frame(pw, padding=(0, 0, 8, 0))
        pw.add(left, weight=0)
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", lambda *a: self.fill_unit_list())
        ttk.Label(left, text="Units", style="Mid.TLabel").pack(anchor="w")
        ent = ttk.Entry(left, textvariable=self.filter_var)
        ent.pack(fill="x", pady=(4, 6))
        wrap = ttk.Frame(left)
        wrap.pack(fill="both", expand=True)
        self.unit_tree = ttk.Treeview(wrap, columns=("unit", "total", "flag"), show="headings", selectmode="browse", height=18)
        for col, text, w, anc in (("unit", "Unit", 150, "w"), ("total", "Levels", 55, "center"), ("flag", "", 95, "w")):
            self.unit_tree.heading(col, text=text)
            self.unit_tree.column(col, width=w, anchor=anc, stretch=(col == "unit"))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.unit_tree.yview)
        self.unit_tree.configure(yscrollcommand=sb.set)
        self.unit_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.unit_tree.tag_configure("offered", background=GREEN)
        self.unit_tree.tag_configure("blocked", background=AMBER)
        self.unit_tree.tag_configure("full", foreground="#8a5a00")
        sortable(self.unit_tree)
        self.unit_tree.bind("<<TreeviewSelect>>", lambda e: self.on_unit_select())
        # right: partners + editor
        right = ttk.Frame(pw, padding=(8, 0, 0, 0))
        pw.add(right, weight=1)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)
        self.lbl_unit = ttk.Label(right, text="Select a unit", style="Big.TLabel")
        self.lbl_unit.grid(row=0, column=0, sticky="w")
        self.lbl_unit_sub = ttk.Label(right, text="", style="Muted.TLabel")
        self.lbl_unit_sub.grid(row=1, column=0, sticky="w", pady=(0, 8))
        cols = ("partner", "rank", "points", "needs", "status")
        self.partner_tree = ttk.Treeview(right, columns=cols, show="headings", selectmode="browse", height=8)
        for col, text, w, anc in (("partner", "Partner", 150, "w"), ("rank", "Rank", 55, "center"), ("points", "Points", 60, "center"),
                                  ("needs", "Chapters together for C · B · A", 205, "center"), ("status", "Status", 330, "w")):
            self.partner_tree.heading(col, text=text)
            self.partner_tree.column(col, width=w, anchor=anc, stretch=(col == "status"))
        self.partner_tree.grid(row=2, column=0, sticky="nsew")
        self.partner_tree.tag_configure("offered", background=GREEN)
        self.partner_tree.tag_configure("blocked", background=AMBER)
        self.partner_tree.tag_configure("absent", foreground=GREY)
        self.partner_tree.tag_configure("full", foreground="#8a5a00")
        sortable(self.partner_tree, keys={"rank": rank_key})
        self.partner_tree.bind("<<TreeviewSelect>>", lambda e: self.on_partner_select())
        self.lbl_rule = self._wrap(ttk.Label(right, text="", style="Muted.TLabel"))
        self.lbl_rule.grid(row=3, column=0, sticky="ew", pady=(6, 8))
        # editor
        ed = ttk.LabelFrame(right, text="Change this support", padding=12)
        ed.grid(row=4, column=0, sticky="ew")
        ed.columnconfigure(1, weight=1)
        self.lbl_pair = ttk.Label(ed, text="Select a partner above", style="Mid.TLabel")
        self.lbl_pair.grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(ed, text="Set to").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.state_var = tk.StringVar(value=STATE_CHOICES[0][0])
        self.state_combo = ttk.Combobox(ed, textvariable=self.state_var, state="readonly", width=32,
                                        values=[c[0] for c in STATE_CHOICES])
        self.state_combo.grid(row=1, column=1, sticky="w", padx=8, pady=(8, 0))
        self.state_combo.bind("<<ComboboxSelected>>", lambda e: self.update_hint())
        self.btn_apply = ttk.Button(ed, text="Apply to both units", style="Accent.TButton", command=self.apply_clicked)
        self.btn_apply.grid(row=1, column=2, sticky="e", pady=(8, 0))
        self.lbl_hint = self._wrap(ttk.Label(ed, text="", style="Muted.TLabel"))
        self.lbl_hint.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(8, 0))

    # ------------------------------------------------------------------------------------------------ Units tab
    def _tab_convoy(self):
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Gold & Convoy")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)
        gold = ttk.LabelFrame(tab, text="Gold and Bonus EXP", padding=12)
        gold.grid(row=0, column=0, columnspan=2, sticky="ew")
        gold.columnconfigure(4, weight=1)
        self.lbl_gold = ttk.Label(gold, text="", style="Big.TLabel")
        self.lbl_gold.grid(row=0, column=0, sticky="w", padx=(0, 28))
        ttk.Label(gold, text="New amount").grid(row=0, column=1, padx=(0, 8))
        self.gold_var = tk.StringVar()
        ent = ttk.Entry(gold, textvariable=self.gold_var, width=14, justify="right")
        ent.grid(row=0, column=2)
        ent.bind("<Return>", lambda e: self.gold_clicked())
        ttk.Button(gold, text="Set gold", style="Accent.TButton", command=self.gold_clicked).grid(row=0, column=3, padx=10)
        ttk.Label(gold, text=f"The game's gold counter is limited to {E.GOLD_SOFT_MAX:,}.", style="Muted.TLabel").grid(row=0, column=4, sticky="w")
        ttk.Separator(gold, orient="horizontal").grid(row=1, column=0, columnspan=5, sticky="ew", pady=10)
        self.lbl_bonus = ttk.Label(gold, text="", style="Big.TLabel")
        self.lbl_bonus.grid(row=2, column=0, sticky="w", padx=(0, 28))
        ttk.Label(gold, text="New Bonus EXP").grid(row=2, column=1, padx=(0, 8))
        self.bonus_var = tk.StringVar()
        ent2 = ttk.Entry(gold, textvariable=self.bonus_var, width=14, justify="right")
        ent2.grid(row=2, column=2)
        ent2.bind("<Return>", lambda e: self.bonus_clicked())
        ttk.Button(gold, text="Set Bonus EXP", style="Accent.TButton", command=self.bonus_clicked).grid(row=2, column=3, padx=10)
        ttk.Label(gold, text="The army-wide pool handed out at the Base (100 points per unit at a time).", style="Muted.TLabel").grid(row=2, column=4, sticky="w")
        head = ttk.Frame(tab)
        head.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(14, 6))
        head.columnconfigure(0, weight=1)
        self.lbl_convoy = ttk.Label(head, text="", style="Mid.TLabel")
        self.lbl_convoy.grid(row=0, column=0, sticky="w")
        ttk.Label(head, text="Filter").grid(row=0, column=1, padx=(0, 6))
        self.convoy_filter = tk.StringVar()
        self.convoy_filter.trace_add("write", lambda *a: self.fill_convoy())
        ttk.Entry(head, textvariable=self.convoy_filter, width=22).grid(row=0, column=2)
        ttk.Style().configure("Convoy.Treeview", rowheight=28)
        self.convoy_tree = ttk.Treeview(tab, columns=("n", "kind", "uses"), show="tree headings", selectmode="browse", style="Convoy.Treeview")
        for c, h, w, anc in (("#0", "Item", 320, "w"), ("n", "Slot", 60, "center"), ("kind", "Type", 110, "w"), ("uses", "Uses (now / max)", 140, "center")):
            self.convoy_tree.heading(c, text=h)
            self.convoy_tree.column(c, width=w, anchor=anc, stretch=(c == "#0"))
        sb = ttk.Scrollbar(tab, orient="vertical", command=self.convoy_tree.yview)
        self.convoy_tree.configure(yscrollcommand=sb.set)
        self.convoy_tree.grid(row=2, column=0, sticky="nsew")
        sb.grid(row=2, column=1, sticky="ns")
        self.convoy_tree.bind("<<TreeviewSelect>>", lambda e: self.on_convoy_select())
        on_row_double_click(self.convoy_tree, self.uses_clicked)
        sortable(self.convoy_tree)
        btns = ttk.Frame(tab)
        btns.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.btn_add = ttk.Button(btns, text="Add item…", command=self.add_clicked)
        self.btn_add.pack(side="left")
        self.btn_uses = ttk.Button(btns, text="Change uses…", command=self.uses_clicked)
        self.btn_uses.pack(side="left", padx=8)
        self.btn_remove = ttk.Button(btns, text="Remove", command=self.remove_clicked)
        self.btn_remove.pack(side="left")
        ttk.Label(btns, text="New items go in the first free convoy slot, as the game does.", style="Muted.TLabel").pack(side="left", padx=16)

    def _tab_changes(self):
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Changes")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        ttk.Label(tab, text="Everything changed since the file was opened, oldest first. Nothing is written until you Save as new file.",
                  style="Muted.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.log = tk.Listbox(tab, activestyle="none", borderwidth=1, relief="solid", highlightthickness=0)
        self.log.grid(row=1, column=0, sticky="nsew")
        sb = ttk.Scrollbar(tab, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        sb.grid(row=1, column=1, sticky="ns")

    def _tab_save(self):
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="Save")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        self.lbl_savefile = ttk.Label(tab, text="", style="Muted.TLabel")
        self.lbl_savefile.grid(row=0, column=0, sticky="w", pady=(0, 6))
        cols = ("slot", "when", "chapter", "play", "gold", "units", "use", "crc")
        self.slot_tree = ttk.Treeview(tab, columns=cols, show="headings", selectmode="browse")
        for c, h, w in (("slot", "Slot", 80), ("when", "Saved in game", 130), ("chapter", "Chapter", 110), ("play", "Play time", 80),
                        ("gold", "Gold", 80), ("units", "Units", 60), ("use", "In game", 260), ("crc", "Checksum", 250)):
            self.slot_tree.heading(c, text=h)
            self.slot_tree.column(c, width=w, anchor="w" if c in ("when", "use", "crc") else "center", stretch=(c == "crc"))
        self.slot_tree.grid(row=1, column=0, sticky="nsew")
        on_row_double_click(self.slot_tree, self.pick_slot_from_tree)
        sortable(self.slot_tree, keys={"chapter": model.chapter_key})
        ttk.Label(tab, text="Double-click a row to work on that slot. Jorge edits only the slot you pick; the others stay byte for byte "
                            "the same.", style="Muted.TLabel").grid(row=2, column=0, sticky="w", pady=(6, 0))

    # ------------------------------------------------------------------------------------------------ loading
    def choose_disc(self):
        p = filedialog.askopenfilename(title="Choose your Path of Radiance disc image",
                                       initialdir=self.settings.get("disc_dir") or str(Path.home()),
                                       filetypes=[("GameCube disc image", "*.iso *.gcm"), ("All files", "*")])
        if p:
            self.load_game(p)

    def choose_folder(self):
        p = filedialog.askdirectory(title="Choose the extracted game files folder",
                                    initialdir=self.settings.get("disc_dir") or str(Path.home()))
        if p:
            self.load_game(p)

    def load_game(self, path, quiet=False):
        try:
            game = model.Game(path)
        except discfs.GameDataError as e:
            if not quiet:
                messagebox.showerror("Game data", str(e))
            return False
        self.game = game
        self.pics = pics.Pics(self.root, game)
        self._show_jorge()
        self.settings.update(game_path=str(path), disc_dir=str(Path(path).parent))
        model.save_settings(self.settings)
        if not game.verified and not quiet:
            messagebox.showwarning("Different game version",
                                   f"This disc is {game.game_id}. Jorge has only been verified against the US disc (GFEE01); "
                                   "names and support rules may be wrong for other versions.")
        self.status.set(f"Game data loaded: {game.describe()}")
        if self.sess:
            self.load_slot_views()
        self.refresh_chrome()
        return True

    def _show_jorge(self):
        """Jorge the blacksmith greets you once the disc is chosen (his portrait comes from the disc)."""
        img = self.pics.jorge(250) if self.pics else None
        self.w_jorge.configure(image=img or "", text="" if img else "")
        self.w_jorge_name.configure(text="Jorge" if img else "")

    def open_save_dialog(self):
        if not self.confirm_discard():
            return
        p = filedialog.askopenfilename(title="Open a Fire Emblem save",
                                       initialdir=self.settings.get("save_dir") or str(Path.home()),
                                       filetypes=[("Fire Emblem saves", "*.gci *.dat"), ("Path of Radiance (.gci)", "*.gci"),
                                                  ("Radiant Dawn (FE10_US.dat)", "*.dat"), ("All files", "*")])
        if p:
            self.load_save(p)

    def load_save(self, path, quiet=False):
        try:
            raw = Path(path).read_bytes()
            if raw[:8] == b"FE10ASYS":
                return self.rd.load(path, raw, quiet)
            if len(raw) != gci.GCI_HDR + 0x26000 or raw[:4] != b"GFEE" or raw[8:20] != b"FIREEMBLEM8J":
                raise ValueError("This is not a Path of Radiance (US) save. Expected the 155,712-byte FIREEMBLEM8J .gci file.")
            sess = S.Session(raw)
            slots = model.slot_summaries(raw)
            if not slots:
                raise ValueError("No usable save slots were found in this file.")
        except (OSError, ValueError) as e:
            if not quiet:
                messagebox.showerror("Open save", str(e))
            return False
        self.mode = "fe9"
        self.rd.close()
        self.sess, self.slots, self.save_path = sess, slots, str(path)
        self.settings["save_dir"] = str(Path(path).parent)
        model.save_settings(self.settings)
        self.slot_combo["values"] = [model.slot_label(s, self.game.chapter_titles if self.game else None) for s in slots]
        self.slot_combo.current(model.default_slot(slots))
        self.log.delete(0, "end")
        self.status.set(f"Opened {Path(path).name}")
        self.load_slot_views()
        self.refresh_chrome()
        return True

    def on_slot_change(self):
        if self.mode == "rd":
            return self.rd.on_slot_change()
        self.cur_pid = None
        self.load_slot_views()

    def pick_slot_from_tree(self):
        sel = self.slot_tree.selection()
        if sel:
            self.slot_combo.current(int(sel[0]))
            self.on_slot_change()
            self.notebook.select(0)

    def load_slot_views(self):
        if not (self.sess and self.game):
            return
        i = self.slot_combo.current()
        base = self.slots[i]["base"]
        try:
            self.sv = self.sess.view(hex(base), names=self.game.names, table=self.game.supports)
        except (S.SupportError, AssertionError) as e:
            if isinstance(e, AssertionError):
                e = "it holds no complete unit data (the marker left behind when a suspend is resumed)"
            messagebox.showerror("Slot", f"This slot could not be opened: {e}.")
            if self.sv:     # keep showing the slot that is actually open
                self.slot_combo.current(next(n for n, x in enumerate(self.slots) if x["base"] == self.sv.base))
            return
        role = self.slots[i]["role"]
        note = f"{self.sv.chapters_done} chapters complete"
        if role == "suspend":
            note = "battle suspend: the map in progress, enemies included"
        elif role != "save":
            note = f"WARNING: {model.ROLE_TEXT[role]}; edits here will not show up"
        self.lbl_slot_note.configure(text=note, style="Muted.TLabel" if role in ("save", "suspend") else "Bad.TLabel")
        self.fill_unit_list()
        self.fill_units_tab()
        self._map_shown = None
        if self.notebook.select() == str(self.map_tab):
            self.fill_map()
        self.fill_convoy()
        self.fill_forge()
        self.fill_save_tab()
        self.fill_extras()
        self.fill_chapter()
        self.clear_partner_panel()

    # ------------------------------------------------------------------------------------------------ chrome state
    def refresh_chrome(self):
        g, s = self.game, self.sess
        if g:
            mark = "ok" if g.verified else f"{g.game_id}: unverified version"
            self.lbl_game.configure(text=f"Game data: {g.describe()}  [{mark}]", style="Good.TLabel" if g.verified else "Bad.TLabel")
            self.w_game.configure(text=f"✓ {g.describe()}", style="Good.TLabel")
        else:
            self.lbl_game.configure(text="Game data: not chosen (Game data menu)", style="Bad.TLabel")
            self.w_game.configure(text="Not chosen yet", style="Muted.TLabel")
        if s:
            self.lbl_save.configure(text=f"Save: {self.save_path}", style="TLabel")
            self.w_save.configure(text=f"✓ {Path(self.save_path).name}", style="Good.TLabel")
        else:
            self.lbl_save.configure(text="No save open (File > Open save)", style="Muted.TLabel")
            self.w_save.configure(text="Not chosen yet", style="Muted.TLabel")
        if self.rd.tables:
            text, ok = self.rd.game_text()
            self.w_rd.configure(text="✓ " + text.split(", ", 1)[1], style="Good.TLabel" if ok else "Bad.TLabel")
            if not g:
                self.lbl_game.configure(text=f"Game data: {text}", style="Good.TLabel" if ok else "Bad.TLabel")
        else:
            self.w_rd.configure(text="Not chosen yet", style="Muted.TLabel")
        if self.mode == "rd":
            return self.rd.refresh_chrome()
        ready = bool(g and s)
        (self.notebook if ready else self.welcome).tkraise()
        mod = bool(s and s.modified)
        self.btn_save.configure(state="normal" if mod else "disabled")
        self.btn_revert.configure(state="normal" if mod else "disabled")
        self.root.title(f"{'* ' if mod else ''}Jorge: Path of Radiance save editor")

    # ------------------------------------------------------------------------------------------------ Supports tab logic
    def fill_unit_list(self):
        self.unit_tree.delete(*self.unit_tree.get_children())
        if not self.sv:
            return
        q = self.filter_var.get().strip().lower()
        for pid in sorted(self.sv.rec, key=lambda p: self.sv.pid_label(p).lower()):
            if not self.sv.entries(pid):
                continue
            name = self.sv.pid_label(pid)
            if q and q not in name.lower():
                continue
            total, offered, blocked = model.unit_support_summary(self.sv, pid)
            flag = "waiting" if offered else ("blocked" if blocked else ("full" if total >= S.MAX_SUM else ""))
            tags = ("offered",) if offered else (("blocked",) if blocked else (("full",) if total >= S.MAX_SUM else ()))
            self.unit_tree.insert("", "end", iid=str(pid), values=(name, f"{total}/{S.MAX_SUM}", flag), tags=tags)
        self.unit_tree.sorter.refilled()
        if self.cur_pid and self.unit_tree.exists(str(self.cur_pid)):
            self.unit_tree.selection_set(str(self.cur_pid))
        elif not self.cur_pid and not q:
            # first view of a slot: start on Ike if he is there, otherwise the first unit
            ike = next((p for p in self.sv.rec if self.sv.pid_label(p) == "Ike" and self.unit_tree.exists(str(p))), None)
            first = ike or (int(self.unit_tree.get_children()[0]) if self.unit_tree.get_children() else None)
            if first:
                self.unit_tree.selection_set(str(first))
                self.unit_tree.see(str(first))

    def clear_partner_panel(self):
        self.partner_tree.delete(*self.partner_tree.get_children())
        self.lbl_unit.configure(text="Select a unit")
        self.lbl_unit_sub.configure(text="")
        self.lbl_pair.configure(text="Select a partner above")
        self.lbl_hint.configure(text="")
        self.lbl_rule.configure(text=self._rule_short())
        self.btn_apply.configure(state="disabled")
        self.cur_row = None
        sel = self.unit_tree.selection()
        if sel:
            self.on_unit_select()

    def _rule_short(self):
        if not self.sv:
            return ""
        return (f"{self.sv.chapters_done} chapters complete in this slot  ·  green: conversation offered  ·  amber: waiting but blocked  ·  brown: a unit is full  ·  "
                f"at most {S.MAX_SUM} rank levels per unit (Help > How supports work)")

    def _rule_text(self):
        if not self.sv:
            return ""
        return (f"{self.sv.chapters_done} chapters are complete in this slot. A support grows by 1 point each chapter both units are deployed, plus 1 for each conversation seen. "
                f"A rank is earned above its threshold; exactly at a threshold a conversation waits at the Base. A unit can hold at most "
                f"{S.MAX_SUM} rank levels in total (C=1, B=2, A=3). Green rows: conversation waiting and offered. Amber: waiting but "
                f"blocked.")

    def on_unit_select(self):
        sel = self.unit_tree.selection()
        if not sel or not self.sv:
            return
        pid = int(sel[0])
        if pid == self.cur_pid and self.partner_tree.get_children():
            return                      # selection was only restored after a refresh; keep the partner row the user picked
        self.cur_pid = pid
        self.fill_partners()

    def fill_partners(self, keep_k=None):
        sv, pid = self.sv, self.cur_pid
        self.partner_tree.delete(*self.partner_tree.get_children())
        self.rows = S.partner_rows(sv, pid)
        d = model.unit_details(self.game, sv, pid)
        total = sv.level_sum(pid)
        self.lbl_unit.configure(text=d["name"])
        self.lbl_unit_sub.configure(text=f"{d['cls']}  ·  attribute {d['attr'] or 'none'}  ·  rank levels {total} of {S.MAX_SUM}  ·  Conv left {S.MAX_SUM - total}")
        for r in self.rows:
            c, b, a = r["thresholds"]
            vr = S.variant_for(sv, self.game.variants, pid, r["partner_pid"], r["waiting"]) if r["waiting"] and r["partner_pid"] else None
            vtxt = f" · version {vr[0]}" if vr else ""
            if r["waiting"] and r["offered"]:
                status, tags = f"Conversation {r['waiting']} waiting, offered{vtxt}", ("offered",)
            elif r["waiting"]:
                status, tags = f"Conversation {r['waiting']} waiting, blocked: {r['why']}", ("blocked",)
            elif not r["in_army"]:
                status, tags = r["why"], ("absent",)
            elif r["full"] and r["rank"] != "A":
                status, tags = r["why"], ("full",)
            else:
                status, tags = r["why"], ()
            self.partner_tree.insert("", "end", iid=str(r["k"]), tags=tags,
                                     values=(r["name"], r["rank"], r["points"], " · ".join(str(x) for x in S.deployments_needed(c, b, a)), status))
        self.partner_tree.sorter.refilled()
        self.lbl_rule.configure(text=self._rule_short())
        if keep_k is not None and self.partner_tree.exists(str(keep_k)):
            self.partner_tree.selection_set(str(keep_k))
        else:
            self.cur_row = None
            self.lbl_pair.configure(text="Select a partner above")
            self.lbl_hint.configure(text="")
            self.btn_apply.configure(state="disabled")

    def on_partner_select(self):
        sel = self.partner_tree.selection()
        if not sel:
            return
        # the row id is the partner's slot number k, which is NOT its position in self.rows (placeholders are hidden but keep their slot)
        self.cur_row = next(r for r in self.rows if r["k"] == int(sel[0]))
        self.update_hint()

    def update_hint(self):
        r = self.cur_row
        if not r:
            return
        me = self.sv.pid_label(self.cur_pid)
        self.lbl_pair.configure(text=f"{me}  ↔  {r['name']}      now: rank {r['rank']}, {r['points']} points")
        state = LABEL_TO_STATE[self.state_var.get()]
        if not r["in_army"]:
            self.lbl_hint.configure(text=f"{r['name']} is not in your army in this slot, so this support cannot be edited.")
            self.btn_apply.configure(state="disabled")
            return
        self.btn_apply.configure(state="normal")
        extra = f"  Note: {r['why']}." if r["why"] and not r["waiting"] else ""
        letter = state[-1] if state.startswith("pending-") else None
        vr = S.variant_for(self.sv, self.game.variants, self.cur_pid, r["partner_pid"], letter) if r["partner_pid"] else None
        vtxt = f"  {vr[1]}" if vr else ""
        self.lbl_hint.configure(text=hint_for(r["thresholds"], state) + extra + vtxt)

    def apply_clicked(self):
        if not self.cur_row:
            return
        self.apply_state(LABEL_TO_STATE[self.state_var.get()])

    def apply_state(self, state, override=False, ask=None):
        """Plan the edit, check the game's rules, apply it to both units. Returns the Change, or None if nothing was done."""
        sv, row = self.sv, self.cur_row
        try:
            ch = S.plan_change(sv, self.cur_pid, row["partner_pid"], state)
        except S.SupportError as e:
            messagebox.showerror("Cannot change this support", str(e))
            return None
        if ch.problems and not override:
            ask = ask or self._ask_override
            if not ask(ch.problems):
                self.status.set("Nothing changed.")
                return None
        self.sess.apply(sv, ch)
        text = S.describe_change(sv, ch)
        self.log.insert("end", f"slot {sv.base:#x}: {text}")
        self.log.see("end")
        self.status.set("Applied: " + text + "   (not saved yet)")
        k = row["k"]
        self.fill_unit_list()
        self.fill_partners(keep_k=k)
        self.fill_units_tab()
        self.refresh_chrome()
        return ch

    def _ask_override(self, problems):
        return messagebox.askyesno(
            "This goes against the game's rules",
            "\n\n".join("• " + p for p in problems) + "\n\nThe game may ignore or reject this. Apply it anyway?",
            icon="warning", default="no")

    # ------------------------------------------------------------------------------------------------ Units / Convoy / Save tabs
    def fill_convoy(self):
        self.convoy_tree.delete(*self.convoy_tree.get_children())
        if not self.sv:
            return
        used = E.read_convoy(self.sv)
        gold = E.read_gold(self.sv)
        self.lbl_gold.configure(text=f"{gold:,}")
        self.gold_var.set(str(gold))
        bonus = E.read_bonus(self.sv)
        self.lbl_bonus.configure(text=f"{bonus:,}")
        self.bonus_var.set(str(bonus))
        self.lbl_convoy.configure(text=f"Convoy: {len(used)} of {E.CONVOY_SLOTS} slots used")
        q = self.convoy_filter.get().strip().lower()
        for i, iid, uses, flags in used:
            it = self.game.items[iid - 1]
            if q and q not in it["name"].lower() and q not in it["kind"]:
                continue
            self.convoy_tree.insert("", "end", iid=str(i), text="  " + self.item_display_name(iid, flags), image=(self.pics.item(iid - 1) if self.pics else None) or "",
                                    values=(i + 1, it["kind"], f"{uses} / {it['max_uses']}"))
        self.convoy_tree.sorter.refilled()
        self.on_convoy_select()

    def on_convoy_select(self):
        has = bool(self.convoy_tree.selection())
        for b in (self.btn_uses, self.btn_remove):
            b.configure(state="normal" if has else "disabled")

    def fill_save_tab(self):
        self.slot_tree.delete(*self.slot_tree.get_children())
        if not self.sess:
            return
        self.lbl_savefile.configure(text=self.save_path)
        for i, s in enumerate(model.slot_summaries(self.sess.raw, self.sess.orig)):
            gold = f"{s['gold']:,}" if s["gold"] is not None else "?"
            status = "edited: the checksum is recalculated when you save" if s["base"] in self.sess.dirty else s["status"]
            self.slot_tree.insert("", "end", iid=str(i), values=(f"{s['base']:#x}", s["when"], model.chapter_text(s["chapter"], self.game.chapter_titles if self.game else None), s["play"], gold, s["units"],
                                                                 model.ROLE_TEXT[s["role"]], status))
        self.slot_tree.sorter.refilled()

    # ------------------------------------------------------------------------------------------------ gold / convoy edits
    def commit_edit(self, ed, override=False, ask=None):
        """Apply a planned plain-byte edit (gold, convoy) after the game's rules have been checked. Returns the edit or None."""
        if ed.problems and not override:
            if not (ask or self._ask_override)(ed.problems):
                self.status.set("Nothing changed.")
                return None
        self.sess.commit(self.sv, ed)
        if getattr(ed, "reshapes", False):          # a unit was added: everything after it in the slot has moved, so read it again
            self.sv = self.sess.view(hex(self.sv.base), names=self.game.names, table=self.game.supports)
            self.fill_unit_list()
        self.log.insert("end", f"slot {self.sv.base:#x}: {ed.text}")
        self.log.see("end")
        self.status.set("Applied: " + ed.text + "   (not saved yet)")
        i = self.slot_combo.current()
        self.slots = model.slot_summaries(self.sess.raw, self.sess.orig)
        self.slot_combo["values"] = [model.slot_label(s, self.game.chapter_titles) for s in self.slots]
        self.slot_combo.current(i)
        self.fill_convoy()
        self.fill_forge()
        self.fill_units_tab(keep=self._selected_unit())
        if self._map_shown is not None:             # a map not drawn yet is drawn (and framed) when its tab is first opened
            self.fill_map()
        self.fill_chapter()
        self.fill_save_tab()
        self.refresh_chrome()
        return ed

    def _plan(self, fn, *args):
        try:
            return fn(self.sv, *args)
        except (E.EconomyError, U.UnitError) as e:
            messagebox.showerror("Cannot do that", str(e))
            return None

    def set_gold(self, value, override=False, ask=None):
        ed = self._plan(E.plan_gold, value)
        return self.commit_edit(ed, override, ask) if ed else None

    def set_bonus(self, value, override=False, ask=None):
        ed = self._plan(E.plan_bonus, value)
        return self.commit_edit(ed, override, ask) if ed else None

    def bonus_clicked(self):
        text = self.bonus_var.get().replace(",", "").replace(" ", "").strip()
        if not text.isdigit():
            messagebox.showerror("Bonus EXP", "Type the new amount as a whole number, for example 1500.")
            return
        self.set_bonus(int(text))

    def add_item(self, item, uses=None, override=False, ask=None):
        ed = self._plan(E.plan_convoy_add, self.game.items, item, uses)
        return self.commit_edit(ed, override, ask) if ed else None

    def set_uses(self, slot, uses, override=False, ask=None):
        ed = self._plan(E.plan_convoy_uses, self.game.items, slot, uses)
        return self.commit_edit(ed, override, ask) if ed else None

    def remove_slot(self, slot):
        ed = self._plan(E.plan_convoy_remove, self.game.items, slot)
        return self.commit_edit(ed) if ed else None

    def gold_clicked(self):
        text = self.gold_var.get().replace(",", "").replace(" ", "").strip()
        if not text.isdigit():
            messagebox.showerror("Gold", "Type the new amount as a whole number, for example 250000.")
            return
        self.set_gold(int(text))

    def add_clicked(self):
        pick = ItemPicker(self.root, self.game.items, self.pics).show()
        if pick:
            self.add_item(*pick)

    def _selected_slot(self):
        sel = self.convoy_tree.selection()
        return int(sel[0]) if sel else None

    def uses_clicked(self):
        slot = self._selected_slot()
        if slot is None:
            return
        iid, uses, _ = __import__("struct").unpack_from(">HBB", self.sv.raw, E.convoy_offset(self.sv, slot))
        it = self.game.items[iid - 1]
        n = simpledialog.askinteger("Change uses", f"Uses left on {it['name']} (the game gives it at most {it['max_uses']}):",
                                    initialvalue=uses, minvalue=0, maxvalue=255, parent=self.root)
        if n is not None:
            self.set_uses(slot, n)

    def remove_clicked(self):
        slot = self._selected_slot()
        if slot is not None:
            self.remove_slot(slot)

    # ------------------------------------------------------------------------------------------------ saving
    def default_save_path(self):
        orig = Path(self.save_path)
        return orig.parent / "Jorge edited saves" / orig.name

    def save_as(self, path=None, quiet=False):
        if self.mode == "rd":
            return self.rd.save_as(path, quiet)
        if not (self.sess and self.sess.modified):
            if not quiet:
                messagebox.showinfo("Save as new file", "There are no changes to save yet.")
            return None
        if path is None:
            dflt = self.default_save_path()
            dflt.parent.mkdir(parents=True, exist_ok=True)
            path = filedialog.asksaveasfilename(title="Save the edited copy as", initialdir=str(dflt.parent), initialfile=dflt.name,
                                                defaultextension=".gci", filetypes=[("GameCube save", "*.gci")])
            if not path:
                return None
        if Path(path).resolve() == Path(self.save_path).resolve():
            messagebox.showerror("Save as new file", "Jorge never overwrites the file you opened. Choose a different name or folder.")
            return None
        rep = self.sess.write(path)
        if not rep["ok"]:
            messagebox.showerror("Save as new file", f"The file was written but did not pass Jorge's check:\n{rep}\nDo not use it.")
            return rep
        self.status.set(f"Saved {Path(path).name}: {rep['bytes_changed']} bytes differ from the original (counters + checksum). "
                        f"Try it on a copy of your memory card first.")
        if not quiet:
            messagebox.showinfo("Saved", f"Wrote a new file:\n{path}\n\n{rep['bytes_changed']} bytes differ from your original (support counters "
                                         f"and the slot checksum). Test it on a copy of your memory card first.")
        return rep

    def revert_all(self):
        if self.mode == "rd":
            return self.rd.revert_all()
        if not (self.sess and self.sess.modified):
            return
        if messagebox.askyesno("Undo all changes", "Discard every change made in this session?", default="no"):
            self.sess.revert()
            self.log.delete(0, "end")
            self.cur_pid = None
            self.load_slot_views()
            self.refresh_chrome()
            self.status.set("All changes undone.")

    def confirm_discard(self):
        if (self.sess and self.sess.modified) or (self.mode == "rd" and self.rd.modified):
            return messagebox.askyesno("Unsaved changes", "You have changes that were not saved to a new file. Discard them?", default="no")
        return True

    def quit(self):
        if self.confirm_discard():
            self.root.destroy()

    def show_rules(self):
        messagebox.showinfo("How supports work", self._rule_text() or
                            "Open a save first. Supports grow by 1 point each chapter two units are deployed together.")

    def _on_error(self, exc, val, tb):
        text = "".join(traceback.format_exception(exc, val, tb))
        try:
            d = model.config_dir()
            d.mkdir(parents=True, exist_ok=True)
            (d / "last-error.txt").write_text(text)
        except OSError:
            pass
        messagebox.showerror("Jorge hit a problem", f"{val}\n\nNothing was written. Details were saved to the Jorge settings folder "
                                                    f"(last-error.txt).")


App.ItemPicker = ItemPicker


def run(game=None, save=None):
    root = tk.Tk()
    app = App(root)
    root.update()                                   # on screen first: opening a save may need to ask something
    game = game or app.settings.get("game_path")
    if game:
        app.load_game(game, quiet=True)
    if save:
        app.load_save(save)
    root.mainloop()
