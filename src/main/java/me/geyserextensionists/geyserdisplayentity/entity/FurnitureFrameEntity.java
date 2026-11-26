package me.geyserextensionists.geyserdisplayentity.entity;

import me.geyserextensionists.geyserdisplayentity.GeyserDisplayEntity;
import me.geyserextensionists.geyserdisplayentity.util.BlockShapes;
import me.geyserextensionists.geyserdisplayentity.util.DisplayTransforms;
import net.kyori.adventure.key.Key;
import org.cloudburstmc.math.imaginary.Quaternionf;
import org.cloudburstmc.math.vector.Vector2f;
import org.cloudburstmc.math.vector.Vector3f;
import org.cloudburstmc.math.vector.Vector3i;
import org.cloudburstmc.protocol.bedrock.data.entity.EntityDataTypes;
import org.cloudburstmc.protocol.bedrock.data.entity.EntityFlag;
import org.cloudburstmc.protocol.bedrock.data.inventory.ItemData;
import org.cloudburstmc.nbt.NbtMap;
import org.cloudburstmc.protocol.bedrock.packet.AddEntityPacket;
import org.cloudburstmc.protocol.bedrock.packet.BlockEntityDataPacket;
import org.cloudburstmc.protocol.bedrock.packet.MobArmorEquipmentPacket;
import org.cloudburstmc.protocol.bedrock.packet.RemoveEntityPacket;
import org.cloudburstmc.protocol.bedrock.packet.UpdateBlockPacket;
import org.geysermc.geyser.api.util.Identifier;
import org.geysermc.geyser.entity.properties.GeyserEntityPropertyManager;
import org.geysermc.geyser.entity.properties.type.FloatProperty;
import org.geysermc.geyser.entity.properties.type.IntProperty;
import org.geysermc.geyser.entity.spawn.EntitySpawnContext;
import org.geysermc.geyser.entity.type.ItemFrameEntity;
import org.geysermc.geyser.level.block.type.BlockState;
import org.geysermc.geyser.translator.level.block.entity.BlockEntityTranslator;
import org.geysermc.geyser.util.BlockEntityUtils;
import org.geysermc.mcprotocollib.protocol.data.game.level.block.BlockEntityType;
import org.geysermc.geyser.translator.item.ItemTranslator;
import org.geysermc.mcprotocollib.protocol.data.game.entity.metadata.EntityMetadata;
import org.geysermc.mcprotocollib.protocol.data.game.entity.metadata.type.IntEntityMetadata;
import org.geysermc.mcprotocollib.protocol.data.game.entity.object.Direction;
import org.geysermc.mcprotocollib.protocol.data.game.entity.type.EntityType;
import org.geysermc.mcprotocollib.protocol.data.game.item.ItemStack;
import org.geysermc.mcprotocollib.protocol.data.game.item.component.DataComponentTypes;
import org.geysermc.mcprotocollib.protocol.data.game.item.component.DataComponents;

import java.util.EnumMap;

import static me.geyserextensionists.geyserdisplayentity.GeyserDisplayEntity.MAX_VALUE;
import static me.geyserextensionists.geyserdisplayentity.GeyserDisplayEntity.MIN_VALUE;

/**
 * An item frame that, when holding a custom item with a known "fixed" display transform (furniture placed in item
 * frames), draws the item's 3D model like Java instead of Geyser's frame block, which can only
 * show a flat icon. The model is the custom item in the chest slot of a {@code geyser:item_display}, like custom
 * items on item displays, spawned under the frame's own id so hitting it reaches the Java frame.
 * <p>
 * Bedrock can place, scale and turn that entity about the vertical axis only, so this applies when Java's result
 * is upright, like furniture in floor frames; anything else keeps the frame block.
 * <p>
 * A plain vanilla block item (no item_model or custom_model_data) is drawn by the block cube of
 * {@code geyser:item_display} instead, whose bones take any rotation, so it lies against the wall like Java's.
 */
public class FurnitureFrameEntity extends ItemFrameEntity {

