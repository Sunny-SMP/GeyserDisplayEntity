# GeyserDisplayEntity

> [!NOTE]
> This is a private fork of [GeyserDisplayEntity](https://github.com/GeyserExtensionists/GeyserDisplayEntity) for the SunnySMP server. It builds against SunnySMP's [Geyser fork](https://github.com/Sunny-SMP/Geyser), and nothing here is meant to go back upstream. For the official project, use [GeyserExtensionists/GeyserDisplayEntity](https://github.com/GeyserExtensionists/GeyserDisplayEntity).
>
> Most of the changes in this fork were written with the help of AI ([Claude Code](https://claude.com/claude-code)).

# About
This Geyser Extension provides Item Display support, allows players to see Nexo, CraftEngine and ItemAdder item displays

# Changes in this fork
### Blocks in displays
Upstream registers block displays but never renders them on Bedrock, and draws item displays of vanilla block items (wool, slabs, pumpkins, ...) with a rig tuned for flat custom items, so they come out tilted and lose roll and per-axis scale. Bedrock has no entity that draws an arbitrary block scaled and rotated freely, so this fork draws both itself. Builders don't need to do anything: block displays, and item displays of unmapped vanilla block items, render on Bedrock as they are.

#### How a display is drawn
Each display picks one of four kinds, and is respawned on Bedrock when a change moves it to another:

| Kind | Used for | Bedrock entity |
|---|---|---|
| Item rig | custom and mapped items (upstream's behaviour) | `geyser:item_display` with `geyser:b_mode` 0 |
| Falling block | plain blocks: unrotated and exactly one block in size | `minecraft:falling_block` |
| Block cube | every other block | `geyser:block_display`, or `geyser:item_display` with `geyser:b_mode` 1 |
| Hidden | hidden types, and blocks the cube can't draw that aren't plain | none |

- **Falling block.** The same entity Geyser uses for Java falling blocks. It draws the exact block, including blocks made of several parts like stairs and connected fences, but always one full block in size and upright. The client doesn't simulate it (`NO_AI`, no gravity). Bedrock draws it half a turn from the same block placed in the world, so the block state sent to it is turned half a turn (facings reversed, 16-step rotations moved by 8, north/south and east/west connections swapped).
- **Block cube.** The resource pack's own cube, used for anything stretched, resized or rotated: glass panes, panels, slabs, trapdoors, fence posts, rotated blocks. It draws one box with the block's real textures at any size, stretch and rotation. `block-displays.force-cube` uses it for plain blocks too.

Block displays wait for their first metadata before spawning, so they're created as the right kind straight away.

#### How the block cube works
1. **Data, at build time.** `tools/block_renderer/generate.py` reads a vanilla Java client jar. For every blockstate file it follows each variant (and each multipart part) to its model, resolves the model's parents and textures, and keeps the model's biggest element as the block's box, turned by the variant's `x`/`y` rotation. Block items get the box of their item model. Flat items (one untinted layer from `item/generated` or `item/handheld`: swords, books, door items, ...) get a sprite box instead, one pixel thick around the middle, with the sprite on its south face and a mirrored copy on its north face as Java's extruded item shows it (the edges are left out), and their model's display transforms. Where other parts of a multipart block lie on a face of that box, on a face the box leaves empty or inside it (the books of a chiseled bookshelf, the glass of an unconnected pane, the lines of redstone wire), that face is composited per blockstate into one texture, and a rule per state picks it. A block with more than 1024 such states instead fills an empty face with the first part's texture. The result is `src/main/resources/block_render.tsv`: one line per box (corners in pixels, a texture index per face, a translucent flag), per variant and part (the blockstate rule leading to a box), per block item and per sprite (its box and its display transform per context). It also writes the textures into the pack: first animation frame only, with the default plains grass and foliage colour baked into tinted faces (grass, leaves, vines, ...).
2. **Lookup, at runtime.** `BlockShapes` loads the table on startup. For a block state it takes Geyser's `minecraft:block[prop=value,...]` string and returns the first variant whose properties match, or for multipart blocks the first part whose condition matches (the post of a fence or wall), cached per state.
3. **Transform.** Java draws a point `m` of the model at `orientation * (translation + leftRotation * scale * rightRotation * (origin + modelRotation * modelScale * m))`, where `orientation` is the entity's yaw and pitch, and for item displays `origin`/`modelRotation`/`modelScale` are Java's half turn and the `item_display` mode's transform from `block/block.json`. The cube's bones apply the same chain: `block_left` (position, then the entity's orientation folded into the left rotation), `block_scale`, `block_right` (right rotation times the model rotation) and `block_shape` (the box: centre and size). The Bedrock entity itself never rotates. Rotations are converted to Bedrock's bone convention (Z, Y, X order in a model space turned half a turn, X and Y negated) and positions to pixels with Z flipped.
4. **Drawing.** Bedrock can only give one texture to a geometry per render controller, so each face is a geometry of its own, all sharing the bone chain. The textures are packed into pages of 8 by 8 cells (`tools/atlas.py`), as thousands of small files make a pack slow to download and load. A face's property (`geyser:bf_*`, -1 hides the face) is `page * 64 + cell`: its render controller picks the page from a list of textures, and the cell from a list of 64 copies of the face's geometry, each with its UVs on another cell. Textures of one size share pages, grouped so that a page has at most 256 colours and its PNG can use a palette; one that divides 16, 14, 12 or 10 pixels is enlarged to it first, which draws the same. The generator bakes each texture already cut to the part Java would use for that face of the box, since `uv_anim` only works with materials that define `USE_UV_ANIM` and the entity materials don't. Translucent textures (stained glass, ice, slime, ...) use a blending material; everything else uses alpha test.

The cube needs these entity properties on top of upstream's: the right rotation (`geyser:b_rrx/y/z`), the box (`geyser:bx1` ... `geyser:bz2`), the six face textures (`geyser:bf_n/s/e/w/u/d`) and `geyser:b_flags` (1 translucent, 2 centred box, 4 unlit for Java's brightness override, 8 and 16 the billboard mode, which the cube's `block_billboard` bone turns to the camera). That's 29 on `geyser:block_display` and 30 on `geyser:item_display`, under Bedrock's limit of 32. They're registered in code, since existing installs never re-copy the `Entities/*.yml` files.

#### Limits
- Blocks made of several boxes (stairs, doors, connected fences and walls, flower pots, ...) show only their biggest box when drawn by the cube. Parts lying flat on that box are composited onto its faces; parts reaching past it are not drawn. Plain ones are falling blocks and are exact.
- Element rotations inside a model (the tilted planes of flowers, for example) aren't applied, and a box turned by a blockstate rotation gets Java's default UVs for its new position.
- Blocks without a model box (chests, signs, beds, skulls, banners, ...) are drawn by entity renderers on Java and are only shown when plain.
- Tinted blocks use the plains colour everywhere.

#### Displays riding displays
A display riding another display (builders use this to group parts) is drawn by Java at its vehicle's position. Geyser seats riders above the vehicle's hitbox, which lifted them by about 1.3 blocks, so riders on displays get a seat offset that puts them where Java draws them, taking into account where each of the two is drawn on Bedrock. Bedrock drops rider links when either entity is removed, so a display re-links to its vehicle and passengers whenever it respawns.

#### Hiding
Custom and mapped items keep upstream's item rig. Block displays are never hidden by `hide-unmapped-vanilla-displays`, and with `show-plain-vanilla-blocks` (on by default) neither are item displays of vanilla block items without a custom `item_model` or `custom_model_data`. `show-plain-vanilla-items` (also on by default) does the same for vanilla items that aren't blocks. Flat ones are drawn by the block cube as their sprite; the rest (tinted or layered items, special models) by the item rig, which gets Java's whole rotation in its `geyser:r_*` bones. Unmapped custom furniture is still hidden.

#### Regenerating the block data
The tools are Python, run with [uv](https://docs.astral.sh/uv/). `uv sync` installs the Python version in `.python-version` if you don't have it, and the exact dependencies in `uv.lock`. To add or upgrade one, run `uv add <package>` or `uv lock --upgrade`.

Run after a Minecraft update, then rebuild the pack:
```
uv run tools/block_renderer/generate.py <client.jar>
uv run tools/build_pack.py
```
The textures are written to `pack/textures/gd/` and aren't committed.

### Furniture in item frames
Furniture is often placed as a custom item in an item frame, usually an invisible one, or a visible one the model covers. Java draws the item's 3D model with its `fixed` display transform (that's what makes a coffin lie open on the floor). Geyser turns every item frame into a Bedrock frame block, which always shows the frame and can only draw a flat icon.

`FurnitureFrameEntity` replaces Geyser's item frame for item frames and glow item frames. Frames keep Geyser's behaviour, except a frame holding a custom item whose `item_model` is listed in `display_transforms.json`:
- The frame block is replaced by air for an invisible frame, and by an empty frame for a visible one, as Java draws the frame behind the item.
- The item is drawn on a `geyser:item_display` under the frame's own entity id, as a chest-slot attachable like custom items on item displays. Hitting it reaches the Java frame.
- Its position, yaw and scale follow Java's `ItemFrameRenderer`: the frame's facing (horizontal frames turn by `180 - yaw`, floor and ceiling frames tilt by -90/+90 then turn half), the item rotation in 45 degree steps, the item's offset from the frame (0.5 blocks in invisible frames, 0.4375 in visible ones), the frame's half scale, then the item's `fixed` translation, rotation and scale.

Bedrock can only scale an entity evenly and turn it about the vertical axis, so this applies when the result is upright and evenly scaled, like furniture in floor frames. Anything else (furniture tilted in a wall frame, for example) keeps Geyser's frame block.

`display_transforms.json` is written by the Bedrock converter next to `custom_item_mappings.json`: the `fixed` transform of every custom item model, by `item_model` id. Copy it into the extension's folder (`extensions/geyserdisplayentity/display_transforms.json`); it's read on startup and on `/reload`. Without it, frames behave as in Geyser.

### Text displays
Geyser draws text displays as Bedrock primitive text, which can't show a sprite object component (a painting drawn on an easel, for example). Only a display whose text holds a sprite the pack has is drawn by this extension; every other one is Geyser's.

`GlyphTextDisplayEntity` replaces Geyser's text display and draws such a text as geometry instead: one quad per character, textured from the vanilla font on pages like the block cube's, and one per sprite. The paintings Bedrock has too come from the client's own textures; the pack only ships the others. Each line is cut into Bedrock `geyser:text_display` entities of 8 characters (`TextGlyphEntity`), each with the display's full transform as on the block cube, its billboard, brightness, shadow and background, and each character's colour. `TextLayout` lays the text out as Java's `TextDisplayRenderer` does: word wrap at `line_width`, 10 px lines, centring and alignment, background bounds, bold.

Not drawn: text opacity, see-through, italic, underline, strikethrough, obfuscated, custom fonts. Characters outside Latin, Greek, Cyrillic and common symbols show as `?`. A text display riding an entity is drawn at its vehicle's passenger point, as on Java.

`tools/text_renderer/generate.py` writes `src/main/resources/text_glyphs.tsv` (each character's glyph ids and advance), the pages in `pack/textures/gt/` and the `geyser_text` pack files from a Java client jar: `uv run tools/text_renderer/generate.py <client.jar>`.

### Scale
With `vanilla-scale` on, a display's Java scale is applied as the Bedrock entity's own scale. The item rig's scale properties stay at 1 then, as scaling both would apply it twice. The rig's translation is divided by the scale, since the entity's scale also scales the rig, and `y-offset` is multiplied by it, since Bedrock grows a scaled entity from its feet and Java grows the item from its centre.

### Configuration
These options are at the top of `config.yml`. All of them need a restart.

| Option | Default | Effect |
|---|---|---|
| `draw.item-displays` | `true` | Draw item displays |
| `draw.block-displays` | `true` | Draw block displays |
| `draw.item-frames` | `true` | Draw furniture in item frames as 3D models (see above) |
| `draw.text-displays` | `true` | Draw text displays holding a sprite as geometry (see above) |
| `resource-pack.register` | `false` | Register the resource pack bundled in the jar with Geyser |

A missing `draw` option counts as `true`, so configs from before these options keep their behaviour. A `draw` option that's off leaves that entity type to Geyser. Item frames then stay Geyser's frame blocks. Geyser doesn't handle block or item displays itself: Geyser before GeyserMC/Geyser#6832 skips them, and later Geyser logs a translator error for each one (5 per player session, all of them in debug mode).

Leave `resource-pack.register` off when the pack is already in Geyser's packs folder, or Bedrock players get it twice.

### Replacing Geyser's entity definitions
Geyser builds an `EntityTypeDefinition` (factory, size, metadata translators) for every Java entity type it handles, and looks it up whenever an entity spawns. `EntityUtils.replaceJavaDefinition` puts this extension's definitions in its place, from `GeyserDefineEntityPropertiesEvent`.

Geyser looks definitions up in `BuiltInJavaRegistries.ENTITY_TYPE`. It fires the entity events before freezing that registry, so it still takes new entries, but it refuses a second entry for the same id and has no way to remove one. So:
- Block and item displays aren't handled by Geyser and have no entry. They're registered.
- Item frames and glow item frames already have Geyser's entry. That entry is given the new definition through reflection (the private `SimpleJavaRegistry.byId` map and `RegistryEntryData.data` field). The registry builds its value lookup when it's frozen, after the events, so it picks up the new definition.
- Geyser before GeyserMC/Geyser#6832 looked definitions up in `Registries.JAVA_ENTITY_TYPES` instead. When that field exists, the definition is written there too.

The extension's definitions are built with `build(false)`, which leaves them out of Geyser's registries, so only `replaceJavaDefinition` adds them and the `draw` options can leave them out. A plain `build()` would register them straight away.

This works on Geyser from before and after #6832 (checked on both by starting Geyser standalone with the extension and reading back what the registry holds). It depends on private Geyser fields, so a Geyser change can break it without a compile error: startup then logs `Error in load`, caused by `Couldn't replace the entity definition of ...`, and that entity type and the ones after it are left to Geyser.

### Mappings
- A mapping can match the Java `item_model` component with `item-model: "namespace:path"`. Unlike `item-identifier`, it stays the same when the Bedrock pack is rebuilt and the converter generates new Bedrock identifiers.

### Resource pack
- The pack's sources are in `pack/`; `tools/build_pack.py` zips them into `packs/GeyserDisplayEntityPack.mcpack`, with every file compressed by [zopfli](https://github.com/google/zopfli), which takes about ten seconds.
- `geyser:block_display` is the block cube: per face 64 geometries `geometry.geyser_block_<face><cell>` sharing one bone chain, one of which is drawn by `controller.render.geyser_block_<face>` with the face's page and cell (`geyser:bf_*`) and box (`geyser:bx*`/`by*`/`bz*`), animated by `animation.geyser_block`.
- `geyser:item_display` switches from its item rig to the block cube when `geyser:b_mode` is 1.
- `geometry.display` has a `body` bone at the end of the rig, so chest-slot attachables (custom items on item displays) get the display's translation, rotation and scale instead of hanging off the entity's root.
- The numbers in the jar's `block_render.tsv` and `text_glyphs.tsv` point into the pack's texture pages, so always update the jar and the pack together.
- The pack is bundled in the jar. With `resource-pack.register: true` the extension registers it with Geyser at startup; otherwise put `packs/GeyserDisplayEntityPack.mcpack` in Geyser's packs folder.
- `tools/build_pack.py` sets the manifest version to when the pack's inputs (`pack/`, the generators, `tools/atlas.py`, itself) last changed, as `YYYY.MMDD.HHMM` in UTC: the newest commit touching them, or the newest uncommitted change. Bedrock ignores a pack whose version isn't higher than one it already has with the same UUID, so the version only ever increases. Each part stays at or below 65535, which Bedrock requires.

### Build
- Compiles against `net.sunnysmp.geyser:core` / `api` (SunnySMP's Geyser fork, `2.13.0-SNAPSHOT`) from the SunnyInfra repository instead of `org.geysermc.geyser`.
- Java 25 toolchain (was 21), Shadow 9.6.1, newer Gradle wrapper, and a `gradle.properties` with build caching and configuration cache turned on.
- Group is `net.sunnysmp`.

### Repository
- Added `.gitignore` and `.gitattributes`. `.idea` is no longer tracked.

# FAQ
### How to use this extension?
You can use a converter to help you generate all of the required mappings and resoucres you need from [kafal](https://kafal.pogmc.net)
### Where can I contact you?
You can contact us on our Discord: https://discord.gg/NNNaUdAbpP

# Credits
- Most of the code comes from [Kastle's branch](https://github.com/Kas-tle/Geyser/tree/feature/display-entities)
- The `draw` options, the `vanilla-scale` fixes, bundling the resource pack and its content-hash version are by Camden Cove, from [imaginefun/GeyserDisplayEntity](https://github.com/imaginefun/GeyserDisplayEntity/commits/imaginefun/) ([de1ffdd](https://github.com/imaginefun/GeyserDisplayEntity/commit/de1ffddca70f529977171169b60e69479172909a), [3dfb9d2](https://github.com/imaginefun/GeyserDisplayEntity/commit/3dfb9d21b600d786e6d57821a7db8246d545e8bb), [76417cd](https://github.com/imaginefun/GeyserDisplayEntity/commit/76417cd0ea7ccad5b352eb7bfc6443dc2be7aed3), [bdabd58](https://github.com/imaginefun/GeyserDisplayEntity/commit/bdabd58faebdc2c7d37a274902338b399cff800d))

# License
GeyserDisplayEntity is licensed under the [AGPL-3.0 license](LICENSE)
