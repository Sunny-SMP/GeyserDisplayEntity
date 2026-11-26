package me.geyserextensionists.geyserdisplayentity.managers;

import me.geyserextensionists.geyserdisplayentity.GeyserDisplayEntity;
import me.geyserextensionists.geyserdisplayentity.util.FileConfiguration;
import me.geyserextensionists.geyserdisplayentity.util.FileUtils;
import org.geysermc.geyser.api.util.Identifier;

import java.io.File;
import java.nio.file.Files;
import java.util.*;

public class ConfigManager {

    private final GeyserDisplayEntity extension;

    private FileConfiguration config, lang;

    private final HashMap<Identifier, FileConfiguration> entityTypesCache = new HashMap<>();
    private LinkedHashMap<String, FileConfiguration> configMappingsCache;

    private Set<String> hideTypes = Set.of();
    private Set<String> hideCustomTypes = Set.of();
    private boolean hideUnmappedVanilla = true;
    private boolean showPlainVanillaBlocks = true;
    private boolean showPlainVanillaItems = true;
    private boolean logDisplays = false;

    private boolean forceCube = false;

    private boolean drawItemDisplays = true;
    private boolean drawBlockDisplays = true;
    private boolean drawItemFrames = true;
    private boolean drawTextDisplays = true;

    private boolean registerPack = false;

    public ConfigManager(GeyserDisplayEntity extension) {
        this.extension = extension;

        load();
        loadEntityTypes();
    }

    public void load() {
        this.config = new FileConfiguration("config.yml");
        this.lang = new FileConfiguration("Lang/messages.yml");

        this.hideTypes = new HashSet<>(config.getStringList("hide-types"));
        this.hideCustomTypes = config.contains("hide-custom-types") ? new HashSet<>(config.getStringList("hide-custom-types")) : this.hideTypes;
        this.hideUnmappedVanilla = !config.contains("hide-unmapped-vanilla-displays") || config.getBoolean("hide-unmapped-vanilla-displays");
        this.showPlainVanillaBlocks = !config.contains("show-plain-vanilla-blocks") || config.getBoolean("show-plain-vanilla-blocks");
        this.showPlainVanillaItems = !config.contains("show-plain-vanilla-items") || config.getBoolean("show-plain-vanilla-items");
        this.logDisplays = config.getBoolean("settings.debug.log-displays");

        this.forceCube = config.getBoolean("block-displays.force-cube");

        this.drawItemDisplays = !config.contains("draw.item-displays") || config.getBoolean("draw.item-displays");
        this.drawBlockDisplays = !config.contains("draw.block-displays") || config.getBoolean("draw.block-displays");
        this.drawItemFrames = !config.contains("draw.item-frames") || config.getBoolean("draw.item-frames");
        this.drawTextDisplays = !config.contains("draw.text-displays") || config.getBoolean("draw.text-displays");

        this.registerPack = config.getBoolean("resource-pack.register");

        if (!Files.exists(GeyserDisplayEntity.getExtension().dataFolder().resolve("Entities"))) {
            FileUtils.createFiles(GeyserDisplayEntity.getExtension(), "Entities/item-displays.yml");
            FileUtils.createFiles(GeyserDisplayEntity.getExtension(), "Entities/block-displays.yml");
        }

        if (!Files.exists(GeyserDisplayEntity.getExtension().dataFolder().resolve("Mappings"))) FileUtils.createFiles(GeyserDisplayEntity.getExtension(), "Mappings/example.yml");

        loadConfigMappings();
    }

    private void loadEntityTypes() {
        List<File> entityFiles = new ArrayList<>(FileUtils.getAllFiles(GeyserDisplayEntity.getExtension().dataFolder().resolve("Entities").toFile(), ".yml"));

        for (File file : entityFiles) {
            FileConfiguration entityConfigFile = new FileConfiguration("Entities/" + file.getName());
            FileConfiguration entityConfig = entityConfigFile.getConfigurationSection("entity");
            if (entityConfig == null) continue;

            entityTypesCache.put(Identifier.of(entityConfig.getString("id")), entityConfig);
            extension.logger().info("Loaded EntityTypes: " + entityConfig.getString("id"));
        }
    }

    private void loadConfigMappings() {
        LinkedHashMap<String, FileConfiguration> tempConfigMappingsCache = new LinkedHashMap<>();
        List<File> mappingFiles = new ArrayList<>(FileUtils.getAllFiles(GeyserDisplayEntity.getExtension().dataFolder().resolve("Mappings").toFile(), ".yml"));
        mappingFiles.sort(Comparator.comparing(File::getAbsolutePath, String.CASE_INSENSITIVE_ORDER));

        for (File file : mappingFiles) {
            FileConfiguration mappingsConfigFile = new FileConfiguration("Mappings/" + file.getName());
            FileConfiguration mappingsConfig = mappingsConfigFile.getConfigurationSection("mappings");
            if (mappingsConfig == null) continue;

            tempConfigMappingsCache.put(file.getName().replace(".yml", ""), mappingsConfig);
        }

        this.configMappingsCache = tempConfigMappingsCache;
    }

    public FileConfiguration getConfig() {
        return config;
    }

    // "general" section, falling back to the pre-migration "displayentityoptions" one; null if neither exists
    public FileConfiguration getGeneralConfig() {
        FileConfiguration general = config.getConfigurationSection("general");
        if (general == null) general = config.getConfigurationSection("displayentityoptions");
        return general;
    }

    public FileConfiguration getLang() {
        return lang;
    }

    public HashMap<Identifier, FileConfiguration> getEntityTypesCache() {
        return entityTypesCache;
    }

    public LinkedHashMap<String, FileConfiguration> getConfigMappingsCache() {
        return configMappingsCache;
    }

    public Set<String> getHideTypes() {
        return hideTypes;
    }

    public Set<String> getHideCustomTypes() {
        return hideCustomTypes;
    }

    public boolean isHideUnmappedVanilla() {
        return hideUnmappedVanilla;
    }

    // Whether vanilla block items without a custom model stay visible when unmapped vanilla displays are hidden
    public boolean isShowPlainVanillaBlocks() {
        return showPlainVanillaBlocks;
    }

    // Whether vanilla non-block items without a custom model stay visible when unmapped vanilla displays are hidden
    public boolean isShowPlainVanillaItems() {
        return showPlainVanillaItems;
    }

    public boolean isLogDisplays() {
        return logDisplays;
    }

    // Whether plain blocks use the block cube too, instead of a falling block
    public boolean isForceCube() {
        return forceCube;
    }

    public boolean isDrawItemDisplays() {
        return drawItemDisplays;
    }

    public boolean isDrawBlockDisplays() {
        return drawBlockDisplays;
    }

    public boolean isDrawItemFrames() {
        return drawItemFrames;
    }

    // Whether text displays are drawn as glyphs by the resource pack, instead of Geyser's nametags
    public boolean isDrawTextDisplays() {
        return drawTextDisplays;
    }

    public boolean isRegisterPack() {
        return registerPack;
    }
}
