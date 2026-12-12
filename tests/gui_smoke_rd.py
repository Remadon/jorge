"""Headless smoke test of the Radiant Dawn side of the Jorge window. Run under a virtual display:  DISPLAY=:99 python3 -I tests/gui_smoke_rd.py"""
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

RD = ROOT / "tests" / "fixtures" / "rd-save-2025-08-09.dat"
POR = ROOT / "tests" / "fixtures" / "save-2026-12-01-old.gci"
ISO = os.environ.get("JORGE_DISCS", ".") + "/Fire Emblem - Path of Radiance (USA).iso"
SHOTS = ROOT / "work" / "shots"
ERRORS = []


def pump(n=4):
    for _ in range(n):
        root.update_idletasks(); root.update()


def shot(name):
    pump()
    subprocess.run(["import", "-window", "root", str(SHOTS / f"{name}.png")], check=True)


root = tk.Tk()
root.geometry("1220x820+0+0")
app = ui.App(root)
root.report_callback_exception = lambda *a: ERRORS.append(a)
pump()
assert app.btn_open.instate(["!disabled"]) and app.mode == "fe9"
assert app.load_save(str(RD), quiet=False), SHOWN
pump(8)
rd = app.rd
assert app.mode == "rd" and rd.sess and app.sess is None and not SHOWN, SHOWN
assert root.title() == "Jorge: Radiant Dawn save editor" and "Geoffrey's Charge" in app.slot_combo.get(), app.slot_combo.get()
assert app.lbl_slot_note.cget("text") == "saved during a battle" and "RFEE01" not in app.lbl_game.cget("text") and "[ok]" in app.lbl_game.cget("text")
assert app.btn_save.instate(["disabled"])
assert len(rd.units_tree.get_children()) == 36, len(rd.units_tree.get_children())            # 6 on the map, 8 set aside, 13 + 9 waiting
assert rd.party.get() == 1
faces = [rd.units_tree.item(k, "image") for k in rd.units_tree.get_children()]
assert sum(bool(f) for f in faces) == len(faces), "every character of yours has a portrait"
assert str(rd.lbl_face.cget("image"))
shot("rd-1-units")

geoff = rd.sess.find_unit(0, "Geoffrey")
rd.units_tree.selection_set(str(geoff)); pump()
assert "Geoffrey" in rd.lbl_unit.cget("text") and rd.stat_vars[1].get() == "24" and rd.basic_vars["level"].get() == "15"
assert rd.basic_boxes["gauge"].instate(["disabled"]) and rd.rank_vars[1].get() == "A" and rd.rank_boxes[0].instate(["disabled"])
# level and experience as one edit
rd.basic_vars["level"].set("18"); rd.basic_vars["exp"].set("50")
assert rd.basic_clicked() and rd.sess.unit(0, geoff)["level"] == 18 and len(rd.sess.log) == 1
pump()
assert rd.selected_unit() == geoff and rd.basic_vars["level"].get() == "18" and app.btn_save.instate(["!disabled"]) and root.title().startswith("* ")
assert rd.basic_clicked() is None and app.status.get() == "Nothing changed."
# a rule-breaking stat: asked, refused, nothing changes
rd.stat_vars[1].set("40")
asked = []
assert rd.stats_clicked(ask=lambda p: asked.append(p) or False) is None and "cap" in asked[0][0] and len(rd.sess.log) == 1
rd.stat_vars[1].set("25")
assert rd.stats_clicked(ask=lambda p: False) and rd.units_tree.set(str(geoff), "str") == "25"
rd.rank_vars[1].set("S")
assert rd.ranks_clicked() and rd.sess.unit(0, geoff)["wexp"][1] == 251
shot("rd-2-stats")
rd.unit_nb.select(1); shot("rd-3-ranks")
rd.basic_vars["level"].set("abc")
n = len(SHOWN)
assert rd.basic_clicked() is None and len(SHOWN) == n + 1
print("units OK: list, details, level/exp as one edit, caps ask first, ranks, bad input refused")

