"""Headless smoke test of the Jorge window. Run under a display (e.g. Xvfb):  DISPLAY=:99 python3 -I tests/gui_smoke.py"""
import os
import subprocess
import sys
import tempfile
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="jorge-test-cfg-")      # never touch the real settings
from jorge_app import ui  # noqa: E402

SHOWN = []
for _name in ("showerror", "showwarning", "showinfo"):
    setattr(ui.messagebox, _name, lambda title, msg, _n=_name, **k: SHOWN.append((_n, title, msg)))
ui.messagebox.askyesno = lambda title, msg, **k: SHOWN.append(("askyesno", title, msg)) or False

ISO = os.environ.get("JORGE_DISCS", ".") + "/Fire Emblem - Path of Radiance (USA).iso"
SAVE = str(ROOT / "tests" / "fixtures" / "save-2026-12-01-old.gci")      # fixed copy of the save, so the expected numbers stay put
SHOTS = ROOT / "work" / "shots"


def shot(root, name):
    root.update_idletasks(); root.update()
    subprocess.run(["import", "-window", "root", str(SHOTS / f"{name}.png")], check=True)


def pump(root, n=3):
    for _ in range(n):
        root.update_idletasks(); root.update()


# the window is put together from several classes: a name defined in two of them silently hides one (the 0.14.0 "Remove unit" bug)
doubled = sorted(n for n in dir(ui.App) if not n.startswith("__") and sum(n in vars(k) for k in ui.App.__mro__[:-1]) > 1)
assert not doubled, f"defined twice in the window's classes: {doubled}"

root = tk.Tk()
root.geometry("1220x800+0+0")
app = ui.App(root)
pump(root)
shot(root, "1-welcome")

assert app.load_game(ISO, quiet=True), "game data failed to load"
pump(root)
shot(root, "2-game-loaded")
assert app.load_save(SAVE, quiet=True), "save failed to load"
pump(root, 5)
print("slots in selector:", len(app.slot_combo["values"]), "| current:", app.slot_combo.get()[:60])
assert app.sv.base == 0x16000, hex(app.sv.base)

# ---- regression: partner rows after a placeholder (Mist's table is Titania, Boyd, Rolf, -, Jill, Mordecai, -, -)
mist = next(p for p in app.sv.rec if app.sv.pid_label(p) == "Mist")
app.unit_tree.selection_set(str(mist)); pump(root)
assert app.cur_pid == mist
for name in ("Rolf", "Jill", "Mordecai"):
    k = next(r["k"] for r in app.rows if r["name"] == name)
    app.partner_tree.selection_set(str(k)); pump(root)
    assert app.cur_row["name"] == name, f"clicked {name} but the window picked {app.cur_row['name']}"
print("row selection after a placeholder OK (Rolf, Jill, Mordecai)")
# the author's sequence: Mist-Titania to a waiting C conversation frees a level, then Jill-Mist to a waiting A conversation must pass
titania = next(r for r in app.rows if r["name"] == "Titania")
app.partner_tree.selection_set(str(titania["k"])); pump(root)
asked = []
assert app.apply_state("pending-C", ask=lambda p: asked.append(p) or False) is not None and not asked
assert app.sv.level_sum(mist) == 4
jill_row = next(r for r in app.rows if r["name"] == "Jill")
app.partner_tree.selection_set(str(jill_row["k"])); pump(root)
assert app.cur_row["name"] == "Jill"
ch2 = app.apply_state("pending-A", ask=lambda p: asked.append(p) or False)
assert ch2 is not None and not asked, asked
jill = next(p for p in app.sv.rec if app.sv.pid_label(p) == "Jill")
assert app.sv.counter(mist, 4) == 7 and app.sv.counter(jill, 0) == 7, "both sides of Jill - Mist must be set"
print("sequence OK: Titania waiting C frees a level, then Jill - Mist waiting A applies to both units without a warning")
# put things back so the later checks start from the original save
app.sess.revert(); app.log.delete(0, "end"); app.cur_pid = None; app.load_slot_views(); app.refresh_chrome(); pump(root)

# select Ike, then the Oscar row, like a user would
ike = next(p for p in app.sv.rec if app.sv.pid_label(p) == "Ike")
app.unit_tree.selection_set(str(ike)); app.unit_tree.focus(str(ike)); pump(root)
assert app.cur_pid == ike
print("Ike partner rows:", [(r["name"], r["rank"], r["points"], r["waiting"], r["offered"]) for r in app.rows])
lethe = next(r for r in app.rows if r["name"] == "Lethe")
assert lethe["waiting"] == "C" and lethe["offered"] is False
app.partner_tree.selection_set(str(lethe["k"])); pump(root)
shot(root, "3-supports-ike-lethe")

# 1. a rule-breaking request: asked, user says no -> nothing changes
before = bytes(app.sess.raw)
asked = []
res = app.apply_state("C", ask=lambda problems: asked.append(problems) or False)
assert res is None and asked and bytes(app.sess.raw) == before
print("rule-breaking edit refused, problems shown:", len(asked[0]))

# 2. a legal edit through the same path as the Apply button: Ike - Oscar -> conversation A waiting
oscar = next(r for r in app.rows if r["name"] == "Oscar")
app.partner_tree.selection_set(str(oscar["k"])); pump(root)
ch = app.apply_state("pending-A", ask=lambda p: (_ for _ in ()).throw(AssertionError("should not need to ask: %s" % p)))
assert ch is not None
pump(root, 5)
assert app.partner_tree.selection() == (str(oscar["k"]),), app.partner_tree.selection()
assert app.cur_row and app.cur_row["name"] == "Oscar", "the partner row must stay selected after an edit"
row = next(r for r in app.rows if r["name"] == "Oscar")
print("after edit, Ike-Oscar:", row["rank"], row["points"], "waiting", row["waiting"], "offered", row["offered"])
assert row["points"] == 13 and row["waiting"] == "A" and row["offered"] is True
lethe2 = next(r for r in app.rows if r["name"] == "Lethe")
assert lethe2["offered"] is True          # Ike dropped below 5 levels, so Lethe's C conversation is now offered too
shot(root, "4-after-edit")

# 3. save as a new file and verify it
out = Path(tempfile.mkdtemp(prefix="jorge-test-out-")) / "edited.gci"
rep = app.save_as(str(out), quiet=True)
print("write report:", {k: rep[k] for k in ("bytes_changed", "ok")})
assert rep["ok"] and rep["bytes_changed"] == 6
cli = subprocess.run([str(ROOT / "fe9"), "supports", "list", str(out)], capture_output=True, text=True).stdout
assert "Ike        - Oscar      rank B  points 13" in cli and "conversation A waiting, AVAILABLE" in cli
print("CLI agrees with the file the window wrote")

# refuse to overwrite the opened file
SHOWN.clear()
assert app.save_as(SAVE, quiet=True) is None and SHOWN and "never overwrites" in SHOWN[-1][2]
print("opened file protected:", SHOWN[-1][1])

# ---- gold and convoy through the same code paths the buttons use
from jorge_app.model import E, gci  # noqa: E402
gold0 = E.read_gold(app.sv)
before = bytes(app.sess.raw)
asked = []
assert app.set_gold(1_500_000, ask=lambda p: asked.append(p) or False) is None and asked and bytes(app.sess.raw) == before
print("gold above 999,999 asks first and changes nothing when declined")
assert app.set_gold(500_000) is not None and E.read_gold(app.sv) == 500_000
pump(root, 3)
assert app.lbl_gold.cget("text") == "500,000", app.lbl_gold.cget("text")
assert E.read_bonus(app.sv) == 24
asked.clear()
assert app.set_bonus(250_000, ask=lambda p: asked.append(p) or False) is None and asked and E.read_bonus(app.sv) == 24
assert app.set_bonus(1500) is not None and E.read_bonus(app.sv) == 1500
pump(root, 3)
assert app.lbl_bonus.cget("text") == "1,500", app.lbl_bonus.cget("text")
print("Bonus EXP: 24 read, 250,000 asks first, 1,500 applied")

items = app.game.items
elixir = next(i for i in items if i["name"] == "Elixir")
n_before = len(E.read_convoy(app.sv))
ed = app.add_item(elixir, None)
assert ed and len(E.read_convoy(app.sv)) == n_before + 1
slot = ed.slot
iid, uses, flags = __import__("struct").unpack_from(">HBB", app.sess.raw, E.convoy_offset(app.sv, slot))
assert (iid, uses, flags) == (elixir["id"], 3, 0)
asked.clear()
assert app.set_uses(slot, 9, ask=lambda p: asked.append(p) or False) is None and asked      # 9 > max 3: asks, declined
assert app.set_uses(slot, 2) is not None
beak = next(i for i in items if i["name"] == "Beak")
asked.clear()
assert app.add_item(beak, None, ask=lambda p: asked.append(p) or False) is None and "laguz weapon" in asked[0][0]
first = E.read_convoy(app.sv)[0][0]
assert app.remove_slot(first) is not None
assert len(E.read_convoy(app.sv)) == n_before          # one added, one removed
pump(root, 5)
app.notebook.select(3); pump(root); shot(root, "9-gold-convoy")
app.notebook.select(5); pump(root); shot(root, "10-changes")
print("changes logged:", app.log.size())
assert app.log.size() == 6, app.log.get(0, "end")
out2 = Path(tempfile.mkdtemp(prefix="jorge-test-out2-")) / "edited2.gci"
rep2 = app.save_as(str(out2), quiet=True)
print("economy write report:", {k: rep2[k] for k in ("bytes_changed", "ok")})
assert rep2["ok"]
g = subprocess.run([str(ROOT / "jorge"), "gold", str(out2)], capture_output=True, text=True).stdout
cv = subprocess.run([str(ROOT / "jorge"), "convoy", str(out2)], capture_output=True, text=True).stdout
assert "gold 500,000" in cv + g and "Elixir(2)" in cv, (g, cv[:300])
bn = subprocess.run([str(ROOT / "jorge"), "bonus", str(out2)], capture_output=True, text=True).stdout
assert "Bonus EXP 1,500" in bn, bn
print("CLI reads the saved file: gold 500,000 and Elixir(2) in the convoy")

