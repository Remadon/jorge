#!/usr/bin/env python3
"""Dolphin's command-line tool, which Jorge borrows to read Wii discs: their contents are encrypted and the tool can decrypt them.

    dolphin.py find                      the copies of the tool found on this computer
    dolphin.py disc DISC                 which game a disc image holds
    dolphin.py check DISC                pull Radiant Dawn's two tables out of the image and read them

Only the two files the editor needs are pulled out (files/FE10Data.cms and files/Mess/e_common.m, about 360 KB), into a temporary
folder that is deleted again at once.

Getting Dolphin when there is none (`offer`) never happens by itself; the window shows what the offer says and waits for a yes.
  Linux    Flathub, through `flatpak install --user` (Flatpak checks signatures itself)
  Windows  Dolphin's official release archive over HTTPS, accepted only if its SHA-256 is the one written below, unpacked into
           Jorge's own folder by sevenzip.py (the tar.exe in Windows 10 cannot decompress it). The release, address and SHA-256
           are those published in the Scoop games bucket (Calinou/scoop-games, bucket/dolphin.json), read 2026-12-03. The x64
           file was downloaded 2026-12-04 and had that SHA-256 and the size below; the ARM64 file has not been checked. The
           tool needs Microsoft's Visual C++ v14 Redistributable, which the archive does not contain.
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

APP_ID = "org.DolphinEmu.dolphin-emu"
FLATHUB_REPO = "https://dl.flathub.org/repo/flathub.flatpakrepo"
FLATHUB_SIZE = "about 22 MB, plus the KDE runtime it runs on if you don't have it yet (about 410 MB)"
WINDOWS_RELEASE = "2609b"
WINDOWS_BUILDS = {      # machine -> (address, SHA-256, size in bytes or None, folder inside the archive)
    "AMD64": ("https://dl.dolphin-emu.org/releases/2609b/dolphin-2609b-x64.7z",
              "926eb7594d885b4fba8fd9807058d90618efab4b3d75d1ef297022ba14925133", 20028240, "Dolphin-x64"),
    "ARM64": ("https://dl.dolphin-emu.org/releases/2609b/dolphin-2609b-arm64.7z",
              "a4f3020719542abd0fb1d763072ecaeb65351dd3306834d7f3ad3b547a74314e", None, "Dolphin-arm64"),
}
WANTED = ("FE10Data.cms", "Mess/e_common.m")
PICTURES = ("window/icon.cms", "Face")                    # not needed to edit; a folder is pulled whole
WII_MAGIC, GAMECUBE_MAGIC = b"\x5d\x1c\x9e\xa3", b"\xc2\x33\x9f\x3d"      # at 0x18 and 0x1C of a disc header
DISC_SUFFIXES = (".iso", ".rvz", ".wbfs", ".wia", ".gcz", ".ciso")
WINDOWS_CRASHES = {     # exit statuses Windows gives a program whose libraries are wrong
    0xC0000135: "a Windows library it needs is missing",
    0xC0000139: "a Windows library it needs is too old",
    0xC0000005: "it crashed, which an outdated Windows library can cause",
}
RUNTIME_ADVICE = ("Dolphin's tool needs a current Microsoft Visual C++ v14 Redistributable. Install it from Microsoft "
                  "(https://aka.ms/vc14/vc_redist.x64.exe, or vc_redist.arm64.exe on an ARM computer), then try again.")


class DolphinError(Exception):
    pass


class Cancelled(DolphinError):
    pass


class WrongDisc(DolphinError):
    """The image is readable but is another game; no other copy of the tool would change that."""


class TooOld(DolphinError):
    """Every copy of the tool that was tried predates its extract command."""


def system():
    return "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux"


def own_dir():
    """Where Jorge keeps a Dolphin it fetched itself."""
    if system() == "windows":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Jorge" / "dolphin"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "jorge" / "dolphin"


def work_dir():
    """Parent of the short-lived extraction folders. Under the home folder, because the Flatpak tool cannot be handed the real /tmp."""
    if system() == "windows":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Jorge"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "jorge"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _quiet():
    return dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name == "nt" else {}      # no console window flashing up


def _run(argv, timeout):
    try:
        return subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout, **_quiet())
    except subprocess.TimeoutExpired:
        raise DolphinError(f"{Path(argv[0]).name} did not finish within {timeout} seconds")
    except OSError as e:
        raise DolphinError(f"could not start {argv[0]}: {e.strerror or e}")


class Tool:
    """One way of running dolphin-tool: a program, or the one inside the Flatpak."""

    def __init__(self, program, label, flatpak=False):
        self.program, self.label, self.flatpak = str(program), label, flatpak

    def command(self, args, read=(), write=()):
        if not self.flatpak:
            return [self.program, *args]
        grant = lambda p: str(p).replace(":", "\\:")                 # a Flatpak sees only the folders it is given
        return [self.program, "run", *[f"--filesystem={grant(p)}:ro" for p in read], *[f"--filesystem={grant(p)}" for p in write],
                "--command=dolphin-tool", APP_ID, *args]

    def run(self, args, read=(), write=(), timeout=120):
        return _run(self.command(args, read, write), timeout)

    def describe(self):
        return f"Dolphin Flatpak ({APP_ID})" if self.flatpak else f"{self.program}  ({self.label})"


def _flatpak_has_dolphin(flatpak):
    try:
        return _run([flatpak, "info", APP_ID], 30).returncode == 0
    except DolphinError:
        return False


def find(chosen=None):
    """Every copy of the tool that can be seen, most deliberate first. `chosen` is a program the user pointed at."""
    found, seen = [], set()

    def program(path, label):
        if path and Path(path).is_file() and str(Path(path).resolve()) not in seen:
            seen.add(str(Path(path).resolve()))
            found.append(Tool(path, label))

    program(chosen, "the one you chose")
    for path in sorted(own_dir().glob("*/*/DolphinTool.exe"), reverse=True):
        program(path, "fetched by Jorge")
    for name in ("dolphin-tool", "DolphinTool"):
        program(shutil.which(name), "installed")
    if system() == "windows":
        roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)")]
        roots += [Path(os.environ["LOCALAPPDATA"]) / "Programs"] if os.environ.get("LOCALAPPDATA") else []
        for root in filter(None, roots):
            for sub in ("Dolphin", "Dolphin-x64", "Dolphin Emulator"):
                program(Path(root) / sub / "DolphinTool.exe", "installed")
        program(Path.home() / "scoop" / "apps" / "dolphin" / "current" / "DolphinTool.exe", "installed with Scoop")
    elif system() == "mac":
        program("/Applications/Dolphin.app/Contents/MacOS/dolphin-tool", "inside Dolphin.app")
    else:
        program("/usr/games/dolphin-tool", "installed")                          # where Debian puts it
        flatpak = shutil.which("flatpak")
        if flatpak and _flatpak_has_dolphin(flatpak):
            found.append(Tool(flatpak, "Flatpak", flatpak=True))
    return found


# --- reading a disc ------------------------------------------------------------------------------------------------------
def disc_header(path):
    """dict(id, revision, title) read straight from an uncompressed Wii or GameCube image, else None (compressed, or not a disc)."""
    try:
        with open(path, "rb") as f:
            head = f.read(0x60)
    except OSError as e:
        raise DolphinError(f"cannot read {path}: {e.strerror}")
    if len(head) < 0x60 or (head[0x18:0x1C] != WII_MAGIC and head[0x1C:0x20] != GAMECUBE_MAGIC):
        return None
    return dict(id=head[:6].decode("ascii", "replace"), revision=head[7], title=head[0x20:0x60].split(b"\0")[0].decode("ascii", "replace"))


def _runtime_trouble(result):
    """What to tell the user if Windows could not run the tool for want of its libraries, else None."""
    why = WINDOWS_CRASHES.get(result.returncode & 0xFFFFFFFF)
    return f"{why}. {RUNTIME_ADVICE}" if why else None


def _said(result):
    trouble = _runtime_trouble(result)
    if trouble:
        return trouble
    lines = [l.strip() for l in (result.stderr + "\n" + result.stdout).splitlines() if l.strip() and not l.startswith("F: ")]
    return " / ".join(lines[-3:]) or f"exit code {result.returncode}"


def _identify(tool, path):
    header = disc_header(path)
    if header:
        return header
    result = tool.run(["header", "-i", str(path), "-j"], read=[path.parent], timeout=60)
    try:
        got = json.loads(result.stdout[result.stdout.index("{"):])
        return dict(id=got["game_id"], revision=got.get("revision", 0), title=got.get("internal_name", ""))
    except (ValueError, KeyError):
        raise DolphinError(f"Dolphin's tool could not read that file as a disc image: {_said(result)}")


def check_game(header):
    if not header["id"].startswith("RFE"):
        raise WrongDisc(f"That disc is {header['title'] or header['id']} ({header['id']}), not Fire Emblem: Radiant Dawn.")


def _extract_pictures(tool, disc, out):
    """{path: bytes} of the icons and faces; whatever the tool cannot produce is simply missing (Jorge then shows no pictures)."""
    got = {}
    for wanted in PICTURES:
        raw = out / ("pictures-" + Path(wanted).name)
        raw.mkdir()
        try:
            tool.run(["extract", "-i", str(disc), "-o", str(raw), "-g", "-q", "-s", wanted], read=[disc.parent], write=[out])
        except (DolphinError, OSError):
            continue
        for p in raw.rglob("*.cms"):
            folder = "window" if wanted.startswith("window/") else "Face"
            got[f"{folder}/{p.name}"] = p.read_bytes()
    return got


def _extract(tool, disc, out):
    """Pull the wanted files out of `disc` into out/files/..., whatever layout this version of the tool writes."""
    raw = out / "raw"
    raw.mkdir()
    for wanted in WANTED:
        result = tool.run(["extract", "-i", str(disc), "-o", str(raw), "-g", "-q", "-s", wanted], read=[disc.parent], write=[out])
        name = Path(wanted).name
        hit = next((p for p in raw.rglob(name) if p.is_file()), None)
        if hit is None:
            text = _said(result)
            if "commands supported" in text and "extract" not in text:
                raise TooOld("this copy of Dolphin is too old: its tool cannot extract files")
            raise DolphinError(f"Dolphin's tool did not produce {wanted}: {text}")
        target = out / "files" / wanted
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(hit), str(target))
    return out / "files"


def load_radiant_dawn(disc, tools):
    """rd_data.Data read from a disc image, using the first of `tools` that manages it. Nothing extracted is left behind."""
    import rd_data
    disc = Path(disc).resolve()
    if not disc.is_file():
        raise DolphinError(f"{disc} does not exist")
    plain = disc_header(disc)
    if plain:
        check_game(plain)                                        # a wrong disc is recognised without any tool
    if not tools:
        raise DolphinError("Dolphin's command-line tool was not found on this computer.")
    failures, old = [], 0
    for tool in tools:
        try:
            header = plain or _identify(tool, disc)
            check_game(header)
            out = Path(tempfile.mkdtemp(prefix="disc-", dir=work_dir()))
            try:
                data = rd_data.Data(_extract(tool, disc, out))
                pictures = _extract_pictures(tool, disc, out)          # kept in memory only
            finally:
                shutil.rmtree(out, ignore_errors=True)
        except WrongDisc:
            raise
        except (DolphinError, rd_data.DataError, OSError, ValueError, KeyError) as e:
            failures.append(f"{tool.describe()}: {e}")
            old += isinstance(e, TooOld)
            continue
        data.game_id, data.revision, data.source = header["id"], header["revision"], str(disc)
        data.tool = tool
        data.read_picture = pictures.get
        return data
    raise (TooOld if old == len(failures) else DolphinError)("\n".join(failures))


# --- getting Dolphin ------------------------------------------------------------------------------------------------------
class Offer:
    """A way to get Dolphin here: `text` says exactly what would happen; run(say, cancel) does it and returns a Tool."""

    def __init__(self, text, action):
        self.text, self._action = text, action

    def run(self, say=lambda line: None, cancel=None):
        return self._action(say, cancel or threading.Event())


def offer():
    """(Offer, None), or (None, why Jorge cannot fetch Dolphin on this computer)."""
    if system() == "windows":
        machine = platform.machine().upper()
        build = WINDOWS_BUILDS.get({"X86_64": "AMD64", "AARCH64": "ARM64"}.get(machine, machine))
        if not build:
            return None, f"There is no Dolphin download for this kind of processor ({machine})."
        address, _, size, _ = build
        how_big = f"{size / 1e6:.0f} MB" if size else "about 20 MB"
        return Offer(f"Jorge will download Dolphin {WINDOWS_RELEASE} ({how_big}) from its official server:\n{address}\n\n"
                     f"It is accepted only if it matches the expected fingerprint (SHA-256), then unpacked into Jorge's own folder:\n"
                     f"{own_dir()}\n\nNothing is installed for the rest of the system. Dolphin's tool also needs Microsoft's Visual C++ "
                     f"v14 Redistributable, which many PCs already have; Jorge does not install it, and says where to get it if the "
                     f"tool will not start.", lambda say, cancel: _get_windows(build, say, cancel)), None
    if system() == "linux":
        flatpak = shutil.which("flatpak")
        if flatpak:
            return Offer("Jorge will install the Dolphin emulator from Flathub, for your user only, by running:\n\n"
                         f"flatpak remote-add --user --if-not-exists flathub {FLATHUB_REPO}\n"
                         f"flatpak install --user --noninteractive flathub {APP_ID}\n\n"
                         f"The download is {FLATHUB_SIZE}.", lambda say, cancel: _get_flatpak(flatpak, say, cancel)), None
        return None, ("This system has no Flatpak, so Jorge cannot fetch Dolphin itself. Install Dolphin with your software manager "
                      "(some systems package its tool separately as dolphin-tool), then try again or point Jorge at the tool.")
    return None, "Install Dolphin from dolphin-emu.org, then try again or point Jorge at its dolphin-tool."


def chosen_tool(path):
    """The program a user pointed at -> the tool to remember. Picking Dolphin itself finds the tool beside it."""
    path = Path(path)
    if "tool" not in path.name.lower():
        beside = next((path.parent / n for n in ("DolphinTool.exe", "dolphin-tool", "DolphinTool") if (path.parent / n).is_file()), None)
        if beside is None:
            raise DolphinError(f"{path.name} is not Dolphin's command-line tool (dolphin-tool, or DolphinTool.exe on Windows), "
                               "and there is none beside it.")
        path = beside
    result = Tool(path, "chosen").run(["header", "--help"], timeout=30)
    if "--input" not in result.stdout + result.stderr:
        raise DolphinError(_runtime_trouble(result) or f"{path.name} did not answer like Dolphin's tool.")
    return path


def _stream(argv, say, cancel):
    """Run a long command, passing its output on line by line; `cancel` stops it."""
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", **_quiet())
    except OSError as e:
        raise DolphinError(f"could not start {argv[0]}: {e.strerror or e}")
    done = threading.Event()

    def watch():
        while not done.wait(0.2):
            if cancel.is_set():
                proc.terminate()
                return

    threading.Thread(target=watch, daemon=True).start()
    tail = []
    try:
        for line in proc.stdout:
            line = line.strip()
            if line:
                tail = (tail + [line])[-4:]
                say(line)
        code = proc.wait()
    finally:
        done.set()
    if cancel.is_set():
        raise Cancelled("cancelled")
    if code:
        raise DolphinError(f"{' '.join(argv[:3])} failed (exit code {code}):\n" + "\n".join(tail))


def _get_flatpak(flatpak, say, cancel):
    say("Adding the Flathub catalogue for your user, if it is not there yet")
    _stream([flatpak, "remote-add", "--user", "--if-not-exists", "flathub", FLATHUB_REPO], say, cancel)
    say("Installing Dolphin from Flathub; this can take several minutes")
    _stream([flatpak, "install", "--user", "--noninteractive", "-y", "flathub", APP_ID], say, cancel)
    if not _flatpak_has_dolphin(flatpak):
        raise DolphinError("Flatpak finished, but Dolphin is still not listed")
    return Tool(flatpak, "Flatpak", flatpak=True)


def download(address, sha256, size, target, say, cancel, opener=urllib.request.urlopen):
    """Fetch `address` into `target`. The file is kept only if its SHA-256 matches."""
    if not address.startswith("https://"):
        raise DolphinError("refusing to download over anything but HTTPS")
    digest, got, last = hashlib.sha256(), 0, -1
    limit = size or 200_000_000
    partial = target.with_name(target.name + ".part")
    try:
        with opener(address, timeout=30) as response, open(partial, "wb") as out:
            while True:
                if cancel.is_set():
                    raise Cancelled("cancelled")
                chunk = response.read(65536)
                if not chunk:
                    break
                got += len(chunk)
                if got > limit:
                    raise DolphinError("the server sent more than the expected file; stopped")
                digest.update(chunk)
                out.write(chunk)
                step = got * 10 // size if size else got // 4_000_000
                if step != last:
                    last = step
                    say(f"Downloaded {got / 1e6:.1f} MB" + (f" of {size / 1e6:.1f} MB" if size else ""))
        if digest.hexdigest() != sha256:
            raise DolphinError("the downloaded file does not have the expected fingerprint, so it was thrown away. "
                               "Nothing was unpacked or run.")
        partial.replace(target)
    except OSError as e:                                   # urllib's errors are OSErrors too
        raise DolphinError(f"the download failed: {getattr(e, 'reason', None) or e}")
    finally:
        partial.unlink(missing_ok=True)


def unpack_windows(archive, folder):
    """Unpack with Jorge's own reader. Should a release ever use something it lacks, the tar.exe Windows ships gets a try."""
    import sevenzip
    try:
        sevenzip.extract(archive, folder)
    except sevenzip.Unsupported as e:
        try:
            _unpack_with_tar(archive, folder)
        except DolphinError as also:
            raise DolphinError(f"the archive could not be unpacked: {e}; {also}")
    except (sevenzip.SevenZipError, OSError) as e:
        raise DolphinError(f"the archive could not be unpacked ({e})")