    private static final Quaternionf HALF_TURN = Quaternionf.fromAngleDegAxis(180f, 0f, 1f, 0f);

    // cube and rotation are set when the block cube draws the item, which takes the whole rotation in its bones
    private record Placement(Vector3f position, float yaw, float scale, ItemStack item, boolean border,
                             BlockShapes.Shape cube, Quaternionf rotation) {
    }

    private final Vector3i frameBlock;
    private Direction direction = Direction.SOUTH;
    private int itemRotation;
    private ItemStack item;

    private boolean frameRemoved;
    private boolean borderShown;
    private Placement drawn;
    private String lastReason;

    public FurnitureFrameEntity(EntitySpawnContext context) {
        super(context);
        // Where Geyser puts the frame block
        frameBlock = position().toInt();
    }

    @Override
    public void setDirection(Direction direction) {
        super.setDirection(direction);
        this.direction = direction;
    }

    @Override
    public void setItemInFrame(EntityMetadata<ItemStack, ?> entityMetadata) {
        super.setItemInFrame(entityMetadata);
        item = entityMetadata.getValue();
    }

    @Override
    public void setItemRotation(IntEntityMetadata entityMetadata) {
        super.setItemRotation(entityMetadata);
        itemRotation = entityMetadata.getPrimitiveValue();
    }

    @Override
    public void updateBlock(boolean force) {
        Placement placement = placement();
        if (placement == null) {
            removeModel();
            // Put the frame back if a model replaced it
            super.updateBlock(force || frameRemoved);
            frameRemoved = false;
            return;
        }

        if (!frameRemoved || force || borderShown != placement.border()) {
            sendFrameBlock(placement.border());
            frameRemoved = true;
            borderShown = placement.border();
        }
        if (!placement.equals(drawn)) {
            removeModel();
            spawnModel(placement);
        }
    }

    // Visible frames keep an empty frame under the model, like Java draws the frame behind the item; invisible ones
    // show the world's own block there (a wall sign the frame hangs over, or air)
    private void sendFrameBlock(boolean border) {
        if (!border) {
            sendWorldBlock();
            return;
        }
        boolean glow = getJavaDefinition().is(EntityType.GLOW_ITEM_FRAME);
        UpdateBlockPacket block = new UpdateBlockPacket();
        block.setDataLayer(0);
        block.setBlockPosition(frameBlock);
        block.setDefinition(session.getBlockMappings().getItemFrame(NbtMap.builder()
                .putString("name", glow ? "minecraft:glow_frame" : "minecraft:frame")
                .putCompound("states", NbtMap.builder()
                        .putInt("facing_direction", direction.ordinal())
                        .putByte("item_frame_map_bit", (byte) 0)
                        .putByte("item_frame_photo_bit", (byte) 0)
                        .build())
                .build()));
        block.getFlags().add(UpdateBlockPacket.Flag.PRIORITY);
        block.getFlags().add(UpdateBlockPacket.Flag.NETWORK);
        session.sendUpstreamPacket(block);

        BlockEntityDataPacket empty = new BlockEntityDataPacket();
        empty.setBlockPosition(frameBlock);
        empty.setData(NbtMap.builder()
                .putInt("x", frameBlock.getX())
                .putInt("y", frameBlock.getY())
                .putInt("z", frameBlock.getZ())
                .putByte("isMovable", (byte) 1)
                .putString("id", glow ? "GlowItemFrame" : "ItemFrame")
                .build());
        session.sendUpstreamPacket(empty);
    }

    @Override
    public void despawnEntity() {
        removeModel();
        super.despawnEntity();
        // Geyser clears the frame's block space to air, which would hide a sign sharing it
        sendWorldBlock();
    }

