#!/usr/bin/env python3
"""A battle map as it looks from straight above, drawn from the game's own models and textures.

    mapart.py MAP OUT.png [PIXELS_PER_TILE]

Needs numpy. Format, read from zmap/<map>/map.cmp (checked: every display list parses to its stated size, the four vertex
indices reach exactly the last entry of their tables, and the finished picture lines up with the tile grid):
  * map.bin `mapbuilddesc`: 32 B per model (bounding box 6 x f32, u32 flags, name); `mapbuildinst`: 12 B per placed object
    (anchor tile x, y, turn in 1/256 circles, model number, tile rectangle x0 y0 x1 y1, f32 height; tile numbers signed) up to
    `panelindex`;
  * a tile is 5 x 5 world units; x runs with tile x, z with tile y, y is up;
  * a model's own 0..5 square goes on the anchor tile and the whole model turns about the middle of that tile (64 = a quarter
    turn taking model +x to south). The rectangle is only what it then covers: checked on every map, for objects wider than one
    tile both ways the anchor is always the corner of the rectangle that this predicts (turn 0 north-west, 64 north-east,
    128 south-east, 192 south-west);
  * <model>.gs: a symbol archive; at +0x44 nine pointers (positions, normals, texture coordinates, colours, materials, boxes,
    three render lists: solid, cut-out, see-through); at +0x6C u16 counts in the same order; at +0x7C the fixed-point shifts of
    positions, normals, texture coordinates;
  * a render list is a chain of 32 B records (box, next, flags with the material number in the low u16, 0, vertex format,
    display list, its size, name);
  * display lists are plain GameCube GX: quads / triangles / strips / fans; a vertex is [u8 matrix if format & 1] and one u16
    index each for position, normal (format & 0x400), colour (0x1000), texture coordinate (0x4000), second coordinate (0x8000);
  * a material is 32 B (name, flags, RGBA, RGBA, 0, layer record); the layer record holds the texpack.tpl image number at +4.
The skeletons (.g, used to sway plants) and the animations (.ga) are not applied.
"""
import math
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispos  # noqa: E402
import gci  # noqa: E402
import maps  # noqa: E402
import tpl  # noqa: E402

TILE = 5.0                      # world units along one side of a tile
GROUND_FLAGS = 0xC0000000       # set in `mapbuilddesc` on a map's ground and water models
BASE = -1                       # layer of the ground, water and waves, drawn first; scenery (layer None) is never hidden by it
# Things drawn after the scenery, in this order, and never hidden by it: (model name prefixes, how solid)
ON_TOP = ((("ship_p_",), 0.18),                       # masts and sails, up to 18 tiles above the deck they would hide
          (("defense_", "attainment_", "ascendancy_", "secession_", "visit_"), 0.45),    # glowing objective squares
          (("treasure_",), 1.0))                      # chests: a ship's deck model lies above them
HEIGHT_STEP = -2.0              # an object's placement height is stored in units of -2
NRM, CLR, UV, UV2 = 0x400, 0x1000, 0x4000, 0x8000     # vertex format bits (position is always there)


class ArtError(Exception):
    pass


def _cstr(b, off):
    return b[off:b.index(b"\0", off)].decode("cp932", "replace")


