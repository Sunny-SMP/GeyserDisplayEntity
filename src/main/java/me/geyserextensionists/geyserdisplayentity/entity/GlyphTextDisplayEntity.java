package me.geyserextensionists.geyserdisplayentity.entity;

import me.geyserextensionists.geyserdisplayentity.util.TextGlyphs;
import me.geyserextensionists.geyserdisplayentity.util.TextLayout;
import net.kyori.adventure.text.Component;
import org.checkerframework.checker.nullness.qual.Nullable;
import org.cloudburstmc.math.imaginary.Quaternionf;
import org.cloudburstmc.math.vector.Vector3f;
import org.cloudburstmc.protocol.bedrock.data.entity.EntityDataTypes;
import org.geysermc.geyser.entity.BedrockEntityDefinition;
import org.geysermc.geyser.entity.EntityTypeDefinition;
import org.geysermc.geyser.entity.spawn.EntitySpawnContext;
import org.geysermc.geyser.entity.type.TextDisplayEntity;
import org.geysermc.geyser.translator.text.MessageTranslator;
import org.geysermc.mcprotocollib.protocol.data.game.entity.metadata.EntityMetadata;
import org.geysermc.mcprotocollib.protocol.data.game.entity.metadata.type.ByteEntityMetadata;
import org.geysermc.mcprotocollib.protocol.data.game.entity.metadata.type.IntEntityMetadata;

import java.util.ArrayList;
import java.util.List;

/**
 * A Java text display. Geyser draws one as an armor stand nametag, which Bedrock can't scale, turn or light; this
 * draws its glyphs with the resource pack's text renderer instead: one geyser:text_display entity per eight glyphs of
 * a line ({@link TextGlyphEntity}), carrying the display's full transform. Geyser's nametag stays as the fallback, for
 * displays riding another entity and when the glyph table didn't load.
 */
public class GlyphTextDisplayEntity extends TextDisplayEntity {

    private static final byte BILLBOARD_FIXED = 0;
    private static final byte BILLBOARD_VERTICAL = 1;
    private static final byte BILLBOARD_HORIZONTAL = 2;
    private static final byte BILLBOARD_CENTER = 3;

    // Java's defaults (Display$TextDisplay)
    private static final int INITIAL_LINE_WIDTH = 200;
    private static final int INITIAL_BACKGROUND = 0x40000000;

    // Strip of background per line: from one pixel above the line's top, one line high (bits 16-19 and 20-23 of x_f)
    private static final int BACKGROUND_BOUNDS = 1 << 16 | TextLayout.LINE_HEIGHT << 20;

    private static @Nullable EntityTypeDefinition<TextGlyphEntity> glyphType;
    private static @Nullable BedrockEntityDefinition glyphDefinition;

    private Vector3f scaleVector = Vector3f.ONE;
    private Quaternionf leftRotation = Quaternionf.IDENTITY;
    private Quaternionf rightRotation = Quaternionf.IDENTITY;
    private byte billboard = BILLBOARD_FIXED;
    // Java's packed brightness override (block light << 4 | sky light << 20), or -1 for the world's light
    private int brightness = -1;
    private @Nullable Component text;
    private String nametagText = "";
    private int lineWidth = INITIAL_LINE_WIDTH;
    private int backgroundColor = INITIAL_BACKGROUND;
    private byte styleFlags = 0;

    private List<TextGlyphEntity> glyphs;
    private boolean glyphMode;
    private boolean dirty;
    private float lastYaw;
    private float lastPitch;
    private float lastFacing;

    public GlyphTextDisplayEntity(EntitySpawnContext context) {
        super(context);
    }

    /**
     * The Bedrock entity glyphs are drawn with; null draws every text display as Geyser does.
     */
    public static void setGlyphDefinition(@Nullable EntityTypeDefinition<TextGlyphEntity> type, @Nullable BedrockEntityDefinition definition) {
        glyphType = type;
        glyphDefinition = definition;
    }

    private boolean wantsGlyphs() {
        return glyphType != null && glyphDefinition != null && TextGlyphs.loaded() && vehicle == null;
    }

    /**
     * Switches between glyphs and Geyser's nametag; the nametag is emptied while glyphs draw the text.
     */
    private void applyMode() {
        boolean wanted = wantsGlyphs();
        if (wanted == glyphMode) return;
        glyphMode = wanted;
        metadata.put(EntityDataTypes.NAME, wanted ? "" : nametagText);
        dirty = true;
    }

    @Override
    public void spawnEntity() {
        applyMode();
        super.spawnEntity();
        dirty = false;
        rebuild();
    }

    @Override
    public void despawnEntity() {
        removeGlyphs();
        super.despawnEntity();
    }