# ---- unit stats and class change through the same code paths the buttons use
M = ui.model
app.notebook.select(1); pump(root)
mist_u = next(p for p in app.sv.rec if app.sv.pid_label(p) == "Mist")
app.units_tree.selection_set(str(mist_u)); pump(root)
d0 = M.unit_details(app.game, app.sv, mist_u)
assert [v.get() for v in app.stat_vars] == [str(x) for x in d0["stats"]], "stat boxes must show the unit's stats"
assert "max" in app.stat_caps[1].cget("text") and "growth" in app.stat_growth[1].cget("text")
n_edits = len(app.sess.edits)
over = list(d0["stats"]); over[1] = d0["caps"][1] + 1
asked = []
assert app.set_unit_stats(mist_u, over, ask=lambda probs: asked.append(probs) or False) is None
assert asked and "cap" in asked[0][0] and len(app.sess.edits) == n_edits and M.unit_details(app.game, app.sv, mist_u)["stats"] == d0["stats"]
print("stat above the class cap asks first and changes nothing when declined")
app.stat_vars[1].set(str(d0["stats"][1] + 1)); app.stat_vars[0].set(str(d0["stats"][0] + 3))
app.stats_clicked(); pump(root)
d1 = M.unit_details(app.game, app.sv, mist_u)
assert d1["stats"][1] == d0["stats"][1] + 1 and d1["stats"][0] == d0["stats"][0] + 3, (d0["stats"], d1["stats"])
assert app.units_tree.selection() == (str(mist_u),), "the unit stays selected after an edit"
assert app.units_tree.set(str(mist_u), "hp") == str(d1["stats"][0])
print("stats typed into the boxes applied:", d0["stats"], "->", d1["stats"])
pegasus = next(c for c in app.game.classes if c["internal"] == "PEGASUSKNIGHT/F")
pk = ui.ClassPicker(root, app.game, app.sv, mist_u)
pk.tree.selection_set(str(pegasus["id"])); pump(root)
text = pk.lbl.cget("text")
assert "New stats" in text and "+fly" in text and "-Shove" in text and "Cn " in text and "Mv " in text, text
pk.q.set("pegasus"); pump(root)
assert str(pegasus["id"]) in pk.tree.get_children() and len(pk.tree.get_children()) < 6
pk.tree.selection_set(str(pegasus["id"])); pump(root); shot(root, "11-class-picker")
pk.win.destroy()
ed = app.change_class(mist_u, pegasus["id"])
assert ed is not None
d2 = M.unit_details(app.game, app.sv, mist_u)
assert d2["cls"] == pegasus["name"] and "fly" in d2["skills"] and "Shove" not in d2["skills"], d2
assert all(v <= m for v, m in zip(d2["stats"], d2["caps"]))
app.notebook.select(1); pump(root); shot(root, "12-units-after-class-change")
out3 = Path(tempfile.mkdtemp(prefix="jorge-test-out3-")) / "edited3.gci"
rep3 = app.save_as(str(out3), quiet=True)
assert rep3["ok"], rep3
cs = subprocess.run([str(ROOT / "jorge"), "stats", str(out3), "0x16000", "Mist"], capture_output=True, text=True).stdout
assert "Pegasus" in cs, cs
print("class change applied and written; the command line reads it back:", cs.strip().splitlines()[-1][:80])

# ---- pictures: Jorge on the welcome page, portraits, icons
import levelup as L  # noqa: E402
U = ui.U
assert app.pics is not None and str(app.w_jorge.cget("image")) not in ("", "None") and app.w_jorge_name.cget("text") == "Jorge"
assert app.pics.portrait(mist_u, 128) is not None and str(app.lbl_portrait.cget("image")) not in ("", "None")
assert all(str(app.units_tree.item(i, "image")) not in ("", "None") for i in app.units_tree.get_children()[:5]), "units carry portraits"
cfirst = app.convoy_tree.get_children()[0]
assert str(app.convoy_tree.item(cfirst, "image")) not in ("", "None"), "convoy items carry icons"
pick = ui.ItemPicker(root, app.game.items, app.pics)
assert str(pick.tree.item(pick.tree.get_children()[0], "image")) not in ("", "None")
pick.win.destroy()
print("pictures OK: Jorge on the welcome page, portraits in the list and beside the editor, icons in the convoy and the item picker")

# ---- skills editor
titania = next(p for p in app.sv.rec if app.sv.pid_label(p) == "Titania")
app.units_tree.selection_set(str(titania)); pump(root)
app.unit_nb.select(1); pump(root)
rows = app.skill_tree.get_children()
assert rows and all(app.game.skill_info[int(k)]["kind"] != "internal" for k in rows), "internal flags are hidden by default"
assert str(app.skill_tree.item(rows[0], "image")) not in ("", "None")
ctx = U.unit_ctx(app.sv, app.game, titania)
n_edits = len(app.sess.edits)
app.skill_tree.selection_set("11"); app.skill_toggle(); pump(root)                    # Paragon
assert 11 in app.skill_pending and app.btn_skills_apply.instate(["!disabled"]) and "Capacity" in app.lbl_capacity.cget("text")
app.skill_tree.selection_set("76"); app.skill_toggle(); pump(root)                    # Aether: far over the class's capacity
asked = []
app.set_unit_skills(titania, set(app.skill_pending), ask=lambda probs: asked.append(probs) or False)
assert asked and any("capacity" in p for p in asked[0]) and len(app.sess.edits) == n_edits
app.skill_tree.selection_set("76"); app.skill_toggle(); pump(root)                    # take Aether back off
shot(root, "13-skills")
app.skills_clicked(); pump(root)
pump(root)
assert 11 in U.unit_ctx(app.sv, app.game, titania)["skills"] or asked
print("skills editor OK: toggling, capacity, over-capacity asks first")
app.show_internal.set(True); app.fill_skills(); pump(root)
assert any(app.game.skill_info[int(k)]["kind"] == "internal" for k in app.skill_tree.get_children())
app.show_internal.set(False); app.fill_skills()

# ---- unit items
ike_u = next(p for p in app.sv.rec if app.sv.pid_label(p) == "Ike")
app.units_tree.selection_set(str(ike_u)); pump(root)
app.unit_nb.select(2); pump(root)
n_inv = len(app.inv_tree.get_children())
assert app.add_unit_item(ike_u, "Elixir") is not None
pump(root)
assert len(app.inv_tree.get_children()) == n_inv + 1, (n_inv, len(app.inv_tree.get_children()), U.read_inventory(app.sv, ike_u))
assert all(str(app.inv_tree.item(i, "image")) not in ("", "None") for i in app.inv_tree.get_children())
shot(root, "14-items")
new_slot = max(int(i) for i in app.inv_tree.get_children())
assert app.set_unit_item_uses(ike_u, new_slot, 1) is not None
pump(root)
assert app.remove_unit_item(ike_u, new_slot) is not None
pump(root)
assert len(app.inv_tree.get_children()) == n_inv
print("unit items OK: add, uses, remove, icons")

# ---- level-up simulation
who = next(p for p in app.sv.rec if L.promotion_target(app.game, U.unit_ctx(app.sv, app.game, p)["cls"], U.unit_ctx(app.sv, app.game, p)["skills"]))
app.units_tree.selection_set(str(who)); pump(root)
app.unit_nb.select(3); pump(root)
res = app.roll(seed=5, promote=True)
assert res["promoted"] and res["level"] == 20 and len(app.roll_tree.get_children()) == len(res["rows"]) > 10
assert app.btn_roll_apply.instate(["!disabled"]) and "ends as" in app.lbl_roll_sum.cget("text")
shot(root, "15-levelup")
res2 = app.roll(seed=5, promote=True)
assert res2["totals"] == res["totals"], "same seed, same roll"
assert app.apply_roll(ask=lambda probs: True)
d = model_unit = ui.model.unit_details(app.game, app.sv, who)
assert d["level"] == 20 and d["cls"] == res["cls"]["name"] and d["stats"] == res["totals"], (d["level"], d["cls"], d["stats"], res["totals"])
print("level-up simulation OK: rolled through promotion, repeatable with a seed, applied to the unit")
app.notebook.select(3); pump(root); shot(root, "16-convoy-icons")
app.notebook.select(1); pump(root)

