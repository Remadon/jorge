"""Reading Radiant Dawn from a disc image with Dolphin's tool, and getting that tool. Nothing is downloaded or installed here: the
fetching code runs against stand-ins. The real disc and the installed Dolphin are used for reading only.
Run: python3 -I tests/test_dolphin.py   (needs disc10/DATA; the real-disc part needs the ISO and Dolphin)"""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
(ROOT / "work").mkdir(exist_ok=True)
TMP = Path(tempfile.mkdtemp(prefix="dolphin-test-", dir=ROOT / "work"))          # under home: the Flatpak tool can be given it
os.environ["XDG_CACHE_HOME"] = str(TMP / "cache")
os.environ["XDG_DATA_HOME"] = str(TMP / "data")
import dolphin as D  # noqa: E402
import rd_data  # noqa: E402

ISO = Path(os.environ.get("JORGE_DISCS", ".") + "/Fire Emblem - Radiant Dawn (USA) (Rev 1).iso")
POR = Path(os.environ.get("JORGE_DISCS", ".") + "/Fire Emblem - Path of Radiance (USA).iso")
REF = rd_data.Data()


def refused(kind, fn, *args, text=""):
    try:
        fn(*args)
    except kind as e:
        assert text in str(e), (text, str(e))
        return str(e)
    raise AssertionError(f"{fn.__name__} should have raised {kind.__name__}")


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\nimport sys, shutil, json\nfrom pathlib import Path\nA = sys.argv[1:]\n" + body)
    path.chmod(0o755)
    return path


GOOD = f'''
if A[:2] == ["header", "--help"]: print("  -i FILE, --input=FILE")
elif A[0] == "header": print(json.dumps(dict(game_id="RFEE01", revision=1, internal_name="STAND-IN")))
elif A[0] == "extract":
    out, want = Path(A[A.index("-o") + 1]), A[A.index("-s") + 1]
    target = out / "DATA" / "files" / want
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy({str(ROOT / "disc10" / "DATA" / "files")!r} + "/" + want, target)
'''
OLD = 'print("usage: dolphin-tool COMMAND -h\\n\\ncommands supported: [convert, verify, header]", file=sys.stderr); sys.exit(1)\n'
BROKEN = 'print("Error: Unable to open disc image", file=sys.stderr); sys.exit(1)\n'
good = D.Tool(script(TMP / "good" / "dolphin-tool", GOOD), "stand-in")
old = D.Tool(script(TMP / "old" / "dolphin-tool", OLD), "stand-in")
broken = D.Tool(script(TMP / "broken" / "dolphin-tool", BROKEN), "stand-in")


def disc(name, magic_at, magic, game_id=b"RFEE01", revision=1):
    head = bytearray(0x440)
    head[:6], head[7] = game_id, revision
    head[magic_at:magic_at + len(magic)] = magic
    head[0x20:0x28] = b"A TITLE\0"
    (TMP / name).write_bytes(head)
    return TMP / name


wii = disc("wii.iso", 0x18, D.WII_MAGIC)
cube = disc("cube.iso", 0x1C, D.GAMECUBE_MAGIC, b"GFEE01", 0)
rvz = TMP / "packed.rvz"
rvz.write_bytes(b"RVZ\x01" + bytes(0x100))
assert D.disc_header(wii) == dict(id="RFEE01", revision=1, title="A TITLE") and D.disc_header(cube)["id"] == "GFEE01"
assert D.disc_header(rvz) is None
print("disc headers OK")

work = TMP / "cache" / "jorge"
same = lambda d: (d.persons == REF.persons and d.classes == REF.classes and d.item_info == REF.item_info and d.chapters == REF.chapters)
for image in (wii, rvz):
    got = D.load_radiant_dawn(image, [good])
    assert same(got) and (got.game_id, got.revision, got.source) == ("RFEE01", 1, str(image)) and not list(work.iterdir())
assert same(D.load_radiant_dawn(wii, [broken, old, good]))                       # the first tool that manages it wins
refused(D.TooOld, D.load_radiant_dawn, wii, [old], text="too old")
message = refused(D.DolphinError, D.load_radiant_dawn, wii, [old, broken], text="Unable to open disc image")
assert "too old" in message and not list(work.iterdir())
refused(D.DolphinError, D.load_radiant_dawn, wii, [], text="not found")
refused(D.WrongDisc, D.load_radiant_dawn, cube, [], text="not Fire Emblem: Radiant Dawn")         # said even without a tool
refused(D.DolphinError, D.load_radiant_dawn, TMP / "nothing.iso", [good], text="does not exist")
print("reading through the tool OK: two files, nothing left behind, fallbacks and refusals")

