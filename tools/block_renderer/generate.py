"""Generate the block renderer's data from a vanilla Java client jar.

Bedrock has no entity that draws an arbitrary block scaled and rotated freely, so block displays (and item displays of
block items) are drawn by the resource pack's own cube: one geometry per face, each textured from a list of the
vanilla block textures and cut down to the block's box. This script produces:

  * src/main/resources/block_render.tsv - per block, its blockstate rules leading to a shape (box + face textures),
    and per block item the shape of its item model. The extension reads it at startup.
  * pack/textures/gd/*.png - pages of block and sprite textures (first animation frame, biome tint baked in), named by
    their number in base 36. A face's texture is page * 64 + cell (see tools/atlas.py).
  * pack/entity, pack/models/entity, pack/render_controllers, pack/animations - the files that list those pages.

Only one box per model is used: the biggest element. Blocks made of several boxes (stairs, connected fences, ...)
show their main box. Multipart blocks whose other parts lie flat on a face of that box (the books of a chiseled
bookshelf, the lines of redstone wire) get that face composited per blockstate into one texture. When a block has too
many states for that, a face the main box leaves empty takes the texture of the first part drawn on it instead.

Usage: uv run tools/block_renderer/generate.py <client.jar> [repo root]
"""
import colorsys, hashlib, io, itertools, json, math, shutil, sys, zipfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas import CELL_UV, CELLS, GRID, base36, cell_uv, pages, png

FACES = ["north", "south", "east", "west", "up", "down"]
NORMALS = {"north": (0, 0, -1), "south": (0, 0, 1), "east": (1, 0, 0), "west": (-1, 0, 0), "up": (0, 1, 0), "down": (0, -1, 0)}
DIRECTION = {v: k for k, v in NORMALS.items()}
# The axis a face's plane is normal to, and whether the face sits on the box's low side (from) or high side (to)
FACE_AXIS = {"north": 2, "south": 2, "east": 0, "west": 0, "up": 1, "down": 1}
LOW_SIDE = {"north", "west", "down"}
# How far apart (pixels) two faces may be and still count as one plane; models offset overlays slightly against z-fighting
COPLANAR = 0.05
# Most blockstates a multipart block may have for its faces to be composited per state
MAX_COMPOSITE_STATES = 1024

# Which Bedrock geometry face shows each Java face. The pack's bone space has Z flipped against Java's world axes, so
# north and south swap. X isn't flipped, but Bedrock names the sides of a model as seen by an entity facing north: its
# east face is the one towards negative X, so east and west swap too.
BEDROCK_FACE = {"north": "south", "south": "north", "east": "west", "west": "east", "up": "up", "down": "down"}
SHORT = {"north": "n", "south": "s", "east": "e", "west": "w", "up": "u", "down": "d"}

# Default biome colours for tinted faces (plains), as Java's BlockColors would use outside a world
GRASS, FOLIAGE = (0x91, 0xBD, 0x59), (0x77, 0xAB, 0x2F)
TINTS = {
    **{b: GRASS for b in ("grass_block", "short_grass", "tall_grass", "fern", "large_fern", "potted_fern", "sugar_cane", "bush")},
    "birch_leaves": (0x80, 0xA7, 0x55), "spruce_leaves": (0x61, 0x99, 0x61), "lily_pad": (0x20, 0x80, 0x30),
    "water": (0x3F, 0x76, 0xE4), "water_cauldron": (0x3F, 0x76, 0xE4),
}


class Assets:
    def __init__(self, jar):
        self.zip = zipfile.ZipFile(jar)
        self.names = set(self.zip.namelist())
        self.model_cache = {}

    def json(self, path):
        return json.loads(self.zip.read(path))

    @staticmethod
    def location(ref, kind):
        ns, _, path = ref.partition(":") if ":" in ref else ("minecraft", "", ref)
        return f"assets/{ns}/{kind}/{path}"

    def model(self, ref):
        """Resolved (textures, elements) of a model, following parents."""
        ref = ref if ":" in ref else "minecraft:" + ref
        if ref in self.model_cache:
            return self.model_cache[ref]
        path = self.location(ref, "models") + ".json"
        if path not in self.names:
            self.model_cache[ref] = ({}, None)
            return self.model_cache[ref]
        data = self.json(path)
        textures, elements = ({}, None)
        if "parent" in data and not data["parent"].startswith("builtin/"):
            textures, elements = self.model(data["parent"])
            textures = dict(textures)
        textures.update(data.get("textures", {}))
        if "elements" in data:
            elements = data["elements"]
        self.model_cache[ref] = (textures, elements)
        return self.model_cache[ref]