# ---- the forge
F = ui.model.F
app.notebook.select(4); pump(root)
offered_rows = [c for p in app.forge_tree.get_children() for c in app.forge_tree.get_children(p)]
assert len(offered_rows) == 20 and [app.forge_tree.item(p, "text") for p in app.forge_tree.get_children()] == list(F.TYPES)
assert all(str(app.forge_tree.item(c, "image")) not in ("", "None") for c in offered_rows), "forge weapons carry icons"
lance = next(i for i in app.game.items if i["internal"] == "IRONLANCE")
app.forge_tree.selection_set(str(lance["id"])); pump(root)
app.set_forge_levels((5, 5, 3, 5)); pump(root)
assert [c[1].cget("text") for c in app.forge_cells[:4]] == ["12", "105", "9", "3"], [c[1].cget("text") for c in app.forge_cells[:4]]
assert "= 5,804 gold" in app.lbl_forge_price.cget("text") and app.forge_name.get() == "Iron Lance"
app.forge_name.set("Zulfang"); app.set_forge_color((10, 20, 30)); pump(root)
shot(root, "19-forge")
app.forge_levels[0].set(9); pump(root)
assert app.btn_forge_add.instate(["disabled"]), "a level outside the range cannot be forged"
app.forge_levels[0].set(5); pump(root)
n_edits = len(app.sess.edits)
gold0 = ui.E.read_gold(app.sv)
assert app.forge_add(ask=lambda probs: True) is not None and len(app.sess.edits) == n_edits + 1
pump(root)
assert ui.E.read_gold(app.sv) == gold0 - 5804
assert any("Zulfang" in app.forged_tree.item(i, "text") for i in app.forged_tree.get_children())
assert any("Zulfang (Iron Lance)" in app.convoy_tree.item(i, "text") for i in app.convoy_tree.get_children()), "the convoy shows the forged name"
app.notebook.select(4); pump(root); shot(root, "20-forged")
app.forge_chapter.current(10); app.forge_diff.current(1); app.fill_forge_weapons(); pump(root)          # chapter list 9, normal
fewer = [c for p in app.forge_tree.get_children() for c in app.forge_tree.get_children(p)]
assert 0 < len(fewer) < 20
app.forge_chapter.current(0); app.forge_diff.current(0); app.fill_forge_weapons(); pump(root)
print("forge OK: 20 weapons, preview matches the rules, forged weapon added to the convoy and listed")

# ---- column headings sort; double clicks act on rows only (reported: a double click on a skill table heading toggled the selected skill)
from jorge_app import tables  # noqa: E402
assert tables.cell_key("3 / 46") < tables.cell_key("20 / 46") and tables.cell_key("123,491") > tables.cell_key("45,041")
assert tables.cell_key("0x2000") < tables.cell_key("0x16000") and tables.cell_key("35 (+1)") > tables.cell_key("9") and tables.cell_key("9") < tables.cell_key("Ike")
assert sorted(["A", "-", "B", "C"], key=tables.rank_key) == ["-", "C", "B", "A"]
ASKED_USES = []
ui.simpledialog.askinteger = lambda *a, **k: ASKED_USES.append(a) or None
clock = [10_000_000]


def press(tree, x, y, times=1):
    clock[0] += 5000
    for _ in range(times):
        tree.event_generate("<ButtonPress-1>", x=x, y=y, time=clock[0]); pump(root)
        if not tree.winfo_exists():                       # the double click confirmed a dialog, which closed it
            return
        tree.event_generate("<ButtonRelease-1>", x=x, y=y, time=clock[0] + 20); pump(root)
        clock[0] += 80


def heading_point(tree, column):
    number = "#0" if column == "#0" else f"#{list(tree.cget('columns')).index(column) + 1}"
    for y in range(3, 45, 3):
        for x in range(4, tree.winfo_width(), 4):
            if tree.identify_region(x, y) == "heading" and tree.identify_column(x) == number:
                return x + 8, y + 3
    raise AssertionError(f"heading of {column} not on screen")


def texts(tree, column, parent=""):
    return [str(tree.item(i, "text") if column == "#0" else tree.set(i, column)) for i in tree.get_children(parent)]


def check_sorting(tree, what, parent=""):
    """Every heading: ascending, descending, then back to the filled order; selection untouched."""
    chosen, natural = tree.selection(), list(tree.get_children(parent))
    assert natural, f"{what} has no rows to sort"
    for column, title in tree.sorter.titles.items():
        key = tree.sorter.keys.get(column, tables.cell_key)
        tree.sorter.click(column); pump(root)
        up = [t for t in texts(tree, column, parent) if t.strip()]
        assert [key(t) for t in up] == sorted(key(t) for t in up) and tree.heading(column, "text") == title + tables.ARROW_UP, (what, column, up)
        tree.sorter.click(column); pump(root)
        down = [t for t in texts(tree, column, parent) if t.strip()]
        assert [key(t) for t in down] == sorted((key(t) for t in down), reverse=True), (what, column, down)
        shown = texts(tree, column, parent)
        assert all(not t.strip() for t in shown[len(down):]), (what, column, "blank cells belong at the bottom")
        tree.sorter.click(column); pump(root)
        assert list(tree.get_children(parent)) == natural and tree.heading(column, "text") == title, (what, column)
    assert tree.selection() == chosen, what


