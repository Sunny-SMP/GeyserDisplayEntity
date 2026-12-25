"""Generate the glyph text renderer's data from a vanilla Java client jar.

Bedrock draws a Java text display's nametag at a fixed size, so text displays are drawn by the resource pack's own
quads instead: each character is a 16x16 cell of a texture page (see tools/atlas.py) on its own quad (see
geyser:text_display). This script produces:

  * src/main/resources/text_glyphs.tsv - per character `codepoint, id, bold_id, advance`, and per atlas sprite
    `S, atlas, sprite, id`. The extension reads it.
  * pack/textures/gt/*.png - the pages of glyph cells (white, alpha kept; glyph id i is cell i - 1), `bg` with a cell
    per alpha step of the background colours, and the sprites the Bedrock client doesn't have.
  * pack/entity/text_display.entity.json, pack/models/entity/geyser_text.geo.json,
    pack/render_controllers/geyser_text.render_controllers.json, pack/animations/geyser_text.animation.json.

Glyph cell: 16x16 text px, the line's top at row 4, the bitmap pasted at column 0 with its top row at 4 + (7 - ascent).
Only bitmap and space providers of font/default.json are read (references followed); unifont and TTF are skipped.

Sprite: what Java's AtlasGlyphProvider draws for a sprite object component (`{"atlas": ..., "sprite": ...}`): the
whole sprite squeezed into 8x8 text px, its top 1 px above the line's (row 3 of a cell), at column 0. Only the paintings
atlas is covered. Its quad shows the whole painting, from the Bedrock client's own textures where it has the painting
(so a player's own resource pack changes it there too). Sprites keep their own colours: the render controllers don't
tint sprite ids (Java multiplies them by the text colour, white by default).

Usage: uv run tools/text_renderer/generate.py <client.jar> [repo root]
"""
import io, json, sys, zipfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas import CELL_UV, CELLS, GRID, base36, cell_uv, pages, png

# The block renderer's face mapping: Java's south face is Bedrock's north one
BEDROCK_FACE = {"north": "south", "south": "north", "east": "west", "west": "east", "up": "up", "down": "down"}
G = 8
CELL = 16
TOP = 4
MAX_ID = 2047
BG_LEVELS = 63
FRONT = 1.0
PAINTINGS = "assets/minecraft/textures/painting/"