# items
rd.search.set("micaiah"); pump()
micaiah = rd.sess.find_unit(0, "Micaiah")
assert rd.units_tree.get_children() == (str(micaiah),) and rd.selected_unit() == micaiah
rd.unit_nb.select(2); pump()
assert len(rd.inv_tree.get_children()) == 4 and rd.inv_tree.set("0", "flag") == "equipped"
assert rd.do(ui.RDView and __import__("rd_edit").plan_item_add, micaiah, "ELIXIR", 3)
pump()
assert len(rd.inv_tree.get_children()) == 5 and rd.inv_tree.set("4", "uses") == "3 / 3"
rd.inv_tree.selection_set("1"); pump()
assert rd.btn_equip.cget("text") == "Equip" and rd.equip_clicked()
pump(8)
assert rd.selected_item() == 0 and rd.btn_equip.cget("text") == "Unequip" and "Thani" in rd.inv_tree.item("0", "text")
assert rd.units_tree.set(str(micaiah), "held") == "Thani"
rd.inv_tree.selection_set("4"); pump()
assert rd.btn_equip.instate(["disabled"])
rd.remove_clicked(); pump()
assert len(rd.inv_tree.get_children()) == 4
shot("rd-4-items")
rd.search.set(""); pump()
rd.units_tree.selection_set(str(geoff)); rd.unit_nb.select(3); pump()
assert set(rd.skill_tree.get_children()) == {"PARAGON", "CANTO"} and rd.lbl_capacity.cget("text") == "Capacity 10 of 30  ·  2 of 6 skills"
rd.show_marks.set(True); rd.fill_skills(); pump()
assert {"HIGHER", "HERO"} <= set(rd.skill_tree.get_children())
rd.show_marks.set(False); rd.fill_skills(); pump()
assert rd.btn_skill_remove.instate(["disabled"]) and rd.btn_skill_add.instate(["!disabled"])


def descendants(w):
    for child in w.winfo_children():
        yield child
        yield from descendants(child)


def answer(title, act, seen):
    """Once the dialog called `title` is up, run act(window, {button text: button}, [trees])."""
    def look():
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel) and w.winfo_exists() and w.title() == title:
                inside = list(descendants(w))
                act(w, {c.cget("text"): c for c in inside if c.winfo_class() in ("TButton", "TCheckbutton")},
                    [c for c in inside if c.winfo_class() == "Treeview"])
                seen.append(title)
                return
        root.after(100, look)
    root.after(300, look)


# the real buttons: give a skill through the dialog, cancel once, take it off again
offered = {}
def give_nihil(w, buttons, trees):
    offered["can"] = set(trees[0].get_children())
    buttons["Also show skills the game would not let this character learn"].invoke(); pump()
    offered["all"] = set(trees[0].get_children())
    trees[0].selection_set("NIHIL"); pump()
    subprocess.run(["import", "-window", "root", str(SHOTS / "rd-12-give-skill.png")], check=True)
    buttons["Give"].invoke()
seen, n_log, errors = [], rd.log.size(), len(SHOWN)
answer("Give a skill", lambda w, buttons, trees: buttons["Cancel"].invoke(), seen)
rd.btn_skill_add.invoke(); pump(8)
assert seen and rd.log.size() == n_log and not SHOWN[errors:], SHOWN[errors:]
seen = []
answer("Give a skill", give_nihil, seen)
rd.btn_skill_add.invoke(); pump(8)
assert seen and "NIHIL" in rd.skill_tree.get_children() and rd.log.size() == n_log + 1, (seen, SHOWN[errors:])
assert "NIHIL" in offered["can"] and "HOWL" not in offered["can"] and "HOWL" in offered["all"] and "PARAGON" not in offered["all"]
assert rd.lbl_capacity.cget("text") == "Capacity 30 of 30  ·  3 of 6 skills" and rd.selected_skill() == "NIHIL"
shot("rd-5-skills")
rd.btn_skill_remove.invoke(); pump(8)
assert "NIHIL" not in rd.skill_tree.get_children() and rd.log.size() == n_log + 2 and not SHOWN[errors:], SHOWN[errors:]
rd.skill_tree.selection_set("CANTO"); pump()
asked = []
assert rd.skill_remove_clicked(ask=lambda p: asked.append(p) or False) is None and "fixed" in asked[0][0]
assert "CANTO" in rd.skill_tree.get_children()
doubled = sorted(n for n in dir(type(rd)) if not n.startswith("__") and sum(n in vars(k) for k in type(rd).__mro__[:-1]) > 1)
assert not doubled, f"defined twice in the Radiant Dawn window's classes: {doubled}"
print("skills in the window OK: real buttons give and take off; the dialog lists who may learn what")