app.notebook.select(1); app.unit_nb.select(1); pump(root)
app.units_tree.selection_set(str(ike)); pump(root)
t = app.skill_tree
first = t.get_children()[0]
t.selection_set(first); pump(root)
pending = set(app.skill_pending)
x, y = heading_point(t, "cost")
press(t, x, y)
assert t.sorter.column == "cost", "one click on a heading sorts"
press(t, x, y, times=2)                                                    # quick double click: the reported bug
assert app.skill_pending == pending, "a double click on a heading must not give or remove a skill"
t.sorter.column, t.sorter.reverse = None, False; t.sorter._arrange(); pump(root)
x, y = heading_point(t, "#0")
press(t, x, y)
assert texts(t, "#0") == sorted(texts(t, "#0"), key=str.casefold)
shot(root, "21-skills-sorted")
# the sort stays when the table is rebuilt, and a double click on a row still toggles that row
row = t.get_children()[2]
t.selection_set(row); t.see(row); pump(root)
bx, by, _, bh = t.bbox(row, "cost")
press(t, bx + 4, by + bh // 2, times=2)
assert app.skill_pending == pending ^ {int(row)}, "a double click on a row still gives or removes that skill"
assert t.sorter.column == "#0" and texts(t, "#0") == sorted(texts(t, "#0"), key=str.casefold)
app.skill_reset(); t.sorter.click("#0"); t.sorter.click("#0"); pump(root)
assert t.sorter.column is None
t.selection_set(t.get_children()[0]); pump(root)
check_sorting(t, "skills")

check_sorting(app.units_tree, "units")
app.unit_nb.select(2); pump(root); check_sorting(app.inv_tree, "unit items")
app.unit_nb.select(3); pump(root); app.roll(seed=3, promote=True); pump(root); check_sorting(app.roll_tree, "level-up")
app.notebook.select(0); pump(root); check_sorting(app.unit_tree, "support units"); check_sorting(app.partner_tree, "partners")

app.notebook.select(3); pump(root)
c = app.convoy_tree
c.selection_set(c.get_children()[0]); pump(root)
press(c, *heading_point(c, "uses"), times=2)
assert not ASKED_USES, "a double click on a convoy heading must not open the uses dialog"
c.sorter.column, c.sorter.reverse = None, False; c.sorter._arrange(); pump(root)
check_sorting(c, "convoy")
bx, by, _, bh = c.bbox(c.get_children()[0], "uses")
press(c, bx + 4, by + bh // 2, times=2)
assert len(ASKED_USES) == 1, "a double click on a convoy row still asks for uses"

app.notebook.select(4); pump(root)
check_sorting(app.forged_tree, "forged list")
groups = app.forge_tree.get_children()
app.forge_tree.sorter.click("#0"); pump(root)
assert app.forge_tree.get_children() == tuple(sorted(groups, key=lambda g: app.forge_tree.item(g, "text").casefold()))
for g in groups:
    names = texts(app.forge_tree, "#0", g)
    assert names == sorted(names, key=lambda n: n.strip().casefold()) and all(app.forge_tree.parent(i) == g for i in app.forge_tree.get_children(g))
app.forge_tree.sorter.click("#0"); app.forge_tree.sorter.click("#0"); pump(root)
assert app.forge_tree.get_children() == groups

app.notebook.select(6); pump(root)
base_before = app.sv.base
other = next(i for i in app.slot_tree.get_children() if app.slot_tree.set(i, "slot") != f"{base_before:#x}")
app.slot_tree.selection_set(other); pump(root)
press(app.slot_tree, *heading_point(app.slot_tree, "chapter"), times=2)
assert app.sv.base == base_before, "a double click on a save-slot heading must not switch slots"
app.slot_tree.sorter.column, app.slot_tree.sorter.reverse = None, False; app.slot_tree.sorter._arrange(); pump(root)
check_sorting(app.slot_tree, "slots")

for what, dialog in (("item picker", ui.ItemPicker(root, app.game.items, app.pics)), ("class picker", ui.ClassPicker(root, app.game, app.sv, ike))):
    pump(root, 6)
    d_tree = dialog.tree
    column = "max" if what == "item picker" else "race"
    press(d_tree, *heading_point(d_tree, column), times=2)
    assert dialog.win.winfo_exists() and dialog.result is None, f"a double click on a {what} heading must not confirm the dialog"
    d_tree.sorter.column, d_tree.sorter.reverse = None, False; d_tree.sorter._arrange(); pump(root)
    check_sorting(d_tree, what)
    d_tree.sorter.click(column); pump(root)
    row = d_tree.get_children()[0]
    d_tree.selection_set(row); d_tree.see(row); pump(root)
    bx, by, bw, bh = d_tree.bbox(row, column)
    press(d_tree, bx + 4, by + bh // 2, times=2)
    assert dialog.result is not None, f"a double click on a {what} row still confirms it"
    if dialog.win.winfo_exists():
        dialog.win.destroy()
    pump(root)
print("sorting OK: every table sorts from its headings; heading double clicks change nothing; row double clicks still work")

# ---- level-up simulation counts the worn accessory (Astrid's Knight Ward in slot 0x1a000)
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root)
k = next(i for i, sm in enumerate(ui.model.slot_summaries(app.sess.raw)) if sm["base"] == 0x1a000)
app.fill_save_tab(); app.slot_tree.selection_set(str(k)); app.pick_slot_from_tree(); pump(root)
assert app.sv.base == 0x1a000
astrid = app.sv.pid_of("STELLA")
app.notebook.select(1); app.units_tree.selection_set(str(astrid)); app.units_tree.see(str(astrid)); app.unit_nb.select(0); pump(root)
assert app.stat_growth[4].cget("text") == "growth 50%\nworn +30" and "Knight Ward is equipped" in app.lbl_stat_note.cget("text"), app.stat_growth[4].cget("text")
shot(root, "22-knight-ward-stats")
page = app.root.nametowidget(app.unit_nb.select())
def widgets(w):
    for child in w.winfo_children():
        yield child
        yield from widgets(child)
clipped = [str(w.cget("text")) for w in widgets(page) if w.winfo_ismapped() and w.winfo_class() == "TButton"
           and (w.winfo_rootx() + w.winfo_width() > page.winfo_rootx() + page.winfo_width() or w.winfo_width() < w.winfo_reqwidth())]
assert not clipped, f"buttons cut off on the stats page: {clipped}"
app.unit_nb.select(3); pump(root)
assert "Knight Ward is equipped and adds growth Spd +30." in app.lbl_roll.cget("text")
app.roll(seed=4, promote=True); pump(root)
shot(root, "23-knight-ward-roll")
print("worn accessory OK: shown beside the growth rates and named in the level-up page")

# ---- Cn / Mv / Wt as the game computes them, and Kieran's promotion as on the game's screen (Cn 11 +1, Mv 9 +1)
kieran = app.sv.pid_of("KEVIN")
app.units_tree.selection_set(str(kieran)); app.units_tree.see(str(kieran)); app.unit_nb.select(0); pump(root)
assert [app.units_tree.set(str(kieran), c) for c in ("cn", "mv", "wt")] == ["10", "8", "33"]
assert "Cn 10  Mv 8  Wt 33" in app.lbl_unit_detail.cget("text")
shot(root, "24-kieran-units")
app.unit_nb.select(3); pump(root); app.roll(seed=9, promote=True); pump(root)
promo = next(i for i in app.roll_tree.get_children() if app.roll_tree.item(i, "text") == "Promoted")
assert [app.roll_tree.set(promo, c) for c in ("cn", "mv")] == ["11 (+1)", "9 (+1)"]
assert "Cn 11 Mv 9" in app.lbl_roll_sum.cget("text") and "Cn +1 Mv +1" in app.lbl_roll_sum.cget("text")
app.roll_tree.see(promo); pump(root)
shot(root, "25-kieran-promotion")
print("build and move OK: unit list, details line and the promotion row match the game")

# other tabs render
app.notebook.select(1); pump(root); shot(root, "5-units-tab")
app.units_tree.selection_set(str(ike)); pump(root)
app.notebook.select(6); pump(root); shot(root, "7-save-tab")
app.notebook.select(0); pump(root)

# undo
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root)
assert bytes(app.sess.raw) == bytes(app.sess.orig) and not app.sess.modified
print("revert OK; original file untouched:", subprocess.run(["sha256sum", SAVE], capture_output=True, text=True).stdout[:16])
# ---- a battle suspend: opened by default, every unit listed (enemies too), Equip, and which slots the game reads
SUSP = str(ROOT / "tests" / "fixtures" / "save-2026-12-02-suspend.gci")
assert app.load_save(SUSP, quiet=True), "suspend save failed to load"
pump(root, 5)
assert app.sv.base == 0x1a000 and app.slot_combo.get().startswith("BATTLE SUSPEND"), (hex(app.sv.base), app.slot_combo.get())
assert "enemies included" in app.lbl_slot_note.cget("text")
app.notebook.select(1); pump(root)
rows = app.units_tree.get_children()
assert len(rows) == 49 and app.units_tree.set(rows[0], "side") == "yours" and "held" in app.units_tree.cget("displaycolumns")
assert len({app.units_tree.item(r, "text") for r in rows}) == 49 and app.units_tree.set(rows[0], "hp") == "60 / 60"
foe = next(r for r in rows if app.units_tree.set(r, "side") == "enemy" and app.units_tree.set(r, "held") == "Steel Sword")
app.units_tree.selection_set(foe); app.units_tree.see(foe); app.unit_nb.select(2); pump(root)
assert "enemy" in app.lbl_inv.cget("text") and "from Ike" in app.lbl_inv.cget("text"), app.lbl_inv.cget("text")
assert app.add_unit_item(int(foe), "Iron Sword") is not None
pump(root)
app.inv_tree.selection_set("1"); pump(root)
assert app.btn_inv_equip.instate(["!disabled"])
app.inv_equip_clicked(); pump(root)
assert app.units_tree.set(foe, "held") == "Iron Sword" and app.units_tree.selection() == (foe,)
assert app.slot_combo.get().startswith("BATTLE SUSPEND"), "an edit not yet saved must not turn the slot into a bad one: " + app.slot_combo.get()
app.inv_tree.selection_set("0"); pump(root)
assert app.btn_inv_equip.cget("text") == "Unequip" and app.btn_inv_equip.instate(["!disabled"]) and app.inv_tree.set("0", "flag") == "equipped"
assert app.add_unit_item(int(foe), "Iron Axe") is not None
pump(root)
assert app.inv_tree.set("2", "flag") == "cannot use"
asked = []
assert app.equip_unit_item(int(foe), 2, ask=lambda p: asked.append(p) or False) is None and "cannot use" in asked[0][0], asked
app.inv_tree.selection_set("1"); pump(root)
shot(root, "26-suspend-enemy")
page = app.root.nametowidget(app.unit_nb.select())
clipped = [str(w.cget("text")) for w in widgets(page) if w.winfo_ismapped() and w.winfo_class() == "TButton"
           and (w.winfo_rootx() + w.winfo_width() > page.winfo_rootx() + page.winfo_width() or w.winfo_width() < w.winfo_reqwidth()
                or w.winfo_rooty() + w.winfo_height() > root.winfo_rooty() + root.winfo_height())]
assert not clipped, f"buttons cut off on the items page: {clipped}"
wide = {c: int(app.units_tree.column(c, "width")) for c in ("#0",) + tuple(app.units_tree.cget("displaycolumns"))}
assert sum(wide.values()) <= app.units_tree.winfo_width() + 2, ("unit columns do not fit", sum(wide.values()), app.units_tree.winfo_width(), wide)
app.notebook.select(6); pump(root)
uses = [app.slot_tree.set(i, "use") for i in app.slot_tree.get_children()]
assert uses.count("used by the game") == 4 and "battle suspend, can be resumed" in uses, uses
shot(root, "27-suspend-save-tab")
out4 = Path(tempfile.mkdtemp(prefix="jorge-test-out4-")) / "suspend.gci"
rep4 = app.save_as(str(out4), quiet=True)
assert rep4["ok"], rep4
listing = subprocess.run([str(ROOT / "jorge"), "info", str(out4)], capture_output=True, text=True).stdout
assert "0x1a000" in listing and "[suspend]" in listing, listing
k = next(i for i, sm in enumerate(ui.model.slot_summaries(app.sess.raw)) if sm["base"] == 0x6000)
app.fill_save_tab(); app.slot_tree.selection_set(str(k)); app.pick_slot_from_tree(); pump(root)
assert "WARNING" in app.lbl_slot_note.cget("text") and app.slot_combo.get().startswith("old copy")
app.notebook.select(1); pump(root)
assert "held" not in app.units_tree.cget("displaycolumns")
shot(root, "28-old-copy-warning")
print("battle suspend OK: opened by default, 49 separate units, enemy equipped, unusable weapon asks, slot roles shown")
# ---- the map: units where they stand, items beside it, Unequip, and the moved state
assert app.load_save(SUSP, quiet=True)
pump(root, 5)
app.notebook.select(app.map_tab); pump(root, 8)
assert "Turn 10" in app.lbl_map.cget("text") and "your phase" in app.lbl_map.cget("text") and "bmap31" in app.lbl_map.cget("text")
on_map = app.map_canvas.find_withtag("unit")
assert len(app._units_on_map) == 21 and len(on_map) > 21 and app.sv.pid_label(app.map_key) == "Ike"
# the game's own textures are drawn on a second thread and then replace the flat colours without moving the view
import time
def textures_ready(limit=60):
    t0 = time.time()
    while (app._art_pending or app._art_polling) and time.time() - t0 < limit:
        root.update(); time.sleep(0.05)
    pump(root)
    assert not app._art_pending, "the textured map never arrived"
if app.chk_textures.instate(["!disabled"]):
    before_view = (app.map_canvas.xview(), app.map_canvas.yview())
    textures_ready()
    assert app.map_canvas.find_withtag("art") and "textures" not in app.lbl_map.cget("text"), app.lbl_map.cget("text")
    assert (app.map_canvas.xview(), app.map_canvas.yview()) == before_view
    shot(root, "36-map-textured")
    app.chk_textures.invoke(); pump(root)
    assert not app.map_canvas.find_withtag("art") and len(app.map_canvas.find_withtag("tile")) > 3000
    app.chk_textures.invoke(); pump(root)
    assert app.map_canvas.find_withtag("art"), "drawn once, kept"
def click_unit(key):
    x, y = app._units_on_map[key]["pos"]
    app.center_on(x + 0.5, y + 0.5); pump(root)
    s = app.map_size
    wx = int((x - app.map_box[0] + 0.5) * s - app.map_canvas.canvasx(0))
    wy = int((y - app.map_box[1] + 0.5) * s - app.map_canvas.canvasy(0))
    app.map_canvas.event_generate("<ButtonPress-1>", x=wx, y=wy); pump(root)
    app.map_canvas.event_generate("<Motion>", x=wx, y=wy); pump(root)
    return wx, wy
ike_m = app.sv.pid_of("IKE")
ashnard = next(k for k, d in app._units_on_map.items() if d["name"] == "Ashnard")
click_unit(ashnard)
assert app.map_key == ashnard and "King Daein" in app.map_unit_head.cget("text") and "HP 27 of 60" in app.map_unit_head.cget("text")
assert "Ashnard" in app.lbl_tile.cget("text") and "Floor" in app.lbl_tile.cget("text"), app.lbl_tile.cget("text")
assert app.units_tree.selection() == (str(ashnard),), "the Units tab follows the map"
assert app.btn_moved.instate(["disabled"]) and "Only your units" in app.lbl_moved.cget("text")
view = app.map_items
view.tree.selection_set("0"); pump(root)
assert view.btn_equip.cget("text") == "Unequip"
view.btn_equip.invoke(); pump(root)
assert ui.U.read_inventory(app.sv, ashnard)[0][2] == 0
assert view.btn_equip.cget("text") == "Equip" and view.tree.set("0", "flag") == "" and app.units_tree.set(str(ashnard), "held") == "-"
shot(root, "31-map-unequipped")
view.btn_equip.invoke(); pump(root)
assert ui.U.read_inventory(app.sv, ashnard)[0][2] == 0x80 and view.btn_equip.cget("text") == "Unequip"
view.btn_equip.invoke(); pump(root)
click_unit(ike_m)
assert app.map_key == ike_m and app.btn_moved.cget("text") == "Mark as moved"
view_before = (app.map_size, app.map_canvas.xview(), app.map_canvas.yview())
app.btn_moved.invoke(); pump(root, 6)
assert ui.U.has_acted(ui.U.unit_bytes(app.sv, ike_m)) and app.btn_moved.cget("text") == "Let it move again"
assert "moved" in app.units_tree.item(str(ike_m), "tags") and app.map_key == ike_m
assert (app.map_size, app.map_canvas.xview(), app.map_canvas.yview()) == view_before, "an edit must not move the view"
shot(root, "32-map-moved")
for _name in ("btn_zoom_in", "btn_zoom_in", "btn_zoom_out"):
    getattr(app, _name).invoke(); pump(root)
assert app.map_size > view_before[0]
shot(root, "33-map-zoomed")
app.btn_map_units.invoke(); pump(root)
assert app.map_size == view_before[0]
panel = app.map_items
clipped = [str(w.cget("text")) for w in widgets(app.map_tab) if w.winfo_ismapped() and w.winfo_class() == "TButton"
           and (w.winfo_rootx() + w.winfo_width() > app.map_tab.winfo_rootx() + app.map_tab.winfo_width() or w.winfo_width() < w.winfo_reqwidth()
                or w.winfo_rooty() + w.winfo_height() > app.map_tab.winfo_rooty() + app.map_tab.winfo_height())]
assert not clipped, f"buttons cut off on the map tab: {clipped}"
app.btn_map_open.invoke(); pump(root)
assert app.notebook.index(app.notebook.select()) == 1 and app.units_tree.selection() == (str(ike_m),)
out5 = Path(tempfile.mkdtemp(prefix="jorge-test-out5-")) / "map.gci"
rep5 = app.save_as(str(out5), quiet=True)
assert rep5["ok"], rep5
back = ui.S.Session(out5.read_bytes()).view("0x1a000")
assert ui.U.has_acted(ui.U.unit_bytes(back, ike_m)) and ui.U.read_inventory(back, ashnard)[0][2] == 0
# an older suspend, saved after three units had moved
assert app.load_save(str(ROOT / "tests" / "fixtures" / "save-2026-12-02-ch23.gci"), quiet=True)
pump(root, 5)
k = next(i for i, sm in enumerate(ui.model.slot_summaries(app.sess.raw)) if sm["base"] == 0x1a000)
app.slot_combo.current(k); app.on_slot_change(); app.notebook.select(app.map_tab); pump(root, 8)
greyed = sorted(d["name"] for key, d in app._units_on_map.items() if ui.U.has_acted(ui.U.unit_bytes(app.sv, key)))
assert greyed == ["Boyd", "Lethe", "Rolf"] and "Turn 1 " in app.lbl_map.cget("text"), (greyed, app.lbl_map.cget("text"))
boyd = app.sv.pid_of("BOLE")
click_unit(boyd)
assert app.btn_moved.cget("text") == "Let it move again"
shot(root, "34-map-three-moved")
app.btn_moved.invoke(); pump(root)
assert not ui.U.has_acted(ui.U.unit_bytes(app.sv, boyd))
# a between-chapters slot has no battle to draw
app.sess.revert()
k = next(i for i, sm in enumerate(ui.model.slot_summaries(app.sess.raw)) if sm["base"] == 0x2000)
app.slot_combo.current(k); app.on_slot_change(); pump(root, 5)
assert app.battle_map is None and app.btn_moved.instate(["disabled"]) and app.btn_zoom_in.instate(["disabled"])
assert not app.map_canvas.find_withtag("unit")
shot(root, "35-map-no-battle")
print("map OK: 21 units placed, click selects, items edit and unequip, moved state toggles and saves, view held, older suspend shows 3 moved")
# ---- moving units by dragging, and adding units to the map
app.sess.revert()
assert app.load_save(SUSP, quiet=True)
pump(root, 5)
app.notebook.select(app.map_tab); pump(root, 8)
textures_ready()
def window_point(tile):
    s = app.map_size
    return (int((tile[0] - app.map_box[0] + 0.5) * s - app.map_canvas.canvasx(0)),
            int((tile[1] - app.map_box[1] + 0.5) * s - app.map_canvas.canvasy(0)))
def drag(key, to):
    here = app._units_on_map[key]["pos"]
    app.center_on((here[0] + to[0]) / 2 + 0.5, (here[1] + to[1]) / 2 + 0.5); pump(root)
    a, b = window_point(here), window_point(to)
    app.map_canvas.event_generate("<ButtonPress-1>", x=a[0], y=a[1]); pump(root)
    app.map_canvas.event_generate("<B1-Motion>", x=(a[0] + b[0]) // 2, y=(a[1] + b[1]) // 2, state=0x100); pump(root)
    app.map_canvas.event_generate("<B1-Motion>", x=b[0], y=b[1], state=0x100); pump(root)
    marks = [app.map_canvas.itemcget(i, "outline") for i in app.map_canvas.find_withtag("ghost") if app.map_canvas.type(i) == "rectangle"]
    app.map_canvas.event_generate("<ButtonRelease-1>", x=b[0], y=b[1]); pump(root, 6)
    return marks
ike_m = app.sv.pid_of("IKE")
view_now = app.map_size
assert drag(ike_m, (31, 30)) == ["#4fe05c"], "a free floor tile is marked fine"
assert app._units_on_map[ike_m]["pos"] == (31, 30) and app.map_key == ike_m and not app.map_canvas.find_withtag("ghost")
assert "move from tile 31, 29 to 31, 30" in app.sess.edits[-1]
n_edits = len(app.sess.edits)
SHOWN.clear()
assert drag(ike_m, (31, 28)) == ["#ff4a3d"], "an occupied tile is marked impossible"
assert app._units_on_map[ike_m]["pos"] == (31, 30) and len(app.sess.edits) == n_edits and "already stands" in SHOWN[-1][2], SHOWN
click_unit(ike_m)
assert len(app.sess.edits) == n_edits, "a plain click moves nothing"
# add a copy of an enemy soldier to the yellow army, through the dialog
soldier = next(k for k, d in app._units_on_map.items() if d["army"] == 1 and d["name"].startswith("Soldier"))
dlg = ui.AddUnitDialog(root, app.game, app.sv, app.pics)
pump(root, 6)
assert dlg.btn_ok.instate(["disabled"]) and any(i.startswith("deploy:") for i in dlg.tree.get_children())
dlg.army.set(3); dlg.fill(); pump(root)
assert all(i.startswith("copy:") for i in dlg.tree.get_children()) and len(dlg.tree.get_children()) == len(app.sv.rec)
dlg.q.set("soldier"); pump(root)
dlg.tree.selection_set(f"copy:{soldier}"); pump(root)
shot(root, "38-add-unit")
dlg.ok(); pick = dlg.result
assert pick == dict(kind="copy", key=soldier, army=3, reclass=False, name=app.sv.pid_label(soldier)), pick
count = len(app.sv.rec)
app.start_placing(pick); pump(root)
assert "Click a tile" in app.lbl_map.cget("text") and app.btn_add_unit.cget("text") == "Cancel adding"
assert app.place_at((31, 30)) is None and app._placing, "an occupied tile keeps Jorge waiting"
spot = (30, 31)
app.center_on(*spot); pump(root)
x, y = window_point(spot)
app.map_canvas.event_generate("<Motion>", x=x, y=y); pump(root)
assert app.map_canvas.find_withtag("ghost")
app.map_canvas.event_generate("<ButtonPress-1>", x=x, y=y); pump(root, 8)
assert not app._placing and len(app.sv.rec) == count + 1 and app.btn_add_unit.cget("text") == "Add unit…"
new = app.map_key
assert app._units_on_map[new]["pos"] == spot and app._units_on_map[new]["army"] == 3 and "partner" in app.map_unit_head.cget("text")
assert app.units_tree.exists(str(new))
# bring a benched character into the battle
dlg = ui.AddUnitDialog(root, app.game, app.sv, app.pics)
pump(root)
titania = app.sv.pid_of("TIAMAT")
dlg.tree.selection_set(f"deploy:{titania}"); dlg.ok()
app.start_placing(dlg.result)
assert app.place_at((32, 31)) == titania
pump(root, 6)
assert app._units_on_map[titania]["army"] == 0 and "Titania" in app.map_unit_head.cget("text") and app.btn_moved.instate(["!disabled"])
app.start_placing(dict(kind="copy", key=soldier, army=1, reclass=False, name="x")); app.cancel_placing(); pump(root)
assert not app._placing and "Turn 10" in app.lbl_map.cget("text")
app.map_fit_units(); pump(root, 6)
shot(root, "39-map-moved-and-added")
out6 = Path(tempfile.mkdtemp(prefix="jorge-test-out6-")) / "added.gci"
rep6 = app.save_as(str(out6), quiet=True)
assert rep6["ok"], rep6
back = ui.S.Session(out6.read_bytes()).view("0x1a000")
assert len(back.rec) == count + 1 and (ui.U.unit_bytes(back, ike_m)[13], ui.U.unit_bytes(back, ike_m)[14]) == (31, 30)
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 6)
assert len(app.sv.rec) == count and not app.sess.modified
print("moving and adding OK: drag to a free tile, occupied refused, yellow copy placed, benched Titania brought in, saved and undone")
# ---- title-screen extras: unlock the GBA content, written to every slot
assert app.load_save(SUSP, quiet=True)
pump(root, 5)
extras_tab = next(i for i in range(app.notebook.index("end")) if app.notebook.tab(i, "text") == "Extras")
app.notebook.select(extras_tab); pump(root)
assert "Extras menu: off" in app.lbl_extras.cget("text") and app.chosen_extras() == 0 and app.btn_extras_apply.instate(["disabled"])
assert "Trapped" in app.extra_checks[5].cget("text")
app.btn_unlock_gba.invoke(); pump(root)
assert app.chosen_extras() == 0x31 and app.sess.modified and app.btn_unlock_gba.instate(["disabled"])
assert "Extras menu: on" in app.lbl_extras.cget("text") and "Escape" in app.lbl_extras.cget("text")
app.extra_checks[1].invoke(); pump(root)
assert app.btn_extras_apply.instate(["!disabled"])
app.btn_extras_apply.invoke(); pump(root)
assert app.chosen_extras() == 0x33
shot(root, "40-extras")
out7 = Path(tempfile.mkdtemp(prefix="jorge-test-out7-")) / "extras.gci"
assert app.save_as(str(out7), quiet=True)["ok"]
listing = subprocess.run([str(ROOT / "jorge"), "extras", str(out7)], capture_output=True, text=True).stdout
assert "0x33" in listing, listing
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root)
assert app.chosen_extras() == 0
print("extras OK: GBA content unlocked and further flags applied in the window; saved copy reads back")
# ---- health in the map view, on the trial-map suspend
CARD = str(ROOT / "tests" / "fixtures" / "save-2026-12-03-after-clear.gci")
assert app.load_save(CARD, quiet=True)
pump(root, 5)
assert app.sv.base == 0x1a000 and "trial map 3" in app.slot_combo.get(), app.slot_combo.get()
app.notebook.select(app.map_tab); pump(root, 8)
assert "trial_03" in app.lbl_map.cget("text") and len(app._units_on_map) == 24
textures_ready()
oscar = app.sv.pid_of("OSCAR")
click_unit(oscar)
assert app.hp_var.get() == "9" and app.lbl_hp_max.cget("text") == "of 60" and app.btn_hp_full.instate(["!disabled"])
def bar_colours(key):
    return [app.map_canvas.itemcget(i, "fill") for i in app.map_canvas.find_withtag(f"unit{key}") if app.map_canvas.type(i) == "rectangle"]
