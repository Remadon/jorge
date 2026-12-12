"""The two questions Jorge asks about Radiant Dawn's game files: where they are, and (for a disc image) how to get Dolphin's tool.

Nothing is downloaded or installed until "Get Dolphin" is pressed in DolphinDialog, which shows beforehand exactly what that does.
"""
import queue
import threading
import tkinter as tk
from tkinter import ttk

import dolphin  # noqa: E402  (tools/ is on sys.path via model)
from . import model  # noqa: F401

GREY, RED = "#8a8f98", "#b3261e"


class _Dialog:
    def __init__(self, parent, title):
        self.result = None
        w = self.win = tk.Toplevel(parent)
        w.title(title)
        w.transient(parent)
        w.resizable(False, False)
        self.body = ttk.Frame(w, padding=16)
        self.body.grid(sticky="nsew")
        w.protocol("WM_DELETE_WINDOW", self.cancel)
        w.bind("<Escape>", lambda e: self.cancel())

    def text(self, row, value, **kw):
        label = ttk.Label(self.body, text=value, wraplength=560, justify="left", **kw)
        label.grid(row=row, column=0, sticky="w", pady=(0, 10))
        return label

    def done(self, result):
        self.result = result
        self.win.destroy()

    def cancel(self):
        self.done(None)

    def show(self):
        self.win.wait_visibility()
        self.win.grab_set()
        self.win.wait_window()
        return self.result


class SourceDialog(_Dialog):
    """Radiant Dawn's files are needed and none are known: "disc", "folder" or None."""

    def __init__(self, parent):
        super().__init__(parent, "Radiant Dawn: your copy of the game")
        self.text(0, "Jorge reads names and rules from your own copy of Radiant Dawn. Pick your disc image, or a folder you have "
                     "already extracted from it.")
        self.text(1, "A disc image is encrypted, so Jorge uses Dolphin's tool to pull out the two small tables it needs. "
                     "Nothing from the game is kept or shared.", foreground=GREY)
        bar = ttk.Frame(self.body)
        bar.grid(row=2, column=0, sticky="e")
        self.btn_disc = ttk.Button(bar, text="Choose disc image…", style="Accent.TButton", command=lambda: self.done("disc"))
        self.btn_folder = ttk.Button(bar, text="Choose extracted folder…", command=lambda: self.done("folder"))
        self.btn_cancel = ttk.Button(bar, text="Cancel", command=self.cancel)
        for b in (self.btn_cancel, self.btn_folder, self.btn_disc):
            b.pack(side="left", padx=4)


class DolphinDialog(_Dialog):
    """Dolphin's tool: what was found, what Jorge could do about it. Result: a dolphin.Tool just fetched, "choose", or None."""

    def __init__(self, parent, offer, reason=None, found=()):
        super().__init__(parent, "Dolphin's tool")
        self.offer, self.running, self.finished = offer, False, False
        self.lines = queue.Queue()
        self.stop = threading.Event()
        if found:
            self.text(0, "Jorge reads Wii disc images with:\n" + "\n".join(t.describe() for t in found))
        else:
            self.text(0, "Reading a Wii disc image needs Dolphin's command-line tool, and none was found on this computer.")
        self.lbl_offer = self.text(1, "" if found else offer.text if offer else reason or "")
        self.bar = ttk.Progressbar(self.body, mode="indeterminate", length=560)
        self.lbl_progress = self.text(3, "", foreground=GREY)
        bar = ttk.Frame(self.body)
        bar.grid(row=4, column=0, sticky="e")
        self.btn_cancel = ttk.Button(bar, text="Close" if found else "Cancel", command=self.cancel)
        self.btn_choose = ttk.Button(bar, text="I have it: choose the tool…", command=lambda: self.done("choose"))
        self.btn_get = ttk.Button(bar, text="Get Dolphin", style="Accent.TButton", command=self.get)
        self.btn_cancel.pack(side="left", padx=4)
        self.btn_choose.pack(side="left", padx=4)
        if offer and not found:
            self.btn_get.pack(side="left", padx=4)

    def get(self):
        if self.running or not self.offer:
            return
        self.running, self.finished = True, False
        self.stop.clear()
        for b in (self.btn_get, self.btn_choose):
            b.configure(state="disabled")
        self.btn_cancel.configure(text="Stop")
        self.bar.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.bar.start(12)
        self.lbl_progress.configure(text="Starting…", foreground=GREY)
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()
        self.win.after(100, self._poll)

    def _work(self):
        try:
            self.lines.put(("done", self.offer.run(lambda line: self.lines.put(("line", line)), self.stop)))
        except dolphin.Cancelled:
            self.lines.put(("failed", "Stopped. Nothing more will be fetched."))
        except Exception as e:                                   # whatever went wrong has to reach the window, not die in the thread
            self.lines.put(("failed", str(e)))

    def _poll(self):
        if not self.win.winfo_exists():
            return
        while True:
            try:
                kind, value = self.lines.get_nowait()
            except queue.Empty:
                break
            if kind == "line":
                self.lbl_progress.configure(text=value[-300:])
                continue
            self.running, self.finished = False, True
            self.bar.stop()
            self.bar.grid_remove()
            if kind == "done":
                self.done(value)
                return
            self.lbl_progress.configure(text=value, foreground=RED)
            for b in (self.btn_get, self.btn_choose):
                b.configure(state="normal")
            self.btn_cancel.configure(text="Close", state="normal")
        if self.running:
            self.win.after(100, self._poll)

    def cancel(self):
        if self.running:                                         # the first press stops the work; the window stays to say so
            self.stop.set()
            self.btn_cancel.configure(state="disabled")
            return
        self.done(None)