flat = D.Tool("/usr/bin/flatpak", "Flatpak", flatpak=True)
cmd = flat.command(["extract", "-i", "/a b/x:y.iso"], read=["/a b"], write=["/c"])
assert cmd[:2] == ["/usr/bin/flatpak", "run"] and "--filesystem=/a b:ro" in cmd and "--filesystem=/c" in cmd
assert cmd.index("--command=dolphin-tool") < cmd.index(D.APP_ID) < cmd.index("extract")
beside = TMP / "install"
script(beside / "DolphinTool.exe", GOOD)
script(beside / "Dolphin.exe", "sys.exit(0)\n")
assert D.chosen_tool(beside / "Dolphin.exe") == beside / "DolphinTool.exe" and D.chosen_tool(good.program) == Path(good.program)
refused(D.DolphinError, D.chosen_tool, script(TMP / "other" / "notepad", "sys.exit(0)\n"), text="not Dolphin's")
refused(D.DolphinError, D.chosen_tool, broken.program, text="did not answer")
assert D.find(good.program)[0].program == good.program and D.find(str(TMP / "gone"))[:1] != [None]
print("tool choice OK")

# offers: what is said, per system
real_system, real_which, real_machine = D.system, D.shutil.which, D.platform.machine
offer, reason = D.offer()
assert offer and reason is None and "flatpak install --user --noninteractive flathub org.DolphinEmu.dolphin-emu" in offer.text and "410 MB" in offer.text
D.shutil.which = lambda name: None
assert D.offer()[0] is None and "Flatpak" in D.offer()[1]
D.shutil.which = real_which
D.system, D.platform.machine = (lambda: "windows"), (lambda: "AMD64")
os.environ["LOCALAPPDATA"] = str(TMP / "appdata")
offer, _ = D.offer()
address, sha, size, inside = D.WINDOWS_BUILDS["AMD64"]
assert address in offer.text and "20 MB" in offer.text and "SHA-256" in offer.text and address.startswith("https://dl.dolphin-emu.org/")
assert "Visual C++" in offer.text
assert all(len(b[1]) == 64 and set(b[1]) <= set("0123456789abcdef") and b[0].startswith("https://") for b in D.WINDOWS_BUILDS.values())
D.platform.machine = lambda: "mips"
assert D.offer()[0] is None
D.system, D.platform.machine = real_system, real_machine
print("offers OK: Flatpak commands on Linux, the pinned release on Windows")

# the Linux route against a stand-in flatpak
log = TMP / "flatpak.log"
fake = script(TMP / "bin" / "flatpak", f'''
log = Path({str(log)!r})
with log.open("a") as f: f.write(" ".join(A) + "\\n")
if A[0] == "info": sys.exit(0 if "install --user" in log.read_text() else 1)
print("working on " + A[0])
''')
said = []
tool = D._get_flatpak(str(fake), said.append, threading.Event())
calls = log.read_text().splitlines()
assert tool.flatpak and calls == [f"remote-add --user --if-not-exists flathub {D.FLATHUB_REPO}",
                                  f"install --user --noninteractive -y flathub {D.APP_ID}", f"info {D.APP_ID}"], calls
assert "working on install" in said
failing = script(TMP / "bin2" / "flatpak", 'print("error: no network"); sys.exit(1)\n')
refused(D.DolphinError, D._get_flatpak, str(failing), said.append, threading.Event(), text="no network")
slow = script(TMP / "bin3" / "flatpak", 'import time\nprint("starting", flush=True); time.sleep(60)\n')
stop = threading.Event()
refused(D.Cancelled, D._get_flatpak, str(slow), lambda line: stop.set() if line == "starting" else None, stop, text="cancelled")
print("Flatpak route OK (stand-in): commands, failure text, stop")

# the Windows route against a stand-in server and unpacker
payload = os.urandom(300_000)
digest = hashlib.sha256(payload).hexdigest()


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


