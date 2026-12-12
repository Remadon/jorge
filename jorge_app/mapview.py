"""The Map tab: the battle in a suspend seen from above, units as their portraits.

MapViewMixin is mixed into App (ui.py). The tiles come from tools/maps.py (the map named inside the save) and the picture from
tools/mapart.py. Clicking a unit shows its items beside the map; units of yours that have already moved are drawn grey and can be
switched back and forth; a unit can be dragged to another tile, and "Add unit" brings in more.
"""
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from . import model
from .addunit import AddUnitDialog
from .inventory import InventoryView
from .model import U, gci
from .unitview import ClassPicker
import maps as M  # noqa: E402  (tools/ is on sys.path via model)

try:                        # drawing the game's own textures needs numpy; without it the map keeps its flat colours
    import mapart
except ImportError:
    mapart = None
ART_PIXELS = 32             # pixels per tile of the textured picture the zoom levels are made from

GREY = "#8a8f98"
TERRAIN_COLORS = {
    "Floor": "#cdc3a8", "Paving": "#bdb7a8", "Stairs": "#b8a98a", "Plain": "#9bb56a", "Thicket": "#5f8a45", "Tree": "#35632f",
    "Roof": "#8c5446", "Wall": "#5a554f", "Obstacle": "#4c4844", "Fence": "#8a7a5e", "Pillar": "#77716a", "Decoration": "#8f8576",
    "Building": "#8a7768", "Shack": "#8a7768", "Ruins": "#8d8577", "Castle": "#9a8a78", "Fort": "#9a8a78", "Gate": "#7a5a38",
    "Door": "#7a5a38", "Pond": "#5c8fc2", "River": "#4f86bf", "Sea": "#3f74ae", "Channel": "#5c8fc2", "Moat": "#4a7298",
    "Fountain": "#7fb4da", "Flowerbed": "#c58aa6", "Cliff": "#7d7164", "Rock": "#8a8175", "Stone": "#8a8175", "Bridge": "#a98a5f",
    "Ship": "#a98a5f", "Chest": "#d0a52c", "Throne": "#b5485a", "Heal": "#86c79c", "Healhedge": "#78b884", "Talisman": "#b7a0d0",
    "Desert": "#d9c48b", "Snow field": "#e6ecf1", "Trail": "#b9a57c", "Swamp": "#707d53", "Coast": "#d3c796", "Hole": "#3a342f",
    "Sandbag": "#a3936f", "Pedestal": "#c7bfae", "Objective": "#d8b45a", "Target": "#d8b45a", "Sanctuary": "#d8b45a",
    "Defend": "#d8b45a", "Visit": "#cdb98a", "Boltcaster": "#6c665e",
}
OUTSIDE, OTHER_TERRAIN = "#23262b", "#a0998c"
SIDE_COLORS = {0: "#2f7fe0", 1: "#d63a2f", 2: "#2ea65a", 3: "#e0b21f"}
FINE, DOUBTFUL, NO = "#4fe05c", "#f2a427", "#ff4a3d"         # a destination tile while dragging or placing
MAP_HINT = "Drag a unit to move it, drag the ground to pan, wheel to zoom."
SIZES = (12, 16, 20, 24, 28, 34, 42, 52, 64)


def shade(color, factor):
    parts = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(p * factor))) for p in parts)


def tile_color(cell, middle):
    """Colour of one tile: its terrain, lighter the higher it stands above the map's middle height."""
    name, _, height = cell
    if name is None:
        return OUTSIDE
    return shade(TERRAIN_COLORS.get(name, OTHER_TERRAIN), 1 + max(-0.22, min(0.22, (height - middle) / 40000)))


