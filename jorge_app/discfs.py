"""Read game files straight from the user's own disc image, so Jorge never has to ship any game data.

  open_game_data(path) -> provider with .read("Mess/common.m") -> bytes | None, .describe(), .game_id
    * a GameCube disc image (.iso / .gcm, uncompressed)
    * a folder that holds the extracted game files (the `files/` folder from Dolphin's extractor)

Compressed formats (RVZ, WIA, GCZ, CISO) are detected and refused with a clear message.
"""
import struct
import threading
from pathlib import Path

GC_MAGIC = 0xC2339F3D
SUPPORTED_ID = "GFEE01"      # the US disc is the only version the tables/offsets have been verified against


class GameDataError(Exception):
    pass


class DiscImage:
    """Minimal GameCube (GCM) file system reader: header -> FST -> file offsets."""

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()                        # the map picture is drawn on a second thread
        self.fh = open(self.path, "rb")
        head = self.fh.read(0x440)
        if len(head) < 0x440:
            raise GameDataError("That file is too small to be a GameCube disc image.")
        self.game_id = head[0:6].decode("ascii", "replace")
        self.title = head[0x20:0x60].split(b"\0")[0].decode("ascii", "replace")
        if struct.unpack_from(">I", head, 0x1C)[0] != GC_MAGIC:
            for magic, name in ((b"RVZ\x01", "RVZ"), (b"WIA\x01", "WIA"), (b"CISO", "CISO"), (b"\x01\xc0\x0b\xb1", "GCZ")):
                if head[:4] == magic:
                    raise GameDataError(f"This is a compressed {name} image. Jorge needs an uncompressed .iso "
                                        f"(Dolphin: right-click the game > Convert File), or an extracted files folder.")
            raise GameDataError("This does not look like a GameCube disc image (missing the GameCube magic number).")
        fst_off, fst_size = struct.unpack_from(">II", head, 0x424)
        self.fh.seek(fst_off)
        fst = self.fh.read(fst_size)
        if len(fst) < 12:
            raise GameDataError("The disc's file table could not be read.")
        n = struct.unpack_from(">I", fst, 8)[0]            # root entry: total number of entries
        names_at = n * 12
        self.files = {}                                    # lower-case path -> (offset, size)
        self.dirs = []                                     # directory paths as the disc spells them
        self._walk(fst, n, names_at)

    def _walk(self, fst, n, names_at):
        stack = [("", n)]                                  # (directory path, index where it ends)
        for i in range(1, n):
            while len(stack) > 1 and i >= stack[-1][1]:
                stack.pop()
            flags_name, a, b = struct.unpack_from(">III", fst, i * 12)
            name_off = flags_name & 0xFFFFFF
            end = fst.index(b"\0", names_at + name_off)
            name = fst[names_at + name_off:end].decode("ascii", "replace")
            if flags_name >> 24:                           # directory: b = index of the first entry after it
                self.dirs.append(stack[-1][0] + name)
                stack.append((stack[-1][0] + name + "/", b))
            else:
                self.files[(stack[-1][0] + name).lower()] = (a, b)

    def read(self, path):
        hit = self.files.get(path.replace("\\", "/").lower())
        if hit is None:
            return None
        with self.lock:
            self.fh.seek(hit[0])
            return self.fh.read(hit[1])

    def folders(self, path):
        inside = path.rstrip("/").lower() + "/"
        return sorted(d[len(inside):] for d in self.dirs if d.lower().startswith(inside) and "/" not in d[len(inside):])

    def describe(self):
        return f"{self.path.name}  ({self.game_id}, {len(self.files)} files)"


class FolderSource:
    """An extracted game-files folder (the one containing FE8Data.bin and Mess/)."""

    def __init__(self, path):
        self.root = Path(path)
        # accept either the folder that holds FE8Data.bin, or its parent that has a files/ subfolder
        if not (self.root / "FE8Data.bin").exists() and (self.root / "files" / "FE8Data.bin").exists():
            self.root = self.root / "files"
        if not (self.root / "FE8Data.bin").exists():
            raise GameDataError(f"No FE8Data.bin in {self.root}. Pick the extracted 'files' folder of the game.")
        boot = self.root.parent / "sys" / "boot.bin"
        self.game_id = boot.read_bytes()[:6].decode("ascii", "replace") if boot.exists() else "unknown"

    def read(self, path):
        p = self.root / path
        return p.read_bytes() if p.exists() else None

    def folders(self, path):
        return sorted(p.name for p in (self.root / path).iterdir() if p.is_dir())

    def describe(self):
        return f"folder {self.root}"


def open_game_data(path):
    p = Path(path)
    if not p.exists():
        raise GameDataError(f"{p} does not exist.")
    src = FolderSource(p) if p.is_dir() else DiscImage(p)
    if src.read("FE8Data.bin") is None or src.read("Mess/common.m") is None:
        raise GameDataError("This does not contain the Path of Radiance game files (FE8Data.bin / Mess/common.m not found).")
    return src