# the item picker offers Radiant Dawn's items
picker = ui.ItemPicker(root, rd.picker_items, None); pump()
picker.q.set("thani"); pump()
assert [rd.picker_items[int(i) - 1]["internal"] for i in picker.tree.get_children()] == ["THANY"]
picker.ok()
assert picker.result[0]["internal"] == "THANY" and picker.result[1] == 45
print("items OK: add, equip moves to the first place, remove, picker")

# a laguz
rd.search.set(""); rd.unit_nb.select(0); pump()
volug = rd.sess.find_unit(0, "OLUGH")
rd.units_tree.selection_set(str(volug)); pump()
assert rd.basic_boxes["gauge"].instate(["!disabled"]) and rd.basic_vars["gauge"].get() == "30"
rd.basic_vars["gauge"].set("5")
assert rd.basic_clicked() and rd.units_tree.set(str(volug), "gauge") == "5"
# the filter
rd.show_var.set("Enemies"); rd.show_combo.event_generate("<<ComboboxSelected>>"); pump()
assert len(rd.units_tree.get_children()) == 50
rd.show_var.set("Everyone"); rd.show_combo.event_generate("<<ComboboxSelected>>"); pump()
assert len(rd.units_tree.get_children()) == 98
print("laguz gauge and filters OK")

# gold, bonus EXP, convoys
rd.notebook.select(1); pump()
assert rd.gold_vars[0].get() == "2013" and rd.bonus_vars[0].get() == "4105.5" and "Crimea's" in rd.lbl_money.cget("text")
assert rd.gold_clicked(0) is None
rd.gold_vars[1].set("123,456")
assert rd.gold_clicked(1) and rd.sess.slot(0)["gold"][1] == 123456 and "123,456" in app.slot_combo.get()
rd.bonus_vars[1].set("777")
assert rd.bonus_clicked(1) and rd.sess.slot(0)["bonus"][1] == 777.0
rd.gold_vars[2].set("99999999")
assert rd.gold_clicked(2, ask=lambda p: False) is None and rd.sess.slot(0)["gold"][2] == 0
assert rd.party.get() == 1 and len(rd.convoy_tree.get_children()) == 1
assert rd.do(__import__("rd_edit").plan_convoy_add, 1, "MASTERCROWN", None)
pump()
assert len(rd.convoy_tree.get_children()) == 2 and rd.party_buttons[1].cget("text") == "Crimea (2)"
rd.convoy_tree.selection_set("0"); pump()
rd.convoy_remove_clicked(); pump()
assert len(rd.convoy_tree.get_children()) == 1
rd.party.set(0); rd.fill_convoy(); pump()
assert len(rd.convoy_tree.get_children()) == 15
shot("rd-6-gold")
rd.notebook.select(2); shot("rd-7-changes")
assert rd.log.size() == len(rd.sess.log) >= 10
rd.notebook.select(3); shot("rd-8-save")
assert rd.slot_tree.item("0", "values")[3] == "edited: recalculated when you save"
print("gold, bonus EXP, convoys, change list OK")

