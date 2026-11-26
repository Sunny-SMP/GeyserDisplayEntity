"""Generate the glyph text renderer's data from a vanilla Java client jar.

Bedrock draws a Java text display's nametag at a fixed size, so text displays are drawn by the resource pack's own
quads instead: each character is a 16x16 texture cell on its own quad (see geyser:text_display). This script produces:

  * src/main/resources/text_glyphs.tsv - per character `codepoint, id, bold_id, advance`, and per atlas sprite
    `S, atlas, sprite, id`. The extension reads it.
  * pack/textures/gt/*.png - the glyph cells (white, alpha kept, named by their id in base 36) and the background
    colours' alpha steps (`_1`..`_63`).
  * pack/entity/text_display.entity.json, pack/models/entity/geyser_text.geo.json,
    pack/render_controllers/geyser_text.render_controllers.json, pack/animations/geyser_text.animation.json.

Glyph cell: 16x16 text px, the line's top at row 4, the bitmap pasted at column 0 with its top row at 4 + (7 - ascent).
Only bitmap and space providers of font/default.json are read (references followed); unifont and TTF are skipped.

Sprite cell: what Java's AtlasGlyphProvider draws for a sprite object component (`{"atlas": ..., "sprite": ...}`): the
whole sprite squeezed into 8x8 text px, its top 1 px above the line's (row 3), at column 0. Only the paintings atlas is
covered. The cell is SPRITE_SCALE times the glyph cells' resolution so the picture keeps its detail, and keeps its own
colours: the render controllers don't tint sprite ids (Java multiplies them by the text colour, white by default).

Usage: uv run tools/text_renderer/generate.py <client.jar> [repo root]
"""
import io, json, sys, zipfile
from pathlib import Path

from PIL import Image

# The block renderer's face mapping: Java's south face is Bedrock's north one
BEDROCK_FACE = {"north": "south", "south": "north", "east": "east", "west": "west", "up": "up", "down": "down"}
G = 8
CELL = 16
TOP = 4
MAX_ID = 2047
BG_LEVELS = 63
SPRITE_SCALE = 8
FRONT = 1.0
PAINTINGS = "assets/minecraft/textures/painting/"


def base36(n):
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    text = ""
    while True:
        n, d = divmod(n, 36)
        text = digits[d] + text
        if n == 0:
            return text


def png(image):
    """The smallest lossless PNG of an image: as is, or with a palette (alpha in tRNS) when it has 256 colours or fewer."""
    options = []
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    options.append(out.getvalue())
    colours = image.getcolors(256)
    if colours:
        palette = [c for _, c in colours]
        index = {c: i for i, c in enumerate(palette)}
        indexed = Image.new("P", image.size)
        indexed.putdata([index[px] for px in image.get_flattened_data()])
        indexed.putpalette([v for c in palette for v in c[:3]])
        out = io.BytesIO()
        alpha = bytes(c[3] for c in palette)
        indexed.save(out, "PNG", optimize=True, **({"transparency": alpha} if any(a < 255 for a in alpha) else {}))
        options.append(out.getvalue())
    return min(options, key=len)