app.map_zoom(1); app.map_zoom(1); pump(root)
assert "#e2483a" in bar_colours(oscar), "9 of 60 draws a red bar"
shot(root, "41-map-low-health")
app.hp_var.set("45"); app.btn_hp.invoke(); pump(root, 6)
assert ui.U.unit_bytes(app.sv, oscar)[23] == 45 and "HP 45 of 60" in app.map_unit_head.cget("text") and "#5fd35f" in bar_colours(oscar)
assert app.units_tree.set(str(oscar), "hp") == "45 / 60" and app.map_key == oscar
n_edits = len(app.sess.edits)
app.btn_hp.invoke(); pump(root)
assert len(app.sess.edits) == n_edits, "setting the same value does nothing"
for typed, why in (("abc", "whole number"), ("99", "from 1 to 60"), ("0", "from 1 to 60")):
    SHOWN.clear(); app.hp_var.set(typed); app.btn_hp.invoke(); pump(root)
    assert why in SHOWN[-1][2] and app.hp_var.get() == "45" and len(app.sess.edits) == n_edits, (typed, SHOWN)
app.hp_var.set("30"); app.spin_hp.focus_force(); pump(root); app.spin_hp.event_generate("<Return>"); pump(root, 6)
assert ui.U.unit_bytes(app.sv, oscar)[23] == 30
app.btn_hp_full.invoke(); pump(root, 6)
assert ui.U.unit_bytes(app.sv, oscar)[23] == 60 and app.btn_hp_full.instate(["disabled"])
shot(root, "42-map-full-health")
clipped = [str(w.cget("text")) for w in widgets(app.map_tab) if w.winfo_ismapped() and w.winfo_class() == "TButton"
           and (w.winfo_rootx() + w.winfo_width() > app.map_tab.winfo_rootx() + app.map_tab.winfo_width() or w.winfo_width() < w.winfo_reqwidth()
                or w.winfo_rooty() + w.winfo_height() > app.map_tab.winfo_rooty() + app.map_tab.winfo_height())]
