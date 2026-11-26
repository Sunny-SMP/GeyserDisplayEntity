package me.geyserextensionists.geyserdisplayentity.util;

import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.ObjectComponent;

import java.util.ArrayList;
import java.util.List;

public final class Components {

    private Components() {
    }

    /**
     * Replaces every object component (a sprite or player head) with empty text of the same style. Bedrock can't draw
     * them, and Geyser's text conversion would spell out their "[sprite@atlas]" fallback instead.
     */
    public static Component withoutObjects(Component component) {
        Component base = component instanceof ObjectComponent ? Component.text("", component.style()) : component;
        List<Component> children = component.children();
        if (children.isEmpty()) return base;

        List<Component> stripped = new ArrayList<>(children.size());
        for (Component child : children) stripped.add(withoutObjects(child));
        return base.children(stripped);
    }
}