class Model:
    """The triangles of one .gs file: lists[0..2] = [(material number, positions[n,3,3], normals, uvs, colours)]."""

    def __init__(self, b):
        d = 0x20                                                    # pointers count from the end of the archive header
        pointers = struct.unpack_from(">9I", b, 0x44)
        n_pos, n_nrm, n_uv, n_clr, n_mat = struct.unpack_from(">5H", b, 0x6C)
        f_pos, f_nrm, f_uv = b[0x7C], b[0x7D], b[0x7E]

        def table(ptr, count, fmt, width):
            if not count:
                return np.zeros((1, width))
            return np.frombuffer(b, dtype=fmt, count=count * width, offset=d + ptr).reshape(count, width).astype(np.float64)

        pos = table(pointers[0], n_pos, ">i2", 3) / (1 << f_pos)
        nrm = table(pointers[1], n_nrm, "i1", 3) / (1 << f_nrm)
        uv = table(pointers[2], n_uv, ">i2", 2) / (1 << f_uv)
        clr = table(pointers[3], n_clr, "u1", 4) if n_clr else np.full((1, 4), 255.0)
        self.materials = []
        for k in range(n_mat):
            name, _flags, rgba, _, _, layer, _, _ = struct.unpack_from(">8I", b, d + pointers[4] + 32 * k)
            texture = struct.unpack_from(">H", b, d + layer + 4)[0] if layer else None
            offset = struct.unpack_from(">2f", b, d + layer + 8) if layer else (0.0, 0.0)
            self.materials.append(dict(name=_cstr(b, d + name) if name else "", alpha=(rgba & 255) / 255, texture=texture, offset=offset))
        self.bounds = (pos.min(0), pos.max(0))
        self.lists = []
        for head in pointers[6:9]:
            out, record, seen = [], head, set()
            while record and record not in seen:
                seen.add(record)
                _box, following, flags, _, vformat, start, size, _name = struct.unpack_from(">8I", b, d + record)
                tris = self._triangles(b, d + start, size, vformat)
                if len(tris):
                    p, n, c, t = (tris[:, :, 0], tris[:, :, 1], tris[:, :, 2], tris[:, :, 3])
                    out.append((flags & 0xFFFF, pos[p], nrm[n], uv[t], clr[c]))
                record = following
            self.lists.append(out)

    @staticmethod
    def _triangles(b, o, size, vformat):
        """(n, 3, 4) array of indices (position, normal, colour, texture coordinate) from one display list."""
        end, out = o + size, []
        attributes = [True, bool(vformat & NRM), bool(vformat & CLR), bool(vformat & UV), bool(vformat & UV2)]
        lead = vformat & 1
        stride = lead + 2 * sum(attributes)
        while o < end:
            op = b[o]
            if op == 0:
                o += 1
                continue
            kind = op & 0xF8
            if kind not in (0x80, 0x90, 0x98, 0xA0):
                raise ArtError(f"unknown drawing command {op:#x}")
            count = struct.unpack_from(">H", b, o + 1)[0]
            o += 3
            raw = np.frombuffer(b, np.uint8, count * stride, o).reshape(count, stride)[:, lead:]
            idx = raw.reshape(count, -1, 2)
            idx = idx[:, :, 0].astype(np.int64) * 256 + idx[:, :, 1]
            verts, column = np.zeros((count, 5), np.int64), 0
            for k, present in enumerate(attributes):
                if present:
                    verts[:, k] = idx[:, column]
                    column += 1
            o += count * stride
            if kind == 0x90:
                out += [verts[i:i + 3] for i in range(0, count - 2, 3)]
            elif kind == 0x98:
                out += [verts[i:i + 3] for i in range(count - 2)]
            elif kind == 0xA0:
                out += [verts[[0, i, i + 1]] for i in range(1, count - 1)]
            else:
                for i in range(0, count - 3, 4):
                    out += [verts[i:i + 3], verts[[i, i + 2, i + 3]]]
        return np.array(out)[:, :, :4] if out else np.zeros((0, 3, 4), np.int64)       # a second coordinate set is not drawn