# The paintings the Bedrock client has (Mojang/bedrock-samples, resource_pack/textures/painting; the same pictures as
# Java's on 1.26.70.3, but for a few pixels of dennis): the ones in kz.png, as x, y, width and height in its 256x256 pixels, and the ones with
# a texture of their own
KZ_SIZE = 256
KZ = {
    "kebab": (0, 0, 16, 16), "aztec": (16, 0, 16, 16), "alban": (32, 0, 16, 16), "aztec2": (48, 0, 16, 16),
    "bomb": (64, 0, 16, 16), "plant": (80, 0, 16, 16), "wasteland": (96, 0, 16, 16),
    "pool": (0, 32, 32, 16), "courbet": (32, 32, 32, 16), "sea": (64, 32, 32, 16), "sunset": (96, 32, 32, 16),
    "creebet": (128, 32, 32, 16), "wanderer": (0, 64, 16, 32), "graham": (16, 64, 16, 32),
    "fighters": (0, 96, 64, 32), "skeleton": (192, 64, 64, 48), "donkey_kong": (192, 112, 64, 48),
    "match": (0, 128, 32, 32), "bust": (32, 128, 32, 32), "stage": (64, 128, 32, 32), "void": (96, 128, 32, 32),
    "skull_and_roses": (128, 128, 32, 32), "wither": (160, 128, 32, 32),
    "pointer": (0, 192, 64, 64), "pigscene": (64, 192, 64, 64), "burning_skull": (128, 192, 64, 64),
}
CLIENT_PAINTINGS = {
    "backyard", "baroque", "bouquet", "cavebird", "changing", "cotan", "dennis", "endboss", "fern", "finding", "humble",
    "lowmist", "meditative", "orb", "owlemons", "passage", "pond", "prairie_ride", "sunflowers", "tides", "unpacked",
}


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
    paintings = sorted(n[len(PAINTINGS):-4] for n in zf.namelist() if n.startswith(PAINTINGS) and n.endswith(".png"))
    sprites = {("minecraft:paintings", f"minecraft:{name}"): first_sprite + i for i, name in enumerate(paintings)}
    count = len(cells) + len(sprites)
    if count > MAX_ID:
        raise SystemExit(f"{count} glyph cells, ids stop at {MAX_ID}")

    textures = pack / "textures/gt"
    textures.mkdir(parents=True, exist_ok=True)
    for old in textures.glob("*.png"):
        old.unlink()
    glyph_pages = pages(list(cells.values()))
    for i, page in enumerate(glyph_pages):
        (textures / f"{base36(i)}.png").write_bytes(png(page))
    # Background: a white cell per alpha step, since a render controller can tint a texture but not change its alpha
    [page] = pages([Image.new("RGBA", (1, 1), (255, 255, 255, round(level * 255 / BG_LEVELS)))
                    for level in range(1, BG_LEVELS + 1)])
    (textures / "bg.png").write_bytes(png(page))
    for name in paintings:
        if name not in KZ and name not in CLIENT_PAINTINGS:
            image = Image.open(io.BytesIO(zf.read(f"{PAINTINGS}{name}.png"))).convert("RGBA")
            (textures / f"painting_{name}.png").write_bytes(png(image))

    tsv = root / "src/main/resources/text_glyphs.tsv"
    lines = [
        "# Generated by tools/text_renderer/generate.py from the vanilla client's font/default.json. Do not edit.",
        f"# {len(glyphs)} characters, glyph ids 1..{first_sprite - 1} (id i is cell i - 1 of the pages in pack/textures/gt).",
        "# codepoint\tid\tbold_id\tadvance (text px, without bold's extra 1)",
        f"# S\tatlas\tsprite\tid: {len(sprites)} sprites, ids {first_sprite}..{count}, drawn untinted",
    ]
    lines += [f"{cp}\t{a}\t{b}\t{adv}" for cp, (a, b, adv) in sorted(glyphs.items())]
    lines += [f"S\t{atlas}\t{sprite}\t{i}" for (atlas, sprite), i in sorted(sprites.items())]
    tsv.write_text("\n".join(lines) + "\n")

    write_pack(pack, len(glyph_pages), first_sprite, paintings)
    print(f"characters: {len(glyphs)}, sprites: {len(sprites)}, glyph cells: {len(cells)}, skipped (do not fit): {skipped}")


