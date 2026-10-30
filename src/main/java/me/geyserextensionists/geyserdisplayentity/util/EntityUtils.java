package me.geyserextensionists.geyserdisplayentity.util;

import me.geyserextensionists.geyserdisplayentity.GeyserDisplayEntity;
import org.geysermc.geyser.api.entity.custom.CustomEntityDefinition;
import org.geysermc.geyser.api.entity.definition.GeyserEntityDefinition;
import org.geysermc.geyser.api.entity.property.GeyserEntityProperty;
import org.geysermc.geyser.api.event.lifecycle.GeyserDefineEntitiesEvent;
import org.geysermc.geyser.api.event.lifecycle.GeyserDefineEntityPropertiesEvent;
import org.geysermc.geyser.api.util.Identifier;
import it.unimi.dsi.fastutil.ints.Int2ObjectMap;
import org.checkerframework.checker.nullness.qual.Nullable;
import org.geysermc.geyser.entity.BedrockEntityDefinition;
import org.geysermc.geyser.entity.EntityTypeDefinition;
import org.geysermc.geyser.entity.GeyserEntityType;
import org.geysermc.geyser.entity.VanillaEntityType;
import org.geysermc.geyser.registry.Registries;
import org.geysermc.geyser.registry.SimpleMappedRegistry;
import org.geysermc.geyser.registry.java.BuiltInJavaRegistries;
import org.geysermc.geyser.registry.java.RegistryEntryData;
import org.geysermc.geyser.registry.java.SimpleJavaRegistry;
import org.geysermc.geyser.util.MinecraftKey;
import org.geysermc.mcprotocollib.protocol.data.game.entity.type.EntityType;

import java.lang.reflect.Field;
import java.util.Collection;

public class EntityUtils {

    public static BedrockEntityDefinition findOrRegisterCustomDefinition(GeyserDisplayEntity extension, GeyserDefineEntitiesEvent event, Identifier identifier) {
        for (GeyserEntityDefinition definition : event.entities()) {
            if (definition.identifier().equals(identifier)) {
                if (definition instanceof BedrockEntityDefinition bedrockDefinition && !definition.vanilla()) {
                    extension.logger().info("Reusing already registered custom entity " + identifier);
                    return bedrockDefinition;
                }

                throw new IllegalStateException("Entity identifier is already registered by an incompatible definition: " + identifier);
            }
        }

        CustomEntityDefinition customDefinition = CustomEntityDefinition.of(identifier);
        event.register(customDefinition);
        return (BedrockEntityDefinition) customDefinition;
    }

    // Geyser looks entity types up in BuiltInJavaRegistries.ENTITY_TYPE, and fires the entity events before freezing it.
    // Types Geyser doesn't handle (block and item displays) have no entry yet and are registered. Types it does handle
    // (item frames) can't be registered twice, so their existing entry is given the new definition. Geyser before
    // GeyserMC/Geyser#6832 also looks entities up in Registries.JAVA_ENTITY_TYPES.
    @SuppressWarnings("unchecked")
    public static void replaceJavaDefinition(EntityType javaType, VanillaEntityType<?> definition) {
        try {
            Field byId = SimpleJavaRegistry.class.getDeclaredField("byId");
            byId.setAccessible(true);
            RegistryEntryData<?> entry = ((Int2ObjectMap<RegistryEntryData<?>>) byId.get(BuiltInJavaRegistries.ENTITY_TYPE)).get(javaType.ordinal());
            if (entry == null) {
                BuiltInJavaRegistries.ENTITY_TYPE.register(javaType.ordinal(), MinecraftKey.identifierToKey(GeyserEntityType.ofVanilla(javaType).identifier()), definition);
            } else {
                Field data = RegistryEntryData.class.getDeclaredField("data");
                data.setAccessible(true);
                data.set(entry, definition);
            }

            Field legacy = legacyJavaEntityTypes();
            if (legacy != null) {
                ((SimpleMappedRegistry<GeyserEntityType, EntityTypeDefinition<?>>) legacy.get(null)).register(GeyserEntityType.ofVanilla(javaType), definition);
            }
        } catch (ReflectiveOperationException err) {
            throw new IllegalStateException("Couldn't replace the entity definition of " + javaType, err);
        }
    }

    private static @Nullable Field legacyJavaEntityTypes() {
        try {
            return Registries.class.getField("JAVA_ENTITY_TYPES");
        } catch (NoSuchFieldException err) {
            return null;
        }
    }

    public static void registerFloat(GeyserDefineEntityPropertiesEvent event, Collection<GeyserEntityProperty<?>> existing, Identifier entityIdentifier, String propertyIdentifier, float min, float max, float defaultValue) {
        Identifier property = Identifier.of(propertyIdentifier);
        if (existing.stream().noneMatch(candidate -> candidate.identifier().equals(property))) {
            event.registerFloatProperty(entityIdentifier, property, min, max, defaultValue);
        }
    }

    public static void registerInteger(GeyserDefineEntityPropertiesEvent event, Collection<GeyserEntityProperty<?>> existing, Identifier entityIdentifier, String propertyIdentifier, int min, int max, int defaultValue) {
        Identifier property = Identifier.of(propertyIdentifier);
        if (existing.stream().noneMatch(candidate -> candidate.identifier().equals(property))) {
            event.registerIntegerProperty(entityIdentifier, property, min, max, defaultValue);
        }
    }
}