def providers(zf, ref, seen=()):
    """The bitmap and space providers of a font file, in Java's order, following references."""
    name = ref.split(":")[-1]
    data = json.loads(zf.read(f"assets/minecraft/font/{name}.json"))
    for p in data["providers"]:
        if p.get("filter", {}).get("uniform") is True:
            continue
        if p["type"] == "reference":
            if p["id"] not in seen:
                yield from providers(zf, p["id"], seen + (p["id"],))
        elif p["type"] in ("bitmap", "space"):
            yield p


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    jar = Path(sys.argv[1])
    root = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[2]
    pack = root / "pack"
    zf = zipfile.ZipFile(jar)

    ids = {}  # cell image bytes -> id
    cells = {}  # id -> image
    glyphs = {}  # codepoint -> (id, bold_id, advance)
    drawn = {}  # codepoint -> (cell, bold cell, advance), before ids are given out

    def cell_id(image, limit=MAX_ID):
        """The id of an identical cell, or a new one; None when that would pass the limit."""
        key = image.tobytes()
        if key not in ids:
            if len(ids) >= limit + 1000:
                return None
            ids[key] = len(ids) + 1
            cells[ids[key]] = image
        return ids[key]

    skipped = 0
    for p in providers(zf, "minecraft:default"):
        if p["type"] == "space":
            for ch, adv in p["advances"].items():
                if ord(ch) not in drawn:
                    empty = Image.new("RGBA", (CELL, CELL))
                    drawn[ord(ch)] = (empty, empty, adv)
            continue
        sheet = Image.open(io.BytesIO(zf.read("assets/minecraft/textures/" + p["file"].split(":")[-1]))).convert("RGBA")
        rows = p["chars"]
        cw, ch = sheet.width // len(rows[0]), sheet.height // len(rows)
        height, ascent = p.get("height", 8), p["ascent"]
        scale = height / ch
        for r, row in enumerate(rows):
            for c, char in enumerate(row):
                cp = ord(char)
                if cp == 0 or cp in drawn:
                    continue
                src = sheet.crop((c * cw, r * ch, (c + 1) * cw, (r + 1) * ch))
                alpha = src.getchannel("A")
                columns = [x for x in range(cw) if any(alpha.getpixel((x, y)) for y in range(ch))]
                width = columns[-1] + 1 if columns else 0
                advance = int(0.5 + width * scale) + 1
                white = Image.new("RGBA", src.size, (255, 255, 255, 0))
                white.putalpha(alpha.point(lambda a: 255 if a else 0))
                if scale != 1:
                    white = white.resize((round(cw * scale), round(ch * scale)), Image.NEAREST)
                top = TOP + (7 - ascent)
                if white.width > CELL or top < 0 or top + white.height > CELL:
                    # The bitmap is only as wide as its glyph; crop the blank right side before giving up
                    bbox = white.getchannel("A").getbbox()
                    if bbox is None or bbox[2] > CELL or top < 0 or top + bbox[3] > CELL:
                        skipped += 1
                        continue
                    white = white.crop((0, 0, min(white.width, CELL), white.height))
                cell = Image.new("RGBA", (CELL, CELL))
                cell.paste(white, (0, top))
                bold = Image.new("RGBA", (CELL, CELL))
                bold.alpha_composite(cell)
                bold.alpha_composite(cell, (1, 0))
                drawn[cp] = (cell, bold, advance)

    # Only the characters likely to be used get ids: Latin (below U+0250) and punctuation (U+2000..U+21FF) 
    # a baked bold variant, Greek and Cyrillic (U+0370..U+052F) and the rest of the symbols (to U+2BFF) regular only (bold_id = id). The Java side maps any
    # other character to '?'
    for cp, (cell, bold, advance) in sorted(drawn.items()):
        full = cp < 0x250 or 0x2000 <= cp < 0x2200
        if not full and not (0x370 <= cp < 0x530 or 0x2200 <= cp < 0x2C00):
            continue
        regular = cell_id(cell)
        glyphs[cp] = (regular, cell_id(bold) if full else regular, advance)
    first_sprite = len(cells) + 1
    sprites = {}  # (atlas, sprite) -> id
    for name in sorted(n for n in zf.namelist() if n.startswith(PAINTINGS) and n.endswith(".png")):
        image = Image.open(io.BytesIO(zf.read(name))).convert("RGBA")
        k = SPRITE_SCALE
        cell = Image.new("RGBA", (CELL * k, CELL * k))
        cell.paste(image.resize((8 * k, 8 * k), Image.NEAREST), (0, (TOP - 1) * k))
        sprites[("minecraft:paintings", "minecraft:" + name[len(PAINTINGS):-4])] = cell_id(cell)
    count = len(cells)
    if count > MAX_ID:
        raise SystemExit(f"{count} glyph cells, ids stop at {MAX_ID}")

    textures = pack / "textures/gt"
    textures.mkdir(parents=True, exist_ok=True)
    for old in textures.glob("*.png"):
        old.unlink()
    for i, image in cells.items():
        (textures / f"{base36(i)}.png").write_bytes(png(image))
    # Background: a white cell per alpha step, since a render controller can tint a texture but not change its alpha
    for level in range(1, BG_LEVELS + 1):
        image = Image.new("RGBA", (CELL, CELL), (255, 255, 255, round(level * 255 / BG_LEVELS)))
        (textures / f"_{level}.png").write_bytes(png(image))

    tsv = root / "src/main/resources/text_glyphs.tsv"
    lines = [
        "# Generated by tools/text_renderer/generate.py from the vanilla client's font/default.json. Do not edit.",
        f"# {len(glyphs)} characters, glyph ids 1..{count} (a texture each in pack/textures/gt, base 36).",
        "# codepoint\tid\tbold_id\tadvance (text px, without bold's extra 1)",
        f"# S\tatlas\tsprite\tid: {len(sprites)} sprites, ids {first_sprite}..{count}, drawn untinted",
    ]
    lines += [f"{cp}\t{a}\t{b}\t{adv}" for cp, (a, b, adv) in sorted(glyphs.items())]
    lines += [f"S\t{atlas}\t{sprite}\t{i}" for (atlas, sprite), i in sorted(sprites.items())]
    tsv.write_text("\n".join(lines) + "\n")

    write_pack(pack, count, first_sprite)
    print(f"characters: {len(glyphs)}, sprites: {len(sprites)}, glyph cells: {count}, skipped (do not fit): {skipped}")