# Java's item display contexts, as ItemDisplayContext names them, in the order the sprite lines list them
CONTEXTS = ["thirdperson_lefthand", "thirdperson_righthand", "firstperson_lefthand", "firstperson_righthand",
            "head", "gui", "ground", "fixed"]


def display(assets, ref):
    """A model's display transforms per context, children overriding their parents' per context."""
    ref = ref if ":" in ref else "minecraft:" + ref
    path = assets.location(ref, "models") + ".json"
    if path not in assets.names:
        return {}
    data = assets.json(path)
    result = display(assets, data["parent"]) if "parent" in data and not data["parent"].startswith("builtin/") else {}
    result.update(data.get("display", {}))
    return result


def transform_text(transform):
    """A display transform as tx,ty,tz,rx,ry,rz,scale (pixels, degrees); the scale is the X one."""
    t = transform.get("translation", [0, 0, 0])
    r = transform.get("rotation", [0, 0, 0])
    sc = transform.get("scale", [1, 1, 1])
    return ",".join(str(round(v, 4)) for v in list(t) + list(r) + [sc[0]])


def flat_item(assets, ref):
    """Whether a model is a plain sprite: built from item/generated (handheld tools are too) with only layer0."""
    ref = ref if ":" in ref else "minecraft:" + ref
    seen = 0
    while ref and seen < 16:
        if ref.split(":")[-1] == "item/generated":
            return True
        path = assets.location(ref, "models") + ".json"
        if path not in assets.names:
            return False
        data = assets.json(path)
        if "elements" in data:
            return False
        parent = data.get("parent")
        ref = None if parent is None else (parent if ":" in parent else "minecraft:" + parent)
        seen += 1
    return False


def resolve_texture(textures, ref, depth=0):
    # Since 1.21.11 a texture can also be {"sprite": ..., "force_translucent": ...}
    sprite = lambda r: r.get("sprite", "") if isinstance(r, dict) else r
    ref = sprite(ref)
    while ref.startswith("#") and depth < 16:
        ref = sprite(textures.get(ref[1:], ""))
        depth += 1
    return None if not ref or ref.startswith("#") else (ref if ":" in ref else "minecraft:" + ref)


def default_uv(element, name):
    """Java's default UV of an element face, [u1, v1, u2, v2] in pixels: where the face sits in its 16x16 texture."""
    (x1, y1, z1), (x2, y2, z2) = element["from"], element["to"]
    return {
        "north": (16 - x2, 16 - y2, 16 - x1, 16 - y1),
        "south": (x1, 16 - y2, x2, 16 - y1),
        "east": (16 - z2, 16 - y2, 16 - z1, 16 - y1),
        "west": (z1, 16 - y2, z2, 16 - y1),
        "up": (x1, z1, x2, z2),
        "down": (x1, 16 - z2, x2, 16 - z1),
    }[name]


def face_plane(element, name):
    return (element["from"] if name in LOW_SIDE else element["to"])[FACE_AXIS[name]]


def turned(element, rot):
    """An element's box turned by a blockstate rotation, as {"from", "to"} in pixels."""
    corners = [apply(rot, (cx - 8, cy - 8, cz - 8)) for cx in (element["from"][0], element["to"][0])
               for cy in (element["from"][1], element["to"][1]) for cz in (element["from"][2], element["to"][2])]
    return {"from": [min(c[i] for c in corners) + 8 for i in range(3)],
            "to": [max(c[i] for c in corners) + 8 for i in range(3)]}


def unrotated(element):
    rotation = element.get("rotation")
    return not rotation or rotation.get("angle", 0) == 0


def main_element(elements):
    def size(e):
        d = [abs(t - f) for f, t in zip(e["from"], e["to"])]
        return (d[0] * d[1] * d[2], d[0] * d[1] + d[1] * d[2] + d[0] * d[2])
    return max(elements, key=size)