def write_pack(pack, page_count, first_sprite, paintings):
    p = lambda name: f"q.property('geyser:{name}')"
    flags = p("x_f")
    # Quads: each controller draws one texture, so each quad is its own geometry
    quads = [f"glyph_{i}" for i in range(G)] + [f"shadow_{i}" for i in range(G)] + ["bg"]

    # What a quad can show: suffix -> texture size and UV. A glyph quad shows a cell of a page, a painting of kz.png or
    # a whole texture; the background a cell of its page, only the middle of it as a cell is a single pixel there
    page_size = GRID * CELL_UV
    whole = {"whole": (CELL_UV, {"uv": [0, 0], "uv_size": [CELL_UV, CELL_UV]})}
    cells = {f"{cell}": (page_size, cell_uv(cell)) for cell in range(CELLS)}
    kz = {f"kz_{name}": (KZ_SIZE, {"uv": KZ[name][:2], "uv_size": KZ[name][2:]}) for name in paintings if name in KZ}
    middle = lambda n: n * CELL_UV + CELL_UV // 4
    levels = {f"{cell}": (page_size, {"uv": [middle(cell % GRID), middle(cell // GRID)],
                                      "uv_size": [CELL_UV // 2, CELL_UV // 2]}) for cell in range(BG_LEVELS)}
    views = {quad: levels if quad == "bg" else cells | kz | whole for quad in quads}

    geometries = []
    for quad, view, size, uv in ((quad, view, *shown) for quad in quads for view, shown in views[quad].items()):
        geometries.append({
            "description": {"identifier": f"geometry.geyser_text_{quad}_{view}", "texture_width": size, "texture_height": size,
                            "visible_bounds_width": 128, "visible_bounds_height": 128, "visible_bounds_offset": [0, 0, 0]},
            "bones": [
                {"name": "text_billboard", "pivot": [0, 0, 0]},
                {"name": "text_left", "parent": "text_billboard", "pivot": [0, 0, 0]},
                {"name": "text_scale", "parent": "text_left", "pivot": [0, 0, 0]},
                {"name": "text_right", "parent": "text_scale", "pivot": [0, 0, 0]},
                {"name": quad, "parent": "text_right", "pivot": [0, 0, 0], "cubes": [
                    {"origin": [-8, -8, 0], "size": [16, 16, 0],
                     "uv": {BEDROCK_FACE["south"]: uv}}]},
            ],
        })
    (pack / "models/entity/geyser_text.geo.json").write_text(json.dumps(
        {"format_version": "1.12.0", "minecraft:geometry": geometries}, separators=(",", ":")))

    channel = lambda value, n: (f"math.floor({value} / 65536)" if n == 0 else
                                f"math.mod(math.floor({value} / 256), 256)" if n == 1 else f"math.mod({value}, 256)")
    unlit_expr = f"math.mod(math.floor({flags} / 4), 2)"
    shadowed = f"math.mod({flags}, 2) == 1"
    bg_alpha = f"math.mod(math.floor({flags} / 256), 256)"
    glyph_id = lambda i: f"math.mod({p(f'g{i}')}, 2048)"

    # Per sprite id, from first_sprite on: its texture and the view of it. They come after the pages and the cells in the
    # arrays below
    sprite_textures = [f"Texture.painting_{name}" if name not in KZ else "Texture.kz" for name in paintings]
    sprite_views = [f"kz_{name}" if name in KZ else "whole" for name in paintings]
    glyph_textures = [f"Texture.g{n}" for n in range(page_count)] + sprite_textures
    glyph_page = lambda glyph: (f"{glyph} >= {first_sprite} ? {glyph} - {first_sprite - page_count} : "
                                f"math.floor(({glyph} - 1) / {CELLS})")
    glyph_view = lambda glyph: (f"{glyph} >= {first_sprite} ? {glyph} - {first_sprite - CELLS} : "
                                f"math.mod({glyph} - 1, {CELLS})")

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
                arrays = {"geometries": {"Array.views": [f"Geometry.bg_{view}" for view in levels]}}
                geometry = f"Array.views[math.min({BG_LEVELS}, math.max(1, math.floor(({bg_alpha} + 2) / 4))) - 1]"
                texture = "Texture.bg"
                material, colour = "Material.blend", overlay(p("x_bgc"), False)
            else:
                i = int(quad.split("_")[1])
                arrays = {"textures": {"Array.pages": glyph_textures},
                          "geometries": {"Array.views": [f"Geometry.{quad}_{view}" for view in [*cells, *sprite_views]]}}
                geometry = f"Array.views[{glyph_view(glyph_id(i))}]"
                texture = f"Array.pages[{glyph_page(glyph_id(i))}]"
                material, colour = "Material.cutout", overlay(p(f"c{i}"), quad.startswith("shadow"), glyph_id(i))
            controllers[f"controller.render.geyser_text_{quad}{suffix}"] = {
                "arrays": arrays,
                "geometry": geometry,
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
        # The quad is 16 px wide: a glyph's cell fills it, a sprite's picture is squeezed into 8 px of the cell, from
        # its column 0 and row 3
        sprite = f"{glyph_id(i)} >= {first_sprite}"
        for name, shift, z in ((f"glyph_{i}", 0, FRONT), (f"shadow_{i}", 1, FRONT - 0.25)):
            scale = f"{sprite} ? 0.2 : 0.4"
            bones[name] = {
                "position": [f"0.4 * ({ox} + {gx} + ({sprite} ? {4 + shift} : {8 + shift}))",
                             f"-0.4 * ({oy} + ({sprite} ? {3 + shift} : {4 + shift}))", -0.4 * z],
                "scale": [scale, scale, 1],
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
        "textures": {**{f"g{n}": f"textures/gt/{base36(n)}" for n in range(page_count)},
                     "bg": "textures/gt/bg", "kz": "textures/painting/kz",
                     **{f"painting_{name}": f"textures/{'painting/' if name in CLIENT_PAINTINGS else 'gt/painting_'}{name}"
                        for name in paintings if name not in KZ}},
        "geometry": {f"{quad}_{view}": f"geometry.geyser_text_{quad}_{view}" for quad in quads for view in views[quad]},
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
