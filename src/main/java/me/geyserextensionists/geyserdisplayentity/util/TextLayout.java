package me.geyserextensionists.geyserdisplayentity.util;

import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.ObjectComponent;
import net.kyori.adventure.text.object.SpriteObjectContents;
import net.kyori.adventure.text.ObjectComponent;
import net.kyori.adventure.text.TextComponent;
import net.kyori.adventure.text.format.TextColor;
import net.kyori.adventure.text.format.TextDecoration;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.checkerframework.checker.nullness.qual.Nullable;
import org.geysermc.geyser.text.MinecraftTranslationRegistry;

import java.util.ArrayList;
import java.util.List;

/**
 * Lays a text display's text out the way Java's TextDisplayRenderer does, in Java's text space (x right, y down,
 * 1 text pixel = 0.025 block), and cuts every line into chunks of {@link #GLYPHS} glyphs for the resource pack's
 * geyser:text_display entity.
 * <p>
 * Java (DisplayRenderer$TextDisplayRenderer, Font, StringSplitter): lines are split by StringSplitter at line_width;
 * the line height is 9 + 1; with n lines and the widest line w, height = n * 10 - 1 and the text is drawn translated
 * by (1 - w / 2, -height); line i starts at y = 10 i and x = 0 (LEFT), w - lineWidth (RIGHT) or w / 2 - lineWidth / 2
 * (CENTER); the background fills (-1, -1) to (w, height). Bold glyphs advance one more pixel.
 */
public final class TextLayout {

    public static final int GLYPHS = 8;

    public static final int LINE_HEIGHT = 10;

    public static final byte FLAG_SHADOW = 1;
    public static final byte FLAG_USE_DEFAULT_BACKGROUND = 4;
    public static final byte FLAG_ALIGN_LEFT = 8;
    public static final byte FLAG_ALIGN_RIGHT = 16;

    // Java's default text background: OptionsRenderState.getBackgroundOpacity(0.25f) with the default options
    private static final int DEFAULT_BACKGROUND = (int) (0.25f * 255f) << 24;

    // Most chunks (Bedrock entities) one display draws, and the ranges the pack's packed properties can hold
    private static final int MAX_CHUNKS = 256;
    private static final int MAX_GLYPH_X = 8191;
    private static final int ORIGIN_BIAS = 2048;

    private static final int[] LEGACY_COLORS = {
            0x000000, 0x0000AA, 0x00AA00, 0x00AAAA, 0xAA0000, 0xAA00AA, 0xFFAA00, 0xAAAAAA,
            0x555555, 0x5555FF, 0x55FF55, 0x55FFFF, 0xFF5555, 0xFF55FF, 0xFFFF55, 0xFFFFFF
    };

    private static final MinecraftTranslationRegistry TRANSLATOR = new MinecraftTranslationRegistry();

    /**
     * Glyphs of one line drawn by one Bedrock entity.
     *
     * @param lineX   line origin x in text pixels (top left of the line, after Java's centring and alignment)
     * @param lineY   line origin y in text pixels
     * @param glyphs  per slot {@code id | gx << 11}, 0 for none
     * @param colors  per slot 0xRRGGBB
     * @param bgAlpha background alpha, 0 for none (only the first chunk of a line draws the line's background strip)
     * @param bgX     background strip x relative to the line origin
     * @param bgWidth background strip width
     */
    public record Chunk(int lineX, int lineY, int[] glyphs, int[] colors, int bgAlpha, int bgX, int bgWidth) {
    }

    /**
     * @param chunks  the chunks to draw, in line order
     * @param bgColor background RGB
     */
    public record Layout(List<Chunk> chunks, int bgColor) {
    }

    // A sprite is laid out as OBJECT_CHAR carrying its own glyph
    private static final int OBJECT_CHAR = 0xFFFC;

    private record StyledChar(int codepoint, int rgb, boolean bold, TextGlyphs.@Nullable Glyph sprite) {
        StyledChar(int codepoint, int rgb, boolean bold) {
            this(codepoint, rgb, bold, null);
        }

        TextGlyphs.@Nullable Glyph glyph() {
            return sprite != null ? sprite : TextGlyphs.glyph(codepoint);
        }
    }

    private TextLayout() {
    }