class MapViewMixin:
    # ------------------------------------------------------------------------------------------------ building
    def _tab_map(self):
        tab = self.map_tab = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab, text="Map")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        top = ttk.Frame(tab)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        top.columnconfigure(0, weight=1)
        self.lbl_map = ttk.Label(top, text="", style="Mid.TLabel")
        self.lbl_map.grid(row=0, column=0, sticky="w")
        self.btn_zoom_out = ttk.Button(top, text="−", width=3, command=lambda: self.map_zoom(-1))
        self.btn_zoom_out.grid(row=0, column=1, padx=2)
        self.btn_zoom_in = ttk.Button(top, text="+", width=3, command=lambda: self.map_zoom(1))
        self.btn_zoom_in.grid(row=0, column=2, padx=2)
        self.btn_map_units = ttk.Button(top, text="Show units", command=self.map_fit_units)
        self.btn_map_units.grid(row=0, column=3, padx=2)
        self.btn_add_unit = ttk.Button(top, text="Add unit…", style="Accent.TButton", command=self.add_unit_clicked)
        self.btn_add_unit.grid(row=0, column=5, padx=(10, 0))
        self.map_textured = tk.BooleanVar(value=mapart is not None)
        self.chk_textures = ttk.Checkbutton(top, text="Textures", variable=self.map_textured, command=self.on_textures_toggled,
                                            state="normal" if mapart else "disabled")
        self.chk_textures.grid(row=0, column=4, padx=(10, 0))
        self._drag, self._placing = None, None
        self._art, self._art_done, self._art_pending, self._art_photos, self._art_polling = {}, {}, set(), {}, False

        self.lbl_stuck = ttk.Label(top, text="", style="Bad.TLabel")
        self.lbl_stuck.grid(row=1, column=0, columnspan=6, sticky="w", pady=(4, 0))
        self.lbl_stuck.grid_remove()
        self.off_row = ttk.Frame(top)                           # units in an army on the map that have no tile
        self.off_row.grid(row=2, column=0, columnspan=6, sticky="ew", pady=(4, 0))
        self.off_row.columnconfigure(0, weight=1)
        self.lbl_off = self._wrap(ttk.Label(self.off_row, text="", style="Bad.TLabel", justify="left"))
        self.lbl_off.grid(row=0, column=0, sticky="ew")
        self.btn_off = ttk.Button(self.off_row, text="Put on a tile…", command=self.place_off_map_clicked)
        self.btn_off.grid(row=0, column=1, padx=(10, 0))
        self.off_row.grid_remove()
        self._off_map = []
        area = ttk.Frame(tab)
        area.grid(row=1, column=0, sticky="nsew")
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=1)
        c = self.map_canvas = tk.Canvas(area, background=OUTSIDE, highlightthickness=0, width=600, height=420)
        c.grid(row=0, column=0, sticky="nsew")
        ys = ttk.Scrollbar(area, orient="vertical", command=c.yview)
        ys.grid(row=0, column=1, sticky="ns")
        xs = ttk.Scrollbar(area, orient="horizontal", command=c.xview)
        xs.grid(row=1, column=0, sticky="ew")
        c.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
        c.bind("<ButtonPress-1>", self.on_map_press)
        c.bind("<B1-Motion>", self.on_map_drag)
        c.bind("<ButtonRelease-1>", self.on_map_release)
        self.root.bind("<Escape>", lambda e: self.cancel_placing(), add="+")
        c.bind("<Motion>", self.on_map_hover)
        c.bind("<Leave>", lambda e: self.lbl_tile.configure(text=MAP_HINT))
        c.bind("<Button-4>", lambda e: self.map_zoom(1, e))          # mouse wheel (X11)
        c.bind("<Button-5>", lambda e: self.map_zoom(-1, e))
        c.bind("<MouseWheel>", lambda e: self.map_zoom(1 if e.delta > 0 else -1, e))
        low = ttk.Frame(tab)
        low.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        low.columnconfigure(0, weight=1)
        self.lbl_tile = ttk.Label(low, text=MAP_HINT)
        self.lbl_tile.grid(row=0, column=0, sticky="w")
        ttk.Label(low, text="blue yours  ·  red enemy  ·  green other  ·  yellow partner  ·  grey has moved",
                  style="Muted.TLabel").grid(row=1, column=0, sticky="w")

        side = ttk.Frame(tab, padding=(10, 0, 0, 0), width=366)
        side.grid(row=0, column=1, rowspan=3, sticky="nsew")
        side.grid_propagate(False)
        side.columnconfigure(0, weight=1)
        side.rowconfigure(5, weight=1)
        head = ttk.Frame(side)
        head.grid(row=0, column=0, sticky="ew")
        head.columnconfigure(1, weight=1)
        self.map_portrait = ttk.Label(head)
        self.map_portrait.grid(row=0, column=0, padx=(0, 10), sticky="n")
        self.map_unit_head = ttk.Label(head, text="", justify="left")
        self.map_unit_head.grid(row=0, column=1, sticky="nw")
        health = ttk.Frame(side)
        health.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(health, text="Health", style="Mid.TLabel").pack(side="left", padx=(0, 8))
        self.hp_var = tk.StringVar()
        self.spin_hp = ttk.Spinbox(health, from_=1, to=99, textvariable=self.hp_var, width=4, justify="right")
        self.spin_hp.pack(side="left")
        self.spin_hp.bind("<Return>", lambda e: self.hp_clicked())
        self.lbl_hp_max = ttk.Label(health, text="")
        self.lbl_hp_max.pack(side="left", padx=(6, 0))
        self.btn_hp_full = ttk.Button(health, text="Full", width=5, command=self.hp_full_clicked)
        self.btn_hp_full.pack(side="right")
        self.btn_hp = ttk.Button(health, text="Set", width=5, command=self.hp_clicked)
        self.btn_hp.pack(side="right", padx=6)
        beast = self.gauge_row = ttk.Frame(side)               # shown for laguz only
        beast.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        beast.columnconfigure(0, weight=1)
        line = ttk.Frame(beast)
        line.grid(row=0, column=0, sticky="ew")
        ttk.Label(line, text="Gauge", style="Mid.TLabel").pack(side="left", padx=(0, 8))
        self.gauge_var = tk.StringVar()
        self.spin_gauge = ttk.Spinbox(line, from_=0, to=U.GAUGE_MAX, textvariable=self.gauge_var, width=4, justify="right")
        self.spin_gauge.pack(side="left")
        self.spin_gauge.bind("<Return>", lambda e: self.gauge_clicked())
        ttk.Label(line, text=f"of {U.GAUGE_MAX}").pack(side="left", padx=(6, 0))
        self.btn_gauge_empty = ttk.Button(line, text="Empty", width=6, command=lambda: self.gauge_end_clicked(0))
        self.btn_gauge_empty.pack(side="right")
        self.btn_gauge_full = ttk.Button(line, text="Full", width=5, command=lambda: self.gauge_end_clicked(U.GAUGE_MAX))
        self.btn_gauge_full.pack(side="right", padx=6)
        self.btn_gauge = ttk.Button(line, text="Set", width=5, command=self.gauge_clicked)
        self.btn_gauge.pack(side="right")
        self.lbl_gauge = ttk.Label(beast, text="", style="Muted.TLabel", wraplength=345, justify="left")
        self.lbl_gauge.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        beast.grid_remove()
        self.btn_moved = ttk.Button(side, text="Mark as moved", command=self.map_toggle_moved)
        self.btn_moved.grid(row=3, column=0, sticky="ew", pady=(8, 2))
        self.lbl_moved = ttk.Label(side, text="", style="Muted.TLabel", wraplength=345, justify="left")
        self.lbl_moved.grid(row=4, column=0, sticky="ew")
        items = ttk.Frame(side)
        items.grid(row=5, column=0, sticky="nsew", pady=(8, 0))
        self.map_items = InventoryView(self, items, lambda: self.map_key, compact=True)
        self.btn_map_open = ttk.Button(side, text="Stats, class and skills in the Units tab", command=self.map_open_unit)
        self.btn_map_open.grid(row=6, column=0, sticky="ew", pady=(10, 0))
        self.btn_map_remove = ttk.Button(side, text="Remove unit…", command=lambda: self.remove_unit_clicked(self.map_key))
        self.btn_map_remove.grid(row=7, column=0, sticky="ew", pady=(4, 0))

        self.map_key, self.battle_map, self.map_size, self._map_cache, self._map_shown = None, None, 28, {}, None
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.on_tab_changed())

    def on_tab_changed(self):
        if self.notebook.select() == str(self.map_tab) and self._map_shown is None:
            self.fill_map()

    # ------------------------------------------------------------------------------------------------ filling
    def _load_map(self):
        """(Map, None) for the open slot, or (None, why not)."""
        if not self.sv:
            return None, "Open a save to see a map."
        if not self._in_suspend():
            return None, "The map shows a battle in progress. Pick a BATTLE SUSPEND in the slot list above (suspend from the map menu in game)."
        slot = bytes(self.sv.raw[gci.GCI_HDR + self.sv.base:gci.GCI_HDR + self.sv.base + self.sv.size])
        folder = M.name_in_slot(slot, self.sv.sec)
        try:
            if folder not in self._map_cache:
                self._map_cache[folder] = M.load(folder)
        except Exception as e:                    # a map that cannot be read must not take the editor down
            return None, f"The map '{folder}' could not be read from the game files: {e}"
        return self._map_cache[folder], None

    def map_units(self):
        """{unit key: details} of everyone standing on the map (carried units ride along with their carrier)."""
        out = {}
        for key in self.sv.rec:
            r = U.unit_bytes(self.sv, key)
            if r[4] in gci.ON_MAP_ARMIES and not r[gci.STATE_BYTE] & gci.CARRIED and self.battle_map.inside(r[gci.MAP_X], r[gci.MAP_Y]):
                out[key] = model.unit_details(self.game, self.sv, key)
        return out

    def fill_map(self):
        """Redraw the map and the side panel from the working copy; keeps the view, the zoom and the chosen unit."""
        canvas = self.map_canvas
        shown = (self.sv.base, id(self.sess)) if self.sv else None
        fresh = shown != self._map_shown
        self.battle_map, why = self._load_map()
        canvas.delete("all")
        state = "normal" if self.battle_map else "disabled"
        for button in (self.btn_zoom_in, self.btn_zoom_out, self.btn_map_units, self.btn_add_unit):
            button.configure(state=state)
        if fresh or not self.battle_map:
            self.cancel_placing(redraw=False)
        if not self.battle_map:
            self.lbl_stuck.grid_remove()
            self.off_row.grid_remove()
            self._off_map = []
            self.map_key, self._map_shown = None, None
            self.lbl_map.configure(text="No battle to show")
            canvas.configure(scrollregion=(0, 0, 1, 1))
            canvas.create_text(20, 20, anchor="nw", width=520, fill="#e8e8e8", text=why)
            self.fill_map_panel()
            return
        slot = bytes(self.sv.raw[gci.GCI_HDR + self.sv.base:gci.GCI_HDR + self.sv.base + self.sv.size])
        turn, phase = M.turn_in_slot(slot, self.sv.sec)
        self._map_title = (f"Turn {turn}  ·  {'your' if phase == 0 else gci.ARMY_NAMES.get(phase, 'another') + chr(39) + 's'} phase"
                           f"  ·  map {self.battle_map.folder}")
        self.lbl_map.configure(text=self._map_title)
        self._units_on_map = self.map_units()
        stuck = [d["name"] for d in self._units_on_map.values() if d["stranded"]]
        if stuck:
            self.lbl_stuck.configure(text=f"Invisible in game: {', '.join(stuck[:6])}{'…' if len(stuck) > 6 else ''}. "
                                          "Click one, then \"Make visible in game\".")
            self.lbl_stuck.grid()
        else:
            self.lbl_stuck.grid_remove()
        self._off_map = U.off_map(self.sv, self.battle_map)
        if self._off_map:
            there = [f"{self.sv.pid_label(k)} (at {U.unit_bytes(self.sv, k)[gci.MAP_X]}, {U.unit_bytes(self.sv, k)[gci.MAP_Y]})"
                     for k in self._off_map]
            self.lbl_off.configure(text=f"Outside the map, so not drawn: {', '.join(there[:4])}{'…' if len(there) > 4 else ''}")
            self.off_row.grid()
        else:
            self.off_row.grid_remove()
        if fresh:
            self._map_shown = shown
            if self.map_key not in self._units_on_map:
                ike = self.sv.pid_of("IKE")
                self.map_key = ike if ike in self._units_on_map else next(iter(self._units_on_map), None)
            self.map_fit_units()
        else:
            if self.map_key not in self.sv.rec:
                self.map_key = None
            self.draw_map()
        self.fill_map_panel()

    # --- the textured picture, drawn on a second thread ------------------------------------------------------------------
    def _art_photo(self, size):
        """The textured map at `size` pixels per tile, or None while there is none (then it is being drawn, or cannot be)."""
        if not (mapart and self.map_textured.get()):
            return None
        key = (self.game, self.battle_map.folder)
        art = self._art.get(key)
        if art is None:
            if key not in self._art_pending:
                self._art_pending.add(key)
                worker = threading.Thread(target=self._make_art, args=(key, self.battle_map.bounds()), daemon=True)
                self.root.after(60, worker.start)                    # let the flat map appear first
                if not self._art_polling:
                    self._art_polling = True
                    self.root.after(200, self._poll_art)
            return None
        if isinstance(art, Exception):
            return None
        name = (key, size)
        if name not in self._art_photos:
            while len(self._art_photos) >= 3:                       # big pictures: keep only the last few zoom levels
                del self._art_photos[next(iter(self._art_photos))]
            self._art_photos[name] = tk.PhotoImage(master=self.root, data=mapart.ppm(mapart.resample(art, ART_PIXELS, size)),
                                                   format="PPM")
        return self._art_photos[name]

    def _make_art(self, key, bounds):
        try:
            self._art_done[key] = mapart.render(key[1], ART_PIXELS, bounds)
        except Exception as e:                      # the flat colours stay up; the title says why
            self._art_done[key] = e

    def _poll_art(self):
        arrived = list(self._art_done)
        for key in arrived:
            self._art[key] = self._art_done.pop(key)
            self._art_pending.discard(key)
        if self.battle_map and (self.game, self.battle_map.folder) in arrived:
            view = self.map_canvas.xview()[0], self.map_canvas.yview()[0]
            self.draw_map()
            self.map_canvas.xview_moveto(view[0])
            self.map_canvas.yview_moveto(view[1])
        self._art_polling = bool(self._art_pending)
        if self._art_polling:
            self.root.after(200, self._poll_art)

    def on_textures_toggled(self):
        if self.battle_map:
            view = self.map_canvas.xview()[0], self.map_canvas.yview()[0]
            self.draw_map()
            self.map_canvas.xview_moveto(view[0])
            self.map_canvas.yview_moveto(view[1])

    def _draw_flat(self, m, s, x0, y0, x1, y1):
        canvas = self.map_canvas
        heights = sorted(c[2] for c in m.cells if c[0] is not None)
        middle = heights[len(heights) // 2]
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                cell = m.at(x, y)
                px, py = (x - x0) * s, (y - y0) * s
                canvas.create_rectangle(px, py, px + s, py + s, fill=tile_color(cell, middle), width=1 if s >= 20 else 0,
                                        outline=shade(tile_color(cell, middle), 0.86), tags="tile")
                if cell[0] == "Stairs" and s >= 16:
                    for k in (1, 2, 3):
                        canvas.create_line(px + 2, py + k * s / 4, px + s - 2, py + k * s / 4, fill="#8f8268", tags="tile")

    def draw_map(self):
        canvas, m, s = self.map_canvas, self.battle_map, self.map_size
        canvas.delete("all")
        x0, y0, x1, y1 = self.map_box = m.bounds()
        photo = self._art_photo(s)
        note = ""
        if photo:
            canvas.create_image(0, 0, anchor="nw", image=photo, tags=("tile", "art"))
        else:
            self._draw_flat(m, s, x0, y0, x1, y1)
            if mapart and self.map_textured.get():
                art = self._art.get((self.game, m.folder))
                note = f"  ·  textures failed: {art}" if isinstance(art, Exception) else "  ·  drawing textures…"
        self.lbl_map.configure(text=self._placing_title() or self._map_title + note)
        pics = getattr(self, "pics", None)
        for key, d in sorted(self._units_on_map.items(), key=lambda kv: kv[1]["stranded"]):      # invisible ones on top
            px, py = (d["pos"][0] - x0) * s, (d["pos"][1] - y0) * s
            record = U.unit_bytes(self.sv, key)
            moved = U.has_acted(record)
            color = SIDE_COLORS.get(d["army"], GREY)
            tags = ("unit", f"unit{key}")
            canvas.create_rectangle(px + 1, py + 1, px + s - 1, py + s - 1, fill="#5b5f66" if moved else shade(color, 0.55),
                                    outline="#9aa0a8" if moved else color, width=max(2, s // 14), tags=tags)
            image = pics.portrait(self.sv.person(key), s - 4, grey=moved) if pics else None
            if image:
                canvas.create_image(px + s // 2, py + s // 2, image=image, tags=tags)
            else:
                canvas.create_text(px + s // 2, py + s // 2, text=d["name"][:2], fill="white", tags=tags)
            if s >= 20:                                 # a bar for hit points under the portrait
                share = max(0.0, min(1.0, d["hp_now"] / max(1, d["stats"][0])))
                canvas.create_rectangle(px + 2, py + s - 5, px + s - 2, py + s - 2, fill="#20242a", width=0, tags=tags)
                canvas.create_rectangle(px + 2, py + s - 5, px + 2 + (s - 4) * share, py + s - 2, width=0, tags=tags,
                                        fill="#9aa0a8" if moved else "#5fd35f" if share > 0.5 else "#e8c02e" if share > 0.25 else "#e2483a")
            if d["hidden"]:                             # the game does not show it: dashed, and marked if that is a fault
                canvas.create_rectangle(px + 1, py + 1, px + s - 1, py + s - 1, outline="#ffffff", width=2, dash=(3, 3), tags=tags)
                if d["stranded"]:
                    canvas.create_text(px + s - 7, py + 8, text="!", fill="#ff4a3d", font=self.f_mid, tags=tags)
            if record[gci.STATE_BYTE] & gci.CARRYING:
                canvas.create_oval(px + s - 9, py + 1, px + s - 1, py + 9, fill="#ffd54a", outline="black", tags=tags)
        canvas.configure(scrollregion=(0, 0, (x1 - x0 + 1) * s, (y1 - y0 + 1) * s))
        self.mark_selected()

    def mark_selected(self):
        canvas, s = self.map_canvas, self.map_size
        canvas.delete("chosen")
        d = getattr(self, "_units_on_map", {}).get(self.map_key)
        if d and self.battle_map:
            px, py = (d["pos"][0] - self.map_box[0]) * s, (d["pos"][1] - self.map_box[1]) * s
            canvas.create_rectangle(px - 2, py - 2, px + s + 2, py + s + 2, outline="#ffffff", width=3, tags="chosen")
            canvas.create_rectangle(px - 4, py - 4, px + s + 4, py + s + 4, outline="#101214", width=1, tags="chosen")

    # ------------------------------------------------------------------------------------------------ view
    def _canvas_size(self):
        self.map_canvas.update_idletasks()
        w, h = self.map_canvas.winfo_width(), self.map_canvas.winfo_height()
        return (w, h) if w > 50 else (int(self.map_canvas.cget("width")), int(self.map_canvas.cget("height")))

    def map_fit_units(self):
        """Zoom and scroll so that everyone on the map is in view, as large as that allows."""
        if not self.battle_map:
            return
        spots = [d["pos"] for d in self._units_on_map.values()] or [(self.battle_map.width // 2, self.battle_map.height // 2)]
        xs, ys = [p[0] for p in spots], [p[1] for p in spots]
        w, h = self._canvas_size()
        across, down = max(xs) - min(xs) + 3, max(ys) - min(ys) + 3
        self.map_size = max([s for s in SIZES if s * across <= w and s * down <= h and s <= 42] or [SIZES[1]])
        self.draw_map()
        self.center_on((min(xs) + max(xs) + 1) / 2, (min(ys) + max(ys) + 1) / 2)

    def center_on(self, tx, ty, at=None):
        """Scroll so that map position (tx, ty), in tiles, sits at canvas point `at` (the middle by default)."""
        s, (x0, y0, x1, y1) = self.map_size, self.map_box
        w, h = self._canvas_size()
        ax, ay = at or (w / 2, h / 2)
        self.map_canvas.xview_moveto(max(0.0, ((tx - x0) * s - ax) / ((x1 - x0 + 1) * s)))
        self.map_canvas.yview_moveto(max(0.0, ((ty - y0) * s - ay) / ((y1 - y0 + 1) * s)))

    def map_zoom(self, step, event=None):
        if not self.battle_map:
            return
        now = SIZES.index(self.map_size)
        new = max(0, min(len(SIZES) - 1, now + step))
        if new == now:
            return
        w, h = self._canvas_size()
        at = (event.x, event.y) if event else (w / 2, h / 2)
        tx = self.map_canvas.canvasx(at[0]) / self.map_size + self.map_box[0]
        ty = self.map_canvas.canvasy(at[1]) / self.map_size + self.map_box[1]
        self.map_size = SIZES[new]
        self.draw_map()
        self.center_on(tx, ty, at)

    def map_tile_at(self, x, y):
        """Map tile under canvas window point (x, y), or None."""
        if not self.battle_map:
            return None
        tx = int(self.map_canvas.canvasx(x) // self.map_size) + self.map_box[0]
        ty = int(self.map_canvas.canvasy(y) // self.map_size) + self.map_box[1]
        return (tx, ty) if self.battle_map.inside(tx, ty) else None

    def unit_on_tile(self, tile):
        """The unit on a tile; where an invisible one shares it with another, the invisible one (it is drawn on top)."""
        if not self.battle_map:
            return None
        there = [(d["stranded"], k) for k, d in getattr(self, "_units_on_map", {}).items() if d["pos"] == tile]
        return max(there, key=lambda t: t[0])[1] if there else None

    def on_map_press(self, event):
        self._drag = None
        if self._placing:
            tile = self.map_tile_at(event.x, event.y)
            if tile:
                self.place_at(tile)
            return
        self.map_canvas.scan_mark(event.x, event.y)
        key = self.unit_on_tile(self.map_tile_at(event.x, event.y))
        if key is not None:
            self.map_select(key)
            self._drag = dict(key=key, x=event.x, y=event.y, moving=False)

    def on_map_drag(self, event):
        if not self.battle_map or self._placing:
            return self.on_map_hover(event)
        d = self._drag
        if not d:
            return self.map_canvas.scan_dragto(event.x, event.y, gain=1)
        d["moving"] = d["moving"] or abs(event.x - d["x"]) + abs(event.y - d["y"]) > 8
        if d["moving"]:
            w, h = self._canvas_size()
            if not 24 < event.x < w - 24:                       # near an edge: bring more of the map into view
                self.map_canvas.xview_scroll(1 if event.x > w / 2 else -1, "units")
            if not 24 < event.y < h - 24:
                self.map_canvas.yview_scroll(1 if event.y > h / 2 else -1, "units")
            self._ghost(event, d["key"], d["key"])

    def on_map_release(self, event):
        d, self._drag = self._drag, None
        self.map_canvas.delete("ghost")
        if d and d["moving"]:
            tile = self.map_tile_at(event.x, event.y)
            if tile and d["key"] in self._units_on_map and tile != self._units_on_map[d["key"]]["pos"]:
                self.move_unit(d["key"], *tile)

    def on_map_hover(self, event):
        tile = self.map_tile_at(event.x, event.y)
        if self._placing:
            self._ghost(event, self._placing["key"], None)
        if not tile:
            return self.lbl_tile.configure(text=MAP_HINT)
        key = self.unit_on_tile(tile)
        text = f"tile {tile[0]}, {tile[1]}  ·  {self.battle_map.at(*tile)[0] or 'outside the map'}"
        if key is not None:
            d = self._units_on_map[key]
            text += f"  ·  {d['name']}, {d['cls']}, HP {d['hp_now']} of {d['stats'][0]}"
            if d["gauge"]:
                text += f", gauge {U.GAUGE_MAX if d['gauge']['fixed'] else d['gauge']['value']} of {U.GAUGE_MAX}"
        self.lbl_tile.configure(text=text)

    def tile_verdict(self, tile, key, mover=None):
        """The colour a destination is marked with for unit `key`: fine, against the terrain rules, or impossible."""
        try:
            return DOUBTFUL if U.tile_problems(self.sv, self.battle_map, U.unit_ctx(self.sv, self.game, key)["cls"], *tile, mover=mover) else FINE
        except U.UnitError:
            return NO

    def _ghost(self, event, key, mover):
        """The unit's portrait under the pointer and a mark on the tile it would land on."""
        canvas, s = self.map_canvas, self.map_size
        canvas.delete("ghost")
        tile = self.map_tile_at(event.x, event.y)
        if not tile:
            return
        px, py = (tile[0] - self.map_box[0]) * s, (tile[1] - self.map_box[1]) * s
        canvas.create_rectangle(px, py, px + s, py + s, outline=self.tile_verdict(tile, key, mover), width=3, tags="ghost")
        pics = getattr(self, "pics", None)
        image = pics.portrait(self.sv.person(key), s - 4) if pics else None
        if image:
            canvas.create_image(canvas.canvasx(event.x) + s * 0.7, canvas.canvasy(event.y) - s * 0.7, image=image, tags="ghost")

    # ------------------------------------------------------------------------------------------------ moving and adding units
    def move_unit(self, key, x, y, override=False, ask=None):
        ed = self._plan(U.plan_move, self.game, key, x, y, self.battle_map)
        return self.commit_edit(ed, override, ask) if ed else None

    def add_unit_clicked(self):
        if self._placing:
            return self.cancel_placing()
        if self.battle_map:
            pick = AddUnitDialog(self.root, self.game, self.sv, getattr(self, "pics", None)).show()
            if pick:
                self.start_placing(pick)

    def place_off_map_clicked(self):
        """The next click on the map gives the first unit that has no tile one."""
        if self._placing:
            return self.cancel_placing()
        if self.battle_map and self._off_map:
            key = self._off_map[0]
            self.start_placing(dict(kind="return", key=key, army=U.unit_bytes(self.sv, key)[4], name=self.sv.pid_label(key),
                                    reclass=False))

    def _placing_title(self):
        p = self._placing
        return f"Click a tile for {p['name']} ({U.MAP_ARMIES[p['army']]})  ·  Esc cancels" if p else None

    def start_placing(self, pick):
        """The next click on the map puts the chosen unit there (pick: what AddUnitDialog returns)."""
        self._placing = pick
        self.map_canvas.configure(cursor="crosshair")
        self.btn_add_unit.configure(text="Cancel adding")
        self.lbl_map.configure(text=self._placing_title())

    def cancel_placing(self, redraw=True):
        if not self._placing:
            return
        self._placing = None
        self.map_canvas.delete("ghost")
        self.map_canvas.configure(cursor="")
        self.btn_add_unit.configure(text="Add unit…")
        if redraw and self.battle_map:
            self.lbl_map.configure(text=self._map_title)

    def place_at(self, tile, override=False, ask=None):
        """Put the unit being added onto `tile`. Returns its key, or None (then Jorge keeps waiting for another tile)."""
        p = self._placing
        if not p:
            return None
        if p["kind"] == "return":
            ed = self._plan(U.plan_move, self.game, p["key"], *tile, self.battle_map)
        elif p["kind"] == "deploy":
            ed = self._plan(U.plan_deploy, self.game, p["key"], *tile, self.battle_map)
        else:
            ed = self._plan(U.plan_new_unit, self.game, p["key"], p["army"], *tile, self.battle_map)
        if not ed:
            return None
        self._placing, waiting = None, self._placing                  # so the redraw after the edit shows the normal title
        if not self.commit_edit(ed, override, ask):
            self._placing = waiting
            return None
        self._placing = waiting
        self.cancel_placing()
        key = p["key"] if p["kind"] != "copy" else next(k for k, index in self.sv.roster.items() if index == ed.slot_index)
        self.map_select(key)
        if p["reclass"]:
            chosen = ClassPicker(self.root, self.game, self.sv, key).show()
            if chosen:
                self.change_class(key, *chosen)
        return key

    # ------------------------------------------------------------------------------------------------ the chosen unit
    def map_select(self, key):
        self.map_key = key
        self.mark_selected()
        self.fill_map_panel()
        if self.units_tree.exists(str(key)):              # the Units tab follows, so both show the same unit
            self.units_tree.selection_set(str(key))
            self.units_tree.see(str(key))

    def fill_map_panel(self):
        key = self.map_key if self.battle_map else None
        if key is None:
            self.map_portrait.configure(image="")
            self.map_unit_head.configure(text="Click a unit on the map." if self.battle_map else "")
            self.hp_var.set("")
            self.lbl_hp_max.configure(text="")
            for widget in (self.spin_hp, self.btn_hp, self.btn_hp_full):
                widget.configure(state="disabled")
            self.btn_moved.configure(text="Mark as moved", state="disabled")
            self.lbl_moved.configure(text="")
            self.btn_map_open.configure(state="disabled")
            self.btn_map_remove.configure(state="disabled")
            self.gauge_row.grid_remove()
            self.map_items.fill()
            return
        d = model.unit_details(self.game, self.sv, key)
        self.fill_gauge(d["gauge"])
        record = U.unit_bytes(self.sv, key)
        moved = U.has_acted(record)
        pics = getattr(self, "pics", None)
        self.map_portrait.configure(image=(pics.portrait(self.sv.person(key), 96, grey=moved) if pics else None) or "")
        self.map_unit_head.configure(text=f"{d['name']}\n{d['cls']}  ·  Lv {d['level']}\n{d['side']}\nHP {d['hp_now']} of {d['stats'][0]}\n"
                                          f"tile {d['pos'][0]}, {d['pos'][1]}\nCn {d['build']}  Mv {d['mv']}  Wt {d['wt']}")
        self.spin_hp.configure(state="normal", to=d["stats"][0])
        self.hp_var.set(str(d["hp_now"]))
        self.lbl_hp_max.configure(text=f"of {d['stats'][0]}")
        self.btn_hp.configure(state="normal")
        self.btn_hp_full.configure(state="normal" if d["hp_now"] < d["stats"][0] else "disabled")
        mine = d["army"] == 0
        self.btn_moved.configure(text="Let it move again" if moved else "Mark as moved", state="normal" if mine else "disabled")
        if mine:
            self.lbl_moved.configure(text="Has moved this turn." if moved else "Can still move this turn.")
        else:
            self.lbl_moved.configure(text="Only your units: the game refreshes everyone when a phase ends, so greying this one would be "
                                          "undone before its turn.")
        if d["stranded"]:
            self.btn_moved.configure(text="Make visible in game", state="normal")
            self.lbl_moved.configure(text="Invisible in game: it still carries the marks of having fallen, so the battle gives it no figure.")
        elif d["hidden"]:
            self.lbl_moved.configure(text=self.lbl_moved.cget("text") + " The game is not showing this unit at the moment.")
        self.btn_map_open.configure(state="normal")
        self.btn_map_remove.configure(state="normal")
        self.map_items.fill()

    def set_unit_hp(self, key, hp, override=False, ask=None):
        ed = self._plan(U.plan_hp, self.game, key, hp)
        if not ed:
            self.fill_map_panel()                           # put the box back to what the unit really has
            return None
        return self.commit_edit(ed, override, ask)

    def hp_clicked(self):
        if self.map_key is None:
            return
        text = self.hp_var.get().strip()
        if not text.isdigit():
            messagebox.showerror("Health", "Type the health as a whole number, for example 25.")
            return self.fill_map_panel()
        if int(text) != U.unit_bytes(self.sv, self.map_key)[23]:
            self.set_unit_hp(self.map_key, int(text))

    def hp_full_clicked(self):
        if self.map_key is not None:
            self.set_unit_hp(self.map_key, U.unit_ctx(self.sv, self.game, self.map_key)["totals"][0])

    def fill_gauge(self, g):
        """The beast-gauge row under the health box: only laguz have one."""
        if g is None:
            return self.gauge_row.grid_remove()
        self.gauge_row.grid()
        editable = not g["fixed"]
        self.gauge_var.set(str(U.GAUGE_MAX if g["fixed"] else g["value"]))
        self.spin_gauge.configure(state="normal" if editable else "disabled")
        self.btn_gauge.configure(state="normal" if editable else "disabled")
        self.btn_gauge_full.configure(state="normal" if editable and g["value"] != U.GAUGE_MAX else "disabled")
        self.btn_gauge_empty.configure(state="normal" if editable and g["value"] != 0 else "disabled")
        self.lbl_gauge.configure(text=U.gauge_outlook(g))

    def set_unit_gauge(self, key, value, override=False, ask=None):
        ed = self._plan(U.plan_gauge, self.game, key, value)
        if not ed:
            self.fill_map_panel()                           # put the box back to what the unit really has
            return None
        return self.commit_edit(ed, override, ask)

    def gauge_clicked(self):
        if self.map_key is None:
            return
        text = self.gauge_var.get().strip()
        if not text.isdigit():
            messagebox.showerror("Beast gauge", f"Type the gauge as a whole number from 0 to {U.GAUGE_MAX}.")
            return self.fill_map_panel()
        if int(text) != U.unit_bytes(self.sv, self.map_key)[U.GAUGE_BYTE]:
            self.set_unit_gauge(self.map_key, int(text))

    def gauge_end_clicked(self, value):
        if self.map_key is not None:
            self.set_unit_gauge(self.map_key, value)

    def set_unit_acted(self, key, acted, override=False, ask=None):
        ed = self._plan(U.plan_acted, self.game, key, acted)
        return self.commit_edit(ed, override, ask) if ed else None

    def make_unit_visible(self, key, override=False, ask=None):
        ed = self._plan(U.plan_unhide, self.game, key, self.battle_map)
        return self.commit_edit(ed, override, ask) if ed else None

    def map_toggle_moved(self):
        """The wide button under the health box: the moved state, or for an invisible unit the repair."""
        if self.map_key is not None:
            record = U.unit_bytes(self.sv, self.map_key)
            if U.is_stranded(record):
                self.make_unit_visible(self.map_key)
            else:
                self.set_unit_acted(self.map_key, not U.has_acted(record))

    def map_open_unit(self):
        if self.map_key is not None and self.units_tree.exists(str(self.map_key)):
            self.units_tree.selection_set(str(self.map_key))
            self.units_tree.see(str(self.map_key))
            self.notebook.select(1)