    /**
     * Puts back the Java world's block in the frame's block space. A Bedrock frame is a block, so it replaces what Java
     * draws alongside the frame entity there, such as a wall sign. Its block entity is sent without Java data, so a
     * sign comes back blank.
     */
    private void sendWorldBlock() {
        int javaState = session.getGeyser().getWorldManager().getBlockAt(session, frameBlock);
        UpdateBlockPacket block = new UpdateBlockPacket();
        block.setDataLayer(0);
        block.setBlockPosition(frameBlock);
        block.setDefinition(session.getBlockMappings().getBedrockBlock(javaState));
        block.getFlags().add(UpdateBlockPacket.Flag.PRIORITY);
        block.getFlags().add(UpdateBlockPacket.Flag.NETWORK);
        session.sendUpstreamPacket(block);

        BlockState state = BlockState.of(javaState);
        BlockEntityType type = state.block().blockEntityType();
        if (type == null) return;
        BlockEntityTranslator translator = BlockEntityUtils.getBlockEntityTranslator(type);
        if (translator == null) return;
        BlockEntityDataPacket entity = new BlockEntityDataPacket();
        entity.setBlockPosition(frameBlock);
        entity.setData(translator.getBlockEntityTag(session, type, frameBlock.getX(), frameBlock.getY(), frameBlock.getZ(), null, state));
        session.sendUpstreamPacket(entity);
    }

    // Geyser sends moves to geyserId, which is the model while one is drawn: with the frame's own pitch (-90 on the
    // floor) that tips it over. Keep the new position and place the model again instead.
    @Override
    public void moveAbsoluteRaw(Vector3f position, float yaw, float pitch, float headYaw, boolean isOnGround, boolean teleported) {
        if (drawn == null) {
            super.moveAbsoluteRaw(position, yaw, pitch, headYaw, isOnGround, teleported);
            return;
        }
        setPosition(position);
        setYaw(yaw);
        setPitch(pitch);
        setHeadYaw(headYaw);
        setOnGround(isOnGround);
        updateBlock(false);
    }

    @Override
    public void moveRelativeRaw(double relX, double relY, double relZ, float yaw, float pitch, float headYaw, boolean isOnGround) {
        moveAbsoluteRaw(position().add(relX, relY, relZ), yaw, pitch, headYaw, isOnGround, false);
    }

    /**
     * Where Bedrock has to draw the model to match Java, or null if this frame keeps Geyser's frame block.
     * <p>
     * Java draws a model point m (in blocks) at
     * centre + frame * (back + spin * 0.5 * (t + R * S * (m - 0.5))), with frame the facing rotation, back the
     * offset of the item from the frame (0.5 blocks in invisible frames, 0.4375 in visible ones), spin the item
     * rotation and t/R/S the item's fixed transform.
     * Bedrock draws the chest attachable at position + scale * yaw * half turn * (m - 0.5) + (0, scale / 2, 0).
     */
    private Placement placement() {
        if (item == null) return skip("empty");
        boolean visible = !getFlag(EntityFlag.INVISIBLE);
        DataComponents components = item.getDataComponentsPatch();
        Key model = components == null ? null : components.get(DataComponentTypes.ITEM_MODEL);
        if (model == null) return cubePlacement(components, visible);
        DisplayTransforms.Transform fixed = DisplayTransforms.get(model.asString());
        if (fixed == null) return skip(model.asString() + " not in display_transforms.json");

        Vector3f s = fixed.scale();
        if (Math.abs(s.getX() - s.getY()) > 1e-3f || Math.abs(s.getY() - s.getZ()) > 1e-3f) return skip(model.asString() + " scales unevenly");
        float scale = 0.5f * s.getX();

        Quaternionf frame = frameRotation();
        Quaternionf spin = Quaternionf.fromAngleDegAxis(itemRotation * 45f, 0f, 0f, 1f);
        Quaternionf rotation = frame.mul(spin).mul(fixed.rotation());

        // Bedrock's entity can only turn about the vertical axis on top of the half turn of the attachable
        Quaternionf yaw = rotation.mul(HALF_TURN.invert()).normalize();
        Vector3f up = yaw.rotate(Vector3f.UP);
        if (up.getY() < 0.999f) return skip(model.asString() + " isn't upright facing " + direction);
        Vector3f forward = yaw.rotate(Vector3f.from(0, 0, 1));
        float bedrockYaw = (float) -Math.toDegrees(Math.atan2(forward.getX(), forward.getZ()));

        Vector3f centre = position().add(step().mul(0.46875f));
        Vector3f offset = frame.rotate(Vector3f.from(0, 0, visible ? 0.4375f : 0.5f).add(spin.rotate(fixed.translation().mul(0.5f))));
        Vector3f position = centre.add(offset).sub(0, scale / 2, 0);
        log(model.asString() + " drawn at " + position + ", yaw " + bedrockYaw + ", scale " + scale);
        return new Placement(position, bedrockYaw, scale, item, visible, null, null);
    }