def _unpack_with_tar(archive, folder):
    """By its full path, so nothing else called tar can be picked up."""
    tar = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
    result = _run([str(tar), "-xf", str(archive), "-C", str(folder)], 600)
    if result.returncode:
        raise DolphinError(f"Windows could not unpack the archive ({_said(result)})")


def _get_windows(build, say, cancel, opener=urllib.request.urlopen, unpack=unpack_windows):
    address, sha256, size, inside = build
    home = own_dir()
    home.mkdir(parents=True, exist_ok=True)
    final = home / WINDOWS_RELEASE
    staging = Path(tempfile.mkdtemp(prefix="get-", dir=home.parent))
    try:
        archive = staging / address.rsplit("/", 1)[1]
        download(address, sha256, size, archive, say, cancel, opener)
        say("Fingerprint matches. Unpacking")
        content = staging / "content"
        content.mkdir()
        try:
            unpack(archive, content)
        except DolphinError as e:
            keep = home / archive.name
            archive.replace(keep)
            raise DolphinError(f"{e}. The download is kept at {keep}: unpack it with 7-Zip, then point Jorge at DolphinTool.exe inside.")
        if not (content / inside / "DolphinTool.exe").is_file():
            raise DolphinError(f"the archive has no {inside}/DolphinTool.exe")
        shutil.rmtree(final, ignore_errors=True)
        content.replace(final)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    tool = Tool(final / inside / "DolphinTool.exe", "fetched by Jorge")
    try:
        result = tool.run(["header", "--help"], timeout=60)
    except DolphinError as e:                  # including a start that hangs behind one of Windows' own error boxes
        raise DolphinError(f"Dolphin was unpacked but its tool did not run ({e}). {RUNTIME_ADVICE}")
    if result.returncode not in (0, 1):
        trouble = _runtime_trouble(result) or f"exit code {result.returncode}. {RUNTIME_ADVICE}"
        raise DolphinError(f"Dolphin was unpacked but its tool will not start: {trouble}")
    return tool


def main(argv):
    if argv[:1] == ["find"]:
        tools = find()
        print("\n".join(t.describe() for t in tools) if tools else "none found")
        return 0 if tools else 1
    if len(argv) == 2 and argv[0] in ("disc", "check"):
        try:
            if argv[0] == "disc":
                header = disc_header(argv[1])
                if not header:
                    tools = find()
                    if not tools:
                        raise DolphinError("a compressed image needs Dolphin's tool, which was not found")
                    header = _identify(tools[0], Path(argv[1]).resolve())
                print(f"{header['id']} revision {header['revision']}: {header['title']}")
            else:
                d = load_radiant_dawn(argv[1], find())
                print(f"{d.game_id} revision {d.revision}: {len(d.persons)} characters, {len(d.items)} items, read with {d.tool.describe()}")
        except DolphinError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