serve = lambda address, timeout: Reply(payload)
target = TMP / "dl" / "x.7z"
target.parent.mkdir()
D.download("https://example.invalid/x.7z", digest, len(payload), target, said.append, threading.Event(), serve)
assert target.read_bytes() == payload and list(target.parent.iterdir()) == [target]
target.unlink()
for args, text in ((("https://example.invalid/x.7z", "0" * 64, len(payload)), "fingerprint"),
                   (("http://example.invalid/x.7z", digest, len(payload)), "HTTPS"),
                   (("https://example.invalid/x.7z", digest, 1000), "more than")):
    refused(D.DolphinError, D.download, *args, target, said.append, threading.Event(), serve, text=text)
    assert not list(target.parent.iterdir()), args
stopped = threading.Event()
stopped.set()
refused(D.Cancelled, D.download, "https://example.invalid/x.7z", digest, len(payload), target, said.append, stopped, serve)


def offline(address, timeout):
    raise OSError("no route to host")


refused(D.DolphinError, D.download, "https://example.invalid/x.7z", digest, len(payload), target, said.append, threading.Event(), offline,
        text="download failed")
assert not list(target.parent.iterdir())
D.system = lambda: "windows"
build = ("https://dl.dolphin-emu.org/releases/test/dolphin-test-x64.7z", digest, len(payload), "Dolphin-x64")


def unpack(archive, folder):
    assert archive.read_bytes() == payload
    script(folder / "Dolphin-x64" / "DolphinTool.exe", GOOD)


tool = D._get_windows(build, said.append, threading.Event(), serve, unpack)
assert Path(tool.program) == D.own_dir() / D.WINDOWS_RELEASE / "Dolphin-x64" / "DolphinTool.exe" and same(D.load_radiant_dawn(wii, [tool]))
assert D.find()[0].program == tool.program and not list(D.own_dir().parent.glob("get-*"))
bad = (build[0], "f" * 64, build[2], build[3])
refused(D.DolphinError, D._get_windows, bad, said.append, threading.Event(), serve, lambda a, f: (_ for _ in ()).throw(AssertionError("unpacked!")),
        text="fingerprint")


def cannot(archive, folder):
    raise D.DolphinError("Windows could not unpack the archive (test)")


refused(D.DolphinError, D._get_windows, build, said.append, threading.Event(), serve, cannot, text="7-Zip")
assert (D.own_dir() / "dolphin-test-x64.7z").read_bytes() == payload
refused(D.DolphinError, D._get_windows, build, said.append, threading.Event(), serve, lambda a, f: None, text="no Dolphin-x64")
assert tool.program and Path(tool.program).is_file()                     # a failed second attempt leaves the working copy alone

# a tool Windows cannot start for want of Microsoft's libraries (stand-in results; no Linux program can exit with these)
real_run = D.Tool.run


def exits(code):
    return lambda self, args, read=(), write=(), timeout=120: D.subprocess.CompletedProcess([], code, "", "")


def hangs(self, *args, **kw):
    raise D.DolphinError("DolphinTool.exe did not finish within 60 seconds")


for run, text in ((exits(0xC0000135), "is missing"), (exits(0xC0000139), "too old"), (exits(7), "exit code 7"), (hangs, "did not finish")):
    D.Tool.run = run
    message = refused(D.DolphinError, D._get_windows, build, said.append, threading.Event(), serve, unpack, text=text)
    assert "aka.ms/vc14/vc_redist.x64.exe" in message, message
D.Tool.run = exits(0xC0000135)
refused(D.DolphinError, D.load_radiant_dawn, wii, [tool], text="Visual C++")
refused(D.DolphinError, D.chosen_tool, tool.program, text="Visual C++")
D.Tool.run = real_run
assert not list(work.iterdir())
D.system = real_system
print("Windows route OK (stand-in): fingerprint checked before anything is unpacked, failures leave nothing behind, "
      "missing Microsoft libraries explained")

# the real disc, with the Dolphin installed here
if ISO.exists() and D.find():
    got = D.load_radiant_dawn(ISO, D.find())
    assert same(got) and (got.game_id, got.revision) == ("RFEE01", 1) and not list(work.iterdir())
    refused(D.WrongDisc, D.load_radiant_dawn, POR, D.find(), text="GFEE01")
    print(f"real disc OK: tables read from the image equal the full extraction ({got.tool.describe()})")
else:
    print("real disc SKIPPED (no ISO or no Dolphin here)")
shutil.rmtree(TMP)
print("ALL DOLPHIN TESTS PASSED")