def write_pack(pack, count, first_sprite):
    p = lambda name: f"q.property('geyser:{name}')"
    flags = p("x_f")
    # Quads: name -> geometry suffix. Each controller draws one texture, so each quad is its own geometry
    quads = [f"glyph_{i}" for i in range(G)] + [f"shadow_{i}" for i in range(G)] + ["bg"]

    geometries = []
    for quad in quads:
        geometries.append({
            "description": {"identifier": f"geometry.geyser_text_{quad}", "texture_width": 16, "texture_height": 16,
                            "visible_bounds_width": 128, "visible_bounds_height": 128, "visible_bounds_offset": [0, 0, 0]},
            "bones": [
                {"name": "text_billboard", "pivot": [0, 0, 0]},
                {"name": "text_left", "parent": "text_billboard", "pivot": [0, 0, 0]},
                {"name": "text_scale", "parent": "text_left", "pivot": [0, 0, 0]},
                {"name": "text_right", "parent": "text_scale", "pivot": [0, 0, 0]},
                {"name": quad, "parent": "text_right", "pivot": [0, 0, 0], "cubes": [
                    {"origin": [-8, -8, 0], "size": [16, 16, 0],
                     "uv": {BEDROCK_FACE["south"]: {"uv": [0, 0], "uv_size": [16, 16]}}}]},
            ],
        })
    (pack / "models/entity/geyser_text.geo.json").write_text(json.dumps(
        {"format_version": "1.12.0", "minecraft:geometry": geometries}, indent="\t"))

    channel = lambda value, n: (f"math.floor({value} / 65536)" if n == 0 else
                                f"math.mod(math.floor({value} / 256), 256)" if n == 1 else f"math.mod({value}, 256)")
    unlit_expr = f"math.mod(math.floor({flags} / 4), 2)"
    shadowed = f"math.mod({flags}, 2) == 1"
    bg_alpha = f"math.mod(math.floor({flags} / 256), 256)"
    glyph_id = lambda i: f"math.mod({p(f'g{i}')}, 2048)"

    def overlay(value, shadow, glyph=None):
        # White glyph pixels take the colour in full (overlay alpha 1); the texture's own alpha is kept.
        # A shadow is the colour * 0.25 per channel, rounded down. A sprite keeps its own colours (overlay alpha 0),
        # but its shadow is a silhouette in the shadow colour
        alpha = 1.0 if shadow or glyph is None else f"{glyph} >= {first_sprite} ? 0 : 1"
        return {k: (f"math.floor({channel(value, n)} * 0.25) / 255" if shadow else f"{channel(value, n)} / 255")
                for n, k in enumerate("rgb")} | {"a": alpha}

    controllers = {}
    for quad in quads:
        for suffix, unlit in (("", False), ("_unlit", True)):
            if quad == "bg":
                texture = f"Array.bg[math.min({BG_LEVELS}, math.max(1, math.floor(({bg_alpha} + 2) / 4))) - 1]"
                material, colour = "Material.blend", overlay(p("x_bgc"), False)
            else:
                i = int(quad.split("_")[1])
                texture = f"Array.glyphs[{glyph_id(i)} - 1]"
                material, colour = "Material.cutout", overlay(p(f"c{i}"), quad.startswith("shadow"), glyph_id(i))
            controllers[f"controller.render.geyser_text_{quad}{suffix}"] = {
                "arrays": {"textures": {"Array.glyphs": [f"Texture.g{n}" for n in range(1, count + 1)],
                                        "Array.bg": [f"Texture.b{n}" for n in range(1, BG_LEVELS + 1)]}},
                "geometry": f"Geometry.{quad}",
                "materials": [{"*": material}],
                "textures": [texture],
                "overlay_color": colour,
                **({"ignore_lighting": True} if unlit else {}),
            }
    (pack / "render_controllers/geyser_text.render_controllers.json").write_text(json.dumps(
        {"format_version": "1.8.0", "render_controllers": controllers}, separators=(",", ":")))

    # Text space (x right, y down, 1 text px = 0.4 Bedrock px) to the bone's position: [0.4 X, -0.4 Y, -0.4 Z]
    ox = f"(math.mod({p('x_ln')}, 4096) - 2048)"
    oy = f"(math.floor({p('x_ln')} / 4096) - 2048)"
    bones = {
        "text_billboard": {"rotation": [
            f"math.mod(math.floor({flags} / 16), 2) == 1 ? -q.camera_rotation(0) : 0",
            f"math.mod(math.floor({flags} / 8), 2) == 1 ? q.camera_rotation(1) - 180 : 0",
            0,
        ]},
        "text_left": {"position": [p("t_x"), p("t_y"), p("t_z")], "rotation": [p("r_x"), p("r_y"), p("r_z")]},
        "text_scale": {"scale": [p("s_x"), p("s_y"), p("s_z")]},
        "text_right": {"rotation": [p("b_rrx"), p("b_rry"), p("b_rrz")]},
    }
    for i in range(G):
        gx = f"math.floor({p(f'g{i}')} / 2048)"
        # Glyphs sit FRONT text px before the display's plane, so text drawn on a surface (a painting sprite on an
        # item display's canvas) wins the depth test as it does on Java, instead of z-fighting with it. The shadow
        # stays a quarter px behind its glyph
        for name, shift, z in ((f"glyph_{i}", 0, FRONT), (f"shadow_{i}", 1, FRONT - 0.25)):
            bones[name] = {
                "position": [f"0.4 * ({ox} + {gx} + {8 + shift})", f"-0.4 * ({oy} + {4 + shift})", -0.4 * z],
                "scale": [0.4, 0.4, 1],
            }
    bt = f"math.mod(math.floor({flags} / 65536), 16)"
    bh = f"math.mod(math.floor({flags} / 1048576), 16)"
    bx = f"(math.mod({p('x_bg')}, 4096) - 2048)"
    bw = f"math.floor({p('x_bg')} / 4096)"
    bones["bg"] = {
        "position": [f"0.4 * ({ox} + {bx} + {bw} / 2)", f"-0.4 * ({oy} - {bt} + {bh} / 2)", 0.2],
        "scale": [f"0.4 * {bw} / 16", f"0.4 * {bh} / 16", 1],
    }
    (pack / "animations/geyser_text.animation.json").write_text(json.dumps(
        {"format_version": "1.8.0", "animations": {"animation.geyser_text": {"loop": True, "bones": bones}}}, indent="\t"))

    def condition(quad, lit):
        if quad == "bg":
            extra = f"{bg_alpha} > 0"
        else:
            extra = f"{glyph_id(int(quad.split('_')[1]))} > 0"
            if quad.startswith("shadow"):
                extra += f" && {shadowed}"
        return f"{extra} && {unlit_expr} == {lit}"

    entity = {"format_version": "1.10.0", "minecraft:client_entity": {"description": {
        "identifier": "geyser:text_display", "min_engine_version": "1.8.0",
        "materials": {"cutout": "entity_alphatest", "blend": "entity_alphablend"},
        "textures": {**{f"g{n}": f"textures/gt/{base36(n)}" for n in range(1, count + 1)},
                     **{f"b{n}": f"textures/gt/_{n}" for n in range(1, BG_LEVELS + 1)}},
        "geometry": {quad: f"geometry.geyser_text_{quad}" for quad in quads},
        "animations": {"text": "animation.geyser_text"},
        "scripts": {"animate": ["text"]},
        # Drawn back to front is not needed: the quads sit at different depths
        "render_controllers": [{f"controller.render.geyser_text_{quad}{suffix}": condition(quad, lit)}
                               for quad in quads for suffix, lit in (("", 0), ("_unlit", 1))],
        "enable_attachables": False,
    }}}
    (pack / "entity/text_display.entity.json").write_text(json.dumps(entity, indent=4))


if __name__ == "__main__":
    main()