    /**
     * A plain vanilla block item, drawn by the block cube. Its model uses block/block.json's fixed transform (no
     * translation or rotation, half size), so Java draws a model point m (in blocks) at
     * centre + frame * (back + spin * 0.25 * (m - 0.5)).
     */
    private Placement cubePlacement(DataComponents components, boolean visible) {
        if (components != null && components.get(DataComponentTypes.CUSTOM_MODEL_DATA) != null) return skip("item without item_model");
        String javaItem = session.getItemMappings().getMapping(item).getJavaItem().javaIdentifier().toString();
        BlockShapes.Shape shape = BlockShapes.forItem(javaItem);
        if (shape == null) return skip(javaItem + " has no block cube shape");

        Quaternionf frame = frameRotation();
        Quaternionf rotation = frame.mul(Quaternionf.fromAngleDegAxis(itemRotation * 45f, 0f, 0f, 1f));
        Vector3f position = position().add(step().mul(0.46875f)).add(frame.rotate(Vector3f.from(0, 0, visible ? 0.4375f : 0.5f)));
        log(javaItem + " drawn as a block at " + position);
        return new Placement(position, 0f, 0.25f, item, visible, shape, rotation);
    }

    private Placement skip(String reason) {
        log("kept as a frame: " + reason);
        return null;
    }

    // With settings.debug.log-displays, says once per change why a frame is drawn as it is
    private void log(String reason) {
        if (reason.equals(lastReason) || !GeyserDisplayEntity.getExtension().getConfigManager().isLogDisplays()) return;
        lastReason = reason;
        GeyserDisplayEntity.getExtension().logger().info("Item frame at " + frameBlock + " (" + direction + "): " + reason);
    }

    // Java's ItemFrameRenderer: horizontal frames turn by 180 - yaw, floor and ceiling frames tilt by -/+90 then half turn
    private Quaternionf frameRotation() {
        return switch (direction) {
            case UP -> Quaternionf.fromAngleDegAxis(-90f, 1f, 0f, 0f).mul(HALF_TURN);
            case DOWN -> Quaternionf.fromAngleDegAxis(90f, 1f, 0f, 0f).mul(HALF_TURN);
            case SOUTH -> Quaternionf.fromAngleDegAxis(180f, 0f, 1f, 0f);
            case WEST -> Quaternionf.fromAngleDegAxis(90f, 0f, 1f, 0f);
            case NORTH -> Quaternionf.IDENTITY;
            case EAST -> Quaternionf.fromAngleDegAxis(-90f, 0f, 1f, 0f);
        };
    }

    private Vector3f step() {
        return switch (direction) {
            case UP -> Vector3f.UP;
            case DOWN -> Vector3f.from(0, -1, 0);
            case SOUTH -> Vector3f.from(0, 0, 1);
            case NORTH -> Vector3f.from(0, 0, -1);
            case EAST -> Vector3f.from(1, 0, 0);
            case WEST -> Vector3f.from(-1, 0, 0);
        };
    }