    public static Layout layout(@Nullable Component text, String locale, int lineWidth, int backgroundColor, byte flags) {
        List<StyledChar> chars = new ArrayList<>();
        if (text != null) {
            Component rendered;
            try {
                rendered = TRANSLATOR.render(text, locale);
            } catch (RuntimeException err) {
                rendered = text;
            }
            flatten(rendered, 0xFFFFFF, false, chars);
        }

        List<List<StyledChar>> lines = split(chars, lineWidth);
        int[] widths = new int[lines.size()];
        int width = 0;
        for (int i = 0; i < lines.size(); i++) {
            float w = 0;
            for (StyledChar c : lines.get(i)) w += advance(c);
            widths[i] = (int) Math.ceil(w);
            width = Math.max(width, widths[i]);
        }

        int background = (flags & FLAG_USE_DEFAULT_BACKGROUND) != 0 ? DEFAULT_BACKGROUND : backgroundColor;
        int bgAlpha = background == 0 ? 0 : (background >>> 24) & 0xFF;

        int height = lines.size() * LINE_HEIGHT - 1;
        float originX = 1 - width / 2f;
        int originY = -height;
        int bgLeft = Math.round(originX - 1);
        int bgRight = Math.round(originX + width);

        List<Chunk> chunks = new ArrayList<>();
        for (int i = 0; i < lines.size() && chunks.size() < MAX_CHUNKS; i++) {
            float alignX;
            if ((flags & FLAG_ALIGN_LEFT) != 0) {
                alignX = 0;
            } else if ((flags & FLAG_ALIGN_RIGHT) != 0) {
                alignX = width - widths[i];
            } else {
                alignX = width / 2f - widths[i] / 2f;
            }
            // The pack takes whole pixels; Java can centre a line of odd width on a half pixel
            int lineX = Math.round(originX + alignX);
            int lineY = originY + i * LINE_HEIGHT;
            if (lineX + ORIGIN_BIAS < 0 || lineX + ORIGIN_BIAS > 4095 || lineY + ORIGIN_BIAS < 0 || lineY + ORIGIN_BIAS > 4095) continue;

            int bgX = Math.clamp(bgLeft - lineX, -ORIGIN_BIAS, 4095 - ORIGIN_BIAS);
            int bgWidth = Math.clamp(bgRight - bgLeft, 0, 4095);
            boolean lineBackground = bgAlpha > 0 && bgWidth > 0;

            int[] glyphs = new int[GLYPHS];
            int[] colors = new int[GLYPHS];
            int used = 0;
            boolean firstChunk = true;
            float x = 0;
            for (StyledChar c : lines.get(i)) {
                int gx = Math.round(x);
                x += advance(c);
                if (Character.isWhitespace(c.codepoint()) || Character.isSpaceChar(c.codepoint())) continue;
                TextGlyphs.Glyph glyph = c.glyph();
                if (glyph == null || gx < 0 || gx > MAX_GLYPH_X) continue;
                int id = c.bold() ? glyph.boldId() : glyph.id();
                if (id <= 0 || id > 2047) continue;

                glyphs[used] = id | gx << 11;
                colors[used] = c.rgb() & 0xFFFFFF;
                if (++used == GLYPHS) {
                    chunks.add(new Chunk(lineX, lineY, glyphs, colors, firstChunk && lineBackground ? bgAlpha : 0, bgX, bgWidth));
                    if (chunks.size() >= MAX_CHUNKS) break;
                    firstChunk = false;
                    glyphs = new int[GLYPHS];
                    colors = new int[GLYPHS];
                    used = 0;
                }
            }
            if (chunks.size() >= MAX_CHUNKS) break;
            // A line that's only spaces still draws its background strip
            if (used > 0 || (firstChunk && lineBackground)) {
                chunks.add(new Chunk(lineX, lineY, glyphs, colors, firstChunk && lineBackground ? bgAlpha : 0, bgX, bgWidth));
            }
        }
        return new Layout(chunks, background & 0xFFFFFF);
    }

    private static float advance(StyledChar c) {
        TextGlyphs.Glyph glyph = c.glyph();
        int advance = glyph == null ? 0 : glyph.advance();
        // GlyphInfo.getAdvance(bold): getBoldOffset() is 1
        return c.bold() ? advance + 1 : advance;
    }