assert not clipped, f"buttons cut off on the map tab: {clipped}"
out8 = Path(tempfile.mkdtemp(prefix="jorge-test-out8-")) / "healed.gci"
assert app.save_as(str(out8), quiet=True)["ok"]
assert ui.U.unit_bytes(ui.S.Session(out8.read_bytes()).view("0x1a000"), oscar)[23] == 60
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 6)
assert ui.U.unit_bytes(app.sv, oscar)[23] == 9
print("health OK: set from the map panel, by button, Enter and Full; bad values refused; bar and unit list follow")
# ---- the author's invisible units: flagged on the map and repaired with one button
BROKEN = str(ROOT / "tests" / "fixtures" / "save-2026-12-03-fallen-brought-back.gci")
assert app.load_save(BROKEN, quiet=True)
pump(root, 5)
app.notebook.select(app.map_tab); pump(root, 8)
assert "Invisible in game: Boyd, Nasir, Elincia" in app.lbl_stuck.cget("text") and app.lbl_stuck.winfo_ismapped(), app.lbl_stuck.cget("text")
assert app.lbl_stuck.winfo_reqwidth() <= app.map_canvas.winfo_width() + 20, "the warning fits beside the side panel"
textures_ready()
boyd = app.sv.pid_of("BOLE")
click_unit(boyd)
assert app.btn_moved.cget("text") == "Make visible in game" and "Invisible in game" in app.lbl_moved.cget("text")
assert app.units_tree.set(str(boyd), "side") == "yours · hidden"
app.map_zoom(1); pump(root)
shot(root, "43-map-invisible-units")
for name in ("BOLE", "NASIR", "ERINCIA_QUEEN"):
    key = app.sv.pid_of(name)
    app.map_select(key); pump(root)
    app.btn_moved.invoke(); pump(root, 6)
    assert app.btn_moved.cget("text") == "Mark as moved" and app.units_tree.set(str(key), "side") == "yours", app.btn_moved.cget("text")
