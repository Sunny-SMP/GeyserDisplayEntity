package me.geyserextensionists.geyserdisplayentity.entity;

import org.checkerframework.checker.nullness.qual.Nullable;
import org.cloudburstmc.math.vector.Vector3f;
import org.cloudburstmc.nbt.NbtMap;
import org.cloudburstmc.protocol.bedrock.data.entity.EntityDataTypes;
import org.cloudburstmc.protocol.bedrock.data.entity.EntityFlag;
import org.geysermc.geyser.api.util.Identifier;
import org.geysermc.geyser.entity.BedrockEntityDefinition;
import org.geysermc.geyser.entity.EntityTypeDefinition;
import org.geysermc.geyser.entity.properties.type.FloatProperty;
import org.geysermc.geyser.entity.spawn.EntitySpawnContext;
import org.geysermc.geyser.entity.type.Entity;
import org.geysermc.geyser.session.GeyserSession;

import java.util.UUID;

import static me.geyserextensionists.geyserdisplayentity.GeyserDisplayEntity.MAX_VALUE;
import static me.geyserextensionists.geyserdisplayentity.GeyserDisplayEntity.MIN_VALUE;

/**
 * One geyser:text_display entity of the resource pack's text renderer: up to eight glyphs of one line of a Java text
 * display, with the display's whole transform in its properties. Spawned, moved and removed by
 * {@link GlyphTextDisplayEntity}; never in Geyser's entity cache.
 */
public class TextGlyphEntity extends Entity {

    public static final String[] FLOATS = {
            "geyser:t_x", "geyser:t_y", "geyser:t_z",
            "geyser:r_x", "geyser:r_y", "geyser:r_z",
            "geyser:s_x", "geyser:s_y", "geyser:s_z",
            "geyser:b_rrx", "geyser:b_rry", "geyser:b_rrz"
    };
    public static final int T_X = 0, R_X = 3, S_X = 6, B_RRX = 9;

    public static final String FLAGS = "geyser:x_f";
    public static final String LINE = "geyser:x_ln";
    public static final String BACKGROUND = "geyser:x_bg";
    public static final String BACKGROUND_COLOR = "geyser:x_bgc";
    public static final String[] GLYPHS = new String[8];
    public static final String[] COLORS = new String[8];

    static {
        for (int i = 0; i < 8; i++) {
            GLYPHS[i] = "geyser:g" + i;
            COLORS[i] = "geyser:c" + i;
        }
    }

    // The ints in property order: x_f, x_ln, x_bg, x_bgc, g0..g7, c0..c7
    public static final String[] INTS = new String[20];
    public static final int X_F = 0, X_LN = 1, X_BG = 2, X_BGC = 3, G0 = 4, C0 = 12;

    static {
        INTS[X_F] = FLAGS;
        INTS[X_LN] = LINE;
        INTS[X_BG] = BACKGROUND;
        INTS[X_BGC] = BACKGROUND_COLOR;
        System.arraycopy(GLYPHS, 0, INTS, G0, 8);
        System.arraycopy(COLORS, 0, INTS, C0, 8);
    }

    // Only used to address the properties; the registered ranges are what the client gets
    private static final FloatProperty[] FLOAT_PROPERTIES = new FloatProperty[FLOATS.length];
    private static final FloatProperty[] INT_PROPERTIES = new FloatProperty[INTS.length];

    static {
        for (int i = 0; i < FLOATS.length; i++) FLOAT_PROPERTIES[i] = new FloatProperty(Identifier.of(FLOATS[i]), MAX_VALUE, MIN_VALUE, 0F);
        for (int i = 0; i < INTS.length; i++) INT_PROPERTIES[i] = new FloatProperty(Identifier.of(INTS[i]), MAX_VALUE, MIN_VALUE, 0F);
    }

    // What the client has, so only changes are sent
    private final float[] sentFloats = new float[FLOATS.length];
    private final int[] sentInts = new int[INTS.length];

    public TextGlyphEntity(GeyserSession session, EntityTypeDefinition<?> type, BedrockEntityDefinition definition, Vector3f position, float facing) {
        this(new EntitySpawnContext(session, type, -1, UUID.randomUUID(), definition, position, Vector3f.ZERO, facing, 0, facing, null));
    }

    public TextGlyphEntity(EntitySpawnContext context) {
        super(context);
    }

    @Override
    protected void initializeMetadata() {
        super.initializeMetadata();
        metadata.put(EntityDataTypes.SCALE, 1f);
        metadata.put(EntityDataTypes.WIDTH, 0f);
        metadata.put(EntityDataTypes.HEIGHT, 0f);
        metadata.put(EntityDataTypes.HITBOX, NbtMap.EMPTY);
        setFlag(EntityFlag.HAS_GRAVITY, false);
        setFlag(EntityFlag.HAS_COLLISION, false);
        setFlag(EntityFlag.CAN_SHOW_NAME, false);
        setFlag(EntityFlag.CAN_CLIMB, false);
        setFlag(EntityFlag.NO_AI, true);
    }

    /**
     * Queues every property, for the spawn packet.
     */
    public void setAll(float[] floats, int[] ints) {
        if (propertyManager == null) return;
        for (int i = 0; i < floats.length; i++) propertyManager.addProperty(FLOAT_PROPERTIES[i], floats[i]);
        for (int i = 0; i < ints.length; i++) propertyManager.addProperty(INT_PROPERTIES[i], (float) ints[i]);
        System.arraycopy(floats, 0, sentFloats, 0, floats.length);
        System.arraycopy(ints, 0, sentInts, 0, ints.length);
    }

    /**
     * Sends the properties that changed; null leaves that group as it is.
     */
    public void update(float @Nullable [] floats, int @Nullable [] ints) {
        if (propertyManager == null) return;
        boolean changed = false;
        for (int i = 0; floats != null && i < floats.length; i++) {
            if (Float.compare(floats[i], sentFloats[i]) == 0) continue;
            propertyManager.addProperty(FLOAT_PROPERTIES[i], floats[i]);
            sentFloats[i] = floats[i];
            changed = true;
        }
        for (int i = 0; ints != null && i < ints.length; i++) {
            if (ints[i] == sentInts[i]) continue;
            propertyManager.addProperty(INT_PROPERTIES[i], (float) ints[i]);
            sentInts[i] = ints[i];
            changed = true;
        }
        if (changed) updateBedrockEntityProperties();
    }

    public void place(Vector3f position, float facing, boolean teleported) {
        moveAbsoluteRaw(position, facing, 0, facing, false, teleported);
    }
}