# saving: never over the opened file; the copy reads back
before = RD.read_bytes()
n = len(SHOWN)
assert app.save_as(str(RD), quiet=True) is None and "never overwrites" in SHOWN[-1][2] and RD.read_bytes() == before
out = Path(tempfile.mkdtemp(prefix="jorge-test-rd-")) / "FE10_US.dat"
report = app.save_as(str(out), quiet=True)
assert report["ok"], report
import rd_edit  # noqa: E402
back = rd_edit.Session(out.read_bytes(), rd.tables)
assert back.info["slots"][0]["ok"] and back.unit(0, geoff)["level"] == 18 and back.slot(0)["gold"][1] == 123456
assert rd.default_save_path().parent.name == "Jorge edited saves"
assert app.confirm_discard() is False                     # unsaved against the opened file: the question is asked (stub says no)
print("saving OK")

# closing an edited Radiant Dawn save to open a Path of Radiance one, and back
assert app.load_game(ISO, quiet=True)
pump()
assert app.mode == "rd" and root.title().endswith("Radiant Dawn save editor")
assert app.load_save(str(POR), quiet=True)
pump(8)
assert app.mode == "fe9" and rd.sess is None and app.sv is not None and "Radiant" not in root.title() and app.btn_save.instate(["disabled"])
assert "Geoffrey's" not in app.slot_combo.get() and "GFEE01" in app.lbl_game.cget("text")
shot("rd-9-back-to-por")
assert app.load_save(str(RD), quiet=True)
pump(8)
assert app.mode == "rd" and app.sv is None and rd.sess and not rd.modified and rd.log.size() == 0
rd.units_tree.selection_set(str(geoff)); pump()
rd.basic_vars["exp"].set("7"); assert rd.basic_clicked()
ui.messagebox.askyesno = lambda *a, **k: True
app.revert_all(); pump()
assert not rd.modified and rd.log.size() == 0 and app.btn_revert.instate(["disabled"])
shot("rd-10-reverted")
root.minsize(1000, 640); root.geometry("1000x640+0+0"); pump(8)
rd.notebook.select(0); rd.unit_nb.select(0); shot("rd-11-small")
assert rd.units_tree.winfo_height() >= 24 + 3 * 30, ("at the smallest size the list still shows a few characters", rd.units_tree.winfo_height())
root.geometry("1220x820+0+0"); pump(8)
rd.search.set(""); rd.notebook.select(0); pump()
rd.units_tree.selection_set(str(geoff)); rd.unit_nb.select(3); pump()
# class change and promotion with the real buttons
assert rd.btn_promote.cget("text") == "Promote to Silver Knight…" and rd.btn_class.instate(["!disabled"]), rd.btn_promote.cget("text")
n_log, errors, plain = rd.log.size(), len(SHOWN), ui.messagebox.askyesno
asked = []
ui.messagebox.askyesno = lambda title, msg, **k: asked.append(msg) or False
rd.btn_promote.invoke(); pump(8)
assert asked and "Level 15 → 1" in asked[0] and rd.log.size() == n_log, asked
ui.messagebox.askyesno = lambda title, msg, **k: True
rd.btn_promote.invoke(); pump(8)
assert rd.sess.unit(0, geoff)["job"] == "SILVERKNIGHT_L" and rd.sess.unit(0, geoff)["level"] == 1 and rd.log.size() == n_log + 1
assert rd.btn_promote.cget("text") == "No promotion" and rd.btn_promote.instate(["disabled"]) and "Silver Knight" in rd.lbl_unit.cget("text")
assert rd.basic_vars["level"].get() == "1" and not SHOWN[errors:], SHOWN[errors:]
ui.messagebox.askyesno = plain
seen, looked = [], {}
def pick_class(w, buttons, trees):
    tree = trees[0]
    entry = next(c for c in descendants(w) if c.winfo_class() == "TEntry")
    entry.insert(0, "halberdier"); pump()
    looked["rows"] = tree.get_children()
    tree.selection_set("HALBERDIER"); pump()
    looked["effect"] = next(c.cget("text") for c in descendants(w) if c.winfo_class() == "TLabel" and "Stats:" in str(c.cget("text")))
    subprocess.run(["import", "-window", "root", str(SHOTS / "rd-13-class.png")], check=True)
    buttons["Change class"].invoke()