    private void spawnModel(Placement placement) {
        AddEntityPacket add = new AddEntityPacket();
        add.setIdentifier("geyser:item_display");
        add.setRuntimeEntityId(geyserId);
        add.setUniqueEntityId(geyserId);
        add.setPosition(placement.position());
        add.setMotion(Vector3f.ZERO);
        add.setRotation(Vector2f.from(0, placement.yaw()));
        add.setHeadRotation(placement.yaw());
        add.setBodyRotation(placement.yaw());
        add.getMetadata().putFlags(new EnumMap<>(EntityFlag.class));
        add.getMetadata().put(EntityDataTypes.SCALE, placement.cube() == null ? placement.scale() : 1f);

        GeyserEntityPropertyManager properties = new GeyserEntityPropertyManager(GeyserDisplayEntity.itemDisplayDefinition().registeredProperties());
        if (placement.cube() == null) {
            // The item rig's own scale stays 1: the entity scale above is what reaches the attachable
            for (String id : new String[]{"geyser:s_x", "geyser:s_y", "geyser:s_z", "geyser:s_q"}) {
                properties.addProperty(new FloatProperty(Identifier.of(id), MAX_VALUE, MIN_VALUE, 0F), 1f);
            }
        } else {
            cubeProperties(properties, placement);
        }
        properties.applyIntProperties(add.getProperties().getIntProperties());
        properties.applyFloatProperties(add.getProperties().getFloatProperties());
        session.sendUpstreamPacket(add);

        drawn = placement;
        if (placement.cube() != null) return;

        MobArmorEquipmentPacket equipment = new MobArmorEquipmentPacket();
        equipment.setRuntimeEntityId(geyserId);
        equipment.setHelmet(ItemData.AIR);
        equipment.setChestplate(ItemTranslator.translateToBedrock(session, placement.item()));
        equipment.setLeggings(ItemData.AIR);
        equipment.setBoots(ItemData.AIR);
        equipment.setBody(ItemData.AIR);
        session.sendUpstreamPacket(equipment);
    }

    // The block cube's bones, as ItemDisplayEntity sets them: the model sits at the entity, turned and scaled by the
    // left rotation and scale, with the box centred on it
    private static void cubeProperties(GeyserEntityPropertyManager properties, Placement placement) {
        BlockShapes.Shape shape = placement.cube();
        Vector3f left = ItemDisplayEntity.toBedrockEuler(placement.rotation());
        float[] floats = {0, 0, 0, left.getX(), left.getY(), left.getZ(), placement.scale(), placement.scale(), placement.scale(), 0, 0, 0};
        String[] floatIds = {"geyser:t_x", "geyser:t_y", "geyser:t_z", "geyser:r_x", "geyser:r_y", "geyser:r_z", "geyser:s_x", "geyser:s_y", "geyser:s_z",
                ItemDisplayEntity.RIGHT_ROTATION_X, ItemDisplayEntity.RIGHT_ROTATION_Y, ItemDisplayEntity.RIGHT_ROTATION_Z};
        for (int i = 0; i < floats.length; i++) setFloat(properties, floatIds[i], floats[i]);
        for (int i = 0; i < 3; i++) {
            setFloat(properties, ItemDisplayEntity.BOX[i], shape.from()[i] - 8);
            setFloat(properties, ItemDisplayEntity.BOX[i + 3], shape.to()[i] - 8);
        }
        for (int i = 0; i < 6; i++) setInt(properties, ItemDisplayEntity.FACES[i], shape.faces()[i]);
        setInt(properties, ItemDisplayEntity.FLAGS, (shape.translucent() ? 1 : 0) | 2);
        setInt(properties, ItemDisplayEntity.BLOCK_MODE, 1);
    }

    private static void setFloat(GeyserEntityPropertyManager properties, String id, float value) {
        properties.addProperty(new FloatProperty(Identifier.of(id), MAX_VALUE, MIN_VALUE, 0F), value);
    }

    private static void setInt(GeyserEntityPropertyManager properties, String id, int value) {
        properties.addProperty(new IntProperty(Identifier.of(id), MAX_VALUE, MIN_VALUE, 0), value);
    }

    private void removeModel() {
        if (drawn == null) return;
        RemoveEntityPacket remove = new RemoveEntityPacket();
        remove.setUniqueEntityId(geyserId);
        session.sendUpstreamPacket(remove);
        drawn = null;
    }
}