    // Style inheritance as Java's Style.applyTo: colour and bold carry down to children unless they set their own
    private static void flatten(Component component, int parentRgb, boolean parentBold, List<StyledChar> out) {
        TextColor color = component.color();
        int rgb = color != null ? color.value() : parentRgb;
        TextDecoration.State boldState = component.decoration(TextDecoration.BOLD);
        boolean bold = boldState == TextDecoration.State.NOT_SET ? parentBold : boldState == TextDecoration.State.TRUE;

        String content;
        if (component instanceof TextComponent textComponent) {
            content = textComponent.content();
        } else if (component instanceof ObjectComponent object) {
            // A sprite the pack has is one glyph, as Java draws it. Anything else (a player head, a sprite of another
            // atlas) is left out: plain text would spell out its "[sprite@atlas]" fallback
            if (object.contents() instanceof SpriteObjectContents sprite) {
                TextGlyphs.Glyph glyph = TextGlyphs.sprite(sprite.atlas().asString(), sprite.sprite().asString());
                if (glyph != null) out.add(new StyledChar(OBJECT_CHAR, rgb, bold, glyph));
            }
            content = "";
        } else {
            content = PlainTextComponentSerializer.plainText().serialize(component.children(List.of()));
        }
        appendFormatted(content, rgb, bold, out);

        for (Component child : component.children()) flatten(child, rgb, bold, out);
    }

    // Java's StringDecomposer.iterateFormatted: legacy section-sign codes restyle the rest of the string
    private static void appendFormatted(String content, int baseRgb, boolean baseBold, List<StyledChar> out) {
        int rgb = baseRgb;
        boolean bold = baseBold;
        for (int i = 0; i < content.length(); ) {
            int codepoint = content.codePointAt(i);
            i += Character.charCount(codepoint);
            if (codepoint == '§') {
                if (i >= content.length()) break;
                char code = Character.toLowerCase(content.charAt(i++));
                int index = Character.digit(code, 16);
                if (index >= 0) {
                    // A colour code clears the formatting codes before it
                    rgb = LEGACY_COLORS[index];
                    bold = false;
                } else if (code == 'l') {
                    bold = true;
                } else if (code == 'r') {
                    rgb = baseRgb;
                    bold = baseBold;
                }
                continue;
            }
            out.add(new StyledChar(codepoint, rgb, bold));
        }
    }

    /**
     * Java's StringSplitter.splitLines with its LineBreakFinder: a line ends at a newline, or once its width passes
     * the limit after a visible character, at the last space (or else before the character that overflowed). The
     * newline or space it ends at is dropped. A trailing newline leaves an empty last line.
     */
    private static List<List<StyledChar>> split(List<StyledChar> chars, int lineWidth) {
        float maxWidth = Math.max(lineWidth, 1f);
        List<List<StyledChar>> lines = new ArrayList<>();
        int start = 0;
        boolean endedWithNewline = false;
        while (true) {
            float width = 0;
            boolean hadNonZeroWidthChar = false;
            int lastSpace = -1;
            int lineBreak = -1;
            for (int i = start; i < chars.size(); i++) {
                int codepoint = chars.get(i).codepoint();
                if (codepoint == '\n') {
                    lineBreak = i;
                    break;
                }
                if (codepoint == ' ') lastSpace = i;
                float advance = advance(chars.get(i));
                width += advance;
                if (hadNonZeroWidthChar && width > maxWidth) {
                    lineBreak = lastSpace != -1 ? lastSpace : i;
                    break;
                }
                hadNonZeroWidthChar |= advance != 0;
            }
            if (lineBreak == -1) break;

            int breakChar = chars.get(lineBreak).codepoint();
            endedWithNewline = breakChar == '\n';
            boolean skip = endedWithNewline || breakChar == ' ';
            lines.add(new ArrayList<>(chars.subList(start, lineBreak)));
            start = lineBreak + (skip ? 1 : 0);
        }
        if (start < chars.size()) {
            lines.add(new ArrayList<>(chars.subList(start, chars.size())));
        } else if (endedWithNewline) {
            lines.add(new ArrayList<>());
        }
        return lines;
    }
}