    @Override
    public void updateBedrockMetadata() {
        applyMode();
        super.updateBedrockMetadata();
        if (dirty) {
            dirty = false;
            rebuild();
        }
    }

    @Override
    public void moveAbsoluteRaw(Vector3f position, float yaw, float pitch, float headYaw, boolean isOnGround, boolean teleported) {
        super.moveAbsoluteRaw(position, yaw, pitch, headYaw, isOnGround, teleported);
        placeGlyphs(teleported);
    }

    @Override
    public void moveRelativeRaw(double relX, double relY, double relZ, float yaw, float pitch, float headYaw, boolean isOnGround) {
        super.moveRelativeRaw(relX, relY, relZ, yaw, pitch, headYaw, isOnGround);
        placeGlyphs(false);
    }

    // Metadata

    @Override
    public void setText(EntityMetadata<Component, ?> entityMetadata) {
        super.setText(entityMetadata);
        text = entityMetadata.getValue();
        nametagText = text == null ? "" : MessageTranslator.convertMessage(text, session.locale());
        if (glyphMode) metadata.put(EntityDataTypes.NAME, "");
        dirty = true;
    }

    @Override
    public void setTranslation(EntityMetadata<Vector3f, ?> translationMeta) {
        super.setTranslation(translationMeta);
        dirty = true;
    }

    public void setScale(EntityMetadata<Vector3f, ?> entityMetadata) {
        scaleVector = entityMetadata.getValue() == null ? Vector3f.ONE : entityMetadata.getValue();
        dirty = true;
    }

    public void setLeftRotation(EntityMetadata<Quaternionf, ?> entityMetadata) {
        leftRotation = entityMetadata.getValue() == null ? Quaternionf.IDENTITY : entityMetadata.getValue();
        dirty = true;
    }

    public void setRightRotation(EntityMetadata<Quaternionf, ?> entityMetadata) {
        rightRotation = entityMetadata.getValue() == null ? Quaternionf.IDENTITY : entityMetadata.getValue();
        dirty = true;
    }

    public void setBillboard(ByteEntityMetadata entityMetadata) {
        billboard = entityMetadata.getPrimitiveValue();
        dirty = true;
    }

    public void setBrightness(IntEntityMetadata entityMetadata) {
        brightness = entityMetadata.getPrimitiveValue();
        dirty = true;
    }

    public void setLineWidth(IntEntityMetadata entityMetadata) {
        lineWidth = entityMetadata.getPrimitiveValue();
        dirty = true;
    }

    public void setBackgroundColor(IntEntityMetadata entityMetadata) {
        backgroundColor = entityMetadata.getPrimitiveValue();
        dirty = true;
    }

    // Bedrock's glyphs are opaque: the text opacity isn't drawn
    public void setTextOpacity(ByteEntityMetadata entityMetadata) {
    }

    public void setStyleFlags(ByteEntityMetadata entityMetadata) {
        styleFlags = entityMetadata.getPrimitiveValue();
        dirty = true;
    }

    // Glyph entities

    /**
     * Lays the text out again and sends it to the glyph entities, reusing the ones already spawned.
     */
    private void rebuild() {
        if (glyphs == null) glyphs = new ArrayList<>();
        if (!valid || !glyphMode) {
            removeGlyphs();
            return;
        }

        TextLayout.Layout layout = TextLayout.layout(text, session.locale(), lineWidth, backgroundColor, styleFlags);
        float[] floats = transform();
        float facing = facing();
        lastYaw = getYaw();
        lastPitch = getPitch();
        boolean turned = facing != lastFacing;
        lastFacing = facing;

        List<TextLayout.Chunk> chunks = layout.chunks();
        for (int i = 0; i < chunks.size(); i++) {
            int[] ints = ints(chunks.get(i), layout.bgColor());
            if (i < glyphs.size()) {
                TextGlyphEntity glyph = glyphs.get(i);
                glyph.update(floats, ints);
                if (turned) glyph.place(position, facing, false);
            } else {
                TextGlyphEntity glyph = new TextGlyphEntity(session, glyphType, glyphDefinition, position, facing);
                glyph.setAll(floats, ints);
                glyph.spawnEntity();
                glyphs.add(glyph);
            }
        }
        while (glyphs.size() > chunks.size()) glyphs.removeLast().despawnEntity();
    }

    private void removeGlyphs() {
        if (glyphs == null) return;
        for (TextGlyphEntity glyph : glyphs) glyph.despawnEntity();
        glyphs.clear();
    }

