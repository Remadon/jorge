"""Headless smoke test of choosing Radiant Dawn's disc image in the Jorge window, and of the Dolphin dialogs. Nothing is downloaded
or installed: "Get Dolphin" only ever runs stand-in offers.   DISPLAY=:99 python3 -I tests/gui_smoke_dolphin.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="dolphin-gui-", dir=ROOT / "work"))
os.environ["XDG_CONFIG_HOME"] = str(TMP / "config")                      # never touch the real settings
os.environ["XDG_CACHE_HOME"] = str(TMP / "cache")
os.environ["XDG_DATA_HOME"] = str(TMP / "data")
from jorge_app import model, rdview, ui  # noqa: E402
import dolphin  # noqa: E402


def never(*a, **k):
    raise AssertionError("a real download or install was started by a test")


dolphin._stream = dolphin.download = never
SHOWN = []
for _name in ("showerror", "showwarning", "showinfo"):
    setattr(ui.messagebox, _name, lambda title, msg, _n=_name, **k: SHOWN.append((_n, title, msg)))
ui.messagebox.askyesno = lambda *a, **k: False
PICK = []                                                                  # what the next file chooser answers
ui.filedialog.askopenfilename = lambda **k: PICK.pop(0)
ui.filedialog.askdirectory = lambda **k: PICK.pop(0)

DISCS = Path(os.environ.get("JORGE_DISCS", "."))
ISO, POR = DISCS / "Fire Emblem - Radiant Dawn (USA) (Rev 1).iso", DISCS / "Fire Emblem - Path of Radiance (USA).iso"
RD = ROOT / "tests" / "fixtures" / "rd-save-2025-08-09.dat"
SHOTS = ROOT / "work" / "shots"
ERRORS = []
fake = TMP / "tool" / "dolphin-tool"
fake.parent.mkdir()
fake.write_text(f'''#!{sys.executable}
import sys, shutil
from pathlib import Path
A = sys.argv[1:]
if A[:2] == ["header", "--help"]: print("  -i FILE, --input=FILE")
elif A[0] == "extract":
    out, want = Path(A[A.index("-o") + 1]), A[A.index("-s") + 1]
    (out / "DATA" / "files" / want).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy({str(ROOT / "disc10" / "DATA" / "files")!r} + "/" + want, out / "DATA" / "files" / want)
''')
fake.chmod(0o755)
stand_in = dolphin.Tool(fake, "stand-in")


def pump(n=4):
    for _ in range(n):
        root.update_idletasks(); root.update()


def shot(name):
    pump(6)
    subprocess.run(["import", "-window", "root", str(SHOTS / f"{name}.png")], check=True)


def start():
    global root
    root = tk.Tk()
    root.geometry("1220x820+0+0")
    app = ui.App(root)
    root.report_callback_exception = lambda *a: ERRORS.append(a)
    pump()
    return app


def place(dialog):
    dialog.win.geometry("+200+160")


app = start()
rd = app.rd
assert app.w_rd.cget("text") == "Not chosen yet"
shot("dl-1-welcome")
root.minsize(1000, 640); root.geometry("1000x640+0+0"); shot("dl-2-welcome-small")
bottom = app.btn_open.winfo_rooty() + app.btn_open.winfo_height()
assert app.btn_open.winfo_ismapped() and bottom <= app.btn_save.winfo_rooty(), (bottom, app.btn_save.winfo_rooty())
root.geometry("1220x820+0+0"); pump()

# the real disc through the installed Dolphin
PICK.append(str(ISO))
assert rd.choose_disc(), SHOWN
pump()
assert rd.tables.source == str(ISO) and "[ok]" in app.w_rd.cget("text") and ISO.name in app.w_rd.cget("text") and ISO.name in app.lbl_game.cget("text")
assert app.settings["rd_game_path"] == str(ISO) and not list((TMP / "cache" / "jorge").iterdir())
assert app.load_save(str(RD)), SHOWN
pump(8)
assert app.mode == "rd" and len(rd.units_tree.get_children()) == 36 and ISO.name in app.lbl_game.cget("text")
shot("dl-3-open-from-disc")
root.destroy()
app = start(); rd = app.rd                                                 # the next start remembers the disc
assert app.load_save(str(RD)) and rd.tables.source == str(ISO) and not SHOWN, SHOWN
print("real disc OK: chosen, read through Dolphin, remembered, nothing left behind")

# the wrong disc is refused before any talk of Dolphin
rd.ask_dolphin = never
PICK.append(str(POR))
assert not rd.choose_disc() and "not Fire Emblem: Radiant Dawn" in SHOWN[-1][2] and rd.tables.source == str(ISO)
rd.find_tools = lambda: []
PICK.append(str(POR))
assert not rd.choose_disc() and "not Fire Emblem: Radiant Dawn" in SHOWN[-1][2]
SHOWN.clear()
print("wrong disc refused OK")

# what the dialogs say (Get is never pressed on the real offer)
offer, reason = dolphin.offer()
d = rdview.DolphinDialog(root, offer, reason); place(d)
assert "flatpak install --user" in d.lbl_offer.cget("text") and d.btn_get.winfo_manager()
shot("dl-4-get-dolphin"); d.cancel()
d = rdview.DolphinDialog(root, None, None, dolphin.find()); place(d)
assert not d.btn_get.winfo_manager() and "reads Wii disc images with" in d.body.winfo_children()[0].cget("text")
shot("dl-5-found"); d.cancel()
d = rdview.DolphinDialog(root, None, "This system has no Flatpak."); place(d)
assert not d.btn_get.winfo_manager() and "no Flatpak" in d.lbl_offer.cget("text")
d.cancel()
d = rdview.SourceDialog(root); place(d)
shot("dl-6-source"); d.btn_disc.invoke()
assert d.result == "disc"
print("dialog texts OK")

# no tool, then "Get Dolphin" succeeds (stand-in)
have = []
rd.find_tools = lambda: list(have)


def fetch(say, cancel):
    say("Installing the stand-in")
    threading.Event().wait(0.4)
    have.append(stand_in)
    return stand_in


def ask(offer, reason, found=(), make=None):
    dialog = rdview.DolphinDialog(root, make, None); place(dialog)
    root.after(200, dialog.get)
    return dialog.show()


copy = TMP / "RadiantDawn.iso"
head = bytearray(0x440); head[:8] = b"RFEE01\0\1"; head[0x18:0x1C] = dolphin.WII_MAGIC
copy.write_bytes(head)
asked = []
rd.ask_dolphin = lambda o, r, f=(): asked.append(o) or ask(o, r, f, dolphin.Offer("A stand-in offer.", fetch))
rd.tables = None
assert rd.load_game(str(copy)) and asked and have and rd.tables.source == str(copy) and not SHOWN, SHOWN
print("get-then-read OK")


# it fails: the window says why, nothing is loaded, and asking again is possible
def fail(say, cancel):
    say("trying")
    raise dolphin.DolphinError("the download failed: no network")


seen = {}


def ask_failing(offer, reason, found=()):
    dialog = rdview.DolphinDialog(root, dolphin.Offer("A stand-in offer.", fail), None); place(dialog)

    def look():
        if not dialog.finished:
            return root.after(100, look)
        seen.update(text=dialog.lbl_progress.cget("text"), again=dialog.btn_get.instate(["!disabled"]), close=dialog.btn_cancel.cget("text"))
        shot("dl-7-failed")
        dialog.cancel()

    root.after(150, dialog.get)
    root.after(300, look)
    return dialog.show()


have.clear()
before = rd.tables
rd.ask_dolphin = ask_failing
assert not rd.load_game(str(copy)) and rd.tables is before and not SHOWN
assert seen == dict(text="the download failed: no network", again=True, close="Close"), seen
print("failed fetch OK")


# stopping it
def forever(say, cancel):
    say("working")
    if not cancel.wait(20):
        raise AssertionError("never stopped")
    raise dolphin.Cancelled("cancelled")


def ask_stopping(offer, reason, found=()):
    dialog = rdview.DolphinDialog(root, dolphin.Offer("A stand-in offer.", forever), None); place(dialog)

    def press():
        dialog.cancel()                                  # first press: stop the work, window stays

        def look():
            if not dialog.finished:
                return root.after(100, look)
            seen["stopped"] = dialog.lbl_progress.cget("text")
            dialog.cancel()
        look()

    root.after(150, dialog.get)
    root.after(600, press)
    return dialog.show()


rd.ask_dolphin = ask_stopping
assert not rd.load_game(str(copy)) and seen["stopped"].startswith("Stopped"), seen
print("stop OK")

# "I have it": point at the tool; it is remembered and used
rd.find_tools = rdview.RDView.find_tools.__get__(rd)
real_find = dolphin.find
dolphin.find = lambda chosen=None: [dolphin.Tool(chosen, "the one you chose")] if chosen else []
rd.ask_dolphin = lambda o, r, f=(): "choose"
PICK.append(str(fake))
assert rd.load_game(str(copy)), SHOWN
assert app.settings["dolphin_tool"] == str(fake) and model.load_settings()["dolphin_tool"] == str(fake)
other = TMP / "notepad"
other.write_text("#!/bin/sh\nexit 0\n"); other.chmod(0o755)
PICK.append(str(other))
assert not rd.choose_tool() and "not Dolphin's" in SHOWN[-1][2] and app.settings["dolphin_tool"] == str(fake)
SHOWN.clear()
dolphin.find = real_find
print("choosing the tool OK")

# nothing known at all: asked where the game is, disc chosen
app.settings.pop("rd_game_path"); app.settings.pop("dolphin_tool")
rd.tables, rdview.HERE = None, TMP / "nowhere" / "jorge_app"
rd.ask_source = lambda: "disc"
PICK.append(str(ISO))
assert rd.ensure_game() and rd.tables.source == str(ISO), SHOWN
rd.tables = None
app.settings.pop("rd_game_path")
rd.ask_source = lambda: None
assert not rd.ensure_game() and rd.tables is None
rd.ask_source = never
assert not rd.ensure_game(quiet=True)
assert not ERRORS, ERRORS
print("first-time question OK")
root.destroy()
shutil.rmtree(TMP)
print("ALL DOLPHIN WINDOW CHECKS PASSED")