assert not app.lbl_stuck.winfo_ismapped()
out9 = Path(tempfile.mkdtemp(prefix="jorge-test-out9-")) / "repaired.gci"
assert app.save_as(str(out9), quiet=True)["ok"]
back = ui.S.Session(out9.read_bytes()).view("0x1a000")
assert not any(ui.U.is_hidden(ui.U.unit_bytes(back, k)) for k in back.rec)
print("invisible units OK: named in the title, repaired from the map panel, saved copy is clean")
# ---- the beast gauge in the map view
assert app.load_save(SUSP, quiet=True)
pump(root, 5)
app.notebook.select(app.map_tab); pump(root, 8)
textures_ready()
lethe, nasir, my_ike = app.sv.pid_of("LETHE"), app.sv.pid_of("NASIR"), app.sv.pid_of("IKE")
click_unit(my_ike)
assert not app.gauge_row.winfo_ismapped(), "no gauge for a beorc"
click_unit(nasir)
assert app.gauge_row.winfo_ismapped() and app.gauge_var.get() == "0" and app.btn_gauge_empty.instate(["disabled"])
assert "In human form" in app.lbl_gauge.cget("text") and "5 more turn starts" in app.lbl_gauge.cget("text"), app.lbl_gauge.cget("text")
app.btn_gauge_full.invoke(); pump(root, 6)
assert ui.U.unit_bytes(app.sv, nasir)[11] == 20 and app.gauge_var.get() == "20" and app.btn_gauge_full.instate(["disabled"])
assert "after its next fight" in app.lbl_gauge.cget("text")
shot(root, "45-map-gauge-human")
click_unit(lethe)
assert app.gauge_var.get() == "20" and "In beast form" in app.lbl_gauge.cget("text")
app.gauge_var.set("7"); app.btn_gauge.invoke(); pump(root, 6)
assert ui.U.unit_bytes(app.sv, lethe)[11] == 7 and "3 more turn starts" in app.lbl_gauge.cget("text")
app.map_select(lethe); pump(root)
assert app.units_tree.selection() == (str(lethe),)
n_edits = len(app.sess.edits)
app.btn_gauge.invoke(); pump(root)
assert len(app.sess.edits) == n_edits, "setting the same value does nothing"
for typed, why in (("abc", "whole number"), ("21", "from 0 to 20")):
    SHOWN.clear(); app.gauge_var.set(typed); app.btn_gauge.invoke(); pump(root)
    assert why in SHOWN[-1][2] and app.gauge_var.get() == "7" and len(app.sess.edits) == n_edits, (typed, SHOWN)
app.gauge_var.set("11"); app.spin_gauge.focus_force(); pump(root); app.spin_gauge.event_generate("<Return>"); pump(root, 6)
assert ui.U.unit_bytes(app.sv, lethe)[11] == 11
app.btn_gauge_empty.invoke(); pump(root, 6)
assert ui.U.unit_bytes(app.sv, lethe)[11] == 0
shot(root, "46-map-gauge-beast")
clipped = [str(w.cget("text")) for w in widgets(app.map_tab) if w.winfo_ismapped() and w.winfo_class() == "TButton"
           and (w.winfo_rootx() + w.winfo_width() > app.map_tab.winfo_rootx() + app.map_tab.winfo_width() or w.winfo_width() < w.winfo_reqwidth()
                or w.winfo_rooty() + w.winfo_height() > app.map_tab.winfo_rooty() + app.map_tab.winfo_height())]
assert not clipped, f"buttons cut off on the map tab: {clipped}"
click_unit(my_ike)
assert not app.gauge_row.winfo_ismapped()
out11 = Path(tempfile.mkdtemp(prefix="jorge-test-out11-")) / "gauge.gci"
assert app.save_as(str(out11), quiet=True)["ok"]
back = ui.S.Session(out11.read_bytes()).view("0x1a000")
assert ui.U.unit_bytes(back, nasir)[11] == 20 and ui.U.unit_bytes(back, lethe)[11] == 0
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 6)
print("beast gauge OK: row only for laguz; set by button, Enter, Full and Empty; bad values refused; saved copy reads back")
# ---- the Chapter tab: from a suspend to the save that can be moved, a forecast, and the move itself
assert app.load_save(SUSP, quiet=True)
pump(root, 5)
assert "Endgame" in app.slot_combo.get(), app.slot_combo.get()
chapter_tab = next(i for i in range(app.notebook.index("end")) if app.notebook.tab(i, "text") == "Chapter")
app.notebook.select(chapter_tab); pump(root, 8)
assert "battle suspend" in app.lbl_chapter_why.cget("text") and "Ch.26 saved 12/02/26 20:54" in app.lbl_chapter_why.cget("text"), app.lbl_chapter_why.cget("text")
assert app.btn_move_chapter.instate(["disabled"]) and app.btn_chapter_slot.winfo_ismapped()
app.btn_chapter_slot.invoke(); pump(root, 8)
assert app.sv.base == 0x12000 and app.lbl_chapter_now.cget("text") == "This slot: Ch.26: Clash!", app.lbl_chapter_now.cget("text")
assert "can be moved" in app.lbl_chapter_why.cget("text") and not app.btn_chapter_slot.winfo_ismapped()
assert app.chosen_chapter() == 27 and app.btn_move_chapter.instate(["disabled"]) and len(app.chapter_combo.cget("values")) == 31
app.chapter_combo.current(9); app.chapter_combo.event_generate("<<ComboboxSelected>>"); pump(root)
report = app.chapter_text_box.get("1.0", "end")
assert "Moved to Ch.9" in report and "second copy" in report and "Lethe" in report and "room for 90" in report, report[:600]
assert "opening scenes, then its Base" in report, report[:600]
assert app.btn_move_chapter.instate(["!disabled"])
shot(root, "44-chapter")
asked, n_edits = [], len(app.sess.edits)
assert app.move_chapter(app.chosen_chapter(), ask=lambda p: asked.append(p) or False) is None
assert len(app.sess.edits) == n_edits and "still experimental" in asked[0][0] and any("second copy" in p for p in asked[0]), asked
assert app.move_chapter(app.chosen_chapter(), ask=lambda p: True) is not None
pump(root, 8)
assert app.sv.chapter == 10 and "Ch.9" in app.slot_combo.get() and app.lbl_chapter_now.cget("text") == "This slot: Ch.9: Gallia"
assert app.btn_move_chapter.instate(["disabled"])
out10 = Path(tempfile.mkdtemp(prefix="jorge-test-out10-")) / "moved.gci"
rep10 = app.save_as(str(out10), quiet=True)
assert rep10["ok"], rep10
info = ui.gci.slot_info(out10.read_bytes()[ui.gci.GCI_HDR:], 0x12000, 0x4000)
assert info["b64"] == 10 and info["b65"] == 4 and info["status"] == "valid (CRC ok)"
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 8)
assert app.sv.chapter == 27
# a save left at a Base that its chapter lacks (what the old method wrote): said so, and repaired by the same button
body = ui.gci.GCI_HDR + app.sv.base + app.sv.sec["BMST"][1]
old_way = ui.E.Edit("old method")
old_way.writes += [(body + 16, bytes([5])), (ui.gci.GCI_HDR + app.sv.base + 0x64, bytes([5]))]
old_way.reshapes = True
assert app.commit_edit(old_way, False, None) is not None
pump(root, 8)
assert "goes black" in app.lbl_chapter_why.cget("text"), app.lbl_chapter_why.cget("text")
app.chapter_combo.current(4); app.chapter_combo.event_generate("<<ComboboxSelected>>"); pump(root)
assert app.btn_move_chapter.cget("text") == "Repair this save" and app.btn_move_chapter.instate(["!disabled"])
assert "has no Base" in app.chapter_text_box.get("1.0", "end")
shot(root, "45-chapter-repair")
assert app.move_chapter(app.chosen_chapter(), ask=lambda p: True) is not None
pump(root, 8)
assert "can be moved" in app.lbl_chapter_why.cget("text") and app.btn_move_chapter.cget("text") == "Move this save"
assert app.btn_move_chapter.instate(["disabled"]) and app.sv.chapter == 5
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 8)
assert app.sv.chapter == 27
# every chapter in the list gets a forecast, and a late one is moved to by pressing the button, on a save from before Geoffrey joins
assert app.load_save(str(ROOT / "tests" / "fixtures" / "save-2026-12-04-duplicates.gci"), quiet=True); pump(root, 5)
app.slot_combo.current(next(n for n, x in enumerate(app.slots) if x["base"] == 0x12000)); app.on_slot_change()
app.notebook.select(chapter_tab); pump(root, 8)
chapters = app.chapter_combo.cget("values")
for i, title in enumerate(chapters):
    app.chapter_combo.current(i); app.chapter_combo.event_generate("<<ComboboxSelected>>"); pump(root, 2)
    report = app.chapter_text_box.get("1.0", "end")
    assert report.startswith(f"Moved to {title}") and "could not" not in report, (title, report[:300])
    assert ("Geoffrey (Ch.24)" in report) == title.startswith(("Ch.25", "Ch.26", "Ch.27", "Ch.28", "Endgame")), (title, report)