    private void placeGlyphs(boolean teleported) {
        if (glyphs == null || glyphs.isEmpty()) return;
        // FIXED and VERTICAL take the display's yaw and/or pitch into the transform
        if ((getYaw() != lastYaw || getPitch() != lastPitch) && billboard != BILLBOARD_CENTER) {
            float[] floats = transform();
            for (TextGlyphEntity glyph : glyphs) glyph.update(floats, null);
        }
        lastYaw = getYaw();
        lastPitch = getPitch();
        float facing = facing();
        lastFacing = facing;
        for (TextGlyphEntity glyph : glyphs) glyph.place(position, facing, teleported);
    }

    private int[] ints(TextLayout.Chunk chunk, int bgColor) {
        int[] ints = new int[TextGlyphEntity.INTS.length];
        ints[TextGlyphEntity.X_F] = ((styleFlags & TextLayout.FLAG_SHADOW) != 0 ? 1 : 0)
                | (fullBright() ? 4 : 0)
                | (billboard & 3) << 3
                | (chunk.bgAlpha() & 0xFF) << 8
                | BACKGROUND_BOUNDS;
        ints[TextGlyphEntity.X_LN] = (chunk.lineX() + 2048) | (chunk.lineY() + 2048) << 12;
        ints[TextGlyphEntity.X_BG] = (chunk.bgX() + 2048) | chunk.bgWidth() << 12;
        ints[TextGlyphEntity.X_BGC] = bgColor & 0xFFFFFF;
        System.arraycopy(chunk.glyphs(), 0, ints, TextGlyphEntity.G0, TextLayout.GLYPHS);
        System.arraycopy(chunk.colors(), 0, ints, TextGlyphEntity.C0, TextLayout.GLYPHS);
        return ints;
    }

    /**
     * The display's transform as the block cube takes it (see ItemDisplayEntity#pushCube). Java draws text point p at
     * orientation * (translation + leftRotation * scale * rightRotation * p); the pack's bones apply position, left
     * rotation, scale and right rotation in that order, with the part of the orientation billboarding doesn't
     * replace folded into the left rotation.
     */
    private float[] transform() {
        Quaternionf orientation = cubeOrientation();
        Vector3f position = orientation.rotate(getTranslation());
        Vector3f left = ItemDisplayEntity.toBedrockEuler(orientation.mul(leftRotation));
        Vector3f right = ItemDisplayEntity.toBedrockEuler(rightRotation);
        float[] floats = new float[TextGlyphEntity.FLOATS.length];
        // Bedrock animation positions are in pixels, with Z flipped against Java's world axes
        floats[TextGlyphEntity.T_X] = position.getX() * 16;
        floats[TextGlyphEntity.T_X + 1] = position.getY() * 16;
        floats[TextGlyphEntity.T_X + 2] = -position.getZ() * 16;
        floats[TextGlyphEntity.R_X] = left.getX();
        floats[TextGlyphEntity.R_X + 1] = left.getY();
        floats[TextGlyphEntity.R_X + 2] = left.getZ();
        floats[TextGlyphEntity.S_X] = scaleVector.getX();
        floats[TextGlyphEntity.S_X + 1] = scaleVector.getY();
        floats[TextGlyphEntity.S_X + 2] = scaleVector.getZ();
        floats[TextGlyphEntity.B_RRX] = right.getX();
        floats[TextGlyphEntity.B_RRX + 1] = right.getY();
        floats[TextGlyphEntity.B_RRX + 2] = right.getZ();
        return floats;
    }

    // Java's FIXED billboard orientation: rotationYXZ(-yaw, pitch, 0)
    private Quaternionf orientation() {
        return Quaternionf.fromAngleDegAxis(-getYaw(), 0f, 1f, 0f).mul(Quaternionf.fromAngleDegAxis(getPitch(), 1f, 0f, 0f));
    }

    // The part of the orientation the bones take from the display; the pack's billboard bone swaps in the camera's
    private Quaternionf cubeOrientation() {
        return switch (billboard) {
            case BILLBOARD_VERTICAL -> Quaternionf.fromAngleDegAxis(getPitch(), 1f, 0f, 0f);
            case BILLBOARD_HORIZONTAL, BILLBOARD_CENTER -> Quaternionf.IDENTITY;
            default -> orientation();
        };
    }

    // With HORIZONTAL the camera's pitch sits inside the display's yaw, so that yaw turns the entity itself
    private float facing() {
        return billboard == BILLBOARD_HORIZONTAL ? getYaw() : 0;
    }

    // Same rule as SlotDisplayEntity#fullBright: Bedrock can only ignore the world's light or keep it
    private boolean fullBright() {
        if (brightness == -1) return false;
        int block = (brightness >> 4) & 0xF;
        int sky = (brightness >> 20) & 0xF;
        return Math.max(block, sky) >= 8;
    }
}