def rotation_matrix(x, y):
    """Java's ModelRotation: rotateYXZ(-y, -x, 0), in exact 90 degree steps."""
    def rx(a):
        c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][(a // 90) % 4]
        return [[1, 0, 0], [0, c, -s], [0, s, c]]
    def ry(a):
        c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][(a // 90) % 4]
        return [[c, 0, s], [0, 1, 0], [-s, 0, c]]
    def mul(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return mul(ry(-y), rx(-x))


def apply(m, v):
    return tuple(sum(m[i][k] * v[k] for k in range(3)) for i in range(3))


class Generator:
    def __init__(self, assets):
        self.assets = assets
        self.textures = {}      # (texture, tint) -> index
        self.translucent = set()
        self.shapes = {}        # shape tuple -> index
        self.images = {}        # index -> PIL image
        self.by_digest = {}     # (size, sha256 of pixels) -> first index with those pixels

    def image(self, name, tint):
        """A block texture as Java samples it (first animation frame, tint baked in), or None if it doesn't exist."""
        path = self.assets.location(name, "textures") + ".png"
        if path not in self.assets.names:
            return None
        image = Image.open(io.BytesIO(self.assets.zip.read(path))).convert("RGBA")
        if image.height > image.width:  # animated strip: first frame
            image = image.crop((0, 0, image.width, image.width))
        if tint:
            pixels = image.load()
            for px in range(image.width):
                for py in range(image.height):
                    r, g, b, a = pixels[px, py]
                    pixels[px, py] = (r * tint[0] // 255, g * tint[1] // 255, b * tint[2] // 255, a)
        return image

    def add(self, key, image):
        index = len(self.textures)
        self.textures[key] = index
        self.images[index] = image
        self.by_digest.setdefault((image.size, hashlib.sha256(image.tobytes()).hexdigest()), index)
        alphas = {a for _, _, _, a in image.get_flattened_data()}
        if any(0 < a < 255 for a in alphas):
            self.translucent.add(index)
        return index

    def texture(self, name, tint):
        key = (name, tint)
        if key in self.textures:
            return self.textures[key]
        image = self.image(name, tint)
        return -1 if image is None else self.add(key, image)

    def composite(self, image):
        """Index of a made texture (composite or crop); one identical to a texture already in the pack reuses it."""
        digest = (image.size, hashlib.sha256(image.tobytes()).hexdigest())
        if digest in self.by_digest:
            return self.by_digest[digest]
        return self.add(("made",) + digest, image)

    def sprite(self, texture):
        """
        A flat item: Java extrudes the sprite one pixel thick around z = 8, the south face showing it as is and the
        north face mirrored. The edges are left out.
        """
        front = self.texture(texture, None)
        if front < 0:
            return None
        image = self.images[front]
        if image.width != image.height:
            return None
        back = self.composite(image.transpose(Image.FLIP_LEFT_RIGHT))
        flags = 1 if front in self.translucent else 0
        faces = {"north": back, "south": front, "east": -1, "west": -1, "up": -1, "down": -1}
        key = (0.0, 0.0, 7.5, 16.0, 16.0, 8.5) + tuple(faces[f] for f in FACES) + (flags,)
        return self.shapes.setdefault(key, len(self.shapes))

    def crop(self, index, rect):
        """
        A texture cut down to the part a face of the box shows (its default UV, in pixels). Bedrock's uv_anim only
        works with materials that define USE_UV_ANIM, which the entity materials don't, so every face is drawn with
        a whole texture and the cut is baked in here.
        """
        if rect == (0, 0, 16, 16):
            return index
        image = self.images[index]
        px = image.width / 16
        lo = [min(max(math.floor(round(v * px, 3)), 0), image.width - 1) for v in rect[:2]]
        hi = [min(max(math.ceil(round(v * px, 3)), 1), image.width) for v in rect[2:]]
        hi = [max(h, l + 1) for l, h in zip(lo, hi)]
        if lo == [0, 0] and hi == [image.width, image.height]:
            return index
        return self.composite(image.crop((lo[0], lo[1], hi[0], hi[1])))

    def bake_crops(self):
        """Replaces each shape's face textures with the part of them its box shows, as Java's default UVs pick it."""
        # Shapes that differed only in uncropped textures can bake to the same key; keep each index so rules stay valid
        baked = [None] * len(self.shapes)
        for key, index in self.shapes.items():
            box = {"from": list(key[0:3]), "to": list(key[3:6])}
            faces = []
            for face, texture in zip(FACES, key[6:12]):
                if texture >= 0:
                    rect = tuple(min(max(v, 0), 16) for v in default_uv(box, face))
                    texture = self.crop(texture, rect)
                faces.append(texture)
            flags = 1 if any(t in self.translucent for t in faces if t >= 0) else 0
            baked[index] = key[:6] + tuple(faces) + (flags,)
        self.baked = baked

    def pack_pages(self):
        """
        Packs the textures the baked shapes use into pages, and points the shapes at their page and cell. A texture only
        its crops are used of isn't packed.
        """
        used = {texture for key in self.baked for texture in key[6:12] if texture >= 0}
        by_size = {}
        for index in sorted(used, key=lambda index: colour_order(self.images[index]) + (index,)):
            image = self.images[index]
            # Enlarging a texture evenly draws the same, and lets sizes share pages
            image = image.resize((cell_size(image.width), cell_size(image.height)), Image.Resampling.NEAREST)
            by_size.setdefault(image.size, {}).setdefault(image.tobytes(), (image, []))[1].append(index)
        self.pages = []
        where = {-1: -1}
        for size in sorted(by_size, key=lambda size: (-len(by_size[size]), size)):
            cells = list(by_size[size].values())
            for i, (_, indices) in enumerate(cells):
                for index in indices:
                    where[index] = len(self.pages) * CELLS + i
            self.pages += pages([image for image, _ in cells])
        self.baked = [key[:6] + tuple(where[texture] for texture in key[6:12]) + key[12:] for key in self.baked]
        self.used = len(used)

    def layers(self, model_ref, owner, rot, world_face, plane, uvlock=False):
        """
        The textured faces of a model, turned by `rot`, that face `world_face` and lie on `plane`: (texture, tint, uv,
        rotation, where the face sits in its texture). Like the main box, a turned face keeps its texture unturned at
        the default UV of its new position; with uvlock its texture is also read from there.
        """
        textures, elements = self.assets.model(model_ref)
        found = []
        for element in elements or []:
            if not unrotated(element):
                continue
            box = turned(element, rot)
            for name, face in element.get("faces", {}).items():
                if DIRECTION[apply(rot, NORMALS[name])] != world_face or abs(face_plane(box, world_face) - plane) > COPLANAR:
                    continue
                texture = resolve_texture(textures, face.get("texture", ""))
                if texture is None:
                    continue
                tint = TINTS.get(owner, FOLIAGE) if "tintindex" in face else None
                dest = default_uv(box, world_face)
                if dest[2] - dest[0] <= 0 or dest[3] - dest[1] <= 0:
                    continue
                uv = dest if uvlock else face.get("uv", default_uv(element, name))
                found.append((texture, tint, uv, 0 if uvlock else face.get("rotation", 0), dest))
        return found

    def paint(self, layers):
        """Draws face layers into one 16x16-pixel face texture, each where it sits in its texture, in order."""
        images = [(self.image(texture, tint), uv, rotation, dest) for texture, tint, uv, rotation, dest in layers]
        images = [layer for layer in images if layer[0] is not None]
        if not images:
            return None
        res = max(image.width for image, *_ in images) // 16 or 1
        canvas = Image.new("RGBA", (16 * res, 16 * res))
        for image, (u1, v1, u2, v2), rotation, dest in images:
            px = image.width / 16
            crop = image.crop((round(min(u1, u2) * px), round(min(v1, v2) * px),
                               round(max(u1, u2) * px), round(max(v1, v2) * px)))
            if crop.width == 0 or crop.height == 0:
                continue
            if u1 > u2:
                crop = crop.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            if v1 > v2:
                crop = crop.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            if rotation:  # Java turns the face's texture clockwise
                crop = crop.rotate(-rotation, expand=True)
            box = [min(max(round(v * res), 0), 16 * res) for v in dest]
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            crop = crop.resize((box[2] - box[0], box[3] - box[1]), Image.Resampling.NEAREST)
            canvas.alpha_composite(crop, (box[0], box[1]))
        return canvas

    def drawn_on(self, model_ref, owner, rot, other_ref, other_rot, face, uvlock=False):
        """
        The faces of another part that draw on one face of this model's main box: all of those lying on its plane when
        the box has no face there, else only those lying inside it (decals). Parts that reach past the box (the arms
        of walls and chorus plants) would change little and cost a texture per state.
        """
        textures, elements = self.assets.model(model_ref)
        if not elements:
            return []
        element = main_element(elements)
        box = turned(element, rot)
        layers = self.layers(other_ref, owner, other_rot, face, face_plane(box, face), uvlock)
        empty = not any(DIRECTION[apply(rot, NORMALS[name])] == face and resolve_texture(textures, f.get("texture", ""))
                        for name, f in element.get("faces", {}).items())
        if empty:
            return layers
        u1, v1, u2, v2 = default_uv(box, face)
        return [layer for layer in layers if layer[4][0] >= u1 - COPLANAR and layer[4][1] >= v1 - COPLANAR
                and layer[4][2] <= u2 + COPLANAR and layer[4][3] <= v2 + COPLANAR]

    def overlays(self, model_ref, x, y, other, owner):
        """Whether another part, as (model, x, y, uvlock), draws on a face of this part's main box."""
        rot, other_rot = rotation_matrix(x, y), rotation_matrix(other[1], other[2])
        return any(self.drawn_on(model_ref, owner, rot, other[0], other_rot, face) for face in FACES)

    def shape(self, model_ref, owner, x=0, y=0, overlays=(), fill=(), uvlock=False):
        """
        The box and face textures of a model's main element, turned by x and y. `overlays` are other parts drawn with
        it, as (model, x, y, uvlock): the faces they draw on are composited. `fill` are parts whose texture a face the
        box leaves empty takes.
        """
        textures, elements = self.assets.model(model_ref)
        if not elements:
            return None
        element = main_element(elements)
        rot = rotation_matrix(x, y)
        box = turned(element, rot)
        lo, hi = box["from"], box["to"]
        faces = {f: -1 for f in FACES}
        flags = 0
        for name, face in element.get("faces", {}).items():
            texture = resolve_texture(textures, face.get("texture", ""))
            if texture is None:
                continue
            tint = TINTS.get(owner, FOLIAGE) if "tintindex" in face else None
            index = self.texture(texture, tint)
            if index < 0:
                continue
            faces[DIRECTION[apply(rot, NORMALS[name])]] = index
            if index in self.translucent:
                flags |= 1
        for face in FACES:
            plane = face_plane(box, face)
            if overlays:
                extra = [layer for ref, ox, oy, lock in overlays
                         for layer in self.drawn_on(model_ref, owner, rot, ref, rotation_matrix(ox, oy), face, lock)]
                if extra:
                    own = [layer for layer in self.layers(model_ref, owner, rot, face, plane, uvlock)
                           if layer[4] == default_uv(box, face)]
                    image = self.paint(own[:1] + extra)
                    if image is not None:
                        faces[face] = self.composite(image)
                        if faces[face] in self.translucent:
                            flags |= 1
            elif fill and faces[face] < 0:
                for ref, ox, oy, lock in fill:
                    layers = self.drawn_on(model_ref, owner, rot, ref, rotation_matrix(ox, oy), face, lock)
                    if layers and (index := self.texture(layers[0][0], layers[0][1])) >= 0:
                        faces[face] = index
                        if index in self.translucent:
                            flags |= 1
                        break
        if all(i < 0 for i in faces.values()):
            return None
        key = tuple(round(v, 4) for v in lo + hi) + tuple(faces[f] for f in FACES) + (flags,)
        return self.shapes.setdefault(key, len(self.shapes))


def cell_size(size):
    """The size of the cells a texture of this width or height goes in: a multiple of it, so its pixels stay even."""
    return next((cell for cell in (16, 12, 14, 10) if cell % size == 0), size)


def colour_order(image):
    """Sorts textures by hue, greys apart, so each page holds few colours and compresses better."""
    visible = [px for px in image.get_flattened_data() if px[3]] or [(0, 0, 0, 0)]
    hue, saturation, value = colorsys.rgb_to_hsv(*(sum(px[i] for px in visible) / len(visible) / 255 for i in range(3)))
    return saturation >= 0.15, round(hue * 24), value


def alternatives(when):
    """Multipart 'when' as a list of alternatives, each {property: allowed values}; all of one must hold."""
    if not when:
        return [{}]
    if "OR" in when or "or" in when:
        return [alt for w in when.get("OR", when.get("or")) for alt in alternatives(w)]
    if "AND" in when or "and" in when:
        merged = {}
        for w in when.get("AND", when.get("and")):
            merged.update(w)
        return alternatives(merged)
    return [{k: str(v).split("|") for k, v in when.items()}]


def implies(alts, others):
    """Whether every state matching `alts` also matches `others`."""
    return all(any(all(k in alt and set(alt[k]) <= set(vs) for k, vs in other.items()) for other in others)
               for alt in alts)


def matches(alts, state):
    return any(all(state.get(k) in values for k, values in alt.items()) for alt in alts)


def part(apply_):
    return apply_["model"], apply_.get("x", 0), apply_.get("y", 0), apply_.get("uvlock", False)


def multipart(gen, block, owner, parts):
    """Rule lines of a multipart block: per part its main box, preceded by per-state composites where needed."""
    parts = [(p["apply"][0] if isinstance(p["apply"], list) else p["apply"], p.get("when")) for p in parts]
    lines = []
    for i, (apply_, when) in enumerate(parts):
        x, y = apply_.get("x", 0), apply_.get("y", 0)
        # The extension draws the first part that matches, so a part whose states all match an earlier one is never drawn
        reachable = not any(implies(alternatives(when), alternatives(earlier)) for _, earlier in parts[:i])
        others = [(other, other_when) for j, (other, other_when) in enumerate(parts)
                  if j != i and gen.overlays(apply_["model"], x, y, part(other), owner)] if reachable else []
        fill = ()
        if others:
            values = {}
            for alt in alternatives(when) + [alt for _, w in others for alt in alternatives(w)]:
                for k, vs in alt.items():
                    values.setdefault(k, set()).update(vs)
            keys = sorted(values)
            count = 1
            for k in keys:
                count *= len(values[k])
            if count <= MAX_COMPOSITE_STATES:
                own = alternatives(when)
                for combo in itertools.product(*(sorted(values[k]) for k in keys)):
                    state = dict(zip(keys, combo))
                    if not matches(own, state):
                        continue
                    active = [part(other) for other, w in others if matches(alternatives(w), state)]
                    if not active:
                        continue
                    shape = gen.shape(apply_["model"], owner, x, y, overlays=active, uvlock=apply_.get("uvlock", False))
                    if shape is not None:
                        lines.append(f"part\t{block}\t{','.join(f'{k}={v}' for k, v in state.items())}\t{shape}")
            else:
                fill = [part(other) for other, _ in others]
        shape = gen.shape(apply_["model"], owner, x, y, fill=fill)
        if shape is not None:
            lines.append(f"part\t{block}\t{condition(when)}\t{shape}")
    return lines


def condition(when):
    """Multipart 'when' as alternatives separated by '||', each a comma list of prop=v1|v2 (all must hold)."""
    if not when:
        return "*"
    if "OR" in when or "or" in when:
        return "||".join(condition(w) for w in when.get("OR", when.get("or")))
    if "AND" in when or "and" in when:
        merged = {}
        for w in when.get("AND", when.get("and")):
            merged.update(w)
        return condition(merged)
    return ",".join(f"{k}={v}" for k, v in when.items())


def main():
    jar = sys.argv[1]
    root = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[2]
    assets = Assets(jar)
    gen = Generator(assets)

    # Sanity checks on the rotation convention: a furnace facing east shows its front east,
    # an x-axis log shows its ends east and west
    furnace = gen.assets.model("minecraft:block/furnace")[1][0]["faces"]
    assert DIRECTION[apply(rotation_matrix(0, 90), NORMALS["north"])] == "east", "furnace y=90"
    assert DIRECTION[apply(rotation_matrix(90, 90), NORMALS["up"])] in ("east", "west"), "log x=90 y=90"

    lines, missing = [], []
    blockstates = sorted(n for n in assets.names if n.startswith("assets/minecraft/blockstates/") and n.endswith(".json"))
    for path in blockstates:
        block = "minecraft:" + path.rsplit("/", 1)[1][:-5]
        owner = block.split(":")[1]
        data = assets.json(path)
        found = False
        if "variants" in data:
            for key, apply_ in data["variants"].items():
                apply_ = apply_[0] if isinstance(apply_, list) else apply_
                shape = gen.shape(apply_["model"], owner, apply_.get("x", 0), apply_.get("y", 0))
                if shape is not None:
                    lines.append(f"variant\t{block}\t{key}\t{shape}")
                    found = True
        part_lines = multipart(gen, block, owner, data.get("multipart", []))
        if part_lines:
            lines += part_lines
            found = True
        if not found:
            missing.append(block)

    items = 0
    sprites = 0
    for path in sorted(n for n in assets.names if n.startswith("assets/minecraft/items/") and n.endswith(".json")):
        model = assets.json(path).get("model", {})
        if model.get("type") not in ("minecraft:model", "model"):
            continue
        item = "minecraft:" + path.rsplit("/", 1)[1][:-5]
        # Flat items with one untinted layer: a sprite box, with the model's display transforms
        if not model.get("tints") and flat_item(assets, model["model"]):
            textures, _ = assets.model(model["model"])
            layer = resolve_texture(textures, "#layer0")
            if layer and "layer1" not in textures and (shape := gen.sprite(layer)) is not None:
                transforms = display(assets, model["model"])
                # Java's ItemTransforms: a missing left hand mirrors nothing, it reuses the right hand's transform
                for side in ("thirdperson", "firstperson"):
                    transforms.setdefault(f"{side}_lefthand", transforms.get(f"{side}_righthand", {}))
                lines.append(f"sprite\t{item}\t{shape}\t" + "\t".join(transform_text(transforms.get(c, {})) for c in CONTEXTS))
                sprites += 1
            continue
        _, elements = assets.model(model["model"])
        # Only 3D models: flat item sprites are drawn fine by the item rig already
        if not elements or model["model"].split(":")[-1].startswith("item/generated"):
            continue
        shape = gen.shape(model["model"], item.split(":")[1])
        if shape is not None:
            lines.append(f"item\t{item}\t{shape}")
            items += 1

    gen.bake_crops()
    gen.pack_pages()
    shape_lines = [f"shape\t{index}\t" + "\t".join(str(v) for v in key) for index, key in enumerate(gen.baked)]
    out = root / "src/main/resources/block_render.tsv"
    out.write_text("# Generated by tools/block_renderer/generate.py - do not edit\n"
                   "# shape: index, box from xyz, box to xyz (pixels), face textures n s e w u d (page * 64 + cell, -1 = none), flags (1 = translucent)\n"
                   "# sprite: flat item, shape, display transforms (tx,ty,tz,rx,ry,rz,scale) for " + " ".join(CONTEXTS) + "\n"
                   + "\n".join(shape_lines + lines) + "\n")

    write_pack(root / "pack", gen)
    print(f"blocks: {len(blockstates) - len(missing)} of {len(blockstates)} (no model box: {len(missing)}), "
          f"block items: {items}, sprites: {sprites}, shapes: {len(gen.shapes)}, textures: {gen.used} on {len(gen.pages)} pages")


def write_pack(pack, gen):
    shutil.rmtree(pack / "textures/geyser_display", ignore_errors=True)
    textures_dir = pack / "textures/gd"
    textures_dir.mkdir(parents=True, exist_ok=True)
    for old in textures_dir.glob("*.png"):
        old.unlink()
    for index, page in enumerate(gen.pages):
        (textures_dir / f"{base36(index)}.png").write_bytes(png(page))

    # One geometry per face and page cell: the shared bone chain and a unit cube centred on its last bone with only that
    # face, showing that cell
    geometries = []
    for face, cell in itertools.product(FACES, range(CELLS)):
        geometries.append({
            "description": {"identifier": f"geometry.geyser_block_{SHORT[face]}{cell}",
                            "texture_width": GRID * CELL_UV, "texture_height": GRID * CELL_UV,
                            "visible_bounds_width": 16, "visible_bounds_height": 16, "visible_bounds_offset": [0, 0, 0]},
            "bones": [
                {"name": "block_billboard", "pivot": [0, 0, 0]},
                {"name": "block_left", "parent": "block_billboard", "pivot": [0, 0, 0]},
                {"name": "block_scale", "parent": "block_left", "pivot": [0, 0, 0]},
                {"name": "block_right", "parent": "block_scale", "pivot": [0, 0, 0]},
                {"name": "block_shape", "parent": "block_right", "pivot": [0, 0, 0], "cubes": [
                    {"origin": [-8, -8, -8], "size": [16, 16, 16],
                     "uv": {BEDROCK_FACE[face]: cell_uv(cell)}}]},
            ],
        })
    (pack / "models/entity/geyser_block.geo.json").write_text(json.dumps(
        {"format_version": "1.12.0", "minecraft:geometry": geometries}, separators=(",", ":")))

    p = lambda name: f"q.property('geyser:{name}')"
    page_array = [f"Texture.t{i}" for i in range(len(gen.pages))]
    controllers = {}
    # Each face's texture is already cut to what its box shows (see Generator.crop), so its cell covers the whole face.
    # ignore_lighting only takes a constant, so a display with Java's brightness override (b_flags 4) draws with
    # an unlit copy of each controller
    for face in FACES:
        for suffix, unlit in (("", False), ("_unlit", True)):
            controllers[f"controller.render.geyser_block_{face}{suffix}"] = {
                "arrays": {"textures": {"Array.pages": page_array},
                           "geometries": {"Array.cells": [f"Geometry.{SHORT[face]}{cell}" for cell in range(CELLS)]},
                           "materials": {"Array.materials": ["Material.cutout", "Material.blend"]}},
                "geometry": f"Array.cells[math.mod({p('bf_' + SHORT[face])}, {CELLS})]",
                "materials": [{"*": f"Array.materials[math.mod({p('b_flags')}, 2)]"}],
                "textures": [f"Array.pages[math.floor({p('bf_' + SHORT[face])} / {CELLS})]"],
                **({"ignore_lighting": True} if unlit else {}),
            }
    (pack / "render_controllers/geyser_block.render_controllers.json").write_text(json.dumps(
        {"format_version": "1.8.0", "render_controllers": controllers}, indent="\t"))

    (pack / "animations/geyser_block.animation.json").write_text(json.dumps({
        "format_version": "1.8.0",
        "animations": {"animation.geyser_block": {"loop": True, "bones": {
            # Java's billboard (b_flags bits 8 and 16): VERTICAL (1) takes the camera's yaw, HORIZONTAL (2) its
            # pitch and CENTER (3) both, in place of the display's own. Java turns the display to
            # rotationYXZ(180 - cameraYaw, -cameraPitch, 0), which on these bones is (-pitch, yaw - 180, 0)
            "block_billboard": {"rotation": [
                f"math.floor({p('b_flags')} / 16) == 1 ? -q.camera_rotation(0) : 0",
                f"math.mod(math.floor({p('b_flags')} / 8), 2) == 1 ? q.camera_rotation(1) - 180 : 0",
                0,
            ]},
            "block_left": {"position": [p("t_x"), p("t_y"), p("t_z")], "rotation": [p("r_x"), p("r_y"), p("r_z")]},
            "block_scale": {"scale": [p("s_x"), p("s_y"), p("s_z")]},
            "block_right": {"rotation": [p("b_rrx"), p("b_rry"), p("b_rrz")]},
            "block_shape": {
                "position": [f"({p('bx1')} + {p('bx2')}) / 2", f"({p('by1')} + {p('by2')}) / 2", f"-({p('bz1')} + {p('bz2')}) / 2"],
                "scale": [f"({p('bx2')} - {p('bx1')}) / 16", f"({p('by2')} - {p('by1')}) / 16", f"({p('bz2')} - {p('bz1')}) / 16"],
            },
        }}},
    }, indent="\t"))

    block_textures = {f"t{i}": f"textures/gd/{base36(i)}" for i in range(len(gen.pages))}
    block_geometry = {f"{SHORT[face]}{cell}": f"geometry.geyser_block_{SHORT[face]}{cell}"
                      for face in FACES for cell in range(CELLS)}
    block_materials = {"cutout": "entity_alphatest", "blend": "entity_alphablend"}
    unlit = f"math.mod(math.floor({p('b_flags')} / 4), 2)"
    face_controllers = lambda extra: [
        {f"controller.render.geyser_block_{face}{suffix}": f"{extra}{p('bf_' + SHORT[face])} >= 0 && {unlit} == {lit}"}
        for face in FACES for suffix, lit in (("", 0), ("_unlit", 1))]

    block_entity = {"format_version": "1.10.0", "minecraft:client_entity": {"description": {
        "identifier": "geyser:block_display", "min_engine_version": "1.8.0",
        "materials": block_materials, "textures": block_textures, "geometry": block_geometry,
        "animations": {"block": "animation.geyser_block"},
        "scripts": {"animate": ["block"]},
        "render_controllers": face_controllers(""),
        "enable_attachables": False,
    }}}
    (pack / "entity/block_display.entity.json").write_text(json.dumps(block_entity, indent=4))

    # The item display keeps its item rig (geyser:b_mode 0) and switches to the block renderer for block items (1)
    item_path = pack / "entity/item_display.entity.json"
    item_entity = json.loads(item_path.read_text())
    d = item_entity["minecraft:client_entity"]["description"]
    rig = f"{p('b_mode')} == 0"
    d["materials"] = {"default": "armor_stand", **block_materials}
    d["textures"] = {"default": "textures/entity/armor_stand", **block_textures}
    d["geometry"] = {"default": "geometry.display", **block_geometry}
    d["animations"] = {k: v for k, v in d["animations"].items() if k in ("interpolate", "stable", "debug")}
    d["animations"]["block"] = "animation.geyser_block"
    d["scripts"]["animate"] = [
        {"interpolate": f"v.interpolating && {rig}"},
        {"stable": f"!v.interpolating && {rig}"},
        {"debug": rig},
        {"block": f"{p('b_mode')} == 1"},
    ]
    d["render_controllers"] = [{"controller.render.display": rig}] + face_controllers(f"{p('b_mode')} == 1 && ")
    item_path.write_text(json.dumps(item_entity, indent=4))


if __name__ == "__main__":
    main()