def cmpr(data, width, height):
    """GameCube CMPR (the maps' big textures) to a (height, width, 4) array; the same result as tpl.decode_image, only much quicker."""
    down, across = (height + 7) // 8, (width + 7) // 8
    raw = np.frombuffer(data, np.uint8, down * across * 32).reshape(down, across, 4, 8).astype(np.int32)
    ends = np.stack([raw[..., 0] * 256 + raw[..., 1], raw[..., 2] * 256 + raw[..., 3]], -1)           # two RGB565 end colours
    r, g, b = ends >> 11 & 31, ends >> 5 & 63, ends & 31
    two = np.stack([r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2, np.full_like(r, 255)], -1)     # (..., 2, 4)
    first, second = two[..., 0, :], two[..., 1, :]
    opaque = (ends[..., 0] > ends[..., 1])[..., None]
    third = np.where(opaque, (2 * first + second) // 3, (first + second) // 2)
    fourth = np.where(opaque, (first + 2 * second) // 3, 0)
    third[..., 3] = 255
    fourth[..., 3] = np.where(opaque[..., 0], 255, 0)
    palette = np.stack([first, second, third, fourth], -2)                                            # (down, across, 4, 4, 4)
    choice = np.stack([raw[..., 4:8] >> shift & 3 for shift in (6, 4, 2, 0)], -1)                     # (down, across, 4, rows, cols)
    texels = np.take_along_axis(palette[..., None, :, :], choice[..., None], axis=-2)                  # (down, across, 4, 4, 4, 4)
    tiles = texels.reshape(down, across, 2, 2, 4, 4, 4).transpose(0, 2, 4, 1, 3, 5, 6).reshape(down * 8, across * 8, 4)
    return tiles[:height, :width].astype(np.uint8)


def textures(pack):
    """Every image of a texpack.tpl as a float (height, width, 4) array."""
    out = []
    for d in tpl.parse_tpl(pack):
        w, h = d["width"], d["height"]
        body = pack[d["offset"]:d["offset"] + tpl.SIZE[d["format"]](w, h)]
        if d["format"] == 14:
            image = cmpr(body, w, h)
        else:
            image = np.frombuffer(tpl.decode_image(body, w, h, d["format"], d["palette"]), np.uint8).reshape(h, w, 4)
        out.append(image.astype(np.float64))
    return out


class Scene:
    """Everything to draw for one map: models, where they stand, and the textures."""

    def __init__(self, folder):
        raw = gci.game_file(f"zmap/{folder}/map.cmp")
        if raw is None:
            raise ArtError(f"the game files hold no map called {folder}")
        files = dispos.pack_files(tpl.lz10(raw))
        b = files["map.bin"]
        sym = maps.archive_symbols(b)
        names, ground = [], []
        for o in range(sym["mapbuilddesc"], sym["mapbuildinst"] - 31, 32):
            flags, name = struct.unpack_from(">2I", b, o + 24)
            names.append(_cstr(b, 0x20 + name) if name else None)
            ground.append(bool(flags & GROUND_FLAGS) or "wave" in (names[-1] or ""))
        self.textures = textures(files["texpack.tpl"])
        models = {}
        self.placed = []                                    # (number, model, turn in radians, anchor tile, height, layer)
        for o in range(sym["mapbuildinst"], sym["panelindex"] - 11, 12):
            x, y, turn, number, _x0, _y0, _x1, _y1, height = struct.unpack_from(">2b2B4bf", b, o)    # tile numbers are signed
            if number >= len(names) or not names[number] or names[number] + ".gs" not in files:
                continue
            if number not in models:
                models[number] = Model(files[names[number] + ".gs"])
            layer = BASE if ground[number] else next(
                (i for i, (prefixes, _) in enumerate(ON_TOP) if names[number].startswith(prefixes)), None)
            self.placed.append((number, models[number], turn * math.tau / 256, (x, y), height, layer))

    @staticmethod
    def world(turn, anchor, height, positions):
        """Model positions moved to where this object stands: its own first tile goes on tile `anchor` and it turns about the
        middle of that tile (the ground is simply the first object)."""
        out = positions.copy()
        x, z = positions[..., 0] - TILE / 2, positions[..., 2] - TILE / 2
        c, s = math.cos(turn), math.sin(turn)
        out[..., 0] = (anchor[0] + 0.5) * TILE + x * c - z * s
        out[..., 1] += height * HEIGHT_STEP
        out[..., 2] = (anchor[1] + 0.5) * TILE + x * s + z * c
        return out


class Canvas:
    def __init__(self, width, height, background):
        self.rgb = np.empty((height, width, 3))
        self.rgb[:] = background
        self.depth = np.full((height, width), -1e9)

    def triangle(self, p, depth, uv, colour, texture, alpha, mode):
        """p (3,2) pixel corners, depth (3,), uv (3,2), colour (3,4); mode 0 solid, 1 cut-out, 2 see-through."""
        h, w = self.depth.shape
        x0, y0 = p.min(0)
        x1, y1 = p.max(0)
        x0, y0 = max(int(math.floor(x0)), 0), max(int(math.floor(y0)), 0)
        x1, y1 = min(int(math.ceil(x1)), w), min(int(math.ceil(y1)), h)
        if x0 >= x1 or y0 >= y1:
            return
        (ax, ay), (bx, by), (cx, cy) = p
        area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if abs(area) < 1e-9:                                # seen edge on (a wall from above)
            return
        xs = np.arange(x0, x1) + 0.5
        ys = (np.arange(y0, y1) + 0.5)[:, None]
        w0 = ((bx - xs) * (cy - ys) - (by - ys) * (cx - xs)) / area
        w1 = ((cx - xs) * (ay - ys) - (cy - ys) * (ax - xs)) / area
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        if not inside.any():
            return
        rows, cols = np.nonzero(inside)
        l0, l1, l2 = w0[rows, cols], w1[rows, cols], w2[rows, cols]
        rows, cols = rows + y0, cols + x0
        z = l0 * depth[0] + l1 * depth[1] + l2 * depth[2]
        keep = z >= self.depth[rows, cols] - (1e-3 if mode == 2 else -1e-6)
        if not keep.any():
            return
        rows, cols, z, l0, l1, l2 = rows[keep], cols[keep], z[keep], l0[keep], l1[keep], l2[keep]
        tint = l0[:, None] * colour[0] + l1[:, None] * colour[1] + l2[:, None] * colour[2]
        if texture is not None:
            th, tw = texture.shape[:2]
            u = l0 * uv[0, 0] + l1 * uv[1, 0] + l2 * uv[2, 0]
            v = l0 * uv[0, 1] + l1 * uv[1, 1] + l2 * uv[2, 1]
            texel = texture[np.floor(v * th).astype(np.int64) % th, np.floor(u * tw).astype(np.int64) % tw]
        else:
            texel = np.full((len(z), 4), 255.0)
        rgb = texel[:, :3] * tint[:, :3] / 255.0
        cover = texel[:, 3] * tint[:, 3] / 255.0 / 255.0
        if mode == 2:
            a = (cover * alpha)[:, None]
            self.rgb[rows, cols] = rgb * a + self.rgb[rows, cols] * (1 - a)
            return
        if mode == 1:
            solid = cover >= 0.4
            rows, cols, z, rgb = rows[solid], cols[solid], z[solid], rgb[solid]
        self.rgb[rows, cols] = rgb
        self.depth[rows, cols] = z


def render(folder, per_tile=32, bounds=None, gain=1.35, progress=None):
    """(height, width, 3) uint8 picture of the map's tiles `bounds` = (x0, y0, x1, y1) inclusive (default: the whole map),
    `per_tile` pixels to a tile, north (tile y = 0) at the top."""
    x0, y0, x1, y1 = bounds or maps.load(folder).bounds()
    scene = Scene(folder)
    canvas = Canvas((x1 - x0 + 1) * per_tile, (y1 - y0 + 1) * per_tile, (35, 38, 43))
    scale = per_tile / TILE
    origin = np.array([x0 * TILE, y0 * TILE])

    def draw(mode, layer):
        for _number, model, turn, anchor, height, own_layer in scene.placed:
            if own_layer != layer:
                continue
            for material, pos, nrm, uv, clr in model.lists[mode]:
                m = model.materials[material] if material < len(model.materials) else dict(alpha=1.0, texture=None)
                texture = scene.textures[m["texture"]] if m["texture"] is not None and m["texture"] < len(scene.textures) else None
                world = scene.world(turn, anchor, height, pos)
                screen = (world[..., (0, 2)] - origin) * scale
                light = 0.80 + 0.20 * np.clip(np.abs(nrm[..., 1]), 0, 1)        # steep faces a little darker than flat ones
                colour = clr.copy()
                colour[..., :3] *= light[..., None]
                for k in range(len(pos)):
                    canvas.triangle(screen[k], world[k, :, 1], uv[k], colour[k], texture, m["alpha"], mode)

    for step, layer in enumerate((BASE, None)):
        # In the files the ground often lies several units above the tiles' own heights (all over the Ch.18 map, for one), which
        # would bury walls and chests, so it only goes underneath.
        canvas.depth[:] = -1e9
        for mode in (0, 1, 2):                              # solid first, then cut-outs, then water and the like over them
            draw(mode, layer)
            if progress:
                progress((step * 3 + mode + 1) / 6)
    for layer, (_, solidity) in enumerate(ON_TOP):
        if any(item[5] == layer for item in scene.placed):
            below = canvas.rgb.copy()
            canvas.depth[:] = -1e9                          # nothing already drawn hides this layer
            for mode in (0, 1, 2):
                draw(mode, layer)
            canvas.rgb = below + (canvas.rgb - below) * solidity
    lit = 255.0 * np.clip(canvas.rgb * gain / 255.0, 0, 1) ** 0.9        # the game lights these at run time; lift them for reading
    return lit.astype(np.uint8)


def resample(rgb, per_from, per_to, grid=True):
    """The picture drawn at `per_from` pixels to a tile, redone at `per_to`, with faint tile lines."""
    h, w = rgb.shape[0] * per_to // per_from, rgb.shape[1] * per_to // per_from

    def pick(n, limit, at):
        return np.clip(((np.arange(n) + at) * per_from / per_to).astype(np.int64), 0, limit - 1)

    if per_to == per_from:
        out = rgb.copy()
    elif per_to < per_from:                                 # shrinking: average four samples per pixel
        total = np.zeros((h, w, 3), np.uint16)
        for ay in (0.25, 0.75):
            rows = rgb[pick(h, rgb.shape[0], ay)]
            for ax in (0.25, 0.75):
                total += rows[:, pick(w, rgb.shape[1], ax)]
        out = (total // 4).astype(np.uint8)
    else:
        out = rgb[pick(h, rgb.shape[0], 0.5)][:, pick(w, rgb.shape[1], 0.5)]
    if grid and per_to >= 16:
        for line in (out[::per_to, :], out[:, ::per_to]):
            line[...] = (line.astype(np.uint16) * 3 // 4).astype(np.uint8)
    return out


def ppm(rgb):
    """The picture as a binary PPM, which Tk reads directly."""
    return b"P6\n%d %d\n255\n" % (rgb.shape[1], rgb.shape[0]) + rgb.tobytes()


def png(rgb):
    h, w = rgb.shape[:2]
    alpha = np.full((h, w, 1), 255, np.uint8)
    return tpl.Image(w, h, np.concatenate([rgb, alpha], 2).tobytes()).png()


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    Path(argv[1]).write_bytes(png(render(argv[0], int(argv[2]) if len(argv) > 2 else 24)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
