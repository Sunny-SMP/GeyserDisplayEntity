"""Texture pages, shared by the block and text renderer generators.

A resource pack with thousands of tiny textures is slow to download and load: each one costs a zip entry (about 110
bytes, often more than its pixels), a file to open and an entry in every list naming it. So textures are packed into
pages, a grid of GRID x GRID cells each, and a texture is addressed by one number: page * CELLS + cell.

Bedrock's stock entity materials can't move a texture over a face (uv_anim needs a material that defines USE_UV_ANIM),
so the pack has a copy of each face's geometry per cell, with its UVs on that cell, and render controllers pick the
page from an array of textures and the cell from an array of geometries. A geometry's UVs are relative to its
texture_width and texture_height, not to the image's real size, so the same copies fit pages of any cell size.
"""
from PIL import Image

GRID = 8
CELLS = GRID * GRID
# The size a geometry calls a cell, whatever its real size in pixels
CELL_UV = 16
# How far a face's UVs stay inside its cell (in CELL_UV units), so rounding at an edge can't pick up the next cell
INSET = 0.01


def base36(n):
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    text = ""
    while True:
        n, d = divmod(n, 36)
        text = digits[d] + text
        if n == 0:
            return text


def palette_groups(images):
    """
    Splits images of one size into pages, as lists of indices, so that each page has at most 256 colours and its PNG can
    use a palette. A page starts with the image that has the most colours, then takes those that add the fewest.
    """
    colours = [{colour for _, colour in image.getcolors(image.width * image.height)} for image in images]
    users = {}
    for i, own in enumerate(colours):
        for colour in own:
            users.setdefault(colour, []).append(i)
    left = set(range(len(images)))
    groups = []
    while left:
        group, palette = [], set()
        adds = [len(own) for own in colours]  # how many colours each image has that the page doesn't
        best = max(left, key=lambda i: (adds[i], -i))
        # 255, as the empty cells of a page add transparent black
        while not group or len(palette) + adds[best] <= 255:
            group.append(best)
            left.remove(best)
            if not left or len(group) == CELLS:
                break
            for colour in colours[best] - palette:
                for i in users[colour]:
                    adds[i] -= 1
            palette |= colours[best]
            best = min(left, key=lambda i: (adds[i], -len(colours[i]), i))
        groups.append(group)
    return groups


def pages(images):
    """Packs RGBA images of one size into pages, in order: image i is on page i // CELLS, in cell i % CELLS."""
    result = []
    for start in range(0, len(images), CELLS):
        width, height = images[start].size
        page = Image.new("RGBA", (width * GRID, height * GRID))
        for cell, image in enumerate(images[start:start + CELLS]):
            page.paste(image, (cell % GRID * width, cell // GRID * height))
        result.append(page)
    return result


def cell_uv(cell):
    """A cell's per-face UV, for a geometry whose texture_width and texture_height are GRID * CELL_UV."""
    return {"uv": [round(cell % GRID * CELL_UV + INSET, 4), round(cell // GRID * CELL_UV + INSET, 4)],
            "uv_size": [CELL_UV - 2 * INSET, CELL_UV - 2 * INSET]}