answer("Change class", pick_class, seen)
ui.messagebox.askyesno = lambda title, msg, **k: looked.setdefault("problems", msg) and False or True
rd.btn_class.invoke(); pump(10)
ui.messagebox.askyesno = plain
assert seen and set(looked["rows"]) >= {"HALBERDIER", "HALBERDIER_F", "HALBERDIER_SP"}, looked
assert rd.sess.unit(0, geoff)["job"] == "HALBERDIER" and "Halberdier" in rd.lbl_unit.cget("text"), (rd.sess.unit(0, geoff)["job"], looked)
assert "Loses skills: Canto" in looked["effect"], looked["effect"]
shot("rd-14-changed")
# level-ups with the real buttons: growth rates shown, roll, apply
app.revert_all() if rd.modified else None; pump()
micaiah = rd.sess.find_unit(0, "Micaiah")
rd.units_tree.selection_set(str(micaiah)); rd.unit_nb.select(0); pump()
assert rd.stat_rates[2].cget("text") == "Mag  80%" and rd.btn_levels.instate(["!disabled"]), rd.stat_rates[2].cget("text")
shot("rd-15-growths")
seen, rolled = [], {}
def level_up(w, buttons, trees):
    spin = next(c for c in descendants(w) if c.winfo_class() == "TSpinbox")
    assert buttons["Apply to character"].instate(["disabled"])
    spin.delete(0, "end"); spin.insert(0, "25"); pump()
    buttons["Roll"].invoke(); pump()
    rolled["rows"] = [trees[0].item(k, "text").strip() for k in trees[0].get_children()]
    subprocess.run(["import", "-window", "root", str(SHOTS / "rd-16-levels.png")], check=True)
    buttons["Apply to character"].invoke()
answer("Level-ups", level_up, seen)
n_log, errors = rd.log.size(), len(SHOWN)
rd.btn_levels.invoke(); pump(10)
assert seen and rolled["rows"][0] == "now: level 1" and any("promotion to" in r for r in rolled["rows"]), rolled
assert rolled["rows"][-1] == "afterwards: level 6" and len(rolled["rows"]) == 27, rolled
assert rd.sess.unit(0, micaiah)["job"] == "SHAMAN" and rd.sess.unit(0, micaiah)["level"] == 6 and rd.log.size() == n_log + 1, (rd.sess.unit(0, micaiah)["level"], SHOWN[errors:])
assert rd.basic_vars["level"].get() == "6" and not SHOWN[errors:], SHOWN[errors:]
print("level-ups in the window OK: growth rates, roll across a promotion, applied")
# removing a character with the real buttons
app.revert_all(); pump()
marcia = rd.sess.find_unit(0, "Marcia")
rd.units_tree.selection_set(str(marcia)); pump()
count, n_log, errors = len(rd.sess.slot(0)["units"]), rd.log.size(), len(SHOWN)
seen = []
answer("Remove character", lambda w, buttons, trees: buttons["Cancel"].invoke(), seen)
rd.btn_remove_unit.invoke(); pump(8)
assert seen and len(rd.sess.slot(0)["units"]) == count and rd.log.size() == n_log
seen, said = [], {}
def remove_marcia(w, buttons, trees):
    said["text"] = " ".join(str(c.cget("text")) for c in descendants(w) if c.winfo_class() == "TLabel")
    subprocess.run(["import", "-window", "root", str(SHOTS / "rd-17-remove.png")], check=True)
    buttons["Remove anyway"].invoke()
answer("Remove character", remove_marcia, seen)
rd.btn_remove_unit.invoke(); pump(10)
assert seen and len(rd.sess.slot(0)["units"]) == count - 1 and rd.log.size() == n_log + 1 and not SHOWN[errors:], SHOWN[errors:]
assert str(marcia) not in rd.units_tree.get_children() and "nobody called Marcia" in said["text"] and "Javelin" in said["text"], said
print("removal in the window OK: cancel keeps, the button removes after saying what it costs")
print("class change in the window OK: promotion asks and applies; the dialog shows the effect before it changes anything")
assert not ERRORS, ERRORS
print("switching between the two games OK; revert OK")
print("ALL RADIANT DAWN GUI CHECKS PASSED")
root.destroy()