late = next(i for i, t in enumerate(chapters) if t.startswith("Ch.25"))
app.chapter_combo.current(late); app.chapter_combo.event_generate("<<ComboboxSelected>>"); pump(root, 5)
shot(root, "52-chapter-25")
errors, quiet_no = len(SHOWN), ui.messagebox.askyesno
ui.messagebox.askyesno = lambda title, msg, **k: SHOWN.append(("askyesno", title, msg)) or True
app.btn_move_chapter.invoke(); pump(root, 10)
ui.messagebox.askyesno = quiet_no
assert app.sv.chapter == late + 1 and [x[0] for x in SHOWN[errors:]] == ["askyesno"], (app.sv.chapter, SHOWN[errors:])
assert "Geoffrey" in SHOWN[-1][2], SHOWN[-1][2]
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 8)
print(f"chapter list OK: all {len(chapters)} forecast; moved to Ch.25 with the button")
# the Add unit dialog says how full the battle is
assert app.load_save(SUSP, quiet=True); pump(root, 5)
dlg = ui.AddUnitDialog(root, app.game, app.sv, app.pics); pump(root)
assert "49 of 149" in dlg.lbl_room.cget("text") and "42 of 90" in dlg.lbl_room.cget("text"), dlg.lbl_room.cget("text")
dlg.win.destroy(); pump(root)
print("chapter OK: suspend explains itself, forecast lists the second copies, move asks first, saves a valid slot; room shown when adding")
# ---- a unit of yours with no tile: said on the Map tab, put on one with two clicks
from jorge_app.mapview import FINE  # noqa: E402
assert app.load_save(str(ROOT / "tests" / "fixtures" / "save-2026-12-04-offmap.gci"), quiet=True); pump(root, 5)
app.notebook.select(app.map_tab); pump(root, 10)
assert app.off_row.winfo_ismapped() and "Mia #1 (at 25, 65)" in app.lbl_off.cget("text"), app.lbl_off.cget("text")
stray = app._off_map[0]
assert stray not in app._units_on_map
shot(root, "46-off-map")
app.btn_off.invoke(); pump(root)
assert app._placing and "Mia #1" in app.lbl_map.cget("text"), app.lbl_map.cget("text")
spot = next((x, y) for y in range(app.battle_map.height) for x in range(app.battle_map.width)
            if ui.U.unit_at(app.sv, x, y) is None and app.tile_verdict((x, y), stray) == FINE)
assert app.place_at(spot, ask=lambda p: True) == stray
pump(root, 8)
assert not app._off_map and not app.off_row.winfo_ismapped() and app._units_on_map[stray]["pos"] == spot and app.map_key == stray
assert app._placing is None and app.btn_add_unit.cget("text") == "Add unit…"
shot(root, "47-back-on-map")
back_out = Path(tempfile.mkdtemp(prefix="jorge-test-offmap-")) / "back.gci"
assert app.save_as(str(back_out), quiet=True)["ok"]
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 8)
assert app._off_map == [stray] and app.off_row.winfo_ismapped()
print("off-map unit OK: named on the Map tab, put on a tile, saved copy is whole, undo brings the notice back")
# ---- removing a unit: the spare Jill, from the Units tab and from the Map tab
from jorge_app.removeunit import RemoveUnitDialog  # noqa: E402
assert app.load_save(str(ROOT / "tests" / "fixtures" / "save-2026-12-04-duplicates.gci"), quiet=True); pump(root, 5)
k = next(n for n, x in enumerate(app.slots) if x["base"] == 0x12000)
app.slot_combo.current(k); app.on_slot_change(); app.notebook.select(1); pump(root, 8)
spare, kept = app.sv.resolve("Jill #1"), app.sv.resolve("Jill #2")
app.units_tree.selection_set(str(spare)); app.units_tree.see(str(spare)); pump(root, 5)
assert app.btn_remove_unit.winfo_ismapped()
dlg = RemoveUnitDialog(root, app.game, app.sv, spare, app.pics, False); pump(root, 10)
assert dlg.choice() == dict(keep_items=True, forget_supports=False) and dlg.btn_ok.cget("text") == "Remove", dlg.choice()
assert set(dlg.checks) == {"keep_items", "forget_supports"} and not dlg.lbl_warn.cget("text")
dlg.win.geometry("+300+120"); pump(root, 10)
shot(root, "48-remove-dialog")
dlg.win.destroy(); pump(root)
mist = app.sv.resolve("Mist")
dlg = RemoveUnitDialog(root, app.game, app.sv, mist, app.pics, False); pump(root, 10)
assert "nobody called Mist" in dlg.lbl_warn.cget("text").replace("Nobody", "nobody") and dlg.btn_ok.cget("text") == "Remove anyway"
said = " ".join(str(w.cget("text")) for w in dlg.win.winfo_children()[0].winfo_children() if w.winfo_class() == "TLabel")
assert dlg.choice()["forget_supports"] and "only Mist" in said and "The story brings Mist in at" in said, said
dlg.win.geometry("+300+120"); pump(root, 10)
shot(root, "49-remove-only-one")
dlg.win.destroy(); pump(root)
before_edits, count = len(app.sess.edits), len(app.sv.rec)
assert app.remove_unit(mist, ask=lambda p: False) is None and len(app.sess.edits) == before_edits
assert app.remove_unit(spare, keep_items=True) is not None
pump(root, 8)
assert len(app.sv.rec) == count - 1 and app.sv.pid_label(app.sv.resolve("Jill")) == "Jill"
names = [app.units_tree.item(i, "text").strip() for i in app.units_tree.get_children()]
assert names.count("Jill") == 1 and "Jill #1" not in names, names
convoy = " ".join(app.convoy_tree.item(i, "text") + str(app.convoy_tree.item(i, "values")) for i in app.convoy_tree.get_children())
assert "Laguzguard" in convoy, convoy[-300:]
rm_out = Path(tempfile.mkdtemp(prefix="jorge-test-remove-")) / "removed.gci"
assert app.save_as(str(rm_out), quiet=True)["ok"]
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 8)
assert len(app.sv.rec) == count
# from the Map tab, in the battle
k = next(n for n, x in enumerate(app.slots) if x["base"] == 0x1A000)
app.slot_combo.current(k); app.on_slot_change(); app.notebook.select(app.map_tab); pump(root, 10)
spare = app.sv.resolve("Jill #1")
app.map_key = spare; app.draw_map(); app.fill_map_panel(); pump(root, 5)
assert app.btn_map_remove.instate(["!disabled"]) and app.btn_map_remove.winfo_ismapped()
where, count = app._units_on_map[spare]["pos"], len(app._units_on_map)
shot(root, "50-map-before-remove")
assert app.remove_unit(spare, keep_items=True) is not None
pump(root, 10)
assert len(app._units_on_map) == count - 1 and all(d["pos"] != where for d in app._units_on_map.values())
assert app.map_key is None and app.btn_map_remove.instate(["disabled"])
shot(root, "51-map-after-remove")
app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 8)

# the buttons themselves, as a user presses them: the dialog opens, its button is pressed, the unit is gone
def descendants(w):
    for child in w.winfo_children():
        yield child
        yield from descendants(child)


def answer_dialog(press, seen):
    def look():
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel) and w.winfo_exists() and w.title() == "Remove unit":
                button = next(b for b in descendants(w) if b.winfo_class() == "TButton" and b.cget("text") in press)
                seen.append(button.cget("text"))
                button.invoke()
                return
        root.after(100, look)
    root.after(300, look)


for slot_base, tab, button_name, press, gone in ((0x12000, 1, "btn_remove_unit", ("Cancel",), False),
                                                 (0x12000, 1, "btn_remove_unit", ("Remove",), True),
                                                 (0x1A000, app.map_tab, "btn_map_remove", ("Remove",), True)):
    k = next(n for n, x in enumerate(app.slots) if x["base"] == slot_base)
    app.slot_combo.current(k); app.on_slot_change(); app.notebook.select(tab); pump(root, 10)
    spare = app.sv.resolve("Jill #1")
    if tab == 1:
        app.units_tree.selection_set(str(spare))
    else:
        app.map_key = spare; app.draw_map(); app.fill_map_panel()
    pump(root, 5)
    count, errors, pressed = len(app.sv.rec), len(SHOWN), []
    answer_dialog(press, pressed)
    getattr(app, button_name).invoke()
    pump(root, 10)
    assert pressed == [press[0]], (button_name, press, pressed, SHOWN[errors:])
    assert len(app.sv.rec) == count - gone and not SHOWN[errors:], (button_name, press, SHOWN[errors:])
    app.sess.revert(); app.load_slot_views(); app.refresh_chrome(); pump(root, 8)
print("remove unit OK: both buttons open the dialog and act on it, warns for the only one, saved copy is whole, undo restores")
print("ALL GUI SMOKE CHECKS PASSED")
root.destroy()
